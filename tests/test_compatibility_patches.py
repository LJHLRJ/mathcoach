"""跨环境兼容性补丁回归：控制台编码、代理、证书、数据版本与旧版引擎回退。"""
from __future__ import annotations

import datetime
import http.server
import importlib.util
import os
import socket
import sqlite3
import ssl
import subprocess
import sys
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _load_script(name: str):
    """按文件路径加载 scripts/ 下的脚本模块。"""
    path = ROOT / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"_compat_{name}", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _non_utf8_env() -> dict[str, str]:
    """构造强制 cp1252 输出编码的子进程环境。"""
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "cp1252"
    env["PYTHONUTF8"] = "0"
    return env


@pytest.mark.parametrize(
    "command",
    [
        [sys.executable, "scripts/serve_mobile.py", "--help"],
        [sys.executable, "scripts/collect_android_bg_metrics.py", "--help"],
        [sys.executable, "-m", "mathcoach.optimization", "--help"],
        [
            sys.executable,
            "-c",
            "import sys; from mathcoach.optimization.service import main; "
            "sys.exit(main(['--help']))",
        ],
    ],
)
def test_cli_help_output_works_under_non_utf8_locale(command):
    """cp1252 等非 UTF-8 控制台/重定向下中文帮助输出不再抛编码错误。"""
    completed = subprocess.run(
        command,
        cwd=ROOT,
        env=_non_utf8_env(),
        capture_output=True,
        timeout=60,
        check=False,
    )

    assert completed.returncode == 0, completed.stderr.decode(
        "utf-8", "replace"
    )
    assert completed.stdout.strip()


def test_desktop_health_check_bypasses_http_proxy(monkeypatch):
    """配置 HTTP_PROXY 时桌面启动器仍能直连本地健康检查。"""
    launch_desktop = _load_script("launch_desktop")

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"ok")

        def log_message(self, *args):
            return None

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    class FakeProcess:
        def poll(self):
            return None

    for key in ("http_proxy", "HTTP_PROXY", "https_proxy", "HTTPS_PROXY"):
        monkeypatch.setenv(key, "http://127.0.0.1:9")
    monkeypatch.delenv("no_proxy", raising=False)
    monkeypatch.delenv("NO_PROXY", raising=False)
    monkeypatch.setattr(launch_desktop, "HEALTH_TIMEOUT_S", 3.0)
    try:
        launch_desktop.wait_for_health(
            server.server_address[1], FakeProcess()
        )
    finally:
        server.shutdown()
        server.server_close()


def test_default_service_runner_replaces_undecodable_output():
    """本地化系统命令输出含非当前编码字节时不抛 UnicodeDecodeError。"""
    from mathcoach.optimization import platform_service

    completed = platform_service._default_runner(
        [
            sys.executable,
            "-c",
            "import sys; sys.stdout.buffer.write(b'ok\\x81\\xff')",
        ]
    )

    assert completed.returncode == 0
    assert completed.stdout.startswith("ok")


def _legacy_db_version_table(path: Path, value: str) -> None:
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE schema_version (version INTEGER NOT NULL)")
        conn.execute("INSERT INTO schema_version(version) VALUES (?)", (value,))


def test_corrupted_schema_version_raises_clean_runtime_error(tmp_path):
    """schema_version 记录损坏时给出可读错误，而不是 TypeError/KeyError。"""
    from mathcoach.memory.sqlite_repo import SQLiteRepository

    path = tmp_path / "corrupted.db"
    _legacy_db_version_table(path, "not-a-number")

    with pytest.raises(RuntimeError, match="数据库版本记录无效"):
        SQLiteRepository(path)


def test_corrupted_schema_version_maps_to_first_run_error(tmp_path):
    """损坏版本记录经首次启动初始化转换为面向用户的 FirstRunError。"""
    from mathcoach.domain.models import Consent
    from mathcoach.ui.first_run import FirstRunError, initialize_repository

    path = tmp_path / "corrupted-first-run.db"
    _legacy_db_version_table(path, "not-a-number")

    with pytest.raises(FirstRunError, match="无法初始化本地数据库"):
        initialize_repository(
            Consent(memory=True, mistake_book=True), path
        )


