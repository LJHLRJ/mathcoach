#!/usr/bin/env python3
"""以 HTTPS 局域网模式启动 MathCoach，供手机壳连接。

结构：
    手机 --HTTPS(8443)--> 本脚本 TLS 代理 --HTTP(127.0.0.1:8501)--> Streamlit

代理对文本类 HTTP 响应启用 gzip 压缩，WebSocket 等协议升级连接保持原始双向转发。
Streamlit 只监听回环地址，局域网只暴露 TLS 终止端口；手机壳只接受 https。
本地证书由 ``cryptography`` 生成，保存在 ``mobile/certs/``（已 gitignore）。
仅在可信局域网使用；Streamlit 本身没有登录鉴权，不要暴露到公网。
"""
from __future__ import annotations

import argparse
import datetime
import gzip
import ipaddress
import os
import socket
import ssl
import subprocess
import sys
import threading
from pathlib import Path

ROOT: Path = Path(__file__).resolve().parents[1]
CERT_DIR: Path = ROOT / "mobile" / "certs"
DEFAULT_HTTPS_PORT = 8443
DEFAULT_UPSTREAM_PORT = 8501
DEFAULT_BIND = "0.0.0.0"

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from mathcoach.console import configure_utf8_stdio  # noqa: E402

_HOST_CHARS = frozenset(
    "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.-"
)
_MAX_HEADER_BYTES = 65536
_IDLE_TIMEOUT_S = 30.0
_UPSTREAM_TIMEOUT_S = 60.0
_MIN_COMPRESS_BYTES = 512
_MAX_COMPRESS_BYTES = 16 * 1024 * 1024
_GZIP_LEVEL = 6
_COMPRESSIBLE_TYPES = frozenset(
    {
        "application/javascript",
        "application/x-javascript",
        "application/json",
        "application/manifest+json",
        "application/xml",
        "application/xhtml+xml",
        "image/svg+xml",
    }
)
_HOP_BY_HOP_HEADERS = (
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "proxy-connection",
    "te",
    "trailer",
    "transfer-encoding",
    "upgrade",
)
_COMPRESS_CACHE_MAX_ENTRIES = 128
_COMPRESS_CACHE_MAX_BYTES = 32 * 1024 * 1024


class _CompressCache:
    """按 ETag 缓存已压缩响应体的有界内存缓存。"""

    def __init__(self, max_entries: int, max_bytes: int) -> None:
        self._max_entries = max_entries
        self._max_bytes = max_bytes
        self._lock = threading.Lock()
        self._items: dict[str, bytes] = {}
        self._order: list[str] = []
        self._bytes = 0

    def get(self, key: str) -> bytes | None:
        """读取缓存项；不存在返回 None。"""
        with self._lock:
            return self._items.get(key)

    def put(self, key: str, payload: bytes) -> None:
        """写入缓存项，超出条目或字节上限时淘汰最旧项。"""
        if len(payload) > self._max_bytes:
            return
        with self._lock:
            if key in self._items:
                return
            while self._order and (
                len(self._order) >= self._max_entries
                or self._bytes + len(payload) > self._max_bytes
            ):
                oldest = self._order.pop(0)
                removed = self._items.pop(oldest, None)
                if removed is not None:
                    self._bytes -= len(removed)
            self._items[key] = payload
            self._order.append(key)
            self._bytes += len(payload)


_COMPRESS_CACHE = _CompressCache(
    _COMPRESS_CACHE_MAX_ENTRIES, _COMPRESS_CACHE_MAX_BYTES
)


def _candidate_lan_ips() -> list[str]:
    """枚举候选局域网 IPv4：优先默认路由地址，其次本机主机名解析结果。"""
    addresses: list[str] = []
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        try:
            sock.connect(("8.8.8.8", 80))
            addresses.append(sock.getsockname()[0])
        except OSError:
            pass
    try:
        for info in socket.getaddrinfo(
            socket.gethostname(), None, socket.AF_INET, socket.SOCK_STREAM
        ):
            addresses.append(str(info[4][0]))
    except OSError:
        pass
    candidates: list[str] = []
    for address in addresses:
        try:
            parsed = ipaddress.ip_address(address)
        except ValueError:
            continue
        if parsed.is_loopback or parsed.is_link_local or parsed.is_unspecified:
            continue
        if address not in candidates:
            candidates.append(address)
    return candidates


def lan_ip() -> str:
    """获取本机在局域网中的 IPv4 地址；离线或失败时回退 127.0.0.1。"""
    candidates = _candidate_lan_ips()
    return candidates[0] if candidates else "127.0.0.1"


