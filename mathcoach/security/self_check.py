"""本应用安全自检：仅检查 MathCoach 自有文件、数据库、备份与密钥文件。

边界：
- 只遍历应用数据目录、备份目录与密钥文件所在目录，不遍历其他应用或系统文件；
- 不包含病毒库或恶意软件判定，只识别权限过宽、符号链接、损坏文件、
  异常可执行扩展名等本应用范围内的风险；
- 扫描报告与开关仅写入本机设置表或会话状态，不上传外部服务器。
"""
from __future__ import annotations

import os
import sqlite3
import stat
import sys
import threading
import time
import uuid
import zipfile
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

import streamlit as st

from ..config import db_path

if TYPE_CHECKING:
    from ..domain.models import Consent

SELF_CHECK_ENABLED_KEY: str = "security_self_check_enabled"
SELF_CHECK_LAST_REPORT_KEY: str = "security_self_check_last_report"
SELF_CHECK_LAST_RUN_KEY: str = "security_self_check_last_run"
SELF_CHECK_SESSION_ENABLED_KEY: str = "_security_self_check_enabled"
SELF_CHECK_SESSION_REPORT_KEY: str = "_security_self_check_report"
SELF_CHECK_SESSION_LAST_RUN_KEY: str = "_security_self_check_last_run"
SELF_CHECK_REPORT_VERSION: int = 1
SELF_CHECK_BACKGROUND_INTERVAL_S: int = 24 * 60 * 60
SELF_CHECK_MAX_FILES: int = 500
SELF_CHECK_MAX_DEPTH: int = 2
SELF_CHECK_MAX_SQLITE_BYTES: int = 64 * 1024 * 1024

RISK_LEVEL_HIGH: str = "high"
RISK_LEVEL_MEDIUM: str = "medium"
RISK_LEVEL_LOW: str = "low"
RISK_LEVELS: tuple[str, ...] = (
    RISK_LEVEL_HIGH,
    RISK_LEVEL_MEDIUM,
    RISK_LEVEL_LOW,
)
RISK_LEVEL_LABELS: dict[str, str] = {
    RISK_LEVEL_HIGH: "高风险",
    RISK_LEVEL_MEDIUM: "中风险",
    RISK_LEVEL_LOW: "低风险",
}
RISK_LEVEL_ORDER: dict[str, int] = {
    RISK_LEVEL_HIGH: 0,
    RISK_LEVEL_MEDIUM: 1,
    RISK_LEVEL_LOW: 2,
}
REFERENCE_SUFFIX: str = "结果仅供参考"
DISCLAIMER_TEXT: str = (
    "免责声明：本软件的风险检测结果仅作参考用途，不构成任何安全判定的最终依据。"
)
LOCAL_STORAGE_NOTICE: str = (
    "所有扫描产生的检测数据与文件信息均仅保存在本机，不会上传至任何外部服务器。"
)
SUSPICIOUS_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".exe",
        ".dll",
        ".bat",
        ".cmd",
        ".com",
        ".msi",
        ".ps1",
        ".vbs",
        ".js",
        ".scr",
        ".sh",
        ".command",
        ".so",
        ".dylib",
        ".apk",
        ".ipa",
        ".dmg",
        ".pkg",
    }
)

_background_lock = threading.Lock()
_background_state_lock = threading.Lock()
_background_state: dict[str, str] = {"value": "idle"}


def _set_background_state(value: str) -> None:
    """记录后台自检线程状态，供界面决定是否读取报告。"""
    with _background_state_lock:
        _background_state["value"] = value


def background_self_check_state() -> str:
    """返回后台自检线程状态。

    Returns:
        ``idle``（未启动）、``running``（运行中）、``completed``（已写入报告）、
        ``skipped``（启动后因开关关闭或未到期跳过）或 ``failed``（异常结束）。
    """
    with _background_state_lock:
        return _background_state["value"]


