"""教学链路：KC 目录、教案生成、Gate、出题与作答回流。

边界：
- 教案与出题分成独立调用；Gate 通过后才允许出题；
- 出题参数由确定性代码生成，verify 做数学终审；
- 不修改 domain/verify/memory 的现有逻辑，也不直接写 BKT 表。
"""
from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .attempts import (
        DELAYED_WEIGHT,
        IMMEDIATE_WEIGHT,
        MAX_IMMEDIATE_DROP,
        PRETEST_WEIGHT,
        TeachingAttempt,
        apply_attempt,
    )
    from .catalog import (
        CATALOG,
        DEFAULT_KC_DIR,
        EXERCISE_KC,
        KC_BY_ID,
        KC_F1,
        KC_F1_ID,
        KC_P1,
        KC_P1_ID,
        KC_R1,
        KC_R1_ID,
        UNIT_TRIG_002,
        KCCatalog,
        KCCatalogError,
        load_catalog,
    )
    from .gate import GateResult, default_verify, review_lesson
    from .generation import (
        SCHEMA_IDENTITY,
        SCHEMA_QUADRANT,
        SCHEMA_TAN,
        SCHEMAS,
        ProblemSchema,
        QuestionClient,
        QuestionNarrator,
        TemplateQuestionNarrator,
        build_draft,
        build_question_narrator,
        generate_question,
        validate_wording,
    )
    from .lesson import (
        LessonClient,
        LessonNarrator,
        LLMLessonNarrator,
        build_lesson,
        build_template_lesson,
    )
    from .mastery_store import (
        SHADOW_DB_ENV,
        SHADOW_DB_NAME,
        SHADOW_TABLE,
        KCMasteryStore,
        shadow_db_path,
    )
    from .models import (
        ChainOutcome,
        CheckQuestion,
        GateIssue,
        GeneratedQuestion,
        KnowledgeComponent,
        LessonOutcome,
        LessonPlan,
        LessonSection,
        MathClaimModel,
        QuestionDraft,
        QuestionOutcome,
        QuestionWording,
        TeachingUnit,
        WorkedStep,
    )
    from .pipeline import run_teaching_chain

__all__ = [
    "CATALOG",
    "DEFAULT_KC_DIR",
    "DELAYED_WEIGHT",
    "EXERCISE_KC",
    "IMMEDIATE_WEIGHT",
    "KC_BY_ID",
    "KC_F1",
    "KC_F1_ID",
    "KC_P1",
    "KC_P1_ID",
    "KC_R1",
    "KC_R1_ID",
    "KCCatalog",
    "KCCatalogError",
    "KCMasteryStore",
    "MAX_IMMEDIATE_DROP",
    "PRETEST_WEIGHT",
    "SCHEMAS",
    "SCHEMA_IDENTITY",
    "SCHEMA_QUADRANT",
    "SCHEMA_TAN",
    "SHADOW_DB_ENV",
    "SHADOW_DB_NAME",
    "SHADOW_TABLE",
    "UNIT_TRIG_002",
    "ChainOutcome",
    "CheckQuestion",
    "GateIssue",
    "GateResult",
    "GeneratedQuestion",
    "KnowledgeComponent",
    "LLMLessonNarrator",
    "LessonClient",
    "LessonNarrator",
    "LessonOutcome",
    "LessonPlan",
    "LessonSection",
    "MathClaimModel",
    "ProblemSchema",
    "QuestionClient",
    "QuestionDraft",
    "QuestionNarrator",
    "QuestionOutcome",
    "QuestionWording",
    "TeachingAttempt",
    "TeachingUnit",
    "TemplateQuestionNarrator",
    "WorkedStep",
    "apply_attempt",
    "build_draft",
    "build_lesson",
    "build_question_narrator",
    "build_template_lesson",
    "default_verify",
    "generate_question",
    "load_catalog",
    "review_lesson",
    "run_teaching_chain",
    "shadow_db_path",
    "validate_wording",
]

_EXPORTS = {
    "DELAYED_WEIGHT": ".attempts",
    "IMMEDIATE_WEIGHT": ".attempts",
    "MAX_IMMEDIATE_DROP": ".attempts",
    "PRETEST_WEIGHT": ".attempts",
    "TeachingAttempt": ".attempts",
    "apply_attempt": ".attempts",
    "CATALOG": ".catalog",
    "DEFAULT_KC_DIR": ".catalog",
    "EXERCISE_KC": ".catalog",
    "KC_BY_ID": ".catalog",
    "KC_F1": ".catalog",
    "KC_F1_ID": ".catalog",
    "KC_P1": ".catalog",
    "KC_P1_ID": ".catalog",
    "KC_R1": ".catalog",
    "KC_R1_ID": ".catalog",
    "UNIT_TRIG_002": ".catalog",
    "KCCatalog": ".catalog",
    "KCCatalogError": ".catalog",
    "load_catalog": ".catalog",
    "GateResult": ".gate",
    "default_verify": ".gate",
    "review_lesson": ".gate",
    "SCHEMA_IDENTITY": ".generation",
    "SCHEMA_QUADRANT": ".generation",
    "SCHEMA_TAN": ".generation",
    "SCHEMAS": ".generation",
    "ProblemSchema": ".generation",
    "QuestionClient": ".generation",
    "QuestionNarrator": ".generation",
    "TemplateQuestionNarrator": ".generation",
    "build_draft": ".generation",
    "build_question_narrator": ".generation",
    "generate_question": ".generation",
    "validate_wording": ".generation",
    "LessonClient": ".lesson",
    "LessonNarrator": ".lesson",
    "LLMLessonNarrator": ".lesson",
    "build_lesson": ".lesson",
    "build_template_lesson": ".lesson",
    "SHADOW_DB_ENV": ".mastery_store",
    "SHADOW_DB_NAME": ".mastery_store",
    "SHADOW_TABLE": ".mastery_store",
    "KCMasteryStore": ".mastery_store",
    "shadow_db_path": ".mastery_store",
    "ChainOutcome": ".models",
    "CheckQuestion": ".models",
    "GateIssue": ".models",
    "GeneratedQuestion": ".models",
    "KnowledgeComponent": ".models",
    "LessonOutcome": ".models",
    "LessonPlan": ".models",
    "LessonSection": ".models",
    "MathClaimModel": ".models",
    "QuestionDraft": ".models",
    "QuestionOutcome": ".models",
    "QuestionWording": ".models",
    "TeachingUnit": ".models",
    "WorkedStep": ".models",
    "run_teaching_chain": ".pipeline",
}


def __getattr__(name: str) -> Any:
    """按需解析包级导出：首次访问时才加载对应子模块。

    延迟导入：KC 目录、Gate、生成与教案管线只在真正使用教学链路时加载，
    仅导入追问存储或模型不再连带加载整套目录与校验模块。
    """
    module_name = _EXPORTS.get(name)
    if module_name is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(import_module(module_name, __name__), name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    """返回包内可用名字，包含懒加载导出。"""
    return sorted(set(globals()) | set(__all__))