def _valid_host(value: str) -> bool:
    """校验额外主机名或 IP，避免把非法值写入证书 SAN。"""
    host = value.strip()
    if not host or len(host) > 253:
        return False
    if _is_ip(host):
        return True
    if host.startswith((".", "-")) or host.endswith((".", "-")):
        return False
    if not set(host) <= _HOST_CHARS:
        return False
    return all(
        label and not label.startswith("-") and not label.endswith("-")
        for label in host.split(".")
    )


def port_available(host: str, port: int) -> bool:
    """检查端口是否可绑定。"""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        try:
            sock.bind((host, port))
            return True
        except OSError:
            return False


def _load_cryptography():
    """延迟导入 cryptography，缺失时给出可执行的安装提示。"""
    try:
        from cryptography import x509
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import padding, rsa
        from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
    except ImportError as exc:
        raise SystemExit(
            "生成 HTTPS 证书需要 cryptography：\n"
            "  pip install -r requirements-mobile.txt\n"
            "或使用 --certfile/--keyfile 指定已有证书。"
        ) from exc
    return {
        "x509": x509,
        "hashes": hashes,
        "serialization": serialization,
        "padding": padding,
        "rsa": rsa,
        "InvalidSignature": InvalidSignature,
        "ExtendedKeyUsageOID": ExtendedKeyUsageOID,
        "NameOID": NameOID,
    }


def _restrict_file_mode(path: Path) -> None:
    """在 POSIX 上把私钥文件收紧为仅属主可读写。"""
    if os.name == "nt":
        return
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def _ensure_cert_dir() -> None:
    """创建证书目录，并在 POSIX 上收紧为仅属主可访问。"""
    CERT_DIR.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        return
    try:
        os.chmod(CERT_DIR, 0o700)
    except OSError:
        pass


def _write_private_key(path: Path, key) -> None:
    """原子写入 PEM 私钥，并在 POSIX 上收紧为仅属主可读。"""
    serialization = _load_cryptography()["serialization"]
    payload = key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    tmp_path = path.with_name(f"{path.name}.tmp")
    tmp_path.write_bytes(payload)
    _restrict_file_mode(tmp_path)
    os.replace(tmp_path, path)


def _is_ip(value: str) -> bool:
    """判断字符串是否为 IP 地址。"""
    try:
        ipaddress.ip_address(value)
        return True
    except ValueError:
        return False


def _cert_window_ok(cert, now: datetime.datetime) -> bool:
    """检查证书当前处于有效期内（含尚未生效与已过期判断）。"""
    not_before = getattr(cert, "not_valid_before_utc", None)
    if not_before is None:
        not_before = cert.not_valid_before.replace(tzinfo=datetime.timezone.utc)
    not_after = getattr(cert, "not_valid_after_utc", None)
    if not_after is None:
        not_after = cert.not_valid_after.replace(tzinfo=datetime.timezone.utc)
    return not_before <= now < not_after


def _public_key_der(public_key) -> bytes:
    """把公钥编码为 DER，用于比较私钥、证书与 CA 是否匹配。"""
    lib = _load_cryptography()
    serialization = lib["serialization"]
    return public_key.public_bytes(
        serialization.Encoding.DER,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    )


def _key_matches_cert(key, cert) -> bool:
    """判断私钥与证书公钥是否匹配。"""
    try:
        return _public_key_der(key.public_key()) == _public_key_der(
            cert.public_key()
        )
    except (AttributeError, TypeError, ValueError):
        return False


def _server_cert_signed_by_ca(cert, ca_cert) -> bool:
    """校验服务器证书是否由当前 CA 私钥签发。"""
    lib = _load_cryptography()
    try:
        ca_cert.public_key().verify(
            cert.signature,
            cert.tbs_certificate_bytes,
            lib["padding"].PKCS1v15(),
            cert.signature_hash_algorithm,
        )
        return True
    except (lib["InvalidSignature"], ValueError, TypeError):
        return False


def _server_cert_covers(cert_path: Path, hosts: set[str]) -> bool:
    """检查服务器证书是否覆盖当前 IP 且处于有效期内。"""
    lib = _load_cryptography()
    x509 = lib["x509"]
    try:
        cert = x509.load_pem_x509_certificate(cert_path.read_bytes())
        san = cert.extensions.get_extension_for_class(
            x509.SubjectAlternativeName
        ).value
    except Exception:
        return False
    now = datetime.datetime.now(datetime.timezone.utc)
    if not _cert_window_ok(cert, now):
        return False
    dns_names = set(san.get_values_for_type(x509.DNSName))
    ip_names = {str(item) for item in san.get_values_for_type(x509.IPAddress)}
    required_dns = {host for host in hosts if not _is_ip(host)}
    required_ips = {host for host in hosts if _is_ip(host)}
    return required_dns <= dns_names and required_ips <= ip_names