@dataclass(frozen=True)
class RiskItem:
    """一条本应用风险项。

    Attributes:
        code: 风险代码，便于测试与统计。
        level: 风险等级：high / medium / low。
        title: 风险标题。
        detail: 可读说明。
        path: 关联文件或目录路径；无路径时为空串。
        suggestion: 处理建议。
    """

    code: str
    level: str
    title: str
    detail: str
    path: str = ""
    suggestion: str = ""

    def to_dict(self) -> dict[str, str]:
        """转为可 JSON 序列化的字典。"""
        return {
            "code": self.code,
            "level": self.level,
            "title": self.title,
            "detail": self.detail,
            "path": self.path,
            "suggestion": self.suggestion,
        }

    @classmethod
    def from_dict(cls, data: object) -> RiskItem | None:
        """从字典恢复风险项；字段非法时返回 None。"""
        if not isinstance(data, Mapping):
            return None
        code = str(data.get("code", "")).strip()
        level = str(data.get("level", "")).strip()
        title = str(data.get("title", "")).strip()
        if not code or not title or level not in RISK_LEVELS:
            return None
        return cls(
            code=code,
            level=level,
            title=title,
            detail=str(data.get("detail", "")),
            path=str(data.get("path", "")),
            suggestion=str(data.get("suggestion", "")),
        )


@dataclass(frozen=True)
class SelfCheckTargets:
    """自检目标范围，只包含应用自有目录与文件。

    Attributes:
        scan_dirs: 允许遍历的目录清单。
        database_files: 需要做完整性校验的 SQLite 文件。
        backup_dir: 备份文件所在目录。
        secret_files: 本地凭据文件。
    """

    scan_dirs: tuple[Path, ...]
    database_files: tuple[Path, ...]
    backup_dir: Path | None = None
    secret_files: tuple[Path, ...] = ()


@dataclass(frozen=True)
class ScanReport:
    """一次本应用安全自检报告。

    Attributes:
        report_id: 报告唯一 ID。
        checked_files: 实际检查的文件总数。
        risk_items: 风险项列表。
        scanned_roots: 本次检查的目录根清单。
        started_at: 开始时间。
        finished_at: 结束时间。
        duration_ms: 耗时毫秒数。
        platform: 运行平台标识。
        trigger: 触发方式：manual / background。
        disclaimer: 固定免责声明。
        local_only: 数据是否仅保存在本地。
        version: 报告格式版本。
    """

    report_id: str
    checked_files: int
    risk_items: tuple[RiskItem, ...]
    scanned_roots: tuple[str, ...]
    started_at: str
    finished_at: str
    duration_ms: int
    platform: str
    trigger: str = "manual"
    disclaimer: str = DISCLAIMER_TEXT
    local_only: bool = True
    version: int = SELF_CHECK_REPORT_VERSION

    @property
    def risk_count(self) -> int:
        """风险项总数。"""
        return len(self.risk_items)

    @property
    def risk_counts(self) -> dict[str, int]:
        """按风险等级统计数量，未出现的等级计 0。"""
        counts = {level: 0 for level in RISK_LEVELS}
        for item in self.risk_items:
            if item.level in counts:
                counts[item.level] += 1
        return counts

    def to_dict(self) -> dict[str, Any]:
        """转为可写入本地设置表的字典。"""
        return {
            "version": self.version,
            "report_id": self.report_id,
            "checked_files": self.checked_files,
            "risk_items": [item.to_dict() for item in self.risk_items],
            "scanned_roots": list(self.scanned_roots),
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "duration_ms": self.duration_ms,
            "platform": self.platform,
            "trigger": self.trigger,
            "disclaimer": self.disclaimer,
            "local_only": self.local_only,
        }

    @classmethod
    def from_dict(cls, data: object) -> ScanReport | None:
        """从存储字典恢复报告；版本不符或字段损坏时返回 None。"""
        if not isinstance(data, Mapping):
            return None
        report_id = str(data.get("report_id", "")).strip()
        if not report_id:
            return None
        try:
            version = int(data.get("version", 0) or 0)
            checked_files = int(data.get("checked_files", 0))
            duration_ms = int(data.get("duration_ms", 0))
        except (TypeError, ValueError):
            return None
        if version != SELF_CHECK_REPORT_VERSION:
            return None
        if checked_files < 0 or duration_ms < 0:
            return None
        raw_items = data.get("risk_items", [])
        items: list[RiskItem] = []
        if isinstance(raw_items, list):
            for raw in raw_items:
                item = RiskItem.from_dict(raw)
                if item is not None:
                    items.append(item)
        raw_roots = data.get("scanned_roots", [])
        roots = (
            tuple(str(item) for item in raw_roots)
            if isinstance(raw_roots, list)
            else ()
        )
        trigger = str(data.get("trigger", "manual"))
        if trigger not in ("manual", "background"):
            trigger = "manual"
        return cls(
            report_id=report_id,
            checked_files=checked_files,
            risk_items=tuple(items),
            scanned_roots=roots,
            started_at=str(data.get("started_at", "")),
            finished_at=str(data.get("finished_at", "")),
            duration_ms=duration_ms,
            platform=str(data.get("platform", "")),
            trigger=trigger,
            disclaimer=str(data.get("disclaimer", DISCLAIMER_TEXT))
            or DISCLAIMER_TEXT,
            local_only=bool(data.get("local_only", True)),
        )


