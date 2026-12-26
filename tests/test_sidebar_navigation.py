"""侧栏功能分组与最近使用：分组覆盖、折叠切换、倒序上限与持久化。"""
from __future__ import annotations

from pathlib import Path

from streamlit.testing.v1 import AppTest

from mathcoach.domain.models import Consent
from mathcoach.memory.settings_repo import SQLiteSettingsStore
from mathcoach.ui import navigation as nav
from mathcoach.ui import recent_usage as ru

ROOT = Path(__file__).resolve().parents[1]
APP_PATH = ROOT / "app.py"
PERSISTENT = Consent(memory=True, mistake_book=True)
EXPECTED_MODES = {
    "陪练",
    "按年级",
    "仪表盘",
    "每日挑战",
    "挑战赛",
    "学习路径",
    "周报",
    "智能复习包",
    "错题变式",
    "可打印练习单",
    "智能练习册",
    "导出学习包",
    "先学后做",
    "AI 出题",
    "模拟考试",
}


def _open_app(tmp_path: Path, monkeypatch) -> AppTest:
    """在独立数据库上打开应用并返回 AppTest。"""
    monkeypatch.setenv("MATHCOACH_DB", str(tmp_path / "nav.sqlite3"))
    at = AppTest.from_file(APP_PATH, default_timeout=20)
    at.run()
    assert not at.exception
    return at


def test_mode_groups_cover_all_modes_with_unique_ids_and_slugs():
    """分组覆盖全部功能模式，分组标识与快捷键唯一。"""
    modes = nav.grouped_modes()
    assert len(modes) == len(set(modes))
    assert set(modes) == EXPECTED_MODES
    ids = [group.group_id for group in nav.MODE_GROUPS]
    titles = [group.title for group in nav.MODE_GROUPS]
    assert len(ids) == len(set(ids)) == 3
    assert all(title for title in titles)
    assert len({nav.mode_slug(mode) for mode in modes}) == len(modes)
    assert nav.mode_slug("不存在") == "unknown"
    assert nav.group_for_mode("模拟考试").group_id == "learning"
    assert nav.group_for_mode("不存在") is None
    assert "模拟考试" in nav.group_for_mode("模拟考试").modes


def test_recent_usage_round_trip_order_limit_and_sanitize(tmp_path):
    """最近使用倒序记录、去重置顶、上限截断并清洗损坏存储值。"""
    path = tmp_path / "recent.sqlite3"
    assert ru.load_recent_usage(PERSISTENT, path) == ()

    first = ru.record_recent_usage(
        PERSISTENT, ru.KIND_MODE, "陪练", "陪练", path
    )
    assert first == (ru.RecentEntry("mode", "陪练", "陪练"),)
    ru.record_recent_usage(PERSISTENT, ru.KIND_MODE, "仪表盘", " 仪表盘 ", path)
    ru.record_recent_usage(
        PERSISTENT,
        ru.KIND_KNOWLEDGE,
        "hs-function-intro-001",
        "函数的概念",
        path,
    )
    entries = ru.load_recent_usage(PERSISTENT, path)
    assert [(item.kind, item.id) for item in entries] == [
        ("knowledge", "hs-function-intro-001"),
        ("mode", "仪表盘"),
        ("mode", "陪练"),
    ]

    ru.record_recent_usage(PERSISTENT, ru.KIND_MODE, "陪练", "陪练", path)
    assert [item.id for item in ru.load_recent_usage(PERSISTENT, path)] == [
        "陪练",
        "hs-function-intro-001",
        "仪表盘",
    ]

    before = ru.load_recent_usage(PERSISTENT, path)
    assert ru.record_recent_usage(PERSISTENT, "bad", "x", "x", path) == before
    assert ru.record_recent_usage(PERSISTENT, ru.KIND_MODE, "  ", "x", path) == (
        before
    )

    for index in range(12):
        ru.record_recent_usage(
            PERSISTENT,
            ru.KIND_MODE,
            f"模式{index}",
            f"模式{index}",
            path,
        )
    limited = ru.load_recent_usage(PERSISTENT, path)
    assert len(limited) == ru.MAX_RECENT_USAGE
    assert [item.id for item in limited] == [
        f"模式{index}" for index in range(11, 3, -1)
    ]

    store = SQLiteSettingsStore(path)
    try:
        store.set_many(
            {
                ru.RECENT_USAGE_KEY: [
                    {"kind": "mode", "id": "陪练", "label": "陪练"},
                    {"kind": "mode", "id": "陪练", "label": "重复"},
                    {"kind": "unknown", "id": "x", "label": "x"},
                    {"kind": "knowledge", "id": 3, "label": "x"},
                    "not-a-dict",
                    {"kind": "knowledge", "id": "hs-a"},
                ]
            }
        )
    finally:
        store.close()
    cleaned = ru.load_recent_usage(PERSISTENT, path)
    assert cleaned == (
        ru.RecentEntry("mode", "陪练", "陪练"),
        ru.RecentEntry("knowledge", "hs-a", "hs-a"),
    )
    assert ru.clear_recent_usage(PERSISTENT, path) is True
    assert ru.load_recent_usage(PERSISTENT, path) == ()