def _server_cert_usable(
    cert_path: Path,
    key_path: Path,
    ca_cert,
    hosts: set[str],
) -> bool:
    """服务器证书需同时满足：主机覆盖、有效期、当前 CA 签发、私钥匹配。"""
    lib = _load_cryptography()
    x509 = lib["x509"]
    if not _server_cert_covers(cert_path, hosts):
        return False
    try:
        cert = x509.load_pem_x509_certificate(cert_path.read_bytes())
        key = lib["serialization"].load_pem_private_key(
            key_path.read_bytes(), password=None
        )
    except (OSError, ValueError, TypeError):
        return False
    if not _server_cert_signed_by_ca(cert, ca_cert):
        return False
    return _key_matches_cert(key, cert)


def _create_ca() -> tuple[Path, Path]:
    """创建本地根 CA；手机只需信任这一张 CA。"""
    lib = _load_cryptography()
    x509 = lib["x509"]
    rsa = lib["rsa"]
    hashes = lib["hashes"]
    NameOID = lib["NameOID"]

    key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    name = x509.Name(
        [x509.NameAttribute(NameOID.COMMON_NAME, "MathCoach Local CA")]
    )
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(minutes=5))
        .not_valid_after(now + datetime.timedelta(days=3650))
        .add_extension(
            x509.BasicConstraints(ca=True, path_length=0), critical=True
        )
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=True,
                crl_sign=True,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(
            x509.SubjectKeyIdentifier.from_public_key(key.public_key()),
            critical=False,
        )
        .sign(key, hashes.SHA256())
    )
    _ensure_cert_dir()
    ca_key_path = CERT_DIR / "ca.key"
    ca_cert_path = CERT_DIR / "ca.crt"
    _write_private_key(ca_key_path, key)
    ca_cert_path.write_bytes(cert.public_bytes(_pem_encoding()))
    return ca_key_path, ca_cert_path


def _pem_encoding():
    """返回 cryptography 的 PEM 编码枚举。"""
    lib = _load_cryptography()
    return lib["serialization"].Encoding.PEM


def _load_ca(ca_key_path: Path, ca_cert_path: Path):
    """读取已有 CA 私钥与证书。"""
    lib = _load_cryptography()
    key = lib["serialization"].load_pem_private_key(
        ca_key_path.read_bytes(), password=None
    )
    cert = lib["x509"].load_pem_x509_certificate(ca_cert_path.read_bytes())
    return key, cert


def _create_server_cert(hosts: set[str], ca_key, ca_cert) -> tuple[Path, Path]:
    """用本地 CA 签发带 IP/DNS SAN 的服务器证书。"""
    lib = _load_cryptography()
    x509 = lib["x509"]
    rsa = lib["rsa"]
    hashes = lib["hashes"]
    NameOID = lib["NameOID"]
    ExtendedKeyUsageOID = lib["ExtendedKeyUsageOID"]

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    san_entries: list = []
    for host in sorted(hosts):
        if _is_ip(host):
            san_entries.append(x509.IPAddress(ipaddress.ip_address(host)))
        else:
            san_entries.append(x509.DNSName(host))
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(
            x509.Name(
                [
                    x509.NameAttribute(
                        NameOID.COMMON_NAME, "MathCoach Local Server"
                    )
                ]
            )
        )
        .issuer_name(ca_cert.subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(minutes=5))
        .not_valid_after(now + datetime.timedelta(days=397))
        .add_extension(
            x509.BasicConstraints(ca=False, path_length=None), critical=True
        )
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                content_commitment=False,
                key_encipherment=True,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=False,
                crl_sign=False,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(
            x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]),
            critical=False,
        )
        .add_extension(
            x509.SubjectAlternativeName(san_entries), critical=False
        )
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(
                ca_key.public_key()
            ),
            critical=False,
        )
        .sign(ca_key, hashes.SHA256())
    )
    server_key_path = CERT_DIR / "server.key"
    server_cert_path = CERT_DIR / "server.crt"
    _write_private_key(server_key_path, key)
    server_cert_path.write_bytes(cert.public_bytes(_pem_encoding()))
    return server_key_path, server_cert_path


