"""AppTest：先学后做门禁/存疑联动与 AI 双模式界面全流程。"""
from __future__ import annotations

from pathlib import Path

from streamlit.testing.v1 import AppTest

from mathcoach.ai_practice.hint import answer_leaked
from mathcoach.study import StudyStore
from mathcoach.ui.theme import THEME_CSS

ROOT = Path(__file__).resolve().parents[1]
APP_PATH = ROOT / "app.py"


def _click(at: AppTest, label: str, *, index: int = 0) -> None:
    matches = [button for button in at.button if button.label == label]
    matches[index].click().run()


def _prepare_env(tmp_path, monkeypatch) -> tuple[Path, Path]:
    db = tmp_path / "mathcoach.sqlite3"
    study_db = tmp_path / "study.sqlite3"
    monkeypatch.setenv("MATHCOACH_DB", str(db))
    monkeypatch.setenv("MATHCOACH_STUDY_DB", str(study_db))
    return db, study_db


def test_mobile_theme_css_has_small_screen_rules():
    """主题包含小屏适配媒体查询与列堆叠规则。"""
    assert "@media (max-width: 768px)" in THEME_CSS
    assert "flex-wrap: wrap" in THEME_CSS


def test_learning_gate_doubt_and_session_hint_ui(tmp_path, monkeypatch):
    """知识点页三节解锁、存疑标记、练习关联与主流程 AI 提示。"""
    _, study_db = _prepare_env(tmp_path, monkeypatch)
    at = AppTest.from_file(APP_PATH, default_timeout=20)
    at.run()
    assert not at.exception
    mode_options = list(at.selectbox[1].options)
    assert "先学后做" in mode_options
    assert "AI 出题" in mode_options

    at.selectbox[0].select("hs-analytic-001").run()
    at.selectbox[1].select("先学后做").run()
    assert not at.exception
    assert at.subheader[0].value == "知识点浏览"
    assert any("知识点讲解" in item.label for item in at.expander)
    locked = next(
        button for button in at.button if button.label == "开始练习此知识点"
    )
    assert locked.disabled is True
    assert any("还需完成" in item.value for item in at.warning)

    note = next(
        item for item in at.text_input if item.label == "本节存疑备注（可选）"
    )
    note.set_value("为什么斜率是 x 的系数").run()
    _click(at, "标记存疑：知识点讲解")
    assert any("为什么斜率是 x 的系数" in item.value for item in at.caption)

    for title in ("知识点讲解", "基础概念说明", "典型例题分步解析"):
        _click(at, f"已读完：{title}")
    unlocked = next(
        button for button in at.button if button.label == "开始练习此知识点"
    )
    assert unlocked.disabled is False
    _click(at, "开始练习此知识点")

    assert not at.exception
    goal_input = next(
        item for item in at.text_input if item.label == "今天想练到什么？"
    )
    goal_input.set_value("搞懂直线方程")
    _click(at, "确认目标")
    _click(at, "开始小测")

    assert any("AI 提示与答疑" in item.value for item in at.markdown)
    assert any("你在学习时标记的存疑考点" in item.value for item in at.caption)
    engine = at.session_state["engine"]
    answer = engine.current_exercise.answer
    for expected_level in ("AI 提示 L1", "AI 提示 L2", "AI 提示 L3"):
        _click(at, "获取AI提示")
        infos = [item.value for item in at.info]
        assert any(expected_level in text for text in infos)
        assert all(not answer_leaked(text, answer) for text in infos)

    question_input = next(
        item
        for item in at.text_input
        if item.label == "向 AI 提问（结合当前知识点）"
    )
    question_input.set_value("第一步该怎么想？").run()
    _click(at, "向 AI 提问")
    assert any("AI 答疑" in item.value for item in at.info)
    assert all(not answer_leaked(item.value, answer) for item in at.info)

    question_input = next(
        item
        for item in at.text_input
        if item.label == "向 AI 提问（结合当前知识点）"
    )
    question_input.set_value("帮我写一首诗").run()
    _click(at, "向 AI 提问")
    assert any("只能围绕" in item.value for item in at.info)

    store = StudyStore(study_db)
    try:
        events = store.list_tutor_events(limit=50)
        assert len(events) >= 5
        assert sum(1 for event in events if event.kind == "hint") == 3
        assert sum(1 for event in events if event.kind == "question") == 2
        assert all(event.latency_ms < 2000 for event in events)
        assert store.get_progress("hs-analytic-001")
    finally:
        store.close()

    # 先学后做会话可一键返回知识点列表
    _click(at, "返回知识点列表")
    assert not at.exception
    assert at.subheader[0].value == "知识点浏览"
    # 浏览列表时“返回当前任务”不再误跳回练习会话
    _click(at, "返回当前任务")
    assert not at.exception
    assert at.subheader[0].value == "知识点浏览"

    # 学习档案接入学习行为/AI 数据概览
    at.session_state["main_tabs"] = "学习档案"
    at.run()
    assert not at.exception
    assert any(item.label == "学习行为数据概览" for item in at.expander)
    lines = [item.value for item in at.markdown]
    assert any("学习完成：1 个知识点（3 节）" in text for text in lines)
    assert any("存疑标记：1 条（未解决 1 条）" in text for text in lines)