def test_newer_schema_version_is_rejected(tmp_path):
    """高于当前应用的数据库版本仍被明确拒绝。"""
    from mathcoach.memory.sqlite_repo import SCHEMA_VERSION, SQLiteRepository

    path = tmp_path / "future.db"
    _legacy_db_version_table(path, str(SCHEMA_VERSION + 1))

    with pytest.raises(RuntimeError, match="高于当前版本"):
        SQLiteRepository(path)


def test_legacy_v2_database_migrates_and_preserves_learning_data(tmp_path):
    """旧版 v2 数据库升级到 v5 后历史收据/错题可读且掌握度历史可用。"""
    from mathcoach.domain.models import (
        ErrorType,
        ExerciseKind,
        Independence,
        ReviewState,
        Stage,
    )
    from mathcoach.memory import sqlite_repo
    from mathcoach.memory.sqlite_repo import SCHEMA_VERSION, SQLiteRepository

    path = tmp_path / "legacy_v2.db"
    now_text = "2026-11-01T00:00:00+00:00"
    with sqlite3.connect(path) as conn:
        for statement in sqlite_repo._SCHEMA:
            conn.execute(statement)
        conn.execute("INSERT INTO schema_version(version) VALUES (1)")
        for statement in sqlite_repo._MIGRATIONS[2]:
            conn.execute(statement)
        conn.execute("UPDATE schema_version SET version = 2")
        conn.execute(
            """
            INSERT INTO receipts(
                id, exercise_id, card_id, stage, course, exercise_type,
                duration_s, max_hint_level, restatement_quality, goal,
                independence, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "r-old",
                "ex-old",
                "hs-old",
                Stage.HIGH_SCHOOL.value,
                "函数与导数",
                ExerciseKind.CHOICE.value,
                30,
                1,
                None,
                "旧版学习目标",
                Independence.INDEPENDENT.value,
                now_text,
            ),
        )
        conn.execute(
            """
            INSERT INTO mistakes(
                id, exercise_id, card_id, stage, course, exercise_type,
                stem, user_answer, correct_answer, error_type,
                max_hint_level, created_at, review_state, review_count,
                consecutive_correct, receipt_ids, exercise_snapshot
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "m-old",
                "ex-old-mistake",
                "hs-old",
                Stage.HIGH_SCHOOL.value,
                "函数与导数",
                ExerciseKind.CHOICE.value,
                "旧题干",
                "A",
                "B",
                ErrorType.CONCEPT.value,
                1,
                now_text,
                ReviewState.UNREVIEWED.value,
                0,
                0,
                "r-old",
                "{}",
            ),
        )
        conn.execute(
            """
            INSERT INTO review_queue(mistake_id, due_at, completed)
            VALUES ('m-old', '2026-11-02T00:00:00+00:00', 0)
            """
        )

    repository = SQLiteRepository(path)
    try:
        with sqlite3.connect(path) as conn:
            version = conn.execute(
                "SELECT version FROM schema_version"
            ).fetchone()[0]
            tables = {
                row[0]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
        receipts = repository.list_receipts(limit=None)
        mistakes = repository.list_mistakes(limit=None)
        items = repository.list_review_items()
        repository.set_mastery(
            "hs-old",
            0.7,
            datetime.datetime(2026, 11, 3, tzinfo=datetime.timezone.utc),
        )
        history = repository.list_mastery_history("hs-old")

        assert version == SCHEMA_VERSION
        assert {"mastery", "mastery_history", "active_session"} <= tables
        assert [item.id for item in receipts] == ["r-old"]
        assert receipts[0].course == "函数与导数"
        assert [item.id for item in mistakes] == ["m-old"]
        assert mistakes[0].error_type is ErrorType.CONCEPT
        assert items and items[0].mistake.id == "m-old"
        assert [round(item.probability, 2) for item in history] == [0.7]
    finally:
        repository.close()


def test_celebration_iframe_has_legacy_offset_fallback():
    """庆祝 iframe 同时提供 top/left/right/bottom 回退，兼容不支持 inset 的旧 WebKit。"""
    from mathcoach.ui import motion

    style = motion.CELEBRATION_IFRAME.split('style="', 1)[1]
    assert "top:0" in style and "left:0" in style
    assert "right:0" in style and "bottom:0" in style
    assert style.index("top:0") < style.index("inset:0")


def test_windows_installer_declares_minimum_windows_version():
    """Windows 安装器声明最低 Windows 10，避免安装到不受支持的系统。"""
    text = (ROOT / "scripts" / "installer" / "MathCoach.iss").read_text(
        encoding="utf-8"
    )
    assert "MinVersion=10.0" in text


class _OfflineSocket:
    """模拟无默认路由时 UDP 连接失败的本机套接字。"""

    def __init__(self, *args, **kwargs):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def connect(self, address):
        raise OSError("offline")


def test_lan_ip_falls_back_to_hostname_when_offline(monkeypatch):
    """离线局域网无法连接 8.8.8.8 时回退到主机名解析出的局域网 IP。"""
    serve_mobile = _load_script("serve_mobile")
    monkeypatch.setattr(serve_mobile.socket, "socket", _OfflineSocket)
    monkeypatch.setattr(serve_mobile.socket, "gethostname", lambda: "lan-pc")
    monkeypatch.setattr(
        serve_mobile.socket,
        "getaddrinfo",
        lambda *args, **kwargs: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 0)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.168.31.88", 0)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("169.254.10.2", 0)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.168.31.88", 0)),
        ],
    )

    assert serve_mobile._candidate_lan_ips() == ["192.168.31.88"]
    assert serve_mobile.lan_ip() == "192.168.31.88"


