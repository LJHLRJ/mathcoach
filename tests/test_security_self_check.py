"""本应用安全自检：范围扫描、风险分级、本地存储、开关、后台调度与界面。"""
from __future__ import annotations

import os
import sqlite3
import time
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from mathcoach.domain.models import Consent
from mathcoach.memory.settings_repo import SQLiteSettingsStore
from mathcoach.security import self_check as sc

ROOT = Path(__file__).resolve().parents[1]
APP_PATH = ROOT / "app.py"
PERSISTENT = Consent(memory=True, mistake_book=True)
NOW = datetime(2026, 12, 26, 9, 0, tzinfo=timezone.utc)


def _chmod_private(path: Path) -> None:
    """在 POSIX 平台收紧测试文件权限，避免默认 0644 被权限检查命中。"""
    if os.name == "nt":
        return
    try:
        os.chmod(path, 0o700 if path.is_dir() else 0o600)
    except OSError:
        pass


def _build_targets(tmp_path: Path):
    """构造干净的数据目录、有效备份、有效数据库与本地密钥文件。"""
    data = tmp_path / "data"
    backups = tmp_path / "backups"
    secrets = tmp_path / "secrets"
    for folder in (data, backups, secrets):
        folder.mkdir(parents=True)
        _chmod_private(folder)
    main_db = data / "main.sqlite3"
    connection = sqlite3.connect(main_db)
    try:
        connection.execute("CREATE TABLE t (x INTEGER)")
        connection.execute("INSERT INTO t VALUES (1)")
        connection.commit()
    finally:
        connection.close()
    _chmod_private(main_db)
    backup = backups / "good.mcbak"
    with zipfile.ZipFile(backup, "w") as archive:
        archive.writestr("manifest.json", '{"format": "mathcoach-backup/1"}')
    _chmod_private(backup)
    secret = secrets / "secrets.local"
    secret.write_text("{}", encoding="utf-8")
    _chmod_private(secret)
    targets = sc.SelfCheckTargets(
        scan_dirs=(data, backups, secrets),
        database_files=(main_db,),
        backup_dir=backups,
        secret_files=(secret,),
    )
    paths = {
        "data": data,
        "backups": backups,
        "secrets": secrets,
        "main_db": main_db,
        "backup": backup,
        "secret": secret,
    }
    return targets, paths


def test_clean_scan_and_notification_contract(tmp_path):
    """干净目标扫描无风险，通知正文含统计且以结果仅供参考结尾。"""
    targets, _paths = _build_targets(tmp_path)
    report = sc.scan_targets(targets, now=NOW)

    assert report.checked_files == 3
    assert report.risk_count == 0
    assert report.risk_counts == {"high": 0, "medium": 0, "low": 0}
    assert report.local_only is True
    assert report.disclaimer == sc.DISCLAIMER_TEXT
    assert report.platform
    assert report.started_at == NOW.isoformat()
    assert report.finished_at

    body = sc.notification_body(report)
    assert body.endswith("结果仅供参考")
    assert "3 个文件" in body
    assert "0 个风险项" in body
    assert "高风险 0 项" in body
    assert "中风险 0 项" in body
    assert "低风险 0 项" in body
    assert sc.LOCAL_STORAGE_NOTICE in body


def test_risky_files_detected_with_levels(tmp_path):
    """损坏数据库、异常备份与可执行文件按风险等级被识别并排序。"""
    targets, paths = _build_targets(tmp_path)
    corrupt_db = paths["data"] / "broken.sqlite3"
    corrupt_db.write_bytes(b"not a sqlite database")
    _chmod_private(corrupt_db)
    empty_backup = paths["backups"] / "empty.mcbak"
    empty_backup.write_bytes(b"")
    _chmod_private(empty_backup)
    bad_backup = paths["backups"] / "bad.mcbak"
    bad_backup.write_bytes(b"broken zip")
    _chmod_private(bad_backup)
    executable = paths["data"] / "tool.exe"
    executable.write_bytes(b"MZ")
    _chmod_private(executable)
    scope = sc.SelfCheckTargets(
        scan_dirs=targets.scan_dirs,
        database_files=(*targets.database_files, corrupt_db),
        backup_dir=targets.backup_dir,
        secret_files=targets.secret_files,
    )

    report = sc.scan_targets(scope)

    assert report.checked_files == 7
    codes = {item.code for item in report.risk_items}
    assert "database_corrupt" in codes
    assert "backup_corrupt" in codes
    assert "suspicious_executable" in codes
    assert report.risk_counts["high"] >= 1
    assert report.risk_counts["medium"] >= 2
    assert all(item.level in sc.RISK_LEVELS for item in report.risk_items)
    levels = [item.level for item in report.risk_items]
    assert levels == sorted(
        levels, key=lambda level: sc.RISK_LEVEL_ORDER[level]
    )
    high = next(
        item for item in report.risk_items if item.code == "database_corrupt"
    )
    assert high.level == "high"
    assert Path(high.path) == corrupt_db
    assert high.suggestion


