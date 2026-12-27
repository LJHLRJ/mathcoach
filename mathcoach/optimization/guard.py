"""路径守卫：优化器只允许操作 MathCoach 自有数据目录与登记的 SQLite 库。"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from ..config import db_path

_RUN_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


class PathGuardError(ValueError):
    """路径不在允许范围内或指向符号链接。"""


@dataclass(frozen=True)
class ManagedStore:
    """一个已登记的 MathCoach SQLite 存储。"""

    name: str
    path: Path


def data_root() -> Path:
    """MathCoach 数据目录：主库所在目录；可用 MATHCOACH_DB 覆盖。"""
    return db_path().parent.resolve(strict=False)


def optimization_dir() -> Path:
    """优化器日志、备份、回滚与状态目录。"""
    return data_root() / "optimization"


def audit_path() -> Path:
    """追加式优化审计日志路径。"""
    return optimization_dir() / "audit.jsonl"


def backup_root() -> Path:
    """数据库备份根目录。"""
    return optimization_dir() / "backups"


def state_dir() -> Path:
    """回滚与服务状态目录。"""
    return optimization_dir() / "state"


def rollback_state_path() -> Path:
    """回滚快照文件路径。"""
    return state_dir() / "rollback.json"


def service_state_path() -> Path:
    """后台服务安装状态文件路径。"""
    return state_dir() / "service.json"


def validate_under(path: Path | str, root: Path | str) -> Path:
    """校验路径位于允许根目录内且不是符号链接。

    Args:
        path: 待校验路径。
        root: 允许的根目录。

    Returns:
        解析后的绝对路径。

    Raises:
        PathGuardError: 越界、符号链接或无法解析时抛出。
    """
    candidate = Path(path)
    try:
        if candidate.is_symlink():
            raise PathGuardError(f"拒绝符号链接：{candidate.name}")
        resolved = candidate.resolve(strict=False)
        root_resolved = Path(root).resolve(strict=False)
    except OSError as exc:
        raise PathGuardError(f"路径无法解析：{type(exc).__name__}") from exc
    if not resolved.is_relative_to(root_resolved):
        raise PathGuardError("路径越出 MathCoach 允许的数据目录")
    return resolved


def prepare_optimization_file(
    path: Path | str, *, root: Path | None = None
) -> Path:
    """校验并创建优化器目录下的可写文件父目录。"""
    base = root or optimization_dir()
    target = validate_under(path, base)
    if not target.is_relative_to(Path(base).resolve(strict=False)):
        raise PathGuardError("目标不在优化器目录内")
    target.parent.mkdir(parents=True, exist_ok=True)
    return target


def prepare_backup_dir(run_id: str) -> Path:
    """创建本次运行的备份目录；run_id 只允许安全字符。"""
    if not _RUN_ID_PATTERN.match(run_id):
        raise PathGuardError("非法的运行标识")
    target = backup_root() / run_id
    resolved = validate_under(target, optimization_dir())
    resolved.mkdir(parents=True, exist_ok=True)
    return resolved


def managed_sqlite_paths() -> tuple[ManagedStore, ...]:
    """返回全部 MathCoach 自有 SQLite 存储（主库 + 7 个旁路库）。"""
    from ..recall.store import recall_db_path
    from ..representation.store import representation_db_path
    from ..scratchpad.store import scratch_db_path
    from ..steps.store import step_db_path
    from ..study.store import study_db_path
    from ..tutor.dialog.store import dialog_db_path
    from ..tutor.mastery_store import shadow_db_path

    return (
        ManagedStore("main", db_path()),
        ManagedStore("steps", step_db_path()),
        ManagedStore("dialog", dialog_db_path()),
        ManagedStore("recall", recall_db_path()),
        ManagedStore("kc", shadow_db_path()),
        ManagedStore("representation", representation_db_path()),
        ManagedStore("scratch", scratch_db_path()),
        ManagedStore("study", study_db_path()),
    )


def ensure_managed_store(name: str, path: Path | str) -> Path:
    """校验存储名与路径与登记表完全一致，拒绝越界与符号链接。"""
    registered = {
        store.name: store.path.resolve(strict=False)
        for store in managed_sqlite_paths()
    }
    if name not in registered:
        raise PathGuardError(f"未登记的存储：{name}")
    candidate = Path(path)
    if candidate.is_symlink():
        raise PathGuardError(f"拒绝符号链接存储：{candidate.name}")
    resolved = candidate.resolve(strict=False)
    if resolved != registered[name]:
        raise PathGuardError(f"存储路径与登记不一致：{name}")
    return resolved
