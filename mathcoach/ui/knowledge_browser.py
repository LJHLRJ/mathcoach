"""知识点浏览：层级树、搜索筛选、收藏与学习卡片入口。"""
from __future__ import annotations

import sqlite3
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

import streamlit as st

from ..config import db_path
from ..domain.knowledge_tree import (
    KnowledgeNode,
    KnowledgeTree,
    KnowledgeTreeError,
    load_knowledge_tree,
    load_learning_card,
)
from ..domain.models import Consent, KnowledgeCard
from ..llm import Provider
from ..memory.repository import (
    Repository,
    card_practice_counts_for,
    practice_counts_by_card_for,
)
from ..memory.settings_repo import SQLiteSettingsStore
from ..session.engine import SessionEngine
from .components import PRIMARY, button_kwargs
from .icons import ICON_PLAY
from .recent_usage import KIND_KNOWLEDGE, record_recent_usage
from .visuals.registry import kc_visuals_for_exercises, render_kc_visual

LEARNING_CARDS_ENABLED_KEY: str = "learning_cards_enabled"
READY_THRESHOLD: float = 0.6
FAVORITES_KEY: str = "knowledge_favorites"
RECENT_KEY: str = "knowledge_recent"
FAVORITES_SESSION_KEY: str = "_knowledge_favorites"
RECENT_SESSION_KEY: str = "_knowledge_recent"
SEARCH_QUERY_KEY: str = "knowledge_search_query"
STAGE_FILTER_KEY: str = "knowledge_stage_filter"
STATUS_FILTER_KEY: str = "knowledge_status_filter"
STAGE_ALL: str = "全部学段"
STATUS_ALL: str = "全部状态"
STATUS_OPTIONS: tuple[str, ...] = (STATUS_ALL, "未开始", "学习中", "待复习", "已熟练")
MAX_SEARCH_QUERY_CHARS: int = 80
MAX_RECENT_NODES: int = 6


@dataclass(frozen=True)
class LearningStatus:
    """知识点的学习闭环状态。

    Attributes:
        state: 未开始 / 学习中 / 待复习 / 已熟练。
        mastery: BKT 掌握概率，没有记录时为 None。
        receipt_count: 收据数。
        mistake_count: 错题数。
        pending_review: 未掌握的错题数。
        suggestion: 下一步建议。
    """

    state: str
    mastery: float | None
    receipt_count: int
    mistake_count: int
    pending_review: int
    suggestion: str


def summarize_learning(
    *,
    mastery: float | None,
    receipt_count: int,
    mistake_count: int,
    pending_review: int,
    prerequisites: tuple[str, ...] = (),
    ready_threshold: float = READY_THRESHOLD,
) -> LearningStatus:
    """把练习与掌握度汇总成闭环状态；只做展示，不参与调度。"""
    if pending_review > 0:
        state = "待复习"
        suggestion = (
            f"先复习 {pending_review} 道待复习错题，再继续本知识点。"
        )
    elif receipt_count == 0 and mistake_count == 0:
        state = "未开始"
        suggestion = "先看学习卡片，再点“开始练习此知识点”。"
        if prerequisites:
            suggestion += f"若卡住，先复习「{prerequisites[0]}」。"
    elif mastery is not None and mastery >= ready_threshold:
        state = "已熟练"
        suggestion = "可以继续下一个知识点，或回到学习路径查看推荐。"
    else:
        state = "学习中"
        if (
            mastery is not None
            and mastery < 0.3
            and prerequisites
        ):
            suggestion = (
                f"建议先复习「{prerequisites[0]}」，再继续本知识点。"
            )
        else:
            suggestion = "继续练习本知识点，必要时回看学习卡片。"
    return LearningStatus(
        state=state,
        mastery=mastery,
        receipt_count=receipt_count,
        mistake_count=mistake_count,
        pending_review=pending_review,
        suggestion=suggestion,
    )


