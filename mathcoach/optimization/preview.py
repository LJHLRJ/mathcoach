"""执行前预览：汇总优化范围、预期效果与当前可回收空间估算。"""
from __future__ import annotations

from datetime import datetime

from . import guard
from .db import collect_stats
from .experience import LIGHT_PROFILE, current_experience_values
from .models import (
    ACTION_ORDER,
    ACTION_SPECS,
    ActionId,
    ActionPreview,
    MEGABYTE,
    OptimizationSettings,
)
from .strategy import current_utc


def _db_estimate(settings: OptimizationSettings) -> tuple[str, bool]:
    """统计自有 SQLite 总量、WAL 与空闲页，给出估算文本。"""
    try:
        stores = [store for store in guard.managed_sqlite_paths()]
        stats = [
            collect_stats(store, integrity=False)
            for store in stores
            if store.path.exists()
        ]
    except Exception:
        return "无法读取数据文件统计", False
    if not stats:
        return "尚未创建 MathCoach 数据文件", False
    total = sum(item.total_bytes for item in stats)
    wal = sum(item.wal_bytes for item in stats)
    free = sum(item.free_bytes for item in stats)
    will_change = wal > 0 or free > 0
    text = (
        f"自有 SQLite {len(stats)} 个，共 {total / MEGABYTE:.2f} MB，"
        f"WAL {wal / MEGABYTE:.2f} MB，可回收空闲页约 {free / MEGABYTE:.2f} MB"
    )
    return text, will_change


def _prewarm_estimate() -> tuple[str, bool]:
    """读取 worker 当前状态。"""
    try:
        from ..verify.symbolic import symbolic_worker_ready

        ready = symbolic_worker_ready()
    except Exception:
        return "无法读取符号验证 worker 状态", True
    return ("符号验证 worker 已就绪" if ready else "符号验证 worker 尚未启动"), (not ready)


def _self_heal_estimate(settings: OptimizationSettings) -> tuple[str, bool]:
    """读取缓存上限与 worker 状态，估算是否需要自愈。"""
    try:
        from ..verify.symbolic import (
            symbolic_worker_alive,
            symbolic_worker_ready,
            verdict_cache_limit,
            verdict_cache_size,
        )

        size = verdict_cache_size()
        limit = verdict_cache_limit()
        ready = symbolic_worker_ready()
        alive = symbolic_worker_alive()
    except Exception:
        return "无法读取内存与 worker 状态", True
    target = settings.strategy.verdict_cache_max
    will_change = (
        limit != target
        or size > target
        or (ready and not alive)
    )
    worker_state = "已就绪" if ready else "未启动"
    if ready and not alive:
        worker_state = "已就绪但进程不在（僵死）"
    return (
        f"判题缓存 {size}/{limit} 条，目标上限 {target} 条；worker {worker_state}",
        will_change,
    )


def _experience_estimate() -> tuple[str, bool]:
    """对比当前体验设置与轻量档，列出将要变更的键。"""
    try:
        current = current_experience_values()
    except Exception:
        return "无法读取当前体验设置", True
    diffs = [
        key for key, target in LIGHT_PROFILE.items() if current.get(key) != target
    ]
    if not diffs:
        return "当前已处于轻量流畅档", False
    return f"将调整 {len(diffs)} 项应用内设置：{', '.join(sorted(diffs))}", True


def build_previews(
    settings: OptimizationSettings,
    *,
    now: datetime | None = None,
) -> tuple[ActionPreview, ...]:
    """为全部优化动作生成预览；不写文件、不改设置。"""
    _ = current_utc(now)
    db_text, db_change = _db_estimate(settings)
    prewarm_text, prewarm_change = _prewarm_estimate()
    heal_text, heal_change = _self_heal_estimate(settings)
    experience_text, experience_change = _experience_estimate()
    estimates = {
        ActionId.DB_MAINTENANCE: (db_text, db_change),
        ActionId.PREWARM: (prewarm_text, prewarm_change),
        ActionId.SELF_HEAL: (heal_text, heal_change),
        ActionId.EXPERIENCE: (experience_text, experience_change),
    }
    previews: list[ActionPreview] = []
    for action in ACTION_ORDER:
        spec = ACTION_SPECS[action]
        estimated, will_change = estimates[action]
        previews.append(
            ActionPreview(
                action_id=action,
                title=spec.title,
                scope=spec.scope,
                expected_effect=spec.expected_effect,
                reversible=spec.reversible,
                estimated=estimated,
                authorized=settings.authorized(action),
                will_change=will_change,
            )
        )
    return tuple(previews)


def format_preview_text(previews: tuple[ActionPreview, ...] | list[ActionPreview]) -> str:
    """把预览列表渲染为适合终端或界面展示的纯文本。"""
    lines: list[str] = []
    for preview in previews:
        flag = "已授权" if preview.authorized else "未授权"
        lines.append(f"[{flag}] {preview.title}")
        lines.append(f"  范围：{preview.scope}")
        lines.append(f"  预期效果：{preview.expected_effect}")
        lines.append(f"  可逆性：{preview.reversible}")
        lines.append(f"  当前估算：{preview.estimated}")
    return "\n".join(lines)