def ensure_certificates(
    hosts: set[str], certfile: Path | None, keyfile: Path | None
) -> tuple[Path, Path, Path | None]:
    """确保本地证书可用；返回服务器证书、私钥与 CA 证书路径。"""
    if certfile is not None or keyfile is not None:
        if certfile is None or keyfile is None:
            raise SystemExit("--certfile 与 --keyfile 必须同时提供")
        if not certfile.exists() or not keyfile.exists():
            raise SystemExit("指定的证书或私钥不存在")
        return certfile, keyfile, None

    _ensure_cert_dir()
    ca_key_path = CERT_DIR / "ca.key"
    ca_cert_path = CERT_DIR / "ca.crt"
    server_key_path = CERT_DIR / "server.key"
    server_cert_path = CERT_DIR / "server.crt"

    if not (ca_key_path.exists() and ca_cert_path.exists()):
        _create_ca()
    try:
        ca_key, ca_cert = _load_ca(ca_key_path, ca_cert_path)
    except (OSError, ValueError, TypeError):
        # 旧 CA 文件损坏或格式不兼容时重建，避免启动即 TLS 握手失败
        _create_ca()
        ca_key, ca_cert = _load_ca(ca_key_path, ca_cert_path)
    now = datetime.datetime.now(datetime.timezone.utc)
    # 兼容旧版目录或损坏文件：CA 过期、尚未生效或私钥与证书不匹配时重建 CA
    if not _cert_window_ok(ca_cert, now) or not _key_matches_cert(
        ca_key, ca_cert
    ):
        _create_ca()
        ca_key, ca_cert = _load_ca(ca_key_path, ca_cert_path)
    if not (server_cert_path.exists() and server_key_path.exists()) or not (
        _server_cert_usable(
            server_cert_path, server_key_path, ca_cert, hosts
        )
    ):
        _create_server_cert(hosts, ca_key, ca_cert)
    _restrict_file_mode(ca_key_path)
    _restrict_file_mode(server_key_path)
    return server_cert_path, server_key_path, ca_cert_path


def _pipe(source: socket.socket, target: socket.socket) -> None:
    """单向转发字节，直到任一端关闭。"""
    try:
        while True:
            data = source.recv(65536)
            if not data:
                break
            target.sendall(data)
    except OSError:
        pass
    finally:
        try:
            target.shutdown(socket.SHUT_WR)
        except OSError:
            pass


class _SocketReader:
    """带预读缓冲的套接字读取器，保留头部解析后多余字节。"""

    def __init__(self, sock: socket.socket) -> None:
        self._sock = sock
        self._buffer = bytearray()

    def buffered(self) -> bytes:
        """返回已预读但尚未消费的字节。"""
        return bytes(self._buffer)

    def drain(self) -> bytes:
        """取出并清空预读缓冲。"""
        data = bytes(self._buffer)
        self._buffer.clear()
        return data

    def _fill(self) -> bool:
        chunk = self._sock.recv(65536)
        if not chunk:
            return False
        self._buffer.extend(chunk)
        return True

    def read_until(self, marker: bytes, limit: int) -> bytes | None:
        """读取到标记（含标记）为止；对端关闭返回 None，超限抛 ValueError。"""
        scan_from = 0
        while True:
            index = self._buffer.find(marker, scan_from)
            if index >= 0:
                end = index + len(marker)
                data = bytes(self._buffer[:end])
                del self._buffer[:end]
                return data
            if len(self._buffer) > limit:
                raise ValueError("HTTP 头部超过长度上限")
            scan_from = max(0, len(self._buffer) - len(marker) + 1)
            if not self._fill():
                return None

    def read_some(self, size: int = 65536) -> bytes:
        """读取最多 size 字节；优先消费预读缓冲。"""
        if self._buffer:
            data = bytes(self._buffer[:size])
            del self._buffer[:size]
            return data
        return self._sock.recv(size)

    def read_exact(self, size: int) -> bytes | None:
        """读取恰好 size 字节；对端提前关闭返回 None。"""
        chunks = bytearray()
        while len(chunks) < size:
            data = self.read_some(min(65536, size - len(chunks)))
            if not data:
                return None
            chunks.extend(data)
        return bytes(chunks)


def _parse_head(raw: bytes) -> tuple[str, list[tuple[str, str]]] | None:
    """解析 HTTP 起始行与头部字段；格式不合法返回 None。"""
    text = raw.decode("latin-1")
    lines = text.split("\r\n")
    if not lines or not lines[0]:
        return None
    headers: list[tuple[str, str]] = []
    for line in lines[1:]:
        if not line:
            continue
        if ":" not in line:
            return None
        name, value = line.split(":", 1)
        headers.append((name.strip(), value.strip()))
    return lines[0], headers


