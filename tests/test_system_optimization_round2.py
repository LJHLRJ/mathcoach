"""系统优化第二轮回归：LLM 预算、后台自检、仓储聚合、备份回滚与本地模型加固。"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from mathcoach import llm_budget
from mathcoach.ai_practice.llm import LLMResult
from mathcoach.analytics import LLMNarrator, TemplateNarrator, build_attribution
from mathcoach.backup import (
    BackupError,
    backup_stores,
    create_backup,
    restore_backup,
)
from mathcoach.backup import service as backup_service
from mathcoach.domain.models import (
    Consent,
    Difficulty,
    ErrorType,
    Exercise,
    ExerciseKind,
    Independence,
    KnowledgeCard,
    MistakeEntry,
    Receipt,
    Stage,
)
from mathcoach.llm_budget import (
    MAX_INFLIGHT_CALLS,
    call_complete_with_budget,
    inflight_call_count,
)
from mathcoach.local_models.catalog import load_catalog
from mathcoach.local_models.manager import LocalModelManager, TaskRegistry
from mathcoach.local_models.models import (
    CAP_CHAT,
    CATEGORY_LLM,
    DownloadTask,
    LocalModelRequest,
    ModelDownloadError,
    ModelState,
)
from mathcoach.local_models.runtime import register_backend
from mathcoach.local_models.storage import load_state, save_state
from mathcoach.memory.report import build_weekly_report
from mathcoach.memory.repository import (
    InMemoryRepository,
    count_due_review_items_for,
    receipt_card_ids_for,
)
from mathcoach.memory.review_package import build_review_package
from mathcoach.memory.scheduler import build_review_pack
from mathcoach.memory.sqlite_repo import SQLiteRepository
from mathcoach.report import (
    EvidenceAnchor,
    ExplainableReport,
    ReportConclusion,
    ReportMetric,
    generate_report_narrative,
)
from mathcoach.security import self_check as sc
from mathcoach.tutor.dialog.models import FollowUpSpec
from mathcoach.tutor.dialog.wording import generate_follow_up_wording
from mathcoach.ui.snapshot import RepositorySnapshot
from mathcoach.ui.theme import THEME_CSS

ROOT = Path(__file__).resolve().parents[1]
APP_PATH = ROOT / "app.py"
NOW = datetime(2026, 12, 27, 8, 0, tzinfo=timezone.utc)
PERSISTENT = Consent(memory=True, mistake_book=True)


def _isolate_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Path:
    """把主库与全部旁路库指向临时目录。"""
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


def _receipt(
    card_id: str, exercise_id: str, created_at: datetime
) -> Receipt:
    """构造一条收据。"""
    return Receipt(
        card_id=card_id,
        stage=Stage.HIGH_SCHOOL,
        course="函数",
        exercise_type=ExerciseKind.CHOICE,
        duration_s=20,
        max_hint_level=1,
        goal="目标",
        independence=Independence.INDEPENDENT,
        created_at=created_at,
        exercise_id=exercise_id,
    )


def _mistake(
    entry_id: str,
    exercise_id: str,
    card_id: str,
    created_at: datetime,
) -> MistakeEntry:
    """构造一条错题。"""
    return MistakeEntry(
        id=entry_id,
        exercise_id=exercise_id,
        card_id=card_id,
        stage=Stage.HIGH_SCHOOL,
        course="函数",
        exercise_type=ExerciseKind.CHOICE,
        stem="题干",
        user_answer="错",
        correct_answer="A",
        error_type=ErrorType.CONCEPT,
        max_hint_level=1,
        created_at=created_at,
    )


def _cards() -> list[KnowledgeCard]:
    """构造两张含练习的卡片，供复习包选题。"""
    cards: list[KnowledgeCard] = []
    for card_index in (1, 2):
        card_id = f"card-{card_index}"
        exercises = tuple(
            Exercise(
                id=f"{card_id}-e{number}",
                card_id=card_id,
                kind=ExerciseKind.CHOICE,
                stem="题干",
                answer="A",
                solution_outline="思路",
                options=("A", "B"),
            )
            for number in (1, 2, 3)
        )
        cards.append(
            KnowledgeCard(
                id=card_id,
                name=f"卡片{card_index}",
                stage=Stage.HIGH_SCHOOL,
                course="函数",
                chapter="第一章",
                difficulty=Difficulty.BASIC,
                intuition="直觉",
                definition="定义",
                mistakes=("错",),
                example="例",
                exercises=exercises,
                source="test",
            )
        )
    return cards


def _seed_learning_repo(repository) -> None:
    """写入两份收据与三条错题（两条在本周，一条在窗口外）。"""
    repository.save_receipt(
        _receipt("card-1", "card-1-e1", NOW - timedelta(days=1)),
        "card-1-e1",
    )
    repository.save_receipt(
        _receipt("card-2", "card-2-e1", NOW - timedelta(days=2)),
        "card-2-e1",
    )
    repository.save_mistake(
        _mistake("m1", "card-1-e2", "card-1", NOW - timedelta(days=1))
    )
    repository.save_mistake(
        _mistake("m2", "card-2-e2", "card-2", NOW - timedelta(days=2))
    )
    repository.save_mistake(
        _mistake("m3", "card-1-e3", "card-1", NOW - timedelta(days=20))
    )


class _CountingRepository:
    """记录方法调用次数的代理仓储。"""

    def __init__(self, inner) -> None:
        self._inner = inner
        self.calls: list[str] = []

    def __getattr__(self, name: str):
        attribute = getattr(self._inner, name)
        if not callable(attribute):
            return attribute

        def wrapped(*args, **kwargs):
            self.calls.append(name)
            return attribute(*args, **kwargs)

        return wrapped


class _LegacyRepository:
    """只暴露全量列表读取的旧仓储替身。"""

    def __init__(self, inner) -> None:
        self._inner = inner

    def list_receipts(self, limit: int | None = 50):
        return self._inner.list_receipts(limit)

    def list_mistakes(
        self, limit: int | None = 50, include_mastered: bool = True
    ):
        return self._inner.list_mistakes(limit, include_mastered)

    def list_review_items(self):
        return self._inner.list_review_items()

    def list_mastery_history(self, card_id: str | None = None):
        return self._inner.list_mastery_history(card_id)


def _report_sample() -> ExplainableReport:
    """构造带一条结论的可解释报告。"""
    conclusion = ReportConclusion(
        id="c1",
        kind="weak_kc",
        statement="「同角平方关系」当前掌握度 20%，建议优先补强。",
        metrics=(
            ReportMetric("kc.mastery", 0.2, "概率", "同角平方关系掌握度"),
        ),
        evidence=(
            EvidenceAnchor(
                kind="mistake",
                id="m1",
                exercise_id="e1",
                card_id="c1",
                occurred_at=NOW - timedelta(days=1),
                snippet="作答错误",
            ),
        ),
    )
    return ExplainableReport(
        start=NOW - timedelta(days=7),
        end=NOW,
        conclusions=(conclusion,),
        generated_at=NOW,
    )


class _SlowClient:
    """固定延迟返回的模型客户端替身。"""

    def __init__(self, delay_s: float = 0.8) -> None:
        self.delay_s = delay_s

    def complete(self, system_prompt: str, user_prompt: str) -> str:
        time.sleep(self.delay_s)
        return "{}"


def _wait_until(predicate, timeout_s: float = 2.0) -> bool:
    """轮询等待条件成立。"""
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return predicate()


def test_llm_budget_timeout_error_and_inflight_cap(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """预算内返回、超时降级、异常记录与在途上限拒绝均按预期工作。"""
    started = time.perf_counter()
    timed_out = call_complete_with_budget(
        _SlowClient(0.8), "system", "user", budget_s=0.1
    )
    elapsed = time.perf_counter() - started
    assert timed_out.text is None
    assert timed_out.timed_out is True
    assert elapsed < 0.6
    assert _wait_until(lambda: inflight_call_count() == 0)

    class FastClient:
        def complete(self, system_prompt: str, user_prompt: str) -> str:
            return "  ok  "

    class BrokenClient:
        def complete(self, system_prompt: str, user_prompt: str) -> str:
            raise ValueError("boom")

    ok = call_complete_with_budget(FastClient(), "s", "u", budget_s=0.5)
    assert isinstance(ok, LLMResult)
    assert ok.text == "ok"
    assert ok.timed_out is False

    broken = call_complete_with_budget(BrokenClient(), "s", "u", budget_s=0.5)
    assert broken.text is None
    assert broken.error == "ValueError"

    monkeypatch.setattr(
        llm_budget, "_inflight_calls", [MAX_INFLIGHT_CALLS]
    )
    busy = call_complete_with_budget(FastClient(), "s", "u")
    assert busy.text is None
    assert busy.timed_out is True
    assert busy.error == "busy"


def test_narrative_layers_respect_shared_budget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """追问、报告叙事与归因叙事共用 1.5 秒预算并在超时后回退。"""
    monkeypatch.setattr(llm_budget, "DEFAULT_LLM_BUDGET_S", 0.1)
    slow = _SlowClient(0.8)

    spec = FollowUpSpec(
        exercise_id="ex-1",
        level=3,
        kc_ids=("kc-1",),
        expression="x+1",
        expected="2",
        facts={"step": "先求 x"},
        acceptable=("2",),
        template_prompt="x 是多少？",
        supplement_prompt="再想一想 x 是多少？",
    )
    started = time.perf_counter()
    wording, reason = generate_follow_up_wording(
        spec, supplement=False, client=slow
    )
    assert wording is None
    assert reason == "llm_unavailable"
    assert time.perf_counter() - started < 0.7

    started = time.perf_counter()
    narrative, reason = generate_report_narrative(
        _report_sample(), client=slow
    )
    assert narrative is None
    assert reason == "llm_unavailable"
    assert time.perf_counter() - started < 0.7

    exercise = Exercise(
        id="e1",
        card_id="c1",
        kind=ExerciseKind.CHOICE,
        stem="题干",
        answer="A",
        solution_outline="思路",
        options=("A", "B"),
    )
    attribution = build_attribution(
        exercise, ["SECRET"], ("step",), max_hint_level=4, attempt_count=2
    )
    narrator = LLMNarrator(slow, TemplateNarrator())
    started = time.perf_counter()
    result = narrator.narrate(attribution)
    assert result.source == "template"
    assert time.perf_counter() - started < 0.7
    assert _wait_until(lambda: inflight_call_count() == 0)


def test_background_self_check_state_transitions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """后台自检线程状态覆盖运行中、完成、跳过与失败。"""
    path = tmp_path / "settings.sqlite3"
    assert sc.save_self_check_enabled(PERSISTENT, True, path) is True
    targets = sc.SelfCheckTargets(
        scan_dirs=(tmp_path,), database_files=(), backup_dir=None
    )
    gate = threading.Event()
    release = threading.Event()

    def blocked(*_args, **_kwargs):
        gate.set()
        release.wait(2)
        return None

    monkeypatch.setattr(sc, "run_background_self_check_if_due", blocked)
    assert (
        sc.maybe_start_background_self_check(
            PERSISTENT, path, targets=targets
        )
        is True
    )
    assert gate.wait(2)
    assert sc.background_self_check_state() == "running"
    release.set()
    assert _wait_until(
        lambda: sc.background_self_check_state() == "skipped"
    )

    def failing(*_args, **_kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(sc, "run_background_self_check_if_due", failing)
    assert (
        sc.maybe_start_background_self_check(
            PERSISTENT, path, targets=targets
        )
        is True
    )
    assert _wait_until(
        lambda: sc.background_self_check_state() == "failed"
    )

    report = sc.run_self_check(targets=targets, now=NOW, trigger="background")
    monkeypatch.setattr(
        sc, "run_background_self_check_if_due", lambda *a, **k: report
    )
    assert (
        sc.maybe_start_background_self_check(
            PERSISTENT, path, targets=targets
        )
        is True
    )
    assert _wait_until(
        lambda: sc.background_self_check_state() == "completed"
    )


def test_app_self_check_notification_skips_reads_until_complete(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """后台自检运行期间与跳过后不读取报告，完成后只读取一次。"""
    db = _isolate_env(tmp_path, monkeypatch)
    assert sc.save_self_check_enabled(PERSISTENT, True, db) is True
    gate = threading.Event()
    release = threading.Event()
    real_run = sc.run_background_self_check_if_due

    def gated_run(*args, **kwargs):
        gate.set()
        release.wait(3)
        return real_run(*args, **kwargs)

    monkeypatch.setattr(sc, "run_background_self_check_if_due", gated_run)
    read_count = 0
    real_load = sc.load_last_report

    def counting_load(*args, **kwargs):
        nonlocal read_count
        read_count += 1
        return real_load(*args, **kwargs)

    monkeypatch.setattr(sc, "load_last_report", counting_load)

    at = AppTest.from_file(APP_PATH, default_timeout=30)
    at.run()
    assert not at.exception
    assert gate.wait(3)
    assert at.session_state["_self_check_bg_started"] is True
    assert read_count == 0

    at.run()
    assert not at.exception
    assert read_count == 0
    assert not at.session_state.get("_self_check_bg_notified")

    release.set()
    assert _wait_until(
        lambda: sc.background_self_check_state() == "completed"
    )
    at.run()
    assert not at.exception
    assert at.session_state["_self_check_bg_notified"] is True
    assert read_count == 1

    at.run()
    assert read_count == 1


def test_app_self_check_notification_stops_after_skip(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """后台自检线程跳过时不再轮询报告。"""
    skip_dir = tmp_path / "skip"
    skip_dir.mkdir()
    db = _isolate_env(skip_dir, monkeypatch)
    assert sc.save_self_check_enabled(PERSISTENT, True, db) is True
    monkeypatch.setattr(
        sc, "run_background_self_check_if_due", lambda *a, **k: None
    )
    read_count = 0
    real_load = sc.load_last_report

    def counting_load(*args, **kwargs):
        nonlocal read_count
        read_count += 1
        return real_load(*args, **kwargs)

    monkeypatch.setattr(sc, "load_last_report", counting_load)
    at = AppTest.from_file(APP_PATH, default_timeout=30)
    at.run()
    assert not at.exception
    assert _wait_until(
        lambda: sc.background_self_check_state() == "skipped"
    )
    at.run()
    assert not at.exception
    assert at.session_state["_self_check_bg_notified"] is True
    assert read_count == 0


def test_repository_targeted_aggregates_match_both_backends(
    tmp_path: Path,
) -> None:
    """收据卡片集合与到期复习计数在内存、SQLite 与旧仓储回退下一致。"""
    memory = InMemoryRepository()
    sqlite_repo = SQLiteRepository(tmp_path / "parity.sqlite3")
    try:
        for repository in (memory, sqlite_repo):
            _seed_learning_repo(repository)
        for repository in (memory, sqlite_repo):
            assert receipt_card_ids_for(repository) == {"card-1", "card-2"}
            assert count_due_review_items_for(
                repository, NOW - timedelta(days=10)
            ) == 1
            assert count_due_review_items_for(
                repository, NOW + timedelta(days=1)
            ) == 3
        legacy = _LegacyRepository(sqlite_repo)
        assert receipt_card_ids_for(legacy) == {"card-1", "card-2"}
        assert count_due_review_items_for(
            legacy, NOW - timedelta(days=10)
        ) == 1
        report_memory = build_weekly_report(memory, NOW)
        report_sqlite = build_weekly_report(sqlite_repo, NOW)
        report_legacy = build_weekly_report(legacy, NOW)
        for field in (
            "start",
            "end",
            "receipts",
            "independent",
            "mistakes",
            "due_today",
            "average_hint_level",
            "daily_receipts",
            "top_errors",
            "trend",
        ):
            assert getattr(report_memory, field) == getattr(
                report_sqlite, field
            )
            assert getattr(report_sqlite, field) == getattr(
                report_legacy, field
            )
        assert report_sqlite.mistakes == 2
        assert report_sqlite.due_today == 3
    finally:
        sqlite_repo.close()


def test_weekly_report_and_review_package_reduce_full_table_reads(
    tmp_path: Path,
) -> None:
    """周报与复习包合并重复全表读取并优先使用定向聚合。"""
    inner = InMemoryRepository()
    _seed_learning_repo(inner)
    counting = _CountingRepository(inner)
    report = build_weekly_report(counting, NOW)
    assert report.mistakes == 2
    assert counting.calls.count("list_receipts") == 1
    assert counting.calls.count("list_mistakes") == 1
    assert counting.calls.count("count_due_review_items") == 1
    assert counting.calls.count("list_review_items") == 0
    assert counting.calls.count("list_mastery_history") == 1

    legacy_counting = _CountingRepository(_LegacyRepository(inner))
    legacy_report = build_weekly_report(legacy_counting, NOW)
    assert legacy_report.due_today == report.due_today
    assert legacy_counting.calls.count("list_mistakes") == 1
    assert legacy_counting.calls.count("list_review_items") == 1

    cards = _cards()
    package_counting = _CountingRepository(inner)
    package = build_review_package(
        package_counting,
        cards,
        NOW,
        count=5,
        priority_card_ids={"card-1"},
    )
    assert package.questions
    assert package_counting.calls.count("list_review_items") == 1
    assert package_counting.calls.count("list_mistakes") == 1
    assert package_counting.calls.count("receipt_card_ids") == 1
    assert package_counting.calls.count("list_receipts") == 0

    legacy_package_counting = _CountingRepository(_LegacyRepository(inner))
    legacy_package = build_review_package(
        legacy_package_counting,
        cards,
        NOW,
        count=5,
        priority_card_ids={"card-1"},
    )
    assert [item.exercise.id for item in legacy_package.questions] == [
        item.exercise.id for item in package.questions
    ]
    assert legacy_package_counting.calls.count("list_review_items") == 1
    assert legacy_package_counting.calls.count("list_mistakes") == 1
    assert legacy_package_counting.calls.count("list_receipts") == 1

    pack_counting = _CountingRepository(inner)
    items = inner.list_review_items()
    pack = build_review_pack(
        pack_counting,
        cards,
        NOW,
        {"card-1"},
        5,
        new_ratio=0,
        review_items=items,
    )
    assert pack
    assert pack_counting.calls.count("list_review_items") == 0


def test_snapshot_loads_collections_lazily() -> None:
    """快照仅在首次访问对应集合时读取，未用到的集合不触发查询。"""

    class _Repo:
        def __init__(self) -> None:
            self.calls: list[str] = []

        def list_receipts(self, limit: int | None = 50):
            self.calls.append("receipts")
            return []

        def list_mistakes(
            self, limit: int | None = 50, include_mastered: bool = True
        ):
            self.calls.append("mistakes")
            return []

        def list_review_items(self):
            self.calls.append("review")
            return []

    repo = _Repo()
    snapshot = RepositorySnapshot(repo)
    assert repo.calls == []
    assert snapshot.list_mistakes(limit=None) == []
    assert repo.calls == ["mistakes"]
    snapshot.list_mistakes(include_mastered=False)
    snapshot.list_review_items()
    snapshot.list_review_items()
    assert repo.calls == ["mistakes", "review"]
    snapshot.list_receipts(limit=None)
    assert repo.calls == ["mistakes", "review", "receipts"]


def _write_sidecar(path: Path, note: str) -> None:
    """写入一个带单条记录的旁路 SQLite 库。"""
    connection = sqlite3.connect(str(path))
    try:
        connection.execute(
            "CREATE TABLE IF NOT EXISTS step_runs "
            "(id TEXT PRIMARY KEY, note TEXT NOT NULL)"
        )
        connection.execute(
            "INSERT INTO step_runs(id, note) VALUES ('run-1', ?) "
            "ON CONFLICT(id) DO UPDATE SET note = excluded.note",
            (note,),
        )
        connection.commit()
    finally:
        connection.close()


def _step_note(path: Path) -> str:
    """读取旁路库记录值。"""
    connection = sqlite3.connect(str(path))
    try:
        row = connection.execute(
            "SELECT note FROM step_runs WHERE id = 'run-1'"
        ).fetchone()
        return str(row[0]) if row else ""
    finally:
        connection.close()


def _add_receipt(path: Path, index: int) -> None:
    """向主库追加一条收据。"""
    repository = SQLiteRepository(path)
    try:
        repository.save_receipt(
            _receipt("card-1", f"ex-{index}", NOW), f"ex-{index}"
        )
    finally:
        repository.close()


def _receipt_count(path: Path) -> int:
    """读取主库收据数量。"""
    repository = SQLiteRepository(path)
    try:
        return len(repository.list_receipts(limit=None))
    finally:
        repository.close()


def test_restore_failure_rolls_back_modified_databases(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """恢复中途替换失败时，已改动与已移除的数据库全部回滚。"""
    sidecar_keys = (
        "steps",
        "dialog",
        "recall",
        "kc",
        "representation",
        "scratch",
        "study",
    )
    overrides = {key: tmp_path / f"{key}.sqlite3" for key in sidecar_keys}
    stores = backup_stores(overrides, main_path=tmp_path / "main.sqlite3")
    by_key = {store.key: store for store in stores}
    main = by_key["main"].path
    steps = by_key["steps"].path
    study = by_key["study"].path
    scratch = by_key["scratch"].path
    _add_receipt(main, 1)
    _write_sidecar(steps, "before")
    _write_sidecar(study, "study-before")
    backup_path = tmp_path / "snapshot.mcbak"
    create_backup(backup_path, stores=stores, now=NOW)

    _add_receipt(main, 2)
    _write_sidecar(steps, "after")
    _write_sidecar(study, "study-after")
    _write_sidecar(scratch, "new-sidecar")
    assert _receipt_count(main) == 2

    original_replace = backup_service._replace_with_file

    def failing_replace(source: Path, target: Path) -> None:
        if Path(target) == study and "rollback" not in Path(source).parts:
            raise OSError("locked")
        original_replace(source, target)

    monkeypatch.setattr(
        backup_service, "_replace_with_file", failing_replace
    )
    with pytest.raises(BackupError, match="已自动回滚"):
        restore_backup(
            backup_path, stores=stores, auto_backup=False, now=NOW
        )
    assert _receipt_count(main) == 2
    assert _step_note(steps) == "after"
    assert _step_note(study) == "study-after"
    assert _step_note(scratch) == "new-sidecar"


def test_task_registry_reserve_is_atomic() -> None:
    """同一版本并发登记下载任务时只允许一个成功。"""
    registry = TaskRegistry()
    barrier = threading.Barrier(6)
    results: list[str] = []
    lock = threading.Lock()

    def worker(index: int) -> None:
        barrier.wait()
        task = DownloadTask(id=f"t{index}", version_id="v1")
        try:
            registry.reserve(task)
            outcome = "ok"
        except ModelDownloadError:
            outcome = "rejected"
        with lock:
            results.append(outcome)

    threads = [
        threading.Thread(target=worker, args=(index,))
        for index in range(6)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=3)
    assert results.count("ok") == 1
    assert results.count("rejected") == 5


def test_save_state_concurrent_writers_keep_valid_json(
    tmp_path: Path,
) -> None:
    """并发写入状态文件时不会互相覆盖临时文件，最终 JSON 可正常读取。"""
    path = tmp_path / "state.json"
    errors: list[Exception] = []

    def writer(index: int) -> None:
        try:
            for round_no in range(5):
                save_state(
                    ModelState(feature_enabled=bool((index + round_no) % 2)),
                    path,
                )
        except Exception as exc:  # 收集线程异常供断言
            errors.append(exc)

    threads = [
        threading.Thread(target=writer, args=(index,))
        for index in range(8)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)
    assert errors == []
    loaded = load_state(path)
    assert isinstance(loaded.feature_enabled, bool)
    assert [item.name for item in tmp_path.iterdir()] == ["state.json"]


def _write_friendly_catalog(path: Path, fixture: Path) -> Path:
    """写入使用本地 file 下载源的单系列扩展清单。"""
    payload = fixture.read_bytes()
    digest = hashlib.sha256(payload).hexdigest()
    data = {
        "families": [
            {
                "id": "friendly",
                "name": "Friendly",
                "category": CATEGORY_LLM,
                "publisher": "Test",
                "license": "MIT",
                "capabilities": [CAP_CHAT],
                "adapter": "unused",
                "runtime_hint": "",
                "description": "",
                "versions": [
                    {
                        "id": "friendly:1-0",
                        "version": "1.0",
                        "artifacts": [
                            {
                                "filename": "model.bin",
                                "url": fixture.as_uri(),
                                "size_bytes": len(payload),
                                "sha256": digest,
                            }
                        ],
                    }
                ],
            }
        ]
    }
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_local_model_errors_are_friendly(tmp_path: Path) -> None:
    """下载与调用遇到未预期异常时不暴露异常类名与内部细节。"""
    fixture = tmp_path / "fixture.bin"
    fixture.write_bytes(b"weights")
    catalog_path = _write_friendly_catalog(
        tmp_path / "catalog.json", fixture
    )
    manager = LocalModelManager(
        state_path=tmp_path / "state.json",
        models_root=tmp_path / "models",
        catalog=load_catalog(extra_paths=[catalog_path]),
    )
    manager.set_feature_enabled(True)

    class _ExplodingDownloader:
        def download(self, version, destination, progress, cancel):
            raise RuntimeError("secret-detail-123")

    failed = manager.start_download(
        "friendly:1-0",
        background=False,
        downloader=_ExplodingDownloader(),
    )
    assert failed.status == "failed"
    assert "RuntimeError" not in failed.error
    assert "secret-detail-123" not in failed.error
    assert "请检查" in failed.error

    completed = manager.start_download("friendly:1-0", background=False)
    assert completed.status == "completed", completed.error
    manager.enable("friendly:1-0")

    class _ExplodingBackend:
        adapter_id = "round2_explode"

        def invoke(self, context, request):
            raise RuntimeError("backend-secret-detail")

    register_backend("round2_explode", _ExplodingBackend, replace=True)
    manager.set_backend_config(
        "friendly:1-0", {"adapter": "round2_explode"}
    )
    response = manager.invoke(
        "friendly:1-0", LocalModelRequest(CAP_CHAT, {"prompt": "hi"})
    )
    assert response.ok is False
    assert "RuntimeError" not in response.error
    assert "backend-secret-detail" not in response.error
    assert "请检查" in response.error


def test_onboarding_renders_single_dismiss_button() -> None:
    """新手引导只保留一个关闭按钮。"""
    script = """
