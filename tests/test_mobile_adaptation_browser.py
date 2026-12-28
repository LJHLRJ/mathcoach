"""移动端多机型浏览器适配回归：视口矩阵、触控尺寸、模式遍历与触摸闭环。"""
from __future__ import annotations

import os
import re
import socket
import sqlite3
import subprocess
import sys
import time
import urllib.request
from collections.abc import Generator
from pathlib import Path

import pytest

from mathcoach.memory.settings_repo import SQLiteSettingsStore

try:
    from playwright.sync_api import Browser, Page, sync_playwright
    from playwright.sync_api import Error as PlaywrightError
except ImportError as exc:
    pytest.skip(f"缺少移动端浏览器回归依赖：{exc}", allow_module_level=True)

ROOT = Path(__file__).resolve().parents[1]
APP_PATH = ROOT / "app.py"
CHANNEL = os.getenv("VISUAL_BROWSER_CHANNEL", "chrome")
UA_ANDROID = (
    "Mozilla/5.0 (Linux; Android 13; Pixel 7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36"
)
UA_IOS = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 "
    "Mobile/15E148 Safari/604.1"
)
DEVICES = [
    pytest.param("320x568", 320, 568, 2, UA_ANDROID, id="320-small-android"),
    pytest.param("360x740", 360, 740, 2, UA_ANDROID, id="360-android"),
    pytest.param("375x667", 375, 667, 2, UA_IOS, id="375-iphone-se"),
    pytest.param("390x844", 390, 844, 3, UA_IOS, id="390-iphone"),
    pytest.param("414x896", 414, 896, 3, UA_IOS, id="414-iphone"),
    pytest.param("430x932", 430, 932, 3, UA_IOS, id="430-promax"),
    pytest.param("768x1024", 768, 1024, 2, UA_IOS, id="768-tablet"),
    pytest.param("844x390", 844, 390, 3, UA_IOS, id="844-landscape"),
]
MODE_MARKERS: list[tuple[str, str]] = [
    ("陪练", "目标确认 · 度量空间"),
    ("先学后做", "知识点浏览"),
    ("按年级", "按年级"),
    ("AI 出题", "AI 出题"),
    ("模拟考试", "模拟考试"),
    ("每日挑战", "每日挑战 · 5 分钟"),
    ("挑战赛", "挑战赛 · 10 题 5 分钟"),
    ("智能复习包", "智能复习包 · 15 分钟 5 题"),
    ("错题变式", "错题变式"),
    ("学习路径", "学习路径"),
    ("周报", "学习周报 · 最近 7 天"),
    ("仪表盘", "学习仪表盘"),
    ("智能练习册", "智能练习册"),
    ("可打印练习单", "可打印练习单"),
    ("导出学习包", "导出学习包"),
]

OVERFLOW_JS = """
() => {
  const vw = window.innerWidth;
  const doc = document.documentElement;
  const main = document.querySelector('[data-testid="stMain"]');
  return {
    vw,
    docScroll: doc.scrollWidth,
    docClient: doc.clientWidth,
    mainScroll: main ? main.scrollWidth : 0,
    mainClient: main ? main.clientWidth : 0,
  };
}
"""