def test_lan_ip_falls_back_to_loopback_when_no_network(monkeypatch):
    """完全无网络时回退 127.0.0.1 而不是崩溃。"""
    serve_mobile = _load_script("serve_mobile")
    monkeypatch.setattr(serve_mobile.socket, "socket", _OfflineSocket)
    monkeypatch.setattr(serve_mobile.socket, "gethostname", lambda: "lan-pc")
    monkeypatch.setattr(
        serve_mobile.socket,
        "getaddrinfo",
        lambda *args, **kwargs: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 0))
        ],
    )

    assert serve_mobile.lan_ip() == "127.0.0.1"


def test_extra_host_validation_and_invalid_cli_host(monkeypatch, capsys):
    """--extra-host 仅接受合法主机名/IP，非法值在写证书前拒绝。"""
    serve_mobile = _load_script("serve_mobile")

    assert serve_mobile._valid_host("192.168.31.88") is True
    assert serve_mobile._valid_host("study.local") is True
    assert serve_mobile._valid_host("fe80::1") is True
    for invalid in ("", "http://host", "bad host", "a..b", "-bad.local"):
        assert serve_mobile._valid_host(invalid) is False

    monkeypatch.setattr(serve_mobile, "port_available", lambda *a: True)
    assert (
        serve_mobile.main(
            [
                "--port",
                "18443",
                "--upstream-port",
                "18501",
                "--extra-host",
                "bad host",
                "--dry-run",
            ]
        )
        == 2
    )
    assert "无效的 --extra-host" in capsys.readouterr().err


def test_https_certificates_cover_hosts_and_handshake(tmp_path, monkeypatch):
    """本地 CA/服务器证书覆盖 SAN、TLS 1.2+ 且仅信任该 CA 可完成握手。"""
    pytest.importorskip("cryptography")
    serve_mobile = _load_script("serve_mobile")
    monkeypatch.setattr(serve_mobile, "CERT_DIR", tmp_path / "certs")
    hosts = {"localhost", "127.0.0.1", "192.168.31.88"}

    cert_path, key_path, ca_path = serve_mobile.ensure_certificates(
        hosts, None, None
    )

    assert ca_path is not None and cert_path.exists() and key_path.exists()
    server_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_context.minimum_version = ssl.TLSVersion.TLSv1_2
    server_context.load_cert_chain(str(cert_path), str(key_path))
    client_context = ssl.create_default_context(cafile=str(ca_path))
    failures: list[BaseException] = []

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        port = listener.getsockname()[1]

        def serve() -> None:
            try:
                conn, _ = listener.accept()
                with server_context.wrap_socket(
                    conn, server_side=True
                ) as tls:
                    assert tls.recv(16) == b"ping"
                    tls.sendall(b"ok")
            except BaseException as exc:  # 记录线程内失败供断言
                failures.append(exc)

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        with socket.create_connection(("127.0.0.1", port), timeout=5) as raw:
            with client_context.wrap_socket(
                raw, server_hostname="127.0.0.1"
            ) as client:
                client.sendall(b"ping")
                assert client.recv(16) == b"ok"
                assert client.version() in ("TLSv1.2", "TLSv1.3")
        thread.join(timeout=5)

    assert not failures
    assert serve_mobile._server_cert_covers(cert_path, hosts)
    assert not serve_mobile._server_cert_covers(
        cert_path, hosts | {"10.9.8.7"}
    )