def notification_body(report: ScanReport) -> str:
    """生成扫描完成通知正文，末尾固定为“结果仅供参考”。"""
    counts = report.risk_counts
    return (
        f"本应用安全自检完成：本次共检查 {report.checked_files} 个文件，"
        f"识别到 {report.risk_count} 个风险项"
        f"（高风险 {counts[RISK_LEVEL_HIGH]} 项、"
        f"中风险 {counts[RISK_LEVEL_MEDIUM]} 项、"
        f"低风险 {counts[RISK_LEVEL_LOW]} 项）。\n"
        f"{LOCAL_STORAGE_NOTICE}\n"
        f"{REFERENCE_SUFFIX}"
    )


def _is_guest(consent: Consent) -> bool:
    """记忆与错题本都关闭时视为游客。"""
    return not (consent.memory or consent.mistake_book)


def default_targets() -> SelfCheckTargets:
    """构建默认自检范围：主库、旁路库、备份目录与本地密钥文件。"""
    from ..analytics.credentials import analysis_secrets_path
    from ..backup.service import default_backup_dir
    from ..memory.cleanup import auxiliary_stores
    from ..memory.settings_repo import secrets_path

    main_db = db_path()
    backup_dir = default_backup_dir()
    secret_files = (secrets_path(), analysis_secrets_path())
    directories: list[Path] = []
    for candidate in (
        main_db.parent,
        backup_dir,
        *(item.parent for item in secret_files),
    ):
        if candidate not in directories:
            directories.append(candidate)
    database_files: list[Path] = [main_db]
    for store in auxiliary_stores():
        if store.path not in database_files:
            database_files.append(store.path)
    return SelfCheckTargets(
        scan_dirs=tuple(directories),
        database_files=tuple(database_files),
        backup_dir=backup_dir,
        secret_files=secret_files,
    )


def _path_key(path: Path) -> str:
    """返回用于去重的稳定路径键。"""
    return os.path.normcase(os.path.abspath(str(path)))


def _is_symlink(path: Path) -> bool:
    """判断路径是否为符号链接；异常时按非链接处理。"""
    try:
        return path.is_symlink()
    except OSError:
        return False


def _iter_files(
    root: Path, *, max_files: int, max_depth: int
) -> list[Path]:
    """不跟随符号链接遍历目录，返回深度受限的文件路径列表。"""
    if max_files <= 0 or not root.exists() or _is_symlink(root):
        return []
    results: list[Path] = []
    queue: list[tuple[Path, int]] = [(root, 0)]
    while queue and len(results) < max_files:
        directory, depth = queue.pop(0)
        try:
            with os.scandir(directory) as iterator:
                entries = []
                for entry in iterator:
                    try:
                        entries.append(
                            (
                                entry.name,
                                Path(entry.path),
                                entry.is_symlink(),
                                entry.is_dir(follow_symlinks=False),
                                entry.is_file(follow_symlinks=False),
                            )
                        )
                    except OSError:
                        continue
        except OSError:
            continue
        entries.sort(key=lambda item: item[0])
        for _name, path, is_link, is_dir, is_file in entries:
            if len(results) >= max_files:
                break
            if is_link or is_file:
                results.append(path)
            elif is_dir and depth < max_depth:
                queue.append((path, depth + 1))
    return results


