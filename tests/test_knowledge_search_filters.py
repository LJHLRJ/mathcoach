"""知识点搜索、学段/状态筛选与收藏/最近查看。"""
from __future__ import annotations

from pathlib import Path

from streamlit.testing.v1 import AppTest

from mathcoach.content.loader import load_content
from mathcoach.domain.knowledge_tree import load_knowledge_tree
from mathcoach.domain.models import Consent
from mathcoach.memory.repository import CardPracticeCounts
from mathcoach.memory.settings_repo import SQLiteSettingsStore
from mathcoach.ui import knowledge_browser as kb

ROOT = Path(__file__).resolve().parents[1]
APP_PATH = ROOT / "app.py"
PERSISTENT = Consent(memory=True, mistake_book=True)
GUEST = Consent(memory=False, mistake_book=False)


def _tree_and_cards():
    """加载真实知识点树与卡片映射。"""
    tree = load_knowledge_tree()
    cards, result = load_content(ROOT / "content", strict=False)
    assert result.ok
    return tree, {card.id: card for card in cards}


def test_filter_all_nodes_covers_every_card_mapping():
    """无筛选条件时返回全部 122 个带卡片知识点且顺序稳定。"""
    tree, cards_by_id = _tree_and_cards()

    nodes = kb.filter_knowledge_nodes(tree, cards_by_id)

    assert len(nodes) == 122
    assert {node.id for node in nodes} == set(cards_by_id)
    assert kb.query_tokens("") == ()


def test_search_matches_name_course_and_multiple_keywords():
    """名称、课程与多关键词组合可命中并保持结果可解释。"""
    tree, cards_by_id = _tree_and_cards()
    nodes = kb.filter_knowledge_nodes(tree, cards_by_id)
    target = next(node for node in nodes if "函数" in node.name)
    card = cards_by_id[target.id]

    by_name = kb.filter_knowledge_nodes(
        tree, cards_by_id, query=target.name
    )
    assert target.id in {node.id for node in by_name}

    by_course = kb.filter_knowledge_nodes(
        tree, cards_by_id, query=card.course
    )
    assert by_course
    course_tokens = kb.query_tokens(card.course)
    for node in by_course:
        item_card = cards_by_id[node.id]
        text = kb.search_text_for_node(node, item_card, course_name=card.course)
        assert all(token in text for token in course_tokens)

    combined = kb.filter_knowledge_nodes(
        tree, cards_by_id, query=f"{target.name} {card.chapter}"
    )
    assert target.id in {node.id for node in combined}
    assert {node.id for node in combined} <= {node.id for node in by_name}

    assert kb.query_tokens("  ABC   abc  Def ") == ("abc", "def")
    truncated = kb.query_tokens("x" * 200)
    assert len(truncated) == 1 and len(truncated[0]) == 80


def test_stage_and_status_filters_combine_with_search():
    """学段与学习状态筛选可单独或组合使用。"""
    tree, cards_by_id = _tree_and_cards()
    options = kb.stage_filter_options(tree, cards_by_id)
    assert options[0] == (kb.STAGE_ALL, "")
    assert len(options) >= 2
    _label, stage_id = options[1]

    by_stage = kb.filter_knowledge_nodes(
        tree, cards_by_id, stage_id=stage_id
    )
    assert 0 < len(by_stage) < 122
    for node in by_stage:
        course = tree.node(node.parent_id)
        assert course is not None and course.parent_id == stage_id

    target = by_stage[0]
    combined = kb.filter_knowledge_nodes(
        tree,
        cards_by_id,
        query=target.name,
        stage_id=stage_id,
    )
    assert target.id in {node.id for node in combined}
    for node in combined:
        assert node.id in {item.id for item in by_stage}

    nodes = kb.filter_knowledge_nodes(tree, cards_by_id)
    ids = [node.id for node in nodes]
    counts = {
        ids[0]: CardPracticeCounts(receipt_count=1, mistake_count=1, pending_review=1),
        ids[1]: CardPracticeCounts(receipt_count=1, mistake_count=0, pending_review=0),
        ids[2]: CardPracticeCounts(receipt_count=1, mistake_count=0, pending_review=0),
    }
    mastery = {ids[1]: 0.9, ids[2]: 0.2}

    class _Repo:
        """提供批量计数与掌握度查询的最小仓储。"""

        def practice_counts_by_card(self):
            return counts

        def get_mastery(self, card_id):
            return mastery.get(card_id)

    statuses = kb.status_for_tree_nodes(_Repo(), nodes[:4])
    assert statuses[ids[0]] == "待复习"
    assert statuses[ids[1]] == "已熟练"
    assert statuses[ids[2]] == "学习中"
    assert statuses[ids[3]] == "未开始"

    only_mastered = kb.filter_knowledge_nodes(
        tree,
        cards_by_id,
        status="已熟练",
        statuses=statuses,
    )
    assert [node.id for node in only_mastered] == [ids[1]]
    assert kb.filter_knowledge_nodes(
        tree, cards_by_id, status="已熟练", statuses=None
    ) == ()