def test_ensure_certificates_recovers_when_ca_is_replaced_or_corrupted(
    tmp_path, monkeypatch
):
    """CA 丢失/损坏后会重建 CA 并重签服务器证书，避免旧证书链失效。"""
    x509 = pytest.importorskip("cryptography.x509")
    serve_mobile = _load_script("serve_mobile")
    monkeypatch.setattr(serve_mobile, "CERT_DIR", tmp_path / "certs")
    hosts = {"localhost", "127.0.0.1"}
    cert_path, key_path, ca_path = serve_mobile.ensure_certificates(
        hosts, None, None
    )
    first_server = cert_path.read_bytes()
    assert ca_path is not None
    ca_path.unlink()
    (ca_path.parent / "ca.key").unlink()

    cert_path, key_path, ca_path = serve_mobile.ensure_certificates(
        hosts, None, None
    )
    server_cert = x509.load_pem_x509_certificate(cert_path.read_bytes())
    ca_cert = x509.load_pem_x509_certificate(ca_path.read_bytes())

    assert cert_path.read_bytes() != first_server
    assert serve_mobile._server_cert_signed_by_ca(server_cert, ca_cert)
    assert serve_mobile._server_cert_usable(
        cert_path, key_path, ca_cert, hosts
    )

    # CA 文件损坏（非合法 PEM）时同样自动恢复
    (ca_path.parent / "ca.key").write_bytes(b"broken-key")
    cert_path, key_path, ca_path = serve_mobile.ensure_certificates(
        hosts, None, None
    )
    server_cert = x509.load_pem_x509_certificate(cert_path.read_bytes())
    ca_cert = x509.load_pem_x509_certificate(ca_path.read_bytes())
    assert serve_mobile._server_cert_signed_by_ca(server_cert, ca_cert)


def test_ensure_certificates_expands_san_for_extra_hosts(tmp_path, monkeypatch):
    """新增额外主机时服务器证书重新签发并覆盖全部 SAN。"""
    pytest.importorskip("cryptography")
    serve_mobile = _load_script("serve_mobile")
    monkeypatch.setattr(serve_mobile, "CERT_DIR", tmp_path / "certs")
    base_hosts = {"localhost", "127.0.0.1"}
    cert_path, _, _ = serve_mobile.ensure_certificates(
        base_hosts, None, None
    )
    first_server = cert_path.read_bytes()
    expanded = base_hosts | {"192.168.50.7", "study.local"}

    cert_path, _, _ = serve_mobile.ensure_certificates(
        expanded, None, None
    )

    assert cert_path.read_bytes() != first_server
    assert serve_mobile._server_cert_covers(cert_path, expanded)


def test_certificate_validity_window_checks_both_bounds(tmp_path, monkeypatch):
    """证书有效期判断同时覆盖尚未生效与已过期。"""
    x509 = pytest.importorskip("cryptography.x509")
    serve_mobile = _load_script("serve_mobile")
    monkeypatch.setattr(serve_mobile, "CERT_DIR", tmp_path / "certs")
    _, _, ca_path = serve_mobile.ensure_certificates(
        {"localhost", "127.0.0.1"}, None, None
    )
    cert = x509.load_pem_x509_certificate(ca_path.read_bytes())
    now = datetime.datetime.now(datetime.timezone.utc)

    assert serve_mobile._cert_window_ok(cert, now) is True
    assert serve_mobile._cert_window_ok(
        cert, now - datetime.timedelta(days=1)
    ) is False
    assert serve_mobile._cert_window_ok(
        cert, now + datetime.timedelta(days=5000)
    ) is False
