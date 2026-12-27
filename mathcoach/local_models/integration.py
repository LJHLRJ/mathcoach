"""本地模型与既有 LLM 装配层的轻量衔接：只在显式开启时写入环境变量。"""
from __future__ import annotations

import os
from collections.abc import MutableMapping
from pathlib import Path

from .models import CAP_CHAT
from .storage import load_state

ENV_LOCAL_LLM_VERSION: str = "MATHCOACH_LOCAL_LLM_VERSION"


def sync_provider_env(
    *,
    state_path: Path | str | None = None,
    environ: MutableMapping[str, str] | None = None,
) -> str | None:
    """按持久化状态同步本地模型 Provider 环境变量。

    仅当功能总开关与接入开关都开启，且选中的对话模型已安装并启用时
    才设置 ``MATHCOACH_LOCAL_LLM_VERSION``；其他情况清除该变量。
    """
    env = environ if environ is not None else os.environ
    state = load_state(state_path)
    version_id = state.active.get(CAP_CHAT)
    if (
        state.feature_enabled
        and state.provider_enabled
        and version_id
        and version_id in state.installed
        and version_id in state.enabled
        and Path(state.installed[version_id].path).is_dir()
    ):
        env[ENV_LOCAL_LLM_VERSION] = version_id
        return version_id
    env.pop(ENV_LOCAL_LLM_VERSION, None)
    return None


__all__ = ["ENV_LOCAL_LLM_VERSION", "sync_provider_env"]
