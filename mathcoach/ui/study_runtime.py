"""UI 层共用：学习/AI 存储生命周期与行为指标展示。"""
from __future__ import annotations

import streamlit as st

from ..domain.models import Consent
from ..study import (
    StudyMetrics,
    build_study_metrics,
    build_study_store,
    render_metrics_lines,
)
from ..study.store import StudyStoreProtocol

STUDY_STORE_KEY: str = "_study_store"
STUDY_STORE_CONSENT_KEY: str = "_study_store_consent"


def get_study_store(consent: Consent) -> StudyStoreProtocol:
    """按当前同意状态获取会话级 StudyStore；切换游客/本机模式时自动重建。"""
    store = st.session_state.get(STUDY_STORE_KEY)
    signature = (bool(consent.memory), bool(consent.mistake_book))
    if store is None or st.session_state.get(STUDY_STORE_CONSENT_KEY) != signature:
        if store is not None:
            try:
                store.close()
            except Exception:
                pass
        store = build_study_store(consent)
        st.session_state[STUDY_STORE_KEY] = store
        st.session_state[STUDY_STORE_CONSENT_KEY] = signature
    return store


def render_study_metrics(
    store: StudyStoreProtocol, repository: object | None = None
) -> StudyMetrics:
    """展示学习时长、练习正确率与 AI 提示频次等行为数据。"""
    metrics = build_study_metrics(store, repository)
    with st.expander("学习行为数据概览", expanded=False):
        for line in render_metrics_lines(metrics):
            st.markdown(f"- {line}")
    return metrics
