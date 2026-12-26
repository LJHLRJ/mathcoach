"""可逆优化：执行前记录原值，一键回滚恢复优化器改过的应用内设置。"""
from __future__ import annotations

import json
import os
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path
from typing import Any

from ..config import db_path
from ..memory.settings_repo import SQLiteSettingsStore
from . import guard
from .models import ActionResult
from .strategy import current_utc

ROLLBACK_STATE_VERSION: int = 1
# 只允许回滚这些应用内界面/动效设置，防止回滚写入任意配置
ROLLBACK_KEYS: frozenset[str] = frozenset(
    {
        "dynamic_background_enabled",
        "celebrations_enabled",
        "reduce_motion",
        "background_theme",
        "sound_enabled",
        "feedback_sounds_enabled",
    }
)


def _state_file(path: Path | str | None) -> Path:
    """返回回滚状态文件路径；缺省路径位于优化器目录内。"""
    if path is not None:
        return Path(path)
    return guard.prepare_optimization_file(guard.rollback_state_path())


def _load_state(path: Path | str | None) -> dict[str, Any]:
    """读取回滚状态；缺失或损坏时返回空结构。"""
    target = Path(path) if path is not None else guard.rollback_state_path()
    if not target.exists():
        return {"version": ROLLBACK_STATE_VERSION, "runs": []}
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return {"version": ROLLBACK_STATE_VERSION, "runs": []}
    if not isinstance(data, dict) or not isinstance(data.get("runs"), list):
        return {"version": ROLLBACK_STATE_VERSION, "runs": []}
    return data


def _write_state(state: Mapping[str, Any], path: Path | str | None) -> bool:
    """原子写入回滚状态；失败返回 False。"""
    try:
        target = _state_file(path)
        if path is None:
            guard.validate_under(target, guard.optimization_dir())
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(f".{target.name}.{os.getpid()}.tmp")
        tmp.write_text(
            json.dumps(state, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        os.replace(tmp, target)
    except (OSError, ValueError):
        return False
    return True


def _json_value(value: Any) -> Any:
    """把可回滚设置值规整为 JSON 标量。"""
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    return str(value)


def record_changes(
    run_id: str,
    action_id: str,
    changes: Mapping[str, tuple[Any, Any]],
    *,
    path: Path | str | None = None,
    when: datetime | None = None,
) -> bool:
    """记录一次优化改动的原值与新值，供一键回滚。

    Args:
        run_id: 本次优化运行标识。
        action_id: 产生改动的动作标识。
        changes: ``{设置键: (优化前原值, 优化后新值)}``。
        path: 回滚状态文件路径（测试可注入）。
        when: 记录时间。

    Returns:
        写入成功返回 True。

    Raises:
        ValueError: 键不在回滚白名单内。
    """
    unknown = set(changes) - ROLLBACK_KEYS
    if unknown:
        raise ValueError(f"不允许回滚的设置键：{sorted(unknown)}")
    state = _load_state(path)
    runs = list(state.get("runs", []))
    runs.append(
        {
            "run_id": run_id,
            "action_id": action_id,
            "created_at": current_utc(when).isoformat(),
            "restored": False,
            "restored_at": "",
            "changes": {
                key: {
                    "previous": _json_value(previous),
                    "applied": _json_value(applied),
                }
                for key, (previous, applied) in changes.items()
            },
        }
    )
    state["runs"] = runs
    return _write_state(state, path)


def pending_runs(path: Path | str | None = None) -> list[dict[str, Any]]:
    """返回尚未回滚的改动记录（按时间正序）。"""
    state = _load_state(path)
    return [
        run
        for run in state.get("runs", [])
        if isinstance(run, dict) and not run.get("restored") and run.get("changes")
    ]


def rollback_pending(
    *,
    store_path: Path | str | None = None,
    state_path: Path | str | None = None,
    audit: Any | None = None,
    trigger: str = "manual",
    now: datetime | None = None,
) -> ActionResult:
    """一键回滚全部未恢复的优化改动，恢复为优化前取值。

    多个未回滚记录按从新到旧倒序叠加，最终写回最早的优化前原值。
    只写入白名单内的应用内设置，不删除文件、不触碰学习数据。
    """
    when = current_utc(now)
    pending = pending_runs(state_path)
    if not pending:
        return ActionResult(
            action_id="rollback",
            status="noop",
            detail="没有可回滚的优化改动",
        )
    restore: dict[str, Any] = {}
    for run in reversed(pending):
        for key, change in (run.get("changes") or {}).items():
            if key not in ROLLBACK_KEYS:
                continue
            if isinstance(change, Mapping) and "previous" in change:
                restore[key] = change["previous"]
    if not restore:
        return ActionResult(
            action_id="rollback",
            status="noop",
            detail="没有可回滚的优化改动",
        )
    target = Path(store_path) if store_path is not None else db_path()
    try:
        store = SQLiteSettingsStore(target)
        try:
            store.set_many(restore)
        finally:
            store.close()
        state = _load_state(state_path)
        stamp = when.isoformat()
        for run in state.get("runs", []):
            if isinstance(run, dict) and not run.get("restored") and run.get("changes"):
                run["restored"] = True
                run["restored_at"] = stamp
        _write_state(state, state_path)
    except Exception as exc:
        if audit is not None:
            audit.append(
                run_id=f"rollback-{when.timestamp():.0f}",
                trigger=trigger,
                action_id="rollback",
                phase="rollback",
                authorized=True,
                detail="一键回滚优化改动失败",
                result="failed",
                error_type=type(exc).__name__,
                when=when,
            )
        return ActionResult(
            action_id="rollback",
            status="failed",
            detail="回滚失败，原设置可能未完全恢复",
            error_type=type(exc).__name__,
        )
    result = ActionResult(
        action_id="rollback",
        status="success",
        detail=f"已恢复 {len(restore)} 项优化前设置",
        metrics={"restored_keys": sorted(restore)},
    )
    if audit is not None:
        audit.append(
            run_id=f"rollback-{when.timestamp():.0f}",
            trigger=trigger,
            action_id="rollback",
            phase="rollback",
            authorized=True,
            detail="一键回滚优化改动",
            params={"keys": sorted(restore)},
            metrics=result.metrics,
            result="success",
            when=when,
        )
    return result
