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
from typing import Any, Iterable, Protocol

from ..config import db_path
from ..domain.models import Consent
from ..safety.redlines import sanitize_text

STUDY_DB_ENV: str = "MATHCOACH_STUDY_DB"
STUDY_DB_NAME: str = "study-signals.sqlite3"
LEARNING_SECTIONS_TABLE: str = "learning_sections"
LEARNING_DOUBTS_TABLE: str = "learning_doubts"
AI_PAPERS_TABLE: str = "ai_papers"
AI_ATTEMPTS_TABLE: str = "ai_attempts"
AI_TUTOR_EVENTS_TABLE: str = "ai_tutor_events"
STUDY_TABLES: tuple[str, ...] = (
    LEARNING_SECTIONS_TABLE,
    LEARNING_DOUBTS_TABLE,
    AI_PAPERS_TABLE,
    AI_ATTEMPTS_TABLE,
    AI_TUTOR_EVENTS_TABLE,
)

_SECTION_KEYS = ("explain", "concept", "example")
STUDY_METRICS_PAPER_LIMIT: int = 10000
STUDY_METRICS_ATTEMPT_LIMIT: int = 100000
STUDY_METRICS_EVENT_LIMIT: int = 100000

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
CREATE INDEX IF NOT EXISTS idx_learning_doubts_card_id
ON {LEARNING_DOUBTS_TABLE}(card_id);
CREATE INDEX IF NOT EXISTS idx_ai_papers_created_at
ON {AI_PAPERS_TABLE}(created_at);
CREATE INDEX IF NOT EXISTS idx_ai_attempts_paper_id
ON {AI_ATTEMPTS_TABLE}(paper_id);
CREATE INDEX IF NOT EXISTS idx_ai_attempts_exercise_id
ON {AI_ATTEMPTS_TABLE}(exercise_id);
CREATE INDEX IF NOT EXISTS idx_ai_attempts_created_at
ON {AI_ATTEMPTS_TABLE}(created_at);
CREATE INDEX IF NOT EXISTS idx_ai_tutor_events_card_id
ON {AI_TUTOR_EVENTS_TABLE}(card_id);
CREATE INDEX IF NOT EXISTS idx_ai_tutor_events_paper_id
ON {AI_TUTOR_EVENTS_TABLE}(paper_id);
CREATE INDEX IF NOT EXISTS idx_ai_tutor_events_exercise_id
ON {AI_TUTOR_EVENTS_TABLE}(exercise_id);
CREATE INDEX IF NOT EXISTS idx_ai_tutor_events_created_at
ON {AI_TUTOR_EVENTS_TABLE}(created_at);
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


@dataclass(frozen=True)
class StudyAggregate:
    """学习行为指标聚合结果，供行为概览直接组装展示指标。

    Attributes:
        ai_latency_sum_ms: 提示/提问事件延迟总和（毫秒）。
        ai_latency_event_count: 计入平均延迟的事件数。
    """

    learning_cards_completed: int = 0
    learning_sections_viewed: int = 0
    learning_duration_s: int = 0
    doubts_total: int = 0
    doubts_open: int = 0
    ai_papers_created: int = 0
    ai_questions_attempted: int = 0
    ai_correct: int = 0
    ai_duration_s: int = 0
    ai_hint_count: int = 0
    ai_question_count: int = 0
    ai_latency_sum_ms: int = 0
    ai_latency_event_count: int = 0

    @property
    def ai_avg_latency_ms(self) -> float | None:
        """事件平均延迟（毫秒）；没有事件时为 None。"""
        if self.ai_latency_event_count == 0:
            return None
        return self.ai_latency_sum_ms / self.ai_latency_event_count


