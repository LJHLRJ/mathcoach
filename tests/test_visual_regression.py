"""截图级视觉回归：首屏、QUIZ、收据与 390px 移动端关键状态。

本地更新基线（优先系统 Chrome，缺失时回退 Playwright Chromium 或系统 Edge）：
    UPDATE_VISUAL_BASELINES=1 python -m pytest tests/test_visual_regression.py -v

CI 使用 ubuntu runner 预装的 Google Chrome（channel=chrome），
依赖与浏览器由 .github/workflows/visual-regression.yml 保证。
"""
from __future__ import annotations

import os
import re
import socket
import sqlite3
import subprocess
import sys
import time
import urllib.request
from collections.abc import Generator, Sequence
from pathlib import Path

import pytest

from mathcoach.memory.settings_repo import SQLiteSettingsStore

try:
    import numpy as np
    from PIL import Image
    from playwright.sync_api import Browser, Locator, Page, sync_playwright
    from playwright.sync_api import Error as PlaywrightError
except ImportError as exc:
    if os.getenv("VISUAL_REQUIRE_BROWSER") == "1":
        raise
    pytest.skip(f"缺少视觉回归依赖：{exc}", allow_module_level=True)

ROOT = Path(__file__).resolve().parents[1]
APP_PATH = ROOT / "app.py"
BASELINE_DIR = ROOT / "tests" / "visual" / "baselines"
ARTIFACT_DIR = ROOT / "tests" / "visual" / "artifacts"
VIEWPORT = {"width": 1440, "height": 900}
MOBILE_VIEWPORT = {"width": 390, "height": 844}
CHANNEL = os.getenv("VISUAL_BROWSER_CHANNEL", "chrome")
CDP_URL = os.getenv("VISUAL_BROWSER_CDP")
STRICT = os.getenv("VISUAL_REQUIRE_BROWSER") == "1"
PIXEL_THRESHOLD = 24
# 基线由 CI Ubuntu Chrome 生成；本地 Windows/Chromium 仅做宽松冒烟（含字体渲染差异）
DEFAULT_MAX_DIFF_RATIO = 0.005 if STRICT else 0.06
MAX_DIFF_RATIO = float(
    os.getenv("VISUAL_MAX_DIFF_RATIO", str(DEFAULT_MAX_DIFF_RATIO))
)
HIDE_CSS = """
[data-testid="stStatusWidget"],
[data-testid="stToolbar"],
[data-testid="stAppDeployButton"],
#MainMenu,
footer {
  visibility: hidden !important;
}
html, body, [data-testid="stMain"], [data-testid="stSidebar"] {
  scrollbar-width: none !important;
}
*::-webkit-scrollbar {
  width: 0 !important;
  height: 0 !important;
}
*, *::before, *::after {
  transition: none !important;
  animation: none !important;
}
"""
MOBILE_HIDE_CSS = (
    HIDE_CSS
    + """
[data-testid="stExpandSidebarButton"] {
  visibility: visible !important;
}
"""
)


def _free_port() -> int:
    """获取本地空闲端口。"""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _wait_healthy(url: str, process: subprocess.Popen, log_path: Path) -> None:
    """轮询健康检查直到服务就绪。"""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        if process.poll() is not None:
            log = log_path.read_text(encoding="utf-8", errors="replace")
            pytest.fail(f"Streamlit 提前退出：\n{log[-3000:]}")
        try:
            with opener.open(f"{url}/_stcore/health", timeout=2) as response:
                if response.status == 200:
                    return
        except OSError:
            time.sleep(0.5)
    log = log_path.read_text(encoding="utf-8", errors="replace")
    pytest.fail(f"Streamlit 60 秒内未就绪：\n{log[-3000:]}")


@pytest.fixture(scope="module")
def visual_db(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """视觉回归专用数据库路径；每个测试模块独立。"""
    return tmp_path_factory.mktemp("visual-db") / "visual.sqlite3"


def _reset_visual_state(db_path: Path) -> None:
    """清理上一次截图遗留的会话快照与最近使用，保证起始状态一致。"""
    if not db_path.exists():
        return
    connection = sqlite3.connect(str(db_path), timeout=5)
    try:
        with connection:
            for statement in (
                "DELETE FROM active_session",
                "DELETE FROM settings WHERE key = 'recent_usage'",
            ):
                try:
                    connection.execute(statement)
                except sqlite3.OperationalError:
                    continue
    finally:
        connection.close()


@pytest.fixture(scope="module")
def app_url(
    tmp_path_factory: pytest.TempPathFactory, visual_db: Path
) -> Generator[str, None, None]:
    """启动 Streamlit 子进程并提供地址。"""
    port = _free_port()
    log_path = tmp_path_factory.mktemp("visual") / "streamlit.log"
    db_path = visual_db
    # 预置首次启动询问已完成：三态截图只验证核心学习界面，
    # 避免首启优化询问横幅引入无关视觉差异（询问流程由 AppTest 覆盖）。
    settings_store = SQLiteSettingsStore(db_path)
    try:
        settings_store.set_many({"optimizer.first_prompt_done": True})
    finally:
        settings_store.close()
    env = os.environ.copy()
    env["MATHCOACH_DB"] = str(db_path)
    env.pop("OPENAI_API_KEY", None)
    env.pop("OPENAI_BASE_URL", None)
    with log_path.open("w", encoding="utf-8") as log:
        process = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "streamlit",
                "run",
                str(APP_PATH),
                "--server.headless",
                "true",
                "--server.address",
                "127.0.0.1",
                "--server.port",
                str(port),
                "--server.fileWatcherType",
                "none",
                "--browser.gatherUsageStats",
                "false",
            ],
            cwd=ROOT,
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
    url = f"http://127.0.0.1:{port}"
    try:
        _wait_healthy(url, process, log_path)
        yield url
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


