"""本地模型状态与存储路径：状态文件读写、目录校验与占用统计。"""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import threading
import time
from pathlib import Path

from ..config import db_path
from .models import (
    ModelPathError,
    ModelState,
    ModelVersion,
    utc_now_iso,
)

STATE_ENV: str = "MATHCOACH_LOCAL_MODELS_STATE"
MODELS_ROOT_ENV: str = "MATHCOACH_MODELS_DIR"
STATE_DIR_NAME: str = "local_models"
STATE_FILE_NAME: str = "state.json"
DEFAULT_MODELS_DIR_NAME: str = "models"
_PROJECT_ROOT = Path(__file__).resolve().parents[2]


def default_state_path() -> Path:
    """返回默认状态文件路径；可用 ``MATHCOACH_LOCAL_MODELS_STATE`` 覆盖。"""
    override = os.getenv(STATE_ENV)
    if override:
        return Path(override)
    return db_path().parent / STATE_DIR_NAME / STATE_FILE_NAME


def default_models_root() -> Path:
    """返回默认模型存储根目录；可用 ``MATHCOACH_MODELS_DIR`` 覆盖。"""
    override = os.getenv(MODELS_ROOT_ENV)
    if override:
        return Path(override)
    return db_path().parent / DEFAULT_MODELS_DIR_NAME


def state_file_exists(path: Path | str | None = None) -> bool:
    """判断状态文件是否已存在；用于首次启动时避免加载模型模块。"""
    target = Path(path) if path is not None else default_state_path()
    return target.is_file()


def load_state(path: Path | str | None = None) -> ModelState:
    """读取状态文件；不存在或损坏时返回默认关闭状态。"""
    target = Path(path) if path is not None else default_state_path()
    if not target.exists():
        return ModelState()
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return ModelState()
    return ModelState.from_mapping(data)


_STATE_LOCKS_GUARD = threading.Lock()
_STATE_LOCKS: dict[str, threading.Lock] = {}


def _state_lock_for(target: Path) -> threading.Lock:
    """返回状态文件对应的进程内互斥锁，串行化同路径写入。"""
    try:
        key = str(target.resolve(strict=False))
    except OSError:
        key = str(target)
    if os.name == "nt":
        key = key.lower()
    with _STATE_LOCKS_GUARD:
        lock = _STATE_LOCKS.get(key)
        if lock is None:
            lock = threading.Lock()
            _STATE_LOCKS[key] = lock
        return lock


def _replace_with_retry(
    source: Path, target: Path, *, attempts: int = 8
) -> None:
    """原子替换目标文件；Windows 共享冲突时退避重试。"""
    for attempt in range(attempts):
        try:
            os.replace(source, target)
            return
        except PermissionError:
            if attempt == attempts - 1:
                raise
            time.sleep(0.02 * (attempt + 1))


def save_state(state: ModelState, path: Path | str | None = None) -> Path:
    """原子写入状态文件；失败时抛出 ``ModelPathError``。"""
    target = Path(path) if path is not None else default_state_path()
    with _state_lock_for(target):
        state.updated_at = utc_now_iso()
        temporary_path: Path | None = None
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            descriptor, temporary = tempfile.mkstemp(
                prefix=f".{target.name}.",
                suffix=".tmp",
                dir=str(target.parent),
            )
            temporary_path = Path(temporary)
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                handle.write(
                    json.dumps(
                        state.to_mapping(), ensure_ascii=False, indent=2
                    )
                )
                handle.flush()
                os.fsync(handle.fileno())
            _replace_with_retry(temporary_path, target)
        except OSError as exc:
            raise ModelPathError(f"无法写入模型状态文件：{target}") from exc
        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)
    return target


def validate_models_root(path: Path | str) -> Path:
    """校验并规范化模型存储根目录。

    规则：必须为绝对路径、不能位于源码仓库内、不能是符号链接、
    已存在时必须是目录。
    """
    raw = str(path).strip().strip('"')
    if not raw:
        raise ModelPathError("模型存储目录不能为空")
    candidate = Path(raw).expanduser()
    if not candidate.is_absolute():
        raise ModelPathError("模型存储目录必须是绝对路径")
    try:
        if candidate.is_symlink():
            raise ModelPathError("模型存储目录不能是符号链接")
        resolved = candidate.resolve(strict=False)
        project = _PROJECT_ROOT.resolve(strict=False)
    except OSError as exc:
        raise ModelPathError("模型存储目录无法解析") from exc
    if resolved.is_relative_to(project):
        raise ModelPathError("模型存储目录不能位于应用源码仓库内")
    if resolved == Path(resolved.anchor):
        raise ModelPathError("模型存储目录不能直接使用磁盘根目录")
    if candidate.exists() and not candidate.is_dir():
        raise ModelPathError("模型存储路径已存在且不是目录")
    return candidate