def _header_get(headers: list[tuple[str, str]], name: str) -> str:
    """按名称读取首个头部值（不区分大小写）。"""
    target = name.lower()
    for key, value in headers:
        if key.lower() == target:
            return value
    return ""


def _header_remove(
    headers: list[tuple[str, str]], *names: str
) -> list[tuple[str, str]]:
    """移除指定名称的头部字段（不区分大小写）。"""
    targets = {name.lower() for name in names}
    return [
        (key, value) for key, value in headers if key.lower() not in targets
    ]


def _header_set(
    headers: list[tuple[str, str]], name: str, value: str
) -> list[tuple[str, str]]:
    """替换或追加头部字段。"""
    result = _header_remove(headers, name)
    result.append((name, value))
    return result


def _build_head(start_line: str, headers: list[tuple[str, str]]) -> bytes:
    """把起始行与头部字段序列化为字节。"""
    lines = [start_line]
    lines.extend(f"{key}: {value}" for key, value in headers)
    return ("\r\n".join(lines) + "\r\n\r\n").encode("latin-1")


def _connection_tokens(headers: list[tuple[str, str]]) -> set[str]:
    """返回 Connection 头部列出的连接级标记。"""
    raw = _header_get(headers, "connection")
    return {
        token.strip().lower() for token in raw.split(",") if token.strip()
    }


def _keep_alive(start_line: str, headers: list[tuple[str, str]]) -> bool:
    """判断客户端是否希望复用当前连接。"""
    parts = start_line.split(" ")
    version = parts[2].upper() if len(parts) >= 3 else "HTTP/1.1"
    tokens = _connection_tokens(headers)
    if "close" in tokens:
        return False
    if version == "HTTP/1.0":
        return "keep-alive" in tokens
    return True


def _is_upgrade(headers: list[tuple[str, str]]) -> bool:
    """判断请求是否要求协议升级（如 WebSocket）。"""
    if _header_get(headers, "upgrade"):
        return True
    return "upgrade" in _connection_tokens(headers)


def _accepts_gzip(value: str) -> bool:
    """解析 Accept-Encoding，判断客户端是否接受 gzip。"""
    for part in value.split(","):
        item = part.strip()
        if not item:
            continue
        pieces = item.split(";")
        token = pieces[0].strip().lower()
        if token not in {"gzip", "*"}:
            continue
        quality = 1.0
        for param in pieces[1:]:
            key, _, raw = param.strip().partition("=")
            if key.strip().lower() == "q":
                try:
                    quality = float(raw)
                except ValueError:
                    quality = 0.0
        if quality > 0:
            return True
    return False


def _is_compressible_type(content_type: str) -> bool:
    """判断响应媒体类型是否适合 gzip 压缩。"""
    media_type = content_type.split(";", 1)[0].strip().lower()
    if not media_type or media_type == "text/event-stream":
        return False
    if media_type.startswith("text/"):
        return True
    return media_type in _COMPRESSIBLE_TYPES


def _prepare_response_headers(
    method: str,
    status: int,
    request_headers: list[tuple[str, str]],
    response_headers: list[tuple[str, str]],
    length: int,
    keep_alive: bool,
) -> tuple[list[tuple[str, str]], bool]:
    """整理响应头并返回 (头部列表, 是否压缩)。"""
    headers = _header_remove(response_headers, *_HOP_BY_HOP_HEADERS)
    compressible = (
        method != "HEAD"
        and status == 200
        and not _header_get(response_headers, "content-encoding")
        and not _header_get(request_headers, "range")
        and "no-transform"
        not in _header_get(response_headers, "cache-control").lower()
        and _is_compressible_type(
            _header_get(response_headers, "content-type")
        )
    )
    if compressible:
        vary = _header_get(headers, "vary")
        if "accept-encoding" not in vary.lower():
            value = f"{vary}, Accept-Encoding" if vary else "Accept-Encoding"
            headers = _header_set(headers, "Vary", value)
    should_compress = (
        compressible
        and _MIN_COMPRESS_BYTES <= length <= _MAX_COMPRESS_BYTES
        and _accepts_gzip(_header_get(request_headers, "accept-encoding"))
    )
    headers = _header_remove(headers, "connection")
    headers.append(("Connection", "keep-alive" if keep_alive else "close"))
    return headers, should_compress


