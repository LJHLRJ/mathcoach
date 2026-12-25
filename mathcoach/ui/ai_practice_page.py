"""AI 出题、专属练习卷、AI 阶梯提示与上下文答疑界面。"""
from __future__ import annotations

import time
import uuid
from datetime import datetime, timezone

import streamlit as st

from ..ai_practice import (
    DIFFICULTIES,
    UI_TYPES,
    AIHint,
    AIPaper,
    PaperGenerationError,
    PaperResult,
    QuestionResult,
    ask_ai_question,
    build_ai_hint,
    build_question_enhancer,
    generate_paper,
    grade_paper,
    load_paper,
    next_hint_level,
    record_paper_result,
    resolve_max_hint_level,
)
from ..domain.models import Consent, Exercise, ExerciseKind, KnowledgeCard
from ..learning import doubt_context_text, doubts_for_exercise, section_title
from ..llm import Provider
from ..memory.repository import Repository
from ..study import TutorEvent
from ..study.store import StudyStoreProtocol
from .components import PRIMARY, button_kwargs
from .icons import ICON_CHECK, ICON_HINT, ICON_PLAY, ICON_SUBMIT
from .layout import kpi_row, math_markdown
from .learning_page import render_doubt_banner
from .study_runtime import get_study_store, render_study_metrics

_STAGE_LABELS = {"highschool": "高中", "undergraduate": "本科", "graduate": "研究生"}
_SOURCE_LABELS = {
    "template": "本地模板生成（确定性推导 + 校验）",
    "bank": "现有题库组卷",
    "llm": "LLM 措辞润色（本地校验）",
}
_AI_SOURCE_LABELS = {"local": "本地规则", "llm": "LLM"}


def _source_label(source: str) -> str:
    return _AI_SOURCE_LABELS.get(source, source)


def _record_event(
    store: StudyStoreProtocol,
    *,
    kind: str,
    card_id: str,
    exercise_id: str,
    paper_id: str,
    level: int,
    question: str,
    answer: str,
    source: str,
    latency_ms: int,
) -> None:
    store.record_tutor_event(
        TutorEvent(
            id=uuid.uuid4().hex,
            kind=kind,
            card_id=card_id,
            exercise_id=exercise_id,
            paper_id=paper_id,
            level=level,
            question=question,
            answer=answer,
            source=source,
            latency_ms=latency_ms,
            created_at=datetime.now(timezone.utc),
        )
    )


def _doubt_lines(
    study_store: StudyStoreProtocol, card: KnowledgeCard, exercise: Exercise | None = None
) -> list[str]:
    doubts = (
        doubts_for_exercise(study_store, card, exercise)
        if exercise is not None
        else []
    )
    lines = [
        f"{section_title(item.section)}{('：' + item.note) if item.note else ''}"
        for item in doubts
    ]
    if not lines:
        context = doubt_context_text(study_store, card.id)
        lines = [line.lstrip("- ") for line in context.splitlines() if line.strip()]
    return lines


def _choice_label(card: KnowledgeCard) -> str:
    stage = _STAGE_LABELS.get(card.stage.value, card.stage.value)
    return f"{stage} · {card.course} · {card.name}"


def _restore_results(
    paper: AIPaper, study_store: StudyStoreProtocol
) -> PaperResult | None:
    """从持久化的作答记录重建整卷批改结果；未作答或记录不全时返回 None。"""
    # 同一题可能多次提交：列表按时间倒序，只取每题最新一次记录
    attempts = {}
    for record in study_store.list_paper_attempts(paper.id):
        attempts.setdefault(record.exercise_id, record)
    if not attempts:
        return None
    results: list[QuestionResult] = []
    for question in paper.questions:
        attempt = attempts.get(question.exercise_id)
        if attempt is None:
            return None
        if attempt.error_type == "需人工核对":
            correct: bool | None = None
        else:
            correct = attempt.correct
        results.append(
            QuestionResult(
                question=question,
                user_answer=attempt.user_answer,
                correct=correct,
                error_analysis="" if correct is True else attempt.explanation,
                max_hint_level=attempt.max_hint_level,
            )
        )
    created_at = max(item.created_at for item in attempts.values())
    return PaperResult(
        paper_id=paper.id, results=tuple(results), created_at=created_at
    )


