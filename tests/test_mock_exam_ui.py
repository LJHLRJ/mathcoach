"""模拟考试界面：配置组卷、无提示作答、交卷报告、超时恢复与游客隔离。"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from streamlit.testing.v1 import AppTest

from mathcoach.domain.models import Consent
from mathcoach.exam import build_exam_report
from mathcoach.memory.sqlite_repo import SQLiteRepository
from mathcoach.ui.theme import THEME_CSS

ROOT = Path(__file__).resolve().parents[1]
APP_PATH = ROOT / "app.py"
EXAM_PAGE_PATH = ROOT / "mathcoach" / "ui" / "exam_page.py"


def _prepare_env(tmp_path: Path, monkeypatch) -> Path:
    """把主库与旁路库指向临时目录，返回主库路径。"""
    db = tmp_path / "exam.sqlite3"
    monkeypatch.setenv("MATHCOACH_DB", str(db))
    monkeypatch.setenv("MATHCOACH_STUDY_DB", str(tmp_path / "study.sqlite3"))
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


def _open_app() -> AppTest:
    """打开应用并确认首屏无异常。"""
    at = AppTest.from_file(APP_PATH, default_timeout=30)
    at.run()
    assert not at.exception
    return at


def _select_mode(at: AppTest, label: str) -> None:
    """切换侧栏功能模式。"""
    next(
        box for box in at.selectbox if box.label == "功能"
    ).select(label).run()
    assert not at.exception


def _start_exam(
    at: AppTest,
    *,
    stage: str = "高中",
    count: int = 5,
    minutes: int = 10,
) -> None:
    """进入模拟考试并按参数开始组卷。"""
    _select_mode(at, "模拟考试")
    assert at.subheader[0].value == "模拟考试"
    next(
        box for box in at.selectbox if box.label == "学段范围"
    ).select(stage).run()
    assert not at.exception
    next(box for box in at.selectbox if box.label == "题量").select(count)
    next(
        box for box in at.selectbox if box.label == "限时（分钟）"
    ).select(minutes)
    at.button(key="exam_start").click().run()
    assert not at.exception


def _wrong_answer(question) -> str:
    """构造一道必然判错的作答。"""
    if question.kind.value == "choice" and question.options:
        for option in question.options:
            if option != question.answer:
                return option
    return "___wrong_answer___"


def _answer_current(at: AppTest, value: str) -> None:
    """给当前题填写答案并重跑。"""
    state = at.session_state["exam_state"]
    question = state.paper.questions[state.index]
    if question.kind.value == "choice":
        radio = next(
            item for item in at.radio if item.label == "选择答案"
        )
        radio.set_value(value).run()
    else:
        box = next(
            item
            for item in at.text_input
            if item.key and item.key.startswith("exam_answer_")
        )
        box.set_value(value).run()
    assert not at.exception


def test_exam_full_flow_reports_accuracy_and_writes_receipts(
    tmp_path, monkeypatch
):
    """模拟考试全流程：配置组卷、无提示作答、交卷报告与收据同步。"""
    _prepare_env(tmp_path, monkeypatch)
    at = _open_app()
    _start_exam(at, stage="高中", count=5, minutes=10)

    state = at.session_state["exam_state"]
    total = len(state.paper.questions)
    assert total == 5
    assert state.time_limit_s == 600
    assert state.paper.params["stage"] == "highschool"
    assert all(
        question.card_id.startswith("hs-") for question in state.paper.questions
    )
    captions = " ".join(item.value for item in at.caption)
    assert "剩余" in captions and "已答 0/5 题" in captions
    assert not any(
        button.label == "获取AI提示" for button in at.button
    )
    assert not any("参考答案" in item.value for item in at.markdown)

    for index in range(total):
        current = at.session_state["exam_state"]
        question = current.paper.questions[current.index]
        _answer_current(at, question.answer)
        if index < total - 1:
            at.button(key="exam_next").click().run()
        else:
            at.button(key="exam_submit").click().run()
        assert not at.exception

    finished = at.session_state["exam_state"]
    assert finished.finished is True
    assert finished.persisted is True
    assert finished.result is not None
    assert finished.result.correct_count == total
    assert finished.saved_attempts == total
    assert finished.saved_receipts == total
    assert finished.saved_mistakes == 0
    assert any("模拟考试完成" in item.value for item in at.success)
    assert any(
        "同步收据 5 张" in item.value for item in at.caption
    )
    report = build_exam_report(finished)
    assert report.accuracy == 1.0
    assert report.weak_kps == ()
    assert any(
        expander.label == "错题解析（0）" for expander in at.expander
    )
    assert any(
        "暂无薄弱知识点" in item.value for item in at.caption
    )


def test_exam_wrong_answers_write_mistakes_and_open_mistake_book(
    tmp_path, monkeypatch
):
    """答错交卷后写入错题本、展示薄弱知识点并可切换到错题本。"""
    _prepare_env(tmp_path, monkeypatch)
    at = _open_app()
    _start_exam(at, stage="高中", count=5, minutes=10)
    state = at.session_state["exam_state"]
    total = len(state.paper.questions)
    first = state.paper.questions[0]
    _answer_current(at, _wrong_answer(first))
    at.button(key="exam_submit").click().run()

    assert not at.exception
    finished = at.session_state["exam_state"]
    assert finished.finished is True
    assert finished.persisted is True
    assert finished.saved_receipts == 0
    assert finished.saved_mistakes == total
    report = build_exam_report(finished)
    assert report.correct == 0
    assert any(
        item.card_id == first.card_id for item in report.weak_kps
    )
    assert any(
        expander.label == f"错题解析（{total}）" for expander in at.expander
    )
    assert any(
        "薄弱知识点" in item.value for item in at.markdown
    )

    repository = at.session_state["repository"]
    assert len(repository.list_mistakes(limit=None)) == total

    at.button(key="exam_open_mistakes").click().run()
    assert not at.exception
    assert at.session_state["main_tabs"] == "错题本"
    assert any(subheader.value == "错题本" for subheader in at.subheader)


def test_exam_refresh_restores_progress_and_timeout_submits(
    tmp_path, monkeypatch
):
    """刷新后恢复考试进度与计时，超时自动交卷并清理快照。"""
    _prepare_env(tmp_path, monkeypatch)
    at = _open_app()
    _start_exam(at, stage="高中", count=5, minutes=10)
    state = at.session_state["exam_state"]
    question = state.paper.questions[0]
    _answer_current(at, question.answer)
    at.button(key="exam_next").click().run()
    assert not at.exception
    assert at.session_state["exam_state"].index == 1

    restored = _open_app()
    assert restored.session_state["app_mode"] == "模拟考试"
    exam_state = restored.session_state["exam_state"]
    assert exam_state.index == 1
    assert exam_state.answers[question.exercise_id] == question.answer
    assert any(
        "已恢复上次模拟考试" in item.value for item in restored.info
    )

    exam_state.started_at = datetime.now(timezone.utc) - timedelta(
        seconds=exam_state.time_limit_s + 5
    )
    restored.run()
    assert not restored.exception
    finished = restored.session_state["exam_state"]
    assert finished.finished is True
    assert finished.timed_out is True
    assert any("模拟考试完成" in item.value for item in restored.success)
    assert any(
        "时间到自动交卷" in item.value for item in restored.caption
    )
    repository = restored.session_state["repository"]
    assert repository.load_session_snapshot() is None

    restored.button(key="exam_restart").click().run()
    assert not restored.exception
    assert "exam_state" not in restored.session_state
    assert any(
        subheader.value == "模拟考试" for subheader in restored.subheader
    )
    assert any(
        button.key == "exam_start" for button in restored.button
    )


def test_exam_guest_mode_keeps_learning_data_out_of_sqlite(
    tmp_path, monkeypatch
):
    """游客模式完成模拟考试不写入学习数据表，报告仍可查看。"""
    db = _prepare_env(tmp_path, monkeypatch)
    repository = SQLiteRepository(db)
    repository.save_consent(Consent(memory=False, mistake_book=False))
    repository.close()

    at = _open_app()
    _start_exam(at, stage="高中", count=5, minutes=10)
    assert any("游客模式" in item.value for item in at.info)
    state = at.session_state["exam_state"]
    question = state.paper.questions[0]
    _answer_current(at, _wrong_answer(question))
    at.button(key="exam_submit").click().run()

    assert not at.exception
    finished = at.session_state["exam_state"]
    assert finished.finished is True
    assert finished.saved_receipts == 0
    assert finished.saved_mistakes == 0
    assert any("模拟考试完成" in item.value for item in at.success)

    check = SQLiteRepository(db)
    try:
        assert check.list_mistakes(limit=None) == []
        assert check.list_receipts(limit=None) == []
        assert check.get_mastery(question.card_id) is None
    finally:
        check.close()


def test_exam_page_responsive_layout_contract():
    """模拟考试沿用响应式列布局与小屏堆叠样式。"""
    source = EXAM_PAGE_PATH.read_text(encoding="utf-8")
    assert "st.columns(" in source
    assert "min-width" not in source
    assert "@media (max-width: 768px)" in THEME_CSS
    assert "flex: 1 1 100% !important" in THEME_CSS