def _launch_browser(playwright) -> Browser:
    """启动本地浏览器；Chrome 缺失时回退 Playwright Chromium 或系统 Edge。"""
    candidates: list[str | None] = [CHANNEL]
    if CHANNEL == "chrome":
        candidates.extend([None, "msedge"])
    last_error: PlaywrightError | None = None
    labels: list[str] = []
    for channel in candidates:
        label = channel or "chromium"
        labels.append(label)
        try:
            if channel is None:
                return playwright.chromium.launch(headless=True)
            return playwright.chromium.launch(channel=channel, headless=True)
        except PlaywrightError as exc:
            last_error = exc
            message = str(exc)
            if os.getenv("VISUAL_REQUIRE_BROWSER") == "1":
                raise
            lowered = message.lower()
            if (
                "not found" not in lowered
                and "doesn't exist" not in lowered
                and "executable" not in lowered
            ):
                raise
    message = str(last_error) if last_error is not None else "未知原因"
    pytest.skip(
        f"未找到可用浏览器（{','.join(labels)}）：{message}"
    )


@pytest.fixture(scope="module")
def browser() -> Generator[Browser, None, None]:
    """连接或启动 Playwright 浏览器。"""
    with sync_playwright() as playwright:
        if CDP_URL:
            browser = playwright.chromium.connect_over_cdp(CDP_URL)
            remote = True
        else:
            browser = _launch_browser(playwright)
            remote = False
        try:
            yield browser
        finally:
            if not remote:
                browser.close()


@pytest.fixture()
def page(
    browser: Browser, app_url: str, visual_db: Path
) -> Generator[Page, None, None]:
    """打开页面并注入隐藏滚动条样式。"""
    _reset_visual_state(visual_db)
    context = browser.new_context(
        viewport=VIEWPORT,
        device_scale_factor=1,
        locale="zh-CN",
        color_scheme="light",
        reduced_motion="reduce",
    )
    page = context.new_page()
    page.set_default_timeout(30000)
    page.goto(app_url, wait_until="load", timeout=60000)
    page.add_style_tag(content=HIDE_CSS)
    page.get_by_text("目标确认 · 度量空间").wait_for()
    page.mouse.move(4, 4)
    try:
        yield page
    finally:
        context.close()


def _capture(page: Page, name: str, mask: Sequence[Locator] | None = None) -> Path:
    """截图并保存到产物目录。"""
    ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)
    page.evaluate(
        "document.querySelector('[data-testid=\"stMain\"]')?.scrollTo(0, 0)"
    )
    page.evaluate("document.fonts.ready.then(() => true)")
    page.wait_for_timeout(500)
    page.mouse.move(4, 4)
    path = ARTIFACT_DIR / f"{name}.png"
    page.screenshot(
        path=str(path),
        animations="disabled",
        caret="hide",
        mask=mask or [],
        mask_color="#FF00FF",
    )
    return path


def _compare(name: str, actual_path: Path) -> str | None:
    """比较截图与基线并返回差异说明。"""
    baseline_path = BASELINE_DIR / f"{name}.png"
    if not baseline_path.is_file():
        return (
            f"{name}: 缺少基线 {baseline_path}；"
            "请用 UPDATE_VISUAL_BASELINES=1 生成并提交"
        )
    actual_img = Image.open(actual_path).convert("RGB")
    baseline_img = Image.open(baseline_path).convert("RGB")
    if actual_img.size != baseline_img.size:
        return (
            f"{name}: 尺寸不一致 actual={actual_img.size} "
            f"baseline={baseline_img.size}"
        )
    actual = np.asarray(actual_img, dtype=np.int16)
    baseline = np.asarray(baseline_img, dtype=np.int16)
    delta = np.abs(actual - baseline).max(axis=2)
    changed = delta > PIXEL_THRESHOLD
    ratio = float(changed.mean())
    if ratio <= MAX_DIFF_RATIO:
        return None
    diff_path = ARTIFACT_DIR / f"{name}.diff.png"
    overlay = actual.astype(np.uint8).copy()
    overlay[changed] = (255, 0, 0)
    Image.fromarray(overlay).save(diff_path)
    return (
        f"{name}: 差异 {ratio:.3%} 超过阈值 {MAX_DIFF_RATIO:.3%}；"
        f"实际图 {actual_path}，差异图 {diff_path}"
    )