def _restore_paper(study_store: StudyStoreProtocol, paper_id: str) -> bool:
    """恢复历史练习卷；若已有作答记录，同时恢复上次批改结果。"""
    paper = load_paper(study_store, paper_id)
    if paper is None:
        return False
    st.session_state["_ai_paper"] = paper
    st.session_state["_ai_paper_started"] = time.time()
    st.session_state["_ai_paper_results"] = _restore_results(paper, study_store)
    st.session_state["_ai_grading_summary"] = None
    st.session_state["_ai_hint_levels"] = {}
    st.session_state["_ai_hints"] = {}
    st.session_state["_ai_qa"] = {}
    return True


def _render_recent_papers(
    study_store: StudyStoreProtocol,
    *,
    current_paper_id: str | None = None,
) -> None:
    """列出最近保存的练习卷，支持一键恢复继续作答或回看批改结果。"""
    records = [
        record
        for record in study_store.list_papers(limit=6)
        if record.id != current_paper_id
    ]
    if not records:
        return
    with st.expander(f"最近练习卷（{len(records)}）", expanded=False):
        for record in records:
            paper = load_paper(study_store, record.id)
            created = record.created_at.astimezone().strftime("%m-%d %H:%M")
            summary = (
                f"**{paper.title}** · {created} · {len(paper.questions)} 题"
                if paper is not None
                else f"**{record.id[:8]}** · {created}"
            )
            st.markdown(summary)
            if paper is not None and st.button(
                "恢复此练习卷",
                key=f"ai_restore_{record.id}",
            ):
                if _restore_paper(study_store, record.id):
                    st.rerun()
                else:
                    st.error("练习卷恢复失败，请重新生成。")


def render_ai_practice_page(
    cards: list[KnowledgeCard],
    provider: Provider,
    repository: Repository,
    consent: Consent,
) -> None:
    """AI 出题入口：参数配置 → 专属练习卷 → 批改/错题解析 + AI 提示答疑。"""
    study_store = get_study_store(consent)
    cards_by_id = {card.id: card for card in cards}
    st.subheader("AI 出题")
    st.caption(
        "自定义知识点范围、难度、数量与题型；每题携带参考答案与分步解析，"
        "提交后自动批改并标注错题。默认走本地确定性模板/题库，配置 LLM 时仅做受校验的措辞润色。"
    )
    if not (consent.memory or consent.mistake_book):
        st.info("游客模式：AI 练习卷与作答记录仅保存在本次会话内存，不写入本机数据库。")
    render_study_metrics(study_store, repository)

    engine = st.session_state.get("engine")
    default_card = getattr(getattr(engine, "card", None), "id", None)
    if default_card not in cards_by_id:
        default_card = None
    card_ids = [card.id for card in cards]

    with st.form("ai_paper_form", border=True):
        selected_cards = st.multiselect(
            "知识点范围（可多选）",
            options=card_ids,
            default=[default_card] if default_card else [],
            format_func=lambda cid: _choice_label(cards_by_id[cid])
            if cid in cards_by_id
            else cid,
            key="ai_card_ids",
        )
        col_difficulty, col_count = st.columns(2)
        with col_difficulty:
            difficulty = st.selectbox(
                "题目难度",
                options=(*DIFFICULTIES, "混合"),
                index=0,
                key="ai_difficulty",
            )
        with col_count:
            count = int(
                st.number_input(
                    "题目数量",
                    min_value=1,
                    max_value=10,
                    value=3,
                    step=1,
                    key="ai_count",
                )
            )
        selected_types = st.multiselect(
            "题型类型",
            options=UI_TYPES,
            default=list(UI_TYPES),
            key="ai_types",
        )
        generate_clicked = st.form_submit_button(
            "生成专属练习卷",
            icon=ICON_PLAY,
            **button_kwargs(PRIMARY),
        )

    if generate_clicked:
        try:
            paper = generate_paper(
                cards,
                card_ids=selected_cards,
                difficulty=difficulty,
                count=count,
                ui_types=selected_types,
                enhancer=build_question_enhancer(provider),
                store=study_store,
            )
        except PaperGenerationError as exc:
            st.error(f"出题失败：{exc}")
        else:
            st.session_state["_ai_paper"] = paper
            st.session_state["_ai_paper_started"] = time.time()
            st.session_state["_ai_paper_results"] = None
            st.session_state["_ai_grading_summary"] = None
            st.session_state["_ai_hint_levels"] = {}
            st.session_state["_ai_hints"] = {}
            st.session_state["_ai_qa"] = {}
            st.rerun()

    paper: AIPaper | None = st.session_state.get("_ai_paper")
    if paper is not None:
        _render_paper(
            paper,
            cards_by_id=cards_by_id,
            provider=provider,
            repository=repository,
            consent=consent,
            study_store=study_store,
        )
    _render_recent_papers(
        study_store,
        current_paper_id=paper.id if paper is not None else None,
    )


