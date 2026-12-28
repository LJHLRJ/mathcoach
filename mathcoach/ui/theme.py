"""集中管理主题常量 CSS 与布局密度。

仅注入常量字符串，不拼接外部输入；不加载外部字体或图片。
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

import streamlit as st

from ..config import db_path
from ..domain.models import Consent
from ..memory.settings_repo import SQLiteSettingsStore
from .components import DANGER_CSS

LAYOUT_DENSITY_KEY: str = "layout_density"
DENSITY_COMFORTABLE: str = "comfortable"
DENSITY_COMPACT: str = "compact"
DENSITY_OPTIONS: dict[str, str] = {
    DENSITY_COMFORTABLE: "宽松",
    DENSITY_COMPACT: "紧凑",
}

# 局部补充：内容区宽度、卡片阴影、主按钮 hover 与移动端响应式适配。
# 不重写 Streamlit 组件，所有颜色与间距均为常量。
THEME_CSS: str = """
<style>
[data-testid="stMarkdown"]:has(style) {
  display: none !important;
}
[data-testid="stMainBlockContainer"] {
  max-width: 920px;
}
[class*="st-key-mc-card-"]:is([data-testid="stVerticalBlock"]),
[class*="st-key-mc-card-"] > [data-testid="stVerticalBlock"] {
  border-color: rgba(38, 39, 48, 0.10) !important;
  box-shadow: 0 8px 24px rgba(15, 23, 42, 0.045);
}
html {
  -webkit-text-size-adjust: 100%;
  text-size-adjust: 100%;
}
button,
a,
input,
select,
textarea,
summary,
[role="button"],
[role="tab"] {
  touch-action: manipulation;
}
button[kind="primary"],
button[kind="primaryFormSubmit"] {
  transition: transform .12s ease, box-shadow .12s ease;
}
button[kind="primary"]:hover,
button[kind="primaryFormSubmit"]:hover {
  transform: translateY(-1px);
  box-shadow: 0 6px 16px rgba(79, 139, 249, 0.18);
}
button:focus-visible,
a:focus-visible,
input:focus-visible,
textarea:focus-visible,
select:focus-visible,
[role="button"]:focus-visible,
summary:focus-visible {
  outline: 2px solid #4f8bf9;
  outline-offset: 2px;
}
@media (prefers-reduced-motion: reduce) {
  button {
    transition: none !important;
    transform: none !important;
  }
}
@media (max-width: 768px) {
  [data-testid="stMainBlockContainer"] {
    padding-left: .75rem;
    padding-right: .75rem;
  }
  [data-testid="stHorizontalBlock"] {
    flex-wrap: wrap !important;
    gap: .75rem !important;
  }
  [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] {
    flex: 1 1 100% !important;
    min-width: 100% !important;
    width: 100% !important;
  }
  [data-testid="stMarkdownContainer"] {
    overflow-wrap: anywhere;
    word-break: break-word;
  }
  [data-testid="stMarkdownContainer"] table,
  [data-testid="stTable"] table {
    display: block;
    max-width: 100%;
    overflow-x: auto;
    -webkit-overflow-scrolling: touch;
  }
  [data-testid="stMarkdownContainer"] pre,
  [data-testid="stCodeBlock"] pre,
  [data-testid="stCode"] pre {
    max-width: 100%;
    overflow-x: auto;
  }
  [data-testid="stMarkdownContainer"] img,
  [data-testid="stImage"] img,
  [data-testid="stPlotlyChart"],
  [data-testid="stPlotlyChart"] .js-plotly-plot,
  [data-testid="stDataFrame"],
  [data-testid="stVegaLiteChart"],
  [data-testid="stFileUploader"],
  [data-testid="stFileUploaderDropzone"] {
    max-width: 100%;
  }
  [data-testid="stPlotlyChart"] {
    overflow-x: auto;
  }
  [data-testid="stHorizontalBlock"],
  [data-testid="stColumn"],
  [data-testid="stVerticalBlock"] {
    min-width: 0;
  }
  button[kind="primary"],
  button[kind="secondary"],
  button[kind="primaryFormSubmit"] {
    min-height: 2.75rem;
  }
  textarea, input {
    font-size: 16px !important;
  }
}
@media (max-width: 360px) {
  [data-testid="stMainBlockContainer"] {
    padding-left: .5rem;
    padding-right: .5rem;
  }
  [data-testid="stHorizontalBlock"] {
    gap: .5rem !important;
  }
  h1 {
    font-size: 2rem;
  }
  h2 {
    font-size: 1.6rem;
  }
  h3 {
    font-size: 1.4rem;
  }
  [data-testid="stMetricValue"] {
    font-size: 1.5rem;
  }
  [data-testid="stTab"] {
    padding-left: .5rem;
    padding-right: .5rem;
  }
  [data-testid^="stBaseButton"],
  [data-testid="stExpandSidebarButton"],
  [data-testid="stMainMenuButton"],
  [data-testid="stSidebarCollapseButton"] {
    min-height: 2.75rem;
  }
  button[kind="primary"],
  button[kind="secondary"],
  button[kind="primaryFormSubmit"],
  button[kind="secondaryFormSubmit"],
  button[kind="tertiary"] {
    padding-left: .75rem;
    padding-right: .75rem;
  }
}
@media (pointer: coarse) {
  [data-testid^="stBaseButton"],
  [data-testid="stExpandSidebarButton"],
  [data-testid="stMainMenuButton"],
  [data-testid="stSidebarCollapseButton"],
  [data-testid="stTab"],
  summary {
    min-height: 2.75rem !important;
  }
  button[kind="headerNoPadding"],
  button[kind="header"],
  [data-testid="stExpandSidebarButton"],
  [data-testid="stMainMenuButton"],
  [data-testid="stSidebarCollapseButton"] {
    min-width: 2.75rem !important;
  }
  [data-baseweb="select"] > div,
  input[type="text"],
  input[type="password"],
  input[type="number"],
  input[type="search"],
  input[type="email"],
  input[type="url"],
  input[type="tel"],
  textarea {
    min-height: 2.75rem;
  }
  input,
  textarea,
  select,
  [data-baseweb="select"] input,
  [data-baseweb="select"] > div {
    font-size: 16px !important;
  }
  [data-testid="stCheckbox"] label,
  [data-testid="stRadio"] label,
  [data-testid="stToggle"] label {
    min-height: 2.75rem;
    align-items: center;
  }
  [data-testid="stExpander"] summary {
    align-items: center;
  }
  button,
  a,
  summary,
  [role="button"],
  [role="tab"],
  label {
    -webkit-tap-highlight-color: rgba(79, 139, 249, .16);
  }
  [data-testid="stSelectbox"] button[aria-label="Open"] {
    min-width: 2.75rem !important;
    min-height: 2.75rem !important;
  }
  [data-testid="stTextInputRootElement"] button {
    min-width: 2.75rem !important;
    min-height: 2.75rem !important;
  }
  button[aria-label^="Help for"] {
    position: relative;
  }
  button[aria-label^="Help for"]::after {
    content: "";
    position: absolute;
    top: 50%;
    right: 0;
    width: 2.75rem;
    height: 2.75rem;
    transform: translateY(-50%);
  }
  [data-testid="stNumberInputStepDown"],
  [data-testid="stNumberInputStepUp"] {
    display: none !important;
  }
}
@media (hover: none) {
  button[kind="primary"]:hover,
  button[kind="primaryFormSubmit"]:hover,
  button:hover {
    transform: none;
  }
  button[kind="primary"]:hover,
  button[kind="primaryFormSubmit"]:hover {
    box-shadow: none;
  }
}
@media (max-width: 768px) and (pointer: coarse) {
  [data-testid="stMainBlockContainer"] {
    padding-left: max(.75rem, env(safe-area-inset-left));
    padding-right: max(.75rem, env(safe-area-inset-right));
    padding-bottom: max(1.5rem, env(safe-area-inset-bottom));
  }
  [data-testid="stSidebar"] {
    padding-left: env(safe-area-inset-left);
  }
  [data-testid="stHeader"] {
    padding-top: env(safe-area-inset-top);
  }
}
@media (max-width: 360px) and (pointer: coarse) {
  [data-testid="stMainBlockContainer"] {
    padding-left: max(.5rem, env(safe-area-inset-left));
    padding-right: max(.5rem, env(safe-area-inset-right));
  }
}
@media (max-width: 768px) and (orientation: landscape) and (max-height: 500px) {
  [data-testid="stMainBlockContainer"] {
    padding-top: .5rem;
  }
  h1 {
    font-size: 1.75rem;
  }
}
</style>
"""

COMPACT_DENSITY_CSS: str = """
<style>
[data-testid="stVerticalBlock"] {
  gap: .65rem;
}
</style>
"""


def _is_guest(consent: Consent | None) -> bool:
    """没有授权或记忆与错题本都关闭时视为游客。"""
    return consent is None or not (consent.memory or consent.mistake_book)


def load_layout_density(
    consent: Consent | None, path: Path | None = None
) -> str:
    """读取布局密度；默认宽松，未知值回退宽松。"""
    if _is_guest(consent):
        value = st.session_state.get(
            LAYOUT_DENSITY_KEY, DENSITY_COMFORTABLE
        )
    else:
        try:
            store = SQLiteSettingsStore(path or db_path())
            try:
                values = store.get_all()
            finally:
                store.close()
        except (OSError, sqlite3.Error):
            return DENSITY_COMFORTABLE
        value = values.get(LAYOUT_DENSITY_KEY, DENSITY_COMFORTABLE)
    if not isinstance(value, str) or value not in DENSITY_OPTIONS:
        return DENSITY_COMFORTABLE
    return value


def save_layout_density(
    consent: Consent | None,
    value: str,
    path: Path | None = None,
) -> bool:
    """保存布局密度；失败时不阻断主流程。"""
    if value not in DENSITY_OPTIONS:
        return False
    if _is_guest(consent):
        st.session_state[LAYOUT_DENSITY_KEY] = value
        return True
    try:
        store = SQLiteSettingsStore(path or db_path())
        try:
            store.set_many({LAYOUT_DENSITY_KEY: value})
        finally:
            store.close()
    except (OSError, sqlite3.Error):
        return False
    st.session_state[LAYOUT_DENSITY_KEY] = value
    return True


def layout_density(consent: Consent | None = None) -> str:
    """返回当前会话密度；首次读取后缓存到 session_state。"""
    value = st.session_state.get(LAYOUT_DENSITY_KEY)
    if isinstance(value, str) and value in DENSITY_OPTIONS:
        return value
    value = load_layout_density(consent)
    st.session_state[LAYOUT_DENSITY_KEY] = value
    return value


def density_css(value: str) -> str:
    """返回密度对应的常量 CSS；宽松模式不注入。"""
    return COMPACT_DENSITY_CSS if value == DENSITY_COMPACT else ""


def inject_theme(consent: Consent | None = None) -> None:
    """注入主题与按钮常量 CSS；重复调用不会改变视觉结果。"""
    st.markdown(THEME_CSS, unsafe_allow_html=True)
    st.markdown(DANGER_CSS, unsafe_allow_html=True)
    css = density_css(layout_density(consent))
    if css:
        st.markdown(css, unsafe_allow_html=True)
