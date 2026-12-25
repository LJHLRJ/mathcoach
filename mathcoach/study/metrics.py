"""学习行为指标：汇总学习时长、正确率、AI 提示频次与响应延迟。"""
from __future__ import annotations

from dataclasses import dataclass
from .store import STUDY_TABLES, StudyStoreProtocol

_SECTION_TOTAL = 3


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


def build_study_metrics(
    store: StudyStoreProtocol,
    repository: object | None = None,
) -> StudyMetrics:
    """汇总学习完成度、AI 练习正确率与 AI 提示使用情况。

    ``repository`` 可选，用于叠加既有收据数量与用时；传入任何异常都不抛出。
    """
    progress = store.list_progress()
    by_card: dict[str, set[str]] = {}
    learning_duration = 0
    for item in progress:
        by_card.setdefault(item.card_id, set()).add(item.section)
        learning_duration += max(0, int(item.duration_s))
    completed = sum(
        1 for sections in by_card.values() if len(sections) >= _SECTION_TOTAL
    )
    doubts = store.list_doubts(include_resolved=True)
    doubts_open = sum(1 for doubt in doubts if doubt.resolved_at is None)
    papers = store.list_papers(limit=10000)
    attempts = store.list_paper_attempts(limit=100000)
    ai_correct = sum(1 for item in attempts if item.correct)
    ai_duration = sum(max(0, int(item.duration_s)) for item in attempts)
    tutor_events = store.list_tutor_events(limit=100000)
    hints = [event for event in tutor_events if event.kind == "hint"]
    questions = [event for event in tutor_events if event.kind == "question"]
    latencies = [event.latency_ms for event in tutor_events]
    avg_latency = (
        sum(latencies) / len(latencies) if latencies else None
    )

    practice_receipts = 0
    practice_duration = 0
    if repository is not None:
        try:
            receipts = repository.list_receipts(limit=None)
        except Exception:
            receipts = []
        practice_receipts = len(receipts)
        practice_duration = sum(
            max(0, int(getattr(item, "duration_s", 0))) for item in receipts
        )

    return StudyMetrics(
        learning_cards_completed=completed,
        learning_sections_viewed=len(progress),
        learning_duration_s=learning_duration,
        doubts_total=len(doubts),
        doubts_open=doubts_open,
        ai_papers_created=len(papers),
        ai_questions_attempted=len(attempts),
        ai_correct=ai_correct,
        ai_accuracy=(ai_correct / len(attempts)) if attempts else None,
        ai_duration_s=ai_duration,
        ai_hint_count=len(hints),
        ai_question_count=len(questions),
        ai_avg_latency_ms=avg_latency,
        practice_receipts=practice_receipts,
        practice_duration_s=practice_duration,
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
