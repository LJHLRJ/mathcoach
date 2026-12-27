"""学习数据备份与恢复：主库与旁路库的在线快照、校验与回滚。

边界：
- 只打包登记的 SQLite 学习库，不触碰密钥文件、内容资产与仓库文件；
- 备份与恢复目标必须在仓库目录之外，拒绝符号链接与密钥路径；
- 恢复前校验归档、schema 版本与数据库完整性，并先自动备份当前数据。
"""
from __future__ import annotations

import hashlib
import os
import shutil
import sqlite3
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path

from .. import __version__
from ..config import db_path
from ..memory.sqlite_repo import SCHEMA_VERSION
from .archive import (
    BACKUP_FORMAT,
    MANIFEST_NAME,
    BackupError,
    BackupIncompatibleError,
    BackupManifest,
    BackupStoreEntry,
    build_archive,
    encrypt_archive,
    open_archive_bytes,
    read_backup_source,
)

BACKUP_EXTENSION: str = ".mcbak"
_STORE_KEYS = (
    "main",
    "steps",
    "dialog",
    "recall",
    "kc",
    "representation",
    "scratch",
    "study",
)
_SECRET_NAMES = frozenset(
    {
        "secrets.local",
        "secrets.local.bak",
        "analysis-secrets.local",
        "analysis-secrets.local.bak",
    }
)


@dataclass(frozen=True)
class BackupStore:
    """一个参与备份的学习数据库。

    Attributes:
        key: 存储标识。
        path: 数据库文件路径。
    """

    key: str
    path: Path


@dataclass(frozen=True)
class BackupCreateResult:
    """备份生成结果。

    Attributes:
        manifest: 备份清单。
        data: 备份文件字节。
        filename: 建议文件名。
        encrypted: 是否加密。
        path: 写入磁盘后的路径；仅内存生成时为 None。
    """

    manifest: BackupManifest
    data: bytes
    filename: str
    encrypted: bool = False
    path: Path | None = None


@dataclass(frozen=True)
class BackupRestoreResult:
    """备份恢复结果。

    Attributes:
        manifest: 被恢复备份的清单。
        restored: 已恢复的存储标识。
        removed: 因备份中不存在而被移除的存储标识。
        pre_restore_backup: 恢复前自动备份路径；未生成时为 None。
        encrypted: 来源备份是否加密。
    """

    manifest: BackupManifest
    restored: tuple[str, ...]
    removed: tuple[str, ...]
    pre_restore_backup: Path | None = None
    encrypted: bool = False


def _repo_root() -> Path:
    """返回源码仓库根目录。"""
    return Path(__file__).resolve().parents[2]


def _ensure_outside_repo(path: Path) -> None:
    """拒绝写入仓库目录或符号链接目标。"""
    if path.is_symlink():
        raise BackupError("拒绝写入符号链接目标")
    try:
        resolved = path.resolve(strict=False)
        if resolved.is_relative_to(_repo_root().resolve(strict=False)):
            raise BackupError("仓库内禁止写入备份或恢复文件")
    except OSError as exc:
        raise BackupError(f"目标路径无法解析：{type(exc).__name__}") from exc


def _ensure_not_secret_path(path: Path) -> None:
    """拒绝把密钥文件纳入备份或恢复范围。"""
    name = path.name
    home = Path.home() / ".mathcoach"
    resolved = path.resolve(strict=False)
    if name in _SECRET_NAMES or name.endswith(".local"):
        raise BackupError("备份范围不包含密钥文件")
    for secret_name in ("secrets.local", "analysis-secrets.local"):
        if resolved == (home / secret_name).resolve(strict=False):
            raise BackupError("备份范围不包含密钥文件")


def default_backup_dir() -> Path:
    """默认备份目录：主数据库同级的 ``backups`` 目录。"""
    return db_path().parent / "backups"


def backup_stores(
    overrides: Mapping[str, Path | str] | None = None,
    *,
    main_path: Path | str | None = None,
) -> tuple[BackupStore, ...]:
    """返回主库与 7 个旁路库；可按标识覆盖路径（测试用）。"""
    from ..memory.cleanup import auxiliary_stores

    paths: dict[str, Path] = {
        "main": Path(main_path) if main_path is not None else db_path()
    }
    for store in auxiliary_stores():
        paths[store.key] = store.path
    for key, value in (overrides or {}).items():
        if key not in _STORE_KEYS:
            raise KeyError(f"未知的备份库：{key}")
        paths[key] = Path(value)
    return tuple(BackupStore(key, paths[key]) for key in _STORE_KEYS)


