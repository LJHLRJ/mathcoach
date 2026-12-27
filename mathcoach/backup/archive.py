"""备份归档格式：ZIP 容器、清单校验与可选口令加密。

边界：
- 归档只允许 ``manifest.json`` 与清单登记的 SQLite 成员，拒绝路径穿越与额外文件；
- 明文归档为 ZIP，成员逐个记录大小与 SHA-256；
- 口令加密采用 scrypt 派生密钥 + AES-256-GCM，缺少加密组件时明确拒绝。
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import re
import struct
import zipfile
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

BACKUP_FORMAT: str = "mathcoach-backup/1"
ENCRYPTED_FORMAT: str = "mathcoach-backup-encrypted/1"
ENCRYPTED_MAGIC: bytes = b"MATHCOACH-BACKUP-ENCRYPTED-V1\n"
MANIFEST_NAME: str = "manifest.json"
CIPHER_NAME: str = "aes-256-gcm"
KDF_NAME: str = "scrypt"
SCRYPT_N: int = 2**14
SCRYPT_R: int = 8
SCRYPT_P: int = 1
_KEY_BYTES = 32
_BACKUP_AAD = BACKUP_FORMAT.encode("utf-8")
_STORE_KEY_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
_MAX_HEADER_BYTES = 64 * 1024
MAX_MANIFEST_BYTES: int = 256 * 1024


class BackupError(ValueError):
    """备份或恢复失败；消息面向学生，可直接展示。"""


class BackupIncompatibleError(BackupError):
    """备份版本或格式与当前应用不兼容。"""


@dataclass(frozen=True)
class BackupStoreEntry:
    """备份清单中的单个存储条目。

    Attributes:
        key: 存储标识（main/steps/dialog 等）。
        file: 归档内成员名，固定为 ``stores/<key>.sqlite3``。
        exists: 备份时该存储是否存在。
        size_bytes: 成员字节数；不存在时为 0。
        sha256: 成员 SHA-256；不存在时为空串。
        schema_version: 主库 schema 版本或旁路库 user_version。
        tables: 快照内的表名列表。
    """

    key: str
    file: str
    exists: bool
    size_bytes: int = 0
    sha256: str = ""
    schema_version: int = 0
    tables: tuple[str, ...] = ()

    def to_mapping(self) -> dict[str, Any]:
        """转为可 JSON 序列化的字典。"""
        return {
            "key": self.key,
            "file": self.file,
            "exists": self.exists,
            "size_bytes": self.size_bytes,
            "sha256": self.sha256,
            "schema_version": self.schema_version,
            "tables": list(self.tables),
        }


@dataclass(frozen=True)
class BackupManifest:
    """备份清单。

    Attributes:
        format: 归档格式版本。
        created_at: 备份生成时间（ISO 8601）。
        app_version: 生成备份时的应用版本。
        main_schema_version: 主库 schema 版本。
        encrypted: 是否使用口令加密。
        stores: 登记的存储条目，顺序固定。
    """

    format: str
    created_at: str
    app_version: str
    main_schema_version: int
    encrypted: bool
    stores: tuple[BackupStoreEntry, ...]

    def to_mapping(self) -> dict[str, Any]:
        """转为可 JSON 序列化的字典。"""
        return {
            "format": self.format,
            "created_at": self.created_at,
            "app_version": self.app_version,
            "main_schema_version": self.main_schema_version,
            "encrypted": self.encrypted,
            "stores": [entry.to_mapping() for entry in self.stores],
        }

    @classmethod
    def from_mapping(cls, data: object) -> BackupManifest:
        """从字典解析清单；字段缺失或非法时抛出 BackupError。"""
        if not isinstance(data, dict):
            raise BackupError("备份清单格式错误")
        fmt = data.get("format")
        if not isinstance(fmt, str):
            raise BackupError("备份清单格式错误")
        if fmt != BACKUP_FORMAT:
            if fmt.startswith("mathcoach-backup/"):
                raise BackupIncompatibleError("备份格式版本不兼容")
            raise BackupError("备份清单格式错误")
        created_at = data.get("created_at")
        app_version = data.get("app_version")
        main_schema = data.get("main_schema_version")
        encrypted = data.get("encrypted")
        stores_raw = data.get("stores")
        if (
            not isinstance(created_at, str)
            or not isinstance(app_version, str)
            or not isinstance(main_schema, int)
            or isinstance(main_schema, bool)
            or not isinstance(encrypted, bool)
            or not isinstance(stores_raw, list)
        ):
            raise BackupError("备份清单字段非法")
        entries: list[BackupStoreEntry] = []
        seen: set[str] = set()
        for item in stores_raw:
            entry = _parse_store_entry(item)
            if entry.key in seen:
                raise BackupError("备份清单包含重复的存储标识")
            seen.add(entry.key)
            entries.append(entry)
        if not entries:
            raise BackupError("备份清单没有存储条目")
        return cls(
            format=fmt,
            created_at=created_at,
            app_version=app_version,
            main_schema_version=main_schema,
            encrypted=encrypted,
            stores=tuple(entries),
        )


def _parse_store_entry(item: object) -> BackupStoreEntry:
    """解析并校验单个存储条目。"""
    if not isinstance(item, dict):
        raise BackupError("备份清单存储条目格式错误")
    key = item.get("key")
    file_name = item.get("file")
    exists = item.get("exists")
    size_bytes = item.get("size_bytes")
    sha256 = item.get("sha256")
    schema_version = item.get("schema_version")
    tables = item.get("tables")
    if (
        not isinstance(key, str)
        or not _STORE_KEY_PATTERN.match(key)
        or not isinstance(file_name, str)
        or not isinstance(exists, bool)
        or not isinstance(size_bytes, int)
        or isinstance(size_bytes, bool)
        or size_bytes < 0
        or not isinstance(sha256, str)
        or not isinstance(schema_version, int)
        or isinstance(schema_version, bool)
        or schema_version < 0
        or not isinstance(tables, list)
        or not all(isinstance(name, str) for name in tables)
    ):
        raise BackupError("备份清单存储条目字段非法")
    expected_file = f"stores/{key}.sqlite3"
    if file_name != expected_file:
        raise BackupError("备份清单包含非法成员路径")
    if exists:
        if size_bytes <= 0 or len(sha256) != 64:
            raise BackupError("备份清单校验信息不完整")
        try:
            int(sha256, 16)
        except ValueError as exc:
            raise BackupError("备份清单摘要格式错误") from exc
    elif size_bytes != 0 or sha256:
        raise BackupError("备份清单空存储条目不合法")
    return BackupStoreEntry(
        key=key,
        file=file_name,
        exists=exists,
        size_bytes=size_bytes,
        sha256=sha256,
        schema_version=schema_version,
        tables=tuple(tables),
    )


def _sha256_hex(data: bytes) -> str:
    """计算字节串 SHA-256 十六进制摘要。"""
    return hashlib.sha256(data).hexdigest()


def build_archive(
    manifest: BackupManifest, files: Mapping[str, bytes]
) -> bytes:
    """把清单与存储文件打包为内存 ZIP 字节串。"""
    buffer = io.BytesIO()
    with zipfile.ZipFile(
        buffer, "w", compression=zipfile.ZIP_DEFLATED
    ) as archive:
        archive.writestr(
            MANIFEST_NAME,
            json.dumps(manifest.to_mapping(), ensure_ascii=False, indent=2),
        )
        for entry in manifest.stores:
            if not entry.exists:
                continue
            content = files.get(entry.key)
            if content is None:
                raise BackupError(f"缺少备份成员：{entry.key}")
            archive.writestr(entry.file, content)
    return buffer.getvalue()


def parse_archive(data: bytes) -> tuple[BackupManifest, dict[str, bytes]]:
    """解析并校验归档；返回清单与各存储的字节内容。"""
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise BackupError("备份文件不是有效的归档格式") from exc
    with archive:
        names = archive.namelist()
        if len(names) != len(set(names)):
            raise BackupError("备份归档包含重复成员")
        if MANIFEST_NAME not in names:
            raise BackupError("备份归档缺少清单文件")
        manifest_info = archive.getinfo(MANIFEST_NAME)
        if manifest_info.file_size > MAX_MANIFEST_BYTES:
            raise BackupError("备份清单过大")
        try:
            with archive.open(MANIFEST_NAME) as handle:
                raw_manifest_bytes = handle.read(MAX_MANIFEST_BYTES + 1)
        except (zipfile.BadZipFile, OSError) as exc:
            raise BackupError("备份清单损坏") from exc
        if len(raw_manifest_bytes) > MAX_MANIFEST_BYTES:
            raise BackupError("备份清单过大")
        try:
            raw_manifest = json.loads(raw_manifest_bytes.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise BackupError("备份清单损坏") from exc
        manifest = BackupManifest.from_mapping(raw_manifest)
        expected = {MANIFEST_NAME}
        expected.update(entry.file for entry in manifest.stores if entry.exists)
        if set(names) != expected:
            raise BackupError("备份归档包含未登记的文件")
        files: dict[str, bytes] = {}
        for entry in manifest.stores:
            if not entry.exists:
                continue
            info = archive.getinfo(entry.file)
            if info.file_size != entry.size_bytes:
                raise BackupError(f"备份文件大小不符：{entry.key}")
            try:
                content = archive.read(entry.file)
            except (zipfile.BadZipFile, OSError) as exc:
                raise BackupError(f"备份文件读取失败：{entry.key}") from exc
            if (
                len(content) != entry.size_bytes
                or _sha256_hex(content) != entry.sha256
            ):
                raise BackupError(f"备份文件校验失败：{entry.key}")
            files[entry.key] = content
    return manifest, files


def is_encrypted_blob(data: bytes) -> bool:
    """判断字节串是否为口令加密备份容器。"""
    return data.startswith(ENCRYPTED_MAGIC)


def _aesgcm_class() -> Any:
    """延迟导入 AES-GCM 实现；缺失时抛出 BackupError。"""
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    except ImportError as exc:
        raise BackupError(
            "当前环境缺少加密组件 cryptography，无法处理加密备份"
        ) from exc
    return AESGCM


def encrypt_archive(data: bytes, passphrase: str) -> bytes:
    """用口令加密归档字节；口令为空时拒绝。"""
    if not passphrase:
        raise BackupError("加密备份需要口令")
    aesgcm_cls = _aesgcm_class()
    salt = os.urandom(16)
    nonce = os.urandom(12)
    key = hashlib.scrypt(
        passphrase.encode("utf-8"),
        salt=salt,
        n=SCRYPT_N,
        r=SCRYPT_R,
        p=SCRYPT_P,
        dklen=_KEY_BYTES,
        maxmem=64 * 1024 * 1024,
    )
    ciphertext = aesgcm_cls(key).encrypt(nonce, data, _BACKUP_AAD)
    header = {
        "format": ENCRYPTED_FORMAT,
        "cipher": CIPHER_NAME,
        "kdf": KDF_NAME,
        "kdf_params": {
            "n": SCRYPT_N,
            "r": SCRYPT_R,
            "p": SCRYPT_P,
            "dklen": _KEY_BYTES,
        },
        "salt": base64.b64encode(salt).decode("ascii"),
        "nonce": base64.b64encode(nonce).decode("ascii"),
    }
    header_bytes = json.dumps(
        header, ensure_ascii=False, separators=(",", ":")
    ).encode("utf-8")
    return (
        ENCRYPTED_MAGIC
        + struct.pack(">I", len(header_bytes))
        + header_bytes
        + ciphertext
    )


def decrypt_archive(data: bytes, passphrase: str | None) -> bytes:
    """解密口令加密备份；未加密字节串原样返回。"""
    if not is_encrypted_blob(data):
        return data
    if not passphrase:
        raise BackupError("该备份已加密，请输入备份口令")
    payload = data[len(ENCRYPTED_MAGIC) :]
    if len(payload) < 4:
        raise BackupError("加密备份文件损坏")
    header_len = struct.unpack(">I", payload[:4])[0]
    if (
        header_len <= 0
        or header_len > _MAX_HEADER_BYTES
        or len(payload) < 4 + header_len
    ):
        raise BackupError("加密备份头损坏")
    try:
        header = json.loads(payload[4 : 4 + header_len].decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise BackupError("加密备份头损坏") from exc
    if (
        not isinstance(header, dict)
        or header.get("format") != ENCRYPTED_FORMAT
        or header.get("cipher") != CIPHER_NAME
        or header.get("kdf") != KDF_NAME
    ):
        raise BackupIncompatibleError("不支持的加密备份版本")
    params = header.get("kdf_params")
    if not isinstance(params, dict):
        raise BackupError("加密备份参数无效")
    try:
        n = int(params["n"])
        r = int(params["r"])
        p = int(params["p"])
        dklen = int(params["dklen"])
        salt = base64.b64decode(str(header["salt"]), validate=True)
        nonce = base64.b64decode(str(header["nonce"]), validate=True)
    except (KeyError, TypeError, ValueError) as exc:
        raise BackupError("加密备份参数无效") from exc
    if (
        not 1024 <= n <= 2**16
        or not 1 <= r <= 32
        or not 1 <= p <= 8
        or dklen != _KEY_BYTES
        or len(salt) < 16
        or len(nonce) != 12
        or 128 * n * r > 128 * 1024 * 1024
    ):
        raise BackupError("加密备份参数无效")
    try:
        key = hashlib.scrypt(
            passphrase.encode("utf-8"),
            salt=salt,
            n=n,
            r=r,
            p=p,
            dklen=dklen,
            maxmem=128 * 1024 * 1024,
        )
        aesgcm_cls = _aesgcm_class()
        return aesgcm_cls(key).decrypt(
            nonce, payload[4 + header_len :], _BACKUP_AAD
        )
    except BackupError:
        raise
    except Exception as exc:  # noqa: BLE001 - 解密失败统一转为可展示错误
        raise BackupError("备份口令错误或文件已损坏") from exc


def open_archive_bytes(
    data: bytes, *, passphrase: str | None = None
) -> tuple[BackupManifest, dict[str, bytes], bool]:
    """解密并解析归档字节；返回清单、成员与是否加密。"""
    encrypted = is_encrypted_blob(data)
    raw = decrypt_archive(data, passphrase)
    manifest, files = parse_archive(raw)
    return manifest, files, encrypted


def read_backup_source(source: Path | str | bytes) -> bytes:
    """读取备份来源（路径或内存字节）。"""
    if isinstance(source, bytes):
        return source
    target = Path(source)
    if not target.is_file():
        raise BackupError("备份文件不存在")
    try:
        return target.read_bytes()
    except OSError as exc:
        raise BackupError(f"备份文件读取失败：{type(exc).__name__}") from exc
