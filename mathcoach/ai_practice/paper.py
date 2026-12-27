"""AI 出题与专属练习卷：本地模板 + 现有题库混合组卷。"""
from __future__ import annotations

import dataclasses
import random
import uuid
from collections.abc import Callable, Sequence
from datetime import datetime, timezone
from functools import lru_cache

from ..domain.grade_index import GradeIndexError, load_grade_index
from ..domain.models import Exercise, ExerciseKind, KnowledgeCard
from ..study.store import AIPaperRecord, StudyStoreProtocol
from .models import (
    DIFFICULTIES,
    KIND_FOR_UI,
    UI_TYPES,
    AIPaper,
    GeneratedQuestion,
)
from .templates import generate_from_template, has_template

Enhancer = Callable[[GeneratedQuestion], GeneratedQuestion | None]

_DIFFICULTY_MAP = {
    "basic": "基础",
    "intermediate": "进阶",
    "advanced": "进阶",
    "challenge": "挑战",
}


class PaperGenerationError(ValueError):
    """出题参数非法或无法生成练习卷。"""


@lru_cache(maxsize=1)
def _exercise_difficulties() -> dict[str, str]:
    """按难度映射索引题库；索引解析较重，按进程缓存一次。"""
    try:
        index = load_grade_index()
    except (GradeIndexError, OSError):
        return {}
    return {
        exercise_id: _DIFFICULTY_MAP.get(record.difficulty, "进阶")
        for exercise_id, record in index.records.items()
    }


def _split_steps(outline: str, answer: str) -> tuple[str, ...]:
    import re

    parts = [
        part.strip()
        for part in re.split(r"[；;。\n]+", outline or "")
        if part.strip()
    ]
    steps = [f"步骤 {index}：{part}" for index, part in enumerate(parts, 1)]
    if not steps:
        steps = ["步骤 1：审题并找出关键条件。"]
    if answer:
        steps.append(f"结论：{answer}")
    return tuple(steps)


def _bank_question(
    card: KnowledgeCard,
    exercise: Exercise,
    *,
    ui_type: str,
    difficulty: str,
) -> GeneratedQuestion:
    kind = KIND_FOR_UI[ui_type]
    steps = _split_steps(exercise.solution_outline, exercise.answer)
    outline = " ".join(steps)
    mistakes = "；".join(card.mistakes[:2])
    error = (
        f"错因提示：注意避免「{mistakes}」；对照分步解析逐步检查。"
        if mistakes
        else "错因提示：对照分步解析逐步检查计算与概念。"
    )
    return GeneratedQuestion(
        question_id="",
        exercise_id="",
        card_id=card.id,
        kc_name=card.name,
        ui_type=ui_type,
        kind=kind,
        difficulty=difficulty,
        stem=exercise.stem,
        options=exercise.options if kind is ExerciseKind.CHOICE else (),
        answer=exercise.answer,
        accepted=exercise.accepted if kind is ExerciseKind.FILL else (),
        solution_steps=steps,
        solution_outline=outline,
        error_analysis=error,
        template_id="",
        source="bank",
        verified=True,
    )


def _normalize_difficulties(difficulty: str) -> list[str]:
    if difficulty == "混合":
        return list(DIFFICULTIES)
    if difficulty not in DIFFICULTIES:
        raise PaperGenerationError(f"不支持的难度：{difficulty}")
    return [difficulty]


