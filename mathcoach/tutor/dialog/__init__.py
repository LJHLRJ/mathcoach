"""追问引擎：L3–L4 追问、三档判定与效果信号。

边界：
- 追问数学内容来自 ``content/dialog/*.yaml``，并经 verify 预检；
- LLM 只改写问法，数字/表达式/答案不得由模型自由生成；
- 判定独立于 domain/judge，不改判分、BKT、FSRS 或错题复习。
"""
from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .builder import build_follow_up
    from .catalog import (
        CATALOG,
        DEFAULT_DIALOG_DIR,
        SPECS,
        DialogCatalog,
        DialogCatalogError,
        VerifyFn,
        default_verify,
        load_dialog_catalog,
    )
    from .judge import (
        HIT_COVERAGE,
        PARTIAL_COVERAGE,
        PARTIAL_RELATIVE,
        judge_follow_up,
    )
    from .models import (
        DialogEvent,
        DialogEventKind,
        DialogOutcome,
        FollowUp,
        FollowUpBuild,
        FollowUpSpec,
        FollowUpWording,
    )
    from .store import (
        DIALOG_DB_ENV,
        DIALOG_DB_NAME,
        DIALOG_TABLE,
        DialogStore,
        dialog_db_path,
    )
    from .wording import (
        MAX_PROMPT_CHARS,
        PROMPT_VERSION,
        SYSTEM_FOLLOW_UP,
        FollowUpClient,
        build_follow_up_client,
        build_follow_up_prompt,
        generate_follow_up_wording,
        validate_follow_up_wording,
    )

__all__ = [
    "CATALOG",
    "DEFAULT_DIALOG_DIR",
    "DIALOG_DB_ENV",
    "DIALOG_DB_NAME",
    "DIALOG_TABLE",
    "HIT_COVERAGE",
    "MAX_PROMPT_CHARS",
    "PARTIAL_COVERAGE",
    "PARTIAL_RELATIVE",
    "PROMPT_VERSION",
    "SPECS",
    "SYSTEM_FOLLOW_UP",
    "DialogCatalog",
    "DialogCatalogError",
    "DialogEvent",
    "DialogEventKind",
    "DialogOutcome",
    "DialogStore",
    "FollowUp",
    "FollowUpBuild",
    "FollowUpClient",
    "FollowUpSpec",
    "FollowUpWording",
    "VerifyFn",
    "build_follow_up",
    "build_follow_up_client",
    "build_follow_up_prompt",
    "default_verify",
    "dialog_db_path",
    "generate_follow_up_wording",
    "judge_follow_up",
    "load_dialog_catalog",
    "validate_follow_up_wording",
]

_EXPORTS = {
    "build_follow_up": ".builder",
    "CATALOG": ".catalog",
    "DEFAULT_DIALOG_DIR": ".catalog",
    "SPECS": ".catalog",
    "DialogCatalog": ".catalog",
    "DialogCatalogError": ".catalog",
    "VerifyFn": ".catalog",
    "default_verify": ".catalog",
    "load_dialog_catalog": ".catalog",
    "HIT_COVERAGE": ".judge",
    "PARTIAL_COVERAGE": ".judge",
    "PARTIAL_RELATIVE": ".judge",
    "judge_follow_up": ".judge",
    "DialogEvent": ".models",
    "DialogEventKind": ".models",
    "DialogOutcome": ".models",
    "FollowUp": ".models",
    "FollowUpBuild": ".models",
    "FollowUpSpec": ".models",
    "FollowUpWording": ".models",
    "DIALOG_DB_ENV": ".store",
    "DIALOG_DB_NAME": ".store",
    "DIALOG_TABLE": ".store",
    "DialogStore": ".store",
    "dialog_db_path": ".store",
    "MAX_PROMPT_CHARS": ".wording",
    "PROMPT_VERSION": ".wording",
    "SYSTEM_FOLLOW_UP": ".wording",
    "FollowUpClient": ".wording",
    "build_follow_up_client": ".wording",
    "build_follow_up_prompt": ".wording",
    "generate_follow_up_wording": ".wording",
    "validate_follow_up_wording": ".wording",
}


def __getattr__(name: str) -> Any:
    """按需解析包级导出：首次访问时才加载对应子模块。

    延迟导入：追问目录解析、构建器与判定仅在真正需要追问时加载，
    仅访问追问存储或事件模型不会连带解析 ``content/dialog``。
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