def _apply_compression(
    headers: list[tuple[str, str]],
    body: bytes,
    *,
    cache_key: str = "",
) -> tuple[list[tuple[str, str]], bytes]:
    """压缩响应体并同步内容长度、编码与校验头。"""
    compressed = _COMPRESS_CACHE.get(cache_key) if cache_key else None
    if compressed is None:
        compressed = gzip.compress(body, compresslevel=_GZIP_LEVEL, mtime=0)
        if cache_key and len(compressed) < len(body):
            _COMPRESS_CACHE.put(cache_key, compressed)
    if len(compressed) >= len(body):
        return headers, body
    updated = _header_set(headers, "Content-Encoding", "gzip")
    updated = _header_set(updated, "Content-Length", str(len(compressed)))
    updated = _header_remove(updated, "accept-ranges")
    etag = _header_get(updated, "etag")
    if etag and not etag.startswith("W/"):
        updated = _header_set(updated, "ETag", f"W/{etag}")
    return updated, compressed


def _forward_request_head(
    upstream: socket.socket,
    start_line: str,
    headers: list[tuple[str, str]],
) -> None:
    """向本地上游发送整理后的请求行与头部。"""
    forwarded = _header_remove(
        headers,
        "connection",
        "keep-alive",
        "proxy-connection",
        "expect",
        "upgrade",
    )
    forwarded.append(("Connection", "close"))
    upstream.sendall(_build_head(start_line, forwarded))


def _relay_request_body(
    reader: _SocketReader,
    upstream: socket.socket,
    headers: list[tuple[str, str]],
) -> None:
    """把客户端请求体转发给上游，支持 Content-Length 与 chunked。"""
    encoding = _header_get(headers, "transfer-encoding").lower()
    if "chunked" in encoding:
        while True:
            line = reader.read_until(b"\r\n", 8192)
            if line is None:
                raise OSError("请求体提前结束")
            upstream.sendall(line)
            size = int(line.split(b";", 1)[0].strip(), 16)
            if size == 0:
                while True:
                    trailer = reader.read_until(b"\r\n", 8192)
                    if trailer is None:
                        raise OSError("请求体提前结束")
                    upstream.sendall(trailer)
                    if trailer == b"\r\n":
                        return
            remaining = size + 2
            while remaining > 0:
                data = reader.read_some(min(remaining, 65536))
                if not data:
                    raise OSError("请求体提前结束")
                upstream.sendall(data)
                remaining -= len(data)
    length_text = _header_get(headers, "content-length")
    if not length_text:
        return
    remaining = int(length_text)
    while remaining > 0:
        data = reader.read_some(min(remaining, 65536))
        if not data:
            raise OSError("请求体提前结束")
        upstream.sendall(data)
        remaining -= len(data)


def _read_response(
    reader: _SocketReader,
) -> tuple[str, int, list[tuple[str, str]]] | None:
    """读取上游响应头，跳过 100 系列中间响应。"""
    while True:
        raw = reader.read_until(b"\r\n\r\n", _MAX_HEADER_BYTES)
        if raw is None:
            return None
        parsed = _parse_head(raw)
        if parsed is None:
            raise ValueError("上游响应头格式无效")
        start_line, headers = parsed
        parts = start_line.split(" ", 2)
        if len(parts) < 2 or not parts[1].isdigit():
            raise ValueError("上游状态行格式无效")
        status = int(parts[1])
        if 100 <= status < 200 and status != 101:
            continue
        return start_line, status, headers


def _stream_response(
    tls: socket.socket,
    reader: _SocketReader,
    start_line: str,
    headers: list[tuple[str, str]],
) -> None:
    """原样转发无长度或 chunked 的响应，并结束当前连接。"""
    forwarded = [
        (key, value)
        for key, value in headers
        if key.lower() not in {"connection", "keep-alive"}
    ]
    forwarded.append(("Connection", "close"))
    tls.sendall(_build_head(start_line, forwarded))
    pending = reader.drain()
    if pending:
        tls.sendall(pending)
    while True:
        data = reader.read_some(65536)
        if not data:
            return
        tls.sendall(data)


def _relay_response(
    tls: socket.socket,
    reader: _SocketReader,
    method: str,
    request_headers: list[tuple[str, str]],
    start_line: str,
    status: int,
    headers: list[tuple[str, str]],
    keep_alive: bool,
) -> bool:
    """转发上游响应；返回是否保持客户端连接。"""
    length_text = _header_get(headers, "content-length")
    chunked = "chunked" in _header_get(
        headers, "transfer-encoding"
    ).lower()
    no_body = method == "HEAD" or status in (204, 304) or status < 200
    if chunked or (not length_text and not no_body):
        _stream_response(tls, reader, start_line, headers)
        return False
    length = int(length_text) if length_text and not no_body else 0
    prepared, should_compress = _prepare_response_headers(
        method, status, request_headers, headers, length, keep_alive
    )
    if length > _MAX_COMPRESS_BYTES:
        tls.sendall(_build_head(start_line, prepared))
        remaining = length
        while remaining > 0:
            data = reader.read_some(min(remaining, 65536))
            if not data:
                raise OSError("上游响应体提前结束")
            tls.sendall(data)
            remaining -= len(data)
        return keep_alive
    body = b""
    if length > 0:
        body = reader.read_exact(length)
        if body is None:
            raise OSError("上游响应体提前结束")
    if should_compress:
        etag = _header_get(headers, "etag")
        cache_key = (
            f"{etag}|{_header_get(headers, 'content-type')}|{length}"
            if etag
            else ""
        )
        prepared, body = _apply_compression(
            prepared, body, cache_key=cache_key
        )
    tls.sendall(_build_head(start_line, prepared))
    if body:
        tls.sendall(body)
    return keep_alive