def test_symlink_in_app_scope_is_flagged(tmp_path):
    """应用范围内的符号链接被标记为中风险，不跟随其目标。"""
    targets, paths = _build_targets(tmp_path)
    outside = tmp_path / "outside.txt"
    outside.write_text("outside", encoding="utf-8")
    link = paths["data"] / "linked.txt"
    try:
        link.symlink_to(outside)
    except OSError:
        pytest.skip("当前环境不允许创建符号链接")

    report = sc.scan_targets(targets)

    symlinks = [item for item in report.risk_items if item.code == "symlink"]
    assert any(Path(item.path) == link for item in symlinks)
    assert all(item.level == "medium" for item in symlinks)
    assert not any(item.code == "file_permission" for item in symlinks)


@pytest.mark.skipif(os.name == "nt", reason="POSIX 权限位只在 POSIX 生效")
def test_posix_permission_risks(tmp_path):
    """POSIX 下过宽的密钥权限为高风险，数据库权限为中风险。"""
    targets, paths = _build_targets(tmp_path)
    os.chmod(paths["secret"], 0o644)
    os.chmod(paths["main_db"], 0o644)

    report = sc.scan_targets(targets)

    by_code = {item.code: item for item in report.risk_items}
    assert by_code["secret_permission"].level == "high"
    assert by_code["file_permission"].level == "medium"
    assert report.risk_counts["high"] == 1
    assert report.risk_counts["medium"] == 1


def test_report_roundtrip_and_local_storage(tmp_path):
    """报告序列化往返、损坏值回退与开关/报告本地持久化。"""
    targets, _paths = _build_targets(tmp_path)
    report = sc.scan_targets(targets)
    restored = sc.ScanReport.from_dict(report.to_dict())
    assert restored is not None
    assert restored.report_id == report.report_id
    assert restored.checked_files == report.checked_files
    assert restored.risk_items == report.risk_items
    assert restored.scanned_roots == report.scanned_roots
    assert sc.ScanReport.from_dict({"version": 99, "report_id": "x"}) is None
    assert sc.ScanReport.from_dict({"version": "bad"}) is None
    assert sc.ScanReport.from_dict({"version": 1, "report_id": ""}) is None

    payload = report.to_dict()
    payload["risk_items"] = [
        {"code": "x", "level": "high", "title": "标题"},
        "not-a-dict",
        {"code": "y", "level": "unknown", "title": "无效"},
    ]
    partial = sc.ScanReport.from_dict(payload)
    assert partial is not None
    assert len(partial.risk_items) == 1
    assert partial.risk_items[0].code == "x"

    path = tmp_path / "settings.sqlite3"
    assert sc.load_self_check_enabled(PERSISTENT, path) is False
    assert sc.save_self_check_enabled(PERSISTENT, True, path) is True
    assert sc.load_self_check_enabled(PERSISTENT, path) is True
    assert sc.save_last_report(PERSISTENT, report, path) is True
    loaded = sc.load_last_report(PERSISTENT, path)
    assert loaded is not None
    assert loaded.report_id == report.report_id

    store = SQLiteSettingsStore(path)
    try:
        store.set_many({sc.SELF_CHECK_LAST_REPORT_KEY: {"version": 99}})
    finally:
        store.close()
    assert sc.load_last_report(PERSISTENT, path) is None
    assert sc.save_self_check_enabled(PERSISTENT, False, path) is True
    assert sc.load_self_check_enabled(PERSISTENT, path) is False