def _append_risk(
    risks: list[RiskItem],
    seen: set[tuple[str, str, str]],
    item: RiskItem,
) -> None:
    """去重后追加风险项。"""
    key = (item.code, item.path, item.level)
    if key in seen:
        return
    seen.add(key)
    risks.append(item)


def _check_sqlite(
    path: Path, risks: list[RiskItem], seen: set[tuple[str, str, str]]
) -> None:
    """只读打开 SQLite 文件并执行完整性校验。"""
    try:
        size = path.stat().st_size
    except OSError:
        return
    if size > SELF_CHECK_MAX_SQLITE_BYTES:
        _append_risk(
            risks,
            seen,
            RiskItem(
                code="database_too_large",
                level=RISK_LEVEL_LOW,
                title="数据库超过自检上限",
                detail=f"{path.name} 体积较大，未执行完整 quick_check。",
                path=str(path),
                suggestion="可稍后手动执行备份并校验数据库完整性。",
            ),
        )
        return
    try:
        uri = f"{path.resolve().as_uri()}?mode=ro"
    except (OSError, ValueError):
        uri = f"file:{path.as_posix()}?mode=ro"
    try:
        connection = sqlite3.connect(uri, uri=True, timeout=1)
    except sqlite3.Error as exc:
        _append_risk(
            risks,
            seen,
            RiskItem(
                code="database_unreadable",
                level=RISK_LEVEL_LOW,
                title="数据库暂时无法打开",
                detail=f"{path.name} 无法以只读方式打开（{type(exc).__name__}）。",
                path=str(path),
                suggestion="关闭占用该数据库的窗口后重新自检。",
            ),
        )
        return
    try:
        row = connection.execute("PRAGMA quick_check").fetchone()
    except sqlite3.DatabaseError as exc:
        message = str(exc).lower()
        corrupt = any(
            token in message
            for token in ("not a database", "malformed", "corrupt", "encrypted")
        )
        _append_risk(
            risks,
            seen,
            RiskItem(
                code="database_corrupt" if corrupt else "database_locked",
                level=RISK_LEVEL_HIGH if corrupt else RISK_LEVEL_LOW,
                title=(
                    "数据库文件损坏或格式异常"
                    if corrupt
                    else "数据库暂时无法完成完整性校验"
                ),
                detail=(
                    f"{path.name} 校验失败：{type(exc).__name__}。"
                    if corrupt
                    else f"{path.name} 可能正被占用（{type(exc).__name__}）。"
                ),
                path=str(path),
                suggestion=(
                    "从本机备份恢复数据，并保留当前数据库副本排查。"
                    if corrupt
                    else "稍后重新自检；必要时先执行备份。"
                ),
            ),
        )
    except sqlite3.Error as exc:
        _append_risk(
            risks,
            seen,
            RiskItem(
                code="database_locked",
                level=RISK_LEVEL_LOW,
                title="数据库暂时无法完成完整性校验",
                detail=f"{path.name} 校验中断：{type(exc).__name__}。",
                path=str(path),
                suggestion="稍后重新自检。",
            ),
        )
    else:
        if row is None or str(row[0]).lower() != "ok":
            _append_risk(
                risks,
                seen,
                RiskItem(
                    code="database_corrupt",
                    level=RISK_LEVEL_HIGH,
                    title="数据库完整性校验未通过",
                    detail=f"{path.name} 返回异常校验结果。",
                    path=str(path),
                    suggestion="从本机备份恢复数据，并检查磁盘健康状态。",
                ),
            )
    finally:
        connection.close()