from mathcoach.domain.models import Consent
from mathcoach.ui import onboarding
import streamlit as st

st.session_state[onboarding.SESSION_COMPLETED] = True
onboarding.render_onboarding(
    Consent(memory=False, mistake_book=False), had_history=False
)
"""
    at = AppTest.from_string(script)
    at.run()
    assert not at.exception
    assert [button.label for button in at.button] == ["知道了"]
    assert any("新手引导" in markdown.value for markdown in at.markdown)


def test_theme_exposes_keyboard_focus_styles() -> None:
    """主题包含键盘焦点可见样式，并保留减少动效媒体查询。"""
    assert ":focus-visible" in THEME_CSS
    assert "prefers-reduced-motion" in THEME_CSS


def test_self_check_ui_hides_exception_details() -> None:
    """自检执行失败时展示可操作提示，不暴露异常类名与内部信息。"""
    script = """
from mathcoach.domain.models import Consent
from mathcoach.ui import security_self_check as ui_sc

original = ui_sc.record_manual_self_check

def boom(*args, **kwargs):
    raise RuntimeError("internal-detail-xyz")

ui_sc.record_manual_self_check = boom
try:
    ui_sc.render_security_self_check_section(
        Consent(memory=False, mistake_book=False)
    )
finally:
    ui_sc.record_manual_self_check = original
"""
    at = AppTest.from_string(script, default_timeout=15)
    at.run()
    assert not at.exception
    next(
        button
        for button in at.button
        if button.label == "立即执行本应用自检"
    ).click().run()
    assert not at.exception
    errors = [item.value for item in at.error]
    assert any("自检失败" in value for value in errors)
    assert not any("RuntimeError" in value for value in errors)
    assert not any("internal-detail-xyz" in value for value in errors)


def test_ui_error_copy_does_not_embed_exception_class_names() -> None:
    """界面层源码不再把异常类名拼入可见错误文案。"""
    for relative in (
        "app.py",
        "mathcoach/ui/security_self_check.py",
        "mathcoach/ui/exam_page.py",
    ):
        source = (ROOT / relative).read_text(encoding="utf-8")
        assert "type(exc).__name__" not in source, relative