def aggregate_study_records(
    *,
    progress: Iterable[SectionProgress],
    doubts: Iterable[DoubtMark],
    papers_created: int,
    attempts: Iterable[AIPaperAttemptRecord],
    events: Iterable[TutorEvent],
) -> StudyAggregate:
    """汇总已读取的记录；供内存实现与兼容回退共用。"""
    cards: dict[str, set[str]] = {}
    sections_viewed = 0
    learning_duration = 0
    for item in progress:
        cards.setdefault(item.card_id, set()).add(item.section)
        sections_viewed += 1
        learning_duration += max(0, int(item.duration_s))
    completed = sum(
        1 for sections in cards.values() if len(sections) >= len(_SECTION_KEYS)
    )
    doubts_total = 0
    doubts_open = 0
    for doubt in doubts:
        doubts_total += 1
        if doubt.resolved_at is None:
            doubts_open += 1
    attempts_total = 0
    correct = 0
    attempt_duration = 0
    for attempt in attempts:
        attempts_total += 1
        if attempt.correct:
            correct += 1
        attempt_duration += max(0, int(attempt.duration_s))
    hints = 0
    questions = 0
    latency_sum = 0
    event_count = 0
    for event in events:
        event_count += 1
        if event.kind == "hint":
            hints += 1
        if event.kind == "question":
            questions += 1
        latency_sum += event.latency_ms
    return StudyAggregate(
        learning_cards_completed=completed,
        learning_sections_viewed=sections_viewed,
        learning_duration_s=learning_duration,
        doubts_total=doubts_total,
        doubts_open=doubts_open,
        ai_papers_created=papers_created,
        ai_questions_attempted=attempts_total,
        ai_correct=correct,
        ai_duration_s=attempt_duration,
        ai_hint_count=hints,
        ai_question_count=questions,
        ai_latency_sum_ms=latency_sum,
        ai_latency_event_count=event_count,
    )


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

    def study_metrics_aggregate(self) -> StudyAggregate: ...

    def close(self) -> None: ...


def _validate_section(section: str) -> str:
    if section not in _SECTION_KEYS:
        raise ValueError(f"未知学习章节：{section}")
    return section


class StudyStore:
    """SQLite 实现：WAL、busy_timeout，单把锁串行化写入。"""

    def __init__(self, path: Path | str | None = None) -> None:
        """打开或创建学习事件数据库并初始化表结构。"""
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

    def study_metrics_aggregate(self) -> StudyAggregate:
        """用 SQL 聚合学习行为指标，语义与全量列举后汇总一致。"""
        with self._lock:
            connection = self._connection
            progress = connection.execute(
                f"""
                SELECT COUNT(*) AS sections_viewed,
                       COALESCE(
                           SUM(CASE WHEN duration_s > 0 THEN duration_s ELSE 0 END),
                           0
                       ) AS duration
                FROM {LEARNING_SECTIONS_TABLE}
                """
            ).fetchone()
            completed = connection.execute(
                f"""
                SELECT COUNT(*) AS total FROM (
                    SELECT card_id
                    FROM {LEARNING_SECTIONS_TABLE}
                    GROUP BY card_id
                    HAVING COUNT(DISTINCT section) >= ?
                )
                """,
                (len(_SECTION_KEYS),),
            ).fetchone()
            doubts = connection.execute(
                f"""
                SELECT COUNT(*) AS total,
                       COALESCE(
                           SUM(CASE WHEN resolved_at IS NULL
                                         OR resolved_at = '' THEN 1 ELSE 0 END),
                           0
                       ) AS open
                FROM {LEARNING_DOUBTS_TABLE}
                """
            ).fetchone()
            papers_created = self._count_valid_papers(connection)
            attempts = self._attempt_aggregate(connection)
            events = self._event_aggregate(connection)
        return StudyAggregate(
            learning_cards_completed=int(completed["total"]) if completed else 0,
            learning_sections_viewed=(
                int(progress["sections_viewed"]) if progress else 0
            ),
            learning_duration_s=int(progress["duration"]) if progress else 0,
            doubts_total=int(doubts["total"]) if doubts else 0,
            doubts_open=int(doubts["open"]) if doubts else 0,
            ai_papers_created=papers_created,
            ai_questions_attempted=attempts[0],
            ai_correct=attempts[1],
            ai_duration_s=attempts[2],
            ai_hint_count=events[0],
            ai_question_count=events[1],
            ai_latency_sum_ms=events[2],
            ai_latency_event_count=events[3],
        )

    @staticmethod
    def _count_valid_papers(connection: sqlite3.Connection) -> int:
        """统计最新窗口内可解析的练习卷数量，与 list_papers 一致。"""
        try:
            row = connection.execute(
                f"""
                SELECT COUNT(*) AS total FROM (
                    SELECT payload
                    FROM {AI_PAPERS_TABLE}
                    ORDER BY created_at DESC
                    LIMIT ?
                )
                WHERE json_valid(payload)
                """,
                (STUDY_METRICS_PAPER_LIMIT,),
            ).fetchone()
        except sqlite3.OperationalError:
            rows = connection.execute(
                f"""
                SELECT payload
                FROM {AI_PAPERS_TABLE}
                ORDER BY created_at DESC
                LIMIT ?
                """,
                (STUDY_METRICS_PAPER_LIMIT,),
            ).fetchall()
            total = 0
            for row in rows:
                try:
                    json.loads(row["payload"])
                except json.JSONDecodeError:
                    continue
                total += 1
            return total
        return int(row["total"]) if row else 0

    @staticmethod
    def _attempt_aggregate(
        connection: sqlite3.Connection,
    ) -> tuple[int, int, int]:
        """聚合作答数、正确数与有效用时；超过窗口上限时只计最新窗口。"""
        total_row = connection.execute(
            f"SELECT COUNT(*) AS total FROM {AI_ATTEMPTS_TABLE}"
        ).fetchone()
        total = int(total_row["total"]) if total_row else 0
        columns = """
            COALESCE(SUM(CASE WHEN correct != 0 THEN 1 ELSE 0 END), 0)
                AS correct,
            COALESCE(SUM(CASE WHEN duration_s > 0 THEN duration_s ELSE 0 END), 0)
                AS duration
        """
        if total <= STUDY_METRICS_ATTEMPT_LIMIT:
            row = connection.execute(
                f"SELECT {columns} FROM {AI_ATTEMPTS_TABLE}"
            ).fetchone()
            count = total
        else:
            row = connection.execute(
                f"""
                SELECT {columns} FROM (
                    SELECT correct, duration_s
                    FROM {AI_ATTEMPTS_TABLE}
                    ORDER BY created_at DESC, rowid DESC
                    LIMIT ?
                )
                """,
                (STUDY_METRICS_ATTEMPT_LIMIT,),
            ).fetchone()
            count = STUDY_METRICS_ATTEMPT_LIMIT
        if row is None:
            return count, 0, 0
        return count, int(row["correct"]), int(row["duration"])

    @staticmethod
    def _event_aggregate(
        connection: sqlite3.Connection,
    ) -> tuple[int, int, int, int]:
        """聚合提示/提问次数与延迟；超过窗口上限时只计最新窗口。"""
        total_row = connection.execute(
            f"SELECT COUNT(*) AS total FROM {AI_TUTOR_EVENTS_TABLE}"
        ).fetchone()
        total = int(total_row["total"]) if total_row else 0
        columns = """
            COALESCE(SUM(CASE WHEN kind = 'hint' THEN 1 ELSE 0 END), 0)
                AS hints,
            COALESCE(SUM(CASE WHEN kind = 'question' THEN 1 ELSE 0 END), 0)
                AS questions,
            COALESCE(SUM(latency_ms), 0) AS latency_sum
        """
        if total <= STUDY_METRICS_EVENT_LIMIT:
            row = connection.execute(
                f"SELECT {columns} FROM {AI_TUTOR_EVENTS_TABLE}"
            ).fetchone()
            count = total
        else:
            row = connection.execute(
                f"""
                SELECT {columns} FROM (
                    SELECT kind, latency_ms
                    FROM {AI_TUTOR_EVENTS_TABLE}
                    ORDER BY created_at DESC, rowid DESC
                    LIMIT ?
                )
                """,
                (STUDY_METRICS_EVENT_LIMIT,),
            ).fetchone()
            count = STUDY_METRICS_EVENT_LIMIT
        if row is None:
            return 0, 0, 0, count
        return (
            int(row["hints"]),
            int(row["questions"]),
            int(row["latency_sum"]),
            count,
        )

    def close(self) -> None:
        self._connection.close()

    def __enter__(self) -> StudyStore:
        """返回自身，供 with 语句复用连接。"""
        return self

    def __exit__(self, *exc_info: object) -> None:
        """退出 with 时关闭数据库连接。"""
        self.close()


