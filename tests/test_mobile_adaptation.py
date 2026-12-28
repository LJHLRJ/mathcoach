"""移动端适配静态契约与局域网 HTTPS 代理压缩回归。"""
from __future__ import annotations

import gzip
import http.client
import http.server
import importlib.util
import plistlib
import socket
import ssl
import sys
import threading
import xml.etree.ElementTree as ET
from collections.abc import Generator
from pathlib import Path

import pytest

from mathcoach.ui import motion, theme

ROOT = Path(__file__).resolve().parents[1]
ANDROID_SRC = ROOT / "mobile/android/app/src/main"
ANDROID_JAVA = ANDROID_SRC / "java/com/mathcoach/mobile"
IOS = ROOT / "mobile/ios/MathCoachShell"
ANDROID_NS = "{http://schemas.android.com/apk/res/android}"
LARGE_TEXT = ("移动端静态资源压缩验证 " * 400).encode("utf-8")


def _load_serve_mobile():
    """按文件路径加载 scripts/serve_mobile.py。"""
    path = ROOT / "scripts" / "serve_mobile.py"
    spec = importlib.util.spec_from_file_location(
        "_mobile_adaptation_proxy", path
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_theme_css_covers_mobile_breakpoints_and_touch_rules():
    """主题 CSS 覆盖 320–768px 断点、粗指针触控尺寸、安全区与溢出保护。"""
    css = theme.THEME_CSS

    for token in (
        "@media (max-width: 768px)",
        "@media (max-width: 360px)",
        "@media (pointer: coarse)",
        "@media (hover: none)",
        "orientation: landscape",
        "env(safe-area-inset-left)",
        "env(safe-area-inset-right)",
        "env(safe-area-inset-bottom)",
        "env(safe-area-inset-top)",
        "touch-action: manipulation",
        "-webkit-text-size-adjust: 100%",
        "min-height: 2.75rem",
        "font-size: 16px !important",
        "overflow-x: auto",
        "-webkit-tap-highlight-color",
        "flex-wrap: wrap !important",
        '[data-testid="stSelectbox"] button[aria-label="Open"]',
        '[data-testid="stTextInputRootElement"] button',
        'button[aria-label^="Help for"]',
        '[data-testid="stNumberInputStepDown"]',
        '[data-testid="stNumberInputStepUp"]',
        "::after",
    ):
        assert token in css, token
    assert css.lower().count("<script") == 0
    assert "http://" not in css.lower()
    assert "https://" not in css.lower()


def test_motion_css_disables_sticky_hover_on_touch_devices():
    """触摸设备无悬停能力时不保留按钮上移与阴影悬停态。"""
    css = motion.MICRO_INTERACTIONS_CSS

    assert "@media (hover: none)" in css
    assert "prefers-reduced-motion" in css
    assert "transform: none" in css


def test_android_shell_supports_file_chooser_and_layout_changes():
    """Android 壳补齐文件选择上传、横竖屏不重建与无新增权限。"""
    activity = _read(ANDROID_JAVA / "MainActivity.java")
    manifest_text = _read(ANDROID_SRC / "AndroidManifest.xml")
    strings = _read(ANDROID_SRC / "res/values/strings.xml")

    for token in (
        "onShowFileChooser",
        "FileChooserParams.parseResult",
        "onActivityResult",
        "ACTION_OPEN_DOCUMENT",
        "EXTRA_ALLOW_MULTIPLE",
        "setAllowContentAccess(true)",
        "setAllowFileAccess(false)",
        "file_picker_unavailable",
    ):
        assert token in activity, token
    assert "file_picker_unavailable" in strings

    root = ET.fromstring(manifest_text)
    permissions = {
        element.attrib.get(f"{ANDROID_NS}name")
        for element in root.findall("uses-permission")
    }
    assert permissions == {"android.permission.INTERNET"}
    activity_node = root.find("application/activity")
    assert activity_node is not None
    config_changes = activity_node.attrib.get(
        f"{ANDROID_NS}configChanges", ""
    )
    for flag in ("orientation", "screenSize", "screenLayout", "smallestScreenSize"):
        assert flag in config_changes
    assert (
        activity_node.attrib.get(f"{ANDROID_NS}windowSoftInputMode")
        == "adjustResize"
    )


def test_ios_shell_supports_file_chooser_and_keyboard_dismiss():
    """iOS 壳补齐文档选择上传、交互式收起键盘与既有 ATS/后台约束。"""
    controller = _read(IOS / "WebViewController.swift")
    plist = plistlib.loads((IOS / "Info.plist").read_bytes())

    for token in (
        "import UniformTypeIdentifiers",
        "runOpenPanelWith",
        "UIDocumentPickerViewController",
        "forOpeningContentTypes: [.item]",
        "asCopy: true",
        "allowsMultipleSelection",
        "UIDocumentPickerDelegate",
        "documentPickerWasCancelled",
        "keyboardDismissMode = .interactive",
    ):
        assert token in controller, token
    assert "NSAppTransportSecurity" not in plist
    assert plist["UIBackgroundModes"] == ["fetch"]


def test_accepts_gzip_parsing_handles_quality_and_wildcards():
    """Accept-Encoding 解析遵循 q 值与通配符。"""
    serve_mobile = _load_serve_mobile()

    assert serve_mobile._accepts_gzip("gzip, deflate, br") is True
    assert serve_mobile._accepts_gzip("br;q=1.0, gzip;q=0.5") is True
    assert serve_mobile._accepts_gzip("gzip;q=0") is False
    assert serve_mobile._accepts_gzip("br, deflate") is False
    assert serve_mobile._accepts_gzip("") is False
    assert serve_mobile._accepts_gzip("*;q=0.1") is True
    assert serve_mobile._accepts_gzip("identity, *;q=0") is False


def test_prepare_response_headers_compression_decisions():
    """仅对可压缩、完整、未编码且客户端接受的响应启用 gzip。"""
    serve_mobile = _load_serve_mobile()
    js_headers = [
        ("Content-Type", "application/javascript"),
        ("Content-Length", "2048"),
        ("ETag", '"abc"'),
        ("Cache-Control", "public, immutable, max-age=31536000"),
    ]
    request = [("Accept-Encoding", "gzip, deflate")]
    prepared, compress = serve_mobile._prepare_response_headers(
        "GET", 200, request, js_headers, 2048, True
    )
    assert compress is True
    assert serve_mobile._header_get(prepared, "vary") == "Accept-Encoding"
    assert serve_mobile._header_get(prepared, "connection") == "keep-alive"

    _, compress_identity = serve_mobile._prepare_response_headers(
        "GET", 200, [("Accept-Encoding", "identity")], js_headers, 2048, True
    )
    assert compress_identity is False

    cases = [
        ("HEAD", 200, request, js_headers, 2048),
        ("GET", 304, request, js_headers, 2048),
        (
            "GET",
            200,
            request + [("Range", "bytes=0-99")],
            js_headers,
            2048,
        ),
        (
            "GET",
            200,
            request,
            [
                ("Content-Type", "application/javascript"),
                ("Cache-Control", "no-transform"),
            ],
            2048,
        ),
        (
            "GET",
            200,
            request,
            [
                ("Content-Type", "application/javascript"),
                ("Content-Encoding", "br"),
            ],
            2048,
        ),
        (
            "GET",
            200,
            request,
            [("Content-Type", "image/png")],
            2048,
        ),
    ]
    for method, status, req, resp, length in cases:
        _, flag = serve_mobile._prepare_response_headers(
            method, status, req, resp, length, True
        )
        assert flag is False, (method, status, resp)


def test_apply_compression_updates_length_etag_and_encoding():
    """压缩后同步 Content-Length、弱 ETag、Vary 并移除范围声明。"""
    serve_mobile = _load_serve_mobile()
    body = LARGE_TEXT
    headers = [
        ("Content-Type", "application/javascript"),
        ("Content-Length", str(len(body))),
        ("ETag", '"strong-etag"'),
        ("Accept-Ranges", "bytes"),
    ]
    updated, compressed = serve_mobile._apply_compression(headers, body)

    assert len(compressed) < len(body)
    assert gzip.decompress(compressed) == body
    assert serve_mobile._header_get(updated, "content-encoding") == "gzip"
    assert serve_mobile._header_get(updated, "content-length") == str(
        len(compressed)
    )
    assert serve_mobile._header_get(updated, "etag") == 'W/"strong-etag"'
    assert serve_mobile._header_get(updated, "accept-ranges") == ""


def test_compression_cache_reuses_result_and_evicts(monkeypatch):
    """相同 ETag 的静态资源复用压缩结果，缓存超出条目上限时淘汰旧项。"""
    serve_mobile = _load_serve_mobile()
    calls: list[int] = []
    original = serve_mobile.gzip.compress

    def counting(data: bytes, **kwargs) -> bytes:
        calls.append(len(data))
        return original(data, **kwargs)

    monkeypatch.setattr(serve_mobile.gzip, "compress", counting)
    headers = [
        ("Content-Type", "application/javascript"),
        ("Content-Length", str(len(LARGE_TEXT))),
        ("ETag", '"cache-etag"'),
    ]
    _, first = serve_mobile._apply_compression(
        headers, LARGE_TEXT, cache_key="k1"
    )
    _, second = serve_mobile._apply_compression(
        headers, LARGE_TEXT, cache_key="k1"
    )
    assert len(calls) == 1
    assert first == second
    assert gzip.decompress(second) == LARGE_TEXT

    monkeypatch.setattr(serve_mobile._COMPRESS_CACHE, "_max_entries", 1)
    serve_mobile._COMPRESS_CACHE.put("k2", b"x" * 10)
    assert "k1" not in serve_mobile._COMPRESS_CACHE._items
    assert serve_mobile._COMPRESS_CACHE._order == ["k2"]
    assert serve_mobile._COMPRESS_CACHE._bytes == 10


class _UpstreamHandler(http.server.BaseHTTPRequestHandler):
    """测试上游：提供文本、二进制、chunked、回显与协议升级端点。"""

    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        return None

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if body:
            self.wfile.write(body)

    def do_GET(self):  # noqa: N802
        if self.path == "/app.js":
            body = LARGE_TEXT
            range_header = self.headers.get("Range", "")
            if range_header.startswith("bytes="):
                start_text, _, end_text = range_header[6:].partition("-")
                start = int(start_text)
                end = int(end_text) if end_text else len(body) - 1
                partial = body[start : end + 1]
                self.send_response(206)
                self.send_header("Content-Type", "application/javascript")
                self.send_header("Content-Length", str(len(partial)))
                self.send_header(
                    "Content-Range", f"bytes {start}-{end}/{len(body)}"
                )
                self.end_headers()
                self.wfile.write(partial)
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/javascript")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "public, immutable, max-age=31536000")
            self.send_header("ETag", '"js-etag"')
            self.send_header("Accept-Ranges", "bytes")
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path == "/small.txt":
            self._send(200, b"ok", "text/plain; charset=utf-8")
            return
        if self.path == "/image.png":
            self._send(200, b"\x89PNG" + b"\x00" * 2048, "image/png")
            return
        if self.path == "/chunked.txt":
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            for piece in (b"hello ", b"chunked"):
                self.wfile.write(
                    f"{len(piece):x}\r\n".encode("ascii") + piece + b"\r\n"
                )
            self.wfile.write(b"0\r\n\r\n")
            self.close_connection = True
            return
        if self.path == "/upgrade":
            self.wfile.write(
                b"HTTP/1.1 101 Switching Protocols\r\n"
                b"Upgrade: websocket\r\n"
                b"Connection: Upgrade\r\n\r\n"
            )
            self.wfile.flush()
            self.connection.settimeout(5)
            try:
                data = self.connection.recv(64)
                if data:
                    self.connection.sendall(b"echo:" + data)
            except OSError:
                pass
            self.close_connection = True
            return
        self._send(404, b"not found", "text/plain; charset=utf-8")

    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length)
        self._send(200, body, "text/plain; charset=utf-8")


