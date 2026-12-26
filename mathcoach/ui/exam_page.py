"""模拟考试界面：配置范围、限时作答与交卷报告。"""
from __future__ import annotations

from datetime import datetime, timezone

import streamlit as st

from ..domain.models import Consent, ExerciseKind, KnowledgeCard
from ..exam import (
    DEFAULT_EXAM_COUNT,
    DEFAULT_EXAM_TIME_MINUTES,
    EXAM_COUNT_OPTIONS,
    EXAM_STAGE_OPTIONS,
    EXAM_TIME_OPTIONS_MIN,
    ExamError,
    ExamState,
    build_exam_report,
    build_exam_state,
    current_exam_question,
    exam_answered_count,
    exam_card_pool,
    exam_remaining_seconds,
    exam_time_is_up,
    record_exam_result,
    set_exam_answer,
    submit_exam,
)
from ..memory.repository import Repository
from ..study.store import StudyStoreProtocol
from .components import PRIMARY, button_kwargs
from .icons import ICON_CHECK, ICON_PLAY, ICON_RESTART, ICON_SUBMIT
from .layout import kpi_row, math_markdown
from .study_runtime import get_study_store

_STAGE_LABELS = {
    "highschool": "高中",
    "undergraduate": "本科",
    "graduate": "研究生",
}
_INPUT_LABELS = {
    ExerciseKind.FILL: "输入答案",
    ExerciseKind.EXPR: "输入表达式（如 x**2 + 1）",
    ExerciseKind.PROOF_ORDER: "输入步骤顺序（用逗号分隔，如 1,2,3）",
    ExerciseKind.MATCH: "输入配对（如 A=1;B=2）",
}


def _stage_label(stage: str) -> str:
    """把学段值转成展示文案。"""
    if not stage:
        return "全部学段"
    return _STAGE_LABELS.get(stage, stage)


def _card_label(card: KnowledgeCard) -> str:
    """知识点卡选择项展示文案。"""
    stage = _STAGE_LABELS.get(card.stage.value, card.stage.value)
    return f"{stage} · {card.course} · {card.name}"


def _render_answer_input(
    question, *, key: str, initial: str
) -> str:
    """按题型渲染无提示作答控件并返回当前输入。"""
    if question.kind is ExerciseKind.CHOICE:
        options = list(question.options)
        if not options:
            return st.text_input("输入答案", value=initial, key=key)
        choice = options.index(initial) if initial in options else None
        return st.radio("选择答案", options, index=choice, key=key) or ""
    if question.kind is ExerciseKind.TRUEFALSE:
        options = ["对", "错"]
        choice = options.index(initial) if initial in options else None
        return st.radio("判断", options, index=choice, key=key) or ""
    if question.kind is ExerciseKind.MULTI:
        options = list(question.options)
        defaults = (
            [item for item in initial.split(",") if item in options]
            if initial
            else []
        )
        selected = st.multiselect(
            "选择所有正确选项",
            options,
            default=defaults,
            key=key,
        )
        return ",".join(selected)
    label = _INPUT_LABELS.get(question.kind, "输入答案")
    return st.text_input(label, value=initial, key=key)


@st.fragment(run_every=5)
def _render_exam_countdown(state: ExamState) -> None:
    """只刷新剩余时间与已答题数，避免整页周期性重跑。"""
    now = datetime.now(timezone.utc)
    if exam_time_is_up(state, now):
        st.caption("时间到，正在等待交卷结算。")
        if st.button("立即交卷", key="exam_timeout_submit"):
            st.rerun()
        return
    total = len(state.paper.questions)
    st.caption(
        f"剩余 {exam_remaining_seconds(state, now)} 秒 · "
        f"已答 {exam_answered_count(state)}/{total} 题"
    )


def _open_mistake_tab() -> None:
    """切换到错题本页签。"""
    st.session_state["main_tabs"] = "错题本"


def _finalize_exam(
    state: ExamState,
    now: datetime,
    *,
    timed_out: bool,
    cards: list[KnowledgeCard],
    repository: Repository,
    consent: Consent,
    study_store: StudyStoreProtocol,
) -> None:
    """交卷并写入学习记录；写入失败只记录错误类型，报告仍可查看。"""
    submit_exam(state, now, timed_out=timed_out)
    if state.persisted or state.result is None:
        return
    cards_by_id = {card.id: card for card in cards}
    try:
        summary = record_exam_result(
            state=state,
            store=study_store,
            repository=repository,
            cards_by_id=cards_by_id,
            consent=consent,
            now=now,
        )
    except Exception as exc:  # 写入失败不阻断交卷报告
        state.save_error = type(exc).__name__
        return
    state.saved_attempts = summary.saved_attempts
    state.saved_receipts = summary.saved_receipts
    state.saved_mistakes = summary.saved_mistakes
    state.persisted = True


