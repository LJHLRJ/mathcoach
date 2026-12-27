"""优化器设置与服务状态持久化；服务进程与界面共用同一份配置。"""
from __future__ import annotations

import json
import os
import sqlite3
from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..config import db_path
from ..memory.settings_repo import SQLiteSettingsStore
from . import guard
from .models import (
    ActionId,
    OptimizationSettings,
    StrategyParams,
    normalize_action_ids,
    parse_bool,
)

KEY_ENABLED: str = "optimizer.enabled"
KEY_FIRST_PROMPT_DONE: str = "optimizer.first_prompt_done"
KEY_ACTIONS: str = "optimizer.actions"
KEY_STRATEGY: str = "optimizer.strategy"

DEFAULT_SERVICE_STATE: dict[str, Any] = {
    "installed": False,
    "backend": "",
    "label": "",
    "interval_minutes": 0,
    "updated_at": "",
}


def _settings_mapping(settings: OptimizationSettings) -> dict[str, Any]:
    """把优化器设置映射为 settings 表的扁平键值。"""
    return {
        KEY_ENABLED: bool(settings.enabled),
        KEY_FIRST_PROMPT_DONE: bool(settings.first_prompt_done),
        KEY_ACTIONS: sorted(action.value for action in settings.actions),
        KEY_STRATEGY: settings.strategy.to_mapping(),
    }


def _from_values(values: Mapping[str, Any]) -> OptimizationSettings:
    """从 settings 表映射恢复优化器设置。"""
    strategy_value = values.get(KEY_STRATEGY)
    strategy = StrategyParams.from_mapping(
        strategy_value if isinstance(strategy_value, Mapping) else {}
    )
    return OptimizationSettings(
        first_prompt_done=parse_bool(values.get(KEY_FIRST_PROMPT_DONE), False),
        enabled=parse_bool(values.get(KEY_ENABLED), False),
        actions=normalize_action_ids(values.get(KEY_ACTIONS, ())),
        strategy=strategy,
    )


def read_raw_values(path: Path | str | None = None) -> dict[str, Any]:
    """只读读取 settings 表；数据库或表不存在时返回空映射，不创建文件/表。"""
    target = Path(path) if path is not None else db_path()
    if not target.exists():
        return {}
    try:
        connection = sqlite3.connect(str(target), timeout=5)
        try:
            rows = connection.execute(
                "SELECT key, value FROM settings"
            ).fetchall()
        finally:
            connection.close()
    except sqlite3.Error:
        return {}
    values: dict[str, Any] = {}
    for key, raw in rows:
        try:
            values[str(key)] = json.loads(raw)
        except (TypeError, json.JSONDecodeError):
            continue
    return values


def load_optimization_settings(
    path: Path | str | None = None,
) -> OptimizationSettings:
    """读取优化器设置；数据库不存在或损坏时返回安全的默认（未启用）。"""
    values = read_raw_values(path)
    if not values:
        return OptimizationSettings()
    return _from_values(values)


def save_optimization_settings(
    settings: OptimizationSettings, path: Path | str | None = None
) -> bool:
    """保存优化器设置；失败时返回 False，不抛出到界面。"""
    target = Path(path) if path is not None else db_path()
    try:
        store = SQLiteSettingsStore(target)
        try:
            store.set_many(_settings_mapping(settings))
        finally:
            store.close()
    except (OSError, sqlite3.Error):
        return False
    return True


def update_optimization_settings(
    *,
    first_prompt_done: bool | None = None,
    enabled: bool | None = None,
    actions: frozenset[ActionId] | None = None,
    strategy: StrategyParams | None = None,
    path: Path | str | None = None,
) -> OptimizationSettings:
    """基于当前设置更新部分字段并返回最新设置。"""
    current = load_optimization_settings(path)
    updated = OptimizationSettings(
        first_prompt_done=(
            current.first_prompt_done
            if first_prompt_done is None
            else first_prompt_done
        ),
        enabled=current.enabled if enabled is None else enabled,
        actions=current.actions if actions is None else actions,
        strategy=current.strategy if strategy is None else strategy,
    )
    save_optimization_settings(updated, path)
    return updated


def repair_optimization_settings(path: Path | str | None = None) -> list[str]:
    """把存在但无法解析或越界的优化器设置修复为合法值。

    返回被修复的键名列表；不删除任何记录，缺失的键保持缺失（按默认值生效）。
    """
    target = Path(path) if path is not None else db_path()
    if not target.exists():
        return []
    raw = read_raw_values(target)
    expected = _settings_mapping(_from_values(raw))
    repaired = [
        key
        for key, desired in expected.items()
        if key in raw and raw.get(key) != desired
    ]
    if not repaired:
        return []
    try:
        store = SQLiteSettingsStore(target)
        try:
            store.set_many({key: expected[key] for key in repaired})
        finally:
            store.close()
    except (OSError, sqlite3.Error):
        return []
    return repaired


def _service_state_file(path: Path | str | None) -> Path:
    """返回服务状态文件路径；缺省路径必须位于优化器目录内。"""
    if path is not None:
        return Path(path)
    return guard.prepare_optimization_file(guard.service_state_path())


def load_service_state(path: Path | str | None = None) -> dict[str, Any]:
    """读取后台服务安装状态；缺失或损坏时返回未安装。"""
    target = Path(path) if path is not None else guard.service_state_path()
    if not target.exists():
        return dict(DEFAULT_SERVICE_STATE)
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return dict(DEFAULT_SERVICE_STATE)
    if not isinstance(data, dict):
        return dict(DEFAULT_SERVICE_STATE)
    state = dict(DEFAULT_SERVICE_STATE)
    try:
        interval = max(0, int(data.get("interval_minutes", 0) or 0))
    except (TypeError, ValueError):
        interval = 0
    state.update(
        {
            "installed": parse_bool(data.get("installed"), False),
            "backend": str(data.get("backend", ""))[:32],
            "label": str(data.get("label", ""))[:128],
            "interval_minutes": interval,
            "updated_at": str(data.get("updated_at", ""))[:64],
        }
    )
    return state


def save_service_state(
    state: Mapping[str, Any], path: Path | str | None = None
) -> bool:
    """原子写入服务状态文件；失败返回 False。"""
    payload = dict(DEFAULT_SERVICE_STATE)
    payload.update(state)
    payload["installed"] = parse_bool(payload.get("installed"), False)
    payload["updated_at"] = datetime.now(timezone.utc).isoformat()
    try:
        target = _service_state_file(path)
        if path is None:
            guard.validate_under(target, guard.optimization_dir())
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(f".{target.name}.{os.getpid()}.tmp")
        tmp.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        os.replace(tmp, target)
    except (OSError, ValueError):
        return False
    return True