def _render_paper(
    paper: AIPaper,
    *,
    cards_by_id: dict[str, KnowledgeCard],
    provider: Provider,
    repository: Repository,
    consent: Consent,
    study_store: StudyStoreProtocol,
) -> None:
    results: PaperResult | None = st.session_state.get("_ai_paper_results")
    result_by_id = (
        {item.question.exercise_id: item for item in results.results}
        if results is not None
        else {}
    )
    hint_levels: dict[str, int] = dict(st.session_state.get("_ai_hint_levels", {}))
    stored_hints: dict[str, AIHint] = dict(st.session_state.get("_ai_hints", {}))
    stored_qa = dict(st.session_state.get("_ai_qa", {}))

    st.markdown(f"### {paper.title}")
    if results is not None and st.session_state.get("_ai_grading_summary") is None:
        st.caption("已从历史记录恢复此练习卷与上次批改结果。")
    selected_names = [
        cards_by_id[cid].name if cid in cards_by_id else cid
        for cid in paper.params.get("card_ids", [])
    ]
    st.caption(
        f"知识点：{'、'.join(selected_names)} · 难度：{paper.params.get('difficulty', '-')} · "
        f"题量：{len(paper.questions)} · 题型：{'/'.join(paper.params.get('ui_types', []))}"
    )
    for note in paper.notes:
        st.info(note)
    st.caption("作答提交前不展示参考答案与解析；每题可随时点击“获取AI提示”或输入问题向 AI 提问。")

    for index, question in enumerate(paper.questions, start=1):
        card = cards_by_id.get(question.card_id)
        result = result_by_id.get(question.exercise_id)
        st.markdown(
            f"#### 第 {index} 题 · {question.kc_name} · {question.ui_type} · {question.difficulty}"
        )
        st.caption(
            f"来源：{_SOURCE_LABELS.get(question.source, question.source)}"
            + (" · 已通过确定性答案校验" if question.verified else "")
        )
        if card is not None:
            related = doubts_for_exercise(study_store, card, question.to_exercise())
            if related:
                render_doubt_banner(related)
        st.write(math_markdown(question.stem))
        answer_key = f"ai_answer_{question.exercise_id}"
        graded = result is not None
        if question.kind is ExerciseKind.CHOICE:
            st.radio(
                f"第 {index} 题选择答案",
                options=list(question.options),
                index=None,
                key=answer_key,
                disabled=graded,
            )
        else:
            st.text_input(
                f"第 {index} 题答案",
                key=answer_key,
                disabled=graded,
                placeholder="输入答案（数值、分数或表达式）",
            )

        if card is not None:
            _render_question_ai(
                question=question,
                card=card,
                paper=paper,
                provider=provider,
                study_store=study_store,
                hint_levels=hint_levels,
                stored_hints=stored_hints,
                stored_qa=stored_qa,
                index=index,
            )
        st.divider()

    if results is None:
        if st.button(
            "提交作答，AI 批改",
            key="ai_submit_paper",
            icon=ICON_SUBMIT,
            **button_kwargs(PRIMARY),
        ):
            answers = {}
            for question in paper.questions:
                raw = st.session_state.get(f"ai_answer_{question.exercise_id}", "")
                answers[question.exercise_id] = "" if raw is None else str(raw)
            started = float(st.session_state.get("_ai_paper_started", time.time()))
            duration = int(max(0.0, time.time() - started))
            graded_result = grade_paper(
                paper, answers, hint_levels=hint_levels
            )
            summary = record_paper_result(
                paper=paper,
                result=graded_result,
                store=study_store,
                repository=repository,
                cards_by_id=cards_by_id,
                consent=consent,
                duration_s=duration,
            )
            st.session_state["_ai_paper_results"] = graded_result
            st.session_state["_ai_grading_summary"] = summary
            st.rerun()
        return

    summary = st.session_state.get("_ai_grading_summary")
    kpi_row(
        [
            ("答对", f"{results.correct_count} / {results.total}"),
            ("错题", str(results.wrong_count)),
            ("需人工核对", str(results.manual_count)),
        ]
    )
    if summary is not None:
        st.caption(
            f"已保存作答记录 {summary.saved_attempts} 条；"
            f"同步收据 {summary.saved_receipts} 张；错题本 {summary.saved_mistakes} 道。"
        )
    for item in results.results:
        question = item.question
        st.markdown(
            f"#### {question.kc_name} · {question.ui_type} · {question.difficulty}"
        )
        st.write(math_markdown(question.stem))
        if item.correct is True:
            st.success(f"{ICON_CHECK} 回答正确")
        elif item.correct is None:
            st.warning("需要人工核对：符号验证未确认")
        else:
            st.error("回答错误，已标注为错题")
        st.caption(f"你的答案：{item.user_answer or '（未作答）'}")
        st.markdown(f"**参考答案**：{question.answer}")
        with st.expander("参考分步解析", expanded=item.correct is not True):
            for step_index, step in enumerate(question.solution_steps, start=1):
                st.markdown(f"{step_index}. {step}")
        if item.error_analysis:
            st.info(f"错题解析：{item.error_analysis}")


