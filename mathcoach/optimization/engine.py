"""优化执行引擎：授权校验、执行前告知、逐动作审计与异常隔离。"""
from __future__ import annotations

import time
from collections.abc import Iterable, Mapping
from datetime import datetime
from pathlib import Path
from typing import Any, Callable
from uuid import uuid4

from . import db, experience, prewarm, self_heal
from .audit import AuditLog
from .models import (
    ACTION_ORDER,
    ACTION_SPECS,
    ActionId,
    ActionResult,
    ActionPreview,
    OptimizationSettings,
    RunSummary,
)
from .preview import build_previews
from .settings import load_optimization_settings
from .strategy import current_utc

_HANDLERS: dict[
    ActionId,
    Callable[..., ActionResult],
] = {
    ActionId.DB_MAINTENANCE: db.run,
    ActionId.PREWARM: prewarm.run,
    ActionId.SELF_HEAL: self_heal.run,
    ActionId.EXPERIENCE: experience.run,
}


def _coerce_action(item: object) -> ActionId | None:
    """把字符串或 ActionId 规整为 ActionId；未知返回 None。"""
    if isinstance(item, ActionId):
        return item
    key = str(item).strip().lower()
    for action in ACTION_ORDER:
        if action.value == key:
            return action
    return None


def run_actions(
    *,
    trigger: str,
    actions: Iterable[ActionId | str] | None = None,
    confirmed: bool,
    settings: OptimizationSettings | None = None,
    audit: AuditLog | None = None,
    audit_path: Path | str | None = None,
    now: datetime | None = None,
    run_id: str | None = None,
    force: bool = False,
    extra_metrics: Mapping[str, Any] | None = None,
) -> RunSummary:
    """执行已授权的优化动作，并为每个动作写入可追溯审计记录。

    Args:
        trigger: 触发来源：``manual`` / ``startup`` / ``service`` / ``cli``。
        actions: 要执行的动作；None 表示全部已授权动作。
        confirmed: 是否已获用户确认；False 时只记录 skipped/unauthorized。
        settings: 优化器设置；None 时从本机读取。
        audit: 审计日志对象；None 时使用默认路径。
        audit_path: 自定义审计日志路径（测试用）。
        now: 当前时间。
        run_id: 本次运行标识；None 时自动生成。
        force: 手动确认时为 True，允许低于阈值也执行 VACUUM。
        extra_metrics: 附加到审计指标（如启动耗时）。

    Returns:
        ``RunSummary``；单个动作失败不会中断其余动作。
    """
    started_at = current_utc(now)
    run_id = run_id or uuid4().hex
    settings = settings or load_optimization_settings()
    audit = audit or AuditLog(audit_path)
    previews = build_previews(settings, now=started_at)
    preview_map: dict[ActionId, ActionPreview] = {
        preview.action_id: preview for preview in previews
    }
    if actions is None:
        requested_raw: list[object] = [
            action for action in ACTION_ORDER if settings.authorized(action)
        ]
    else:
        requested_raw = list(actions)

    results: list[ActionResult] = []
    total_start = time.perf_counter()

    for raw in requested_raw:
        action = _coerce_action(raw)
        if action is None:
            detail = f"未知动作：{str(raw)[:40]}"
            audit.append(
                run_id=run_id,
                trigger=trigger,
                action_id=str(raw)[:64],
                phase="execute",
                authorized=False,
                detail=detail,
                result="failed",
                error_type="UnknownAction",
                when=started_at,
            )
            results.append(
                ActionResult(
                    action_id=str(raw)[:64],
                    status="failed",
                    detail=detail,
                    error_type="UnknownAction",
                )
            )
            continue
        spec = ACTION_SPECS[action]
        if not settings.enabled:
            detail = f"优化器未启用，跳过：{spec.title}"
            audit.append(
                run_id=run_id,
                trigger=trigger,
                action_id=action.value,
                phase="execute",
                authorized=False,
                detail=detail,
                result="unauthorized",
                when=started_at,
            )
            results.append(
                ActionResult(action_id=action.value, status="unauthorized", detail=detail)
            )
            continue
        if action not in settings.actions:
            detail = f"未授权动作，未执行：{spec.title}"
            audit.append(
                run_id=run_id,
                trigger=trigger,
                action_id=action.value,
                phase="execute",
                authorized=False,
                detail=detail,
                result="unauthorized",
                when=started_at,
            )
            results.append(
                ActionResult(action_id=action.value, status="unauthorized", detail=detail)
            )
            continue
        if not confirmed:
            detail = f"等待用户确认，未执行：{spec.title}"
            audit.append(
                run_id=run_id,
                trigger=trigger,
                action_id=action.value,
                phase="preview",
                authorized=True,
                detail=detail,
                result="skipped",
                when=started_at,
            )
            results.append(
                ActionResult(action_id=action.value, status="skipped", detail=detail)
            )
            continue

        preview = preview_map.get(action)
        estimated = preview.estimated if preview else ""
        audit.append(
            run_id=run_id,
            trigger=trigger,
            action_id=action.value,
            phase="preview",
            authorized=True,
            detail=(
                f"{spec.title}：范围：{spec.scope}；预期：{spec.expected_effect}；"
                f"可逆性：{spec.reversible}"
            ),
            params={"estimated": estimated},
            result="prepared",
            when=started_at,
        )
        action_start = time.perf_counter()
        handler = _HANDLERS[action]
        try:
            result = handler(
                settings,
                run_id=run_id,
                trigger=trigger,
                force=force,
                now=started_at,
            )
        except Exception as exc:  # 单个动作异常不影响其他动作与服务进程
            result = ActionResult(
                action_id=action.value,
                status="failed",
                detail="执行异常，已隔离并记录",
                error_type=type(exc).__name__,
            )
        duration_ms = int((time.perf_counter() - action_start) * 1000)
        result = result.with_duration(duration_ms)
        logged_metrics: dict[str, Any] = dict(result.metrics)
        if extra_metrics:
            logged_metrics.update(dict(extra_metrics))
        audit.append(
            run_id=run_id,
            trigger=trigger,
            action_id=action.value,
            phase="execute",
            authorized=True,
            detail=result.detail,
            params={"force": bool(force)},
            metrics=logged_metrics,
            result=result.status,
            error_type=result.error_type,
            when=started_at,
        )
        results.append(result)

    duration_ms = int((time.perf_counter() - total_start) * 1000)
    return RunSummary(
        run_id=run_id,
        trigger=trigger,
        confirmed=confirmed,
        started_at=started_at,
        duration_ms=duration_ms,
        results=tuple(results),
        previews=previews,
    )