def _normalize_now(now: datetime | None) -> datetime:
    """统一为 UTC 时间；无时区输入按 UTC 处理。"""
    value = now or datetime.now(UTC)
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _snapshot_sqlite(source: Path, target: Path) -> None:
    """使用 SQLite 在线备份 API 生成一致快照。"""
    source_connection = sqlite3.connect(
        str(source), timeout=5, isolation_level=None
    )
    try:
        target_connection = sqlite3.connect(str(target), timeout=5)
        try:
            source_connection.backup(target_connection)
        finally:
            target_connection.close()
    finally:
        source_connection.close()


def _quick_check(path: Path) -> str:
    """对数据库做快速完整性检查；正常返回 ``ok``。"""
    connection = sqlite3.connect(str(path), timeout=5)
    try:
        row = connection.execute("PRAGMA quick_check").fetchone()
        return str(row[0]) if row is not None else "unknown"
    except sqlite3.Error as exc:
        return type(exc).__name__
    finally:
        connection.close()


def _schema_version(path: Path, *, main: bool) -> int:
    """读取主库 schema 版本或旁路库 user_version。"""
    connection = sqlite3.connect(str(path), timeout=5)
    try:
        if main:
            row = connection.execute(
                "SELECT version FROM schema_version LIMIT 1"
            ).fetchone()
        else:
            row = connection.execute("PRAGMA user_version").fetchone()
        return int(row[0]) if row is not None else 0
    except (sqlite3.Error, TypeError, ValueError):
        return 0
    finally:
        connection.close()


def _table_names(path: Path) -> tuple[str, ...]:
    """列出快照内的表名，便于清单审计。"""
    connection = sqlite3.connect(str(path), timeout=5)
    try:
        rows = connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
        ).fetchall()
        return tuple(str(row[0]) for row in rows if isinstance(row[0], str))
    except sqlite3.Error:
        return ()
    finally:
        connection.close()


def create_backup_payload(
    *,
    passphrase: str | None = None,
    stores: Sequence[BackupStore] | None = None,
    now: datetime | None = None,
) -> BackupCreateResult:
    """在内存中生成备份归档字节与清单。"""
    when = _normalize_now(now)
    resolved = tuple(stores) if stores is not None else backup_stores()
    keys = [store.key for store in resolved]
    if len(keys) != len(set(keys)) or "main" not in keys:
        raise BackupError("备份存储清单无效")
    resolved_paths = [store.path.resolve(strict=False) for store in resolved]
    existing_paths = [
        path for path in resolved_paths if path.exists()
    ]
    if len(existing_paths) != len(set(existing_paths)):
        raise BackupError("备份存储路径重复")
    entries: list[BackupStoreEntry] = []
    files: dict[str, bytes] = {}
    with tempfile.TemporaryDirectory(prefix="mc_backup_stage_") as temp:
        stage = Path(temp)
        for store in resolved:
            _ensure_not_secret_path(store.path)
            entry_file = f"stores/{store.key}.sqlite3"
            if not store.path.is_file():
                if store.key == "main":
                    raise BackupError(
                        "未找到可备份的学习数据（主数据库不存在）"
                    )
                entries.append(
                    BackupStoreEntry(
                        key=store.key, file=entry_file, exists=False
                    )
                )
                continue
            staged = stage / f"{store.key}.sqlite3"
            try:
                _snapshot_sqlite(store.path, staged)
            except (sqlite3.Error, OSError) as exc:
                raise BackupError(
                    f"数据库备份失败：{store.key}（{type(exc).__name__}）"
                ) from exc
            if _quick_check(staged).lower() != "ok":
                raise BackupError(f"数据库完整性检查失败：{store.key}")
            content = staged.read_bytes()
            schema_version = _schema_version(
                staged, main=store.key == "main"
            )
            if store.key == "main" and schema_version < 1:
                raise BackupError("主数据库缺少 schema 版本，无法生成备份")
            if store.key == "main" and schema_version > SCHEMA_VERSION:
                raise BackupError("当前数据库版本高于应用版本，无法生成兼容备份")
            entries.append(
                BackupStoreEntry(
                    key=store.key,
                    file=entry_file,
                    exists=True,
                    size_bytes=len(content),
                    sha256=hashlib.sha256(content).hexdigest(),
                    schema_version=schema_version,
                    tables=_table_names(staged),
                )
            )
            files[store.key] = content
    main_entry = next(entry for entry in entries if entry.key == "main")
    manifest = BackupManifest(
        format=BACKUP_FORMAT,
        created_at=when.isoformat(),
        app_version=__version__,
        main_schema_version=main_entry.schema_version,
        encrypted=bool(passphrase),
        stores=tuple(entries),
    )
    archive_bytes = build_archive(manifest, files)
    if passphrase:
        archive_bytes = encrypt_archive(archive_bytes, passphrase)
    stamp = when.strftime("%Y%m%d-%H%M%S")
    filename = f"mathcoach-backup-{stamp}{BACKUP_EXTENSION}"
    return BackupCreateResult(
        manifest=manifest,
        data=archive_bytes,
        filename=filename,
        encrypted=bool(passphrase),
    )


