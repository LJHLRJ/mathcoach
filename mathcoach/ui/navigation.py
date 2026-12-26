"""侧栏功能分组与最近使用入口：分组元数据与可折叠渲染。"""
from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

import streamlit as st

from .components import PRIMARY, SECONDARY, button_kwargs
from .recent_usage import KIND_KNOWLEDGE, KIND_MODE, RecentEntry


@dataclass(frozen=True)
class ModeGroup:
    """一个侧栏功能分组。

    Attributes:
        group_id: 分组标识，用于组件 key。
        title: 分组标题。
        modes: 分组内的功能模式名，顺序即展示顺序。
    """

    group_id: str
    title: str
    modes: tuple[str, ...]


MODE_GROUPS: tuple[ModeGroup, ...] = (
    ModeGroup(
        group_id="learning",
        title="学习",
        modes=("陪练", "先学后做", "按年级", "AI 出题", "模拟考试"),
    ),
    ModeGroup(
        group_id="review",
        title="复习",
        modes=("每日挑战", "挑战赛", "智能复习包", "错题变式", "学习路径", "周报"),
    ),
    ModeGroup(
        group_id="tools",
        title="工具",
        modes=("仪表盘", "智能练习册", "可打印练习单", "导出学习包"),
    ),
)

MODE_SLUGS: dict[str, str] = {
    "陪练": "session",
    "先学后做": "learn",
    "按年级": "grade",
    "AI 出题": "ai",
    "模拟考试": "exam",
    "每日挑战": "daily",
    "挑战赛": "challenge",
    "智能复习包": "review",
    "错题变式": "variants",
    "学习路径": "path",
    "周报": "weekly",
    "仪表盘": "dashboard",
    "智能练习册": "planner",
    "可打印练习单": "worksheet",
    "导出学习包": "export",
}


def grouped_modes() -> tuple[str, ...]:
    """按分组顺序返回全部功能模式名。"""
    return tuple(mode for group in MODE_GROUPS for mode in group.modes)


def group_for_mode(mode: str) -> ModeGroup | None:
    """返回功能模式所属分组；未知模式返回 None。"""
    return next(
        (group for group in MODE_GROUPS if mode in group.modes),
        None,
    )


def mode_slug(mode: str) -> str:
    """返回功能模式的 ASCII 标识，用作组件 key 后缀。"""
    return MODE_SLUGS.get(mode, "unknown")


def render_mode_groups(
    current_mode: str,
    on_select: Callable[[str], None],
) -> None:
    """渲染按类别分组的可折叠入口。

    当前模式所在分组默认展开，其余分组默认收起；展开或收起时
    通过 ``on_change`` 触发重跑，收起状态不渲染组内按钮。

    Args:
        current_mode: 当前功能模式名。
        on_select: 点击非当前模式按钮时的跳转回调。
    """
    active = group_for_mode(current_mode)
    for group in MODE_GROUPS:
        expanded_default = (
            active is not None and active.group_id == group.group_id
        )
        with st.expander(
            group.title,
            expanded=expanded_default,
            key=f"nav_group_{group.group_id}",
            on_change="rerun",
        ) as expander:
            if not expander.open:
                continue
            for mode in group.modes:
                selected = mode == current_mode
                label = f"● {mode}" if selected else mode
                role = PRIMARY if selected else SECONDARY
                st.button(
                    label,
                    key=f"nav_mode_{mode_slug(mode)}",
                    disabled=selected,
                    on_click=on_select,
                    args=(mode,),
                    **button_kwargs(role),
                )


def render_recent_usage(
    entries: Sequence[RecentEntry],
    *,
    on_mode: Callable[[str], None],
    on_knowledge: Callable[[str], None],
    on_clear: Callable[[], None] | None = None,
) -> None:
    """渲染最近使用列表，按存入顺序倒序展示并支持点击跳转。

    Args:
        entries: 最近使用条目，首项为最近访问。
        on_mode: 点击功能项条目的回调。
        on_knowledge: 点击知识点条目的回调。
        on_clear: 点击清空按钮的回调；为 None 时不显示清空按钮。
    """
    st.markdown(f"**最近使用（{len(entries)}）**")
    if not entries:
        st.caption("暂无最近使用记录。")
        return
    for entry in entries:
        if entry.kind == KIND_MODE:
            label = f"功能 · {entry.label}"
            key = f"recent_mode_{mode_slug(entry.id)}"
            callback = on_mode
        elif entry.kind == KIND_KNOWLEDGE:
            label = f"知识点 · {entry.label}"
            key = f"recent_knowledge_{entry.id}"
            callback = on_knowledge
        else:
            continue
        st.button(
            label,
            key=key,
            on_click=callback,
            args=(entry.id,),
        )
    if on_clear is not None:
        st.button(
            "清空最近使用",
            key="recent_usage_clear",
            on_click=on_clear,
        )