def _assert_viewport_fits(page: Page) -> None:
    """断言 390px 视口下文档与主容器均无横向溢出。"""
    metrics = page.evaluate(
        """() => {
          const main = document.querySelector('[data-testid="stMain"]');
          return {
            docScroll: document.documentElement.scrollWidth,
            docClient: document.documentElement.clientWidth,
            mainScroll: main ? main.scrollWidth : 0,
            mainClient: main ? main.clientWidth : 0,
          };
        }"""
    )
    assert metrics["docScroll"] <= metrics["docClient"] + 1
    assert metrics["mainScroll"] <= metrics["mainClient"] + 1


def test_visual_states_first_screen_quiz_receipt(page):
    """三状态截图与基线比对。"""
    update = os.getenv("UPDATE_VISUAL_BASELINES") == "1"
    screenshots: list[tuple[str, Path]] = []

    screenshots.append(("first_screen", _capture(page, "first_screen")))

    page.get_by_label("今天想练到什么？").fill("搞懂度量空间")
    page.get_by_role("button", name=re.compile("确认目标")).click()
    page.get_by_text("讲解 · 度量空间").wait_for()
    page.get_by_role("button", name=re.compile("开始小测")).click()
    page.get_by_text("小测 · 第 1 / 3 题").wait_for()
    screenshots.append(("quiz", _capture(page, "quiz")))

    page.get_by_role("radio", name="三角不等式").check()
    page.get_by_role("button", name=re.compile("提交答案")).click()
    page.get_by_text("收据已生成").wait_for()
    duration_metric = page.locator('[data-testid="stMetric"]').filter(
        has_text="用时"
    )
    assert duration_metric.count() == 1
    screenshots.append(
        ("receipt", _capture(page, "receipt", mask=[duration_metric]))
    )

    if update:
        BASELINE_DIR.mkdir(parents=True, exist_ok=True)
        for name, actual_path in screenshots:
            Image.open(actual_path).save(BASELINE_DIR / f"{name}.png")
        return

    failures = [
        failure
        for name, path in screenshots
        if (failure := _compare(name, path)) is not None
    ]
    assert not failures, "\n".join(failures)


def test_visual_mobile_390_first_screen_sidebar_and_exam(
    browser: Browser, app_url: str, visual_db: Path
):
    """390px 窄屏：首屏、侧栏分组与模拟考试配置截图与基线比对。"""
    update = os.getenv("UPDATE_VISUAL_BASELINES") == "1"
    _reset_visual_state(visual_db)
    context = browser.new_context(
        viewport=MOBILE_VIEWPORT,
        device_scale_factor=1,
        locale="zh-CN",
        color_scheme="light",
        reduced_motion="reduce",
    )
    page = context.new_page()
    page.set_default_timeout(30000)
    screenshots: list[tuple[str, Path]] = []
    try:
        page.goto(app_url, wait_until="load", timeout=60000)
        page.add_style_tag(content=MOBILE_HIDE_CSS)
        page.get_by_text("目标确认 · 度量空间").wait_for()
        page.mouse.move(4, 4)
        _assert_viewport_fits(page)
        screenshots.append(
            ("first_screen_390", _capture(page, "first_screen_390"))
        )

        toggle = page.locator(
            '[data-testid="stExpandSidebarButton"]:visible'
        ).first
        toggle.wait_for()
        toggle.click()
        page.get_by_text("功能分组").wait_for()
        page.wait_for_timeout(300)
        _assert_viewport_fits(page)
        screenshots.append(("sidebar_390", _capture(page, "sidebar_390")))

        sidebar = page.locator('[data-testid="stSidebar"]')
        selectboxes = sidebar.locator('[data-testid="stSelectbox"]')
        assert selectboxes.count() >= 2
        selectboxes.nth(1).click()
        page.get_by_role("option", name="模拟考试").click()
        page.get_by_role(
            "button", name=re.compile("开始模拟考试")
        ).wait_for()
        collapse = page.locator(
            '[data-testid="stSidebarCollapseButton"]:visible'
        )
        if collapse.count() == 0:
            collapse = sidebar.locator(
                'button[kind="headerNoPadding"]:visible'
            )
        if collapse.count():
            collapse.first.click()
            page.wait_for_timeout(400)
        _assert_viewport_fits(page)
        screenshots.append(
            ("exam_config_390", _capture(page, "exam_config_390"))
        )
    finally:
        context.close()

    if update:
        BASELINE_DIR.mkdir(parents=True, exist_ok=True)
        for name, actual_path in screenshots:
            Image.open(actual_path).save(BASELINE_DIR / f"{name}.png")
        return
    failures = [
        failure
        for name, path in screenshots
        if (failure := _compare(name, path)) is not None
    ]
    assert not failures, "\n".join(failures)
