"""运行优化动作：自库维护、体验调整、自愈、预热、授权与异常隔离。"""
from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from mathcoach.memory.settings_repo import SQLiteSettingsStore
from mathcoach.optimization import db as db_action
from mathcoach.optimization import engine, experience, prewarm, self_heal, startup
from mathcoach.optimization.audit import AuditLog
from mathcoach.optimization.models import (
    ACTION_ORDER,
    ActionId,
    ActionResult,
    OptimizationSettings,
    StrategyParams,
)
from mathcoach.optimization.rollback import pending_runs, rollback_pending
from mathcoach.optimization.settings import read_raw_values, save_optimization_settings


@pytest.fixture()
def temp_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """临时数据目录（主库与旁路库都会落在其中）。"""
    monkeypatch.setenv("MATHCOACH_DB", str(tmp_path / "mathcoach.sqlite3"))
    return tmp_path


@pytest.fixture(autouse=True)
def _restore_symbolic_cache():
    """避免全局判题缓存上限在测试之间相互影响。"""
    from mathcoach.verify import symbolic

    old_limit = symbolic.verdict_cache_limit()
    try:
        yield
    finally:
        symbolic.configure_verdict_cache_limit(old_limit)
        symbolic.clear_verdict_cache()
        symbolic.close_symbolic_pool()


def _make_settings(
    actions: set[ActionId] | frozenset[ActionId],
    *,
    enabled: bool = True,
    **strategy: object,
) -> OptimizationSettings:
    """构造已授权设置。"""
    return OptimizationSettings(
        first_prompt_done=True,
        enabled=enabled,
        actions=frozenset(actions),
        strategy=StrategyParams.from_mapping(strategy) if strategy else StrategyParams(),
    )


def _create_fragmented_db(path: Path) -> None:
    """创建带空闲页的主库，用于验证备份与压缩保留数据。"""
    connection = sqlite3.connect(path)
    try:
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute(
            "CREATE TABLE notes (id INTEGER PRIMARY KEY, body TEXT NOT NULL)"
        )
        connection.executemany(
            "INSERT INTO notes(body) VALUES (?)",
            [(f"row-{index}-" + "x" * 2000,) for index in range(200)],
        )
        connection.commit()
        connection.execute("DELETE FROM notes WHERE id > 10")
        connection.commit()
    finally:
        connection.close()


def test_db_maintenance_backs_up_and_preserves_data(temp_env: Path):
    """自库维护先备份再压缩，学习数据行完全保留，兄弟文件不被触碰。"""
    main_db = temp_env / "mathcoach.sqlite3"
    _create_fragmented_db(main_db)
    sibling = temp_env / "user-notes.txt"
    sibling.write_text("不要动我", encoding="utf-8")
    size_before = main_db.stat().st_size
    audit = AuditLog(temp_env / "audit.jsonl")
    settings = _make_settings({ActionId.DB_MAINTENANCE})

    summary = engine.run_actions(
        trigger="cli",
        actions=[ActionId.DB_MAINTENANCE],
        confirmed=True,
        settings=settings,
        audit=audit,
        run_id="run-db",
        force=True,
    )
    assert summary.ok
    result = summary.result_for("db_maintenance")
    assert result is not None and result.status == "success"
    assert result.metrics["vacuumed"] == 1
    assert result.metrics["freed_bytes"] > 0
    assert main_db.stat().st_size < size_before

    connection = sqlite3.connect(main_db)
    try:
        rows = connection.execute("SELECT id, body FROM notes ORDER BY id").fetchall()
    finally:
        connection.close()
    assert len(rows) == 10
    assert rows[0][1].startswith("row-0-")
    assert rows[-1][1].startswith("row-9-")

    backup_dir = temp_env / "optimization" / "backups" / "run-db"
    backup_db = backup_dir / "main.sqlite3"
    assert backup_db.exists() and (backup_dir / "manifest.json").exists()
    backup = sqlite3.connect(backup_db)
    try:
        backup_count = backup.execute("SELECT COUNT(*) FROM notes").fetchone()[0]
    finally:
        backup.close()
    assert backup_count == 10
    manifest = __import__("json").loads(
        (backup_dir / "manifest.json").read_text(encoding="utf-8")
    )
    assert manifest["run_id"] == "run-db"
    assert manifest["stores"][0]["name"] == "main"
    assert len(manifest["stores"][0]["sha256"]) == 64

    # 兄弟文件不是优化对象，不得被修改或删除
    assert sibling.exists() and sibling.read_text(encoding="utf-8") == "不要动我"

    # 审计包含执行前告知与执行结果，且哈希链完整
    records = audit.read_all()
    assert [item["phase"] for item in records] == ["preview", "execute"]
    assert records[0]["result"] == "prepared"
    assert records[1]["result"] == "success"
    assert "不删除任何学习数据行" in records[0]["detail"]
    assert audit.verify_chain()[0] is True


