"""数据聚合与性能基准：定向仓储查询（OPT-12）与学习指标 SQL 聚合（OPT-17）。"""
from __future__ import annotations

import sqlite3
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

from mathcoach.domain.knowledge_tree import load_knowledge_tree
from mathcoach.domain.models import (
    ErrorType,
    ExerciseKind,
    Independence,
    MistakeEntry,
    Receipt,
    ReviewState,
    Stage,
)
from mathcoach.memory.repository import (
    CardPracticeCounts,
    InMemoryRepository,
    ReceiptTotals,
    card_practice_counts_for,
    practice_counts_by_card_for,
    receipt_totals_for,
)
from mathcoach.memory.sqlite_repo import SQLiteRepository
from mathcoach.study import metrics as metrics_module
from mathcoach.study import store as study_store_module
from mathcoach.study.metrics import build_study_metrics
from mathcoach.study.store import (
    AIPaperAttemptRecord,
    AIPaperRecord,
    InMemoryStudyStore,
    StudyStore,
    TutorEvent,
)
from mathcoach.ui.knowledge_browser import learning_status_for
from mathcoach.ui.snapshot import RepositorySnapshot

NOW = datetime(2026, 12, 25, 9, 0, tzinfo=timezone.utc)
SECTIONS = ("explain", "concept", "example")


class _LegacyOnlyRepository:
    """只暴露旧仓储接口的包装，用于验证定向查询的兼容回退。"""

    def __init__(self, inner: object) -> None:
        self._inner = inner

    def list_receipts(self, limit: int | None = 50):
        return self._inner.list_receipts(limit)

    def list_mistakes(
        self, limit: int | None = 50, include_mastered: bool = True
    ):
        return self._inner.list_mistakes(limit, include_mastered)

    def list_review_items(self):
        return self._inner.list_review_items()

    def get_mastery(self, card_id: str):
        return self._inner.get_mastery(card_id)


class _LegacyOnlyStore:
    """只暴露列举接口的存储包装，用于验证指标聚合的兼容回退。"""

    def __init__(self, inner: object) -> None:
        self._inner = inner

    def list_progress(self):
        return self._inner.list_progress()

    def list_doubts(
        self,
        card_id: str | None = None,
        *,
        include_resolved: bool = True,
    ):
        return self._inner.list_doubts(
            card_id, include_resolved=include_resolved
        )

    def list_papers(self, limit: int = 20):
        return self._inner.list_papers(limit)

    def list_paper_attempts(
        self, paper_id: str | None = None, limit: int = 200
    ):
        return self._inner.list_paper_attempts(paper_id, limit=limit)

    def list_tutor_events(
        self,
        card_id: str | None = None,
        *,
        kind: str | None = None,
        limit: int = 200,
    ):
        return self._inner.list_tutor_events(
            card_id, kind=kind, limit=limit
        )


