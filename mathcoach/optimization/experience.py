"""可逆体验优化：切换到轻量流畅档，执行前记录原值供一键回滚。"""
from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any

from ..config import db_path
from ..memory.settings_repo import SQLiteSettingsStore
from .models import ActionResult, OptimizationSettings, parse_bool
from .rollback import record_changes
from .settings import read_raw_values

EXPERIENCE_PROFILE: str = "light"
LIGHT_PROFILE: dict[str, Any] = {
    "dynamic_background_enabled": False,
    "celebrations_enabled": False,
    "reduce_motion": True,
    "background_theme": "none",
}
EXPERIENCE_DEFAULTS: dict[str, Any] = {
    "dynamic_background_enabled": False,
    "celebrations_enabled": True,
    "reduce_motion": False,
    "background_theme": "none",
}
_BOOL_KEYS = frozenset(
    {"dynamic_background_enabled", "celebrations_enabled", "reduce_motion"}
)


def current_experience_values(
    path: Path | str | None = None,
) -> dict[str, Any]:
    """读取当前生效的体验相关设置；缺失键按应用默认值计算。"""
    raw = read_raw_values(path)
    values: dict[str, Any] = {}
    for key, default in EXPERIENCE_DEFAULTS.items():
        if key in _BOOL_KEYS:
            values[key] = parse_bool(raw.get(key), bool(default))
        else:
            value = raw.get(key, default)
            values[key] = str(value) if value is not None else str(default)
    return values


def run(
    settings: OptimizationSettings,
    *,
    run_id: str,
    trigger: str,
    force: bool = False,
    now: datetime | None = None,
) -> ActionResult:
    """切换到轻量档；仅修改应用内动效/背景设置，并先写回滚快照。"""
    target = db_path()
    current = current_experience_values(target)
    changes = {
        key: (current.get(key), new)
        for key, new in LIGHT_PROFILE.items()
        if current.get(key) != new
    }
    if not changes:
        return ActionResult(
            action_id="experience",
            status="noop",
            detail="当前已处于轻量流畅档，无需修改",
            metrics={"profile": EXPERIENCE_PROFILE, "changed_keys": []},
        )
    try:
        recorded = record_changes(run_id, "experience", changes)
    except (OSError, ValueError) as exc:
        return ActionResult(
            action_id="experience",
            status="failed",
            detail="无法写入回滚快照，未修改设置",
            error_type=type(exc).__name__,
        )
    if not recorded:
        return ActionResult(
            action_id="experience",
            status="failed",
            detail="无法写入回滚快照，未修改设置",
            error_type="RollbackWriteError",
        )
    try:
        store = SQLiteSettingsStore(target)
        try:
            store.set_many({key: new for key, (_, new) in changes.items()})
        finally:
            store.close()
    except (OSError, sqlite3.Error) as exc:
        return ActionResult(
            action_id="experience",
            status="failed",
            detail="写入轻量档设置失败，未完成修改",
            error_type=type(exc).__name__,
        )
    keys = sorted(changes)
    return ActionResult(
        action_id="experience",
        status="success",
        detail=f"已切换轻量流畅档（{', '.join(keys)}），下次界面加载生效",
        metrics={
            "profile": EXPERIENCE_PROFILE,
            "changed_keys": keys,
            "rollback_recorded": True,
        },
    )
