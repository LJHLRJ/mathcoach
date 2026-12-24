"""运行优化界面 AppTest：一次性询问、设置区块、执行与一键回滚。"""
from __future__ import annotations

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from mathcoach.memory.settings_repo import SQLiteSettingsStore
from mathcoach.optimization.audit import AuditLog
from mathcoach.optimization.models import (
    ACTION_ORDER,
    ActionId,
    OptimizationSettings,
    StrategyParams,
)
from mathcoach.optimization.rollback import pending_runs
from mathcoach.optimization.settings import (
    load_optimization_settings,
    read_raw_values,
    save_optimization_settings,
)

APP_PATH = Path(__file__).resolve().parents[1] / "app.py"


def _open_app(path: Path, monkeypatch: pytest.MonkeyPatch) -> AppTest:
    """以临时数据库启动应用。"""
    monkeypatch.setenv("MATHCOACH_DB", str(path))
    at = AppTest.from_file(APP_PATH, default_timeout=30)
    at.run()
    return at


def _click(at: AppTest, label: str) -> None:
    """点击指定文本的按钮并重新运行。"""
    next(button for button in at.button if button.label == label).click().run()


def _markdown_text(at: AppTest) -> str:
    """合并全部 Markdown 文本用于断言。"""
    return " ".join(element.value for element in at.markdown)


def test_first_run_prompt_enable_recommended_and_persisted(tmp_path, monkeypatch):
    """首次启动询问一次；启用推荐策略后写入授权、审计且不再出现。"""
    path = tmp_path / "app.sqlite3"
    at = _open_app(path, monkeypatch)
    assert not at.exception
    assert "是否启用本机后台优化" in _markdown_text(at)
    captions = " ".join(item.value for item in at.caption)
    assert "不删除用户文件" in captions

    _click(at, "启用推荐策略")
    assert not at.exception
    settings = load_optimization_settings(path)
    assert settings.first_prompt_done is True
    assert settings.enabled is True
    assert settings.actions == frozenset(ACTION_ORDER)
    assert "是否启用本机后台优化" not in _markdown_text(at)

    audit = AuditLog(tmp_path / "optimization" / "audit.jsonl")
    records = audit.read_all()
    assert records[-1]["action_id"] == "consent"
    assert records[-1]["phase"] == "first_run"
    assert records[-1]["authorized"] is True
    assert records[-1]["result"] == "success"


def test_first_run_prompt_decline_marks_done(tmp_path, monkeypatch):
    """暂不启用也会记录选择，之后不再重复弹窗。"""
    path = tmp_path / "decline.sqlite3"
    at = _open_app(path, monkeypatch)
    _click(at, "暂不启用")
    assert not at.exception
    settings = load_optimization_settings(path)
    assert settings.first_prompt_done is True
    assert settings.enabled is False
    assert settings.actions == frozenset()
    assert "是否启用本机后台优化" not in _markdown_text(at)


def test_settings_section_renders_scope_and_preview(tmp_path, monkeypatch):
    """设置页展示运行优化区块、边界说明、执行与回滚入口。"""
    path = tmp_path / "settings.sqlite3"
    monkeypatch.setenv("MATHCOACH_DB", str(path))
    assert save_optimization_settings(
        OptimizationSettings(first_prompt_done=True), path
    )
    at = _open_app(path, monkeypatch)
    at.session_state["main_tabs"] = "设置"
    at.run()
    assert not at.exception
    markdown = _markdown_text(at)
    assert "运行优化（后台）" in markdown
    assert "优化计划与预期效果（执行前告知）" in markdown
    assert "自库维护（备份 + 压缩）" in markdown
    captions = " ".join(item.value for item in at.caption)
    assert "不删除用户文件" in captions
    labels = {button.label for button in at.button}
    assert {"执行已授权优化", "一键回滚优化改动"} <= labels


def test_settings_execute_experience_and_rollback(tmp_path, monkeypatch):
    """在设置页确认后执行可逆体验优化，并一键回滚恢复原值。"""
    path = tmp_path / "flow.sqlite3"
    monkeypatch.setenv("MATHCOACH_DB", str(path))
    settings = OptimizationSettings(
        first_prompt_done=True,
        enabled=True,
        actions=frozenset({ActionId.EXPERIENCE}),
        strategy=StrategyParams(),
    )
    assert save_optimization_settings(settings, path)
    store = SQLiteSettingsStore(path)
    try:
        store.set_many(
            {
                "celebrations_enabled": True,
                "reduce_motion": False,
                "background_theme": "paper",
            }
        )
    finally:
        store.close()

    at = _open_app(path, monkeypatch)
    at.session_state["main_tabs"] = "设置"
    at.run()
    assert not at.exception
    confirm = next(
        box
        for box in at.checkbox
        if "确认立即执行已授权动作" in box.label
    )
    confirm.set_value(True).run()
    assert not at.exception
    _click(at, "执行已授权优化")
    assert not at.exception
    values = read_raw_values(path)
    assert values["celebrations_enabled"] is False
    assert values["reduce_motion"] is True
    assert values["background_theme"] == "none"
    assert len(pending_runs()) == 1
    assert "最近一次执行结果" in _markdown_text(at)

    _click(at, "一键回滚优化改动")
    assert not at.exception
    values = read_raw_values(path)
    assert values["celebrations_enabled"] is True
    assert values["reduce_motion"] is False
    assert values["background_theme"] == "paper"
    assert pending_runs() == []
    audit = AuditLog(tmp_path / "optimization" / "audit.jsonl")
    actions = [record["action_id"] for record in audit.read_all()]
    assert "experience" in actions and "rollback" in actions
    assert audit.verify_chain()[0] is True