def test_db_maintenance_aborts_when_backup_fails(
    temp_env: Path, monkeypatch: pytest.MonkeyPatch
):
    """备份失败时中止维护，不修改数据库。"""
    main_db = temp_env / "mathcoach.sqlite3"
    _create_fragmented_db(main_db)
    size_before = main_db.stat().st_size

    def _boom(_run_id: str) -> Path:
        raise OSError("disk full")

    monkeypatch.setattr(db_action.guard, "prepare_backup_dir", _boom)
    audit = AuditLog(temp_env / "audit.jsonl")
    summary = engine.run_actions(
        trigger="cli",
        actions=[ActionId.DB_MAINTENANCE],
        confirmed=True,
        settings=_make_settings({ActionId.DB_MAINTENANCE}),
        audit=audit,
        run_id="run-fail",
        force=True,
    )
    assert summary.ok is False
    result = summary.result_for("db_maintenance")
    assert result is not None and result.status == "failed"
    assert result.error_type == "OSError"
    assert "备份失败" in result.detail
    assert main_db.stat().st_size == size_before
    assert audit.read_all()[-1]["result"] == "failed"


def test_db_maintenance_noop_without_database(temp_env: Path):
    """没有数据文件时返回 noop，不创建备份目录或数据库。"""
    result = db_action.run(
        _make_settings({ActionId.DB_MAINTENANCE}),
        run_id="run-empty",
        trigger="cli",
        force=True,
    )
    assert result.status == "noop"
    assert not (temp_env / "optimization").exists()
    assert not (temp_env / "mathcoach.sqlite3").exists()


def test_experience_action_and_one_click_rollback(temp_env: Path):
    """轻量档只改应用内体验设置，一键回滚恢复原值，学习数据不变。"""
    main_db = temp_env / "mathcoach.sqlite3"
    store = SQLiteSettingsStore(main_db)
    try:
        store.set_many(
            {
                "dynamic_background_enabled": True,
                "celebrations_enabled": True,
                "reduce_motion": False,
                "background_theme": "paper",
            }
        )
    finally:
        store.close()
    connection = sqlite3.connect(main_db)
    try:
        connection.execute("CREATE TABLE receipts (id INTEGER PRIMARY KEY, note TEXT)")
        connection.execute("INSERT INTO receipts(note) VALUES ('学习记录')")
        connection.commit()
    finally:
        connection.close()

    audit = AuditLog(temp_env / "audit.jsonl")
    summary = engine.run_actions(
        trigger="manual",
        actions=[ActionId.EXPERIENCE],
        confirmed=True,
        settings=_make_settings({ActionId.EXPERIENCE}),
        audit=audit,
        run_id="run-exp",
        force=True,
    )
    result = summary.result_for("experience")
    assert result is not None and result.status == "success"
    assert result.metrics["changed_keys"] == [
        "background_theme",
        "celebrations_enabled",
        "dynamic_background_enabled",
        "reduce_motion",
    ]
    values = read_raw_values(main_db)
    assert values["dynamic_background_enabled"] is False
    assert values["celebrations_enabled"] is False
    assert values["reduce_motion"] is True
    assert values["background_theme"] == "none"
    assert len(pending_runs()) == 1

    rolled = rollback_pending(audit=audit)
    assert rolled.status == "success"
    assert set(rolled.metrics["restored_keys"]) == {
        "dynamic_background_enabled",
        "celebrations_enabled",
        "reduce_motion",
        "background_theme",
    }
    values = read_raw_values(main_db)
    assert values["dynamic_background_enabled"] is True
    assert values["celebrations_enabled"] is True
    assert values["reduce_motion"] is False
    assert values["background_theme"] == "paper"
    assert pending_runs() == []

    connection = sqlite3.connect(main_db)
    try:
        assert connection.execute("SELECT note FROM receipts").fetchone()[0] == "学习记录"
    finally:
        connection.close()