def learning_status_for(
    repository: Repository, card_id: str, tree: KnowledgeTree
) -> LearningStatus:
    """汇总指定知识点的收据、错题、待复习与先修，生成闭环状态。"""
    counts = card_practice_counts_for(repository, card_id)
    prerequisites = tuple(
        node.name
        for node_id in tree.prerequisite_chain(card_id, max_depth=2)
        if (node := tree.node(node_id)) is not None
    )
    return summarize_learning(
        mastery=repository.get_mastery(card_id),
        receipt_count=counts.receipt_count,
        mistake_count=counts.mistake_count,
        pending_review=counts.pending_review,
        prerequisites=prerequisites,
    )


def render_learning_status(status: LearningStatus) -> None:
    """在知识点页与练习结束页复用同一闭环摘要。"""
    st.markdown("**学习闭环**")
    if status.mastery is None:
        st.caption(f"掌握度：暂无记录 · {status.state}")
    else:
        st.progress(status.mastery)
        st.caption(f"掌握度：{status.mastery:.0%} · {status.state}")
    st.caption(
        f"练习记录：{status.receipt_count} 张收据 · "
        f"{status.mistake_count} 道错题 · "
        f"{status.pending_review} 道待复习"
    )
    st.caption(f"下一步：{status.suggestion}")


def _is_guest(consent: Consent) -> bool:
    """记忆与错题本都关闭时视为游客。"""
    return not (consent.memory or consent.mistake_book)


def load_learning_cards_enabled(
    consent: Consent, path: Path | None = None
) -> bool:
    """读取“学习卡片显示”开关；默认开启。"""
    if _is_guest(consent):
        return bool(st.session_state.get(LEARNING_CARDS_ENABLED_KEY, True))
    if path is None:
        cached = st.session_state.get(LEARNING_CARDS_ENABLED_KEY)
        if isinstance(cached, bool):
            return cached
    try:
        store = SQLiteSettingsStore(path or db_path())
        try:
            values = store.get_all()
        finally:
            store.close()
    except (OSError, sqlite3.Error):
        return True
    value = bool(values.get(LEARNING_CARDS_ENABLED_KEY, True))
    if path is None:
        st.session_state[LEARNING_CARDS_ENABLED_KEY] = value
    return value


def save_learning_cards_enabled(
    consent: Consent, enabled: bool, path: Path | None = None
) -> bool:
    """保存“学习卡片显示”开关；失败时不阻断主流程。"""
    if _is_guest(consent):
        st.session_state[LEARNING_CARDS_ENABLED_KEY] = bool(enabled)
        return True
    try:
        store = SQLiteSettingsStore(path or db_path())
        try:
            store.set_many({LEARNING_CARDS_ENABLED_KEY: bool(enabled)})
        finally:
            store.close()
    except (OSError, sqlite3.Error):
        return False
    st.session_state[LEARNING_CARDS_ENABLED_KEY] = bool(enabled)
    return True


def _first_card(
    tree: KnowledgeTree, cards_by_id: dict[str, KnowledgeCard]
) -> KnowledgeNode | None:
    """按学段、课程、知识点的顺序找第一张有卡的节点。"""
    for stage in tree.nodes.values():
        if stage.parent_id is not None:
            continue
        for course in tree.children(stage.id):
            for node in tree.children(course.id):
                if node.id in cards_by_id:
                    return node
    return None


def _resolve_focus(
    tree: KnowledgeTree,
    cards_by_id: dict[str, KnowledgeCard],
    focus_id: str | None,
) -> KnowledgeNode | None:
    """解析聚焦节点；无效或没有对应卡片时回退到第一张有卡的节点。"""
    focus = tree.node(focus_id) if focus_id else None
    if focus is not None:
        if focus.id in cards_by_id:
            return focus
        for course in tree.children(focus.id):
            for node in tree.children(course.id):
                if node.id in cards_by_id:
                    return node
        for node in tree.children(focus.id):
            if node.id in cards_by_id:
                return node
    return _first_card(tree, cards_by_id)


def _strip_leading_title(text: str) -> str:
    """去掉学习卡片正文开头的 Markdown 一级标题。"""
    lines = text.splitlines()
    if lines and lines[0].startswith("# "):
        lines = lines[1:]
    return "\n".join(lines).strip()


