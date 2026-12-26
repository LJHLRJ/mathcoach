"""设置页备份与恢复区块：游客禁用、按需生成与下载入口。"""
from __future__ import annotations

from pathlib import Path

from streamlit.testing.v1 import AppTest

from mathcoach.domain.models import Consent
from mathcoach.memory.sqlite_repo import SQLiteRepository

APP_PATH = Path(__file__).resolve().parents[1] / "app.py"


def _open_settings(path: Path, monkeypatch) -> AppTest:
    """打开应用并切换到设置页。"""
    monkeypatch.setenv("MATHCOACH_DB", str(path))
    at = AppTest.from_file(APP_PATH, default_timeout=20)
    at.run()
    at.session_state["main_tabs"] = "设置"
    at.run()
    return at


def test_settings_backup_section_guest_is_disabled(tmp_path, monkeypatch):
    """游客模式显示禁用提示且不提供生成备份按钮。"""
    path = tmp_path / "guest.sqlite3"
    repository = SQLiteRepository(path)
    repository.save_consent(Consent(memory=False, mistake_book=False))
    repository.close()

    at = _open_settings(path, monkeypatch)

    assert not at.exception
    markdown = " ".join(element.value for element in at.markdown)
    assert "备份与恢复" in markdown
    assert any("不提供备份或恢复" in info.value for info in at.info)
    assert not [
        button for button in at.button if button.label == "生成备份文件"
    ]


def test_settings_backup_section_generates_download(tmp_path, monkeypatch):
    """非游客模式可生成备份并出现下载入口与校验控件。"""
    at = _open_settings(tmp_path / "backup-ui.sqlite3", monkeypatch)

    assert not at.exception
    markdown = " ".join(element.value for element in at.markdown)
    captions = " ".join(element.value for element in at.caption)
    assert "备份与恢复" in markdown
    assert "备份仅包含主库与 7 个旁路学习库" in captions
    assert any(
        box.label == "备份口令（可选）" for box in at.text_input
    )
    assert any(
        box.label == "输入 RESTORE 确认恢复" for box in at.text_input
    )
    assert any(
        button.label == "生成备份文件" for button in at.button
    )

    at.button(key="settings_prepare_backup").click()
    at.run()

    assert not at.exception
    downloads = [
        button.label for button in at.download_button
    ]
    assert "下载备份文件" in downloads
    captions = " ".join(element.value for element in at.caption)
    assert "未加密" in captions