def test_favorites_and_recent_round_trip_and_sanitize(tmp_path):
    """收藏与最近查看可持久化、去重截断并容忍损坏值。"""
    path = tmp_path / "knowledge-prefs.sqlite3"

    saved = kb.save_knowledge_favorites(
        PERSISTENT, ["hs-b", " hs-a ", "hs-b", "", "hs-c"], path
    )
    assert saved == ("hs-b", "hs-a", "hs-c")
    favorites, recent = kb.load_knowledge_preferences(PERSISTENT, path)
    assert favorites == ("hs-b", "hs-a", "hs-c")
    assert recent == ()

    assert kb.toggle_favorite_node(PERSISTENT, "hs-a", path) == (
        "hs-b",
        "hs-c",
    )
    assert kb.toggle_favorite_node(PERSISTENT, "hs-d", path) == (
        "hs-b",
        "hs-c",
        "hs-d",
    )

    assert kb.record_recent_node(PERSISTENT, "hs-a", path) == ("hs-a",)
    assert kb.record_recent_node(PERSISTENT, "hs-b", path) == (
        "hs-b",
        "hs-a",
    )
    for index in range(1, 9):
        kb.record_recent_node(PERSISTENT, f"hs-{index}", path)
    _favorites, recent = kb.load_knowledge_preferences(PERSISTENT, path)
    assert recent[0] == "hs-8"
    assert len(recent) == kb.MAX_RECENT_NODES

    store = SQLiteSettingsStore(path)
    try:
        store.set_many(
            {
                kb.FAVORITES_KEY: "not-a-list",
                kb.RECENT_KEY: [1, "hs-x", "hs-x", " "],
            }
        )
    finally:
        store.close()
    favorites, recent = kb.load_knowledge_preferences(PERSISTENT, path)
    assert favorites == ()
    assert recent == ("hs-x",)


def test_settings_page_knowledge_controls_are_accessible(
    tmp_path, monkeypatch
):
    """搜索、学段与状态控件渲染且不阻塞已有浏览流程。"""
    monkeypatch.setenv("MATHCOACH_DB", str(tmp_path / "controls.sqlite3"))
    tree, cards_by_id = _tree_and_cards()
    node = kb.filter_knowledge_nodes(tree, cards_by_id)[0]
    content_root = str(ROOT / "content")
    code = f"""
import streamlit as st
from mathcoach.content.loader import load_content
from mathcoach.domain.models import Consent
from mathcoach.memory.repository import InMemoryRepository
from mathcoach.llm import OfflineProvider
from mathcoach.ui.knowledge_browser import render_knowledge_browser

cards, _ = load_content(r'{content_root}', strict=False)
consent = Consent(memory=True, mistake_book=True)
repo = InMemoryRepository(consent)
render_knowledge_browser(
    cards, OfflineProvider(), repo, consent, focus_id='{node.id}'
)
"""
    at = AppTest.from_string(code, default_timeout=30)
    at.run()

    assert not at.exception
    assert any(box.label == "搜索知识点" for box in at.text_input)
    assert any(box.label == "学段" for box in at.selectbox)
    assert any(box.label == "学习状态" for box in at.selectbox)
    assert any(
        button.key == "knowledge_favorite_toggle"
        and button.label == "收藏此知识点"
        for button in at.button
    )


