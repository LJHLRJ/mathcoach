"""设置运行时核心：读写、环境同步与字号样式。

边界：
- 只放首次启动与全局重跑需要的轻量逻辑，不渲染设置页任何区块；
- 页面渲染、导出与清除等重依赖留在 ``ui.settings``，打开设置页时才加载；
- 不写死任何密钥值，只把已保存凭据同步到进程环境变量。
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING, Any

import streamlit as st

from ..config import db_path

if TYPE_CHECKING:
    from ..domain.models import Consent
    from ..domain.settings import AppSettings

FONT_SIZE_LABELS: dict[str, str] = {"小": "small", "中": "medium", "大": "large"}
FONT_SIZE_CSS: dict[str, str] = {
    "small": "html{font-size:14px;}",
    "medium": "html{font-size:16px;}",
    "large": "html{font-size:18px;}",
}


def _is_guest(consent: Consent) -> bool:
    """记忆与错题本都关闭时视为游客。"""
    return not (consent.memory or consent.mistake_book)


@st.cache_data(show_spinner=False)
def load_settings(path: str) -> dict[str, Any]:
    """读取指定数据库的 settings 表；保存后由 UI 层清除缓存。"""
    from ..memory.settings_repo import SQLiteSettingsStore

    store = SQLiteSettingsStore(path)
    try:
        return store.get_all()
    finally:
        store.close()


def current_settings(consent: Consent) -> AppSettings:
    """返回当前会话生效的设置；游客模式读取会话内存。"""
    from ..domain.settings import AppSettings

    if _is_guest(consent):
        mapping = st.session_state.get("guest_settings", {})
    else:
        mapping = load_settings(str(db_path()))
    return AppSettings.from_mapping(mapping)


def _save_settings(consent: Consent, settings: AppSettings) -> None:
    """写入设置、同步运行时环境并重建 Provider；游客只写会话。"""
    from ..memory.settings_repo import SQLiteSettingsStore

    st.session_state["settings"] = settings
    apply_runtime_settings(
        settings, clear_ai_env=not settings.ai_enabled
    )
    if _is_guest(consent):
        st.session_state["guest_settings"] = settings.to_mapping(
            include_advanced=True
        )
    else:
        store = SQLiteSettingsStore(db_path())
        try:
            store.set_many(settings.to_mapping(include_advanced=True))
        finally:
            store.close()
        load_settings.clear()
    _rebuild_provider()


def apply_runtime_settings(
    settings: AppSettings, *, clear_ai_env: bool = False
) -> None:
    """把设置同步到进程环境变量；不把密钥写入 settings 表。"""
    from ..memory.settings_repo import load_ai_credentials

    os.environ["MATHCOACH_SCHEDULER"] = settings.scheduler
    api_key, base_url = load_ai_credentials()
    if settings.ai_enabled and api_key:
        os.environ["OPENAI_API_KEY"] = api_key
        if base_url:
            os.environ["OPENAI_BASE_URL"] = base_url
        else:
            os.environ.pop("OPENAI_BASE_URL", None)
    elif clear_ai_env:
        os.environ.pop("OPENAI_API_KEY", None)
        os.environ.pop("OPENAI_BASE_URL", None)
    state_file = _local_model_state_file()
    if state_file.is_file():
        try:
            from ..local_models.integration import sync_provider_env

            sync_provider_env()
        except Exception:
            pass


def _local_model_state_file() -> Path:
    """返回本地模型状态文件候选路径；默认不加载本地模型模块。"""
    override = os.getenv("MATHCOACH_LOCAL_MODELS_STATE")
    if override:
        return Path(override)
    return db_path().parent / "local_models" / "state.json"


def inject_font_size_css(size: str) -> None:
    """注入常量字号与背景 CSS；默认字号不注入，避免无谓的布局变化。"""
    if size != "medium":
        css = FONT_SIZE_CSS.get(size)
        if css:
            st.markdown(f"<style>{css}</style>", unsafe_allow_html=True)
    consent = st.session_state.get("consent")
    if consent is not None:
        from .theme_background import inject_background_css

        inject_background_css(consent)


def _rebuild_provider() -> None:
    """按当前环境变量重建 Provider，并挂到会话与现有 engine。"""
    from ..llm import build_provider

    provider = build_provider()
    st.session_state.provider = provider
    engine = st.session_state.get("engine")
    if engine is not None:
        engine.provider = provider
