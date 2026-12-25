"""AI 双模式：AI 出题/练习卷批改与 AI 阶梯提示/答疑。"""
from .grading import (
    GradingSummary,
    build_error_analysis,
    grade_paper,
    record_paper_result,
)
from .hint import (
    HINT_TITLES,
    MAX_AI_HINT_LEVEL,
    answer_leaked,
    ask_ai_question,
    build_ai_hint,
    mask_answer,
    next_hint_level,
    question_in_context,
    resolve_max_hint_level,
    split_steps,
)
from .llm import (
    DEFAULT_LLM_BUDGET_S,
    LLMResult,
    build_question_enhancer,
    call_complete_with_budget,
)
from .models import (
    DIFFICULTIES,
    KIND_FOR_UI,
    UI_TYPES,
    AIHint,
    AIPaper,
    GeneratedQuestion,
    PaperResult,
    QAAnswer,
    QuestionResult,
)
from .paper import (
    PaperGenerationError,
    generate_paper,
    load_paper,
)
from .templates import (
    TEMPLATE_CARD_IDS,
    generate_from_template,
    has_template,
    template_ids,
)

__all__ = [
    "AIHint",
    "AIPaper",
    "DEFAULT_LLM_BUDGET_S",
    "DIFFICULTIES",
    "GeneratedQuestion",
    "GradingSummary",
    "HINT_TITLES",
    "KIND_FOR_UI",
    "LLMResult",
    "MAX_AI_HINT_LEVEL",
    "PaperGenerationError",
    "PaperResult",
    "QAAnswer",
    "QuestionResult",
    "TEMPLATE_CARD_IDS",
    "UI_TYPES",
    "answer_leaked",
    "ask_ai_question",
    "build_ai_hint",
    "build_error_analysis",
    "build_question_enhancer",
    "call_complete_with_budget",
    "generate_from_template",
    "generate_paper",
    "grade_paper",
    "has_template",
    "load_paper",
    "mask_answer",
    "next_hint_level",
    "question_in_context",
    "record_paper_result",
    "resolve_max_hint_level",
    "split_steps",
    "template_ids",
]
