"""学习行为指标：汇总学习时长、正确率、AI 提示频次与响应延迟。"""
from __future__ import annotations

from dataclasses import dataclass

from ..memory.repository import ReceiptTotals, receipt_totals_for
from .store import (
    STUDY_METRICS_ATTEMPT_LIMIT,
    STUDY_METRICS_EVENT_LIMIT,
    STUDY_METRICS_PAPER_LIMIT,
    StudyAggregate,
    StudyStoreProtocol,
    aggregate_study_records,
)


@dataclass(frozen=True)
class StudyMetrics:
    """跨主库与学习旁路库的行为汇总。"""

    learning_cards_completed: int
    learning_sections_viewed: int
    learning_duration_s: int
    doubts_total: int
    doubts_open: int
    ai_papers_created: int
    ai_questions_attempted: int
    ai_correct: int
    ai_accuracy: float | None
    ai_duration_s: int
    ai_hint_count: int
    ai_question_count: int
    ai_avg_latency_ms: float | None
    practice_receipts: int
    practice_duration_s: int

    @property
    def total_learning_duration_s(self) -> int:
        return (
            self.learning_duration_s
            + self.ai_duration_s
            + self.practice_duration_s
        )


def _aggregate_from_lists(store: StudyStoreProtocol) -> StudyAggregate:
    """兼容未提供聚合接口的存储实现：退回全量列举后汇总。"""
    return aggregate_study_records(
        progress=store.list_progress(),
        doubts=store.list_doubts(include_resolved=True),
        papers_created=len(
            store.list_papers(limit=STUDY_METRICS_PAPER_LIMIT)
        ),
        attempts=store.list_paper_attempts(
            limit=STUDY_METRICS_ATTEMPT_LIMIT
        ),
        events=store.list_tutor_events(limit=STUDY_METRICS_EVENT_LIMIT),
    )


def build_study_metrics(
    store: StudyStoreProtocol,
    repository: object | None = None,
) -> StudyMetrics:
    """汇总学习完成度、AI 练习正确率与 AI 提示使用情况。

    优先使用存储的聚合查询；未实现该接口时退回全量列举汇总。
    ``repository`` 可选，用于叠加既有收据数量与用时；传入任何异常都不抛出。
    """
    aggregate_method = getattr(store, "study_metrics_aggregate", None)
    aggregate = (
        aggregate_method()
        if callable(aggregate_method)
        else _aggregate_from_lists(store)
    )

    practice_totals = ReceiptTotals()
    if repository is not None:
        try:
            practice_totals = receipt_totals_for(repository)
        except Exception:
            practice_totals = ReceiptTotals()

    return StudyMetrics(
        learning_cards_completed=aggregate.learning_cards_completed,
        learning_sections_viewed=aggregate.learning_sections_viewed,
        learning_duration_s=aggregate.learning_duration_s,
        doubts_total=aggregate.doubts_total,
        doubts_open=aggregate.doubts_open,
        ai_papers_created=aggregate.ai_papers_created,
        ai_questions_attempted=aggregate.ai_questions_attempted,
        ai_correct=aggregate.ai_correct,
        ai_accuracy=(
            aggregate.ai_correct / aggregate.ai_questions_attempted
            if aggregate.ai_questions_attempted
            else None
        ),
        ai_duration_s=aggregate.ai_duration_s,
        ai_hint_count=aggregate.ai_hint_count,
        ai_question_count=aggregate.ai_question_count,
        ai_avg_latency_ms=aggregate.ai_avg_latency_ms,
        practice_receipts=practice_totals.count,
        practice_duration_s=practice_totals.duration_s,
    )


def render_metrics_lines(metrics: StudyMetrics) -> list[str]:
    """把指标格式化为界面可直接展示的中文短句。"""
    accuracy = (
        f"{metrics.ai_accuracy:.0%}" if metrics.ai_accuracy is not None else "暂无"
    )
    latency = (
        f"{metrics.ai_avg_latency_ms:.0f} ms"
        if metrics.ai_avg_latency_ms is not None
        else "暂无"
    )
    return [
        f"学习完成：{metrics.learning_cards_completed} 个知识点（{metrics.learning_sections_viewed} 节）",
        f"学习总时长：{metrics.total_learning_duration_s} 秒（先学 {metrics.learning_duration_s}s / AI 练习 {metrics.ai_duration_s}s / 既有练习 {metrics.practice_duration_s}s）",
        f"存疑标记：{metrics.doubts_total} 条（未解决 {metrics.doubts_open} 条）",
        f"AI 练习卷：{metrics.ai_papers_created} 份，作答 {metrics.ai_questions_attempted} 题，正确率 {accuracy}",
        f"AI 提示：{metrics.ai_hint_count} 次，AI 提问：{metrics.ai_question_count} 次，平均响应 {latency}",
    ]
