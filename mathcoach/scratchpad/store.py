"""草稿存储：按题目保存自由文本，刷新或重进后恢复。"""
from __future__ import annotations

import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from ..config import db_path

SCRATCH_DB_ENV: str = "MATHCOACH_SCRATCH_DB"
SCRATCH_DB_NAME: str = "scratchpad.sqlite3"
SCRATCH_TABLE: str = "scratch_entries"
_SCHEMA = f"""
CREATE TABLE IF NOT EXISTS {SCRATCH_TABLE} (
    exercise_id TEXT PRIMARY KEY,
    content TEXT NOT NULL,
    updated_at TEXT NOT NULL
)
"""


def scratch_db_path() -> Path:
    """返回草稿库路径；默认与正式库同目录，文件名独立。"""
    override = os.getenv(SCRATCH_DB_ENV)
    if override:
        return Path(override)
    return db_path().with_name(SCRATCH_DB_NAME)


class ScratchStore:
    """按题目读写草稿文本的 SQLite 存储。"""

    def __init__(self, path: Path | str | None = None) -> None:
        """打开草稿库并确保表结构存在。"""
        self.path = Path(path) if path is not None else scratch_db_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._connection = sqlite3.connect(
            str(self.path), check_same_thread=False
        )
        self._connection.row_factory = sqlite3.Row
        self._connection.execute("PRAGMA journal_mode=WAL")
        self._connection.execute("PRAGMA busy_timeout=5000")
        self._connection.execute(_SCHEMA)
        self._connection.commit()

    def load(self, exercise_id: str) -> str:
        """读取某题的草稿；没有记录时返回空串。"""
        row = self._connection.execute(
            f"SELECT content FROM {SCRATCH_TABLE} WHERE exercise_id = ?",
            (exercise_id,),
        ).fetchone()
        return str(row["content"]) if row is not None else ""

    def save(self, exercise_id: str, content: str) -> None:
        """写入或覆盖某题的草稿。"""
        now = datetime.now(timezone.utc).isoformat()
        with self._connection:
            self._connection.execute(
                f"""
                INSERT INTO {SCRATCH_TABLE}(exercise_id, content, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(exercise_id) DO UPDATE SET
                    content = excluded.content,
                    updated_at = excluded.updated_at
                """,
                (exercise_id, content, now),
            )

    def clear(self, exercise_id: str) -> None:
        """删除某题的草稿。"""
        with self._connection:
            self._connection.execute(
                f"DELETE FROM {SCRATCH_TABLE} WHERE exercise_id = ?",
                (exercise_id,),
            )

    def close(self) -> None:
        """关闭数据库连接。"""
        self._connection.close()

    def __enter__(self) -> ScratchStore:
        """返回自身，供 with 语句复用连接。"""
        return self

    def __exit__(self, *exc_info: object) -> None:
        """退出 with 时关闭数据库连接。"""
        self.close()
