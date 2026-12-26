"""安全合规的持续优化后台功能。

设计边界：
- 只读写 MathCoach 自有数据目录与设置，不删除用户文件或学习数据；
- 所有优化动作必须经用户授权与确认，执行前后写入可追溯审计日志；
- 系统后台服务仅在用户显式确认后安装，且只使用当前用户级机制。
"""
from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .engine import run_actions
    from .models import (
        ACTION_ORDER,
        ACTION_SPECS,
        ActionId,
        ActionPreview,
        ActionResult,
        ActionSpec,
        OptimizationSettings,
        RunSummary,
        StrategyParams,
    )

__all__ = [
    "ACTION_ORDER",
    "ACTION_SPECS",
    "ActionId",
    "ActionResult",
    "ActionPreview",
    "ActionSpec",
    "OptimizationSettings",
    "RunSummary",
    "StrategyParams",
    "run_actions",
]

_EXPORTS = {
    "run_actions": ".engine",
    "ACTION_ORDER": ".models",
    "ACTION_SPECS": ".models",
    "ActionId": ".models",
    "ActionPreview": ".models",
    "ActionResult": ".models",
    "ActionSpec": ".models",
    "OptimizationSettings": ".models",
    "RunSummary": ".models",
    "StrategyParams": ".models",
}


def __getattr__(name: str) -> Any:
    """按需解析包级导出：首次访问时才加载执行引擎或动作模型。

    延迟导入：执行引擎会连带拉入数据库维护、预热与自愈动作，仅导入
    设置或模型时不再预先加载。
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
