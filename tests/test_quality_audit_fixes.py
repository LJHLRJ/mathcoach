"""全面优化回归：功能修复、边界防护与性能路径。"""
from __future__ import annotations

import importlib.util
import io
import json
import os
import sys
import types
import zipfile
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from mathcoach.ai_practice.hint import answer_leaked, mask_answer
from mathcoach.ai_practice.paper import _exercise_difficulties
from mathcoach.ai_practice.templates import generate_from_template
from mathcoach.backup.archive import (
    MANIFEST_NAME,
    MAX_MANIFEST_BYTES,
    BackupError,
    parse_archive,
)
from mathcoach.config import resolve_content_root
from mathcoach.content.loader import load_content
from mathcoach.content.validator import validate_prerequisites
from mathcoach.domain.models import (
    Difficulty,
    ErrorType,
    Exercise,
    ExerciseKind,
    Independence,
    KnowledgeCard,
    MistakeEntry,
    Receipt,
    ReviewState,
    Stage,
)
from mathcoach.learning import SECTION_KEYS, mark_section_viewed
from mathcoach.memory.repository import (
    InMemoryRepository,
    list_receipts_for_card_for,
    mastery_map_for,
)
from mathcoach.memory.sqlite_repo import SQLiteRepository
from mathcoach.optimization import guard as guard_module
from mathcoach.optimization.audit import AuditLog
from mathcoach.optimization.settings import load_service_state
from mathcoach.recall import RecallQuery, recall_similar
from mathcoach.recall import similar as similar_module
from mathcoach.study import StudyStore
from mathcoach.worksheet import WorksheetSource, build_worksheet
from mathcoach.worksheet import builder as worksheet_builder

ROOT = Path(__file__).resolve().parents[1]
APP_PATH = ROOT / "app.py"
CONTENT_ROOT = resolve_content_root(APP_PATH)
CARDS, _ = load_content(CONTENT_ROOT, strict=False)
CARDS_BY_ID = {card.id: card for card in CARDS}
NOW = datetime(2026, 12, 26, 9, 0, tzinfo=timezone.utc)


def _isolate_data_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Path:
    """把主库与全部旁路库指向临时目录，避免触碰真实学习数据。"""
    db = tmp_path / "mathcoach.sqlite3"
    monkeypatch.setenv("MATHCOACH_DB", str(db))
    for suffix in (
        "STEP",
        "DIALOG",
        "KC",
        "RECALL",
        "REPRESENTATION",
        "SCRATCH",
        "STUDY",
    ):
        monkeypatch.setenv(
            f"MATHCOACH_{suffix}_DB",
            str(tmp_path / f"{suffix.lower()}.sqlite3"),
        )
    return db


def test_trig_application_challenge_keeps_positive_cosine() -> None:
    """挑战应用题限定锐角，答案与解析不得出现第二象限负余弦。"""
    card = CARDS_BY_ID["hs-trig-002"]
    for index in range(6):
        question = generate_from_template(
            card,
            ui_type="应用题",
            difficulty="挑战",
            index=index,
            seed="audit",
        )
        assert "第二象限" not in question.stem
        assert "锐角" in question.stem
        assert not question.answer.startswith("-")
        assert "第一象限" in " ".join(question.solution_steps)
    challenge = generate_from_template(
        card,
        ui_type="选择",
        difficulty="挑战",
        index=0,
        seed="audit",
    )
    assert challenge.answer.startswith("-")
    assert "第二象限" in challenge.stem


def test_mask_answer_preserves_step_numbers() -> None:
    """步骤编号中的数字不当作答案遮蔽或泄漏。"""
    assert mask_answer("步骤 2：先求斜率，最终答案是 2。", "2") == (
        "步骤 2：先求斜率，最终答案是 （最后一步请自己完成）。"
    )
    assert not answer_leaked("步骤 2：先求导。", "2")
    assert not answer_leaked("第 3 步代入即可。", "3")
    assert answer_leaked("第 3 步代入得 3。", "3")
    assert answer_leaked("最终答案是 2。", "2")