def _write_atomic_bytes(target: Path, data: bytes) -> None:
    """同目录临时文件写入后原子替换目标。"""
    try:
        descriptor, temporary = tempfile.mkstemp(
            prefix=f".{target.name}.",
            suffix=".tmp",
            dir=str(target.parent),
        )
    except OSError as exc:
        raise BackupError(f"备份文件写入失败：{type(exc).__name__}") from exc
    temporary_path = Path(temporary)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        if os.name != "nt":
            os.chmod(temporary_path, 0o600)
        os.replace(temporary_path, target)
    except OSError as exc:
        raise BackupError(f"备份文件写入失败：{type(exc).__name__}") from exc
    finally:
        if temporary_path.exists():
            temporary_path.unlink(missing_ok=True)


def _unique_candidate(directory: Path, filename: str) -> Path:
    """在目录内生成不覆盖已有文件的备份路径。"""
    candidate = directory / filename
    if not candidate.exists():
        return candidate
    stem = Path(filename).stem
    counter = 1
    while True:
        candidate = directory / f"{stem}-{counter}{BACKUP_EXTENSION}"
        if not candidate.exists():
            return candidate
        counter += 1


def create_backup(
    destination: Path | str | None = None,
    *,
    passphrase: str | None = None,
    stores: Sequence[BackupStore] | None = None,
    now: datetime | None = None,
    label: str = "",
    directory: Path | str | None = None,
) -> BackupCreateResult:
    """生成备份并写入仓库之外的磁盘路径。"""
    when = _normalize_now(now)
    payload = create_backup_payload(
        passphrase=passphrase, stores=stores, now=when
    )
    if destination is None:
        base = (
            Path(directory)
            if directory is not None
            else default_backup_dir()
        )
        _ensure_outside_repo(base)
        try:
            base.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise BackupError(
                f"备份目录创建失败：{type(exc).__name__}"
            ) from exc
        stamp = when.strftime("%Y%m%d-%H%M%S")
        suffix = f"-{label}" if label else ""
        candidate = _unique_candidate(
            base,
            f"mathcoach-backup-{stamp}{suffix}{BACKUP_EXTENSION}",
        )
    else:
        candidate = Path(destination)
        _ensure_outside_repo(candidate)
        if candidate.exists():
            raise BackupError("备份目标已存在，请更换文件名")
        try:
            candidate.parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise BackupError(
                f"备份目录创建失败：{type(exc).__name__}"
            ) from exc
    _write_atomic_bytes(candidate, payload.data)
    return replace(payload, path=candidate)


def _validate_manifest(manifest: BackupManifest) -> None:
    """校验清单格式、存储标识与 schema 兼容性。"""
    if manifest.format != BACKUP_FORMAT:
        raise BackupIncompatibleError("备份格式版本不兼容")
    keys = [entry.key for entry in manifest.stores]
    if len(keys) != len(set(keys)):
        raise BackupError("备份清单包含重复的存储标识")
    unknown = sorted(set(keys) - set(_STORE_KEYS))
    if unknown:
        raise BackupIncompatibleError("备份包含当前版本不支持的存储")
    missing = sorted(set(_STORE_KEYS) - set(keys))
    if missing:
        raise BackupError("备份清单缺少登记的存储")
    main_entries = [entry for entry in manifest.stores if entry.key == "main"]
    if len(main_entries) != 1 or not main_entries[0].exists:
        raise BackupIncompatibleError("备份缺少主数据库")
    if (
        main_entries[0].schema_version < 1
        or manifest.main_schema_version < 1
    ):
        raise BackupError("备份清单缺少有效的 schema 版本")
    if main_entries[0].schema_version != manifest.main_schema_version:
        raise BackupError("备份清单与主数据库版本不一致")
    if manifest.main_schema_version > SCHEMA_VERSION:
        raise BackupIncompatibleError(
            "备份数据库版本高于当前应用，请升级后再恢复"
        )


