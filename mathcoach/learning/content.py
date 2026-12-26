"""把现有知识卡片组装为三节结构化学习内容。

三节固定为：知识点讲解、基础概念说明、典型例题分步解析；
不新写内容，全部来自卡片 YAML、学习卡片 Markdown 与题目题解。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..domain.knowledge_tree import load_learning_card
from ..domain.models import Exercise, KnowledgeCard

SECTION_KEYS: tuple[str, ...] = ("explain", "concept", "example")
SECTION_TITLES: dict[str, str] = {
    "explain": "知识点讲解",
    "concept": "基础概念说明",
    "example": "典型例题分步解析",
}

_HEADING = re.compile(r"^##\s+(.+?)\s*$")


@dataclass(frozen=True)
class LearningSection:
    """结构化学习内容中的一节。"""

    key: str
    title: str
    body: str
    steps: tuple[str, ...] = ()
    example_stem: str = ""
    example_answer: str = ""
    example_exercise_id: str = ""

    def plain_text(self) -> str:
        """用于诊断/测试的完整文本。"""
        parts = [self.title, self.body]
        if self.example_stem:
            parts.append(self.example_stem)
        parts.extend(self.steps)
        if self.example_answer:
            parts.append(f"答案：{self.example_answer}")
        return "\n".join(part for part in parts if part)


@dataclass(frozen=True)
class StructuredLearning:
    """一个知识点的三节学习内容。"""

    card_id: str
    knowledge_point: str
    sections: tuple[LearningSection, ...] = field(default_factory=tuple)

    def section(self, key: str) -> LearningSection | None:
        for item in self.sections:
            if item.key == key:
                return item
        return None


def parse_learning_card_sections(text: str | None) -> dict[str, str]:
    """按二级标题拆分学习卡片 Markdown，忽略引用元信息与一级标题。"""
    if not text:
        return {}
    sections: dict[str, list[str]] = {}
    current: str | None = None
    for line in text.splitlines():
        match = _HEADING.match(line.strip())
        if match:
            current = match.group(1).strip()
            sections.setdefault(current, [])
            continue
        if current is None:
            continue
        stripped = line.strip()
        if not stripped or stripped.startswith(">"):
            continue
        sections[current].append(line.rstrip())
    return {
        key: "\n".join(lines).strip()
        for key, lines in sections.items()
        if "\n".join(lines).strip()
    }


def _concept_body(
    card: KnowledgeCard, parsed: dict[str, str]
) -> str:
    parts: list[str] = []
    if parsed.get("概念"):
        parts.append(f"核心概念：{parsed['概念']}")
    else:
        parts.append(f"核心概念：{card.definition}")
    if parsed.get("直觉"):
        parts.append(f"直观理解：{parsed['直觉']}")
    else:
        parts.append(f"直观理解：{card.intuition}")
    mistakes_text = parsed.get("常见误区", "")
    if mistakes_text:
        parts.append(f"常见误区：\n{mistakes_text}")
    elif card.mistakes:
        parts.append(
            "常见误区：\n" + "\n".join(f"- {item}" for item in card.mistakes)
        )
    return "\n\n".join(parts)


def _split_solution(outline: str, answer: str) -> tuple[str, ...]:
    """把题解拆成可读的分步推导；始终补一条结论步骤。"""
    parts = [
        part.strip()
        for part in re.split(r"[；;。\n]+", outline or "")
        if part.strip()
    ]
    steps: list[str] = []
    if len(parts) >= 2:
        for index, part in enumerate(parts, start=1):
            steps.append(f"步骤 {index}：{part}")
    elif parts:
        steps.append("步骤 1：审题并确定已知条件与所求目标。")
        steps.append(f"步骤 2：{parts[0]}")
    else:
        steps.append("步骤 1：审题并确定已知条件与所求目标。")
    if answer:
        steps.append(f"结论：{answer}")
    return tuple(steps)


def _pick_example(card: KnowledgeCard) -> Exercise | None:
    if not card.exercises:
        return None
    for exercise in card.exercises:
        if exercise.solution_outline.strip():
            return exercise
    return card.exercises[0]


def build_structured_learning(
    card: KnowledgeCard,
    learning_card_text: str | None = None,
) -> StructuredLearning:
    """为知识点构造三节结构化内容。

    Args:
        card: 知识点卡片。
        learning_card_text: 可选的学习卡片 Markdown；None 时读取默认内容目录。
    """
    text = (
        learning_card_text
        if learning_card_text is not None
        else load_learning_card(card.id)
    )
    parsed = parse_learning_card_sections(text)

    explain_parts = [card.definition.strip() or card.name]
    if card.intuition.strip():
        explain_parts.append(f"直观理解：{card.intuition.strip()}")
    if card.example.strip():
        explain_parts.append(f"示例：{card.example.strip()}")
    explain = LearningSection(
        key="explain",
        title=SECTION_TITLES["explain"],
        body="\n\n".join(explain_parts),
    )
    concept = LearningSection(
        key="concept",
        title=SECTION_TITLES["concept"],
        body=_concept_body(card, parsed),
    )
    example_exercise = _pick_example(card)
    if example_exercise is not None:
        steps = _split_solution(
            example_exercise.solution_outline, example_exercise.answer
        )
        example = LearningSection(
            key="example",
            title=SECTION_TITLES["example"],
            body="先自己读题，再按步骤理解推理过程；最后对照结论检查是否理解。",
            steps=steps,
            example_stem=example_exercise.stem,
            example_answer=example_exercise.answer,
            example_exercise_id=example_exercise.id,
        )
    else:
        example = LearningSection(
            key="example",
            title=SECTION_TITLES["example"],
            body=card.example.strip() or "本知识点暂无典型例题。",
        )
    return StructuredLearning(
        card_id=card.id,
        knowledge_point=card.name,
        sections=(explain, concept, example),
    )


def structured_for_card(
    card: KnowledgeCard, learning_card_text: str | None = None
) -> StructuredLearning:
    """``build_structured_learning`` 的语义别名，供 UI 与测试调用。"""
    return build_structured_learning(card, learning_card_text)
