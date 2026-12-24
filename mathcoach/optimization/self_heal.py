"""内存与进程自愈：限制缓存、重置僵死 worker、修复非法优化器设置。"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from .models import ActionResult, OptimizationSettings
from .settings import repair_optimization_settings


def run(
    settings: OptimizationSettings,
    *,
    run_id: str,
    trigger: str,
    force: bool = False,
    now: datetime | None = None,
) -> ActionResult:
    """执行轻量自愈；不改学习数据，不删除文件。"""
    from ..verify.symbolic import (
        close_symbolic_pool,
        configure_verdict_cache_limit,
        symbolic_worker_alive,
        symbolic_worker_ready,
    )

    metrics: dict[str, Any] = {}
    notes: list[str] = []
    errors: list[str] = []

    try:
        cache = configure_verdict_cache_limit(settings.strategy.verdict_cache_max)
        metrics["cache_limit_before"] = cache["limit_before"]
        metrics["cache_limit_after"] = cache["limit_after"]
        metrics["cache_entries_before"] = cache["entries_before"]
        metrics["cache_entries_after"] = cache["entries_after"]
        metrics["cache_trimmed"] = cache["trimmed"]
        if cache["limit_before"] != cache["limit_after"]:
            notes.append(
                f"判题缓存上限 {cache['limit_before']} → {cache['limit_after']}"
            )
        if cache["trimmed"]:
            notes.append(f"释放 {cache['trimmed']} 条过期缓存")
    except Exception as exc:
        errors.append("判题缓存")
        metrics["cache_error"] = type(exc).__name__

    try:
        ready = symbolic_worker_ready()
        alive = symbolic_worker_alive()
        metrics["worker_ready"] = ready
        metrics["worker_alive"] = alive
        if ready and not alive:
            close_symbolic_pool()
            metrics["worker_reset"] = True
            notes.append("检测到 worker 僵死并已重置连接池")
        else:
            metrics["worker_reset"] = False
    except Exception as exc:
        errors.append("worker")
        metrics["worker_error"] = type(exc).__name__

    try:
        repaired = repair_optimization_settings()
        metrics["repaired_settings"] = list(repaired)
        if repaired:
            notes.append(f"修复非法优化器设置：{', '.join(repaired)}")
    except Exception as exc:
        errors.append("设置")
        metrics["settings_error"] = type(exc).__name__

    try:
        from . import guard
        from .db import collect_stats

        main = guard.managed_sqlite_paths()[0]
        stats = collect_stats(main, integrity=False)
        accessible = (not stats.exists) or not stats.error
        metrics["db_accessible"] = accessible
        if stats.exists and stats.error:
            errors.append("数据文件暂不可读")
            metrics["db_error"] = stats.error
    except Exception as exc:
        metrics["db_accessible"] = False
        metrics["db_error"] = type(exc).__name__

    if errors:
        detail = "自愈未完全成功：" + "、".join(errors)
        if notes:
            detail += "；" + "；".join(notes)
        return ActionResult(
            action_id="self_heal",
            status="failed",
            detail=detail,
            metrics=metrics,
            error_type="SelfHealPartialFailure",
        )
    if not notes:
        return ActionResult(
            action_id="self_heal",
            status="noop",
            detail="运行状态正常，无需修复",
            metrics=metrics,
        )
    return ActionResult(
        action_id="self_heal",
        status="success",
        detail="；".join(notes),
        metrics=metrics,
    )
