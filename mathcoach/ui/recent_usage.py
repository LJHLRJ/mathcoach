"""最近使用记录：功能项与知识点条目按访问时间倒序保存。"""
from __future__ import annotations

import sqlite3
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

import streamlit as st

from ..config import db_path
from ..domain.models import Consent
from ..memory.settings_repo import SQLiteSettingsStore

RECENT_USAGE_KEY: str = "recent_usage"
RECENT_USAGE_SESSION_KEY: str = "_recent_usage"
MAX_RECENT_USAGE: int = 8
MAX_ID_CHARS: int = 120
MAX_LABEL_CHARS: int = 40
KIND_MODE: str = "mode"
KIND_KNOWLEDGE: str = "knowledge"
ALLOWED_KINDS: tuple[str, ...] = (KIND_MODE, KIND_KNOWLEDGE)


@dataclass(frozen=True)
class RecentEntry:
    """一条最近使用记录。

    Attributes:
        kind: ``mode`` 表示功能项，``knowledge`` 表示知识点条目。
        id: 功能模式名或知识点节点 ID。
        label: 展示文案。
    """

    kind: str
    id: str
    label: str

    def to_dict(self) -> dict[str, str]:
        """转为可写入设置表的字典。"""
        return {"kind": self.kind, "id": self.id, "label": self.label}


def _is_guest(consent: Consent) -> bool:
    """记忆与错题本都关闭时视为游客。"""
    return not (consent.memory or consent.mistake_book)


def _clean_text(value: object, *, limit: int) -> str:
    """压缩空白并截断文本；非字符串返回空串。"""
    if not isinstance(value, str):
        return ""
    return " ".join(value.split())[:limit].strip()


def _normalize_entries(
    values: object, *, limit: int = MAX_RECENT_USAGE
) -> tuple[RecentEntry, ...]:
    """清洗存储值：只保留合法条目，去重保序并按上限截断。"""
    if not isinstance(values, (list, tuple)):
        return ()
    entries: list[RecentEntry] = []
    seen: set[tuple[str, str]] = set()
    for item in values:
        if not isinstance(item, Mapping):
            continue
        kind = _clean_text(item.get("kind"), limit=32)
        entry_id = _clean_text(item.get("id"), limit=MAX_ID_CHARS)
        if kind not in ALLOWED_KINDS or not entry_id:
            continue
        key = (kind, entry_id)
        if key in seen:
            continue
        seen.add(key)
        label = (
            _clean_text(item.get("label"), limit=MAX_LABEL_CHARS)
            or entry_id
        )
        entries.append(RecentEntry(kind=kind, id=entry_id, label=label))
        if len(entries) >= limit:
            break
    return tuple(entries)


def _load_raw(consent: Consent, path: Path | None) -> object:
    """读取原始存储值；游客读会话，持久模式读设置表。"""
    if _is_guest(consent):
        return st.session_state.get(RECENT_USAGE_SESSION_KEY, [])
    try:
        store = SQLiteSettingsStore(path or db_path())
        try:
            return store.get_all().get(RECENT_USAGE_KEY, [])
        finally:
            store.close()
    except (OSError, sqlite3.Error):
        return []


def _write_entries(
    consent: Consent,
    entries: Sequence[RecentEntry],
    path: Path | None,
) -> bool:
    """写入最近使用列表；游客写会话，持久模式写设置表。"""
    payload = [entry.to_dict() for entry in entries]
    if _is_guest(consent):
        st.session_state[RECENT_USAGE_SESSION_KEY] = payload
        return True
    try:
        store = SQLiteSettingsStore(path or db_path())
        try:
            store.set_many({RECENT_USAGE_KEY: payload})
        finally:
            store.close()
    except (OSError, sqlite3.Error):
        return False
    return True


def load_recent_usage(
    consent: Consent, path: Path | None = None
) -> tuple[RecentEntry, ...]:
    """读取最近使用列表；缺失或损坏时回退空元组。"""
    return _normalize_entries(_load_raw(consent, path))


def record_recent_usage(
    consent: Consent,
    kind: str,
    entry_id: str,
    label: str,
    path: Path | None = None,
) -> tuple[RecentEntry, ...]:
    """把条目移到首位并限制条数；返回更新后的列表。

    Args:
        consent: 授权状态，决定写入会话还是设置表。
        kind: 条目类型，取值见 ``ALLOWED_KINDS``。
        entry_id: 功能模式名或知识点节点 ID。
        label: 展示文案；空串时退回条目 ID。
        path: 可选设置数据库路径。
    """
    normalized_kind = _clean_text(kind, limit=32)
    target = _clean_text(entry_id, limit=MAX_ID_CHARS)
    if normalized_kind not in ALLOWED_KINDS or not target:
        return load_recent_usage(consent, path)
    current = load_recent_usage(consent, path)
    entry = RecentEntry(
        kind=normalized_kind,
        id=target,
        label=_clean_text(label, limit=MAX_LABEL_CHARS) or target,
    )
    if current[:1] == (entry,):
        return current
    updated = (
        entry,
        *(
            item
            for item in current
            if (item.kind, item.id) != (entry.kind, entry.id)
        ),
    )[:MAX_RECENT_USAGE]
    if not _write_entries(consent, updated, path):
        return current
    return updated


def clear_recent_usage(
    consent: Consent, path: Path | None = None
) -> bool:
    """清空最近使用记录；写入失败时返回 False。"""
    return _write_entries(consent, (), path)