def _render_question_ai(
    *,
    question,
    card: KnowledgeCard,
    paper: AIPaper,
    provider: Provider,
    study_store: StudyStoreProtocol,
    hint_levels: dict[str, int],
    stored_hints: dict[str, AIHint],
    stored_qa: dict,
    index: int,
) -> None:
    exercise = question.to_exercise()
    doubt_lines = _doubt_lines(study_store, card, exercise)
    current = int(hint_levels.get(question.exercise_id, 0))

    if st.button(
        "获取AI提示",
        key=f"ai_hint_{question.exercise_id}",
        icon=ICON_HINT,
        **button_kwargs(PRIMARY),
    ):
        level = next_hint_level(current, 3)
        hint = build_ai_hint(
            card=card,
            exercise=exercise,
            level=level,
            solution_steps=question.solution_steps,
            doubt_lines=doubt_lines,
            provider=provider,
        )
        hint_levels[question.exercise_id] = hint.level
        stored_hints[question.exercise_id] = hint
        st.session_state["_ai_hint_levels"] = hint_levels
        st.session_state["_ai_hints"] = stored_hints
        _record_event(
            study_store,
            kind="hint",
            card_id=question.card_id,
            exercise_id=question.exercise_id,
            paper_id=paper.id,
            level=hint.level,
            question="",
            answer=hint.text,
            source=hint.source,
            latency_ms=hint.latency_ms,
        )
    hint = stored_hints.get(question.exercise_id)
    if hint is not None:
        st.info(
            f"AI 提示 L{hint.level} · {hint.title}"
            f"（{_source_label(hint.source)}，{hint.latency_ms} ms）\n\n{hint.text}"
        )
        if hint.level >= 3:
            st.caption("已达到最高引导层级，请先尝试作答或输入具体问题。")

    question_key = f"ai_question_{question.exercise_id}"
    ask_key = f"ai_ask_{question.exercise_id}"
    ask_text = st.text_input(
        f"第 {index} 题向 AI 提问",
        key=question_key,
        placeholder="例如：第一步该怎么想？这个公式为什么这样用？",
    )
    if st.button("向 AI 提问", key=ask_key):
        qa = ask_ai_question(
            card=card,
            exercise=exercise,
            question=ask_text,
            hint_level=current,
            solution_steps=question.solution_steps,
            doubt_lines=doubt_lines,
            provider=provider,
        )
        stored_qa[question.exercise_id] = qa
        st.session_state["_ai_qa"] = stored_qa
        _record_event(
            study_store,
            kind="question",
            card_id=question.card_id,
            exercise_id=question.exercise_id,
            paper_id=paper.id,
            level=current,
            question=ask_text,
            answer=qa.text,
            source=qa.source,
            latency_ms=qa.latency_ms,
        )
    qa = stored_qa.get(question.exercise_id)
    if qa is not None:
        label = "需要人工核对/超出场景" if qa.refused else "AI 答疑"
        st.info(
            f"{label}（{_source_label(qa.source)}，{qa.latency_ms} ms）\n\n{qa.text}"
        )