def _select_node(node_id: str) -> None:
    """把知识点写进查询参数并触发重跑。"""
    st.query_params["kp"] = node_id
    st.rerun()


def _children_map(
    tree: KnowledgeTree,
) -> dict[str | None, tuple[KnowledgeNode, ...]]:
    """一次遍历构建父节点到排序子节点的映射，避免重复全表扫描。"""
    buckets: dict[str | None, list[KnowledgeNode]] = {}
    for node in tree.nodes.values():
        buckets.setdefault(node.parent_id, []).append(node)
    return {
        parent_id: tuple(sorted(items, key=lambda item: item.id))
        for parent_id, items in buckets.items()
    }


def _iter_leaf_nodes(
    tree: KnowledgeTree, cards_by_id: Mapping[str, KnowledgeCard]
) -> Iterator[tuple[KnowledgeNode, KnowledgeNode, KnowledgeNode]]:
    """按学段、课程、知识点顺序产出带卡片的知识点及其上级节点。"""
    children = _children_map(tree)
    for stage in tree.nodes.values():
        if stage.parent_id is not None:
            continue
        for course in children.get(stage.id, ()):
            for node in children.get(course.id, ()):
                if node.id in cards_by_id:
                    yield stage, course, node


def stage_filter_options(
    tree: KnowledgeTree, cards_by_id: Mapping[str, KnowledgeCard]
) -> tuple[tuple[str, str], ...]:
    """返回学段筛选选项 ``(label, stage_id)``，仅保留存在卡片的学段。"""
    stages: dict[str, str] = {}
    for stage, _course, _node in _iter_leaf_nodes(tree, cards_by_id):
        stages.setdefault(stage.id, stage.name)
    return (
        (STAGE_ALL, ""),
        *((name, stage_id) for stage_id, name in stages.items()),
    )


def search_text_for_node(
    node: KnowledgeNode,
    card: KnowledgeCard,
    *,
    stage_name: str = "",
    course_name: str = "",
) -> str:
    """拼接知识点搜索文本：名称、课程、章节、定义与说明。"""
    parts = (
        node.id,
        node.name,
        node.description,
        stage_name,
        course_name,
        card.course,
        card.chapter,
        card.definition,
    )
    return " ".join(part for part in parts if part).lower()


def query_tokens(query: str) -> tuple[str, ...]:
    """拆分搜索词：限制长度、转小写并去重保序。"""
    text = (query or "").strip()[:MAX_SEARCH_QUERY_CHARS].lower()
    tokens: list[str] = []
    for token in text.split():
        if token not in tokens:
            tokens.append(token)
    return tuple(tokens)


def filter_knowledge_nodes(
    tree: KnowledgeTree,
    cards_by_id: Mapping[str, KnowledgeCard],
    *,
    query: str = "",
    stage_id: str = "",
    status: str = "",
    statuses: Mapping[str, str] | None = None,
) -> tuple[KnowledgeNode, ...]:
    """按关键词、学段与学习状态筛选有卡片的知识点。

    Args:
        tree: 只读知识点树。
        cards_by_id: 卡片 ID 到卡片的映射。
        query: 空格分隔的关键词，全部命中才算匹配。
        stage_id: 根学段 ID；空串表示不限学段。
        status: 目标学习状态；空串或 ``全部状态`` 表示不限状态。
        statuses: 节点 ID 到状态的映射；仅在按状态筛选时使用。

    Returns:
        按学段、课程、知识点顺序排列的匹配节点元组。
    """
    tokens = query_tokens(query)
    status_filter = status if status and status != STATUS_ALL else ""
    matched: list[KnowledgeNode] = []
    for stage, course, node in _iter_leaf_nodes(tree, cards_by_id):
        if stage_id and stage.id != stage_id:
            continue
        if tokens:
            haystack = search_text_for_node(
                node,
                cards_by_id[node.id],
                stage_name=stage.name,
                course_name=course.name,
            )
            if not all(token in haystack for token in tokens):
                continue
        if status_filter and (
            statuses is None or statuses.get(node.id) != status_filter
        ):
            continue
        matched.append(node)
    return tuple(matched)