def test_experience_noop_when_already_light(temp_env: Path):
    """已是轻量档时不再改动也不产生回滚记录。"""
    store = SQLiteSettingsStore(temp_env / "mathcoach.sqlite3")
    try:
        store.set_many(experience.LIGHT_PROFILE)
    finally:
        store.close()
    result = experience.run(
        _make_settings({ActionId.EXPERIENCE}),
        run_id="run-light",
        trigger="manual",
        force=True,
    )
    assert result.status == "noop"
    assert pending_runs() == []


def test_engine_requires_authorization_and_confirmation(temp_env: Path):
    """未启用、未授权、未确认与未知动作都被拦截并留下审计。"""
    audit = AuditLog(temp_env / "audit.jsonl")
    disabled = OptimizationSettings()
    summary = engine.run_actions(
        trigger="manual",
        actions=[ActionId.SELF_HEAL],
        confirmed=True,
        settings=disabled,
        audit=audit,
    )
    assert summary.results[0].status == "unauthorized"
    assert audit.read_all()[-1]["authorized"] is False

    enabled_empty = _make_settings(set())
    summary = engine.run_actions(
        trigger="manual",
        actions=[ActionId.EXPERIENCE],
        confirmed=True,
        settings=enabled_empty,
        audit=audit,
    )
    assert summary.results[0].status == "unauthorized"

    authorized = _make_settings({ActionId.SELF_HEAL})
    summary = engine.run_actions(
        trigger="manual",
        actions=[ActionId.SELF_HEAL],
        confirmed=False,
        settings=authorized,
        audit=audit,
    )
    assert summary.results[0].status == "skipped"
    assert audit.read_all()[-1]["result"] == "skipped"

    summary = engine.run_actions(
        trigger="manual",
        actions=["rm_rf"],
        confirmed=True,
        settings=authorized,
        audit=audit,
    )
    assert summary.results[0].status == "failed"
    assert summary.results[0].error_type == "UnknownAction"
    assert audit.verify_chain()[0] is True


def test_engine_isolates_handler_exception(
    temp_env: Path, monkeypatch: pytest.MonkeyPatch
):
    """单个动作抛异常时被隔离，其他已授权动作继续执行。"""

    def _boom(*_args, **_kwargs) -> ActionResult:
        raise RuntimeError("boom")

    monkeypatch.setitem(engine._HANDLERS, ActionId.PREWARM, _boom)
    audit = AuditLog(temp_env / "audit.jsonl")
    settings = _make_settings({ActionId.PREWARM, ActionId.SELF_HEAL})
    summary = engine.run_actions(
        trigger="cli",
        actions=[ActionId.PREWARM, ActionId.SELF_HEAL],
        confirmed=True,
        settings=settings,
        audit=audit,
        force=True,
    )
    results = {result.action_id: result for result in summary.results}
    assert results["prewarm"].status == "failed"
    assert results["prewarm"].error_type == "RuntimeError"
    assert results["self_heal"].status in {"success", "noop"}
    assert audit.read_all()[-1]["result"] == results["self_heal"].status
    assert audit.verify_chain()[0] is True


