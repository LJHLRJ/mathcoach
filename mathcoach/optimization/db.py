"""自库维护动作：仅操作登记的 MathCoach SQLite，先备份再检查与压缩。"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from . import guard
from .models import ActionResult, OptimizationSettings
from .strategy import current_utc, should_checkpoint_wal, should_vacuum


@dataclass(frozen=True)
class DbStats:
    """单个 SQLite 存储的轻量统计。"""

    name: str
    exists: bool
    size_bytes: int = 0
    wal_bytes: int = 0
    free_bytes: int = 0
    integrity_ok: bool = True
    error: str = ""

    @property
    def total_bytes(self) -> int:
        """主文件与 WAL 合计字节数。"""
        return self.size_bytes + self.wal_bytes


def _open(path: Path) -> sqlite3.Connection:
    """打开已存在的 SQLite 连接；只用于统计与维护。"""
    return sqlite3.connect(str(path), timeout=5, isolation_level=None)


def collect_stats(
    store: guard.ManagedStore, *, integrity: bool = True
) -> DbStats:
    """采集存储大小、WAL、空闲页与可选完整性检查结果。

    异常只记录错误类型，不抛出，供预览与维护容错使用。
    """
    path = Path(store.path)
    if not path.exists():
        return DbStats(store.name, exists=False)
    try:
        size_bytes = path.stat().st_size
    except OSError as exc:
        return DbStats(store.name, exists=True, error=type(exc).__name__)
    wal = path.with_name(path.name + "-wal")
    try:
        wal_bytes = wal.stat().st_size if wal.exists() else 0
    except OSError:
        wal_bytes = 0
    free_bytes = 0
    integrity_ok = True
    error = ""
    try:
        connection = _open(path)
        try:
            page_size = int(
                connection.execute("PRAGMA page_size").fetchone()[0]
            )
            free_pages = int(
                connection.execute("PRAGMA freelist_count").fetchone()[0]
            )
            free_bytes = max(0, page_size * free_pages)
            if integrity:
                row = connection.execute("PRAGMA integrity_check").fetchone()
                integrity_ok = bool(row and str(row[0]).lower() == "ok")
        finally:
            connection.close()
    except (sqlite3.Error, TypeError, ValueError) as exc:
        integrity_ok = False
        error = type(exc).__name__
    return DbStats(
        name=store.name,
        exists=True,
        size_bytes=size_bytes,
        wal_bytes=wal_bytes,
        free_bytes=free_bytes,
        integrity_ok=integrity_ok,
        error=error,
    )


def _sha256(path: Path) -> str:
    """流式计算文件 SHA-256。"""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def backup_stores(
    stores: list[guard.ManagedStore],
    run_id: str,
    now: datetime,
) -> tuple[dict[str, Any], tuple[str, ...]]:
    """在修改前把已有存储备份到 optimization/backups/<run_id>/。

    使用 SQLite 在线备份 API，包含 WAL 中尚未落盘的数据。
    返回备份清单与备份失败的存储名；失败项不会被后续修改。
    """
    backup_dir = guard.prepare_backup_dir(run_id)
    files: list[dict[str, Any]] = []
    failures: list[str] = []
    for store in stores:
        source = Path(store.path)
        target = guard.validate_under(
            backup_dir / f"{store.name}.sqlite3", guard.optimization_dir()
        )
        try:
            src = _open(source)
            try:
                dst = sqlite3.connect(str(target), timeout=5)
                try:
                    src.backup(dst)
                finally:
                    dst.close()
            finally:
                src.close()
            files.append(
                {
                    "name": store.name,
                    "file": target.name,
                    "size_bytes": target.stat().st_size,
                    "sha256": _sha256(target),
                }
            )
        except (sqlite3.Error, OSError) as exc:
            failures.append(store.name)
            files.append(
                {
                    "name": store.name,
                    "file": "",
                    "size_bytes": 0,
                    "error": type(exc).__name__,
                }
            )
    manifest = {
        "run_id": run_id,
        "created_at": current_utc(now).isoformat(),
        "stores": files,
    }
    try:
        manifest_path = guard.validate_under(
            backup_dir / "manifest.json", guard.optimization_dir()
        )
        manifest_path.write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    except (OSError, ValueError):
        failures.append("manifest")
    return manifest, tuple(failures)


@dataclass(frozen=True)
class StoreOutcome:
    """单个存储的维护结果（仅用于内部汇总）。"""

    name: str
    before_bytes: int
    after_bytes: int
    freed_bytes: int
    vacuumed: bool
    checkpointed: bool
    ok: bool
    error: str = ""


def run(
    settings: OptimizationSettings,
    *,
    run_id: str,
    trigger: str,
    force: bool = False,
    now: datetime | None = None,
) -> ActionResult:
    """执行自库维护：登记校验 → 备份 → 完整性检查 → checkpoint → VACUUM。"""
    when = current_utc(now)
    stores = guard.managed_sqlite_paths()
    existing = [store for store in stores if Path(store.path).exists()]
    if not existing:
        return ActionResult(
            action_id="db_maintenance",
            status="noop",
            detail="未找到 MathCoach 数据文件，跳过自库维护",
        )
    try:
        for store in existing:
            guard.ensure_managed_store(store.name, store.path)
    except guard.PathGuardError as exc:
        return ActionResult(
            action_id="db_maintenance",
            status="failed",
            detail=f"路径守卫拒绝执行：{exc}",
            error_type=type(exc).__name__,
        )

    try:
        manifest, backup_failures = backup_stores(existing, run_id, when)
    except (OSError, guard.PathGuardError, sqlite3.Error) as exc:
        return ActionResult(
            action_id="db_maintenance",
            status="failed",
            detail="修改前备份失败，已中止维护以保护数据",
            error_type=type(exc).__name__,
        )
    backed_up = {
        item["name"] for item in manifest.get("stores", []) if item.get("file")
    }

    outcomes: list[StoreOutcome] = []
    failures: list[str] = []
    for store in existing:
        path = Path(store.path)
        before = collect_stats(store, integrity=True)
        if store.name not in backed_up:
            failures.append(f"{store.name} 备份失败，未修改")
            outcomes.append(
                StoreOutcome(
                    store.name,
                    before.total_bytes,
                    before.total_bytes,
                    0,
                    False,
                    False,
                    False,
                    "backup_failed",
                )
            )
            continue
        if before.error or not before.integrity_ok:
            failures.append(f"{store.name} 完整性检查未通过，未修改")
            outcomes.append(
                StoreOutcome(
                    store.name,
                    before.total_bytes,
                    before.total_bytes,
                    0,
                    False,
                    False,
                    False,
                    before.error or "integrity_failed",
                )
            )
            continue
        checkpointed = False
        vacuumed = False
        error = ""
        try:
            connection = _open(path)
            try:
                if should_checkpoint_wal(
                    wal_bytes=before.wal_bytes,
                    strategy=settings.strategy,
                    force=force,
                ):
                    connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                    checkpointed = True
                middle = collect_stats(store, integrity=False)
                if should_vacuum(
                    free_bytes=middle.free_bytes,
                    strategy=settings.strategy,
                    force=force,
                ):
                    connection.execute("VACUUM")
                    vacuumed = True
                    connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            finally:
                connection.close()
        except sqlite3.Error as exc:
            error = type(exc).__name__
            failures.append(f"{store.name} 维护失败：{error}")
        after = collect_stats(store, integrity=False)
        freed = max(0, before.total_bytes - after.total_bytes)
        outcomes.append(
            StoreOutcome(
                store.name,
                before.total_bytes,
                after.total_bytes,
                freed,
                vacuumed,
                checkpointed,
                not error,
                error,
            )
        )

    total_before = sum(outcome.before_bytes for outcome in outcomes)
    total_after = sum(outcome.after_bytes for outcome in outcomes)
    freed_total = sum(outcome.freed_bytes for outcome in outcomes)
    metrics: dict[str, Any] = {
        "stores": [asdict(outcome) for outcome in outcomes],
        "store_count": len(outcomes),
        "vacuumed": sum(1 for outcome in outcomes if outcome.vacuumed),
        "checkpointed": sum(1 for outcome in outcomes if outcome.checkpointed),
        "total_before_bytes": total_before,
        "total_after_bytes": total_after,
        "freed_bytes": freed_total,
        "backup_dir": f"optimization/backups/{run_id}",
        "backup_failures": list(backup_failures),
        "integrity_failed": sum(
            1 for outcome in outcomes if outcome.error == "integrity_failed"
        ),
    }
    if failures:
        return ActionResult(
            action_id="db_maintenance",
            status="failed",
            detail="；".join(failures[:4]) + "；已备份到 optimization/backups/",
            metrics=metrics,
            error_type="MaintenancePartialFailure",
        )
    return ActionResult(
        action_id="db_maintenance",
        status="success",
        detail=(
            f"已检查并维护 {len(outcomes)} 个自有 SQLite 库，"
            f"回收 {freed_total} 字节；备份位于 optimization/backups/{run_id}"
        ),
        metrics=metrics,
    )
