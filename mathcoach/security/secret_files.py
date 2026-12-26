"""本地密钥文件加固：原子替换、旧值备份、权限收紧与可选系统加密。

边界：
- 明文回退保持兼容：未设置加密环境变量时仍写 JSON 明文；
- POSIX 依赖 0600/0700 权限位，Windows 通过 ``icacls`` 仅授予当前账户；
- 权限或加密失败只给出提示文本，不中断保存流程。
"""
from __future__ import annotations

import base64
import json
import os
import shutil
import stat
import subprocess
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

ENCRYPTION_ENV: str = "MATHCOACH_SECRETS_ENCRYPTION"
ENCRYPTION_DPAPI: str = "dpapi"
DPAPI_ENVELOPE_FORMAT: str = "dpapi-v1"
_SUPPORTED_ENVELOPES = frozenset({DPAPI_ENVELOPE_FORMAT})
_CRYPTPROTECT_UI_FORBIDDEN = 0x1


@dataclass(frozen=True)
class SecretWriteResult:
    """密钥文件写入结果。

    Attributes:
        path: 写入后的密钥文件路径。
        encrypted: 是否以系统加密信封保存。
        warning: 权限或加密失败时的可展示提示；成功为空串。
        backup_path: 旧文件备份路径；首次写入为 None。
    """

    path: Path
    encrypted: bool = False
    warning: str = ""
    backup_path: Path | None = None


def _current_windows_sid() -> str:
    """返回当前 Windows 账户 SID 主体；失败时回退账户名。"""
    try:
        completed = subprocess.run(
            ["whoami", "/user", "/fo", "csv", "/nh"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if completed.returncode == 0:
            raw = completed.stdout.strip().split(",")[-1].strip().strip('"')
            if raw.startswith("S-"):
                return f"*{raw}"
    except (OSError, IndexError, subprocess.SubprocessError):
        pass
    return os.environ.get("USERNAME") or os.environ.get("USER", "current")


def _run_icacls(target: Path, *, directory: bool) -> str:
    """执行 icacls 收紧 ACL；成功返回空串，失败返回提示。"""
    principal = _current_windows_sid()
    grant = f"{principal}:(OI)(CI)F" if directory else f"{principal}:(F)"
    try:
        completed = subprocess.run(
            [
                "icacls",
                str(target),
                "/inheritance:r",
                "/grant:r",
                grant,
                "/Q",
            ],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return f"权限加固失败：{type(exc).__name__}"
    if completed.returncode != 0:
        return f"权限加固失败：icacls 返回 {completed.returncode}"
    return ""


def _apply_windows_acl(target: Path, *, directory: bool) -> str:
    """Windows ACL 加固入口；测试可替换此函数模拟失败。"""
    return _run_icacls(target, directory=directory)


def harden_directory(path: Path | str) -> str:
    """收紧目录权限；成功返回空串，失败返回提示而不抛出。"""
    target = Path(path)
    if os.name == "nt":
        return _apply_windows_acl(target, directory=True)
    try:
        os.chmod(target, 0o700)
    except OSError as exc:
        return f"目录权限加固失败：{type(exc).__name__}"
    return ""


def harden_file(path: Path | str) -> str:
    """收紧文件权限；成功返回空串，失败返回提示而不抛出。"""
    target = Path(path)
    if os.name == "nt":
        return _apply_windows_acl(target, directory=False)
    try:
        os.chmod(target, 0o600)
    except OSError as exc:
        return f"文件权限加固失败：{type(exc).__name__}"
    return ""


def permission_notice(path: Path | str) -> str:
    """检查已存在的密钥文件权限并返回提示；缺失或正常时返回空串。"""
    target = Path(path)
    if not target.is_file() or os.name == "nt":
        return ""
    try:
        mode = stat.S_IMODE(target.stat().st_mode)
    except OSError as exc:
        return f"无法检查密钥文件权限：{type(exc).__name__}"
    if mode & 0o077:
        return "密钥文件权限较宽，已尝试收紧为仅当前账户可读写"
    return ""


def _dpapi_protect(data: bytes) -> bytes:
    """用当前 Windows 账户的 DPAPI 加密字节串。"""
    import ctypes
    from ctypes import wintypes

    class _Blob(ctypes.Structure):
        _fields_ = [
            ("cbData", wintypes.DWORD),
            ("pbData", ctypes.POINTER(ctypes.c_char)),
        ]

    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    crypt32.CryptProtectData.argtypes = [
        ctypes.POINTER(_Blob),
        wintypes.LPCWSTR,
        ctypes.POINTER(_Blob),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(_Blob),
    ]
    crypt32.CryptProtectData.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    buffer = ctypes.create_string_buffer(data, len(data))
    source = _Blob(
        len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char))
    )
    output = _Blob()
    ok = crypt32.CryptProtectData(
        ctypes.byref(source),
        "mathcoach-secret",
        None,
        None,
        None,
        _CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(output),
    )
    if not ok:
        raise OSError(ctypes.get_last_error(), "DPAPI 加密失败")
    try:
        return ctypes.string_at(output.pbData, output.cbData)
    finally:
        kernel32.LocalFree(output.pbData)


def _dpapi_unprotect(data: bytes) -> bytes:
    """解密当前 Windows 账户的 DPAPI 密文。"""
    import ctypes
    from ctypes import wintypes

    class _Blob(ctypes.Structure):
        _fields_ = [
            ("cbData", wintypes.DWORD),
            ("pbData", ctypes.POINTER(ctypes.c_char)),
        ]

    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    crypt32.CryptUnprotectData.argtypes = [
        ctypes.POINTER(_Blob),
        ctypes.POINTER(wintypes.LPWSTR),
        ctypes.POINTER(_Blob),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(_Blob),
    ]
    crypt32.CryptUnprotectData.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    buffer = ctypes.create_string_buffer(data, len(data))
    source = _Blob(
        len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char))
    )
    output = _Blob()
    ok = crypt32.CryptUnprotectData(
        ctypes.byref(source),
        None,
        None,
        None,
        None,
        _CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(output),
    )
    if not ok:
        raise OSError(ctypes.get_last_error(), "DPAPI 解密失败")
    try:
        return ctypes.string_at(output.pbData, output.cbData)
    finally:
        kernel32.LocalFree(output.pbData)