def test_background_due_toggle_and_manual_record(tmp_path, monkeypatch):
    """开关关闭不扫描、到期才后台运行、关闭后停止、手动记录同步保存。"""
    targets, _paths = _build_targets(tmp_path)
    path = tmp_path / "settings.sqlite3"
    called: list[int] = []
    original = sc.run_self_check

    def spy(*args, **kwargs):
        called.append(1)
        return original(*args, **kwargs)

    monkeypatch.setattr(sc, "run_self_check", spy)
    assert (
        sc.run_background_self_check_if_due(
            PERSISTENT, path, targets=targets, now=NOW
        )
        is None
    )
    assert called == []

    assert sc.save_self_check_enabled(PERSISTENT, True, path) is True
    first = sc.run_background_self_check_if_due(
        PERSISTENT, path, targets=targets, now=NOW
    )
    assert first is not None
    assert first.trigger == "background"
    assert len(called) == 1
    loaded = sc.load_last_report(PERSISTENT, path)
    assert loaded is not None and loaded.report_id == first.report_id

    assert (
        sc.run_background_self_check_if_due(
            PERSISTENT,
            path,
            targets=targets,
            now=NOW + timedelta(hours=1),
        )
        is None
    )
    assert len(called) == 1

    second = sc.run_background_self_check_if_due(
        PERSISTENT,
        path,
        targets=targets,
        now=NOW + timedelta(hours=25),
    )
    assert second is not None
    assert second.trigger == "background"
    assert len(called) == 2

    assert sc.save_self_check_enabled(PERSISTENT, False, path) is True
    assert (
        sc.run_background_self_check_if_due(
            PERSISTENT,
            path,
            targets=targets,
            now=NOW + timedelta(days=3),
        )
        is None
    )
    assert len(called) == 2

    manual = sc.record_manual_self_check(
        PERSISTENT, path=path, targets=targets, now=NOW
    )
    assert manual.trigger == "manual"
    stored = sc.load_last_report(PERSISTENT, path)
    assert stored is not None and stored.trigger == "manual"
    assert sc.background_scan_due(None, now=NOW) is True
    assert sc.background_scan_due("bad", now=NOW) is True
    assert (
        sc.background_scan_due(
            NOW.isoformat(), now=NOW + timedelta(hours=23)
        )
        is False
    )
    assert (
        sc.background_scan_due(
            NOW.isoformat(), now=NOW + timedelta(hours=24)
        )
        is True
    )


def test_maybe_start_background_self_check_runs_worker(tmp_path):
    """开启且到期时启动守护线程并写入后台报告，未到期不重复启动。"""
    targets, _paths = _build_targets(tmp_path)
    path = tmp_path / "settings.sqlite3"
    assert sc.save_self_check_enabled(PERSISTENT, True, path) is True

    assert (
        sc.maybe_start_background_self_check(
            PERSISTENT, path, targets=targets
        )
        is True
    )
    deadline = time.time() + 5
    report = None
    while time.time() < deadline:
        report = sc.load_last_report(PERSISTENT, path)
        if report is not None:
            break
        time.sleep(0.05)
    assert report is not None
    assert report.trigger == "background"
    assert (
        sc.maybe_start_background_self_check(
            PERSISTENT, path, targets=targets
        )
        is False
    )


def test_guest_toggle_and_background_do_not_write_disk(tmp_path):
    """游客开关只写会话，后台入口返回 None 且不创建本地设置库。"""
    path = tmp_path / "guest.sqlite3"
    code = f"""
import streamlit as st
from mathcoach.domain.models import Consent
from mathcoach.security import self_check as sc

guest = Consent(memory=False, mistake_book=False)
before = sc.load_self_check_enabled(guest, path=Path({str(path)!r}))
saved = sc.save_self_check_enabled(guest, True, path=Path({str(path)!r}))
after = sc.load_self_check_enabled(guest, path=Path({str(path)!r}))
background = sc.run_background_self_check_if_due(
    guest, path=Path({str(path)!r})
)
st.session_state["result"] = (before, saved, after, background)
st.session_state["raw"] = st.session_state.get(
    sc.SELF_CHECK_SESSION_ENABLED_KEY
)
"""
    code = "from pathlib import Path\n" + code
    at = AppTest.from_string(code)
    at.run()

    assert not at.exception
    assert at.session_state["result"] == (False, True, True, None)
    assert at.session_state["raw"] is True
    assert not path.exists()