def _check_backup(
    path: Path, risks: list[RiskItem], seen: set[tuple[str, str, str]]
) -> None:
    """检查 .mcbak 备份文件是否为空、缺失清单或损坏。"""
    from ..backup.archive import ENCRYPTED_MAGIC, MANIFEST_NAME

    try:
        size = path.stat().st_size
    except OSError:
        return
    if size == 0:
        _append_risk(
            risks,
            seen,
            RiskItem(
                code="backup_corrupt",
                level=RISK_LEVEL_MEDIUM,
                title="备份文件为空",
                detail=f"{path.name} 长度为 0，无法用于恢复。",
                path=str(path),
                suggestion="删除损坏备份并重新生成本机备份。",
            ),
        )
        return
    try:
        with path.open("rb") as handle:
            head = handle.read(len(ENCRYPTED_MAGIC))
    except OSError:
        return
    if head == ENCRYPTED_MAGIC:
        if size <= len(ENCRYPTED_MAGIC) + 32:
            _append_risk(
                risks,
                seen,
                RiskItem(
                    code="backup_corrupt",
                    level=RISK_LEVEL_MEDIUM,
                    title="加密备份文件不完整",
                    detail=f"{path.name} 仅有加密头，缺少必要密文。",
                    path=str(path),
                    suggestion="删除损坏备份并重新生成加密备份。",
                ),
            )
        return
    if not zipfile.is_zipfile(path):
        _append_risk(
            risks,
            seen,
            RiskItem(
                code="backup_corrupt",
                level=RISK_LEVEL_MEDIUM,
                title="备份文件损坏或格式异常",
                detail=f"{path.name} 不是可读取的备份归档。",
                path=str(path),
                suggestion="删除损坏备份并重新生成本机备份。",
            ),
        )
        return
    try:
        with zipfile.ZipFile(path) as archive:
            if MANIFEST_NAME not in archive.namelist():
                _append_risk(
                    risks,
                    seen,
                    RiskItem(
                        code="backup_manifest_missing",
                        level=RISK_LEVEL_MEDIUM,
                        title="备份文件缺少清单",
                        detail=f"{path.name} 缺少 {MANIFEST_NAME}。",
                        path=str(path),
                        suggestion="该备份可能不完整，建议重新生成。",
                    ),
                )
    except (OSError, zipfile.BadZipFile):
        _append_risk(
            risks,
            seen,
            RiskItem(
                code="backup_corrupt",
                level=RISK_LEVEL_MEDIUM,
                title="备份文件损坏或无法读取",
                detail=f"{path.name} 读取失败。",
                path=str(path),
                suggestion="删除损坏备份并重新生成本机备份。",
            ),
        )


def _check_posix_permissions(
    path: Path,
    *,
    sensitive: bool,
    secret: bool,
    risks: list[RiskItem],
    seen: set[tuple[str, str, str]],
) -> None:
    """在 POSIX 平台检查敏感文件权限位；Windows 跳过。"""
    if os.name == "nt":
        return
    try:
        mode = stat.S_IMODE(path.lstat().st_mode)
    except OSError:
        return
    if not mode & 0o077:
        return
    code = "secret_permission" if secret else "file_permission"
    level = (
        RISK_LEVEL_HIGH
        if secret
        else (RISK_LEVEL_MEDIUM if sensitive else RISK_LEVEL_LOW)
    )
    title = "密钥文件权限较宽" if secret else "本地数据文件权限较宽"
    _append_risk(
        risks,
        seen,
        RiskItem(
            code=code,
            level=level,
            title=title,
            detail=(
                f"{path.name} 权限为 {oct(mode)}，其他本地账户可能读取或修改。"
            ),
            path=str(path),
            suggestion=(
                "在 POSIX 系统将密钥文件收紧为 0600，数据文件收紧为 0600。"
                if secret
                else "在 POSIX 系统将应用数据目录与文件收紧为仅当前账户可访问。"
            ),
        ),
    )


