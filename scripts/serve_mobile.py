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


def lan_ip() -> str:
    """获取本机在局域网中的 IPv4 地址；失败时回退 127.0.0.1。"""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        try:
            sock.connect(("8.8.8.8", 80))
            return sock.getsockname()[0]
        except OSError:
            return "127.0.0.1"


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
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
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
        "rsa": rsa,
        "ExtendedKeyUsageOID": ExtendedKeyUsageOID,
        "NameOID": NameOID,
    }


def _write_private_key(path: Path, key) -> None:
    """写入 PEM 私钥。"""
    serialization = _load_cryptography()["serialization"]
    path.write_bytes(
        key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        )
    )


def _is_ip(value: str) -> bool:
    """判断字符串是否为 IP 地址。"""
    try:
        ipaddress.ip_address(value)
        return True
    except ValueError:
        return False


def _server_cert_covers(cert_path: Path, hosts: set[str]) -> bool:
    """检查服务器证书是否覆盖当前 IP 且未过期。"""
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
    expires = getattr(cert, "not_valid_after_utc", None)
    if expires is None:
        expires = cert.not_valid_after.replace(tzinfo=datetime.timezone.utc)
    if expires <= now:
        return False
    dns_names = set(san.get_values_for_type(x509.DNSName))
    ip_names = {str(item) for item in san.get_values_for_type(x509.IPAddress)}
    required_dns = {host for host in hosts if not _is_ip(host)}
    required_ips = {host for host in hosts if _is_ip(host)}
    return required_dns <= dns_names and required_ips <= ip_names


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
    CERT_DIR.mkdir(parents=True, exist_ok=True)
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

    CERT_DIR.mkdir(parents=True, exist_ok=True)
    ca_key_path = CERT_DIR / "ca.key"
    ca_cert_path = CERT_DIR / "ca.crt"
    server_key_path = CERT_DIR / "server.key"
    server_cert_path = CERT_DIR / "server.crt"

    if not (ca_key_path.exists() and ca_cert_path.exists()):
        _create_ca()
    ca_key, ca_cert = _load_ca(ca_key_path, ca_cert_path)
    if not (server_cert_path.exists() and server_key_path.exists()) or not (
        _server_cert_covers(server_cert_path, hosts)
    ):
        _create_server_cert(hosts, ca_key, ca_cert)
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


def main() -> int:
    """生成/加载证书、启动 Streamlit 与 HTTPS 代理。"""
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
    parser.add_argument("--certfile", type=Path, help="自定义服务器证书 PEM")
    parser.add_argument("--keyfile", type=Path, help="自定义服务器私钥 PEM")
    parser.add_argument(
        "--dry-run", action="store_true", help="只准备证书并打印地址"
    )
    args = parser.parse_args()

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

    ip = lan_ip()
    hosts = {"localhost", "127.0.0.1", "10.0.2.2", ip}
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