def test_ui_shows_toggle_notification_disclaimer_and_local_notice(tmp_path):
    """设置区块展示开关、本地告知、通知正文、KPI、固定免责声明并可关闭。"""
    targets, paths = _build_targets(tmp_path)
    settings_path = tmp_path / "ui-settings.sqlite3"
    script = f"""
from pathlib import Path
from mathcoach.domain.models import Consent
from mathcoach.security.self_check import SelfCheckTargets
from mathcoach.ui.security_self_check import render_security_self_check_section

targets = SelfCheckTargets(
    scan_dirs=(
        Path({str(paths["data"])!r}),
        Path({str(paths["backups"])!r}),
        Path({str(paths["secrets"])!r}),
    ),
    database_files=(Path({str(paths["main_db"])!r}),),
    backup_dir=Path({str(paths["backups"])!r}),
    secret_files=(Path({str(paths["secret"])!r}),),
)
render_security_self_check_section(
    Consent(memory=True, mistake_book=True),
    path=Path({str(settings_path)!r}),
    targets=targets,
)
"""
    at = AppTest.from_string(script, default_timeout=20)
    at.run()
    assert not at.exception

    markdown_text = " ".join(item.value for item in at.markdown)
    caption_text = " ".join(item.value for item in at.caption)
    assert "后台风险自检（仅本应用）" in markdown_text
    assert sc.LOCAL_STORAGE_NOTICE in caption_text
    toggle = next(
        item for item in at.toggle if item.key == "security_self_check_toggle"
    )
    assert toggle.value is False

    toggle.set_value(True).run()
    assert not at.exception
    assert sc.load_self_check_enabled(PERSISTENT, settings_path) is True

    at.button(key="security_self_check_run").click().run()
    assert not at.exception
    report = sc.load_last_report(PERSISTENT, settings_path)
    assert report is not None
    assert report.checked_files == 3
    assert report.risk_count == 0

    infos = [item.value for item in at.info]
    assert any(value.endswith("结果仅供参考") for value in infos)
    assert any(
        "3 个文件" in value and "0 个风险项" in value for value in infos
    )
    markdown_text = " ".join(item.value for item in at.markdown)
    assert sc.DISCLAIMER_TEXT in markdown_text
    assert "mc-selfcheck-disclaimer" in markdown_text
    assert "position: fixed" in markdown_text
    caption_text = " ".join(item.value for item in at.caption)
    assert sc.LOCAL_STORAGE_NOTICE in caption_text
    metric_labels = {item.label for item in at.metric}
    assert {"检查文件总数", "风险项数量", "高风险", "中风险", "低风险"} <= (
        metric_labels
    )

    toggle = next(
        item for item in at.toggle if item.key == "security_self_check_toggle"
    )
    toggle.set_value(False).run()
    assert not at.exception
    assert sc.load_self_check_enabled(PERSISTENT, settings_path) is False


def test_app_settings_page_contains_self_check_section(tmp_path, monkeypatch):
    """应用设置页接入本应用安全自检区块且默认关闭。"""
    db_file = tmp_path / "app-settings.sqlite3"
    monkeypatch.setenv("MATHCOACH_DB", str(db_file))
    for key, name in (
        ("MATHCOACH_STUDY_DB", "study.sqlite3"),
        ("MATHCOACH_STEP_DB", "steps.sqlite3"),
        ("MATHCOACH_DIALOG_DB", "dialog.sqlite3"),
        ("MATHCOACH_KC_DB", "kc.sqlite3"),
        ("MATHCOACH_RECALL_DB", "recall.sqlite3"),
        ("MATHCOACH_REPRESENTATION_DB", "representation.sqlite3"),
        ("MATHCOACH_SCRATCH_DB", "scratch.sqlite3"),
    ):
        monkeypatch.setenv(key, str(tmp_path / name))
    at = AppTest.from_file(APP_PATH, default_timeout=30)
    at.run()
    assert not at.exception
    at.session_state["main_tabs"] = "设置"
    at.run()
    assert not at.exception
    markdown_text = " ".join(item.value for item in at.markdown)
    assert "后台风险自检（仅本应用）" in markdown_text
    assert any(
        item.key == "security_self_check_toggle" for item in at.toggle
    )
    assert any(
        button.key == "security_self_check_run" for button in at.button
    )
    assert sc.load_self_check_enabled(PERSISTENT, db_file) is False