def _render_exam_config(cards: list[KnowledgeCard]) -> None:
    """渲染考试范围、题量与限时配置表单。"""
    stage_labels = [label for label, _value in EXAM_STAGE_OPTIONS]
    stage_label = st.selectbox(
        "学段范围",
        stage_labels,
        key="exam_stage",
    )
    stage_value = next(
        (
            value
            for label, value in EXAM_STAGE_OPTIONS
            if label == stage_label
        ),
        "",
    )
    pool = exam_card_pool(cards, stage=stage_value)
    pool_ids = [card.id for card in pool]
    pool_by_id = {card.id: card for card in pool}
    current_selected = st.session_state.get("exam_card_ids")
    if isinstance(current_selected, list):
        filtered = [cid for cid in current_selected if cid in pool_ids]
        if filtered != current_selected:
            st.session_state["exam_card_ids"] = filtered
    with st.form("exam_config_form", border=True):
        selected_cards = st.multiselect(
            "知识点范围（可选，默认当前范围全部）",
            options=pool_ids,
            format_func=lambda cid: (
                _card_label(pool_by_id[cid])
                if cid in pool_by_id
                else cid
            ),
            key="exam_card_ids",
        )
        first, second = st.columns(2)
        with first:
            count = int(
                st.selectbox(
                    "题量",
                    EXAM_COUNT_OPTIONS,
                    index=EXAM_COUNT_OPTIONS.index(DEFAULT_EXAM_COUNT),
                    key="exam_count",
                )
            )
        with second:
            minutes = int(
                st.selectbox(
                    "限时（分钟）",
                    EXAM_TIME_OPTIONS_MIN,
                    index=EXAM_TIME_OPTIONS_MIN.index(
                        DEFAULT_EXAM_TIME_MINUTES
                    ),
                    key="exam_time_minutes",
                )
            )
        start_clicked = st.form_submit_button(
            "开始模拟考试",
            key="exam_start",
            icon=ICON_PLAY,
            **button_kwargs(PRIMARY),
        )
    st.caption(
        "作答期间不显示提示与即时对错；交卷后统一批改并给出成绩报告；"
        "错题按“记录错题本”开关写入错题本。"
    )
    if not start_clicked:
        return
    now = datetime.now(timezone.utc)
    try:
        state = build_exam_state(
            cards,
            stage=stage_value,
            card_ids=tuple(selected_cards or ()),
            count=count,
            time_limit_s=minutes * 60,
            now=now,
        )
    except ExamError as exc:
        st.error(f"组卷失败：{exc}")
        return
    st.session_state["exam_state"] = state
    st.rerun()


def _render_exam_active(
    state: ExamState,
    *,
    cards: list[KnowledgeCard],
    repository: Repository,
    consent: Consent,
    study_store: StudyStoreProtocol,
) -> None:
    """渲染单题作答界面；超时自动交卷。"""
    now = datetime.now(timezone.utc)
    if exam_time_is_up(state, now):
        _finalize_exam(
            state,
            now,
            timed_out=True,
            cards=cards,
            repository=repository,
            consent=consent,
            study_store=study_store,
        )
        st.rerun()
    question = current_exam_question(state)
    if question is None:
        _finalize_exam(
            state,
            now,
            timed_out=False,
            cards=cards,
            repository=repository,
            consent=consent,
            study_store=study_store,
        )
        st.rerun()
    total = len(state.paper.questions)
    st.markdown(
        f"### 模拟考试 · {total} 题 · 限时 {state.time_limit_s // 60} 分钟"
    )
    st.caption(
        f"范围：{_stage_label(state.stage)} · "
        "作答期间不显示提示与对错，交卷后统一批改。"
    )
    _render_exam_countdown(state)
    st.markdown(
        f"**第 {state.index + 1} / {total} 题 · {question.kc_name} · "
        f"{question.ui_type}**"
    )
    st.write(math_markdown(question.stem))
    widget_key = f"exam_answer_{state.exam_id}_{state.index}"
    answer = _render_answer_input(
        question,
        key=widget_key,
        initial=state.answers.get(question.exercise_id, ""),
    )

    def _save_current() -> None:
        """把当前题输入写入考试状态。"""
        raw = "" if answer is None else str(answer)
        set_exam_answer(state, question.exercise_id, raw)

    first, second, third = st.columns(3)
    with first:
        if st.button(
            "上一题",
            key="exam_prev",
            disabled=state.index <= 0,
        ):
            _save_current()
            state.index = max(0, state.index - 1)
            st.rerun()
    with second:
        if st.button(
            "下一题",
            key="exam_next",
            disabled=state.index >= total - 1,
        ):
            _save_current()
            state.index = min(total - 1, state.index + 1)
            st.rerun()
    with third:
        if st.button(
            "交卷",
            key="exam_submit",
            icon=ICON_SUBMIT,
            **button_kwargs(PRIMARY),
        ):
            _save_current()
            _finalize_exam(
                state,
                datetime.now(timezone.utc),
                timed_out=False,
                cards=cards,
                repository=repository,
                consent=consent,
                study_store=study_store,
            )
            st.rerun()
    if state.index >= total - 1:
        st.caption("已是最后一题，可点击“交卷”查看报告。")
    if st.button(
        "放弃本次考试",
        key="exam_abandon",
        icon=ICON_RESTART,
    ):
        st.session_state.pop("exam_state", None)
        st.rerun()


