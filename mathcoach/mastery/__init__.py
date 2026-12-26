"""掌握度增强：速度观测权重、KC 影子视图与弱正确判定；不修改 BKT 公式。"""
from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .kc_view import (
        MAX_PROGRESS,
        WEAK_KC_THRESHOLD,
        KCProgress,
        build_kc_progress,
        kc_card_ids,
        weak_kc_recommendations,
    )
    from .repair import (
        RepairItem,
        RepairPlan,
        build_repair_plan,
    )
    from .speed import (
        DEFAULT_FLOOR_WEIGHT,
        DEFAULT_MAX_DURATION_S,
        DEFAULT_MIN_SAMPLES,
        DEFAULT_POLICY,
        DEFAULT_REFERENCE_S,
        DEFAULT_WEAK_RATIO,
        SpeedPolicy,
        is_weak_correct,
        load_speed_policy,
        normalize_duration,
        observation_weight,
        quality_for_correct,
        reference_seconds_from_history,
    )

__all__ = [
    "DEFAULT_FLOOR_WEIGHT",
    "DEFAULT_MAX_DURATION_S",
    "DEFAULT_MIN_SAMPLES",
    "DEFAULT_POLICY",
    "DEFAULT_REFERENCE_S",
    "DEFAULT_WEAK_RATIO",
    "MAX_PROGRESS",
    "WEAK_KC_THRESHOLD",
    "KCProgress",
    "RepairItem",
    "RepairPlan",
    "SpeedPolicy",
    "build_kc_progress",
    "build_repair_plan",
    "is_weak_correct",
    "kc_card_ids",
    "load_speed_policy",
    "normalize_duration",
    "observation_weight",
    "quality_for_correct",
    "reference_seconds_from_history",
    "weak_kc_recommendations",
]

_EXPORTS = {
    "MAX_PROGRESS": ".kc_view",
    "WEAK_KC_THRESHOLD": ".kc_view",
    "KCProgress": ".kc_view",
    "build_kc_progress": ".kc_view",
    "kc_card_ids": ".kc_view",
    "weak_kc_recommendations": ".kc_view",
    "RepairItem": ".repair",
    "RepairPlan": ".repair",
    "build_repair_plan": ".repair",
    "DEFAULT_FLOOR_WEIGHT": ".speed",
    "DEFAULT_MAX_DURATION_S": ".speed",
    "DEFAULT_MIN_SAMPLES": ".speed",
    "DEFAULT_POLICY": ".speed",
    "DEFAULT_REFERENCE_S": ".speed",
    "DEFAULT_WEAK_RATIO": ".speed",
    "SpeedPolicy": ".speed",
    "is_weak_correct": ".speed",
    "load_speed_policy": ".speed",
    "normalize_duration": ".speed",
    "observation_weight": ".speed",
    "quality_for_correct": ".speed",
    "reference_seconds_from_history": ".speed",
}


def __getattr__(name: str) -> Any:
    """按需解析包级导出：首次访问时才加载对应子模块。

    延迟导入：速度权重只在答题结算路径使用，KC 影子视图与修复计划
    只在仪表盘/学习路径/复习包页面使用，导入速度函数不再连带加载。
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