TOUCH_JS = """
() => {
  const visible = (el) => {
    const s = getComputedStyle(el);
    if (s.display === 'none' || s.visibility === 'hidden' || s.opacity === '0') {
      return false;
    }
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0 && r.right > 0 && r.left < innerWidth;
  };
  const targets = [...document.querySelectorAll(
    '[data-testid^="stBaseButton"], [data-testid="stExpandSidebarButton"], ' +
    '[data-testid="stMainMenuButton"], [data-testid="stTab"], ' +
    '[data-testid="stSelectbox"] button[aria-label="Open"], ' +
    '[data-testid="stTextInputRootElement"] button'
  )].filter(visible);
  const small = [];
  for (const el of targets) {
    const r = el.getBoundingClientRect();
    const kind = el.getAttribute('kind') || '';
    const needsWidth = kind === 'headerNoPadding'
      || el.matches(
        '[data-testid="stSelectbox"] button[aria-label="Open"], ' +
        '[data-testid="stTextInputRootElement"] button'
      );
    if (r.height < 43.5 || (needsWidth && r.width < 43.5)) {
      small.push({
        text: (el.innerText || el.getAttribute('aria-label') || '').trim().slice(0, 20),
        kind,
        testid: el.getAttribute('data-testid'),
        w: Math.round(r.width),
        h: Math.round(r.height),
      });
    }
  }
  const inputs = [...document.querySelectorAll(
    'input[type="text"], input[type="password"], input[type="number"], ' +
    'input[type="search"], input[type="email"], input[type="url"], ' +
    'input[type="tel"], textarea'
  )].filter(visible).map(el => {
    const r = el.getBoundingClientRect();
    return {
      fs: parseFloat(getComputedStyle(el).fontSize),
      h: Math.round(r.height),
      label: el.getAttribute('aria-label') || el.getAttribute('placeholder') || '',
    };
  });
  const choices = [...document.querySelectorAll(
    '[data-testid="stCheckbox"] label, [data-testid="stRadio"] label, ' +
    '[data-testid="stToggle"] label'
  )].filter(visible).map(el => {
    const r = el.getBoundingClientRect();
    return {
      h: Math.round(r.height),
      text: (el.innerText || '').trim().slice(0, 20),
    };
  });
  const helpButtons = [...document.querySelectorAll(
    'button[aria-label^="Help for"]'
  )].filter(visible).map(el => {
    const pseudo = getComputedStyle(el, '::after');
    const r = el.getBoundingClientRect();
    return {
      w: parseFloat(pseudo.width) || 0,
      h: parseFloat(pseudo.height) || 0,
      text: el.getAttribute('aria-label') || '',
      buttonH: Math.round(r.height),
    };
  });
  const steppers = [...document.querySelectorAll(
    '[data-testid="stNumberInputStepDown"], ' +
    '[data-testid="stNumberInputStepUp"]'
  )].filter(visible).length;
  return {
    coarse: matchMedia('(pointer: coarse)').matches,
    targets: targets.length,
    small,
    inputs,
    choices,
    helpButtons,
    steppers,
  };
}
"""


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _wait_healthy(url: str, process: subprocess.Popen, log_path: Path) -> None:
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
def mobile_db(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("mobile-adapt") / "mobile.sqlite3"


def _reset_mobile_state(db_path: Path) -> None:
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
    tmp_path_factory: pytest.TempPathFactory, mobile_db: Path
) -> Generator[str, None, None]:
    port = _free_port()
    log_path = tmp_path_factory.mktemp("mobile-adapt-run") / "streamlit.log"
    settings_store = SQLiteSettingsStore(mobile_db)
    try:
        settings_store.set_many({"optimizer.first_prompt_done": True})
    finally:
        settings_store.close()
    env = os.environ.copy()
    env["MATHCOACH_DB"] = str(mobile_db)
    for key in (
        "STEP",
        "DIALOG",
        "KC",
        "RECALL",
        "REPRESENTATION",
        "SCRATCH",
        "STUDY",
    ):
        env[f"MATHCOACH_{key}_DB"] = str(
            mobile_db.parent / f"{key.lower()}.sqlite3"
        )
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
            lowered = str(exc).lower()
            if (
                "not found" not in lowered
                and "doesn't exist" not in lowered
                and "executable" not in lowered
            ):
                raise
    message = str(last_error) if last_error is not None else "未知原因"
    pytest.skip(f"未找到可用浏览器（{','.join(labels)}）：{message}")


@pytest.fixture(scope="module")
def browser() -> Generator[Browser, None, None]:
    with sync_playwright() as playwright:
        browser = _launch_browser(playwright)
        try:
            yield browser
        finally:
            browser.close()


def _new_context(
    browser: Browser, width: int, height: int, dsf: int, user_agent: str
):
    return browser.new_context(
        viewport={"width": width, "height": height},
        device_scale_factor=dsf,
        is_mobile=True,
        has_touch=True,
        user_agent=user_agent,
        locale="zh-CN",
        reduced_motion="reduce",
    )


def _assert_no_overflow(page: Page) -> None:
    metrics = page.evaluate(OVERFLOW_JS)
    assert metrics["docScroll"] <= metrics["docClient"] + 1, metrics
    assert metrics["mainScroll"] <= metrics["mainClient"] + 1, metrics


def _assert_no_exception(page: Page) -> None:
    exceptions = page.locator('[data-testid="stException"]')
    assert exceptions.count() == 0, exceptions.first.inner_text()[:500]


def _open_sidebar(page: Page) -> None:
    sidebar = page.locator('[data-testid="stSidebar"]')
    box = sidebar.bounding_box()
    if box is not None and box["x"] >= 0 and box["width"] > 0:
        return
    page.locator('[data-testid="stExpandSidebarButton"]:visible').first.tap()
    page.get_by_text("功能分组").wait_for()


