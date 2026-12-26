"""应用启动接入：仅在用户已授权时后台预热与轻量自愈，不阻塞界面。"""
from __future__ import annotations

import threading
from datetime import datetime
from typing import TYPE_CHECKING

from .models import ActionId, OptimizationSettings, RunSummary
from .settings import load_optimization_settings

if TYPE_CHECKING:
    from .audit import AuditLog


def startup_actions(settings: OptimizationSettings) -> tuple[ActionId, ...]:
    """返回启动时应执行的已授权动作；未启用或未授权时为空。"""
    if not settings.enabled:
        return ()
    selected: list[ActionId] = []
    if (
        settings.authorized(ActionId.PREWARM)
        and settings.strategy.warm_symbolic_on_startup
    ):
        selected.append(ActionId.PREWARM)
    if settings.authorized(ActionId.SELF_HEAL) and settings.strategy.auto_heal:
        selected.append(ActionId.SELF_HEAL)
    return tuple(selected)


def maybe_run_startup_optimizer(
    elapsed_s: float,
    *,
    background: bool = True,
    settings: OptimizationSettings | None = None,
    audit: AuditLog | None = None,
    now: datetime | None = None,
) -> RunSummary | None:
    """在应用启动时按授权决定是否预热/自愈。

    Args:
        elapsed_s: 本次首屏准备已耗时（秒），记入审计指标 startup_ms。
        background: True 时在守护线程执行，不阻塞首屏；False 用于测试同步执行。
        settings: 优化器设置；None 时从本机读取。
        audit: 审计日志对象；None 时使用默认路径。
        now: 当前时间。

    Returns:
        background=False 时返回运行汇总；未启用/无授权或后台执行时返回 None。
    """
    current = settings or load_optimization_settings()
    if not current.enabled:
        return None
    actions = startup_actions(current)
    if not actions:
        return None
    extra = {"startup_ms": max(0, int(float(elapsed_s) * 1000))}

    def _execute() -> RunSummary | None:
        """执行一次启动期优化动作，任何异常都返回 None。"""
        from .audit import AuditLog
        from .engine import run_actions

        try:
            return run_actions(
                trigger="startup",
                actions=actions,
                confirmed=True,
                settings=current,
                audit=audit or AuditLog(),
                now=now,
                force=False,
                extra_metrics=extra,
            )
        except Exception:
            # 启动优化属于增强能力，任何异常都不得阻断主流程
            return None

    if background:
        threading.Thread(
            target=_execute,
            name="mathcoach-optimizer-startup",
            daemon=True,
        ).start()
        return None
    return _execute()
