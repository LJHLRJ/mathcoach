"""启动与判题预热：提前启动符号验证 worker，降低首次表达式判题等待。"""
from __future__ import annotations

from datetime import datetime

from .models import ActionResult, OptimizationSettings


def run(
    settings: OptimizationSettings,
    *,
    run_id: str,
    trigger: str,
    force: bool = False,
    now: datetime | None = None,
) -> ActionResult:
    """预热常驻符号验证 worker；只影响当前进程内存。"""
    from ..verify.symbolic import symbolic_worker_ready, warm_symbolic_worker

    ready_before = symbolic_worker_ready()
    ready_after = warm_symbolic_worker()
    metrics = {
        "worker_ready_before": ready_before,
        "worker_ready_after": ready_after,
    }
    if ready_after:
        detail = (
            "符号验证 worker 已就绪（预热前已就绪）"
            if ready_before
            else "符号验证 worker 预热完成"
        )
        return ActionResult(
            action_id="prewarm",
            status="success",
            detail=detail,
            metrics=metrics,
        )
    return ActionResult(
        action_id="prewarm",
        status="failed",
        detail="符号验证 worker 预热失败，将回退到首次判题时启动",
        metrics=metrics,
        error_type="PrewarmUnavailable",
    )
