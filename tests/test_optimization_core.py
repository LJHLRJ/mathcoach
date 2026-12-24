"""运行优化核心：策略钳制、设置、路径守卫、审计哈希链、预览与回滚。"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from mathcoach.memory.settings_repo import SQLiteSettingsStore
from mathcoach.optimization import guard
from mathcoach.optimization.audit import (
    AUDIT_SCHEMA_VERSION,
    AuditLog,
    clean_mapping,
    export_csv,
    export_json,
)
from mathcoach.optimization.models import (
    ACTION_ORDER,
    ActionId,
    OptimizationSettings,
    StrategyParams,
    normalize_action_ids,
)
from mathcoach.optimization.preview import build_previews, format_preview_text
from mathcoach.optimization.rollback import (
    pending_runs,
    record_changes,
    rollback_pending,
)
from mathcoach.optimization.settings import (
    KEY_ACTIONS,
    KEY_ENABLED,
    KEY_FIRST_PROMPT_DONE,
    KEY_STRATEGY,
    load_optimization_settings,
    repair_optimization_settings,
    save_optimization_settings,
)
from mathcoach.optimization.strategy import (
    is_maintenance_due,
    service_actions,
    should_checkpoint_wal,
    should_vacuum,
)


@pytest.fixture()
def temp_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """使用临时数据目录，确保不触碰真实用户数据。"""
    monkeypatch.setenv("MATHCOACH_DB", str(tmp_path / "mathcoach.sqlite3"))
    return tmp_path


def test_strategy_params_clamp_and_defaults():
    """越界与非法输入被钳制，未知键忽略。"""
    params = StrategyParams.from_mapping(
        {
            "interval_minutes": 1,
            "maintenance_min_interval_hours": 99999,
            "wal_checkpoint_threshold_mb": -3,
            "vacuum_min_reclaim_mb": 99999,
            "verdict_cache_max": 1,
            "warm_symbolic_on_startup": "off",
            "auto_heal": "yes",
            "unknown": "ignored",
        }
    )
    assert params.interval_minutes == 15
    assert params.maintenance_min_interval_hours == 720
    assert params.wal_checkpoint_threshold_mb == 1
    assert params.vacuum_min_reclaim_mb == 4096
    assert params.verdict_cache_max == 64
    assert params.warm_symbolic_on_startup is False
    assert params.auto_heal is True
    defaults = StrategyParams.from_mapping({"interval_minutes": "bad"})
    assert defaults == StrategyParams()
    assert "后台间隔 60 分钟" in defaults.describe()


def test_normalize_action_ids_filters_unknown():
    """未知动作被忽略，顺序与输入无关。"""
    actions = normalize_action_ids(
        ["db_maintenance", "unknown", ActionId.EXPERIENCE, " PREWARM "]
    )
    assert actions == frozenset(
        {ActionId.DB_MAINTENANCE, ActionId.EXPERIENCE, ActionId.PREWARM}
    )
    assert normalize_action_ids(None) == frozenset()
    assert normalize_action_ids("self_heal") == frozenset({ActionId.SELF_HEAL})


def test_settings_roundtrip_and_missing_db_defaults(tmp_path: Path):
    """设置可持久化读回；数据库不存在时不创建文件并返回未启用。"""
    db = tmp_path / "fresh.sqlite3"
    assert not db.exists()
    default = load_optimization_settings(db)
    assert default.enabled is False and default.first_prompt_done is False
    assert not db.exists()

    settings = OptimizationSettings(
        first_prompt_done=True,
        enabled=True,
        actions=frozenset({ActionId.DB_MAINTENANCE, ActionId.SELF_HEAL}),
        strategy=StrategyParams(interval_minutes=30, verdict_cache_max=256),
    )
    assert save_optimization_settings(settings, db)
    loaded = load_optimization_settings(db)
    assert loaded == settings


def test_repair_optimization_settings_normalizes_invalid_values(tmp_path: Path):
    """非法动作与越界策略被修复，合法值保持不变。"""
    db = tmp_path / "repair.sqlite3"
    store = SQLiteSettingsStore(db)
    try:
        store.set_many(
            {
                KEY_ENABLED: "yes",
                KEY_FIRST_PROMPT_DONE: "true",
                KEY_ACTIONS: ["db_maintenance", "hack_other_app"],
                KEY_STRATEGY: {"interval_minutes": 1, "verdict_cache_max": 999999},
            }
        )
    finally:
        store.close()
    repaired = repair_optimization_settings(db)
    assert set(repaired) == {
        KEY_ENABLED,
        KEY_FIRST_PROMPT_DONE,
        KEY_ACTIONS,
        KEY_STRATEGY,
    }
    loaded = load_optimization_settings(db)
    assert loaded.enabled is True
    assert loaded.actions == frozenset({ActionId.DB_MAINTENANCE})
    assert loaded.strategy.interval_minutes == 15
    assert loaded.strategy.verdict_cache_max == 4096
    assert repair_optimization_settings(db) == []


def test_guard_paths_and_managed_store(temp_env: Path):
    """路径守卫拒绝越界、非法运行标识与不匹配存储。"""
    root = temp_env / "data"
    root.mkdir()
    inside = root / "a.txt"
    assert guard.validate_under(inside, root) == inside.resolve()
    with pytest.raises(guard.PathGuardError):
        guard.validate_under(temp_env / "outside.txt", root)

    assert guard.data_root() == temp_env.resolve()
    managed = guard.managed_sqlite_paths()
    assert managed[0].name == "main"
    assert managed[0].path == temp_env / "mathcoach.sqlite3"
    assert guard.ensure_managed_store("main", temp_env / "mathcoach.sqlite3")
    with pytest.raises(guard.PathGuardError):
        guard.ensure_managed_store("main", temp_env / "other.sqlite3")
    with pytest.raises(guard.PathGuardError):
        guard.ensure_managed_store("unknown", temp_env / "mathcoach.sqlite3")
    with pytest.raises(guard.PathGuardError):
        guard.prepare_backup_dir("../escape")


def test_guard_rejects_symlink(temp_env: Path):
    """符号链接即使解析在根目录内也被拒绝；不支持创建链接时跳过。"""
    root = temp_env / "data"
    root.mkdir()
    target = root / "real.txt"
    target.write_text("x", encoding="utf-8")
    link = root / "link.txt"
    try:
        link.symlink_to(target)
    except (OSError, NotImplementedError):
        pytest.skip("当前平台不允许创建符号链接")
    with pytest.raises(guard.PathGuardError):
        guard.validate_under(link, root)


def test_audit_hash_chain_privacy_and_exports(tmp_path: Path):
    """审计记录可追加、可校验，篡改可发现，敏感信息被脱敏。"""
    log = AuditLog(tmp_path / "audit.jsonl")
    when = datetime(2026, 12, 24, 8, 0, tzinfo=timezone.utc)
    first = log.append(
        run_id="run-1",
        trigger="cli",
        action_id="db_maintenance",
        phase="execute",
        authorized=True,
        detail="维护完成 token=secret123",
        params={"interval": 60, "nested": {"api_key": "sk-abc"}},
        metrics={"freed_bytes": 123, "long": "x" * 500},
        result="success",
        when=when,
    )
    second = log.append(
        run_id="run-1",
        trigger="cli",
        action_id="prewarm",
        phase="execute",
        authorized=False,
        detail="未授权",
        result="unauthorized",
        when=when,
    )
    assert first["schema_version"] == AUDIT_SCHEMA_VERSION
    assert first["seq"] == 1 and second["seq"] == 2
    assert second["prev_hash"] == first["entry_hash"]
    assert len(first["entry_hash"]) == 64
    assert "secret123" not in first["detail"]
    assert "已脱敏" in first["detail"]
    assert "sk-abc" not in json.dumps(first, ensure_ascii=False)
    assert len(first["metrics"]["long"]) == 120
    ok, count, _ = log.verify_chain()
    assert ok is True and count == 2

    # 导出的 JSON/CSV 字段完整
    exported = json.loads(export_json(log.read_all(), when))
    assert exported["schema_version"] == AUDIT_SCHEMA_VERSION
    assert len(exported["audit"]) == 2
    csv_text = export_csv(log.read_all())
    assert "entry_hash" in csv_text.splitlines()[0]
    assert "db_maintenance" in csv_text

    # 篡改一行后哈希校验失败
    raw = (tmp_path / "audit.jsonl").read_text(encoding="utf-8")
    tampered = raw.replace("维护完成", "篡改内容", 1)
    (tmp_path / "audit.jsonl").write_text(tampered, encoding="utf-8")
    ok, _, message = log.verify_chain()
    assert ok is False and "哈希不匹配" in message


def test_clean_mapping_limits_depth_and_content():
    """深层与超长值被清理，不会写入原始对象。"""
    cleaned = clean_mapping(
        {"a": {"b": {"c": {"d": "x" * 300}}}, "list": list(range(100))}
    )
    assert len(cleaned["list"]) == 50
    assert isinstance(cleaned["a"]["b"], str)
    assert len(cleaned["a"]["b"]) <= 120


def test_rollback_restores_earliest_values(tmp_path: Path, temp_env: Path):
    """多次改动后一键回滚恢复到最早优化前取值，并记录审计。"""
    db = temp_env / "mathcoach.sqlite3"
    state = tmp_path / "rollback.json"
    audit = AuditLog(tmp_path / "audit.jsonl")
    store = SQLiteSettingsStore(db)
    try:
        store.set_many({"celebrations_enabled": True, "reduce_motion": False})
    finally:
        store.close()
    assert record_changes(
        "run-1",
        "experience",
        {
            "celebrations_enabled": (True, False),
            "reduce_motion": (False, True),
        },
        path=state,
    )
    assert record_changes(
        "run-2",
        "experience",
        {"background_theme": ("paper", "none")},
        path=state,
    )
    with pytest.raises(ValueError):
        record_changes("run-3", "experience", {"api_key": ("a", "b")}, path=state)
    assert len(pending_runs(state)) == 2

    result = rollback_pending(
        state_path=state,
        audit=audit,
        trigger="manual",
        store_path=db,
    )
    assert result.status == "success"
    assert set(result.metrics["restored_keys"]) == {
        "celebrations_enabled",
        "reduce_motion",
        "background_theme",
    }
    store = SQLiteSettingsStore(db)
    try:
        values = store.get_all()
    finally:
        store.close()
    assert values["celebrations_enabled"] is True
    assert values["reduce_motion"] is False
    assert values["background_theme"] == "paper"
    assert pending_runs(state) == []
    assert audit.read_all()[-1]["action_id"] == "rollback"
    assert audit.read_all()[-1]["result"] == "success"
    again = rollback_pending(state_path=state, store_path=db)
    assert again.status == "noop"


def test_preview_is_non_destructive_and_lists_all_actions(temp_env: Path):
    """预览列出全部动作、授权状态与范围，不创建优化目录或改设置。"""
    db = temp_env / "mathcoach.sqlite3"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE t (id INTEGER PRIMARY KEY)")
    conn.execute("INSERT INTO t VALUES (1)")
    conn.commit()
    conn.close()
    settings = OptimizationSettings(
        first_prompt_done=True,
        enabled=True,
        actions=frozenset({ActionId.DB_MAINTENANCE}),
    )
    previews = build_previews(settings)
    assert [item.action_id for item in previews] == list(ACTION_ORDER)
    by_id = {item.action_id: item for item in previews}
    assert by_id[ActionId.DB_MAINTENANCE].authorized is True
    assert by_id[ActionId.EXPERIENCE].authorized is False
    text = format_preview_text(previews)
    assert "自库维护" in text and "未授权" in text and "不删除任何学习数据行" in text
    assert not (temp_env / "optimization").exists()


def test_due_policy_and_thresholds():
    """维护到期由最小间隔决定；VACUUM 受阈值与强制标记控制。"""
    now = datetime(2026, 12, 24, 12, 0, tzinfo=timezone.utc)
    strategy = StrategyParams(
        interval_minutes=60,
        maintenance_min_interval_hours=24,
        wal_checkpoint_threshold_mb=8,
        vacuum_min_reclaim_mb=4,
    )
    assert is_maintenance_due(now, None, strategy) is True
    assert is_maintenance_due(now, now - timedelta(hours=23), strategy) is False
    assert is_maintenance_due(now, now - timedelta(hours=25), strategy) is True
    assert should_vacuum(free_bytes=0, strategy=strategy, force=True) is False
    assert should_vacuum(free_bytes=1024, strategy=strategy, force=True) is True
    assert should_vacuum(free_bytes=1024, strategy=strategy, force=False) is False
    assert (
        should_vacuum(free_bytes=5 * 1024 * 1024, strategy=strategy, force=False)
        is True
    )
    assert should_checkpoint_wal(wal_bytes=0, strategy=strategy, force=False) is False
    assert should_checkpoint_wal(wal_bytes=1, strategy=strategy, force=False) is True

    disabled = OptimizationSettings()
    actions, reason = service_actions(disabled, now=now, last_maintenance_at=None)
    assert actions == () and "未启用" in reason
    enabled = OptimizationSettings(
        first_prompt_done=True,
        enabled=True,
        actions=frozenset({ActionId.DB_MAINTENANCE}),
        strategy=strategy,
    )
    actions, _ = service_actions(enabled, now=now, last_maintenance_at=None)
    assert actions == (ActionId.DB_MAINTENANCE,)
    actions, reason = service_actions(
        enabled, now=now, last_maintenance_at=now - timedelta(hours=1)
    )
    assert actions == () and "未到最小维护间隔" in reason