def render_session_ai_hint(
    *,
    card: KnowledgeCard,
    exercise: Exercise,
    hint_ceiling: int | None,
    provider: Provider,
    study_store: StudyStoreProtocol,
    doubt_lines: list[str] | None = None,
    session_key: str = "",
) -> None:
    """主陪练做题页的 AI 三阶提示与上下文答疑区块。

    ``session_key`` 用于按会话隔离提示层级、旧提示与提问记录，
    避免重置会话或重新开始练习后沿用上一轮的提示状态。
    """
    st.markdown("#### AI 提示与答疑")
    lines = doubt_lines or _doubt_lines(study_store, card, exercise)
    if lines:
        st.caption("你在学习时标记的存疑考点：" + "；".join(lines))
    max_level = resolve_max_hint_level(hint_ceiling)
    prefix = f"_ai_session_{session_key}_" if session_key else "_ai_session_"
    level_key = f"{prefix}level_{exercise.id}"
    hint_key = f"{prefix}hint_{exercise.id}"
    qa_key = f"{prefix}qa_{exercise.id}"
    current = int(st.session_state.get(level_key, 0))

    if st.button(
        "获取AI提示",
        key=f"{prefix}hint_btn_{exercise.id}",
        icon=ICON_HINT,
        **button_kwargs(PRIMARY),
    ):
        level = next_hint_level(current, max_level)
        hint = build_ai_hint(
            card=card,
            exercise=exercise,
            level=level,
            doubt_lines=lines,
            hint_ceiling=hint_ceiling,
            provider=provider,
        )
        st.session_state[level_key] = hint.level
        st.session_state[hint_key] = hint
        _record_event(
            study_store,
            kind="hint",
            card_id=card.id,
            exercise_id=exercise.id,
            paper_id="",
            level=hint.level,
            question="",
            answer=hint.text,
            source=hint.source,
            latency_ms=hint.latency_ms,
        )
        current = hint.level
    hint = st.session_state.get(hint_key)
    if hint is not None:
        st.info(
            f"AI 提示 L{hint.level} · {hint.title}"
            f"（{_source_label(hint.source)}，{hint.latency_ms} ms）\n\n{hint.text}"
        )
    if current >= max_level:
        st.caption("已达到当前允许的最高引导层级，请先尝试作答或输入具体问题。")

    question_text = st.text_input(
        "向 AI 提问（结合当前知识点）",
        key=f"{prefix}question_{exercise.id}",
        placeholder="例如：第一步该怎么想？这个公式为什么这样用？",
    )
    if st.button("向 AI 提问", key=f"{prefix}ask_{exercise.id}"):
        qa = ask_ai_question(
            card=card,
            exercise=exercise,
            question=question_text,
            hint_level=current,
            doubt_lines=lines,
            provider=provider,
        )
        st.session_state[qa_key] = qa
        _record_event(
            study_store,
            kind="question",
            card_id=card.id,
            exercise_id=exercise.id,
            paper_id="",
            level=current,
            question=question_text,
            answer=qa.text,
            source=qa.source,
            latency_ms=qa.latency_ms,
        )
    qa = st.session_state.get(qa_key)
    if qa is not None:
        prefix = "超出当前场景，已引导回题目" if qa.refused else "AI 答疑"
        st.info(
            f"{prefix}（{_source_label(qa.source)}，{qa.latency_ms} ms）\n\n{qa.text}"
        )
