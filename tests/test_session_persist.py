"""答题会话持久化：刷新后保留题号、已答记录与提示层级。"""
from pathlib import Path

from streamlit.testing.v1 import AppTest

from mathcoach.content.loader import load_content
from mathcoach.domain.models import Phase
from mathcoach.llm import build_provider
from mathcoach.memory.sqlite_repo import SQLiteRepository
from mathcoach.session.engine import SessionEngine

APP_PATH = Path(__file__).resolve().parents[1] / "app.py"
CONTENT_ROOT = Path(__file__).resolve().parents[1] / "content"
CARD_ID = "hs-trig-002"


def _card():
    """取固定测试卡片。"""
    cards, _ = load_content(CONTENT_ROOT, strict=False)
    return next(card for card in cards if card.id == CARD_ID)


def _prepare(tmp_path, monkeypatch) -> Path:
    """把主库与所有旁路库指向临时目录。"""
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
    monkeypatch.setenv("MATHCOACH_SCRATCH_DB", str(tmp_path / "scratch.sqlite3"))
    return db


def _click(at: AppTest, label: str) -> None:
    """按按钮文本点击并重跑。"""
    next(button for button in at.button if button.label == label).click().run()
    assert not at.exception


def _open_quiz(at: AppTest) -> None:
    """选择卡片并进入小测第一题。"""
    at.selectbox[0].select(CARD_ID).run()
    at.text_input[0].set_value("搞懂同角关系")
    _click(at, "确认目标")
    _click(at, "开始小测")


def test_engine_snapshot_restores_position_attempts_and_hint():
    """快照恢复题目位置、已答记录、提示层级与收据。"""
    card = _card()
    engine = SessionEngine(card=card, provider=build_provider())
    engine.confirm_goal("搞懂同角关系")
    engine.begin_quiz()
    engine.submit_answer("sin²x−cos²x=1")
    engine.retry()
    engine.submit_answer(card.exercises[0].answer)
    engine.advance()

    snapshot = engine.snapshot()
    restored = SessionEngine(card=card, provider=build_provider())

    assert restored.restore(snapshot) is True
    assert restored.current_exercise.id == card.exercises[1].id
    assert restored.state.phase is Phase.QUIZ
    assert restored.state.hint_level == 1
    assert len(restored.state.attempts) == 2
    assert len(restored.receipts) == 1
    assert restored.view.title.startswith("小测 · 第 2 / 3 题")


def test_engine_snapshot_rejects_other_card():
    """卡片不匹配时拒绝恢复，避免串题。"""
    card = _card()
    engine = SessionEngine(card=card, provider=build_provider())
    snapshot = engine.snapshot()
    snapshot["card_id"] = "another-card"

    other = SessionEngine(card=card, provider=build_provider())
    assert other.restore(snapshot) is False


def test_sqlite_repository_session_snapshot_roundtrip(tmp_path):
    """会话快照可写入/读取/清除 SQLite。"""
    repository = SQLiteRepository(tmp_path / "session.sqlite3")
    try:
        assert repository.load_session_snapshot() is None
        repository.save_session_snapshot({"version": 1, "card_id": CARD_ID})
        assert repository.load_session_snapshot() == {
            "version": 1,
            "card_id": CARD_ID,
        }
        repository.clear_session_snapshot()
        assert repository.load_session_snapshot() is None
    finally:
        repository.close()


def test_refresh_restores_hint_state(tmp_path, monkeypatch):
    """新会话重新打开时仍停在同一题、提示层级与已答记录。"""
    _prepare(tmp_path, monkeypatch)
    at = AppTest.from_file(APP_PATH, default_timeout=20).run()
    _open_quiz(at)

    wrong = "sin²x−cos²x=1"
    next(
        radio for radio in at.radio if radio.label == "选择答案"
    ).set_value(wrong)
    _click(at, "提交答案")

    before = at.session_state["engine"]
    assert before.state.phase is Phase.HINT
    assert before.state.exercise_id == f"{CARD_ID}-e1"
    assert before.state.hint_level == 2
    assert len(before.state.attempts) == 1

    restored = AppTest.from_file(APP_PATH, default_timeout=20).run()
    engine = restored.session_state["engine"]

    assert not restored.exception
    assert engine.card.id == CARD_ID
    assert engine.state.phase is Phase.HINT
    assert engine.state.exercise_id == f"{CARD_ID}-e1"
    assert engine.state.hint_level == 2
    assert engine.state.attempts == before.state.attempts
