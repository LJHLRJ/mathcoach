"""AI 出题与练习卷的数据模型。"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from ..domain.models import Exercise, ExerciseKind

UI_TYPES: tuple[str, ...] = ("选择", "填空", "计算", "应用题")
DIFFICULTIES: tuple[str, ...] = ("基础", "进阶", "挑战")
KIND_FOR_UI: dict[str, ExerciseKind] = {
    "选择": ExerciseKind.CHOICE,
    "填空": ExerciseKind.FILL,
    "计算": ExerciseKind.FILL,
    "应用题": ExerciseKind.FILL,
}


@dataclass(frozen=True)
class GeneratedQuestion:
    """AI 练习卷中的一道题（含参考答案与分步解析）。"""

    question_id: str
    exercise_id: str
    card_id: str
    kc_name: str
    ui_type: str
    kind: ExerciseKind
    difficulty: str
    stem: str
    options: tuple[str, ...]
    answer: str
    accepted: tuple[str, ...]
    solution_steps: tuple[str, ...]
    solution_outline: str
    error_analysis: str
    template_id: str = ""
    source: str = "template"
    verified: bool = True

    def to_exercise(self) -> Exercise:
        return Exercise(
            id=self.exercise_id,
            card_id=self.card_id,
            kind=self.kind,
            stem=self.stem,
            answer=self.answer,
            solution_outline=self.solution_outline,
            options=self.options,
            accepted=self.accepted,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "question_id": self.question_id,
            "exercise_id": self.exercise_id,
            "card_id": self.card_id,
            "kc_name": self.kc_name,
            "ui_type": self.ui_type,
            "kind": self.kind.value,
            "difficulty": self.difficulty,
            "stem": self.stem,
            "options": list(self.options),
            "answer": self.answer,
            "accepted": list(self.accepted),
            "solution_steps": list(self.solution_steps),
            "solution_outline": self.solution_outline,
            "error_analysis": self.error_analysis,
            "template_id": self.template_id,
            "source": self.source,
            "verified": self.verified,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> GeneratedQuestion:
        return cls(
            question_id=str(data.get("question_id", "")),
            exercise_id=str(data.get("exercise_id", "")),
            card_id=str(data.get("card_id", "")),
            kc_name=str(data.get("kc_name", "")),
            ui_type=str(data.get("ui_type", "填空")),
            kind=ExerciseKind(str(data.get("kind", "fill"))),
            difficulty=str(data.get("difficulty", "基础")),
            stem=str(data.get("stem", "")),
            options=tuple(data.get("options", ())),
            answer=str(data.get("answer", "")),
            accepted=tuple(data.get("accepted", ())),
            solution_steps=tuple(data.get("solution_steps", ())),
            solution_outline=str(data.get("solution_outline", "")),
            error_analysis=str(data.get("error_analysis", "")),
            template_id=str(data.get("template_id", "")),
            source=str(data.get("source", "template")),
            verified=bool(data.get("verified", True)),
        )


@dataclass(frozen=True)
class AIPaper:
    """一份 AI 专属练习卷。"""

    id: str
    title: str
    created_at: datetime
    params: dict[str, Any]
    questions: tuple[GeneratedQuestion, ...]
    notes: tuple[str, ...] = ()

    def to_payload(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "created_at": self.created_at.astimezone(timezone.utc).isoformat(),
            "params": self.params,
            "notes": list(self.notes),
            "questions": [item.to_dict() for item in self.questions],
        }

    @classmethod
    def from_payload(cls, data: dict[str, Any]) -> AIPaper:
        raw_time = data.get("created_at")
        try:
            created = datetime.fromisoformat(str(raw_time))
            if created.tzinfo is None:
                created = created.replace(tzinfo=timezone.utc)
        except ValueError:
            created = datetime.now(timezone.utc)
        return cls(
            id=str(data.get("id", "")),
            title=str(data.get("title", "AI 专属练习卷")),
            created_at=created,
            params=dict(data.get("params", {})),
            questions=tuple(
                GeneratedQuestion.from_dict(item)
                for item in data.get("questions", [])
            ),
            notes=tuple(data.get("notes", ())),
        )


@dataclass(frozen=True)
class QuestionResult:
    """单题批改结果。"""

    question: GeneratedQuestion
    user_answer: str
    correct: bool | None
    error_analysis: str
    max_hint_level: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "question": self.question.to_dict(),
            "user_answer": self.user_answer,
            "correct": self.correct,
            "error_analysis": self.error_analysis,
            "max_hint_level": self.max_hint_level,
        }


@dataclass(frozen=True)
class PaperResult:
    """整份 AI 练习卷的批改结果。"""

    paper_id: str
    results: tuple[QuestionResult, ...]
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    @property
    def total(self) -> int:
        return len(self.results)

    @property
    def correct_count(self) -> int:
        return sum(1 for item in self.results if item.correct is True)

    @property
    def wrong_count(self) -> int:
        return sum(1 for item in self.results if item.correct is False)

    @property
    def manual_count(self) -> int:
        return sum(1 for item in self.results if item.correct is None)


@dataclass(frozen=True)
class AIHint:
    """一次 AI 阶梯提示输出。"""

    level: int
    title: str
    text: str
    source: str = "local"
    latency_ms: int = 0
    blocked: bool = False


@dataclass(frozen=True)
class QAAnswer:
    """自由提问的回答。"""

    text: str
    source: str = "local"
    latency_ms: int = 0
    refused: bool = False
    blocked: bool = False
