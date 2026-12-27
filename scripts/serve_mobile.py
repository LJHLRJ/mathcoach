#!/usr/bin/env python3
"""以 HTTPS 局域网模式启动 MathCoach，供手机壳连接。

结构：
    手机 --HTTPS(8443)--> 本脚本 TLS 代理 --HTTP(127.0.0.1:8501)--> Streamlit

Streamlit 只监听回环地址，局域网只暴露 TLS 终止端口；手机壳只接受 https。
本地证书由 ``cryptography`` 生成，保存在 ``mobile/certs/``（已 gitignore）。
仅在可信局域网使用；Streamlit 本身没有登录鉴权，不要暴露到公网。
"""
from __future__ import annotations

import argparse
import datetime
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


def _handle_client(
    client: socket.socket, context: ssl.SSLContext, upstream_port: int
) -> None:
    """完成 TLS 握手并把明文流量转发到回环地址上的 Streamlit。"""
    upstream = None
    tls = None
    try:
        client.settimeout(15)
        tls = context.wrap_socket(client, server_side=True)
        tls.settimeout(None)
        upstream = socket.create_connection(
            ("127.0.0.1", upstream_port), timeout=10
        )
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
    except (OSError, ssl.SSLError):
        pass
    finally:
        for sock in (tls, upstream, client):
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
    print("  4. 停止服务请按 Ctrl+C。")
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
