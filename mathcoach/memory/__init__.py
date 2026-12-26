"""本地记忆层：SQLite 持久化、游客内存模式、复习调度。"""
from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .dashboard import DashboardSummary, build_dashboard
    from .path import (
        CardProgress,
        CourseProgress,
        LearningPath,
        build_learning_path,
    )
    from .recheck import RecheckResult, recheck_decision
    from .report import (
        ErrorTrend,
        WeeklyReport,
        build_error_trend,
        build_weekly_report,
    )
    from .repository import (
        DEFAULT_CONSENT,
        CardPracticeCounts,
        InMemoryRepository,
        ReceiptTotals,
        Repository,
        build_repository,
        load_consent,
    )
    from .review_package import (
        REVIEW_PACKAGE_LIMIT_S,
        REVIEW_PACKAGE_SIZE,
        ReviewPackage,
        build_review_package,
    )
    from .scheduler import ReviewPlan, build_plan, next_review

__all__ = [
    "DEFAULT_CONSENT",
    "CardPracticeCounts",
    "CardProgress",
    "CourseProgress",
    "DashboardSummary",
    "ErrorTrend",
    "InMemoryRepository",
    "LearningPath",
    "REVIEW_PACKAGE_LIMIT_S",
    "REVIEW_PACKAGE_SIZE",
    "ReceiptTotals",
    "RecheckResult",
    "Repository",
    "ReviewPackage",
    "ReviewPlan",
    "WeeklyReport",
    "build_dashboard",
    "build_error_trend",
    "build_learning_path",
    "build_plan",
    "build_repository",
    "build_review_package",
    "build_weekly_report",
    "load_consent",
    "next_review",
    "recheck_decision",
]

_EXPORTS = {
    "DashboardSummary": ".dashboard",
    "build_dashboard": ".dashboard",
    "CardProgress": ".path",
    "CourseProgress": ".path",
    "LearningPath": ".path",
    "build_learning_path": ".path",
    "RecheckResult": ".recheck",
    "recheck_decision": ".recheck",
    "ErrorTrend": ".report",
    "WeeklyReport": ".report",
    "build_error_trend": ".report",
    "build_weekly_report": ".report",
    "DEFAULT_CONSENT": ".repository",
    "CardPracticeCounts": ".repository",
    "InMemoryRepository": ".repository",
    "ReceiptTotals": ".repository",
    "Repository": ".repository",
    "build_repository": ".repository",
    "load_consent": ".repository",
    "REVIEW_PACKAGE_LIMIT_S": ".review_package",
    "REVIEW_PACKAGE_SIZE": ".review_package",
    "ReviewPackage": ".review_package",
    "build_review_package": ".review_package",
    "ReviewPlan": ".scheduler",
    "build_plan": ".scheduler",
    "next_review": ".scheduler",
}


def __getattr__(name: str) -> Any:
    """按需解析包级导出：首次访问时才加载对应子模块。

    延迟导入：仪表盘、学习路径、周报、复习包等聚合模块只在页面真正
    使用时加载，仅访问仓储或调度不会预先导入全部子模块。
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
