"""统一清除学习数据：主库历史/会话快照与各旁路库都必须清空。"""
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from streamlit.testing.v1 import AppTest

from mathcoach.memory.cleanup import (
    AuxiliaryStore,
    auxiliary_stores,
    clear_auxiliary_stores,
)
from mathcoach.memory.settings_repo import SQLiteSettingsStore
from mathcoach.memory.sqlite_repo import SQLiteRepository
from mathcoach.scratchpad import ScratchStore

APP_PATH = Path(__file__).resolve().parents[1] / "app.py"
NOW = datetime(2026, 12, 11, 9, 0, tzinfo=timezone.utc)
EXPECTED_STORES = {
    "steps",
    "dialog",
    "recall",
    "kc",
    "representation",
    "scratch",
    "study",
}


def _prepare_env(tmp_path, monkeypatch) -> Path:
    """把主库与旁路库全部指向临时目录。"""
    db = tmp_path / "mathcoach.sqlite3"
    monkeypatch.setenv("MATHCOACH_DB", str(db))
    monkeypatch.setenv("MATHCOACH_STEP_DB", str(tmp_path / "steps.sqlite3"))
    monkeypatch.setenv("MATHCOACH_DIALOG_DB", str(tmp_path / "dialog.sqlite3"))
    monkeypatch.setenv("MATHCOACH_KC_DB", str(tmp_path / "kc.sqlite3"))
    monkeypatch.setenv("MATHCOACH_RECALL_DB", str(tmp_path / "recall.sqlite3"))
    monkeypatch.setenv(
        "MATHCOACH_REPRESENTATION_DB",
        str(tmp_path / "representation.sqlite3"),
    )
    scratch = tmp_path / "scratch.sqlite3"
    monkeypatch.setenv("MATHCOACH_SCRATCH_DB", str(scratch))
    monkeypatch.setenv("MATHCOACH_STUDY_DB", str(tmp_path / "study.sqlite3"))
    return scratch


def test_settings_clear_button_removes_scratchpad(tmp_path, monkeypatch):
    """设置页的清除入口也必须清空草稿库。"""
    scratch = _prepare_env(tmp_path, monkeypatch)
    at = AppTest.from_file(APP_PATH, default_timeout=20).run()
    at.selectbox[0].select("hs-trig-002").run()
    next(
        item for item in at.text_input if item.label == "今天想练到什么？"
    ).set_value("搞懂同角关系")
    next(
        button for button in at.button if button.label == "确认目标"
    ).click().run()
    next(
        button for button in at.button if button.label == "开始小测"
    ).click().run()
    next(
        box for box in at.text_area if box.label == "草稿内容"
    ).set_value("清除前草稿").run()

    at.session_state["main_tabs"] = "设置"
    at.run()
    next(
        item for item in at.text_input if item.label == "输入 DELETE 确认"
    ).set_value("DELETE")
    next(
        button for button in at.button if button.label == "永久清除学习数据"
    ).click().run()

    assert not at.exception
    assert any("学习数据已清除" in item.value for item in at.success)
    store = ScratchStore(scratch)
    try:
        assert store.load("hs-trig-002-e1") == ""
    finally:
        store.close()


def test_auxiliary_inventory_covers_all_side_stores():
    """旁路库清单覆盖步骤、追问、召回、影子掌握、表示与草稿。"""
    stores = {store.key: store for store in auxiliary_stores()}

    assert set(stores) == EXPECTED_STORES
    assert {"step_runs", "step_attempts"} <= set(stores["steps"].tables)
    assert "dialog_events" in stores["dialog"].tables
    assert "recall_events" in stores["recall"].tables
    assert "kc_mastery_shadow" in stores["kc"].tables
    assert "representation_events" in stores["representation"].tables
    assert "scratch_entries" in stores["scratch"].tables
    assert {
        "learning_sections",
        "learning_doubts",
        "ai_papers",
        "ai_attempts",
        "ai_tutor_events",
    } <= set(stores["study"].tables)


def test_clear_auxiliary_stores_removes_rows_in_every_table(tmp_path):
    """每条旁路表的行都被删除，并返回正确计数。"""
    overrides = {
        store.key: tmp_path / f"{store.key}.sqlite3"
        for store in auxiliary_stores()
    }
    stores = auxiliary_stores(overrides)
    for store in stores:
        with sqlite3.connect(store.path) as connection:
            for table in store.tables:
                connection.execute(
                    f"CREATE TABLE {table} (id INTEGER PRIMARY KEY)"
                )
                connection.execute(f"INSERT INTO {table} DEFAULT VALUES")

    result = clear_auxiliary_stores(stores)
    assert result.failures == ()

    for store in stores:
        for table in store.tables:
            assert result.counts[f"{store.key}.{table}"] == 1
            with sqlite3.connect(store.path) as connection:
                remaining = connection.execute(
                    f"SELECT COUNT(*) FROM {table}"
                ).fetchone()[0]
            assert remaining == 0, f"{store.key}.{table} 仍有残留"


def test_clear_auxiliary_stores_reports_corrupt_database(tmp_path):
    """损坏的旁路库必须作为失败项返回，而不是静默跳过。"""
    path = tmp_path / "broken.sqlite3"
    path.write_bytes(b"not a sqlite database")

    result = clear_auxiliary_stores(
        [AuxiliaryStore("broken", path, ("entries",))]
    )

    assert result.counts == {}
    assert result.failures
    assert "broken" in result.failures[0]


def test_clear_main_data_removes_mastery_history_and_session(tmp_path):
    """主库清理必须覆盖掌握历史、会话快照，并执行 VACUUM。"""
    path = tmp_path / "main.sqlite3"
    repository = SQLiteRepository(path)
    repository.set_mastery("hs-001", 0.7, NOW)
    repository.save_session_snapshot({"card_id": "hs-001", "version": 1})
    repository.close()

    store = SQLiteSettingsStore(path)
    try:
        counts = store.clear_learning_data()
    finally:
        store.close()

    assert counts["mastery_history"] >= 1
    assert counts["active_session"] == 1
    reopened = SQLiteRepository(path)
    try:
        assert reopened.list_mastery_history("hs-001") == []
        assert reopened.load_session_snapshot() is None
    finally:
        reopened.close()
    with sqlite3.connect(path) as connection:
        assert connection.execute("PRAGMA freelist_count").fetchone()[0] == 0


def test_settings_clear_warns_when_auxiliary_store_fails(
    tmp_path, monkeypatch
):
    """旁路库损坏时，设置页必须提示失败而不是假装清理成功。"""
    scratch = _prepare_env(tmp_path, monkeypatch)
    scratch.write_bytes(b"not a sqlite database")

    at = AppTest.from_file(APP_PATH, default_timeout=20).run()
    at.session_state["main_tabs"] = "设置"
    at.run()
    next(
        item for item in at.text_input if item.label == "输入 DELETE 确认"
    ).set_value("DELETE")
    next(
        button for button in at.button if button.label == "永久清除学习数据"
    ).click().run()

    assert not at.exception
    assert any("未能清除" in item.value for item in at.warning)
