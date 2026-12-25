"""工程化配置回归：Ruff 门禁、测试分层与 UTF-8 启动公共工具。"""
from __future__ import annotations

import importlib.util
import re
import sys
import tomllib
from pathlib import Path

import yaml

from mathcoach.console import configure_utf8_stdio

ROOT = Path(__file__).resolve().parents[1]
PYPROJECT = ROOT / "pyproject.toml"
REQUIREMENTS = ROOT / "requirements.txt"
TESTS_WORKFLOW = ROOT / ".github" / "workflows" / "tests.yml"
CONFTEST = ROOT / "tests" / "conftest.py"


def _load_conftest():
    """按路径加载 tests/conftest.py，便于验证自动标记分类。"""
    spec = importlib.util.spec_from_file_location(
        "_engineering_conftest", CONFTEST
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class _FakeStream:
    """记录 reconfigure 调用的假标准流。"""

    def __init__(self, *, error: Exception | None = None) -> None:
        self.calls: list[dict[str, str]] = []
        self.error = error

    def reconfigure(self, **kwargs: str) -> None:
        if self.error is not None:
            raise self.error
        self.calls.append(kwargs)


def test_ruff_config_selects_project_rule_set():
    """Ruff 固定 Python 3.11 目标并只启用项目约定规则。"""
    data = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))
    ruff = data["tool"]["ruff"]
    lint = data["tool"]["ruff"]["lint"]

    assert ruff["target-version"] == "py311"
    assert set(lint["select"]) == {"F", "E4", "E7", "E9", "I", "PLW", "PIE"}
    assert "mobile" in ruff["extend-exclude"]


def test_ruff_version_pinned_and_ci_lint_job_blocks_merge():
    """Ruff 版本在依赖与 CI 中一致，lint job 在推送与 PR 上执行并阻断失败。"""
    requirements = REQUIREMENTS.read_text(encoding="utf-8")
    pin = re.search(r"^ruff==([0-9.]+)", requirements, re.M)
    assert pin is not None
    version = pin.group(1)

    workflow_text = TESTS_WORKFLOW.read_text(encoding="utf-8")
    workflow = yaml.safe_load(workflow_text)
    # PyYAML 将 YAML 1.1 的 on 解析为布尔 True
    triggers = workflow.get("on", workflow.get(True))
    assert "push" in triggers and "pull_request" in triggers
    # 任意分支提交与 PR 同步都会触发 lint；耗时 job 仅由 main/PR/定时执行
    assert triggers["push"] is None
    assert "if" not in workflow["jobs"]["lint"]
    for name in ("pytest", "wheel", "optimization-compat"):
        assert "github.ref == 'refs/heads/main'" in workflow["jobs"][name]["if"]

    lint = workflow["jobs"]["lint"]
    assert lint["runs-on"] == "ubuntu-latest"
    steps = lint["steps"]
    install = next(step for step in steps if step.get("name") == "Install Ruff")
    run = next(step for step in steps if step.get("name") == "Run Ruff")
    assert f'ruff=={version}' in install["run"]
    assert "python -m ruff check ." in run["run"]
    assert "--output-format=github" in run["run"]
    assert "continue-on-error" not in lint
    assert "continue-on-error" not in run


def test_pytest_markers_and_ci_layer_split():
    """pytest 注册分层 markers；PR 跑快速分层，主干与定时任务跑全量。"""
    data = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))
    pytest_config = data["tool"]["pytest"]["ini_options"]
    markers = " ".join(pytest_config["markers"])

    assert "--strict-markers" in pytest_config["addopts"]
    for name in ("unit", "apptest", "perf", "visual", "slow"):
        assert f"{name}:" in markers

    workflow_text = TESTS_WORKFLOW.read_text(encoding="utf-8")
    workflow = yaml.safe_load(workflow_text)
    triggers = workflow.get("on", workflow.get(True))
    assert "schedule" in triggers

    steps = workflow["jobs"]["pytest"]["steps"]
    fast = next(
        step for step in steps if step.get("name") == "Run tests (PR fast subset)"
    )
    full = next(step for step in steps if step.get("name") == "Run tests (full)")
    assert fast["if"] == "github.event_name == 'pull_request'"
    assert '-m "not slow"' in fast["run"]
    assert "--durations=15" in fast["run"]
    assert full["if"] == "github.event_name != 'pull_request'"
    assert "python -m pytest -q" in full["run"]
    for step in (fast, full):
        assert step["env"]["MATHCOACH_CONTENT_STRICT"] == "1"


def test_conftest_auto_classifies_test_layers():
    """conftest 按文件内容自动标记 AppTest/视觉/性能/纯逻辑测试。"""
    conftest = _load_conftest()
    tests_dir = ROOT / "tests"

    assert conftest._classify(tests_dir / "test_app_smoke.py") == "apptest"
    assert (
        conftest._classify(tests_dir / "test_visual_regression.py")
        == "visual"
    )
    assert conftest._classify(tests_dir / "test_ui_latency.py") == "perf"
    assert conftest._classify(tests_dir / "test_engineering_config.py") == "unit"


def test_configure_utf8_stdio_reconfigures_both_streams(monkeypatch):
    """公共工具同时把 stdout/stderr 切为 UTF-8 且幂等。"""
    stdout = _FakeStream()
    stderr = _FakeStream()
    monkeypatch.setattr(sys, "stdout", stdout)
    monkeypatch.setattr(sys, "stderr", stderr)

    configure_utf8_stdio()
    configure_utf8_stdio()

    assert stdout.calls == [{"encoding": "utf-8"}, {"encoding": "utf-8"}]
    assert stderr.calls == [{"encoding": "utf-8"}, {"encoding": "utf-8"}]


def test_configure_utf8_stdio_tolerates_unsupported_or_closed_streams(
    monkeypatch,
):
    """缺少 reconfigure 或流已关闭/不可重配置时静默跳过，不阻断启动。"""
    no_reconfigure = object()
    failing = _FakeStream(error=ValueError("I/O operation on closed file"))
    monkeypatch.setattr(sys, "stdout", no_reconfigure)
    monkeypatch.setattr(sys, "stderr", failing)

    configure_utf8_stdio()

    assert failing.calls == []


def test_utf8_stdio_logic_centralized_in_console_module():
    """UTF-8 标准流重配置只在 mathcoach/console.py 实现，入口统一复用。"""
    source_roots = [ROOT / "app.py", ROOT / "mathcoach", ROOT / "scripts"]
    offenders: list[str] = []
    for root in source_roots:
        paths = [root] if root.is_file() else sorted(root.rglob("*.py"))
        for path in paths:
            if path == ROOT / "mathcoach" / "console.py":
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            if "reconfigure(encoding=\"utf-8\")" in text or (
                "def _configure_utf8_stdio" in text
            ):
                offenders.append(path.relative_to(ROOT).as_posix())
    assert offenders == []

    expected_callers = [
        "mathcoach/launcher.py",
        "mathcoach/optimization/cli.py",
        "mathcoach/optimization/service.py",
        "scripts/serve_mobile.py",
        "scripts/collect_android_bg_metrics.py",
        "scripts/build_brand_icons.py",
        "scripts/build_desktop.py",
        "scripts/launch_desktop.py",
    ]
    import_pattern = re.compile(
        r"from (?:\.{1,2}|mathcoach\.)console import configure_utf8_stdio"
    )
    for relative in expected_callers:
        text = (ROOT / relative).read_text(encoding="utf-8")
        assert import_pattern.search(text), relative
        assert "configure_utf8_stdio()" in text, relative
