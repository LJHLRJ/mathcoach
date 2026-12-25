"""学习行为与 AI 练习存储：独立 SQLite 旁路库，游客模式使用内存实现。"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Protocol

from ..config import db_path
from ..domain.models import Consent
from ..safety.redlines import sanitize_text

STUDY_DB_ENV = "MATHCOACH_STUDY_DB"
STUDY_DB_NAME = "study-signals.sqlite3"
LEARNING_SECTIONS_TABLE = "learning_sections"
LEARNING_DOUBTS_TABLE = "learning_doubts"
AI_PAPERS_TABLE = "ai_papers"
AI_ATTEMPTS_TABLE = "ai_attempts"
AI_TUTOR_EVENTS_TABLE = "ai_tutor_events"
STUDY_TABLES = (
    LEARNING_SECTIONS_TABLE,
    LEARNING_DOUBTS_TABLE,
    AI_PAPERS_TABLE,
    AI_ATTEMPTS_TABLE,
    AI_TUTOR_EVENTS_TABLE,
)

_SECTION_KEYS = ("explain", "concept", "example")

_SCHEMA = f"""
CREATE TABLE IF NOT EXISTS {LEARNING_SECTIONS_TABLE} (
    card_id TEXT NOT NULL,
    section TEXT NOT NULL,
    viewed_at TEXT NOT NULL,
    duration_s INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (card_id, section)
);
CREATE TABLE IF NOT EXISTS {LEARNING_DOUBTS_TABLE} (
    id TEXT PRIMARY KEY,
    card_id TEXT NOT NULL,
    section TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    resolved_at TEXT
);
CREATE TABLE IF NOT EXISTS {AI_PAPERS_TABLE} (
    id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    payload TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS {AI_ATTEMPTS_TABLE} (
    id TEXT PRIMARY KEY,
    paper_id TEXT NOT NULL,
    card_id TEXT NOT NULL,
    exercise_id TEXT NOT NULL,
    correct INTEGER NOT NULL,
    user_answer TEXT NOT NULL,
    expected_answer TEXT NOT NULL,
    error_type TEXT NOT NULL DEFAULT '',
    explanation TEXT NOT NULL DEFAULT '',
    duration_s INTEGER NOT NULL DEFAULT 0,
    max_hint_level INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS {AI_TUTOR_EVENTS_TABLE} (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    card_id TEXT NOT NULL DEFAULT '',
    exercise_id TEXT NOT NULL DEFAULT '',
    paper_id TEXT NOT NULL DEFAULT '',
    level INTEGER NOT NULL DEFAULT 0,
    question TEXT NOT NULL DEFAULT '',
    answer TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT 'local',
    latency_ms INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
"""


def study_db_path() -> Path:
    """返回学习与 AI 练习旁路库路径；默认与主库同目录。"""
    override = os.getenv(STUDY_DB_ENV)
    if override:
        return Path(override)
    return db_path().with_name(STUDY_DB_NAME)


def _now(when: datetime | None = None) -> datetime:
    if when is None:
        return datetime.now(timezone.utc)
    if when.tzinfo is None:
        return when.replace(tzinfo=timezone.utc)
    return when.astimezone(timezone.utc)


def _text(when: datetime) -> str:
    return when.isoformat()


def _parse_time(raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:
        return datetime.fromisoformat(raw)
    except ValueError:
        return None


@dataclass(frozen=True)
class SectionProgress:
    """某个知识点某一节的浏览记录。"""

    card_id: str
    section: str
    viewed_at: datetime
    duration_s: int = 0


@dataclass(frozen=True)
class DoubtMark:
    """学习过程中标记的存疑考点。"""

    id: str
    card_id: str
    section: str
    note: str
    created_at: datetime
    resolved_at: datetime | None = None


@dataclass(frozen=True)
class AIPaperRecord:
    """保存的 AI 专属练习卷快照。"""

    id: str
    created_at: datetime
    payload: dict[str, Any]


@dataclass(frozen=True)
class AIPaperAttemptRecord:
    """AI 练习卷某道题的作答记录。"""

    id: str
    paper_id: str
    card_id: str
    exercise_id: str
    correct: bool
    user_answer: str
    expected_answer: str
    error_type: str
    explanation: str
    duration_s: int
    max_hint_level: int
    created_at: datetime


@dataclass(frozen=True)
class TutorEvent:
    """AI 提示或自由提问事件。"""

    id: str
    kind: str
    card_id: str
    exercise_id: str
    paper_id: str
    level: int
    question: str
    answer: str
    source: str
    latency_ms: int
    created_at: datetime


class StudyStoreProtocol(Protocol):
    """学习与 AI 事件存储的最小接口，SQLite 与内存实现共用。"""

    def mark_section_viewed(
        self,
        card_id: str,
        section: str,
        duration_s: int = 0,
        when: datetime | None = None,
    ) -> SectionProgress: ...

    def get_progress(self, card_id: str) -> dict[str, SectionProgress]: ...

    def list_progress(self) -> list[SectionProgress]: ...

    def add_doubt(
        self,
        card_id: str,
        section: str,
        note: str = "",
        when: datetime | None = None,
    ) -> DoubtMark: ...

    def list_doubts(
        self,
        card_id: str | None = None,
        *,
        include_resolved: bool = True,
    ) -> list[DoubtMark]: ...

    def resolve_doubt(
        self, doubt_id: str, when: datetime | None = None
    ) -> bool: ...

    def save_paper(self, record: AIPaperRecord) -> str: ...

    def load_paper(self, paper_id: str) -> AIPaperRecord | None: ...

    def list_papers(self, limit: int = 20) -> list[AIPaperRecord]: ...

    def record_paper_attempts(
        self, records: list[AIPaperAttemptRecord]
    ) -> int: ...

    def list_paper_attempts(
        self, paper_id: str | None = None, limit: int = 200
    ) -> list[AIPaperAttemptRecord]: ...

    def record_tutor_event(self, event: TutorEvent) -> str: ...

    def list_tutor_events(
        self,
        card_id: str | None = None,
        *,
        kind: str | None = None,
        limit: int = 200,
    ) -> list[TutorEvent]: ...

    def close(self) -> None: ...


def _validate_section(section: str) -> str:
    if section not in _SECTION_KEYS:
        raise ValueError(f"未知学习章节：{section}")
    return section


class StudyStore:
    """SQLite 实现：WAL、busy_timeout，单把锁串行化写入。"""

    def __init__(self, path: Path | str | None = None) -> None:
        self.path = Path(path) if path is not None else study_db_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._connection = sqlite3.connect(
            str(self.path), check_same_thread=False
        )
        self._connection.row_factory = sqlite3.Row
        self._connection.execute("PRAGMA journal_mode=WAL")
        self._connection.execute("PRAGMA busy_timeout=5000")
        self._connection.executescript(_SCHEMA)
        self._connection.commit()

    def mark_section_viewed(
        self,
        card_id: str,
        section: str,
        duration_s: int = 0,
        when: datetime | None = None,
    ) -> SectionProgress:
        _validate_section(section)
        moment = _now(when)
        duration = max(0, int(duration_s))
        with self._lock, self._connection:
            self._connection.execute(
                f"""
                INSERT INTO {LEARNING_SECTIONS_TABLE}(
                    card_id, section, viewed_at, duration_s
                ) VALUES (?, ?, ?, ?)
                ON CONFLICT(card_id, section) DO UPDATE SET
                    viewed_at = excluded.viewed_at,
                    duration_s = MAX(
                        {LEARNING_SECTIONS_TABLE}.duration_s,
                        excluded.duration_s
                    )
                """,
                (card_id, section, _text(moment), duration),
            )
        return SectionProgress(card_id, section, moment, duration)

    def get_progress(self, card_id: str) -> dict[str, SectionProgress]:
        with self._lock:
            rows = self._connection.execute(
                f"""
                SELECT card_id, section, viewed_at, duration_s
                FROM {LEARNING_SECTIONS_TABLE}
                WHERE card_id = ?
                """,
                (card_id,),
            ).fetchall()
        result: dict[str, SectionProgress] = {}
        for row in rows:
            moment = _parse_time(row["viewed_at"]) or _now()
            result[row["section"]] = SectionProgress(
                row["card_id"], row["section"], moment, int(row["duration_s"])
            )
        return result

    def list_progress(self) -> list[SectionProgress]:
        with self._lock:
            rows = self._connection.execute(
                f"""
                SELECT card_id, section, viewed_at, duration_s
                FROM {LEARNING_SECTIONS_TABLE}
                ORDER BY viewed_at ASC
                """
            ).fetchall()
        return [
            SectionProgress(
                row["card_id"],
                row["section"],
                _parse_time(row["viewed_at"]) or _now(),
                int(row["duration_s"]),
            )
            for row in rows
        ]

    def add_doubt(
        self,
        card_id: str,
        section: str,
        note: str = "",
        when: datetime | None = None,
    ) -> DoubtMark:
        _validate_section(section)
        moment = _now(when)
        doubt = DoubtMark(
            id=uuid.uuid4().hex,
            card_id=card_id,
            section=section,
            note=sanitize_text(note.strip())[:300],
            created_at=moment,
        )
        with self._lock, self._connection:
            self._connection.execute(
                f"""
                INSERT INTO {LEARNING_DOUBTS_TABLE}(
                    id, card_id, section, note, created_at, resolved_at
                ) VALUES (?, ?, ?, ?, ?, NULL)
                """,
                (
                    doubt.id,
                    doubt.card_id,
                    doubt.section,
                    doubt.note,
                    _text(doubt.created_at),
                ),
            )
        return doubt

    def list_doubts(
        self,
        card_id: str | None = None,
        *,
        include_resolved: bool = True,
    ) -> list[DoubtMark]:
        query = f"SELECT * FROM {LEARNING_DOUBTS_TABLE}"
        clauses: list[str] = []
        params: list[Any] = []
        if card_id is not None:
            clauses.append("card_id = ?")
            params.append(card_id)
        if not include_resolved:
            clauses.append("resolved_at IS NULL")
        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        query += " ORDER BY created_at DESC, rowid DESC"
        with self._lock:
            rows = self._connection.execute(query, params).fetchall()
        return [
            DoubtMark(
                id=row["id"],
                card_id=row["card_id"],
                section=row["section"],
                note=row["note"],
                created_at=_parse_time(row["created_at"]) or _now(),
                resolved_at=_parse_time(row["resolved_at"]),
            )
            for row in rows
        ]

    def resolve_doubt(
        self, doubt_id: str, when: datetime | None = None
    ) -> bool:
        moment = _now(when)
        with self._lock, self._connection:
            cursor = self._connection.execute(
                f"""
                UPDATE {LEARNING_DOUBTS_TABLE}
                SET resolved_at = ?
                WHERE id = ? AND resolved_at IS NULL
                """,
                (_text(moment), doubt_id),
            )
        return cursor.rowcount > 0

    def save_paper(self, record: AIPaperRecord) -> str:
        payload = json.dumps(record.payload, ensure_ascii=False)
        with self._lock, self._connection:
            self._connection.execute(
                f"""
                INSERT INTO {AI_PAPERS_TABLE}(id, created_at, payload)
                VALUES (?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    created_at = excluded.created_at,
                    payload = excluded.payload
                """,
                (record.id, _text(_now(record.created_at)), payload),
            )
        return record.id

    def load_paper(self, paper_id: str) -> AIPaperRecord | None:
        with self._lock:
            row = self._connection.execute(
                f"SELECT id, created_at, payload FROM {AI_PAPERS_TABLE} WHERE id = ?",
                (paper_id,),
            ).fetchone()
        if row is None:
            return None
        try:
            payload = json.loads(row["payload"])
        except json.JSONDecodeError:
            return None
        return AIPaperRecord(
            id=row["id"],
            created_at=_parse_time(row["created_at"]) or _now(),
            payload=payload,
        )

    def list_papers(self, limit: int = 20) -> list[AIPaperRecord]:
        with self._lock:
            rows = self._connection.execute(
                f"""
                SELECT id, created_at, payload FROM {AI_PAPERS_TABLE}
                ORDER BY created_at DESC LIMIT ?
                """,
                (max(1, int(limit)),),
            ).fetchall()
        records: list[AIPaperRecord] = []
        for row in rows:
            try:
                payload = json.loads(row["payload"])
            except json.JSONDecodeError:
                continue
            records.append(
                AIPaperRecord(
                    id=row["id"],
                    created_at=_parse_time(row["created_at"]) or _now(),
                    payload=payload,
                )
            )
        return records

    def record_paper_attempts(self, records: list[AIPaperAttemptRecord]) -> int:
        if not records:
            return 0
        with self._lock, self._connection:
            for record in records:
                self._connection.execute(
                    f"""
                    INSERT INTO {AI_ATTEMPTS_TABLE}(
                        id, paper_id, card_id, exercise_id, correct,
                        user_answer, expected_answer, error_type,
                        explanation, duration_s, max_hint_level, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        record.id,
                        record.paper_id,
                        record.card_id,
                        record.exercise_id,
                        int(record.correct),
                        sanitize_text(record.user_answer)[:500],
                        sanitize_text(record.expected_answer)[:500],
                        sanitize_text(record.error_type)[:80],
                        sanitize_text(record.explanation)[:1000],
                        max(0, int(record.duration_s)),
                        max(0, int(record.max_hint_level)),
                        _text(_now(record.created_at)),
                    ),
                )
        return len(records)

    def list_paper_attempts(
        self, paper_id: str | None = None, limit: int = 200
    ) -> list[AIPaperAttemptRecord]:
        query = f"SELECT * FROM {AI_ATTEMPTS_TABLE}"
        params: list[Any] = []
        if paper_id is not None:
            query += " WHERE paper_id = ?"
            params.append(paper_id)
        query += " ORDER BY created_at DESC, rowid DESC LIMIT ?"
        params.append(max(1, int(limit)))
        with self._lock:
            rows = self._connection.execute(query, params).fetchall()
        return [
            AIPaperAttemptRecord(
                id=row["id"],
                paper_id=row["paper_id"],
                card_id=row["card_id"],
                exercise_id=row["exercise_id"],
                correct=bool(row["correct"]),
                user_answer=row["user_answer"],
                expected_answer=row["expected_answer"],
                error_type=row["error_type"],
                explanation=row["explanation"],
                duration_s=int(row["duration_s"]),
                max_hint_level=int(row["max_hint_level"]),
                created_at=_parse_time(row["created_at"]) or _now(),
            )
            for row in rows
        ]

    def record_tutor_event(self, event: TutorEvent) -> str:
        with self._lock, self._connection:
            self._connection.execute(
                f"""
                INSERT INTO {AI_TUTOR_EVENTS_TABLE}(
                    id, kind, card_id, exercise_id, paper_id, level,
                    question, answer, source, latency_ms, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event.id,
                    event.kind,
                    event.card_id,
                    event.exercise_id,
                    event.paper_id,
                    int(event.level),
                    sanitize_text(event.question)[:500],
                    sanitize_text(event.answer)[:1500],
                    event.source,
                    max(0, int(event.latency_ms)),
                    _text(_now(event.created_at)),
                ),
            )
        return event.id

    def list_tutor_events(
        self,
        card_id: str | None = None,
        *,
        kind: str | None = None,
        limit: int = 200,
    ) -> list[TutorEvent]:
        query = f"SELECT * FROM {AI_TUTOR_EVENTS_TABLE}"
        clauses: list[str] = []
        params: list[Any] = []
        if card_id is not None:
            clauses.append("card_id = ?")
            params.append(card_id)
        if kind is not None:
            clauses.append("kind = ?")
            params.append(kind)
        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        query += " ORDER BY created_at DESC, rowid DESC LIMIT ?"
        params.append(max(1, int(limit)))
        with self._lock:
            rows = self._connection.execute(query, params).fetchall()
        return [
            TutorEvent(
                id=row["id"],
                kind=row["kind"],
                card_id=row["card_id"],
                exercise_id=row["exercise_id"],
                paper_id=row["paper_id"],
                level=int(row["level"]),
                question=row["question"],
                answer=row["answer"],
                source=row["source"],
                latency_ms=int(row["latency_ms"]),
                created_at=_parse_time(row["created_at"]) or _now(),
            )
            for row in rows
        ]

    def close(self) -> None:
        self._connection.close()

    def __enter__(self) -> StudyStore:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()


class InMemoryStudyStore:
    """游客模式：只保留在当前进程内存，不落盘。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._progress: dict[tuple[str, str], SectionProgress] = {}
        self._doubts: list[DoubtMark] = []
        self._papers: dict[str, AIPaperRecord] = {}
        self._attempts: list[AIPaperAttemptRecord] = []
        self._tutor_events: list[TutorEvent] = []

    def mark_section_viewed(
        self,
        card_id: str,
        section: str,
        duration_s: int = 0,
        when: datetime | None = None,
    ) -> SectionProgress:
        _validate_section(section)
        moment = _now(when)
        with self._lock:
            previous = self._progress.get((card_id, section))
            total = max(
                previous.duration_s if previous else 0,
                0,
                int(duration_s),
            )
            record = SectionProgress(card_id, section, moment, total)
            self._progress[(card_id, section)] = record
        return record

    def get_progress(self, card_id: str) -> dict[str, SectionProgress]:
        return {
            section: record
            for (cid, section), record in self._progress.items()
            if cid == card_id
        }

    def list_progress(self) -> list[SectionProgress]:
        return sorted(self._progress.values(), key=lambda item: item.viewed_at)

    def add_doubt(
        self,
        card_id: str,
        section: str,
        note: str = "",
        when: datetime | None = None,
    ) -> DoubtMark:
        _validate_section(section)
        moment = _now(when)
        doubt = DoubtMark(
            uuid.uuid4().hex,
            card_id,
            section,
            sanitize_text(note.strip())[:300],
            moment,
        )
        with self._lock:
            self._doubts.append(doubt)
        return doubt

    def list_doubts(
        self,
        card_id: str | None = None,
        *,
        include_resolved: bool = True,
    ) -> list[DoubtMark]:
        items = [
            doubt
            for doubt in reversed(self._doubts)
            if (card_id is None or doubt.card_id == card_id)
            and (include_resolved or doubt.resolved_at is None)
        ]
        return items

    def resolve_doubt(
        self, doubt_id: str, when: datetime | None = None
    ) -> bool:
        moment = _now(when)
        with self._lock:
            for index, doubt in enumerate(self._doubts):
                if doubt.id == doubt_id and doubt.resolved_at is None:
                    self._doubts[index] = DoubtMark(
                        doubt.id,
                        doubt.card_id,
                        doubt.section,
                        doubt.note,
                        doubt.created_at,
                        moment,
                    )
                    return True
        return False

    def save_paper(self, record: AIPaperRecord) -> str:
        self._papers[record.id] = record
        return record.id

    def load_paper(self, paper_id: str) -> AIPaperRecord | None:
        return self._papers.get(paper_id)

    def list_papers(self, limit: int = 20) -> list[AIPaperRecord]:
        ordered = sorted(
            self._papers.values(), key=lambda item: item.created_at, reverse=True
        )
        return ordered[: max(1, int(limit))]

    def record_paper_attempts(self, records: list[AIPaperAttemptRecord]) -> int:
        self._attempts.extend(records)
        return len(records)

    def list_paper_attempts(
        self, paper_id: str | None = None, limit: int = 200
    ) -> list[AIPaperAttemptRecord]:
        items = [
            record
            for record in reversed(self._attempts)
            if paper_id is None or record.paper_id == paper_id
        ]
        return items[: max(1, int(limit))]

    def record_tutor_event(self, event: TutorEvent) -> str:
        self._tutor_events.append(event)
        return event.id

    def list_tutor_events(
        self,
        card_id: str | None = None,
        *,
        kind: str | None = None,
        limit: int = 200,
    ) -> list[TutorEvent]:
        items = [
            event
            for event in reversed(self._tutor_events)
            if (card_id is None or event.card_id == card_id)
            and (kind is None or event.kind == kind)
        ]
        return items[: max(1, int(limit))]

    def close(self) -> None:
        return None

    def __enter__(self) -> InMemoryStudyStore:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()


def build_study_store(
    consent: Consent, path: Path | str | None = None
) -> StudyStore | InMemoryStudyStore:
    """与现有同意模型一致：游客模式返回内存实现，否则落盘。"""
    if not (consent.memory or consent.mistake_book):
        return InMemoryStudyStore()
    return StudyStore(path)