def inspect_backup(
    source: Path | str | bytes, *, passphrase: str | None = None
) -> BackupManifest:
    """校验备份并返回清单，不修改任何当前数据。"""
    data = read_backup_source(source)
    manifest, _files, encrypted = open_archive_bytes(
        data, passphrase=passphrase
    )
    _validate_manifest(manifest)
    if encrypted != manifest.encrypted:
        raise BackupError("备份清单加密标记不一致")
    return manifest


def _replace_with_file(source: Path, target: Path) -> None:
    """把暂存文件复制到目标目录后原子替换目标。"""
    descriptor, temporary = tempfile.mkstemp(
        prefix=f".{target.name}.",
        suffix=".restore",
        dir=str(target.parent),
    )
    temporary_path = Path(temporary)
    try:
        with os.fdopen(descriptor, "wb") as out_handle:
            with source.open("rb") as in_handle:
                shutil.copyfileobj(in_handle, out_handle)
            out_handle.flush()
            os.fsync(out_handle.fileno())
        if os.name != "nt":
            os.chmod(temporary_path, 0o600)
        os.replace(temporary_path, target)
    finally:
        if temporary_path.exists():
            temporary_path.unlink(missing_ok=True)


def _remove_sqlite_sidecars(target: Path) -> None:
    """移除目标旧库的 WAL/SHM/日志旁文件，避免污染新库。"""
    for suffix in ("-wal", "-shm", "-journal"):
        side = target.with_name(target.name + suffix)
        side.unlink(missing_ok=True)


def _snapshot_restore_target(target: Path, destination: Path) -> None:
    """复制数据库主文件与 WAL/SHM/日志旁文件，供恢复失败时回滚。"""
    destination.mkdir(parents=True, exist_ok=True)
    shutil.copy2(target, destination / target.name)
    for suffix in ("-wal", "-shm", "-journal"):
        side = target.with_name(target.name + suffix)
        if side.is_file():
            shutil.copy2(side, destination / side.name)


def _rollback_restore(
    modified: Sequence[BackupStore],
    snapshots: dict[str, Path],
    existed: dict[str, bool],
) -> list[str]:
    """按逆序还原被改动过的数据库；返回回滚失败的存储标识。"""
    problems: list[str] = []
    for store in reversed(modified):
        target = store.path
        try:
            _remove_sqlite_sidecars(target)
            snapshot = snapshots.get(store.key)
            if existed.get(store.key) and snapshot is not None:
                _replace_with_file(snapshot / target.name, target)
                for suffix in ("-wal", "-shm", "-journal"):
                    side_snapshot = snapshot / (target.name + suffix)
                    if side_snapshot.is_file():
                        shutil.copy2(
                            side_snapshot,
                            target.with_name(target.name + suffix),
                        )
            elif not existed.get(store.key):
                target.unlink(missing_ok=True)
        except OSError:
            problems.append(store.key)
    return problems