def _tunnel(tls: socket.socket, upstream_port: int, pending: bytes) -> None:
    """升级连接（如 WebSocket）转为双向原始字节转发。"""
    upstream = socket.create_connection(
        ("127.0.0.1", upstream_port), timeout=_UPSTREAM_TIMEOUT_S
    )
    try:
        if pending:
            upstream.sendall(pending)
        tls.settimeout(None)
        upstream.settimeout(None)
        upload = threading.Thread(
            target=_pipe, args=(tls, upstream), daemon=True
        )
        download = threading.Thread(
            target=_pipe, args=(upstream, tls), daemon=True
        )
        upload.start()
        download.start()
        upload.join()
        download.join()
    finally:
        try:
            upstream.close()
        except OSError:
            pass


def _serve_http(tls: socket.socket, upstream_port: int) -> None:
    """在 TLS 连接上顺序处理一个或多个 HTTP 请求。"""
    reader = _SocketReader(tls)
    while True:
        try:
            raw_head = reader.read_until(b"\r\n\r\n", _MAX_HEADER_BYTES)
        except (OSError, ValueError):
            return
        if raw_head is None:
            return
        parsed = _parse_head(raw_head)
        if parsed is None:
            return
        start_line, headers = parsed
        parts = start_line.split(" ")
        if len(parts) < 2:
            return
        method = parts[0].upper()
        if _is_upgrade(headers):
            _tunnel(tls, upstream_port, raw_head + reader.drain())
            return
        keep_alive = _keep_alive(start_line, headers)
        upstream = socket.create_connection(
            ("127.0.0.1", upstream_port), timeout=_UPSTREAM_TIMEOUT_S
        )
        upstream.settimeout(_UPSTREAM_TIMEOUT_S)
        try:
            if _header_get(headers, "expect").lower() == "100-continue":
                tls.sendall(b"HTTP/1.1 100 Continue\r\n\r\n")
            _forward_request_head(upstream, start_line, headers)
            _relay_request_body(reader, upstream, headers)
            upstream_reader = _SocketReader(upstream)
            response = _read_response(upstream_reader)
            if response is None:
                return
            status_line, status, response_headers = response
            keep_alive = _relay_response(
                tls,
                upstream_reader,
                method,
                headers,
                status_line,
                status,
                response_headers,
                keep_alive,
            )
        finally:
            try:
                upstream.close()
            except OSError:
                pass
        if not keep_alive:
            return


def _handle_client(
    client: socket.socket, context: ssl.SSLContext, upstream_port: int
) -> None:
    """完成 TLS 握手并在连接上处理 HTTP 请求与协议升级。"""
    tls = None
    try:
        client.settimeout(15)
        tls = context.wrap_socket(client, server_side=True)
        tls.settimeout(_IDLE_TIMEOUT_S)
        _serve_http(tls, upstream_port)
    except (OSError, ssl.SSLError, ValueError):
        pass
    finally:
        for sock in (tls, client):
            if sock is not None:
                try:
                    sock.close()
                except OSError:
                    pass


def _serve(
    context: ssl.SSLContext,
    bind: str,
    port: int,
    upstream_port: int,
    child: subprocess.Popen[bytes],
) -> None:
    """接受 TLS 连接，直到 Streamlit 退出或用户中断。"""
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind((bind, port))
    server.listen(64)
    server.settimeout(1.0)
    try:
        while child.poll() is None:
            try:
                client, _ = server.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            threading.Thread(
                target=_handle_client,
                args=(client, context, upstream_port),
                daemon=True,
            ).start()
    finally:
        server.close()


