"""答题会话持久化：刷新后保留题号、已答记录与提示层级。"""
from datetime import datetime, timedelta, timezone
from pathlib import Path

from streamlit.testing.v1 import AppTest

from mathcoach.content.loader import load_content
from mathcoach.domain.models import Phase
from mathcoach.llm import build_provider
from mathcoach.memory.sqlite_repo import SQLiteRepository
from mathcoach.session.daily import (
    build_daily_questions,
    DailyState,
    daily_state_from_snapshot,
    daily_state_to_snapshot,
)
from mathcoach.session.engine import SessionEngine

APP_PATH = Path(__file__).resolve().parents[1] / "app.py"
CONTENT_ROOT = Path(__file__).resolve().parents[1] / "content"
CARD_ID = "hs-trig-002"
SIMPLE_CARD_ID = "grad-functional-001"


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


def _select_mode(at: AppTest, label: str) -> None:
    """切换侧栏功能模式。"""
    next(
        item for item in at.selectbox if item.label == "功能"
    ).select(label).run()
    assert not at.exception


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
    assert any("已恢复上次练习" in item.value for item in restored.info)


def test_daily_state_snapshot_roundtrip():
    """每日挑战快照保留题目、进度与计时起点。"""
    cards, _ = load_content(CONTENT_ROOT, strict=False)
    now = datetime(2026, 12, 11, 8, 0, tzinfo=timezone.utc)
    state = DailyState(
        date_key="daily-test",
        questions=build_daily_questions(cards, now.date()),
        started_at=now,
        question_started_at=now,
        index=2,
        correct=1,
    )

    data = daily_state_to_snapshot(state)
    restored = daily_state_from_snapshot(data, cards)

    assert restored is not None
    assert restored.date_key == state.date_key
    assert [item.exercise.id for item in restored.questions] == [
        item.exercise.id for item in state.questions
    ]
    assert restored.started_at == state.started_at
    assert restored.question_started_at == state.question_started_at
    assert restored.index == 2
    assert restored.correct == 1


def test_daily_state_snapshot_rejects_missing_exercise():
    """内容里找不到题目时拒绝恢复，避免串题。"""
    cards, _ = load_content(CONTENT_ROOT, strict=False)
    now = datetime(2026, 12, 11, 8, 0, tzinfo=timezone.utc)
    state = DailyState(
        date_key="daily-test",
        questions=build_daily_questions(cards, now.date()),
        started_at=now,
    )
    data = daily_state_to_snapshot(state)
    data["questions"][0]["exercise_id"] = "missing-exercise"

    assert daily_state_from_snapshot(data, cards) is None


def test_daily_refresh_restores_progress(tmp_path, monkeypatch):
    """每日挑战刷新后仍停在原进度，并显示恢复提示。"""
    _prepare(tmp_path, monkeypatch)
    at = AppTest.from_file(APP_PATH, default_timeout=20).run()
    _select_mode(at, "每日挑战")
    _click(at, "开始 5 分钟挑战")

    before = at.session_state["daily_state"]
    restored = AppTest.from_file(APP_PATH, default_timeout=20).run()

    assert not restored.exception
    assert restored.session_state["app_mode"] == "每日挑战"
    state = restored.session_state["daily_state"]
    assert state.started_at == before.started_at
    assert state.index == before.index
    assert [item.exercise.id for item in state.questions] == [
        item.exercise.id for item in before.questions
    ]
    assert any("已恢复上次每日挑战" in item.value for item in restored.info)


def test_challenge_refresh_restores_progress(tmp_path, monkeypatch):
    """挑战赛刷新后仍停在原进度，并显示恢复提示。"""
    _prepare(tmp_path, monkeypatch)
    at = AppTest.from_file(APP_PATH, default_timeout=20).run()
    _select_mode(at, "挑战赛")
    _click(at, "开始挑战赛")

    before = at.session_state["challenge_state"]
    restored = AppTest.from_file(APP_PATH, default_timeout=20).run()

    assert not restored.exception
    assert restored.session_state["app_mode"] == "挑战赛"
    state = restored.session_state["challenge_state"]
    assert state.started_at == before.started_at
    assert state.index == before.index
    assert [item.exercise.id for item in state.questions] == [
        item.exercise.id for item in before.questions
    ]
    assert any("已恢复上次挑战赛" in item.value for item in restored.info)


def test_expired_snapshot_is_discarded(tmp_path, monkeypatch):
    """超过 TTL 的快照不再恢复。"""
    db = _prepare(tmp_path, monkeypatch)
    card = _card()
    engine = SessionEngine(card=card, provider=build_provider())
    engine.confirm_goal("搞懂同角关系")
    engine.begin_quiz()
    repository = SQLiteRepository(db)
    try:
        repository.save_session_snapshot(
            {
                "version": 2,
                "kind": "quiz",
                "app_mode": "陪练",
                "saved_at": (
                    datetime.now(timezone.utc) - timedelta(hours=25)
                ).isoformat(),
                "payload": engine.snapshot(),
            }
        )
    finally:
        repository.close()

    at = AppTest.from_file(APP_PATH, default_timeout=20).run()

    assert not at.exception
    assert at.session_state["engine"].state.phase is Phase.GOAL_CONFIRM


def test_quiz_wrapup_clears_snapshot(tmp_path, monkeypatch):
    """主小测进入收尾页后清理快照，新会话从目标确认开始。"""
    db = _prepare(tmp_path, monkeypatch)
    at = AppTest.from_file(APP_PATH, default_timeout=20).run()
    at.selectbox[0].select(SIMPLE_CARD_ID).run()
    at.text_input[0].set_value("搞懂泛函")
    _click(at, "确认目标")
    _click(at, "开始小测")

    next(
        radio for radio in at.radio if radio.label == "选择答案"
    ).set_value("三角不等式")
    _click(at, "提交答案")
    _click(at, "继续")

    next(
        item for item in at.text_input if item.label == "输入答案"
    ).set_value("x=y")
    _click(at, "提交答案")
    _click(at, "继续")

    next(
        radio for radio in at.radio if radio.label == "判断"
    ).set_value("对")
    _click(at, "提交答案")
    _click(at, "继续")

    assert at.session_state["engine"].state.phase is Phase.WRAPUP
    repository = SQLiteRepository(db)
    try:
        assert repository.load_session_snapshot() is None
    finally:
        repository.close()

    restored = AppTest.from_file(APP_PATH, default_timeout=20).run()
    assert restored.session_state["engine"].state.phase is Phase.GOAL_CONFIRM
