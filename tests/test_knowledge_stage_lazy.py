"""知识点树学段折叠懒渲染：默认不渲染子内容，展开后加载并满足响应阈值。"""
from __future__ import annotations

from pathlib import Path

from streamlit.testing.v1 import AppTest

from mathcoach.content.loader import load_content
from mathcoach.domain.knowledge_tree import load_knowledge_tree

ROOT = Path(__file__).resolve().parents[1]
APP_PATH = ROOT / "app.py"
TARGET_ID = "hs-function-intro-001"
STAGE_NAMES = {"高中", "本科", "研究生"}


def _tree_and_cards():
    """加载真实知识点树与卡片映射。"""
    tree = load_knowledge_tree()
    cards, result = load_content(ROOT / "content", strict=False)
    assert result.ok
    return tree, {card.id: card for card in cards}


def _node_buttons(at: AppTest) -> list:
    """返回当前渲染出的知识点节点按钮。"""
    return [
        button
        for button in at.button
        if button.key and button.key.startswith("knowledge_node_")
    ]


def _open_knowledge(at: AppTest) -> None:
    """通过查询参数打开指定知识点浏览页。"""
    at.query_params["kp"] = TARGET_ID
    at.run()
    assert not at.exception


def test_stage_tree_collapsed_by_default_and_lazy_expands(
    tmp_path, monkeypatch
):
    """学段默认全部收起且不渲染节点按钮，展开后加载课程与知识点。"""
    tree, cards = _tree_and_cards()
    root_stage = tree.node("stage-highschool")
    assert root_stage is not None
    monkeypatch.setenv("MATHCOACH_DB", str(tmp_path / "lazy.sqlite3"))
    at = AppTest.from_file(APP_PATH, default_timeout=20)
    at.run()
    _open_knowledge(at)

    assert _node_buttons(at) == []
    stage_expanders = [
        expander
        for expander in at.expander
        if expander.label in STAGE_NAMES
    ]
    assert len(stage_expanders) == 3
    assert all(expander.label in STAGE_NAMES for expander in stage_expanders)

    expected_count = sum(
        1
        for course in tree.children(root_stage.id)
        for node in tree.children(course.id)
        if node.id in cards and node.id != TARGET_ID
    )
    key = f"knowledge_stage_{root_stage.id}"
    at.session_state[key] = True
    at.run()
    assert not at.exception
    buttons = _node_buttons(at)
    assert len(buttons) == expected_count
    assert all(
        button.key != f"knowledge_node_{TARGET_ID}" for button in buttons
    )

    target_button = buttons[0]
    target_id = target_button.key.removeprefix("knowledge_node_")
    target_button.click().run()
    assert not at.exception
    assert at.query_params.get("kp") == target_id
    assert any(
        subheader.value == "知识点浏览" for subheader in at.subheader
    )
    assert len(_node_buttons(at)) == expected_count

    at.session_state[key] = False
    at.run()
    assert not at.exception
    assert _node_buttons(at) == []


def test_stage_expand_render_within_latency_budget():
    """预热后展开单个学段的树渲染耗时不超过 200ms，收起状态只渲染面板。"""
    tree = load_knowledge_tree()
    root_stage = tree.node("stage-highschool")
    assert root_stage is not None
    content_root = str(ROOT / "content")
    code = f"""
import time
import streamlit as st
from mathcoach.content.loader import load_content
from mathcoach.domain.knowledge_tree import load_knowledge_tree
from mathcoach.ui import knowledge_browser as kb

st.button("预热", key="warm_button")
cards, _ = load_content(r'{content_root}', strict=False)
tree = load_knowledge_tree()
cards_by_id = {{card.id: card for card in cards}}
current = tree.node({TARGET_ID!r})
children = kb._children_map(tree)
started = time.perf_counter()
kb._render_tree(tree, cards_by_id, current, None, children=children)
st.session_state["tree_ms"] = (time.perf_counter() - started) * 1000
"""
    at = AppTest.from_string(code, default_timeout=30)
    at.run()
    assert not at.exception
    collapsed_ms = float(at.session_state["tree_ms"])
    assert _node_buttons(at) == []

    at.session_state[f"knowledge_stage_{root_stage.id}"] = True
    at.run()
    assert not at.exception
    expanded_ms = float(at.session_state["tree_ms"])
    assert len(_node_buttons(at)) > 0
    assert collapsed_ms < expanded_ms
    assert expanded_ms < 200.0