def restore_backup(
    source: Path | str | bytes,
    *,
    passphrase: str | None = None,
    auto_backup: bool = True,
    stores: Sequence[BackupStore] | None = None,
    now: datetime | None = None,
) -> BackupRestoreResult:
    """校验备份后恢复主库与旁路库，默认先自动备份当前数据。

    任一存储替换失败时，会按逆序还原已改动过的数据库并返回错误，
    避免只恢复一部分库造成数据不一致。
    """
    data = read_backup_source(source)
    manifest, files, encrypted = open_archive_bytes(
        data, passphrase=passphrase
    )
    _validate_manifest(manifest)
    if encrypted != manifest.encrypted:
        raise BackupError("备份清单加密标记不一致")
    resolved = tuple(stores) if stores is not None else backup_stores()
    by_key = {store.key: store for store in resolved}
    if len(by_key) != len(resolved):
        raise BackupError("恢复存储清单无效")
    for store in resolved:
        _ensure_not_secret_path(store.path)
        _ensure_outside_repo(store.path)
    with tempfile.TemporaryDirectory(prefix="mc_restore_stage_") as temp:
        stage = Path(temp)
        staged: dict[str, Path] = {}
        for entry in manifest.stores:
            if not entry.exists:
                continue
            target = stage / f"{entry.key}.sqlite3"
            target.write_bytes(files[entry.key])
            if _quick_check(target).lower() != "ok":
                raise BackupError(f"备份数据库完整性检查失败：{entry.key}")
            schema_version = _schema_version(
                target, main=entry.key == "main"
            )
            if entry.key == "main":
                if (
                    schema_version != entry.schema_version
                    or schema_version != manifest.main_schema_version
                ):
                    raise BackupError("备份清单与主数据库版本不一致")
            staged[entry.key] = target
        targets: list[tuple[BackupStoreEntry, BackupStore]] = []
        for entry in manifest.stores:
            store = by_key.get(entry.key)
            if store is None:
                raise BackupIncompatibleError("备份包含当前版本不支持的存储")
            targets.append((entry, store))
        pre_restore_backup: Path | None = None
        if auto_backup:
            main_store = by_key["main"]
            if main_store.path.is_file():
                try:
                    pre_backup = create_backup(
                        passphrase=passphrase if encrypted else None,
                        stores=resolved,
                        now=now,
                        label="pre-restore",
                        directory=main_store.path.parent / "backups",
                    )
                except BackupError as exc:
                    raise BackupError(
                        f"恢复前自动备份失败，已中止恢复：{exc}"
                    ) from exc
                pre_restore_backup = pre_backup.path
        rollback_dir = stage / "rollback"
        snapshots: dict[str, Path] = {}
        existed: dict[str, bool] = {}
        for _entry, store in targets:
            target = store.path
            existed[store.key] = target.is_file()
            if not existed[store.key]:
                continue
            snapshot_dir = rollback_dir / store.key
            try:
                _snapshot_restore_target(target, snapshot_dir)
            except OSError as exc:
                raise BackupError(
                    f"恢复失败：无法备份当前 {store.key} 数据（{type(exc).__name__}）"
                ) from exc
            snapshots[store.key] = snapshot_dir
        restored: list[str] = []
        removed: list[str] = []
        modified: list[BackupStore] = []
        try:
            for entry, store in targets:
                target = store.path
                modified.append(store)
                try:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    _remove_sqlite_sidecars(target)
                except OSError as exc:
                    raise BackupError(
                        f"恢复失败：无法准备 {entry.key}（{type(exc).__name__}）"
                    ) from exc
                if entry.exists:
                    try:
                        _replace_with_file(staged[entry.key], target)
                    except OSError as exc:
                        raise BackupError(
                            f"恢复数据库失败：{entry.key}（{type(exc).__name__}）；"
                            "请关闭占用该文件的窗口后重试"
                        ) from exc
                    restored.append(entry.key)
                else:
                    had_target = target.exists()
                    try:
                        target.unlink(missing_ok=True)
                    except OSError as exc:
                        raise BackupError(
                            f"恢复失败：无法移除 {entry.key}（{type(exc).__name__}）"
                        ) from exc
                    if had_target:
                        removed.append(entry.key)
        except BackupError as exc:
            problems = _rollback_restore(modified, snapshots, existed)
            if problems:
                raise BackupError(
                    f"{exc}；自动回滚未完成（{'、'.join(problems)}），"
                    "请使用恢复前备份"
                ) from exc
            raise BackupError(f"{exc}；已自动回滚到恢复前状态") from exc
    return BackupRestoreResult(
        manifest=manifest,
        restored=tuple(restored),
        removed=tuple(removed),
        pre_restore_backup=pre_restore_backup,
        encrypted=encrypted,
    )


__all__ = [
    "MANIFEST_NAME",
    "BackupCreateResult",
    "BackupError",
    "BackupIncompatibleError",
    "BackupManifest",
    "BackupRestoreResult",
    "BackupStore",
    "BackupStoreEntry",
    "BACKUP_EXTENSION",
    "backup_stores",
    "create_backup",
    "create_backup_payload",
    "default_backup_dir",
    "inspect_backup",
    "restore_backup",
]