def test_knowledge_browser_search_filter_favorite_apptest(
    tmp_path, monkeypatch
):
    """浏览页支持搜索直达、收藏持久化、空结果提示与清空筛选。"""
    tree, cards_by_id = _tree_and_cards()
    nodes = kb.filter_knowledge_nodes(tree, cards_by_id)
    target = next(
        (
            node
            for node in nodes
            if node.id != "hs-function-intro-001" and "函数" in node.name
        ),
        nodes[1],
    )
    db_path = tmp_path / "knowledge-ui.sqlite3"
    monkeypatch.setenv("MATHCOACH_DB", str(db_path))
    at = AppTest.from_file(APP_PATH, default_timeout=20)
    at.run()
    at.selectbox[0].select("hs-function-intro-001").run()
    at.text_input[0].set_value("搞懂函数的概念")
    at.button[0].click().run()
    next(
        button for button in at.button if button.label == "先学习此知识点"
    ).click().run()

    assert not at.exception
    assert any(box.label == "搜索知识点" for box in at.text_input)

    def _search(value: str) -> None:
        """在知识点搜索框输入关键词并重跑。"""
        box = next(
            item for item in at.text_input if item.key == kb.SEARCH_QUERY_KEY
        )
        box.set_value(value).run()

    def _click_key(key: str) -> None:
        """按 key 点击唯一按钮并重跑。"""
        next(button for button in at.button if button.key == key).click().run()

    _search(target.name)
    assert not at.exception
    assert any("匹配" in caption.value for caption in at.caption)
    _click_key(f"knowledge_result_{target.id}")

    assert not at.exception
    assert any(
        button.key == "knowledge_favorite_toggle"
        and button.label == "收藏此知识点"
        for button in at.button
    )
    _click_key("knowledge_favorite_toggle")
    assert not at.exception
    assert any(
        button.key == "knowledge_favorite_toggle"
        and button.label == "取消收藏"
        for button in at.button
    )

    _search("")
    assert not at.exception
    assert any(
        expander.label == "我的收藏（1）" for expander in at.expander
    )
    assert any(
        button.label == f"★ {target.name}" for button in at.button
    )
    store = SQLiteSettingsStore(db_path)
    try:
        values = store.get_all()
    finally:
        store.close()
    assert values[kb.FAVORITES_KEY] == [target.id]

    _search("不存在的知识点xyz")
    assert any(
        "没有匹配的知识点" in info.value for info in at.info
    )
    _click_key("knowledge_clear_filters")
    assert not at.exception
    search_box = next(
        item for item in at.text_input if item.key == kb.SEARCH_QUERY_KEY
    )
    assert search_box.value == ""


def test_guest_favorites_stay_in_session_and_do_not_touch_disk(tmp_path):
    """游客收藏仅保存在会话状态，不创建持久数据库。"""
    path = tmp_path / "guest-knowledge.sqlite3"
    path_text = str(path)
    code = f"""
import streamlit as st
from mathcoach.domain.models import Consent
from mathcoach.ui.knowledge_browser import (
    load_knowledge_preferences,
    save_knowledge_favorites,
    toggle_favorite_node,
)

guest = Consent(memory=False, mistake_book=False)
save_knowledge_favorites(guest, ['hs-a'], path=r'{path_text}')
updated = toggle_favorite_node(guest, 'hs-b', path=r'{path_text}')
st.session_state['prefs'] = load_knowledge_preferences(
    guest, path=r'{path_text}'
)
st.session_state['updated'] = updated
st.session_state['session_favorites'] = st.session_state.get(
    '_knowledge_favorites'
)
"""
    at = AppTest.from_string(code)
    at.run()

    assert not at.exception
    assert at.session_state["updated"] == ("hs-a", "hs-b")
    assert at.session_state["prefs"] == (("hs-a", "hs-b"), ())
    assert at.session_state["session_favorites"] == ["hs-a", "hs-b"]
    assert not path.exists()
