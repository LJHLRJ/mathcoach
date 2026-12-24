"""优化策略判定：何时执行、是否值得压缩、授权过滤。"""
from __future__ import annotations

from datetime import datetime, timezone

from .models import ActionId, OptimizationSettings, StrategyParams, parse_bool

DEFAULT_STRATEGY = StrategyParams()


def current_utc(now: datetime | None = None) -> datetime:
    """返回带 UTC 时区的当前时间或规范化传入时间。"""
    if now is None:
        return datetime.now(timezone.utc)
    if now.tzinfo is None:
        return now.replace(tzinfo=timezone.utc)
    return now.astimezone(timezone.utc)


def parse_timestamp(value: object) -> datetime | None:
    """解析 ISO 时间戳；无法解析时返回 None。"""
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return current_utc(parsed)


def is_maintenance_due(
    now: datetime,
    last_success: datetime | None,
    strategy: StrategyParams,
) -> bool:
    """判断自库维护是否到期：首次或超过最小间隔即到期。"""
    if last_success is None:
        return True
    current = current_utc(now)
    elapsed_hours = (current - current_utc(last_success)).total_seconds() / 3600
    return elapsed_hours >= strategy.maintenance_min_interval_hours


def should_vacuum(
    *,
    free_bytes: int,
    strategy: StrategyParams,
    force: bool,
) -> bool:
    """判断是否值得执行 VACUUM。

    手动确认（force=True）时只要有空闲页就压缩；后台定时仅在
    空闲页达到策略阈值时压缩，避免每次调度都重写整个数据库。
    """
    if free_bytes <= 0:
        return False
    if force:
        return True
    threshold = max(0, strategy.vacuum_min_reclaim_mb) * 1024 * 1024
    return free_bytes >= threshold


def should_checkpoint_wal(*, wal_bytes: int, strategy: StrategyParams, force: bool) -> bool:
    """判断是否需要截断 WAL：手动确认、存在 WAL 或达到阈值时执行。"""
    if force:
        return True
    if wal_bytes > 0:
        return True
    threshold = max(1, strategy.wal_checkpoint_threshold_mb) * 1024 * 1024
    return wal_bytes >= threshold


def authorized_actions(settings: OptimizationSettings) -> tuple[ActionId, ...]:
    """按固定顺序返回用户已授权且优化器已启用的动作。"""
    from .models import ACTION_ORDER

    if not settings.enabled:
        return ()
    return tuple(action for action in ACTION_ORDER if action in settings.actions)


def service_actions(
    settings: OptimizationSettings,
    *,
    now: datetime,
    last_maintenance_at: datetime | None,
) -> tuple[tuple[ActionId, ...], str]:
    """决定后台服务本次应执行的动作与原因。

    后台服务只负责周期性的自库维护；启动预热、自愈与体验调整发生在应用进程内
    或用户手动确认时。
    """
    if not settings.enabled:
        return (), "优化器未启用"
    if not settings.authorized(ActionId.DB_MAINTENANCE):
        return (), "未授权自库维护"
    if not is_maintenance_due(now, last_maintenance_at, settings.strategy):
        return (), "未到最小维护间隔"
    return (ActionId.DB_MAINTENANCE,), "到期执行自库维护"


def strategy_diff_note(
    previous: StrategyParams, current: StrategyParams
) -> str:
    """生成策略变化摘要，供设置保存后审计展示。"""
    before = previous.to_mapping()
    after = current.to_mapping()
    changed = [key for key in after if before.get(key) != after.get(key)]
    return "、".join(changed) if changed else "无变化"


__all__ = [
    "DEFAULT_STRATEGY",
    "authorized_actions",
    "current_utc",
    "is_maintenance_due",
    "parse_bool",
    "parse_timestamp",
    "service_actions",
    "should_checkpoint_wal",
    "should_vacuum",
    "strategy_diff_note",
]
