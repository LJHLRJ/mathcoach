"""安全合规的持续优化后台功能。

设计边界：
- 只读写 MathCoach 自有数据目录与设置，不删除用户文件或学习数据；
- 所有优化动作必须经用户授权与确认，执行前后写入可追溯审计日志；
- 系统后台服务仅在用户显式确认后安装，且只使用当前用户级机制。
"""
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
