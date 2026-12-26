"""步骤级错误定位：步骤元数据、判定、存储与 KC 观测。"""
from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .catalog import CATALOG, STEP_SPECS, StepCatalog, load_step_catalog
    from .checker import check_step
    from .models import (
        StepAttempt,
        StepObservation,
        StepRun,
        StepSpec,
        StepVerdict,
        observations_for,
    )
    from .service import StepRecorder
    from .store import StepStore

__all__ = [
    "CATALOG",
    "STEP_SPECS",
    "StepAttempt",
    "StepCatalog",
    "StepObservation",
    "StepRecorder",
    "StepRun",
    "StepSpec",
    "StepStore",
    "StepVerdict",
    "check_step",
    "load_step_catalog",
    "observations_for",
]

_EXPORTS = {
    "CATALOG": ".catalog",
    "STEP_SPECS": ".catalog",
    "StepCatalog": ".catalog",
    "load_step_catalog": ".catalog",
    "check_step": ".checker",
    "StepAttempt": ".models",
    "StepObservation": ".models",
    "StepRun": ".models",
    "StepSpec": ".models",
    "StepVerdict": ".models",
    "observations_for": ".models",
    "StepRecorder": ".service",
    "StepStore": ".store",
}


def __getattr__(name: str) -> Any:
    """按需解析包级导出：首次访问时才加载对应子模块。

    延迟导入：步骤目录加载与符号验证都只在真正使用步骤功能时触发，
    仅访问步骤存储或模型不会解析目录。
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