def status_for_tree_nodes(
    repository: Repository, nodes: Sequence[KnowledgeNode]
) -> dict[str, str]:
    """批量计算候选知识点学习状态，复用整库定向计数与单卡掌握度。"""
    counts = practice_counts_by_card_for(repository)
    results: dict[str, str] = {}
    for node in nodes:
        practice = counts.get(node.id)
        results[node.id] = summarize_learning(
            mastery=repository.get_mastery(node.id),
            receipt_count=practice.receipt_count if practice else 0,
            mistake_count=practice.mistake_count if practice else 0,
            pending_review=practice.pending_review if practice else 0,
        ).state
    return results


def _normalize_node_ids(
    values: object, *, limit: int | None = None
) -> tuple[str, ...]:
    """清洗节点 ID 列表；丢弃非法值、去重保序并按上限截断。"""
    if not isinstance(values, (list, tuple)):
        return ()
    result: list[str] = []
    for item in values:
        if not isinstance(item, str):
            continue
        node_id = item.strip()
        if not node_id or node_id in result:
            continue
        result.append(node_id)
        if limit is not None and len(result) >= limit:
            break
    return tuple(result)


def _knowledge_values(consent: Consent, path: Path | None) -> dict[str, object]:
    """读取收藏与最近查看的原始存储值；失败时返回空映射。"""
    if _is_guest(consent):
        return {
            FAVORITES_KEY: st.session_state.get(
                FAVORITES_SESSION_KEY, []
            ),
            RECENT_KEY: st.session_state.get(RECENT_SESSION_KEY, []),
        }
    try:
        store = SQLiteSettingsStore(path or db_path())
        try:
            return store.get_all()
        finally:
            store.close()
    except (OSError, sqlite3.Error):
        return {}


def _write_knowledge_values(
    consent: Consent,
    values: Mapping[str, object],
    path: Path | None,
) -> bool:
    """写入收藏或最近查看；游客写会话，持久模式写设置表。"""
    if _is_guest(consent):
        for key, value in values.items():
            session_key = (
                FAVORITES_SESSION_KEY
                if key == FAVORITES_KEY
                else RECENT_SESSION_KEY
            )
            st.session_state[session_key] = list(value)
        return True
    try:
        store = SQLiteSettingsStore(path or db_path())
        try:
            store.set_many(values)
        finally:
            store.close()
    except (OSError, sqlite3.Error):
        return False
    return True