class InMemoryStudyStore:
    """游客模式：只保留在当前进程内存，不落盘。"""

    def __init__(self) -> None:
        """初始化内存中的进度、存疑、练习卷与事件容器。"""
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

    def study_metrics_aggregate(self) -> StudyAggregate:
        """按与 SQLite 实现一致的语义汇总内存记录。"""
        return aggregate_study_records(
            progress=self._progress.values(),
            doubts=self._doubts,
            papers_created=min(
                len(self._papers), STUDY_METRICS_PAPER_LIMIT
            ),
            attempts=self._attempts[-STUDY_METRICS_ATTEMPT_LIMIT:],
            events=self._tutor_events[-STUDY_METRICS_EVENT_LIMIT:],
        )

    def close(self) -> None:
        return None

    def __enter__(self) -> InMemoryStudyStore:
        """返回自身，供 with 语句复用内存存储。"""
        return self

    def __exit__(self, *exc_info: object) -> None:
        """退出 with 时调用 close 释放内存数据。"""
        self.close()


def build_study_store(
    consent: Consent, path: Path | str | None = None
) -> StudyStore | InMemoryStudyStore:
    """与现有同意模型一致：游客模式返回内存实现，否则落盘。"""
    if not (consent.memory or consent.mistake_book):
        return InMemoryStudyStore()
    return StudyStore(path)