def _close_sidebar(page: Page) -> None:
    sidebar = page.locator('[data-testid="stSidebar"]')
    box = sidebar.bounding_box()
    if box is None or box["x"] < 0 or box["width"] == 0:
        return
    collapse = page.locator(
        '[data-testid="stSidebarCollapseButton"]:visible, '
        '[data-testid="stSidebar"] button[kind="headerNoPadding"]:visible'
    )
    if collapse.count():
        collapse.first.tap()
        page.wait_for_timeout(400)


def _select_mode(page: Page, mode: str, marker: str) -> None:
    _open_sidebar(page)
    sidebar = page.locator('[data-testid="stSidebar"]')
    selectbox = sidebar.locator('[data-testid="stSelectbox"]').nth(1)
    selectbox.tap()
    option = page.get_by_role("option", name=mode, exact=True)
    option.wait_for()
    option.tap()
    page.get_by_text(marker, exact=False).first.wait_for()
    page.wait_for_timeout(600)


@pytest.mark.parametrize(
    ("label", "width", "height", "dsf", "user_agent"), DEVICES
)
def test_mobile_viewport_matrix_no_overflow_and_touch_targets(
    browser: Browser,
    app_url: str,
    mobile_db: Path,
    label: str,
    width: int,
    height: int,
    dsf: int,
    user_agent: str,
):
    """320–768px 及横屏视口：无横向溢出、触控目标不小于 44px、字号不小于 16px。"""
    _reset_mobile_state(mobile_db)
    context = _new_context(browser, width, height, dsf, user_agent)
    page = context.new_page()
    page.set_default_timeout(30000)
    try:
        page.goto(app_url, wait_until="load", timeout=60000)
        page.get_by_text("目标确认 · 度量空间").wait_for()
        page.wait_for_timeout(400)
        _assert_no_exception(page)
        _assert_no_overflow(page)
        styles = page.evaluate(TOUCH_JS)
        assert styles["coarse"] is True, label
        assert styles["targets"] >= 2, label
        assert styles["small"] == [], (label, styles["small"])
        for item in styles["inputs"]:
            assert item["fs"] >= 16, (label, item)
            assert item["h"] >= 43.5, (label, item)

        _open_sidebar(page)
        page.wait_for_timeout(300)
        _assert_no_overflow(page)
        box = page.locator('[data-testid="stSidebar"]').bounding_box()
        assert box is not None
        assert box["x"] >= -1
        assert box["x"] + box["width"] <= width + 1
    finally:
        context.close()


