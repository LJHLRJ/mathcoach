"""优化操作追加式审计日志：哈希链、隐私字段约束与导出。"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import platform
import sys
import threading
from collections.abc import Iterable, Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..safety.redlines import sanitize_text
from . import guard

AUDIT_SCHEMA_VERSION: int = 1
AUDIT_FILENAME: str = "audit.jsonl"
MAX_TEXT_LENGTH: int = 240
MAX_VALUE_LENGTH: int = 120
_GENESIS_HASH = "0" * 64
_TAIL_CHUNK_BYTES = 64 * 1024

EXPORT_FIELDS: tuple[str, ...] = (
    "seq",
    "ts",
    "run_id",
    "trigger",
    "action_id",
    "phase",
    "authorized",
    "detail",
    "params",
    "metrics",
    "result",
    "error_type",
    "app_version",
    "platform",
    "python_version",
    "prev_hash",
    "entry_hash",
)

_FILE_LOCKS: dict[str, threading.Lock] = {}
_FILE_LOCKS_GUARD = threading.Lock()


def _lock_for(path: Path) -> threading.Lock:
    """同一日志路径复用同一进程内锁。"""
    key = str(path.resolve(strict=False))
    with _FILE_LOCKS_GUARD:
        lock = _FILE_LOCKS.get(key)
        if lock is None:
            lock = threading.Lock()
            _FILE_LOCKS[key] = lock
        return lock


def _canonical(payload: Mapping[str, Any]) -> bytes:
    """生成用于哈希的规范化 JSON 字节。"""
    return json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def _clean_scalar(value: Any) -> Any:
    """只保留安全标量；字符串脱敏并截断。"""
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value
    text = sanitize_text(str(value))
    return text[:MAX_VALUE_LENGTH]


def _is_sensitive_key(key: str) -> bool:
    """键名含敏感词时整值脱敏，避免把密钥写入日志。"""
    normalized = key.strip().lower().replace("-", "").replace("_", "")
    return any(
        marker in normalized
        for marker in (
            "token",
            "apikey",
            "password",
            "secret",
            "authorization",
            "credential",
        )
    )


def clean_mapping(value: Any, depth: int = 0) -> Any:
    """清理参数与指标：仅允许标量、短列表与两层映射，防止写入隐私内容。"""
    if isinstance(value, Mapping):
        if depth >= 2:
            return sanitize_text(str(value))[:MAX_VALUE_LENGTH]
        cleaned: dict[str, Any] = {}
        for key, item in list(value.items())[:50]:
            safe_key = sanitize_text(str(key))[:64]
            if _is_sensitive_key(str(key)):
                cleaned[safe_key] = "[已脱敏]"
            else:
                cleaned[safe_key] = clean_mapping(item, depth + 1)
        return cleaned
    if isinstance(value, (list, tuple, set, frozenset)):
        if depth >= 2:
            return sanitize_text(str(value))[:MAX_VALUE_LENGTH]
        return [clean_mapping(item, depth + 1) for item in list(value)[:50]]
    return _clean_scalar(value)


def _app_version() -> str:
    """读取应用版本号；失败时返回 unknown。"""
    try:
        from .. import __version__

        return str(__version__)
    except Exception:
        return "unknown"


def _utc_iso(value: datetime | None) -> str:
    """把时间规范化为 UTC ISO 字符串。"""
    if value is None:
        return datetime.now(timezone.utc).isoformat()
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()


class AuditLog:
    """追加式 JSONL 审计日志，每条记录带前向哈希形成可校验链。"""

    def __init__(self, path: Path | str | None = None) -> None:
        """创建日志对象；缺省使用 MathCoach 数据目录下的 optimization/audit.jsonl。"""
        self.path = Path(path) if path is not None else guard.audit_path()
        self._lock = _lock_for(self.path)

    def _prepare_parent(self) -> None:
        """确保日志父目录存在；缺省路径必须位于优化器目录内。"""
        if self.path == guard.audit_path():
            guard.prepare_optimization_file(self.path)
        else:
            self.path.parent.mkdir(parents=True, exist_ok=True)

    def _tail_lines(self, max_bytes: int) -> tuple[list[bytes], bool]:
        """读取日志末尾不超过 max_bytes 的完整行；返回行列表与是否已到文件头。"""
        with self.path.open("rb") as handle:
            handle.seek(0, 2)
            size = handle.tell()
            start = max(0, size - max_bytes)
            if start > 0:
                handle.seek(start - 1)
                aligned = handle.read(1) == b"\n"
            else:
                aligned = True
            handle.seek(start)
            chunk = handle.read()
        lines = [line for line in chunk.splitlines() if line.strip()]
        if start > 0 and not aligned and lines:
            # 块首可能是被截断的半行，丢弃后再使用
            lines = lines[1:]
        return lines, start == 0

    def _tail_meta(self) -> tuple[int, str]:
        """读取最后一条有效记录的序号与哈希；无记录时返回起点。"""
        if not self.path.exists():
            return 0, _GENESIS_HASH
        try:
            lines, at_start = self._tail_lines(_TAIL_CHUNK_BYTES)
            if not lines and not at_start:
                lines = [
                    line
                    for line in self.path.read_bytes().splitlines()
                    if line.strip()
                ]
        except OSError:
            return 0, _GENESIS_HASH
        if not lines:
            return 0, _GENESIS_HASH
        try:
            last = json.loads(lines[-1].decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return 0, _GENESIS_HASH
        if not isinstance(last, dict):
            return 0, _GENESIS_HASH
        try:
            seq = int(last.get("seq", 0))
        except (TypeError, ValueError):
            seq = 0
        entry_hash = last.get("entry_hash", "")
        if not isinstance(entry_hash, str) or len(entry_hash) != 64:
            entry_hash = _GENESIS_HASH
        return max(0, seq), entry_hash

    def append(
        self,
        *,
        run_id: str,
        trigger: str,
        action_id: str,
        phase: str,
        authorized: bool,
        detail: str,
        result: str,
        params: Mapping[str, Any] | None = None,
        metrics: Mapping[str, Any] | None = None,
        error_type: str = "",
        when: datetime | None = None,
    ) -> dict[str, Any]:
        """追加一条记录并返回完整记录（含哈希）。

        记录只保存操作元数据，不保存题目、作答、草稿或密钥；
        ``detail`` 与其他文本字段均经过脱敏和截断。
        """
        self._prepare_parent()
        with self._lock:
            seq, prev_hash = self._tail_meta()
            record: dict[str, Any] = {
                "schema_version": AUDIT_SCHEMA_VERSION,
                "seq": seq + 1,
                "ts": _utc_iso(when),
                "run_id": sanitize_text(str(run_id))[:64],
                "trigger": sanitize_text(str(trigger))[:32],
                "action_id": sanitize_text(str(action_id))[:64],
                "phase": sanitize_text(str(phase))[:32],
                "authorized": bool(authorized),
                "detail": sanitize_text(str(detail))[:MAX_TEXT_LENGTH],
                "params": clean_mapping(params or {}),
                "metrics": clean_mapping(metrics or {}),
                "result": sanitize_text(str(result))[:32],
                "error_type": sanitize_text(str(error_type))[:80],
                "app_version": _app_version(),
                "platform": sys.platform,
                "python_version": platform.python_version(),
                "prev_hash": prev_hash,
            }
            record["entry_hash"] = hashlib.sha256(_canonical(record)).hexdigest()
            line = json.dumps(
                record,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            )
            with self.path.open("a", encoding="utf-8", newline="\n") as handle:
                handle.write(line + "\n")
                handle.flush()
            return record

    def _lines(self) -> list[str]:
        """读取全部非空行。"""
        if not self.path.exists():
            return []
        try:
            text = self.path.read_text(encoding="utf-8")
        except OSError:
            return []
        return [line for line in text.splitlines() if line.strip()]

    def read_all(self) -> list[dict[str, Any]]:
        """返回全部可解析记录；损坏行被跳过，可用 ``verify_chain`` 检查。"""
        records: list[dict[str, Any]] = []
        for line in self._lines():
            try:
                item = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(item, dict):
                records.append(item)
        return records

    def recent(self, limit: int = 20) -> list[dict[str, Any]]:
        """按时间倒序返回最近记录。"""
        if limit <= 0 or not self.path.exists():
            return []
        chunk = _TAIL_CHUNK_BYTES
        while True:
            try:
                lines, at_start = self._tail_lines(chunk)
            except OSError:
                return []
            records: list[dict[str, Any]] = []
            for line in reversed(lines):
                try:
                    item = json.loads(line.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError):
                    continue
                if isinstance(item, dict):
                    records.append(item)
                    if len(records) >= limit:
                        return records
            if at_start:
                return records
            chunk *= 2

    def verify_chain(self) -> tuple[bool, int, str]:
        """校验哈希链；返回 (是否通过, 记录数, 说明)。"""
        lines = self._lines()
        if not lines:
            return True, 0, "日志为空"
        prev_hash = _GENESIS_HASH
        expected_seq = 1
        count = 0
        for lineno, line in enumerate(lines, start=1):
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                return False, count, f"第 {lineno} 行不是合法 JSON"
            if not isinstance(record, dict):
                return False, count, f"第 {lineno} 行不是对象"
            stored = record.get("entry_hash", "")
            payload = {k: v for k, v in record.items() if k != "entry_hash"}
            computed = hashlib.sha256(_canonical(payload)).hexdigest()
            if stored != computed:
                return False, count, f"第 {lineno} 行哈希不匹配"
            if record.get("prev_hash") != prev_hash:
                return False, count, f"第 {lineno} 行哈希链断裂"
            if record.get("seq") != expected_seq:
                return False, count, f"第 {lineno} 行序号不连续"
            prev_hash = stored
            expected_seq += 1
            count += 1
        return True, count, "哈希链校验通过"


def _export_row(record: Mapping[str, Any]) -> dict[str, Any]:
    """把审计记录拍平成导出字段，文本再次脱敏。"""
    row: dict[str, Any] = {}
    for field in EXPORT_FIELDS:
        value = record.get(field, "")
        if field in {"params", "metrics"}:
            row[field] = json.dumps(
                clean_mapping(value or {}),
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            )
        elif field == "authorized":
            row[field] = bool(value)
        elif field in {"seq"}:
            row[field] = value
        else:
            row[field] = sanitize_text(str(value)) if value is not None else ""
    return row


def export_json(records: Iterable[Mapping[str, Any]], now: datetime) -> str:
    """导出审计记录 JSON，含生成时间与 schema 版本。"""
    payload = {
        "generated_at": _utc_iso(now),
        "schema_version": AUDIT_SCHEMA_VERSION,
        "audit": [_export_row(record) for record in records],
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)


def export_csv(records: Iterable[Mapping[str, Any]]) -> str:
    """导出审计记录 CSV。"""
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=EXPORT_FIELDS)
    writer.writeheader()
    for record in records:
        writer.writerow(_export_row(record))
    return buffer.getvalue()