def ensure_models_root(path: Path | str) -> Path:
    """创建并校验模型存储根目录。"""
    target = validate_models_root(path)
    try:
        target.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ModelPathError(f"无法创建模型存储目录：{target}") from exc
    if not target.is_dir():
        raise ModelPathError(f"模型存储路径不是目录：{target}")
    return target


def _safe_part(value: str, label: str) -> str:
    """校验目录片段只包含安全字符。"""
    text = value.strip()
    if not text or text in (".", ".."):
        raise ModelPathError(f"非法的{label}路径片段")
    if any(char in text for char in ('/', "\\", ":", "\x00")):
        raise ModelPathError(f"非法的{label}路径片段")
    return text


def version_slug(version: ModelVersion) -> str:
    """返回版本在磁盘上的安全目录名。"""
    if ":" in version.id:
        candidate = version.id.split(":", 1)[1]
    else:
        candidate = version.id
    return _safe_part(candidate, "版本")


def model_install_dir(root: Path | str, version: ModelVersion) -> Path:
    """返回某版本在指定根目录下的安装目录，并校验不越界。"""
    base = validate_models_root(root)
    category = _safe_part(version.category, "类型")
    family = _safe_part(version.family_id, "系列")
    slug = version_slug(version)
    target = base / category / family / slug
    try:
        resolved = target.resolve(strict=False)
        base_resolved = base.resolve(strict=False)
    except OSError as exc:
        raise ModelPathError("模型安装目录无法解析") from exc
    if not resolved.is_relative_to(base_resolved):
        raise ModelPathError("模型安装目录越出存储根目录")
    return target


def path_within(path: Path | str, root: Path | str) -> bool:
    """判断路径是否位于根目录内且不是符号链接。"""
    candidate = Path(path)
    try:
        if candidate.is_symlink():
            return False
        return candidate.resolve(strict=False).is_relative_to(
            Path(root).resolve(strict=False)
        )
    except OSError:
        return False


def directory_size(path: Path | str) -> int:
    """统计目录内文件总字节数；目录不存在时返回 0。"""
    target = Path(path)
    if not target.exists() or not target.is_dir():
        return 0
    total = 0
    for item in target.rglob("*"):
        try:
            if item.is_file() and not item.is_symlink():
                total += item.stat().st_size
        except OSError:
            continue
    return total


def remove_tree(path: Path | str, root: Path | str) -> int:
    """删除根目录内的模型目录并返回释放字节数。"""
    target = Path(path)
    base = Path(root)
    if not path_within(target, base):
        raise ModelPathError("拒绝删除存储根目录之外的文件")
    if not target.exists():
        return 0
    freed = directory_size(target)
    try:
        if target.is_symlink():
            target.unlink()
        elif target.is_dir():
            shutil.rmtree(target)
        else:
            target.unlink()
    except OSError as exc:
        raise ModelPathError(f"删除模型目录失败：{target}") from exc
    return freed


def disk_usage_text(path: Path | str) -> str:
    """返回磁盘可用空间说明；读取失败时返回空串。"""
    target = Path(path)
    while not target.exists() and target != target.parent:
        target = target.parent
    try:
        usage = shutil.disk_usage(target)
    except OSError:
        return ""
    return format_bytes(usage.free)


def format_bytes(value: int | float) -> str:
    """把字节数格式化为易读文本。"""
    number = float(max(0, value))
    units = ("B", "KB", "MB", "GB", "TB")
    for unit in units:
        if number < 1024 or unit == units[-1]:
            if unit == "B":
                return f"{int(number)} B"
            return f"{number:.1f} {unit}"
        number /= 1024
    return f"{number:.1f} TB"


def list_installed_files(path: Path | str) -> tuple[str, ...]:
    """列出安装目录内的相对文件路径，用于完整性记录。"""
    target = Path(path)
    if not target.exists() or not target.is_dir():
        return ()
    files: list[str] = []
    for item in sorted(target.rglob("*")):
        if item.is_file() and not item.is_symlink():
            files.append(item.relative_to(target).as_posix())
    return tuple(files)