def load_knowledge_preferences(
    consent: Consent, path: Path | None = None
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """读取收藏与最近查看节点；缺失或损坏时回退空元组。"""
    values = _knowledge_values(consent, path)
    return (
        _normalize_node_ids(values.get(FAVORITES_KEY)),
        _normalize_node_ids(values.get(RECENT_KEY), limit=MAX_RECENT_NODES),
    )


def save_knowledge_favorites(
    consent: Consent,
    node_ids: Sequence[str],
    path: Path | None = None,
) -> tuple[str, ...]:
    """保存收藏节点并返回规范化列表；写入失败时回退旧值。"""
    normalized = _normalize_node_ids(list(node_ids))
    if not _write_knowledge_values(
        consent, {FAVORITES_KEY: list(normalized)}, path
    ):
        return load_knowledge_preferences(consent, path)[0]
    return normalized


def toggle_favorite_node(
    consent: Consent, node_id: str, path: Path | None = None
) -> tuple[str, ...]:
    """切换节点收藏状态并返回更新后的收藏列表。"""
    key = node_id.strip()
    favorites, _recent = load_knowledge_preferences(consent, path)
    if not key:
        return favorites
    if key in favorites:
        updated = tuple(item for item in favorites if item != key)
    else:
        updated = (*favorites, key)
    return save_knowledge_favorites(consent, updated, path)


def record_recent_node(
    consent: Consent,
    node_id: str,
    path: Path | None = None,
    *,
    recent: tuple[str, ...] | None = None,
) -> tuple[str, ...]:
    """把节点移到最近查看首位并限制条数；返回更新后的列表。"""
    key = node_id.strip()
    current = (
        recent
        if recent is not None
        else load_knowledge_preferences(consent, path)[1]
    )
    if not key or current[:1] == (key,):
        return current
    updated = (key, *(item for item in current if item != key))[
        :MAX_RECENT_NODES
    ]
    if not _write_knowledge_values(
        consent, {RECENT_KEY: list(updated)}, path
    ):
        return current
    return updated


def _known_nodes(
    tree: KnowledgeTree,
    cards_by_id: Mapping[str, KnowledgeCard],
    node_ids: Sequence[str],
) -> tuple[KnowledgeNode, ...]:
    """按存储顺序过滤出当前内容中有效且有卡片的知识点。"""
    result: list[KnowledgeNode] = []
    for node_id in node_ids:
        node = tree.node(node_id)
        if node is not None and node.id in cards_by_id:
            result.append(node)
    return tuple(result)


def _render_quick_access(
    tree: KnowledgeTree,
    cards_by_id: Mapping[str, KnowledgeCard],
    recent: tuple[str, ...],
    favorites: tuple[str, ...],
) -> None:
    """渲染最近查看与收藏快捷入口；无有效记录时不占位。"""
    recent_nodes = _known_nodes(tree, cards_by_id, recent)
    favorite_nodes = _known_nodes(tree, cards_by_id, favorites)
    if recent_nodes:
        with st.expander(f"最近查看（{len(recent_nodes)}）", expanded=False):
            for item in recent_nodes:
                if st.button(
                    f"最近：{item.name}",
                    key=f"knowledge_recent_{item.id}",
                ):
                    _select_node(item.id)
    if favorite_nodes:
        with st.expander(f"我的收藏（{len(favorite_nodes)}）", expanded=False):
            for item in favorite_nodes:
                if st.button(
                    f"★ {item.name}",
                    key=f"knowledge_favorite_{item.id}",
                ):
                    _select_node(item.id)


def _clear_knowledge_filters() -> None:
    """重置搜索与筛选控件的会话状态。"""
    st.session_state[SEARCH_QUERY_KEY] = ""
    st.session_state[STAGE_FILTER_KEY] = STAGE_ALL
    st.session_state[STATUS_FILTER_KEY] = STATUS_ALL


def _stage_id_for(tree: KnowledgeTree, node: KnowledgeNode) -> str | None:
    """按两级父链解析根学段 ID；缺失时返回 None。"""
    if not node.parent_id:
        return None
    course = tree.node(node.parent_id)
    if course is None or not course.parent_id:
        return None
    return course.parent_id


def _render_knowledge_controls(
    tree: KnowledgeTree,
    cards_by_id: Mapping[str, KnowledgeCard],
    repository: Repository,
    current: KnowledgeNode,
    *,
    favorite_ids: set[str],
    recent: tuple[str, ...],
    favorites: tuple[str, ...],
) -> None:
    """渲染搜索、学段/状态筛选，并联动左侧结果列表或完整树。"""
    query = st.text_input(
        "搜索知识点",
        key=SEARCH_QUERY_KEY,
        max_chars=MAX_SEARCH_QUERY_CHARS,
        placeholder="名称 / 课程 / 关键词",
    )
    stage_options = stage_filter_options(tree, cards_by_id)
    stage_labels = [label for label, _stage_id in stage_options]
    if st.session_state.get(STAGE_FILTER_KEY) not in stage_labels:
        st.session_state[STAGE_FILTER_KEY] = STAGE_ALL
    if st.session_state.get(STATUS_FILTER_KEY) not in STATUS_OPTIONS:
        st.session_state[STATUS_FILTER_KEY] = STATUS_ALL
    stage_label = st.selectbox("学段", stage_labels, key=STAGE_FILTER_KEY)
    status_value = st.selectbox(
        "学习状态", STATUS_OPTIONS, key=STATUS_FILTER_KEY
    )
    stage_id = next(
        (
            option_id
            for label, option_id in stage_options
            if label == stage_label
        ),
        "",
    )
    active = (
        bool(query.strip())
        or bool(stage_id)
        or status_value != STATUS_ALL
    )
    if not active:
        _render_quick_access(tree, cards_by_id, recent, favorites)
        _render_tree(
            tree,
            cards_by_id,
            current,
            _stage_id_for(tree, current),
        )
        return
    statuses: dict[str, str] = {}
    if status_value != STATUS_ALL:
        candidates = filter_knowledge_nodes(
            tree,
            cards_by_id,
            query=query,
            stage_id=stage_id,
        )
        statuses = status_for_tree_nodes(repository, candidates)
    matched = filter_knowledge_nodes(
        tree,
        cards_by_id,
        query=query,
        stage_id=stage_id,
        status=status_value,
        statuses=statuses,
    )
    st.caption(f"匹配 {len(matched)} 个知识点")
    st.button(
        "清空筛选",
        key="knowledge_clear_filters",
        on_click=_clear_knowledge_filters,
    )
    if not matched:
        st.info("没有匹配的知识点，请调整搜索词或筛选条件。")
        return
    for item in matched:
        label = (
            f"★ {item.name}" if item.id in favorite_ids else item.name
        )
        if item.id == current.id:
            st.caption(f"● {label}")
        elif st.button(label, key=f"knowledge_result_{item.id}"):
            _select_node(item.id)


def _render_stage_children(
    stage: KnowledgeNode,
    children_map: Mapping[str | None, tuple[KnowledgeNode, ...]],
    cards_by_id: Mapping[str, KnowledgeCard],
    current: KnowledgeNode,
) -> None:
    """渲染单个学段展开后的课程标题与知识点按钮。"""
    for course in children_map.get(stage.id, ()):
        st.markdown(f"**{course.name}**")
        for node in children_map.get(course.id, ()):
            if node.id not in cards_by_id:
                continue
            if node.id == current.id:
                st.caption(f"● {node.name}")
            elif st.button(
                node.name,
                key=f"knowledge_node_{node.id}",
            ):
                _select_node(node.id)


def _render_tree(
    tree: KnowledgeTree,
    cards_by_id: Mapping[str, KnowledgeCard],
    current: KnowledgeNode,
    stage_id: str | None,
    *,
    children: Mapping[str | None, tuple[KnowledgeNode, ...]] | None = None,
) -> None:
    """渲染学段折叠树；默认收起，展开时才加载该学段的子内容。

    学段以折叠面板呈现，关闭状态不遍历课程与知识点，也不生成节点
    按钮；展开或收起通过 ``on_change`` 触发重跑并读取面板开合状态。
    """
    del stage_id  # 保留签名参数，学段默认全部收起
    children_map = children
    for stage in tree.nodes.values():
        if stage.parent_id is not None:
            continue
        with st.expander(
            stage.name,
            expanded=False,
            key=f"knowledge_stage_{stage.id}",
            on_change="rerun",
        ) as expander:
            if not expander.open:
                continue
            if children_map is None:
                children_map = _children_map(tree)
            _render_stage_children(stage, children_map, cards_by_id, current)


@st.fragment
def _render_kc_visual(kc_id: str, name: str) -> None:
    """渲染单个 KC 的动态讲解；失败时只提示，不阻断浏览。"""
    with st.expander(f"动态讲解：{name}", expanded=False):
        if render_kc_visual(kc_id) == "failed":
            st.info("动态讲解暂不可用，已保留文字讲解。")


@st.cache_resource
def _cached_knowledge_tree() -> KnowledgeTree:
    """缓存知识点树，避免每次浏览重跑都重新解析大 YAML。"""
    return load_knowledge_tree()


def render_knowledge_browser(
    cards: list[KnowledgeCard],
    provider: Provider,
    repository: Repository,
    consent: Consent,
    focus_id: str | None = None,
    *,
    on_start_practice: Callable[[KnowledgeCard], None] | None = None,
) -> None:
    """渲染知识点层级、学习卡片与练习入口。

    Args:
        cards: 全部知识点卡。
        provider: 讲解与追问使用的模型提供方。
        repository: 学习档案。
        consent: 当前同意设置。
        focus_id: 初始聚焦的知识点 ID；缺省读取查询参数 ``kp``。
        on_start_practice: 点击“开始练习此知识点”时的回调；缺省时
            直接在当前会话构造引擎，供独立挂载浏览页时使用。
    """
    from .learning_page import render_learning_gate, render_structured_learning
    from .study_runtime import get_study_store

    st.subheader("知识点浏览")
    try:
        tree = _cached_knowledge_tree()
    except KnowledgeTreeError as exc:
        st.error(f"知识点树加载失败：{exc}")
        return

    cards_by_id = {card.id: card for card in cards}
    focus = focus_id or st.query_params.get("kp")
    if isinstance(focus, list):
        focus = focus[0] if focus else None
    node = _resolve_focus(tree, cards_by_id, focus)
    if node is None:
        st.info("当前内容还没有可浏览的知识点。")
        return

    favorites, recent = load_knowledge_preferences(consent)
    if recent[:1] != (node.id,):
        recent = record_recent_node(consent, node.id, recent=recent)
    record_recent_usage(consent, KIND_KNOWLEDGE, node.id, node.name)
    favorite_ids = set(favorites)

    left, right = st.columns([1, 1.6])
    with left:
        _render_knowledge_controls(
            tree,
            cards_by_id,
            repository,
            node,
            favorite_ids=favorite_ids,
            recent=recent,
            favorites=favorites,
        )
    with right:
        st.markdown(f"### {node.name}")
        if st.button(
            "取消收藏" if node.id in favorite_ids else "收藏此知识点",
            key="knowledge_favorite_toggle",
        ):
            toggle_favorite_node(consent, node.id)
            st.rerun()
        card = cards_by_id.get(node.id)
        if card is not None:
            st.caption(f"{card.course} · {card.chapter}")
            st.markdown("**前置知识点**")
            if node.prerequisites:
                for parent_id in node.prerequisites:
                    parent = tree.node(parent_id)
                    if parent is not None and st.button(
                        parent.name,
                        key=f"knowledge_prereq_{parent.id}",
                    ):
                        _select_node(parent.id)
            else:
                st.caption("无")

        if card is None:
            text = load_learning_card(node.id)
            if text:
                st.markdown(_strip_leading_title(text))
            else:
                st.info("该知识点的学习卡片尚未填充。")

        study_store = get_study_store(consent)
        if card is not None:
            learning_enabled = load_learning_cards_enabled(consent)
            progress = render_structured_learning(
                card,
                study_store,
                learning_cards_enabled=learning_enabled,
            )
            kc_visuals = kc_visuals_for_exercises(
                exercise.id for exercise in card.exercises
            )
            if kc_visuals:
                st.markdown("**KC 动态讲解**")
                for kc_id, kc_name in kc_visuals:
                    _render_kc_visual(kc_id, kc_name)

            render_learning_status(
                learning_status_for(repository, card.id, tree)
            )
            unlocked = render_learning_gate(card, progress)
            start_kwargs: dict[str, object] = {
                "key": "knowledge_start_practice",
                "icon": ICON_PLAY,
                "disabled": not unlocked,
                **button_kwargs(PRIMARY),
            }
            if on_start_practice is not None:
                # 回调在重跑前执行，可在控件实例化前同步卡片选择器与模式键
                st.button(
                    "开始练习此知识点",
                    on_click=on_start_practice,
                    args=(card,),
                    **start_kwargs,
                )
            elif st.button("开始练习此知识点", **start_kwargs):
                st.session_state.engine = SessionEngine(
                    card=card,
                    provider=provider,
                    repository=repository,
                    consent=consent,
                )
                if st.session_state.get("app_mode") == "先学后做":
                    st.session_state["_learn_session_active"] = True
                st.query_params.clear()
                st.rerun()
        if st.button("返回当前任务", key="knowledge_back"):
            st.query_params.clear()
            st.rerun()
