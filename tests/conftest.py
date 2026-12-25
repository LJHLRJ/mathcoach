"""本地测试默认启用严格内容模式；CI workflow 同样注入该值；自动标记测试分层。"""
import os
from pathlib import Path

import pytest

os.environ.setdefault("MATHCOACH_CONTENT_STRICT", "1")

_VISUAL_FILE = "test_visual_regression.py"
_PERF_FILES = frozenset({"test_ui_latency.py", "test_mastery_speed.py"})
_FILE_KINDS: dict[Path, str] = {}


def _classify(path: Path) -> str:
    """按文件内容判定测试分层，无需逐个修改既有测试文件。"""
    cached = _FILE_KINDS.get(path)
    if cached is not None:
        return cached
    name = path.name
    if name == _VISUAL_FILE:
        kind = "visual"
    elif name in _PERF_FILES:
        kind = "perf"
    else:
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            text = ""
        kind = "apptest" if "streamlit.testing.v1" in text else "unit"
    _FILE_KINDS[path] = kind
    return kind


def pytest_collection_modifyitems(
    config: pytest.Config, items: list[pytest.Item]
) -> None:
    """自动追加 unit/apptest/perf/visual 与 slow marker，供 CI 快速分层筛选。"""
    for item in items:
        path = Path(str(getattr(item, "path", None) or item.fspath))
        kind = _classify(path)
        item.add_marker(getattr(pytest.mark, kind))
        if kind in {"apptest", "visual"}:
            item.add_marker(pytest.mark.slow)