@pytest.fixture()
def proxy_fixture(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Generator[tuple[int, ssl.SSLContext], None, None]:
    """启动测试上游与移动 TLS 代理，返回代理端口与客户端信任上下文。"""
    pytest.importorskip("cryptography")
    serve_mobile = _load_serve_mobile()
    upstream = http.server.ThreadingHTTPServer(
        ("127.0.0.1", 0), _UpstreamHandler
    )
    upstream_thread = threading.Thread(
        target=upstream.serve_forever, daemon=True
    )
    upstream_thread.start()
    monkeypatch.setattr(serve_mobile, "CERT_DIR", tmp_path / "certs")
    cert_path, key_path, ca_path = serve_mobile.ensure_certificates(
        {"localhost", "127.0.0.1"}, None, None
    )
    server_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_context.minimum_version = ssl.TLSVersion.TLSv1_2
    server_context.load_cert_chain(str(cert_path), str(key_path))
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind(("127.0.0.1", 0))
    listener.listen(16)
    listener.settimeout(0.2)
    port = int(listener.getsockname()[1])
    stop = threading.Event()
    workers: list[threading.Thread] = []

    def accept_loop() -> None:
        while not stop.is_set():
            try:
                client, _ = listener.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            worker = threading.Thread(
                target=serve_mobile._handle_client,
                args=(client, server_context, upstream.server_address[1]),
                daemon=True,
            )
            worker.start()
            workers.append(worker)

    accept_thread = threading.Thread(target=accept_loop, daemon=True)
    accept_thread.start()
    client_context = ssl.create_default_context(cafile=str(ca_path))
    try:
        yield port, client_context
    finally:
        stop.set()
        listener.close()
        accept_thread.join(timeout=3)
        for worker in workers:
            worker.join(timeout=3)
        upstream.shutdown()
        upstream.server_close()


def test_proxy_compresses_text_keeps_identity_and_reuses_connection(
    proxy_fixture: tuple[int, ssl.SSLContext],
):
    """代理对文本响应 gzip、二进制保持原样并复用客户端连接。"""
    port, client_context = proxy_fixture
    connection = http.client.HTTPSConnection(
        "127.0.0.1", port, context=client_context, timeout=15
    )
    try:
        connection.request(
            "GET", "/app.js", headers={"Accept-Encoding": "gzip, deflate"}
        )
        response = connection.getresponse()
        compressed = response.read()
        assert response.status == 200
        assert response.getheader("Content-Encoding") == "gzip"
        assert response.getheader("Vary") == "Accept-Encoding"
        assert response.getheader("ETag") == 'W/"js-etag"'
        assert response.getheader("Accept-Ranges") is None
        assert response.getheader("Connection") == "keep-alive"
        assert gzip.decompress(compressed) == LARGE_TEXT
        assert int(response.getheader("Content-Length")) == len(compressed)

        # 同一连接继续请求，验证 keep-alive 与 identity 回退
        connection.request(
            "GET", "/app.js", headers={"Accept-Encoding": "identity"}
        )
        identity = connection.getresponse()
        body = identity.read()
        assert identity.status == 200
        assert identity.getheader("Content-Encoding") is None
        assert body == LARGE_TEXT
        assert identity.getheader("Vary") == "Accept-Encoding"

        connection.request("GET", "/image.png", headers={"Accept-Encoding": "gzip"})
        image = connection.getresponse()
        image_body = image.read()
        assert image.status == 200
        assert image.getheader("Content-Encoding") is None
        assert image_body.startswith(b"\x89PNG")

        connection.request("GET", "/small.txt", headers={"Accept-Encoding": "gzip"})
        small = connection.getresponse()
        assert small.read() == b"ok"
        assert small.getheader("Content-Encoding") is None

        connection.request(
            "GET",
            "/app.js",
            headers={"Accept-Encoding": "gzip", "Range": "bytes=0-99"},
        )
        ranged = connection.getresponse()
        ranged_body = ranged.read()
        assert ranged.status == 206
        assert ranged.getheader("Content-Encoding") is None
        assert len(ranged_body) == 100
    finally:
        connection.close()


def test_proxy_forwards_request_body_and_streams_chunked_response(
    proxy_fixture: tuple[int, ssl.SSLContext],
):
    """代理转发 POST 请求体，并把 chunked 响应原样流式转发。"""
    port, client_context = proxy_fixture
    connection = http.client.HTTPSConnection(
        "127.0.0.1", port, context=client_context, timeout=15
    )
    try:
        payload = b"restore-confirm-payload-" + b"x" * 2048
        connection.request(
            "POST",
            "/echo",
            body=payload,
            headers={
                "Content-Type": "application/octet-stream",
                "Accept-Encoding": "identity",
            },
        )
        response = connection.getresponse()
        assert response.status == 200
        assert response.read() == payload

        connection.request(
            "GET", "/chunked.txt", headers={"Accept-Encoding": "gzip"}
        )
        chunked = connection.getresponse()
        assert chunked.status == 200
        assert chunked.read() == b"hello chunked"
        assert chunked.getheader("Connection") == "close"
    finally:
        connection.close()


def test_proxy_tunnels_protocol_upgrade_raw_bytes(
    proxy_fixture: tuple[int, ssl.SSLContext],
):
    """WebSocket 等协议升级请求绕过 HTTP 压缩，保持双向原始转发。"""
    port, client_context = proxy_fixture
    raw = socket.create_connection(("127.0.0.1", port), timeout=10)
    tls = client_context.wrap_socket(raw, server_hostname="127.0.0.1")
    try:
        tls.sendall(
            b"GET /upgrade HTTP/1.1\r\n"
            b"Host: 127.0.0.1\r\n"
            b"Upgrade: websocket\r\n"
            b"Connection: Upgrade\r\n"
            b"Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n"
            b"Sec-WebSocket-Version: 13\r\n\r\n"
        )
        head = tls.recv(4096)
        assert head.startswith(b"HTTP/1.1 101 Switching Protocols")
        tls.sendall(b"ping")
        assert tls.recv(64) == b"echo:ping"
    finally:
        tls.close()
