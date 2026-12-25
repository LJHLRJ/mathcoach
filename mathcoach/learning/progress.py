"""学习进度校验、存疑标记与练习考点关联。"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from ..domain.models import Exercise, KnowledgeCard
from ..study.store import DoubtMark, StudyStoreProtocol
from .content import SECTION_KEYS, SECTION_TITLES

_SECTION_INDEX = {key: index for index, key in enumerate(SECTION_KEYS)}


@dataclass(frozen=True)
class LearningProgress:
    """一个知识点的三节浏览进度。"""

    card_id: str
    viewed: tuple[str, ...]
    missing: tuple[str, ...]
    duration_s: int
    completed_at: datetime | None

    @property
    def completed(self) -> bool:
        return not self.missing

    @property
    def percent(self) -> float:
        return len(self.viewed) / len(SECTION_KEYS)


def section_title(section: str) -> str:
    """返回章节中文标题；未知章节原样返回。"""
    return SECTION_TITLES.get(section, section)


def learning_progress(
    store: StudyStoreProtocol, card_id: str
) -> LearningProgress:
    """读取并计算某知识点的学习门禁进度。"""
    records = store.get_progress(card_id)
    viewed = tuple(
        key for key in SECTION_KEYS if key in records
    )
    missing = tuple(key for key in SECTION_KEYS if key not in records)
    duration = sum(max(0, item.duration_s) for item in records.values())
    completed_at = (
        max(records[key].viewed_at for key in SECTION_KEYS)
        if not missing
        else None
    )
    return LearningProgress(
        card_id=card_id,
        viewed=viewed,
        missing=missing,
        duration_s=duration,
        completed_at=completed_at,
    )


def is_unlocked(store: StudyStoreProtocol, card_id: str) -> bool:
    """三节全部浏览完成后才解锁对应练习题集。"""
    return learning_progress(store, card_id).completed


def mark_section_viewed(
    store: StudyStoreProtocol,
    card_id: str,
    section: str,
    *,
    duration_s: int = 0,
    when: datetime | None = None,
):
    """标记一节已浏览并保存耗时。"""
    return store.mark_section_viewed(card_id, section, duration_s, when)


def gate_message(progress: LearningProgress) -> str:
    """生成门禁提示文案。"""
    if progress.completed:
        return "三节内容已全部浏览，可以开始对应练习题集。"
    names = "、".join(section_title(key) for key in progress.missing)
    return f"还需完成：{names}（{len(progress.viewed)}/{len(SECTION_KEYS)}）"


def add_doubt(
    store: StudyStoreProtocol,
    card_id: str,
    section: str,
    note: str = "",
    *,
    when: datetime | None = None,
) -> DoubtMark:
    """标记某个知识点的某一节存疑。"""
    return store.add_doubt(card_id, section, note, when)


def resolve_doubt(
    store: StudyStoreProtocol,
    doubt_id: str,
    *,
    when: datetime | None = None,
) -> bool:
    """把存疑标记为已解决。"""
    return store.resolve_doubt(doubt_id, when)


def list_open_doubts(
    store: StudyStoreProtocol, card_id: str | None = None
) -> list[DoubtMark]:
    """返回未解决的存疑标记。"""
    return store.list_doubts(card_id, include_resolved=False)


def list_all_doubts(
    store: StudyStoreProtocol, card_id: str | None = None
) -> list[DoubtMark]:
    """返回全部存疑标记（含已解决）。"""
    return store.list_doubts(card_id, include_resolved=True)


def doubts_for_exercise(
    store: StudyStoreProtocol,
    card: KnowledgeCard,
    exercise: Exercise,
) -> list[DoubtMark]:
    """把知识点存疑自动关联到后续练习考点。

    - 知识点讲解 / 基础概念说明的存疑：关联该知识点全部练习；
    - 典型例题分步解析的存疑：优先关联与例题对应的第一道练习。
    """
    doubts = list_open_doubts(store, card.id)
    related: list[DoubtMark] = []
    for doubt in doubts:
        if doubt.section == "example":
            example_id = card.exercises[0].id if card.exercises else ""
            if exercise.id == example_id:
                related.append(doubt)
        else:
            related.append(doubt)
    return related


def doubt_context_text(
    store: StudyStoreProtocol, card_id: str
) -> str:
    """把存疑标记整理为 AI 提示/答疑可用的上下文短句。"""
    doubts = list_open_doubts(store, card_id)
    if not doubts:
        return ""
    lines = []
    for doubt in doubts:
        note = f"：{doubt.note}" if doubt.note else ""
        lines.append(f"- {section_title(doubt.section)}{note}")
    return "\n".join(lines)
