"""草稿纸 UI：自动保存、恢复、清空、按题隔离与游客降级。"""
from pathlib import Path

from streamlit.testing.v1 import AppTest

from mathcoach.scratchpad import ScratchStore

APP_PATH = Path(__file__).resolve().parents[1] / "app.py"


def _prepare(tmp_path, monkeypatch) -> Path:
    """设置独立数据库并返回草稿库路径。"""
    scratch = tmp_path / "scratch.sqlite3"
    monkeypatch.setenv(
        "MATHCOACH_DB", str(tmp_path / "mathcoach.sqlite3")
    )
    monkeypatch.setenv(
        "MATHCOACH_STEP_DB", str(tmp_path / "steps.sqlite3")
    )
    monkeypatch.setenv(
        "MATHCOACH_DIALOG_DB", str(tmp_path / "dialog.sqlite3")
    )
    monkeypatch.setenv(
        "MATHCOACH_KC_DB", str(tmp_path / "kc.sqlite3")
    )
    monkeypatch.setenv("MATHCOACH_SCRATCH_DB", str(scratch))
    return scratch


def _click(at: AppTest, label: str) -> None:
    """按按钮文本点击并重跑。"""
    next(button for button in at.button if button.label == label).click().run()
    assert not at.exception


def _open_quiz(at: AppTest, card_id: str = "hs-trig-002") -> None:
    """选择卡片并进入小测第一题。"""
    at.selectbox[0].select(card_id).run()
    at.text_input[0].set_value("搞懂同角关系")
    _click(at, "确认目标")
    _click(at, "开始小测")


def _scratch_box(at: AppTest):
    """返回当前草稿文本域。"""
    return next(box for box in at.text_area if box.label == "草稿内容")


def test_scratch_autosaves_and_restores_after_refresh(
    tmp_path, monkeypatch
) -> None:
    """输入后即时落盘，新会话重新打开可恢复。"""
    scratch = _prepare(tmp_path, monkeypatch)
    text = "先写 cos²x=1-sin²x\n标注：第一象限取正 √"
    at = AppTest.from_file(APP_PATH, default_timeout=20).run()
    _open_quiz(at)
    _scratch_box(at).set_value(text).run()

    assert not at.exception
    store = ScratchStore(scratch)
    try:
        assert store.load("hs-trig-002-e1") == text
    finally:
        store.close()

    restored = AppTest.from_file(
        APP_PATH, default_timeout=20
    ).run()

    # 刷新后答题会话也会恢复，因此不再重新选卡/确认目标
    assert not restored.exception
    assert _scratch_box(restored).value == text


def test_clear_button_removes_widget_and_storage(
    tmp_path, monkeypatch
) -> None:
    """一键清空同时清空文本域与本地库。"""
    scratch = _prepare(tmp_path, monkeypatch)
    at = AppTest.from_file(APP_PATH, default_timeout=20).run()
    _open_quiz(at)
    _scratch_box(at).set_value("待清空").run()

    _click(at, "清空草稿")

    assert _scratch_box(at).value == ""
    store = ScratchStore(scratch)
    try:
        assert store.load("hs-trig-002-e1") == ""
    finally:
        store.close()


def test_scratch_is_isolated_per_exercise_and_does_not_block_grading(
    tmp_path, monkeypatch
) -> None:
    """换题后草稿隔离，且草稿不影响正常判分。"""
    scratch = _prepare(tmp_path, monkeypatch)
    at = AppTest.from_file(APP_PATH, default_timeout=20).run()
    _open_quiz(at)
    _scratch_box(at).set_value("e1 草稿").run()

    next(
        radio for radio in at.radio if radio.label == "选择答案"
    ).set_value("sin²x+cos²x=1")
    _click(at, "提交答案")
    assert any("答对了" in item.value for item in at.success)

    _click(at, "继续")
    assert _scratch_box(at).value == ""
    _scratch_box(at).set_value("e2 草稿").run()

    store = ScratchStore(scratch)
    try:
        assert store.load("hs-trig-002-e1") == "e1 草稿"
        assert store.load("hs-trig-002-e2") == "e2 草稿"
    finally:
        store.close()


def test_guest_mode_keeps_scratch_in_memory_only(
    tmp_path, monkeypatch
) -> None:
    """游客模式不创建草稿库，内容只在当前会话保留。"""
    scratch = _prepare(tmp_path, monkeypatch)
    at = AppTest.from_file(APP_PATH, default_timeout=20).run()
    next(
        toggle
        for toggle in at.toggle
        if toggle.label == "保存学习收据（本机）"
    ).set_value(False).run()
    next(
        toggle
        for toggle in at.toggle
        if toggle.label == "记录错题本（本机）"
    ).set_value(False).run()
    _open_quiz(at)

    _scratch_box(at).set_value("游客草稿").run()

    assert not at.exception
    assert _scratch_box(at).value == "游客草稿"
    assert not scratch.exists()


def test_scratchpad_is_available_in_hint_phase(
    tmp_path, monkeypatch
) -> None:
    """答错进入提示页后仍可继续编辑同一题草稿。"""
    scratch = _prepare(tmp_path, monkeypatch)
    at = AppTest.from_file(APP_PATH, default_timeout=20).run()
    _open_quiz(at)

    next(
        radio for radio in at.radio if radio.label == "选择答案"
    ).set_value("sin²x−cos²x=1")
    _click(at, "提交答案")

    _scratch_box(at).set_value("提示阶段草稿").run()

    assert not at.exception
    store = ScratchStore(scratch)
    try:
        assert store.load("hs-trig-002-e1") == "提示阶段草稿"
    finally:
        store.close()