def scan_targets(
    targets: SelfCheckTargets,
    *,
    now: datetime | None = None,
    trigger: str = "manual",
) -> ScanReport:
    """执行一次有范围限制的本应用安全自检。"""
    started = now or datetime.now(timezone.utc)
    if started.tzinfo is None:
        started = started.replace(tzinfo=timezone.utc)
    started_clock = time.perf_counter()
    checked: dict[str, Path] = {}
    db_keys = {_path_key(path) for path in targets.database_files}
    secret_keys = {_path_key(path) for path in targets.secret_files}
    backup_keys: set[str] = set()

    def add_candidate(
        path: Path, *, backup: bool = False, known_exists: bool = False
    ) -> None:
        """登记一个待检查路径；按路径去重、限制总数并可选标记备份文件。"""
        key = _path_key(path)
        if key in checked:
            if backup:
                backup_keys.add(key)
            return
        if len(checked) >= SELF_CHECK_MAX_FILES:
            return
        if not known_exists:
            try:
                exists = path.exists() or path.is_symlink()
            except OSError:
                return
            if not exists:
                return
        checked[key] = path
        if backup:
            backup_keys.add(key)

    for secret in targets.secret_files:
        add_candidate(secret)
    for database in targets.database_files:
        add_candidate(database)
    if targets.backup_dir is not None:
        for item in _iter_files(
            targets.backup_dir,
            max_files=SELF_CHECK_MAX_FILES,
            max_depth=1,
        ):
            add_candidate(
                item,
                backup=item.suffix.lower() == ".mcbak",
                known_exists=True,
            )
    for root in targets.scan_dirs:
        for item in _iter_files(
            root,
            max_files=SELF_CHECK_MAX_FILES - len(checked),
            max_depth=SELF_CHECK_MAX_DEPTH,
        ):
            add_candidate(item, known_exists=True)

    risks: list[RiskItem] = []
    seen: set[tuple[str, str, str]] = set()
    for key in sorted(checked):
        path = checked[key]
        is_secret = key in secret_keys
        is_database = key in db_keys
        is_backup = key in backup_keys
        if _is_symlink(path):
            _append_risk(
                risks,
                seen,
                RiskItem(
                    code="symlink",
                    level=(
                        RISK_LEVEL_HIGH if is_secret else RISK_LEVEL_MEDIUM
                    ),
                    title="发现指向应用范围外的符号链接",
                    detail=(
                        f"{path.name} 为符号链接，可能绕过预期的本地读写范围。"
                    ),
                    path=str(path),
                    suggestion="确认链接来源；如非有意设置，请移除符号链接。",
                ),
            )
            continue
        try:
            if not path.is_file():
                continue
        except OSError:
            continue
        suffix = path.suffix.lower()
        if suffix in SUSPICIOUS_EXTENSIONS:
            _append_risk(
                risks,
                seen,
                RiskItem(
                    code="suspicious_executable",
                    level=RISK_LEVEL_MEDIUM,
                    title="应用数据范围内出现可执行或脚本文件",
                    detail=(
                        f"{path.name} 具有扩展名 {suffix}，不在应用数据预期类型内。"
                    ),
                    path=str(path),
                    suggestion="确认文件来源；如非必要，请移出应用数据目录。",
                ),
            )
        if is_database:
            _check_sqlite(path, risks, seen)
        if is_backup and suffix == ".mcbak":
            _check_backup(path, risks, seen)
        if is_secret or is_database or is_backup:
            _check_posix_permissions(
                path,
                sensitive=True,
                secret=is_secret,
                risks=risks,
                seen=seen,
            )
        elif suffix in SUSPICIOUS_EXTENSIONS:
            _check_posix_permissions(
                path,
                sensitive=False,
                secret=False,
                risks=risks,
                seen=seen,
            )

    roots: list[str] = []
    for directory in (
        *targets.scan_dirs,
        targets.backup_dir,
    ):
        if directory is not None and str(directory) not in roots:
            roots.append(str(directory))
    risks.sort(
        key=lambda item: (
            RISK_LEVEL_ORDER.get(item.level, 9),
            item.code,
            item.path,
            item.title,
        )
    )
    duration_ms = max(0, int((time.perf_counter() - started_clock) * 1000))
    finished = started + timedelta(milliseconds=duration_ms)
    return ScanReport(
        report_id=uuid.uuid4().hex,
        checked_files=len(checked),
        risk_items=tuple(risks),
        scanned_roots=tuple(roots),
        started_at=started.isoformat(),
        finished_at=finished.isoformat(),
        duration_ms=duration_ms,
        platform=sys.platform,
        trigger=trigger if trigger in ("manual", "background") else "manual",
    )


