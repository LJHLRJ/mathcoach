"""模拟考试核心：组卷范围、计时、交卷报告、超时、快照与错题回写。"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from mathcoach.content.loader import load_content
from mathcoach.domain.models import Consent
from mathcoach.exam import (
    ExamError,
    build_exam_report,
    build_exam_state,
    current_exam_question,
    exam_answered_count,
    exam_remaining_seconds,
    exam_state_from_snapshot,
    exam_state_to_snapshot,
    exam_time_is_up,
    record_exam_result,
    set_exam_answer,
    submit_exam,
)
from mathcoach.memory.repository import InMemoryRepository
from mathcoach.study.store import InMemoryStudyStore

ROOT = Path(__file__).resolve().parents[1]
CONTENT_ROOT = ROOT / "content"
NOW = datetime(2026, 12, 26, 8, 0, tzinfo=timezone.utc)


def _cards():
    """加载真实知识点卡。"""
    cards, result = load_content(CONTENT_ROOT, strict=False)
    assert result.ok
    return cards


def _wrong_answer(question) -> str:
    """构造一道必然判错的作答。"""
    if question.kind.value == "choice" and question.options:
        for option in question.options:
            if option != question.answer:
                return option
    return "___wrong_answer___"


def test_build_exam_state_filters_scope_and_is_deterministic():
    """组卷按学段与知识点筛选，同种子结果稳定并拒绝非法参数。"""
    cards = _cards()
    first = build_exam_state(
        cards,
        stage="highschool",
        count=5,
        time_limit_s=600,
        seed="same",
        now=NOW,
        exam_id="exam-fixed",
    )
    second = build_exam_state(
        cards,
        stage="highschool",
        count=5,
        time_limit_s=600,
        seed="same",
        now=NOW,
        exam_id="exam-fixed",
    )

    assert len(first.paper.questions) == 5
    assert [item.stem for item in first.paper.questions] == [
        item.stem for item in second.paper.questions
    ]
    assert [item.exercise_id for item in first.paper.questions] == [
        item.exercise_id for item in second.paper.questions
    ]
    highschool_ids = {
        card.id for card in cards if card.stage.value == "highschool"
    }
    assert all(
        item.card_id in highschool_ids for item in first.paper.questions
    )
    assert first.paper.params["stage"] == "highschool"
    assert first.exam_id == "exam-fixed"
    assert first.time_limit_s == 600
    assert first.started_at == NOW
    assert first.paper.questions[0].question_id == "q-1"

    target_card = sorted(highschool_ids)[0]
    subset = build_exam_state(
        cards,
        stage="highschool",
        card_ids=(target_card,),
        count=3,
        time_limit_s=300,
        seed="subset",
        now=NOW,
        exam_id="exam-subset",
    )
    assert {item.card_id for item in subset.paper.questions} == {target_card}
    assert len(subset.paper.questions) == 3

    whole = build_exam_state(
        cards,
        count=5,
        time_limit_s=600,
        seed="all",
        now=NOW,
        exam_id="exam-all",
    )
    assert len(whole.paper.questions) == 5

    outside_card = next(
        card.id for card in cards if card.stage.value != "highschool"
    )
    for kwargs in (
        {"stage": "unknown"},
        {"stage": "highschool", "card_ids": ("missing-card",)},
        {"stage": "highschool", "card_ids": (outside_card,)},
        {"count": 0},
        {"count": 21},
        {"time_limit_s": 0},
    ):
        with pytest.raises(ExamError):
            build_exam_state(cards, seed="bad", now=NOW, **kwargs)


def test_submit_exam_grades_report_and_blocks_injection():
    """交卷批改计算正确率与薄弱知识点，注入作答按未作答处理。"""
    cards = _cards()
    state = build_exam_state(
        cards,
        stage="highschool",
        count=5,
        time_limit_s=600,
        seed="grade",
        now=NOW,
        exam_id="exam-grade",
    )
    questions = state.paper.questions
    set_exam_answer(state, questions[0].exercise_id, questions[0].answer)
    set_exam_answer(state, questions[1].exercise_id, _wrong_answer(questions[1]))
    set_exam_answer(
        state, questions[2].exercise_id, "x = __import__('os')"
    )
    set_exam_answer(state, "not-in-paper", "ignored")
    assert exam_answered_count(state) == 3
    assert current_exam_question(state).exercise_id == questions[0].exercise_id

    moment = NOW + timedelta(seconds=125)
    result = submit_exam(state, moment)

    assert state.finished is True
    assert state.timed_out is False
    assert state.duration_s == 125
    assert state.blocked_count == 1
    assert result.correct_count == 1
    assert result.results[0].correct is True
    assert result.results[1].correct is False
    assert result.results[1].error_analysis
    assert result.results[2].correct is False
    assert result.results[2].user_answer == ""
    assert result.results[3].correct is False
    assert current_exam_question(state) is None

    report = build_exam_report(state)
    assert report.total == 5
    assert report.correct == 1
    assert report.wrong + report.manual == 4
    assert report.accuracy == pytest.approx(0.2)
    assert report.duration_s == 125
    assert report.timed_out is False
    assert report.weak_kps
    assert any(
        item.card_id == questions[1].card_id for item in report.weak_kps
    )
    assert all(item.wrong >= 1 for item in report.weak_kps)
    assert len(report.wrong_results) == 4
    assert submit_exam(state, moment + timedelta(seconds=30)) is result

    unsubmitted = build_exam_state(
        cards,
        stage="highschool",
        count=5,
        time_limit_s=600,
        seed="unsubmitted",
        now=NOW,
        exam_id="exam-unsubmitted",
    )
    with pytest.raises(ExamError):
        build_exam_report(unsubmitted)
    with pytest.raises(ExamError):
        record_exam_result(
            state=unsubmitted,
            store=InMemoryStudyStore(),
            repository=InMemoryRepository(Consent()),
            cards_by_id={card.id: card for card in cards},
            consent=Consent(),
        )


def test_timeout_submission_marks_unanswered_and_limits_duration():
    """超时交卷按限时截断用时，未作答题目不计入薄弱知识点。"""
    cards = _cards()
    state = build_exam_state(
        cards,
        stage="highschool",
        count=5,
        time_limit_s=120,
        seed="timeout",
        now=NOW,
        exam_id="exam-timeout",
    )
    first = state.paper.questions[0]
    set_exam_answer(state, first.exercise_id, first.answer)
    later = NOW + timedelta(seconds=500)

    assert exam_time_is_up(state, later) is True
    assert exam_remaining_seconds(state, later) == 0
    submit_exam(state, later)

    assert state.timed_out is True
    assert state.duration_s == 120
    report = build_exam_report(state)
    assert report.correct == 1
    assert report.timed_out is True
    assert len(report.wrong_results) == 4
    assert report.weak_kps == ()
    assert exam_remaining_seconds(state, NOW + timedelta(seconds=30)) == 90


def test_exam_snapshot_round_trip_and_rejects_invalid():
    """快照恢复题目顺序、进度与作答；损坏或已交卷快照返回 None。"""
    cards = _cards()
    state = build_exam_state(
        cards,
        stage="highschool",
        count=5,
        time_limit_s=600,
        seed="snapshot",
        now=NOW,
        exam_id="exam-snapshot",
    )
    first = state.paper.questions[0]
    set_exam_answer(state, first.exercise_id, first.answer)
    state.index = 2
    payload = exam_state_to_snapshot(state)

    restored = exam_state_from_snapshot(payload, cards)
    assert restored is not None
    assert restored.exam_id == state.exam_id
    assert restored.index == 2
    assert restored.time_limit_s == 600
    assert restored.started_at == state.started_at
    assert [item.exercise_id for item in restored.paper.questions] == [
        item.exercise_id for item in state.paper.questions
    ]
    assert restored.answers == state.answers
    assert restored.finished is False
    assert (
        current_exam_question(restored).exercise_id
        == state.paper.questions[2].exercise_id
    )

    assert exam_state_from_snapshot("bad", cards) is None
    assert exam_state_from_snapshot({**payload, "version": 99}, cards) is None
    assert exam_state_from_snapshot({**payload, "index": 99}, cards) is None
    assert (
        exam_state_from_snapshot({**payload, "started_at": "bad"}, cards)
        is None
    )
    assert exam_state_from_snapshot({**payload, "finished": True}, cards) is None
    assert exam_state_from_snapshot(payload, []) is None

    filtered = exam_state_from_snapshot(
        {
            **payload,
            "answers": {
                "unknown-exercise": "x",
                "k": 1,
                first.exercise_id: "kept",
            },
        },
        cards,
    )
    assert filtered is not None
    assert filtered.answers == {first.exercise_id: "kept"}


def test_record_exam_result_respects_consent_and_receipt_rules():
    """收据与错题按同意开关回写，BKT 只随收据与错题规则变化。"""
    cards = _cards()
    cards_by_id = {card.id: card for card in cards}
    state = build_exam_state(
        cards,
        stage="highschool",
        count=5,
        time_limit_s=600,
        seed="record",
        now=NOW,
        exam_id="exam-record",
    )
    questions = state.paper.questions
    set_exam_answer(state, questions[0].exercise_id, questions[0].answer)
    set_exam_answer(state, questions[1].exercise_id, _wrong_answer(questions[1]))
    moment = NOW + timedelta(seconds=90)
    submit_exam(state, moment)

    full_consent = Consent(memory=True, mistake_book=True)
    full_repo = InMemoryRepository(full_consent)
    full_store = InMemoryStudyStore()
    summary = record_exam_result(
        state=state,
        store=full_store,
        repository=full_repo,
        cards_by_id=cards_by_id,
        consent=full_consent,
        now=moment,
    )
    assert summary.saved_attempts == 5
    assert summary.saved_receipts == 1
    assert summary.saved_mistakes == 4
    receipts = full_repo.list_receipts(limit=None)
    assert len(receipts) == 1
    assert receipts[0].goal.startswith("模拟考试")
    assert len(full_repo.list_mistakes(limit=None)) == 4
    assert full_repo.get_mastery(questions[0].card_id) is not None
    audit = full_repo.list_audit(limit=20)
    assert any(
        entry.op == "exam" and entry.result == "ok" for entry in audit
    )
    attempts = full_store.list_paper_attempts("exam-record")
    assert len(attempts) == 5

    no_mistake_consent = Consent(memory=True, mistake_book=False)
    wrong_only = build_exam_state(
        cards,
        stage="highschool",
        count=5,
        time_limit_s=600,
        seed="record-no-mistake",
        now=NOW,
        exam_id="exam-no-mistake",
    )
    wrong_question = wrong_only.paper.questions[0]
    set_exam_answer(
        wrong_only, wrong_question.exercise_id, _wrong_answer(wrong_question)
    )
    submit_exam(wrong_only, moment)
    no_mistake_repo = InMemoryRepository(no_mistake_consent)
    no_mistake_summary = record_exam_result(
        state=wrong_only,
        store=InMemoryStudyStore(),
        repository=no_mistake_repo,
        cards_by_id=cards_by_id,
        consent=no_mistake_consent,
        now=moment,
    )
    assert no_mistake_summary.saved_receipts == 0
    assert no_mistake_summary.saved_mistakes == 0
    assert no_mistake_repo.list_mistakes(limit=None) == []
    assert no_mistake_repo.get_mastery(wrong_question.card_id) is None

    guest_consent = Consent(memory=False, mistake_book=False)
    correct_only = build_exam_state(
        cards,
        stage="highschool",
        count=5,
        time_limit_s=600,
        seed="record-guest",
        now=NOW,
        exam_id="exam-guest",
    )
    correct_question = correct_only.paper.questions[0]
    set_exam_answer(
        correct_only, correct_question.exercise_id, correct_question.answer
    )
    submit_exam(correct_only, moment)
    guest_repo = InMemoryRepository(guest_consent)
    guest_summary = record_exam_result(
        state=correct_only,
        store=InMemoryStudyStore(),
        repository=guest_repo,
        cards_by_id=cards_by_id,
        consent=guest_consent,
        now=moment,
    )
    assert guest_summary.saved_receipts == 0
    assert guest_summary.saved_mistakes == 0
    assert guest_repo.list_receipts(limit=None) == []
    assert guest_repo.get_mastery(correct_question.card_id) is None