def test_mobile_touch_learning_flow_and_settings(
    browser: Browser, app_url: str, mobile_db: Path, tmp_path: Path
):
    """390px 触摸闭环：确认目标、小测作答、生成收据并检查设置页全部区块。"""
    _reset_mobile_state(mobile_db)
    context = _new_context(browser, 390, 844, 3, UA_IOS)
    page = context.new_page()
    page.set_default_timeout(30000)
    try:
        page.goto(app_url, wait_until="load", timeout=60000)
        page.get_by_text("目标确认 · 度量空间").wait_for()
        goal = page.get_by_label("今天想练到什么？")
        goal.tap()
        goal.fill("搞懂度量空间")
        page.get_by_role("button", name=re.compile("确认目标")).tap()
        page.get_by_text("讲解 · 度量空间").wait_for()
        page.get_by_role("button", name=re.compile("开始小测")).tap()
        page.get_by_role("button", name=re.compile("提交答案")).wait_for()
        page.wait_for_timeout(300)
        _assert_no_overflow(page)
        styles = page.evaluate(TOUCH_JS)
        assert styles["choices"], "小测选项应可见"
        for item in styles["choices"]:
            assert item["h"] >= 43.5, item
        radio = page.locator('[data-testid="stRadio"] label').filter(
            has_text="三角不等式"
        )
        radio.first.tap()
        page.get_by_role("button", name=re.compile("提交答案")).tap()
        page.get_by_text("收据已生成").wait_for()
        _assert_no_exception(page)
        _assert_no_overflow(page)

        page.get_by_role("tab", name="设置").tap()
        page.get_by_text("离线本地 AI 模型（默认关闭）").wait_for()
        page.wait_for_timeout(400)
        _assert_no_exception(page)
        _assert_no_overflow(page)
        assert page.get_by_text("备份与恢复").count() >= 1
        assert page.locator('[data-testid="stFileUploader"]').count() >= 1
        settings_styles = page.evaluate(TOUCH_JS)
        for item in settings_styles["inputs"]:
            assert item["fs"] >= 16, item
            assert item["h"] >= 43.5, item
        assert settings_styles["choices"], "设置页应包含开关或勾选项"
        for item in settings_styles["choices"]:
            assert item["h"] >= 43.5, item
        assert settings_styles["helpButtons"], "设置页应包含字段帮助按钮"
        for item in settings_styles["helpButtons"]:
            assert item["w"] >= 43.5 and item["h"] >= 43.5, item
        assert settings_styles["steppers"] == 0
        help_button = page.locator('button[aria-label^="Help for"]').first
        help_button.scroll_into_view_if_needed()
        page.wait_for_timeout(200)
        help_hit = page.evaluate(
            """() => {
              const el = document.querySelector('button[aria-label^="Help for"]');
              const r = el.getBoundingClientRect();
              const target = document.elementFromPoint(
                r.left - 10, r.top + r.height / 2
              );
              return target === el || el.contains(target);
            }"""
        )
        assert help_hit is True

        upload_file = tmp_path / "mobile-restore-test.mcbak"
        upload_file.write_bytes(b"not-a-real-backup")
        page.locator('input[type="file"]').first.set_input_files(
            str(upload_file)
        )
        page.wait_for_function(
            """() => {
              const el = document.querySelector('[data-testid="stFileUploader"]');
              return el && /17\\.0B/.test(el.innerText);
            }""",
            timeout=15000,
        )
        uploader_text = page.locator(
            '[data-testid="stFileUploader"]'
        ).inner_text()
        assert "mcbak" in uploader_text.lower()
        _assert_no_exception(page)
        _assert_no_overflow(page)

        page.get_by_role("tab", name="学习档案").tap()
        page.get_by_text("学习仪表盘").wait_for()
        page.wait_for_timeout(300)
        _assert_no_exception(page)
        _assert_no_overflow(page)

        page.get_by_role("tab", name="错题本").tap()
        page.get_by_text("错题本").first.wait_for()
        page.wait_for_timeout(300)
        _assert_no_exception(page)
        _assert_no_overflow(page)
    finally:
        context.close()


def test_mobile_all_modes_sweep_390(
    browser: Browser, app_url: str, mobile_db: Path
):
    """390px 下遍历全部 15 个功能模式：页面正常渲染、无异常且无横向溢出。"""
    _reset_mobile_state(mobile_db)
    context = _new_context(browser, 390, 844, 3, UA_IOS)
    page = context.new_page()
    page.set_default_timeout(30000)
    try:
        page.goto(app_url, wait_until="load", timeout=60000)
        page.get_by_text("目标确认 · 度量空间").wait_for()
        for mode, marker in MODE_MARKERS:
            _select_mode(page, mode, marker)
            _assert_no_exception(page)
            _assert_no_overflow(page)
    finally:
        context.close()


def test_mobile_small_screen_320_key_pages(
    browser: Browser, app_url: str, mobile_db: Path
):
    """320px 小屏关键页面：模拟考试、知识点浏览、仪表盘与设置页均无溢出。"""
    _reset_mobile_state(mobile_db)
    context = _new_context(browser, 320, 568, 2, UA_ANDROID)
    page = context.new_page()
    page.set_default_timeout(30000)
    try:
        page.goto(app_url, wait_until="load", timeout=60000)
        page.get_by_text("目标确认 · 度量空间").wait_for()
        for mode, marker in (
            ("模拟考试", "模拟考试"),
            ("先学后做", "知识点浏览"),
            ("仪表盘", "学习仪表盘"),
        ):
            _select_mode(page, mode, marker)
            _assert_no_exception(page)
            _assert_no_overflow(page)
        _close_sidebar(page)
        page.get_by_role("tab", name="设置").tap()
        page.get_by_text("离线本地 AI 模型（默认关闭）").wait_for()
        page.wait_for_timeout(400)
        _assert_no_exception(page)
        _assert_no_overflow(page)
        settings_styles = page.evaluate(TOUCH_JS)
        assert settings_styles["small"] == [], settings_styles["small"]
        assert settings_styles["steppers"] == 0
        for item in settings_styles["helpButtons"]:
            assert item["w"] >= 43.5 and item["h"] >= 43.5, item
        for item in settings_styles["inputs"]:
            assert item["fs"] >= 16, item
            assert item["h"] >= 43.5, item
    finally:
        context.close()
