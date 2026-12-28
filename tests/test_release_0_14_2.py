"""v0.14.2 收尾回归：版本、依赖、文档链接与清理项契约。"""
from __future__ import annotations

import re
import tomllib
from pathlib import Path

import mathcoach

ROOT = Path(__file__).resolve().parents[1]


def test_version_is_0_14_2_everywhere():
    """包版本、pyproject、README 与 v0.14.2 发布说明保持一致。"""
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")

    assert mathcoach.__version__ == "0.14.2"
    assert data["project"]["version"] == "0.14.2"
    assert "**v0.14.2**" in readme
    assert "docs/releases/v0.14.2.md" in readme
    assert (ROOT / "docs" / "releases" / "v0.14.2.md").is_file()
    assert "## [0.14.2] - 2026-12-28" in changelog
    assert "## [Unreleased]\n\n## [0.14.2]" in changelog


def test_numpy_is_declared_as_runtime_dependency():
    """可视化模块直接导入的 numpy 在运行时依赖清单中显式声明。"""
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    requirements = (ROOT / "requirements.txt").read_text(encoding="utf-8")

    assert any(
        dependency.startswith("numpy")
        for dependency in data["project"]["dependencies"]
    )
    assert re.search(r"^numpy>=1\.26", requirements, flags=re.M)


def test_system_optimization_report_uses_relative_links():
    """优化报告不包含机器相关的绝对 file 链接，相对链接均可解析。"""
    report = ROOT / "docs" / "system-optimization-report-2026-12-27.md"
    text = report.read_text(encoding="utf-8")

    assert "file:///" not in text
    links = re.findall(r"\]\(([^)]+)\)", text)
    broken = [
        link
        for link in links
        if not link.startswith(("http://", "https://", "#"))
        and not (report.parent / link).resolve().exists()
    ]
    assert broken == []


def test_removed_acceptance_report_has_no_leftover_file():
    """临时收尾检查报告已从 docs 移除，不残留同类文件。"""
    assert list((ROOT / "docs").glob("*acceptance*")) == []