def generate_paper(
    cards: Sequence[KnowledgeCard],
    *,
    card_ids: Sequence[str],
    difficulty: str = "基础",
    count: int = 3,
    ui_types: Sequence[str] = UI_TYPES,
    seed: str | None = None,
    now: datetime | None = None,
    paper_id: str | None = None,
    enhancer: Enhancer | None = None,
    store: StudyStoreProtocol | None = None,
) -> AIPaper:
    """按用户参数生成专属练习卷。

    - 有本地模板的知识点：优先实时生成新题（答案由确定性推导）；
    - 其他知识点：从现有题库按题型与难度筛选组卷；
    - 题量不足时返回可生成的题并写入说明，不编造题目。
    """
    if not 1 <= int(count) <= 10:
        raise PaperGenerationError("题目数量需在 1 到 10 之间")
    requested_types = [item for item in ui_types if item in UI_TYPES]
    if not requested_types:
        raise PaperGenerationError("请至少选择一种题型")
    if not card_ids:
        raise PaperGenerationError("请至少选择一个知识点")
    cards_by_id = {card.id: card for card in cards}
    missing = [card_id for card_id in card_ids if card_id not in cards_by_id]
    if missing:
        raise PaperGenerationError("未知知识点：" + "、".join(missing))
    selected_cards = [cards_by_id[card_id] for card_id in card_ids]
    difficulties = _normalize_difficulties(difficulty)
    bank_difficulty = _exercise_difficulties()
    rng = random.Random(f"{','.join(card_ids)}|{difficulty}|{count}|" + ",".join(requested_types) + f"|{seed or ''}")

    questions: list[GeneratedQuestion] = []
    used_stems: set[str] = set()
    used_bank_ids: set[str] = set()
    notes: list[str] = []
    used_bank = False
    max_rounds = max(4, int(count) * len(selected_cards) * len(requested_types) * len(difficulties) + 2)

    round_index = 0
    while len(questions) < int(count) and round_index < max_rounds:
        progress_made = False
        for diff in difficulties:
            for card in selected_cards:
                for ui_type in requested_types:
                    if len(questions) >= int(count):
                        break
                    if has_template(card.id):
                        question = generate_from_template(
                            card,
                            ui_type=ui_type,
                            difficulty=diff,
                            index=round_index,
                            seed=seed,
                        )
                        if question.stem in used_stems:
                            continue
                        used_stems.add(question.stem)
                        questions.append(question)
                        progress_made = True
                        continue
                    kind = KIND_FOR_UI[ui_type]
                    candidates = [
                        exercise
                        for exercise in card.exercises
                        if exercise.kind is kind
                        and exercise.id not in used_bank_ids
                        and bank_difficulty.get(exercise.id, diff) == diff
                    ]
                    if not candidates:
                        candidates = [
                            exercise
                            for exercise in card.exercises
                            if exercise.kind is kind
                            and exercise.id not in used_bank_ids
                        ]
                    if not candidates:
                        continue
                    rng.shuffle(candidates)
                    exercise = candidates[0]
                    used_bank_ids.add(exercise.id)
                    question = _bank_question(
                        card,
                        exercise,
                        ui_type=ui_type,
                        difficulty=diff,
                    )
                    if question.stem in used_stems:
                        continue
                    used_stems.add(question.stem)
                    questions.append(question)
                    used_bank = True
                    progress_made = True
        round_index += 1
        if not progress_made:
            break

    if not questions:
        raise PaperGenerationError(
            "所选知识点与题型组合下没有可用题目，请更换知识点或题型"
        )
    if len(questions) < int(count):
        notes.append(f"符合条件的题目不足，实际生成 {len(questions)} 题")
    if used_bank:
        notes.append("部分题目来自现有题库组卷（非实时新生成）")

    if enhancer is not None:
        enhanced: list[GeneratedQuestion] = []
        for question in questions:
            try:
                candidate = enhancer(question)
            except Exception:
                candidate = None
            if candidate is not None and candidate.answer == question.answer:
                enhanced.append(candidate)
            else:
                enhanced.append(question)
        questions = enhanced

    created = now or datetime.now(timezone.utc)
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    paper_key = paper_id or uuid.uuid4().hex
    final_questions: list[GeneratedQuestion] = []
    for index, question in enumerate(questions, start=1):
        exercise_id = f"ai-{paper_key[:12]}-{index}"
        final_questions.append(
            dataclasses.replace(
                question,
                question_id=f"q-{index}",
                exercise_id=exercise_id,
            )
        )
    paper = AIPaper(
        id=paper_key,
        title="AI 专属练习卷",
        created_at=created,
        params={
            "card_ids": list(card_ids),
            "difficulty": difficulty,
            "count": int(count),
            "ui_types": requested_types,
        },
        questions=tuple(final_questions),
        notes=tuple(notes),
    )
    if store is not None:
        store.save_paper(
            AIPaperRecord(
                id=paper.id,
                created_at=paper.created_at,
                payload=paper.to_payload(),
            )
        )
    return paper


def load_paper(store: StudyStoreProtocol, paper_id: str) -> AIPaper | None:
    """从存储中恢复练习卷。"""
    record = store.load_paper(paper_id)
    if record is None:
        return None
    try:
        return AIPaper.from_payload(record.payload)
    except (KeyError, TypeError, ValueError):
        return None