def test_session_ai_hint_resets_after_new_session(tmp_path, monkeypatch):
    """重置会话后 AI 提示层级与旧提示不跨会话残留。"""
    _prepare_env(tmp_path, monkeypatch)
    at = AppTest.from_file(APP_PATH, default_timeout=20)
    at.run()

    goal = next(
        item for item in at.text_input if item.label == "今天想练到什么？"
    )
    goal.set_value("搞懂当前知识点")
    _click(at, "确认目标")
    _click(at, "开始小测")
    _click(at, "获取AI提示")
    assert any("AI 提示 L1" in item.value for item in at.info)

    _click(at, "重置会话")
    assert not at.exception
    goal = next(
        item for item in at.text_input if item.label == "今天想练到什么？"
    )
    goal.set_value("再练一次")
    _click(at, "确认目标")
    _click(at, "开始小测")
    assert not any("AI 提示 L" in item.value for item in at.info)
    _click(at, "获取AI提示")
    assert any("AI 提示 L1" in item.value for item in at.info)
    assert not any("AI 提示 L2" in item.value for item in at.info)


def _generate_paper(at: AppTest, *, ui_type: str) -> None:
    cards = next(
        item for item in at.multiselect if item.label == "知识点范围（可多选）"
    )
    cards.set_value(["hs-analytic-001"])
    difficulty = next(
        item for item in at.selectbox if item.label == "题目难度"
    )
    difficulty.select("基础")
    count = next(item for item in at.number_input if item.label == "题目数量")
    count.set_value(1)
    types = next(item for item in at.multiselect if item.label == "题型类型")
    types.set_value([ui_type])
    _click(at, "生成专属练习卷")