def _encryption_configured() -> bool:
    """是否启用系统加密存储。"""
    return os.getenv(ENCRYPTION_ENV, "").strip().lower() == ENCRYPTION_DPAPI


def encode_secret_text(
    text: str, *, encrypt: bool | None = None
) -> tuple[str, bool, str]:
    """按配置把明文编码为明文或加密信封。

    Args:
        text: 待保存的 JSON 文本。
        encrypt: 是否加密；None 时读取环境变量配置。

    Returns:
        ``(payload, encrypted, warning)``；加密不可用时回退明文并给出提示。
    """
    want_encrypt = _encryption_configured() if encrypt is None else encrypt
    if not want_encrypt:
        return text, False, ""
    if os.name != "nt":
        return text, False, "当前平台不支持 DPAPI，已按明文保存"
    try:
        blob = _dpapi_protect(text.encode("utf-8"))
    except (OSError, ValueError) as exc:
        return text, False, f"系统加密不可用（{type(exc).__name__}），已按明文保存"
    envelope = {
        "format": DPAPI_ENVELOPE_FORMAT,
        "data": base64.b64encode(blob).decode("ascii"),
    }
    return json.dumps(envelope, ensure_ascii=False), True, ""


def decode_secret_mapping(raw: str) -> dict[str, object]:
    """解析明文或加密信封；损坏、未知信封或解密失败时返回空字典。"""
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    if not isinstance(data, dict):
        return {}
    fmt = data.get("format")
    if isinstance(fmt, str) and fmt.startswith("dpapi"):
        if fmt not in _SUPPORTED_ENVELOPES:
            return {}
        encoded = data.get("data")
        if not isinstance(encoded, str) or os.name != "nt":
            return {}
        try:
            blob = base64.b64decode(encoded, validate=True)
            plain = _dpapi_unprotect(blob)
            inner = json.loads(plain.decode("utf-8"))
        except (OSError, ValueError, UnicodeDecodeError, json.JSONDecodeError):
            return {}
        return inner if isinstance(inner, dict) else {}
    return data


def load_secret_mapping(path: Path | str) -> dict[str, object]:
    """读取密钥 JSON 映射；缺失或损坏时返回空字典。"""
    target = Path(path)
    if not target.is_file():
        return {}
    try:
        raw = target.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return {}
    return decode_secret_mapping(raw)


def _write_atomic(target: Path, payload: str) -> None:
    """同目录临时文件写入后原子替换目标。"""
    descriptor, temporary = tempfile.mkstemp(
        prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent)
    )
    temporary_path = Path(temporary)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        if os.name != "nt":
            os.chmod(temporary_path, 0o600)
        os.replace(temporary_path, target)
    finally:
        if temporary_path.exists():
            temporary_path.unlink(missing_ok=True)


def _backup_old_file(target: Path) -> tuple[Path | None, str]:
    """替换前把旧文件复制到 ``.bak`` 并收紧权限。"""
    if not target.exists():
        return None, ""
    backup = target.with_name(f"{target.name}.bak")
    try:
        shutil.copyfile(target, backup)
    except OSError as exc:
        return None, f"旧密钥备份失败：{type(exc).__name__}"
    return backup, harden_file(backup)


def write_secret_text(
    path: Path | str, text: str, *, encrypt: bool | None = None
) -> SecretWriteResult:
    """安全写入密钥文本：可选加密、旧值备份、原子替换与权限收紧。"""
    target = Path(path)
    if target.is_symlink():
        raise OSError(f"拒绝写入符号链接密钥文件：{target.name}")
    target.parent.mkdir(parents=True, exist_ok=True)
    warnings: list[str] = []
    directory_warning = harden_directory(target.parent)
    if directory_warning:
        warnings.append(directory_warning)
    payload, encrypted, encryption_warning = encode_secret_text(
        text, encrypt=encrypt
    )
    if encryption_warning:
        warnings.append(encryption_warning)
    backup_path, backup_warning = _backup_old_file(target)
    if backup_warning:
        warnings.append(backup_warning)
    _write_atomic(target, payload)
    file_warning = harden_file(target)
    if file_warning:
        warnings.append(file_warning)
    return SecretWriteResult(
        path=target,
        encrypted=encrypted,
        warning="；".join(warnings),
        backup_path=backup_path,
    )


def write_secret_mapping(
    values: Mapping[str, object], path: Path | str
) -> SecretWriteResult:
    """把密钥映射序列化后安全写入。"""
    text = json.dumps(dict(values), ensure_ascii=False)
    return write_secret_text(path, text)


def remove_secret_file(path: Path | str) -> None:
    """删除密钥文件及其备份，避免清理后残留旧密钥。"""
    target = Path(path)
    target.unlink(missing_ok=True)
    target.with_name(f"{target.name}.bak").unlink(missing_ok=True)