def test_recent_usage_guest_uses_session_only(tmp_path):
    """游客最近使用只写会话状态，不创建设置数据库。"""
    path = tmp_path / "guest-recent.sqlite3"
    path_text = str(path)
    code = f"""
import streamlit as st
from mathcoach.domain.models import Consent
from mathcoach.ui import recent_usage as ru

guest = Consent(memory=False, mistake_book=False)
ru.record_recent_usage(guest, ru.KIND_MODE, "陪练", "陪练", path=r'{path_text}')
ru.record_recent_usage(
    guest, ru.KIND_MODE, "仪表盘", "仪表盘", path=r'{path_text}'
)
st.session_state["entries"] = [
    (item.kind, item.id)
    for item in ru.load_recent_usage(guest, path=r'{path_text}')
]
ru.clear_recent_usage(guest, path=r'{path_text}')
st.session_state["after"] = ru.load_recent_usage(guest, path=r'{path_text}')
st.session_state["raw"] = st.session_state.get(ru.RECENT_USAGE_SESSION_KEY)
"""
    at = AppTest.from_string(code)
    at.run()

    assert not at.exception
    assert at.session_state["entries"] == [
        ("mode", "仪表盘"),
        ("mode", "陪练"),
    ]
    assert at.session_state["after"] == ()
    assert at.session_state["raw"] == []
    assert not path.exists()


def test_sidebar_groups_expand_collapse_and_recent_clear(
    tmp_path, monkeypatch
):
    """侧栏分组可展开收起、点击切换模式并可清空最近使用。"""
    at = _open_app(tmp_path, monkeypatch)

    assert any("功能分组" in item.value for item in at.sidebar.markdown)
    labels = [expander.label for expander in at.sidebar.expander]
    assert labels[:3] == ["学习", "复习", "工具"]
    keys = {button.key for button in at.sidebar.button}
    assert "nav_mode_session" in keys
    assert "nav_mode_dashboard" not in keys

    at.session_state["nav_group_tools"] = True
    at.run()
    assert not at.exception
    keys = {button.key for button in at.sidebar.button}
    assert "nav_mode_dashboard" in keys
    assert "nav_mode_export" in keys

    next(
        button
        for button in at.sidebar.button
        if button.key == "nav_mode_dashboard"
    ).click().run()
    assert not at.exception
    assert at.session_state["app_mode"] == "仪表盘"
    sidebar_keys = {button.key for button in at.sidebar.button}
    assert "recent_mode_dashboard" in sidebar_keys
    assert "recent_mode_session" in sidebar_keys
    assert any(
        "最近使用（2）" in item.value for item in at.sidebar.markdown
    )

    at.session_state["nav_group_tools"] = False
    at.run()
    assert not at.exception
    assert "nav_mode_dashboard" not in {
        button.key for button in at.sidebar.button
    }

    next(
        button
        for button in at.sidebar.button
        if button.key == "recent_mode_session"
    ).click().run()
    assert not at.exception
    assert at.session_state["app_mode"] == "陪练"
    assert any(
        "最近使用（2）" in item.value for item in at.sidebar.markdown
    )

    at.button(key="recent_usage_clear").click().run()
    assert not at.exception
    assert any(
        "最近使用（0）" in item.value for item in at.sidebar.markdown
    )
    assert any(
        "暂无最近使用记录" in item.value for item in at.sidebar.caption
    )
    assert not any(
        button.key.startswith("recent_mode_")
        for button in at.sidebar.button
    )


def test_recent_usage_persists_across_sessions(tmp_path, monkeypatch):
    """最近使用写入设置表，新会话仍可看到上次访问的功能。"""
    at = _open_app(tmp_path, monkeypatch)
    at.session_state["nav_group_review"] = True
    at.run()
    next(
        button
        for button in at.sidebar.button
        if button.key == "nav_mode_daily"
    ).click().run()
    assert not at.exception
    assert at.session_state["app_mode"] == "每日挑战"

    store = SQLiteSettingsStore(tmp_path / "nav.sqlite3")
    try:
        raw = store.get_all()[ru.RECENT_USAGE_KEY]
    finally:
        store.close()
    assert [item["id"] for item in raw] == ["每日挑战", "陪练"]

    second = _open_app(tmp_path, monkeypatch)
    recent_labels = [
        button.label
        for button in second.sidebar.button
        if button.key.startswith("recent_mode_")
    ]
    assert recent_labels[0] == "功能 · 陪练"
    assert "功能 · 每日挑战" in recent_labels


def test_recent_knowledge_entry_jumps_back_to_node(
    tmp_path, monkeypatch
):
    """最近使用中的知识点条目可直接跳回对应知识点页。"""
    at = _open_app(tmp_path, monkeypatch)
    at.query_params["kp"] = "hs-function-intro-001"
    at.run()
    assert not at.exception

    recent_button = next(
        button
        for button in at.sidebar.button
        if button.key == "recent_knowledge_hs-function-intro-001"
    )
    assert recent_button.label == "知识点 · 函数的概念"

    next(
        button
        for button in at.sidebar.button
        if button.key == "recent_mode_session"
    ).click().run()
    assert not at.exception
    assert not at.query_params.get("kp")

    next(
        button
        for button in at.sidebar.button
        if button.key == "recent_knowledge_hs-function-intro-001"
    ).click().run()
    assert not at.exception
    assert at.query_params.get("kp") == "hs-function-intro-001"
    assert any(
        subheader.value == "知识点浏览" for subheader in at.subheader
    )