def test_ai_practice_ui_generate_hint_answer_and_grade_correct(tmp_path, monkeypatch):
    """AI 出题表单、练习卷、提示答疑与正确作答批改。"""
    _, study_db = _prepare_env(tmp_path, monkeypatch)
    at = AppTest.from_file(APP_PATH, default_timeout=20)
    at.run()
    at.selectbox[1].select("AI 出题").run()
    assert not at.exception
    assert at.subheader[0].value == "AI 出题"

    _generate_paper(at, ui_type="填空")
    assert not at.exception
    paper = at.session_state["_ai_paper"]
    assert len(paper.questions) == 1
    question = paper.questions[0]
    assert question.ui_type == "填空"
    assert question.answer and question.solution_steps
    assert any("AI 专属练习卷" in item.value for item in at.markdown)
    assert any(button.label == "获取AI提示" for button in at.button)
    assert any(button.label == "提交作答，AI 批改" for button in at.button)
    # 提交前不展示参考答案
    assert not any("参考答案" in item.value for item in at.markdown)

    _click(at, "获取AI提示")
    infos = [item.value for item in at.info]
    assert any("AI 提示 L1" in text for text in infos)
    assert all(not answer_leaked(text, question.answer) for text in infos)

    ask_input = next(
        item for item in at.text_input if item.label == "第 1 题向 AI 提问"
    )
    ask_input.set_value("第一步该怎么想？").run()
    _click(at, "向 AI 提问")
    assert any("AI 答疑" in item.value for item in at.info)

    answer_input = next(
        item for item in at.text_input if item.label == "第 1 题答案"
    )
    answer_input.set_value(question.answer).run()
    _click(at, "提交作答，AI 批改")
    assert not at.exception
    assert any("回答正确" in item.value for item in at.success)
    assert any("参考答案" in item.value for item in at.markdown)
    result = at.session_state["_ai_paper_results"]
    assert result.correct_count == 1

    store = StudyStore(study_db)
    try:
        attempts = store.list_paper_attempts(paper.id)
        assert len(attempts) == 1
        assert attempts[0].correct is True
        events = store.list_tutor_events(limit=20)
        assert sum(1 for event in events if event.kind == "hint") == 1
        assert sum(1 for event in events if event.kind == "question") == 1
    finally:
        store.close()


def test_ai_practice_ui_wrong_answer_marks_and_explains(tmp_path, monkeypatch):
    """选择题错误作答：标注错题、展示参考答案/分步解析/错题解析。"""
    _prepare_env(tmp_path, monkeypatch)
    at = AppTest.from_file(APP_PATH, default_timeout=20)
    at.run()
    at.selectbox[1].select("AI 出题").run()
    _generate_paper(at, ui_type="选择")
    assert not at.exception
    paper = at.session_state["_ai_paper"]
    question = paper.questions[0]
    assert question.kind.value == "choice"
    wrong_option = next(
        option for option in question.options if option != question.answer
    )
    radio = next(
        item for item in at.radio if item.label == "第 1 题选择答案"
    )
    radio.set_value(wrong_option).run()
    _click(at, "提交作答，AI 批改")
    assert not at.exception
    assert any("回答错误" in item.value for item in at.error)
    assert any("错题解析" in item.value for item in at.info)
    assert any("参考答案" in item.value for item in at.markdown)
    result = at.session_state["_ai_paper_results"]
    assert result.wrong_count == 1
    assert result.results[0].error_analysis
    # 错题已同步到现有错题本（默认同意开启）
    repository = at.session_state["repository"]
    assert len(repository.list_mistakes(limit=None)) == 1


def test_ai_practice_ui_restores_recent_paper(tmp_path, monkeypatch):
    """重新打开应用后可从最近练习卷恢复历史卷与已批改结果。"""
    _prepare_env(tmp_path, monkeypatch)
    at = AppTest.from_file(APP_PATH, default_timeout=20)
    at.run()
    at.selectbox[1].select("AI 出题").run()
    _generate_paper(at, ui_type="填空")
    paper = at.session_state["_ai_paper"]
    question = paper.questions[0]
    answer_input = next(
        item for item in at.text_input if item.label == "第 1 题答案"
    )
    answer_input.set_value(question.answer).run()
    _click(at, "提交作答，AI 批改")
    assert not at.exception

    # 模拟重新打开应用：新会话从学习旁路库读取历史练习卷
    second = AppTest.from_file(APP_PATH, default_timeout=20)
    second.run()
    second.selectbox[1].select("AI 出题").run()
    assert not second.exception
    assert any(item.label.startswith("最近练习卷") for item in second.expander)
    _click(second, "恢复此练习卷")
    assert not second.exception
    restored = second.session_state["_ai_paper"]
    assert restored.id == paper.id
    results = second.session_state["_ai_paper_results"]
    assert results is not None and results.correct_count == 1
    assert any("回答正确" in item.value for item in second.success)
    assert any(
        "已从历史记录恢复此练习卷与上次批改结果。" in item.value
        for item in second.caption
    )