def main(argv: list[str] | None = None) -> int:
    """生成/加载证书、启动 Streamlit 与 HTTPS 代理。"""
    configure_utf8_stdio()
    parser = argparse.ArgumentParser(
        description="以 HTTPS 局域网模式启动 MathCoach，供移动壳访问"
    )
    parser.add_argument(
        "--port", type=int, default=DEFAULT_HTTPS_PORT,
        help="HTTPS 监听端口，默认 8443",
    )
    parser.add_argument(
        "--upstream-port", type=int, default=DEFAULT_UPSTREAM_PORT,
        help="Streamlit 本地端口，默认 8501",
    )
    parser.add_argument(
        "--bind", default=DEFAULT_BIND,
        help="HTTPS 监听地址，默认 0.0.0.0；仅本机测试可用 127.0.0.1",
    )
    parser.add_argument(
        "--extra-host",
        action="append",
        default=[],
        metavar="HOST",
        help=(
            "额外写入证书 SAN 的主机名或 IP，可重复；"
            "多网卡或离线局域网时指定需覆盖的地址"
        ),
    )
    parser.add_argument("--certfile", type=Path, help="自定义服务器证书 PEM")
    parser.add_argument("--keyfile", type=Path, help="自定义服务器私钥 PEM")
    parser.add_argument(
        "--dry-run", action="store_true", help="只准备证书并打印地址"
    )
    args = parser.parse_args(argv)

    if args.port == args.upstream_port:
        print("HTTPS 端口与 Streamlit 端口不能相同", file=sys.stderr)
        return 2
    if not port_available(args.bind, args.port):
        print(
            f"HTTPS 端口 {args.port} 已被占用，请换一个端口",
            file=sys.stderr,
        )
        return 2
    if not port_available("127.0.0.1", args.upstream_port):
        print(
            f"Streamlit 端口 {args.upstream_port} 已被占用，请换一个端口",
            file=sys.stderr,
        )
        return 2

    extra_hosts = sorted(
        {item.strip() for item in args.extra_host if item.strip()}
    )
    invalid_hosts = [host for host in extra_hosts if not _valid_host(host)]
    if invalid_hosts:
        print(
            f"无效的 --extra-host：{invalid_hosts[0]}；请填写主机名或 IP 地址",
            file=sys.stderr,
        )
        return 2

    ip = lan_ip()
    hosts = {"localhost", "127.0.0.1", "10.0.2.2", ip, *extra_hosts}
    cert_path, key_path, ca_path = ensure_certificates(
        hosts, args.certfile, args.keyfile
    )

    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(str(cert_path), str(key_path))

    print("MathCoach 移动端 HTTPS 调试服务")
    print(f"  手机 / 平板：     https://{ip}:{args.port}")
    print(f"  Android 模拟器：  https://10.0.2.2:{args.port}")
    print(f"  iOS 模拟器：      https://127.0.0.1:{args.port}")
    for extra in extra_hosts:
        display = f"[{extra}]" if ":" in extra else extra
        print(f"  额外主机：        https://{display}:{args.port}")
    print(f"  服务器证书：      {cert_path}")
    print(f"  私钥：            {key_path}")
    if ca_path is not None:
        print(f"  本地 CA：         {ca_path}")
        print("")
        print("首次使用请把 CA 安装到手机并设为受信任：")
        print("  Android：设置 → 安全 → 加密与凭据 → 安装证书 → CA 证书")
        print("           （仅 debug 壳信任用户 CA；release 请用公网证书）")
        print("  iOS：将 ca.crt 发送到设备 → 安装描述文件 →")
        print("       设置 → 通用 → 关于 → 证书信任设置 → 启用完全信任")
    print("")
    print("提示：")
    print("  1. 手机与电脑必须处于同一可信局域网。")
    print("  2. 局域网只暴露 HTTPS 8443；Streamlit 仅在 127.0.0.1 上监听。")
    print("  3. Streamlit 没有登录鉴权；不要做公网端口映射。")
    print("  4. 文本类 HTTP 响应自动 gzip 压缩；WebSocket 等升级连接保持原始转发。")
    print("  5. 停止服务请按 Ctrl+C。")
    print("")

    if args.dry_run:
        return 0

    command = [
        sys.executable,
        "-m",
        "streamlit",
        "run",
        str(ROOT / "app.py"),
        "--server.address=127.0.0.1",
        f"--server.port={args.upstream_port}",
        "--server.headless=true",
        "--browser.gatherUsageStats=false",
    ]
    child = subprocess.Popen(command, cwd=ROOT)
    try:
        _serve(context, args.bind, args.port, args.upstream_port, child)
    except KeyboardInterrupt:
        pass
    finally:
        if child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                child.kill()
    return child.returncode or 0


if __name__ == "__main__":
    raise SystemExit(main())