def test_managed_sqlite_paths_include_study_store(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """自库维护清单包含学习库，共主库 + 7 个旁路库。"""
    _isolate_data_dir(tmp_path, monkeypatch)
    stores = {store.name: store.path for store in guard_module.managed_sqlite_paths()}
    assert len(stores) == 8
    assert stores["study"] == tmp_path / "study.sqlite3"


def test_load_service_state_tolerates_invalid_interval(tmp_path: Path) -> None:
    """service.json 中损坏的间隔字段回退为 0，不抛异常。"""
    path = tmp_path / "service.json"
    path.write_text(
        json.dumps(
            {"installed": True, "interval_minutes": "not-a-number"}
        ),
        encoding="utf-8",
    )
    state = load_service_state(path)
    assert state["installed"] is True
    assert state["interval_minutes"] == 0


def _receipt(card_id: str, index: int) -> Receipt:
    return Receipt(
        id=f"receipt-{index}",
        exercise_id=f"exercise-{index}",
        card_id=card_id,
        stage=Stage.HIGH_SCHOOL,
        course="函数",
        exercise_type=ExerciseKind.CHOICE,
        duration_s=20,
        max_hint_level=index % 4,
        restatement_quality=None,
        goal="巩固",
        independence=Independence.INDEPENDENT,
        created_at=NOW + timedelta(seconds=index),
    )


def _mistake(card_id: str, index: int) -> MistakeEntry:
    return MistakeEntry(
        id=f"mistake-{index}",
        exercise_id=f"wrong-{index}",
        card_id=card_id,
        stage=Stage.HIGH_SCHOOL,
        course="函数",
        exercise_type=ExerciseKind.FILL,
        stem="题干",
        user_answer="作答",
        correct_answer="答案",
        error_type=ErrorType.CALCULATION,
        max_hint_level=1,
        created_at=NOW + timedelta(seconds=index),
        next_review_at=NOW + timedelta(seconds=index),
    )


def _seed_repository(repository: object) -> None:
    for index, card_id in enumerate(
        ("card-a", "card-b", "card-a", "card-b")
    ):
        receipt = _receipt(card_id, index)
        repository.save_receipt(receipt, receipt.exercise_id)
    for index, card_id in enumerate(("card-a", "card-b", "card-a"), start=1):
        repository.save_mistake(_mistake(card_id, index))
    repository.record_review("wrong-2", True, NOW)
    updated = repository.record_review("wrong-2", True, NOW + timedelta(days=1))
    assert updated is not None and updated.review_state is ReviewState.MASTERED
    repository.record_mastery("card-c", True, NOW)


class _SpyRepository:
    """记录方法调用次数的仓储包装。"""

    def __init__(self, inner: object) -> None:
        self._inner = inner
        self.calls: Counter[str] = Counter()

    def __getattr__(self, name: str):
        attr = getattr(self._inner, name)
        if not callable(attr):
            return attr

        def wrapper(*args, **kwargs):
            self.calls[name] += 1
            return attr(*args, **kwargs)

        return wrapper


class _LegacyOnlyRepository:
    """只暴露旧仓储接口的包装，用于验证兼容回退。"""

    def __init__(self, inner: object) -> None:
        self._inner = inner
        self.calls: Counter[str] = Counter()

    def list_receipts(self, limit: int | None = 50):
        self.calls["list_receipts"] += 1
        return self._inner.list_receipts(limit)

    def get_mastery(self, card_id: str):
        self.calls["get_mastery"] += 1
        return self._inner.get_mastery(card_id)


def test_repository_targeted_queries_match_legacy_and_helpers(
    tmp_path: Path,
) -> None:
    """两种仓储的定向查询与旧全量过滤等价，辅助函数按能力选择路径。"""
    memory = InMemoryRepository()
    sqlite_repo = SQLiteRepository(tmp_path / "targeted.sqlite3")
    try:
        for repository in (memory, sqlite_repo):
            _seed_repository(repository)
            receipts = [
                item
                for item in repository.list_receipts(limit=None)
                if item.card_id == "card-a"
            ]
            assert repository.list_receipts_for_card("card-a") == receipts
            assert repository.list_receipts_for_card("card-a", limit=1) == receipts[:1]

            due_now = NOW + timedelta(seconds=2)
            expected_due = [
                item.mistake.id
                for item in repository.list_review_items()
                if item.due_at <= due_now
            ]
            assert [
                item.id for item in repository.list_due_mistakes(due_now)
            ] == expected_due
            later = NOW + timedelta(seconds=10)
            assert [
                item.id for item in repository.list_due_mistakes(later)
            ] == ["mistake-1", "mistake-3"]

            expected_mastery = {
                card_id: repository.get_mastery(card_id)
                for card_id in ("card-a", "card-b", "card-c")
            }
            assert repository.mastery_map() == expected_mastery

        assert memory.mastery_map() == sqlite_repo.mastery_map()
        assert memory.list_due_mistakes(
            NOW + timedelta(seconds=10)
        ) == sqlite_repo.list_due_mistakes(NOW + timedelta(seconds=10))

        spy = _SpyRepository(sqlite_repo)
        assert mastery_map_for(spy, ("card-a", "card-b")) == {
            "card-a": sqlite_repo.get_mastery("card-a"),
            "card-b": sqlite_repo.get_mastery("card-b"),
            "card-c": sqlite_repo.get_mastery("card-c"),
        }
        assert spy.calls["mastery_map"] == 1
        assert spy.calls["get_mastery"] == 0
        assert list_receipts_for_card_for(spy, "card-a", limit=1) == [
            item
            for item in sqlite_repo.list_receipts(limit=None)
            if item.card_id == "card-a"
        ][:1]
        assert spy.calls["list_receipts_for_card"] == 1
        assert spy.calls["list_receipts"] == 0

        legacy = _LegacyOnlyRepository(sqlite_repo)
        assert mastery_map_for(legacy, ("card-a", "card-b")) == {
            "card-a": sqlite_repo.get_mastery("card-a"),
            "card-b": sqlite_repo.get_mastery("card-b"),
        }
        assert legacy.calls["get_mastery"] == 2
        assert list_receipts_for_card_for(legacy, "card-b", limit=1) == [
            item
            for item in sqlite_repo.list_receipts(limit=None)
            if item.card_id == "card-b"
        ][:1]
        assert legacy.calls["list_receipts"] == 1
    finally:
        sqlite_repo.close()


def test_knowledge_browser_start_practice_syncs_card_and_mode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """从知识点浏览开始练习会同步引擎、卡片选择器与模式并清理查询参数。"""
    _isolate_data_dir(tmp_path, monkeypatch)
    study_store = StudyStore(tmp_path / "study.sqlite3")
    try:
        for section in SECTION_KEYS:
            mark_section_viewed(
                study_store, "hs-function-intro-001", section, duration_s=5
            )
    finally:
        study_store.close()

    at = AppTest.from_file(APP_PATH, default_timeout=30)
    at.run()
    assert not at.exception
    at.session_state["app_mode"] = "仪表盘"
    at.query_params["kp"] = "hs-function-intro-001"
    at.run()
    assert not at.exception
    assert any(item.value == "知识点浏览" for item in at.subheader)
    start = next(
        button for button in at.button if button.label == "开始练习此知识点"
    )
    assert start.disabled is False
    start.click().run()

    assert not at.exception
    assert at.session_state["engine"].card.id == "hs-function-intro-001"
    assert at.session_state["card_selector"] == "hs-function-intro-001"
    assert at.session_state["app_mode"] == "陪练"
    assert not at.query_params.get("kp")
    assert any(box.label == "今天想练到什么？" for box in at.text_input)


def test_settings_clear_drops_stale_session_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """清除学习数据后，旧会话与各模式缓存键都被清掉。"""
    _isolate_data_dir(tmp_path, monkeypatch)
    at = AppTest.from_file(APP_PATH, default_timeout=30)
    at.run()
    assert not at.exception
    stale_keys = (
        "daily_state",
        "challenge_state",
        "review_state",
        "exam_state",
        "similar_impressions",
        "similar_fallback_used",
        "similar_transfer_count",
        "kc_mastery_snapshot",
        "weekly_report_narrative",
        "quiz_wrong:demo",
        "quiz_reports:demo:False",
        "path_probe_demo",
        "independent_verify_demo",
        "step_state_demo",
        "voice_text_demo",
        "scratch_demo",
        "feedback_complete:demo",
    )
    for key in stale_keys:
        at.session_state[key] = "stale"
    at.session_state["dependence_signals"] = "stale"
    at.session_state["main_tabs"] = "设置"
    at.run()
    assert not at.exception
    next(
        item for item in at.text_input if item.label == "输入 DELETE 确认"
    ).set_value("DELETE")
    next(
        button for button in at.button if button.label == "永久清除学习数据"
    ).click().run()

    assert not at.exception
    assert any("学习数据已清除" in item.value for item in at.success)
    for key in stale_keys:
        assert key not in at.session_state, key
    assert isinstance(at.session_state["dependence_signals"], dict)
    assert "engine" in at.session_state
    assert at.session_state["main_tabs"] == "设置"


def test_reset_session_after_restore_clears_learning_and_cache_keys() -> None:
    """恢复后清理学习会话、模式状态与设置缓存，但保留提示键。"""
    code = """
import streamlit as st
from mathcoach.ui.settings import _reset_session_after_restore

for key in (
    "daily_state", "challenge_state", "review_state", "exam_state",
    "similar_state", "similar_source_id", "similar_impressions",
    "similar_fallback_used", "similar_transfer_count",
    "kc_mastery_snapshot", "dependence_signals",
    "weekly_report_narrative", "scratch_demo", "step_state_demo",
    "voice_text_demo", "quiz_reports:demo", "quiz_wrong:demo",
    "path_probe_demo", "independent_verify_demo", "feedback_complete:demo",
    "repository", "engine", "settings", "consent", "provider",
    "_study_store", "_study_store_consent", "_session_snapshot_json",
    "guest_settings", "onboarding_had_history", "_background_theme_cache",
    "_dynamic_background_cache", "_celebration_settings_cache",
    "_security_self_check_enabled", "_security_self_check_report",
    "_security_self_check_last_run", "_self_check_bg_checked",
    "_self_check_bg_started", "_self_check_bg_notified",
    "settings_backup_payload", "_knowledge_favorites", "_knowledge_recent",
    "_recent_usage", "layout_density", "learning_cards_enabled",
    "default_grade",
):
    st.session_state[key] = "stale"
st.session_state["settings_restore_notice"] = ("success", "ok")
st.session_state["settings_cleared"] = 3
st.session_state["main_tabs"] = "设置"
_reset_session_after_restore()
"""
    at = AppTest.from_string(code, default_timeout=20)
    at.run()
    assert not at.exception
    for key in (
        "daily_state",
        "challenge_state",
        "review_state",
        "exam_state",
        "similar_state",
        "similar_source_id",
        "similar_impressions",
        "similar_fallback_used",
        "similar_transfer_count",
        "kc_mastery_snapshot",
        "dependence_signals",
        "weekly_report_narrative",
        "scratch_demo",
        "step_state_demo",
        "voice_text_demo",
        "quiz_reports:demo",
        "quiz_wrong:demo",
        "path_probe_demo",
        "independent_verify_demo",
        "feedback_complete:demo",
        "repository",
        "engine",
        "settings",
        "consent",
        "provider",
        "_study_store",
        "_study_store_consent",
        "_session_snapshot_json",
        "guest_settings",
        "onboarding_had_history",
        "_background_theme_cache",
        "_dynamic_background_cache",
        "_celebration_settings_cache",
        "_security_self_check_enabled",
        "_security_self_check_report",
        "_security_self_check_last_run",
        "_self_check_bg_checked",
        "_self_check_bg_started",
        "_self_check_bg_notified",
        "settings_backup_payload",
        "_knowledge_favorites",
        "_knowledge_recent",
        "_recent_usage",
        "layout_density",
        "learning_cards_enabled",
        "default_grade",
    ):
        assert key not in at.session_state, key
    assert at.session_state["settings_restore_notice"] == ("success", "ok")
    assert at.session_state["settings_cleared"] == 3
    assert at.session_state["main_tabs"] == "设置"


def test_paper_difficulty_index_is_cached(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """题库难度索引按进程缓存，重复组卷不重复解析 YAML。"""
    calls: list[int] = []

    def fake_load():
        calls.append(1)
        return types.SimpleNamespace(
            records={
                "ex-1": types.SimpleNamespace(difficulty="challenge"),
                "ex-2": types.SimpleNamespace(difficulty="basic"),
                "ex-3": types.SimpleNamespace(difficulty="unknown"),
            }
        )

    _exercise_difficulties.cache_clear()
    monkeypatch.setattr(
        "mathcoach.ai_practice.paper.load_grade_index", fake_load
    )
    try:
        first = _exercise_difficulties()
        second = _exercise_difficulties()
    finally:
        _exercise_difficulties.cache_clear()
    assert first == {"ex-1": "挑战", "ex-2": "基础", "ex-3": "进阶"}
    assert second == first
    assert len(calls) == 1


def test_worksheet_mistake_sources_use_exercise_index(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """错题与待复习来源构建一次题目索引，不再逐条线性扫描题库。"""
    repository = InMemoryRepository()
    known = MistakeEntry(
        id="mistake-known",
        exercise_id="hs-function-intro-001-e1",
        card_id="hs-function-intro-001",
        stage=Stage.HIGH_SCHOOL,
        course="函数与导数",
        exercise_type=ExerciseKind.FILL,
        stem="题干",
        user_answer="作答",
        correct_answer="答案",
        error_type=ErrorType.CALCULATION,
        max_hint_level=1,
        created_at=NOW - timedelta(days=1),
    )
    repository.save_mistake(known)
    ghost = MistakeEntry(
        id="mistake-ghost",
        exercise_id="ghost-e1",
        card_id="hs-function-intro-001",
        stage=Stage.HIGH_SCHOOL,
        course="函数与导数",
        exercise_type=ExerciseKind.FILL,
        stem="旧题干",
        user_answer="作答",
        correct_answer="答案",
        error_type=ErrorType.CONCEPT,
        max_hint_level=1,
        created_at=NOW - timedelta(days=1),
        exercise_snapshot={"solution_outline": "旧解析"},
    )
    repository.save_mistake(ghost)

    def fail_linear_scan(*_args, **_kwargs):
        raise AssertionError("不应退回线性扫描题库")

    monkeypatch.setattr(worksheet_builder, "_find_exercise", fail_linear_scan)
    mistakes = build_worksheet(
        CARDS,
        source=WorksheetSource.MISTAKES,
        repository=repository,
        now=NOW,
    )
    assert {item.exercise.id for item in mistakes.items} == {
        "hs-function-intro-001-e1",
        "ghost-e1",
    }
    assert "部分题目不在题库中，已用错题快照还原。" in mistakes.notes
    due = build_worksheet(
        CARDS,
        source=WorksheetSource.DUE_REVIEW,
        repository=repository,
        now=NOW,
    )
    assert {item.exercise.id for item in due.items} == {
        "hs-function-intro-001-e1",
        "ghost-e1",
    }


def _recall_exercise(
    exercise_id: str, card_id: str, kind: ExerciseKind, stem: str
) -> Exercise:
    return Exercise(
        id=exercise_id,
        card_id=card_id,
        kind=kind,
        stem=stem,
        answer="答案",
        solution_outline="标准思路",
    )


def _recall_card(
    card_id: str, exercises: tuple[Exercise, ...]
) -> KnowledgeCard:
    return KnowledgeCard(
        id=card_id,
        name=card_id,
        stage=Stage.HIGH_SCHOOL,
        course="函数与导数",
        chapter="函数概念",
        difficulty=Difficulty.BASIC,
        intuition="直觉",
        definition="定义",
        mistakes=(),
        example="例子",
        exercises=exercises,
        source="测试",
    )


def test_recall_reuses_query_features(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """查询题特征只提取一次，候选逐题提取，不重复解析查询题干。"""
    source = _recall_exercise(
        "a-e1", "card-a", ExerciseKind.CHOICE, "已知 sin x=3/5，求 cos x"
    )
    sibling_one = _recall_exercise(
        "a-e2", "card-a", ExerciseKind.FILL, "化简 sin²x+cos²x"
    )
    sibling_two = _recall_exercise(
        "a-e3", "card-a", ExerciseKind.TRUEFALSE, "sin²x+cos²x=1 恒成立"
    )
    cards = [_recall_card("card-a", (source, sibling_one, sibling_two))]
    calls: list[str] = []
    original = similar_module._features

    def counting(text: str) -> set[str]:
        calls.append(text)
        return original(text)

    monkeypatch.setattr(similar_module, "_features", counting)
    result = recall_similar(
        RecallQuery(source, "card-a", ErrorType.CONCEPT), cards
    )
    assert result.candidates
    assert calls.count(source.stem) == 1
    assert len(calls) == 3


def test_audit_tail_reading_handles_large_logs_and_corrupt_lines(
    tmp_path: Path,
) -> None:
    """尾部读取与全量读取结果一致，并覆盖损坏行与超长单行。"""
    log = AuditLog(tmp_path / "audit.jsonl")
    for _ in range(220):
        log.append(
            run_id="run-tail",
            trigger="cli",
            action_id="db_maintenance",
            phase="execute",
            authorized=True,
            detail="维护" + "x" * 300,
            result="success",
        )
    assert log.path.stat().st_size > 64 * 1024
    assert log._tail_meta()[0] == 220
    all_records = log.read_all()
    assert len(all_records) == 220
    assert log.recent(5) == list(reversed(all_records[-5:]))
    assert log.verify_chain()[0] is True

    with log.path.open("a", encoding="utf-8") as handle:
        handle.write("not-json\n")
    assert log.recent(3) == list(reversed(all_records[-3:]))
    with log.path.open("a", encoding="utf-8") as handle:
        handle.write('{"seq": 221')
    assert log.recent(3) == list(reversed(all_records[-3:]))

    huge = AuditLog(tmp_path / "huge.jsonl")
    record = {
        "seq": 7,
        "entry_hash": "b" * 64,
        "detail": "y" * 70000,
    }
    huge.path.write_text(
        json.dumps(record, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    assert huge._tail_meta() == (7, "b" * 64)
    assert huge.recent(1) == [record]


def test_parse_archive_rejects_oversized_manifest() -> None:
    """清单成员超过上限时直接拒绝，避免解压超大 JSON。"""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(MANIFEST_NAME, b"x" * (MAX_MANIFEST_BYTES + 1))
    with pytest.raises(BackupError, match="备份清单过大"):
        parse_archive(buffer.getvalue())


def _load_script(name: str):
    path = ROOT / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"_audit_{name}", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_mobile_private_key_write_restricts_permissions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """私钥原子写入并在 POSIX 下收紧为 0600，证书目录收紧为 0700。"""
    serve_mobile = _load_script("serve_mobile")
    chmod_calls: list[tuple[Path, int]] = []

    class FakeOS:
        name = "posix"
        replace = staticmethod(os.replace)

        @staticmethod
        def chmod(path, mode):
            chmod_calls.append((Path(path), mode))

    class FakeKey:
        def private_bytes(self, **_kwargs):
            return b"PEM-PRIVATE-KEY"

    monkeypatch.setattr(serve_mobile, "os", FakeOS)
    monkeypatch.setattr(
        serve_mobile,
        "_load_cryptography",
        lambda: {
            "serialization": types.SimpleNamespace(
                Encoding=types.SimpleNamespace(PEM="pem"),
                PrivateFormat=types.SimpleNamespace(PKCS8="pkcs8"),
                NoEncryption=lambda: "none",
            )
        },
    )
    target = tmp_path / "server.key"
    serve_mobile._write_private_key(target, FakeKey())
    assert target.read_bytes() == b"PEM-PRIVATE-KEY"
    assert not target.with_name("server.key.tmp").exists()
    assert (target.with_name("server.key.tmp"), 0o600) in chmod_calls

    cert_dir = tmp_path / "certs"
    monkeypatch.setattr(serve_mobile, "CERT_DIR", cert_dir)
    serve_mobile._ensure_cert_dir()
    assert cert_dir.is_dir()
    assert (cert_dir, 0o700) in chmod_calls


def test_telemetry_disabled_in_config_and_launcher(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """配置与启动器都关闭 Streamlit 使用统计。"""
    config_text = (ROOT / ".streamlit" / "config.toml").read_text(
        encoding="utf-8"
    )
    assert "[browser]" in config_text
    assert "gatherUsageStats = false" in config_text

    import mathcoach.launcher as launcher

    recorded: dict[str, list[str]] = {}
    fake_cli = types.ModuleType("streamlit.web.cli")

    def fake_main() -> int:
        recorded["argv"] = list(sys.argv)
        return 0

    fake_cli.main = fake_main  # type: ignore[attr-defined]
    fake_web = types.ModuleType("streamlit.web")
    fake_web.cli = fake_cli  # type: ignore[attr-defined]
    fake_streamlit = types.ModuleType("streamlit")
    fake_streamlit.web = fake_web  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "streamlit", fake_streamlit)
    monkeypatch.setitem(sys.modules, "streamlit.web", fake_web)
    monkeypatch.setitem(sys.modules, "streamlit.web.cli", fake_cli)
    monkeypatch.setattr(sys, "argv", ["mathcoach"])

    with pytest.raises(SystemExit) as exc_info:
        launcher.main()
    assert exc_info.value.code == 0
    assert "--browser.gatherUsageStats=false" in recorded["argv"]


def test_validate_prerequisites_diamond_scales_linearly() -> None:
    """多层菱形先修图只访问每个节点一次，不因重复路径指数膨胀。"""
    layers = 24
    prereq: dict[str, list[str]] = {}
    previous = ["n0"]
    card_ids = ["n0"]
    for layer in range(1, layers + 1):
        left, right = f"n{layer}a", f"n{layer}b"
        prereq[left] = list(previous)
        prereq[right] = list(previous)
        card_ids.extend((left, right))
        previous = [left, right]
    validate_prerequisites(prereq, card_ids)