def run_self_check(
    *,
    targets: SelfCheckTargets | None = None,
    now: datetime | None = None,
    trigger: str = "manual",
) -> ScanReport:
    """按默认或显式范围执行自检并返回报告。"""
    return scan_targets(
        targets if targets is not None else default_targets(),
        now=now,
        trigger=trigger,
    )


def _read_settings(consent: Consent, path: Path | None) -> dict[str, Any]:
    """读取持久设置或游客会话映射；失败时返回空映射。"""
    if _is_guest(consent):
        return {
            SELF_CHECK_ENABLED_KEY: st.session_state.get(
                SELF_CHECK_SESSION_ENABLED_KEY, False
            ),
            SELF_CHECK_LAST_REPORT_KEY: st.session_state.get(
                SELF_CHECK_SESSION_REPORT_KEY
            ),
            SELF_CHECK_LAST_RUN_KEY: st.session_state.get(
                SELF_CHECK_SESSION_LAST_RUN_KEY
            ),
        }
    from ..memory.settings_repo import SQLiteSettingsStore

    try:
        store = SQLiteSettingsStore(path or db_path())
        try:
            return store.get_all()
        finally:
            store.close()
    except (OSError, sqlite3.Error):
        return {}


def load_self_check_enabled(
    consent: Consent, path: Path | None = None
) -> bool:
    """读取后台自检开关；默认关闭，损坏值按关闭处理。"""
    values = _read_settings(consent, path)
    return values.get(SELF_CHECK_ENABLED_KEY) is True


def save_self_check_enabled(
    consent: Consent, enabled: bool, path: Path | None = None
) -> bool:
    """保存后台自检开关；游客仅写会话，持久模式写设置表。"""
    value = bool(enabled)
    if _is_guest(consent):
        st.session_state[SELF_CHECK_SESSION_ENABLED_KEY] = value
        return True
    from ..memory.settings_repo import SQLiteSettingsStore

    try:
        store = SQLiteSettingsStore(path or db_path())
        try:
            store.set_many({SELF_CHECK_ENABLED_KEY: value})
        finally:
            store.close()
    except (OSError, sqlite3.Error):
        return False
    return True


def load_last_report(
    consent: Consent, path: Path | None = None
) -> ScanReport | None:
    """读取最近一次自检报告；缺失或损坏时返回 None。"""
    values = _read_settings(consent, path)
    return ScanReport.from_dict(values.get(SELF_CHECK_LAST_REPORT_KEY))


def _last_run_text(
    consent: Consent, path: Path | None = None
) -> str:
    """读取最近一次自检完成时间文本。"""
    values = _read_settings(consent, path)
    value = values.get(SELF_CHECK_LAST_RUN_KEY)
    return value if isinstance(value, str) else ""


def _save_report_and_run(
    consent: Consent,
    report: ScanReport,
    path: Path | None,
) -> bool:
    """同时保存最近报告与最近运行时间；失败返回 False。"""
    payload = {
        SELF_CHECK_LAST_REPORT_KEY: report.to_dict(),
        SELF_CHECK_LAST_RUN_KEY: report.finished_at,
    }
    if _is_guest(consent):
        st.session_state[SELF_CHECK_SESSION_REPORT_KEY] = report.to_dict()
        st.session_state[SELF_CHECK_SESSION_LAST_RUN_KEY] = (
            report.finished_at
        )
        return True
    from ..memory.settings_repo import SQLiteSettingsStore

    try:
        store = SQLiteSettingsStore(path or db_path())
        try:
            store.set_many(payload)
        finally:
            store.close()
    except (OSError, sqlite3.Error):
        return False
    return True