def test_self_heal_trims_cache_and_resets_dead_worker(
    temp_env: Path, monkeypatch: pytest.MonkeyPatch
):
    """自愈把判题缓存裁剪到策略上限，并重置“就绪但进程不在”的 worker。"""
    from mathcoach.verify import symbolic

    symbolic.clear_verdict_cache()
    symbolic.configure_verdict_cache_limit(512)
    for index in range(80):
        symbolic._cache_put(
            (str(index), "1", (), 2), symbolic.SymbolicVerdict.EQUIVALENT
        )
    assert symbolic.verdict_cache_size() == 80

    closed: list[bool] = []
    monkeypatch.setattr(symbolic, "symbolic_worker_ready", lambda: True)
    monkeypatch.setattr(symbolic, "symbolic_worker_alive", lambda: False)
    monkeypatch.setattr(
        symbolic, "close_symbolic_pool", lambda: closed.append(True)
    )
    settings = _make_settings({ActionId.SELF_HEAL}, verdict_cache_max=64)
    result = self_heal.run(
        settings, run_id="run-heal", trigger="manual", force=False
    )
    assert result.status == "success"
    assert result.metrics["cache_limit_after"] == 64
    assert result.metrics["cache_trimmed"] == 16
    assert result.metrics["worker_reset"] is True
    assert closed == [True]
    assert symbolic.verdict_cache_size() == 64


def test_prewarm_action_reports_worker_state(monkeypatch: pytest.MonkeyPatch):
    """预热成功/失败均正确返回并附带状态指标。"""
    from mathcoach.verify import symbolic

    monkeypatch.setattr(symbolic, "symbolic_worker_ready", lambda: False)
    monkeypatch.setattr(symbolic, "warm_symbolic_worker", lambda: True)
    result = prewarm.run(
        _make_settings({ActionId.PREWARM}),
        run_id="run-warm",
        trigger="startup",
        force=False,
    )
    assert result.status == "success"
    assert result.metrics == {
        "worker_ready_before": False,
        "worker_ready_after": True,
    }

    monkeypatch.setattr(symbolic, "warm_symbolic_worker", lambda: False)
    failed = prewarm.run(
        _make_settings({ActionId.PREWARM}),
        run_id="run-warm-2",
        trigger="startup",
        force=False,
    )
    assert failed.status == "failed"
    assert failed.error_type == "PrewarmUnavailable"


def test_startup_optimizer_respects_authorization(
    temp_env: Path, monkeypatch: pytest.MonkeyPatch
):
    """启动优化仅在已授权时运行，并记录 startup_ms。"""
    audit = AuditLog(temp_env / "audit.jsonl")
    assert (
        startup.maybe_run_startup_optimizer(
            0.5,
            background=False,
            settings=OptimizationSettings(),
            audit=audit,
        )
        is None
    )
    assert audit.read_all() == []

    def _fake_prewarm(settings, *, run_id, trigger, force, now):
        return ActionResult(
            action_id="prewarm",
            status="success",
            detail="fake prewarm",
            metrics={"worker_ready_after": True},
        )

    def _fake_heal(settings, *, run_id, trigger, force, now):
        return ActionResult(
            action_id="self_heal", status="noop", detail="fake heal"
        )

    monkeypatch.setitem(engine._HANDLERS, ActionId.PREWARM, _fake_prewarm)
    monkeypatch.setitem(engine._HANDLERS, ActionId.SELF_HEAL, _fake_heal)
    settings = _make_settings(
        set(ACTION_ORDER),
        warm_symbolic_on_startup=True,
        auto_heal=True,
    )
    assert startup.startup_actions(settings) == (
        ActionId.PREWARM,
        ActionId.SELF_HEAL,
    )
    summary = startup.maybe_run_startup_optimizer(
        0.123,
        background=False,
        settings=settings,
        audit=audit,
    )
    assert summary is not None
    assert [result.action_id for result in summary.results] == [
        "prewarm",
        "self_heal",
    ]
    records = audit.read_all()
    executed = [item for item in records if item["phase"] == "execute"]
    assert executed[0]["metrics"]["startup_ms"] == 123
    assert executed[0]["trigger"] == "startup"

    no_warm = _make_settings(
        {ActionId.PREWARM}, warm_symbolic_on_startup=False
    )
    assert startup.startup_actions(no_warm) == ()