def _receipt(card_id: str, index: int, *, duration_s: int = 20) -> Receipt:
    return Receipt(
        id=f"receipt-{index}",
        exercise_id=f"exercise-{index}",
        card_id=card_id,
        stage=Stage.HIGH_SCHOOL,
        course="函数",
        exercise_type=ExerciseKind.CHOICE,
        duration_s=duration_s,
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


def _legacy_practice_counts(repository: object) -> dict[str, CardPracticeCounts]:
    receipts = repository.list_receipts(limit=None)
    mistakes = repository.list_mistakes(limit=None)
    receipt_counts = Counter(item.card_id for item in receipts)
    mistake_counts = Counter(item.card_id for item in mistakes)
    pending_counts = Counter(
        item.card_id
        for item in mistakes
        if item.review_state is not ReviewState.MASTERED
    )
    return {
        card_id: CardPracticeCounts(
            receipt_count=receipt_counts.get(card_id, 0),
            mistake_count=mistake_counts.get(card_id, 0),
            pending_review=pending_counts.get(card_id, 0),
        )
        for card_id in sorted(set(receipt_counts) | set(mistake_counts))
    }


def _legacy_receipt_totals(repository: object) -> ReceiptTotals:
    receipts = repository.list_receipts(limit=None)
    return ReceiptTotals(
        count=len(receipts),
        duration_s=sum(
            max(0, int(item.duration_s)) for item in receipts
        ),
    )


def _seed_small_repository(repository: object) -> None:
    card_ids = ("hs-analytic-001", "hs-set-001", "hs-analytic-002")
    for index, card_id in enumerate(
        (
            card_ids[0],
            card_ids[0],
            card_ids[1],
            card_ids[0],
        )
    ):
        receipt = _receipt(card_id, index, duration_s=15 + index * 5)
        repository.save_receipt(receipt, receipt.exercise_id)
    repository.save_mistake(_mistake(card_ids[0], 1))
    mastered = repository.save_mistake(_mistake(card_ids[2], 2))
    assert mastered.review_state is ReviewState.UNREVIEWED
    repository.record_review("wrong-2", True, NOW)
    updated = repository.record_review("wrong-2", True, NOW + timedelta(days=1))
    assert updated is not None and updated.review_state is ReviewState.MASTERED


def test_repository_targeted_counts_match_full_scan_for_both_backends(
    tmp_path,
) -> None:
    """SQLite 与内存仓储的定向计数与旧全量过滤逐项等价。"""
    memory = InMemoryRepository()
    sqlite_repo = SQLiteRepository(tmp_path / "counts.sqlite3")
    try:
        for repository in (memory, sqlite_repo):
            _seed_small_repository(repository)
            expected = _legacy_practice_counts(repository)
            assert repository.practice_counts_by_card() == expected
            for card_id in (*expected, "hs-analytic-003"):
                assert repository.card_practice_counts(
                    card_id
                ) == expected.get(card_id, CardPracticeCounts())
            assert repository.receipt_totals() == _legacy_receipt_totals(
                repository
            )
    finally:
        sqlite_repo.close()


def test_targeted_query_helpers_fall_back_for_legacy_repositories(
    tmp_path,
) -> None:
    """未实现定向方法的旧仓储通过辅助函数回退，且结果与定向查询一致。"""
    sqlite_repo = SQLiteRepository(tmp_path / "fallback.sqlite3")
    try:
        _seed_small_repository(sqlite_repo)
        legacy = _LegacyOnlyRepository(sqlite_repo)
        snapshot = RepositorySnapshot(legacy)
        for card_id in ("hs-analytic-001", "hs-set-001", "hs-analytic-002"):
            expected = sqlite_repo.card_practice_counts(card_id)
            assert card_practice_counts_for(legacy, card_id) == expected
            assert card_practice_counts_for(snapshot, card_id) == expected
        assert practice_counts_by_card_for(
            legacy
        ) == sqlite_repo.practice_counts_by_card()
        assert practice_counts_by_card_for(
            snapshot
        ) == sqlite_repo.practice_counts_by_card()
        assert receipt_totals_for(legacy) == sqlite_repo.receipt_totals()
        assert receipt_totals_for(snapshot) == sqlite_repo.receipt_totals()
        live_snapshot = RepositorySnapshot(sqlite_repo)
        assert practice_counts_by_card_for(
            live_snapshot
        ) == sqlite_repo.practice_counts_by_card()
        assert card_practice_counts_for(
            live_snapshot, "hs-analytic-001"
        ) == sqlite_repo.card_practice_counts("hs-analytic-001")
    finally:
        sqlite_repo.close()


def test_learning_status_uses_targeted_counts_without_behavior_change(
    tmp_path,
) -> None:
    """知识点闭环状态与旧全量过滤结果一致，不改变展示字段。"""
    sqlite_repo = SQLiteRepository(tmp_path / "status.sqlite3")
    try:
        _seed_small_repository(sqlite_repo)
        tree = load_knowledge_tree()
        legacy = _LegacyOnlyRepository(sqlite_repo)
        for card_id in ("hs-analytic-001", "hs-set-001", "hs-analytic-002"):
            targeted = learning_status_for(sqlite_repo, card_id, tree)
            fallback = learning_status_for(legacy, card_id, tree)
            assert targeted == fallback
        status = learning_status_for(
            sqlite_repo, "hs-analytic-001", tree
        )
        assert status.receipt_count == 3
        assert status.mistake_count == 1
        assert status.pending_review == 1
        mastered_status = learning_status_for(
            sqlite_repo, "hs-analytic-002", tree
        )
        assert mastered_status.mistake_count == 1
        assert mastered_status.pending_review == 0
    finally:
        sqlite_repo.close()


def _seed_large_repository(
    path: Path, *, cards: int, receipt_total: int, mistake_total: int
) -> None:
    repository = SQLiteRepository(path)
    repository.close()
    connection = sqlite3.connect(path)
    try:
        connection.executemany(
            """
            INSERT INTO receipts(
                id, exercise_id, card_id, stage, course, exercise_type,
                duration_s, max_hint_level, restatement_quality, goal,
                independence, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                (
                    f"receipt-{index}",
                    f"receipt-exercise-{index}",
                    f"card-{index % cards:03d}",
                    Stage.HIGH_SCHOOL.value,
                    "函数",
                    ExerciseKind.CHOICE.value,
                    index % 45,
                    index % 6,
                    None,
                    "巩固",
                    Independence.INDEPENDENT.value
                    if index % 3
                    else Independence.SEMI_INDEPENDENT.value,
                    (NOW + timedelta(seconds=index)).isoformat(),
                )
                for index in range(receipt_total)
            ),
        )
        states = (
            ReviewState.UNREVIEWED,
            ReviewState.REVIEWING,
            ReviewState.MASTERED,
        )
        connection.executemany(
            """
            INSERT INTO mistakes(
                id, exercise_id, card_id, stage, course, exercise_type,
                stem, user_answer, correct_answer, error_type,
                max_hint_level, created_at, review_state
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                (
                    f"mistake-{index}",
                    f"mistake-exercise-{index}",
                    f"card-{(index * 7) % cards:03d}",
                    Stage.HIGH_SCHOOL.value,
                    "函数",
                    ExerciseKind.FILL.value,
                    "题干",
                    "作答",
                    "答案",
                    ErrorType.CALCULATION.value,
                    index % 3,
                    (NOW + timedelta(seconds=index)).isoformat(),
                    states[index % 3].value,
                )
                for index in range(mistake_total)
            ),
        )
        connection.commit()
    finally:
        connection.close()


def test_targeted_practice_counts_scale_for_10k_rows(tmp_path) -> None:
    """1 万收据 + 1 万错题样例：定向索引查询显著快于旧全量加载。"""
    path = tmp_path / "scale.sqlite3"
    _seed_large_repository(
        path, cards=122, receipt_total=10000, mistake_total=10000
    )
    repository = SQLiteRepository(path)
    try:
        started = time.perf_counter()
        legacy = _legacy_practice_counts(repository)
        legacy_elapsed = time.perf_counter() - started
        started = time.perf_counter()
        targeted = repository.practice_counts_by_card()
        targeted_elapsed = time.perf_counter() - started
        assert targeted == legacy
        assert targeted_elapsed < legacy_elapsed * 0.1

        single_started = time.perf_counter()
        single = repository.card_practice_counts("card-000")
        single_elapsed = time.perf_counter() - single_started
        assert single == legacy["card-000"]
        assert single_elapsed < legacy_elapsed * 0.1
    finally:
        repository.close()


def _populate_study_store(store: object) -> None:
    for card_index, card_id in enumerate(("card-a", "card-b")):
        for section_index, section in enumerate(SECTIONS):
            store.mark_section_viewed(
                card_id,
                section,
                duration_s=card_index * 5 + section_index + 1,
                when=NOW + timedelta(minutes=card_index, seconds=section_index),
            )
    store.mark_section_viewed("card-c", "explain", duration_s=4, when=NOW)
    store.mark_section_viewed("card-c", "concept", duration_s=6, when=NOW)
    store.mark_section_viewed("card-d", "explain", duration_s=9, when=NOW)
    store.mark_section_viewed("card-d", "explain", duration_s=3, when=NOW)
    store.add_doubt("card-a", "explain", "疑问一", when=NOW)
    store.add_doubt("card-b", "concept", "疑问二", when=NOW)
    resolved = store.add_doubt("card-c", "example", "疑问三", when=NOW)
    store.resolve_doubt(resolved.id, when=NOW)

    store.save_paper(AIPaperRecord("paper-1", NOW, {"id": "paper-1"}))
    store.save_paper(
        AIPaperRecord(
            "paper-2", NOW + timedelta(minutes=1), {"id": "paper-2"}
        )
    )
    store.record_paper_attempts(
        [
            AIPaperAttemptRecord(
                id=f"attempt-{index}",
                paper_id="paper-1" if index < 2 else "paper-2",
                card_id="card-a",
                exercise_id=f"exercise-{index}",
                correct=index in {0, 2, 3},
                user_answer="作答",
                expected_answer="答案",
                error_type="" if index in {0, 2, 3} else "计算失误",
                explanation="",
                duration_s=(0, 12, 7, 5)[index],
                max_hint_level=index % 2,
                created_at=NOW + timedelta(seconds=index),
            )
            for index in range(4)
        ]
    )
    for index, (kind, latency) in enumerate(
        (
            ("hint", 12),
            ("question", 18),
            ("hint", 0),
            ("other", 30),
            ("question", 6),
        )
    ):
        store.record_tutor_event(
            TutorEvent(
                id=f"event-{index}",
                kind=kind,
                card_id="card-a",
                exercise_id=f"exercise-{index}",
                paper_id="paper-1",
                level=1,
                question="怎么想？",
                answer="按步骤来",
                source="local",
                latency_ms=latency,
                created_at=NOW + timedelta(seconds=index),
            )
        )


def test_build_study_metrics_matches_legacy_aggregation_and_expected_values(
    tmp_path,
) -> None:
    """SQL 聚合与内存实现、旧全量汇总逐项一致，且兼容回退包装。"""
    memory_store = InMemoryStudyStore()
    _populate_study_store(memory_store)
    sqlite_store = StudyStore(tmp_path / "study.sqlite3")
    try:
        _populate_study_store(sqlite_store)
        # 最新一条损坏 JSON 练习卷应被 list_papers 与 SQL 聚合同样忽略
        connection = sqlite3.connect(sqlite_store.path)
        try:
            connection.execute(
                "INSERT INTO ai_papers(id, created_at, payload) VALUES (?, ?, ?)",
                ("paper-broken", "2099-01-01T00:00:00+00:00", "{broken"),
            )
            connection.commit()
        finally:
            connection.close()

        memory_repo = InMemoryRepository()
        _seed_small_repository(memory_repo)
        sqlite_repo = SQLiteRepository(tmp_path / "practice.sqlite3")
        try:
            _seed_small_repository(sqlite_repo)
            expected = build_study_metrics(
                _LegacyOnlyStore(sqlite_store), sqlite_repo
            )
            assert (
                expected.learning_cards_completed == 2
                and expected.learning_sections_viewed == 9
                and expected.learning_duration_s == 46
            )
            assert expected.doubts_total == 3 and expected.doubts_open == 2
            assert expected.ai_papers_created == 2
            assert expected.ai_questions_attempted == 4
            assert expected.ai_correct == 3
            assert expected.ai_accuracy == 0.75
            assert expected.ai_duration_s == 24
            assert expected.ai_hint_count == 2
            assert expected.ai_question_count == 2
            assert expected.ai_avg_latency_ms == 13.2
            assert expected.practice_receipts == 4
            assert expected.practice_duration_s == 90

            assert build_study_metrics(sqlite_store, sqlite_repo) == expected
            assert (
                build_study_metrics(memory_store, memory_repo) == expected
            )
            aggregate = sqlite_store.study_metrics_aggregate()
            legacy_aggregate = metrics_module._aggregate_from_lists(
                _LegacyOnlyStore(sqlite_store)
            )
            assert aggregate == legacy_aggregate
            assert aggregate.ai_avg_latency_ms == 13.2
        finally:
            sqlite_repo.close()
    finally:
        sqlite_store.close()


def test_study_aggregate_respects_legacy_row_windows(
    tmp_path, monkeypatch
) -> None:
    """聚合在超过旧接口窗口上限时只统计最新 N 条，与列举接口等价。"""
    store = StudyStore(tmp_path / "windows.sqlite3")
    try:
        for index in range(4):
            store.save_paper(
                AIPaperRecord(
                    f"paper-{index}",
                    NOW + timedelta(seconds=index),
                    {"index": index},
                )
            )
        store.record_paper_attempts(
            [
                AIPaperAttemptRecord(
                    id=f"attempt-{index}",
                    paper_id=f"paper-{index % 2}",
                    card_id="card-a",
                    exercise_id=f"exercise-{index}",
                    correct=index % 2 == 0,
                    user_answer="作答",
                    expected_answer="答案",
                    error_type="",
                    explanation="",
                    duration_s=index,
                    max_hint_level=0,
                    created_at=NOW + timedelta(seconds=index),
                )
                for index in range(6)
            ]
        )
        for index, kind in enumerate(
            ("hint", "question", "other", "hint", "question", "hint", "other")
        ):
            store.record_tutor_event(
                TutorEvent(
                    id=f"event-{index}",
                    kind=kind,
                    card_id="card-a",
                    exercise_id="exercise-0",
                    paper_id="paper-0",
                    level=0,
                    question="",
                    answer="",
                    source="local",
                    latency_ms=index,
                    created_at=NOW + timedelta(seconds=index),
                )
            )
        monkeypatch.setattr(
            study_store_module, "STUDY_METRICS_PAPER_LIMIT", 2
        )
        monkeypatch.setattr(
            study_store_module, "STUDY_METRICS_ATTEMPT_LIMIT", 4
        )
        monkeypatch.setattr(
            study_store_module, "STUDY_METRICS_EVENT_LIMIT", 5
        )

        aggregate = store.study_metrics_aggregate()
        expected_attempts = store.list_paper_attempts(limit=4)
        expected_events = store.list_tutor_events(limit=5)
        assert aggregate.ai_papers_created == 2
        assert aggregate.ai_questions_attempted == len(expected_attempts) == 4
        assert aggregate.ai_correct == sum(
            item.correct for item in expected_attempts
        )
        assert aggregate.ai_duration_s == sum(
            item.duration_s for item in expected_attempts
        )
        assert aggregate.ai_hint_count == sum(
            item.kind == "hint" for item in expected_events
        )
        assert aggregate.ai_question_count == sum(
            item.kind == "question" for item in expected_events
        )
        assert aggregate.ai_latency_sum_ms == sum(
            item.latency_ms for item in expected_events
        )
        assert aggregate.ai_latency_event_count == len(expected_events)
    finally:
        store.close()


def test_study_metrics_sql_aggregation_scales_for_100k_rows(tmp_path) -> None:
    """10 万作答 + 10 万事件：SQL 聚合相比旧全量列举显著降耗。"""
    path = tmp_path / "study-100k.sqlite3"
    initial = StudyStore(path)
    initial.close()
    connection = sqlite3.connect(path)
    try:
        timestamp = NOW.isoformat()
        connection.executemany(
            """
            INSERT INTO ai_attempts(
                id, paper_id, card_id, exercise_id, correct,
                user_answer, expected_answer, error_type, explanation,
                duration_s, max_hint_level, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                (
                    f"attempt-{index}",
                    f"paper-{index % 100}",
                    f"card-{index % 50}",
                    f"exercise-{index % 200}",
                    index % 2,
                    "作答",
                    "答案",
                    "计算失误" if index % 3 else "",
                    "",
                    index % 30,
                    index % 4,
                    timestamp,
                )
                for index in range(100000)
            ),
        )
        kinds = ("hint", "question", "other")
        connection.executemany(
            """
            INSERT INTO ai_tutor_events(
                id, kind, card_id, exercise_id, paper_id, level,
                question, answer, source, latency_ms, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                (
                    f"event-{index}",
                    kinds[index % 3],
                    f"card-{index % 50}",
                    f"exercise-{index % 200}",
                    f"paper-{index % 100}",
                    index % 3,
                    "问题",
                    "回答",
                    "local",
                    10 + (index % 30),
                    timestamp,
                )
                for index in range(100000)
            ),
        )
        connection.commit()
    finally:
        connection.close()

    store = StudyStore(path)
    try:
        started = time.perf_counter()
        legacy = build_study_metrics(_LegacyOnlyStore(store))
        legacy_elapsed = time.perf_counter() - started
        started = time.perf_counter()
        aggregated = build_study_metrics(store)
        aggregate_elapsed = time.perf_counter() - started

        assert aggregated == legacy
        assert aggregated.ai_questions_attempted == 100000
        assert aggregated.ai_correct == 50000
        assert aggregated.ai_hint_count == 33334
        assert aggregated.ai_question_count == 33333
        assert aggregated.ai_avg_latency_ms == 24.499
        assert aggregate_elapsed < legacy_elapsed * 0.1
    finally:
        store.close()