def _render_exam_report(state: ExamState, *, consent: Consent) -> None:
    """渲染交卷报告：正确率、用时、薄弱知识点与错题解析。"""
    report = build_exam_report(state)
    st.success(
        f"{ICON_CHECK} 模拟考试完成：{report.correct}/{report.total} 正确，"
        f"正确率 {report.accuracy:.0%}，用时 {report.duration_s} 秒。"
    )
    if report.timed_out:
        st.caption("时间到自动交卷，未作答题目按错误计入正确率。")
    if state.blocked_count:
        st.warning(
            f"检测到 {state.blocked_count} 题包含不安全输入，"
            "已按未作答处理。"
        )
    kpi_row(
        [
            ("答对", f"{report.correct} / {report.total}"),
            ("正确率", f"{report.accuracy:.0%}"),
            ("用时", f"{report.duration_s} 秒"),
        ]
    )
    if state.persisted:
        st.caption(
            f"已保存作答记录 {state.saved_attempts} 条；"
            f"同步收据 {state.saved_receipts} 张；"
            f"错题本 {state.saved_mistakes} 道。"
        )
    elif state.save_error:
        st.warning(
            f"考试结果写入失败（{state.save_error}），报告仍可查看。"
        )
    st.markdown("**薄弱知识点**")
    if report.weak_kps:
        for item in report.weak_kps:
            st.markdown(
                f"- {item.name}：错 {item.wrong}/{item.total} 题"
                f"（正确率 {item.accuracy:.0%}）"
            )
    else:
        st.caption("本次没有已作答的错题，暂无薄弱知识点。")
    with st.expander(
        f"错题解析（{len(report.wrong_results)}）",
        expanded=False,
    ):
        if not report.wrong_results:
            st.caption("本次没有错题。")
        for index, item in enumerate(report.wrong_results, start=1):
            question = item.question
            st.markdown(
                f"**{index}. {question.kc_name} · {question.ui_type}**"
            )
            st.write(math_markdown(question.stem))
            st.caption(f"你的答案：{item.user_answer or '（未作答）'}")
            st.markdown(f"**参考答案**：{question.answer}")
            for step_index, step in enumerate(
                question.solution_steps, start=1
            ):
                st.markdown(f"{step_index}. {step}")
            if item.error_analysis:
                st.info(f"错题解析：{item.error_analysis}")
    left, right = st.columns(2)
    with left:
        if st.button(
            "再考一次",
            key="exam_restart",
            icon=ICON_RESTART,
            **button_kwargs(PRIMARY),
        ):
            st.session_state.pop("exam_state", None)
            st.rerun()
    with right:
        mistakes_disabled = not consent.mistake_book
        st.button(
            "查看错题本",
            key="exam_open_mistakes",
            disabled=mistakes_disabled,
            on_click=_open_mistake_tab,
        )
    if not consent.mistake_book:
        st.caption("错题本已关闭，本次错题未写入。")


def render_exam_page(
    cards: list[KnowledgeCard],
    repository: Repository,
    consent: Consent,
) -> None:
    """渲染模拟考试入口：配置、作答或交卷报告。"""
    study_store = get_study_store(consent)
    st.subheader("模拟考试")
    st.caption(
        "配置范围 → 限时作答（不显示提示）→ 交卷报告："
        "正确率、用时、薄弱知识点与错题解析。"
    )
    if not (consent.memory or consent.mistake_book):
        st.info(
            "游客模式：模拟考试作答与报告仅保存在本次会话内存，"
            "不写入本机数据库。"
        )
    state: ExamState | None = st.session_state.get("exam_state")
    if state is not None and state.finished and state.result is None:
        submit_exam(state, datetime.now(timezone.utc))
    if state is None:
        _render_exam_config(cards)
        return
    if state.finished:
        _render_exam_report(state, consent=consent)
        return
    _render_exam_active(
        state,
        cards=cards,
        repository=repository,
        consent=consent,
        study_store=study_store,
    )