def save_last_report(
    consent: Consent,
    report: ScanReport,
    path: Path | None = None,
) -> bool:
    """保存最近一次自检报告到本机。"""
    return _save_report_and_run(consent, report, path)


def record_manual_self_check(
    consent: Consent,
    *,
    path: Path | None = None,
    targets: SelfCheckTargets | None = None,
    now: datetime | None = None,
) -> ScanReport:
    """执行手动自检并保存本地报告与最近运行时间。"""
    report = run_self_check(
        targets=targets,
        now=now,
        trigger="manual",
    )
    _save_report_and_run(consent, report, path)
    return report


def _parse_moment(value: object) -> datetime | None:
    """解析 ISO 时间文本；非法或无时区值返回 None。"""
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        moment = datetime.fromisoformat(value.strip())
    except ValueError:
        return None
    if moment.tzinfo is None:
        return None
    return moment.astimezone(timezone.utc)


def background_scan_due(
    last_run: object,
    *,
    now: datetime | None = None,
    interval_s: int = SELF_CHECK_BACKGROUND_INTERVAL_S,
) -> bool:
    """判断后台自检是否到期；无记录或记录非法时视为到期。"""
    moment = now or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    previous = _parse_moment(last_run)
    if previous is None:
        return True
    return moment - previous >= timedelta(seconds=max(0, int(interval_s)))


def run_background_self_check_if_due(
    consent: Consent,
    path: Path | None = None,
    *,
    targets: SelfCheckTargets | None = None,
    now: datetime | None = None,
    interval_s: int = SELF_CHECK_BACKGROUND_INTERVAL_S,
) -> ScanReport | None:
    """开关开启且到期时执行一次后台自检；关闭或未到期返回 None。"""
    if _is_guest(consent):
        return None
    if not _background_lock.acquire(blocking=False):
        return None
    try:
        if not load_self_check_enabled(consent, path):
            return None
        last_run = _last_run_text(consent, path)
        if not background_scan_due(
            last_run, now=now, interval_s=interval_s
        ):
            return None
        report = run_self_check(
            targets=targets,
            now=now,
            trigger="background",
        )
        if not load_self_check_enabled(consent, path):
            return None
        _save_report_and_run(consent, report, path)
        return report
    finally:
        _background_lock.release()


def maybe_start_background_self_check(
    consent: Consent,
    path: Path | None = None,
    *,
    targets: SelfCheckTargets | None = None,
    now: datetime | None = None,
    interval_s: int = SELF_CHECK_BACKGROUND_INTERVAL_S,
) -> bool:
    """在开关开启且到期时启动低优先级守护线程；返回是否已启动。"""
    if _is_guest(consent):
        return False
    if not load_self_check_enabled(consent, path):
        return False
    if not background_scan_due(
        _last_run_text(consent, path), now=now, interval_s=interval_s
    ):
        return False

    def _worker() -> None:
        """后台线程入口：记录结束状态，异常静默处理不阻断主流程。"""
        try:
            report = run_background_self_check_if_due(
                consent,
                path,
                targets=targets,
                now=now,
                interval_s=interval_s,
            )
        except Exception:
            _set_background_state("failed")
            return
        _set_background_state("completed" if report is not None else "skipped")

    _set_background_state("running")
    thread = threading.Thread(
        target=_worker,
        name="mathcoach-self-check",
        daemon=True,
    )
    thread.start()
    return True


def risk_level_label(level: str) -> str:
    """返回风险等级中文标签；未知值回退原值。"""
    return RISK_LEVEL_LABELS.get(level, level)


def format_finished_for_display(value: str) -> str:
    """把 ISO 完成时间转为本地可读格式；失败返回原文。"""
    try:
        moment = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return value
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone().strftime("%Y-%m-%d %H:%M:%S")
