"""先学后做：三节结构化内容、进度门禁与存疑标记界面。"""
from __future__ import annotations

import time

import streamlit as st

from ..domain.models import KnowledgeCard
from ..learning import (
    SECTION_KEYS,
    add_doubt,
    build_structured_learning,
    gate_message,
    learning_progress,
    list_all_doubts,
    mark_section_viewed,
    resolve_doubt,
    section_title,
)
from ..study.store import StudyStoreProtocol
from .icons import ICON_CHECK


def render_structured_learning(
    card: KnowledgeCard,
    study_store: StudyStoreProtocol,
    *,
    learning_cards_enabled: bool = True,
):
    """渲染三节结构化学习内容与存疑标记；返回最新学习进度。"""
    learning = build_structured_learning(card)
    progress = learning_progress(study_store, card.id)
    st.markdown("### 先学后做 · 结构化学习")
    st.caption(
        "完成知识点讲解、基础概念说明、典型例题分步解析三节后，"
        "解锁对应练习题集；可随时标记存疑，练习与 AI 提示会自动关联。"
    )
    if not learning_cards_enabled:
        st.info("学习卡片原文显示已关闭；结构化学习内容仍可使用。")
    st.progress(
        progress.percent,
        text=f"学习进度：{len(progress.viewed)}/{len(SECTION_KEYS)} 节",
    )
    for section in learning.sections:
        viewed = section.key in progress.viewed
        label = f"{'✅' if viewed else '⬜'} {section.title}"
        with st.expander(label, expanded=not viewed):
            st.markdown(section.body)
            if section.example_stem:
                st.markdown(f"**例题**：{section.example_stem}")
            if section.steps:
                for index, step in enumerate(section.steps, start=1):
                    st.markdown(f"{index}. {step}")
            if viewed:
                st.caption("本节已浏览。")
            else:
                start_key = f"_study_start_{card.id}_{section.key}"
                st.session_state.setdefault(start_key, time.time())
                if st.button(
                    f"已读完：{section.title}",
                    key=f"study_done_{card.id}_{section.key}",
                    icon=ICON_CHECK,
                ):
                    duration = int(
                        max(
                            0.0,
                            min(
                                3600.0,
                                time.time()
                                - float(st.session_state.get(start_key, time.time())),
                            ),
                        )
                    )
                    mark_section_viewed(
                        study_store, card.id, section.key, duration_s=duration
                    )
                    st.session_state.pop(start_key, None)
                    st.rerun()
            note_key = f"study_doubt_note_{card.id}_{section.key}"
            note = st.text_input(
                "本节存疑备注（可选）",
                key=note_key,
                placeholder="例如：为什么这里要这样变形？",
            )
            if st.button(
                f"标记存疑：{section.title}",
                key=f"study_doubt_{card.id}_{section.key}",
            ):
                add_doubt(study_store, card.id, section.key, note.strip())
                st.rerun()

    doubts = list_all_doubts(study_store, card.id)
    if doubts:
        st.markdown("**我的存疑考点**")
        for doubt in doubts:
            note_text = f"：{doubt.note}" if doubt.note else ""
            status = "已解决" if doubt.resolved_at is not None else "待解决"
            st.caption(f"{section_title(doubt.section)}{note_text}（{status}）")
            if doubt.resolved_at is None and st.button(
                "标记为已解决",
                key=f"study_resolve_{doubt.id}",
            ):
                resolve_doubt(study_store, doubt.id)
                st.rerun()
    return progress


def render_learning_gate(card: KnowledgeCard, progress) -> bool:
    """展示门禁状态；返回是否已解锁。"""
    st.markdown("**先学后做 · 练习门禁**")
    if progress.completed:
        st.success("三节内容已完成，对应练习题集已解锁。")
    else:
        st.warning(gate_message(progress))
    return progress.completed


def render_doubt_banner(doubts) -> None:
    """在练习环节展示从学习阶段关联过来的存疑考点。"""
    if not doubts:
        return
    lines = "；".join(
        f"{section_title(item.section)}{('：' + item.note) if item.note else ''}"
        for item in doubts
    )
    st.info(f"你在学习时标记的存疑考点：{lines}")
