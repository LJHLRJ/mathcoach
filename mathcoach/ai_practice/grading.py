"""AI 练习卷批改、错题解析与现有学习数据写入。"""
from __future__ import annotations

import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timezone

from ..domain.diagnosis import diagnose
from ..domain.judge import Judgement, evaluate
from ..domain.models import (
    Consent,
    ErrorType,
    KnowledgeCard,
    MistakeEntry,
)
from ..domain.receipt import build_receipt
from ..memory.repository import Repository
from ..study.store import AIPaperAttemptRecord, StudyStoreProtocol
from .models import AIPaper, PaperResult, QuestionResult


@dataclass(frozen=True)
class GradingSummary:
    """整卷结果写入后的汇总，供界面与测试使用。"""

    result: PaperResult
    saved_attempts: int
    saved_receipts: int
    saved_mistakes: int


def build_error_analysis(
    question,
    user_answer: str,
    judgement: Judgement,
) -> str:
    """针对错题生成可执行的错因解析。"""
    if judgement.correct is None:
        reason = judgement.reason or "数学验证未确认"
        return (
            f"需要人工核对：{reason}。参考答案：{question.answer}。"
            f"分步解析：{' '.join(question.solution_steps)}"
        )
    if not user_answer.strip():
        return (
            f"未作答。参考答案：{question.answer}。"
            f"建议先阅读分步解析：{' '.join(question.solution_steps[:2])}"
        )
    try:
        diagnosis = diagnose(question.to_exercise(), [user_answer], ())
        error_type = diagnosis.error_type
        reason = diagnosis.reason
    except Exception:
        error_type = ErrorType.CALCULATION
        reason = "作答结果与参考答案不一致"
    return (
        f"错因：{error_type.value}——{reason}。"
        f"你的作答：{user_answer or '（空）'}；参考答案：{question.answer}。"
        f"{question.error_analysis} "
        f"分步解析：{' '.join(question.solution_steps)}"
    )


def grade_paper(
    paper: AIPaper,
    answers: Mapping[str, str],
    *,
    hint_levels: Mapping[str, int] | None = None,
    now: datetime | None = None,
) -> PaperResult:
    """按题判分并生成错题解析；空作答记为错误。"""
    levels = hint_levels or {}
    results: list[QuestionResult] = []
    for question in paper.questions:
        raw = str(answers.get(question.exercise_id, "") or "").strip()
        exercise = question.to_exercise()
        if not raw:
            judgement = Judgement(False)
        else:
            judgement = evaluate(exercise, raw)
        correct = judgement.correct
        analysis = (
            ""
            if correct is True
            else build_error_analysis(question, raw, judgement)
        )
        results.append(
            QuestionResult(
                question=question,
                user_answer=raw,
                correct=correct,
                error_analysis=analysis,
                max_hint_level=max(0, int(levels.get(question.exercise_id, 0))),
            )
        )
    return PaperResult(
        paper_id=paper.id,
        results=tuple(results),
        created_at=now or datetime.now(timezone.utc),
    )


def _make_mistake(
    card: KnowledgeCard,
    question,
    raw_answer: str,
    result: QuestionResult,
    now: datetime,
) -> MistakeEntry:
    try:
        diagnosis = diagnose(question.to_exercise(), [raw_answer], ())
        error_type = diagnosis.error_type
    except Exception:
        error_type = ErrorType.CALCULATION
    exercise = question.to_exercise()
    return MistakeEntry(
        id=uuid.uuid4().hex,
        exercise_id=exercise.id,
        card_id=card.id,
        stage=card.stage,
        course=card.course,
        exercise_type=exercise.kind,
        stem=exercise.stem,
        user_answer=raw_answer,
        correct_answer=exercise.answer,
        error_type=error_type,
        max_hint_level=result.max_hint_level,
        created_at=now,
        exercise_snapshot={
            "id": exercise.id,
            "kind": exercise.kind.value,
            "stem": exercise.stem,
            "options": list(exercise.options),
            "solution_outline": exercise.solution_outline,
            "variants": list(exercise.variants),
            "duration_s": 0,
        },
    )


def record_paper_result(
    *,
    paper: AIPaper,
    result: PaperResult,
    store: StudyStoreProtocol,
    repository: Repository | None,
    cards_by_id: Mapping[str, KnowledgeCard],
    consent: Consent,
    duration_s: int = 0,
    now: datetime | None = None,
    goal_prefix: str = "AI 出题",
    audit_op: str = "ai_paper",
) -> GradingSummary:
    """保存练习卷作答记录，并按现有同意开关同步收据/错题本。"""
    moment = now or datetime.now(timezone.utc)
    total = len(result.results)
    duration = max(0, int(duration_s))
    per_duration = duration // total if total else 0
    remainder = duration - per_duration * total

    records: list[AIPaperAttemptRecord] = []
    receipts_saved = 0
    mistakes_saved = 0
    for index, item in enumerate(result.results):
        question = item.question
        item_duration = per_duration + (remainder if index == 0 else 0)
        explanation = item.error_analysis or " ".join(question.solution_steps)
        records.append(
            AIPaperAttemptRecord(
                id=uuid.uuid4().hex,
                paper_id=paper.id,
                card_id=question.card_id,
                exercise_id=question.exercise_id,
                correct=item.correct is True,
                user_answer=item.user_answer,
                expected_answer=question.answer,
                error_type=(
                    "未作答"
                    if not item.user_answer
                    else ("需人工核对" if item.correct is None else "")
                ),
                explanation=explanation,
                duration_s=item_duration,
                max_hint_level=item.max_hint_level,
                created_at=moment,
            )
        )
    saved_attempts = store.record_paper_attempts(records)

    if repository is not None:
        for index, item in enumerate(result.results):
            card = cards_by_id.get(item.question.card_id)
            if card is None:
                continue
            exercise = item.question.to_exercise()
            item_duration = per_duration + (remainder if index == 0 else 0)
            if item.correct is True and consent.memory:
                receipt = build_receipt(
                    card=card,
                    exercise=exercise,
                    goal=f"{goal_prefix}：{paper.title}",
                    max_hint_level=item.max_hint_level,
                    duration_s=item_duration,
                )
                repository.save_receipt(
                    receipt,
                    exercise.id,
                    mastery_weight=1.0,
                )
                receipts_saved += 1
            elif item.correct is False and consent.mistake_book:
                repository.save_mistake(
                    _make_mistake(card, item.question, item.user_answer, item, moment)
                )
                mistakes_saved += 1
        try:
            repository.record_audit(audit_op, "ok")
        except Exception:
            pass
    return GradingSummary(
        result=result,
        saved_attempts=saved_attempts,
        saved_receipts=receipts_saved,
        saved_mistakes=mistakes_saved,
    )
