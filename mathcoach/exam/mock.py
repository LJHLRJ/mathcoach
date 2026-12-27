"""模拟考试核心：范围筛选、组卷、计时、交卷报告与快照。

组卷复用 ``ai_practice`` 的本地模板与题库混合能力；批改复用
``grade_paper``；作答记录、收据与错题回写复用 ``record_paper_result``，
遵循与 AI 练习卷相同的同意开关与收据规则。
"""
from __future__ import annotations

import dataclasses
import random
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone

from ..ai_practice import (
    UI_TYPES,
    AIPaper,
    GeneratedQuestion,
    GradingSummary,
    PaperGenerationError,
    PaperResult,
    QuestionResult,
    generate_paper,
    grade_paper,
    record_paper_result,
)
from ..domain.models import Consent, KnowledgeCard, Stage
from ..memory.repository import Repository
from ..safety.guards import detect_injection
from ..study.store import StudyStoreProtocol

EXAM_STAGE_OPTIONS: tuple[tuple[str, str], ...] = (
    ("全部学段", ""),
    ("高中", "highschool"),
    ("本科", "undergraduate"),
    ("研究生", "graduate"),
)
EXAM_COUNT_OPTIONS: tuple[int, ...] = (5, 10, 15, 20)
EXAM_TIME_OPTIONS_MIN: tuple[int, ...] = (10, 20, 30, 45, 60)
DEFAULT_EXAM_COUNT: int = 10
DEFAULT_EXAM_TIME_MINUTES: int = 20
EXAM_MAX_QUESTIONS: int = 20
EXAM_SNAPSHOT_VERSION: int = 1
EXAM_TITLE: str = "模拟考试卷"
MAX_CHUNK_QUESTIONS: int = 10


class ExamError(ValueError):
    """模拟考试参数非法或无法组卷。"""


@dataclass(frozen=True)
class ExamConfig:
    """模拟考试配置。

    Attributes:
        stage: 学段值；空串表示全部学段。
        card_ids: 限定知识点卡 ID；空元组表示当前学段全部卡片。
        count: 目标题量。
        time_limit_s: 限时秒数。
        difficulty: 难度或 ``混合``。
    """

    stage: str = ""
    card_ids: tuple[str, ...] = ()
    count: int = DEFAULT_EXAM_COUNT
    time_limit_s: int = DEFAULT_EXAM_TIME_MINUTES * 60
    difficulty: str = "混合"


@dataclass
class ExamState:
    """一场模拟考试的进行状态。

    Attributes:
        exam_id: 试卷 ID。
        paper: 组好的试卷。
        stage: 学段值；空串表示全部学段。
        time_limit_s: 限时秒数。
        started_at: 开始时间。
        answers: 题目 ID 到作答文本的映射。
        index: 当前题下标。
        finished: 是否已交卷。
        timed_out: 是否超时交卷。
        duration_s: 实际用时秒数。
        result: 交卷后的批改结果。
        persisted: 是否已写入作答记录、收据与错题本。
        blocked_count: 因不安全输入被忽略作答的题数。
        saved_attempts: 已保存作答记录数。
        saved_receipts: 已同步收据数。
        saved_mistakes: 已写入错题本数。
        save_error: 结果写入失败时的非空标记；成功时为空串。
    """

    exam_id: str
    paper: AIPaper
    stage: str
    time_limit_s: int
    started_at: datetime
    answers: dict[str, str] = field(default_factory=dict)
    index: int = 0
    finished: bool = False
    timed_out: bool = False
    duration_s: int = 0
    result: PaperResult | None = None
    persisted: bool = False
    blocked_count: int = 0
    saved_attempts: int = 0
    saved_receipts: int = 0
    saved_mistakes: int = 0
    save_error: str = ""


@dataclass(frozen=True)
class WeakKnowledgePoint:
    """交卷报告中的薄弱知识点。

    Attributes:
        card_id: 知识点卡 ID。
        name: 知识点名称。
        wrong: 已作答且未答对的题数。
        total: 该知识点在本卷中的总题数。
    """

    card_id: str
    name: str
    wrong: int
    total: int

    @property
    def accuracy(self) -> float:
        """该知识点的正确率。"""
        return (self.total - self.wrong) / self.total if self.total else 0.0


@dataclass(frozen=True)
class ExamReport:
    """交卷报告摘要。

    Attributes:
        correct: 答对题数。
        wrong: 答错题数。
        manual: 需人工核对题数。
        total: 总题数。
        accuracy: 正确率。
        duration_s: 用时秒数。
        timed_out: 是否超时交卷。
        weak_kps: 薄弱知识点列表。
        wrong_results: 未答对题目明细。
    """

    correct: int
    wrong: int
    manual: int
    total: int
    accuracy: float
    duration_s: int
    timed_out: bool
    weak_kps: tuple[WeakKnowledgePoint, ...]
    wrong_results: tuple[QuestionResult, ...]


def exam_card_pool(
    cards: Sequence[KnowledgeCard], *, stage: str = ""
) -> tuple[KnowledgeCard, ...]:
    """按学段筛选可用知识点卡；学段为空表示全部。"""
    if stage:
        allowed = {item.value for item in Stage}
        if stage not in allowed:
            raise ExamError(f"未知学段：{stage}")
    return tuple(
        card for card in cards if not stage or card.stage.value == stage
    )


def select_exam_cards(
    cards: Sequence[KnowledgeCard],
    *,
    stage: str = "",
    card_ids: Sequence[str] = (),
) -> tuple[KnowledgeCard, ...]:
    """校验并返回考试范围内的知识点卡。

    Args:
        cards: 全部知识点卡。
        stage: 学段值；空串表示全部学段。
        card_ids: 限定卡片 ID；空序列表示当前学段全部卡片。

    Raises:
        ExamError: 学段无可用卡片、知识点不存在或不属于当前学段。
    """
    pool = exam_card_pool(cards, stage=stage)
    if not pool:
        raise ExamError("当前学段没有可用知识点")
    if not card_ids:
        return pool
    all_ids = {card.id for card in cards}
    pool_ids = {card.id for card in pool}
    cleaned: list[str] = []
    for item in card_ids:
        if not isinstance(item, str):
            continue
        card_id = item.strip()
        if card_id and card_id not in cleaned:
            cleaned.append(card_id)
    if not cleaned:
        return pool
    missing = [item for item in cleaned if item not in all_ids]
    if missing:
        raise ExamError("未知知识点：" + "、".join(missing))
    outside = [item for item in cleaned if item not in pool_ids]
    if outside:
        raise ExamError("所选知识点不在当前学段范围内")
    selected = set(cleaned)
    return tuple(card for card in pool if card.id in selected)


def _collect_exam_questions(
    cards: Sequence[KnowledgeCard],
    card_ids: Sequence[str],
    *,
    count: int,
    difficulty: str,
    seed_key: str,
    exam_key: str,
) -> tuple[GeneratedQuestion, ...]:
    """分块调用 ``generate_paper`` 并去重题干，最多收集 ``count`` 题。"""
    rng = random.Random(seed_key)
    pool_ids = list(card_ids)
    collected: list[GeneratedQuestion] = []
    seen_stems: set[str] = set()
    attempts = 0
    max_attempts = max(3, count)
    while len(collected) < count and attempts < max_attempts:
        attempts += 1
        ordered = list(pool_ids)
        rng.shuffle(ordered)
        chunk = min(MAX_CHUNK_QUESTIONS, count - len(collected))
        try:
            chunk_paper = generate_paper(
                cards,
                card_ids=ordered,
                difficulty=difficulty,
                count=chunk,
                ui_types=UI_TYPES,
                seed=f"{seed_key}-{attempts}",
                paper_id=f"{exam_key}-{attempts}",
            )
        except PaperGenerationError:
            continue
        added = 0
        for question in chunk_paper.questions:
            if question.stem in seen_stems:
                continue
            seen_stems.add(question.stem)
            collected.append(question)
            added += 1
            if len(collected) >= count:
                break
        if added == 0 and attempts >= 2:
            break
    return tuple(collected)


def build_exam_state(
    cards: Sequence[KnowledgeCard],
    *,
    stage: str = "",
    card_ids: Sequence[str] = (),
    count: int = DEFAULT_EXAM_COUNT,
    time_limit_s: int = DEFAULT_EXAM_TIME_MINUTES * 60,
    difficulty: str = "混合",
    seed: str | None = None,
    now: datetime | None = None,
    exam_id: str | None = None,
) -> ExamState:
    """按范围与参数组卷，返回可作答的模拟考试状态。

    Args:
        cards: 全部知识点卡。
        stage: 学段值；空串表示全部学段。
        card_ids: 限定知识点卡 ID；空序列表示当前学段全部。
        count: 目标题量，范围 1 到 20。
        time_limit_s: 限时秒数，必须大于 0。
        difficulty: 难度或 ``混合``。
        seed: 组卷随机种子；相同种子与参数得到同一试卷。
        now: 开始时间；缺省取当前 UTC 时间。
        exam_id: 试卷 ID；缺省随机生成。

    Raises:
        ExamError: 参数非法或无法生成题目。
    """
    if isinstance(count, bool) or not isinstance(count, int):
        raise ExamError("题量需为整数")
    if not 1 <= count <= EXAM_MAX_QUESTIONS:
        raise ExamError(f"题量需在 1 到 {EXAM_MAX_QUESTIONS} 之间")
    if isinstance(time_limit_s, bool) or not isinstance(time_limit_s, int):
        raise ExamError("限时需为整数秒")
    if time_limit_s <= 0:
        raise ExamError("限时需大于 0 秒")
    selected = select_exam_cards(cards, stage=stage, card_ids=card_ids)
    exam_key = (exam_id or "").strip() or uuid.uuid4().hex
    seed_key = seed if seed is not None else exam_key
    collected = _collect_exam_questions(
        cards,
        [card.id for card in selected],
        count=count,
        difficulty=difficulty,
        seed_key=seed_key,
        exam_key=exam_key,
    )
    if not collected:
        raise ExamError("当前范围没有可用题目，请调整学段或知识点")
    final_questions = tuple(
        dataclasses.replace(question, question_id=f"q-{index}")
        for index, question in enumerate(collected, start=1)
    )
    notes: list[str] = []
    if len(final_questions) < count:
        notes.append(f"符合条件的题目不足，实际组卷 {len(final_questions)} 题")
    created = now or datetime.now(timezone.utc)
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    paper = AIPaper(
        id=exam_key,
        title=EXAM_TITLE,
        created_at=created,
        params={
            "stage": stage,
            "card_ids": [card.id for card in selected],
            "count": count,
            "time_limit_s": time_limit_s,
            "difficulty": difficulty,
            "ui_types": list(UI_TYPES),
        },
        questions=final_questions,
        notes=tuple(notes),
    )
    return ExamState(
        exam_id=exam_key,
        paper=paper,
        stage=stage,
        time_limit_s=time_limit_s,
        started_at=created,
    )


def exam_elapsed_seconds(state: ExamState, now: datetime) -> int:
    """返回已用秒数，负值按 0 计。"""
    return max(0, int((now - state.started_at).total_seconds()))


def exam_remaining_seconds(state: ExamState, now: datetime) -> int:
    """返回剩余秒数，不小于 0。"""
    return max(0, state.time_limit_s - exam_elapsed_seconds(state, now))


def exam_time_is_up(state: ExamState, now: datetime) -> bool:
    """剩余时间归零时返回 True。"""
    return exam_remaining_seconds(state, now) <= 0


def current_exam_question(state: ExamState) -> GeneratedQuestion | None:
    """返回当前题；已交卷或越界时返回 None。"""
    if state.finished or not 0 <= state.index < len(state.paper.questions):
        return None
    return state.paper.questions[state.index]


def exam_answered_count(state: ExamState) -> int:
    """返回已填写非空作答的题数。"""
    return sum(
        1
        for question in state.paper.questions
        if str(state.answers.get(question.exercise_id, "")).strip()
    )


def set_exam_answer(
    state: ExamState, exercise_id: str, answer: str
) -> None:
    """记录一道题的作答；题目不属于本卷时忽略。"""
    if not any(
        question.exercise_id == exercise_id
        for question in state.paper.questions
    ):
        return
    state.answers[exercise_id] = str(answer or "").strip()


def submit_exam(
    state: ExamState, now: datetime, *, timed_out: bool = False
) -> PaperResult:
    """交卷并批改；重复调用返回首次批改结果。

    空作答按错误处理；包含注入特征的作答按未作答处理并记录数量。

    Args:
        state: 考试状态，原地更新。
        now: 交卷时间。
        timed_out: 是否由超时触发交卷。
    """
    if state.finished and state.result is not None:
        return state.result
    moment = now
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    was_time_up = exam_time_is_up(state, moment)
    state.finished = True
    state.timed_out = bool(timed_out or was_time_up)
    state.duration_s = min(
        state.time_limit_s, exam_elapsed_seconds(state, moment)
    )
    graded_answers: dict[str, str] = {}
    blocked = 0
    for question in state.paper.questions:
        raw = str(state.answers.get(question.exercise_id, "") or "").strip()
        if raw and detect_injection(raw) is not None:
            blocked += 1
            raw = ""
        graded_answers[question.exercise_id] = raw
    state.blocked_count = blocked
    result = grade_paper(state.paper, graded_answers, now=moment)
    state.result = result
    return result


def build_exam_report(state: ExamState) -> ExamReport:
    """汇总交卷结果：正确率、用时、薄弱知识点与错题明细。"""
    result = state.result
    if result is None:
        raise ExamError("考试尚未交卷")
    total = result.total
    correct = result.correct_count
    accuracy = (correct / total) if total else 0.0
    totals: dict[str, int] = {}
    wrong_attempts: dict[str, int] = {}
    names: dict[str, str] = {}
    for item in result.results:
        card_id = item.question.card_id
        totals[card_id] = totals.get(card_id, 0) + 1
        names.setdefault(card_id, item.question.kc_name or card_id)
        if item.correct is not True and item.user_answer.strip():
            wrong_attempts[card_id] = wrong_attempts.get(card_id, 0) + 1
    weak = tuple(
        WeakKnowledgePoint(
            card_id=card_id,
            name=names.get(card_id, card_id),
            wrong=wrong_count,
            total=totals.get(card_id, 0),
        )
        for card_id, wrong_count in sorted(
            wrong_attempts.items(),
            key=lambda pair: (
                -pair[1],
                -totals.get(pair[0], 0),
                names.get(pair[0], pair[0]),
            ),
        )
    )
    wrong_results = tuple(
        item for item in result.results if item.correct is not True
    )
    return ExamReport(
        correct=correct,
        wrong=result.wrong_count,
        manual=result.manual_count,
        total=total,
        accuracy=accuracy,
        duration_s=state.duration_s,
        timed_out=state.timed_out,
        weak_kps=weak,
        wrong_results=wrong_results,
    )


def record_exam_result(
    *,
    state: ExamState,
    store: StudyStoreProtocol,
    repository: Repository | None,
    cards_by_id: Mapping[str, KnowledgeCard],
    consent: Consent,
    now: datetime | None = None,
) -> GradingSummary:
    """把考试作答写入学习记录，并按同意开关同步收据与错题本。"""
    if state.result is None:
        raise ExamError("考试尚未交卷")
    return record_paper_result(
        paper=state.paper,
        result=state.result,
        store=store,
        repository=repository,
        cards_by_id=cards_by_id,
        consent=consent,
        duration_s=state.duration_s,
        now=now,
        goal_prefix="模拟考试",
        audit_op="exam",
    )


def exam_state_to_snapshot(state: ExamState) -> dict[str, object]:
    """把进行中的模拟考试转为可 JSON 序列化的快照。"""
    return {
        "version": EXAM_SNAPSHOT_VERSION,
        "exam_id": state.exam_id,
        "stage": state.stage,
        "paper": state.paper.to_payload(),
        "time_limit_s": state.time_limit_s,
        "started_at": state.started_at.isoformat(),
        "answers": {
            key: value
            for key, value in state.answers.items()
            if isinstance(key, str) and isinstance(value, str)
        },
        "index": state.index,
        "finished": state.finished,
        "timed_out": state.timed_out,
        "duration_s": state.duration_s,
    }


def exam_state_from_snapshot(
    data: object, cards: Sequence[KnowledgeCard] | None = None
) -> ExamState | None:
    """从快照恢复进行中的模拟考试；数据损坏或已交卷时返回 None。"""
    if not isinstance(data, dict):
        return None
    if data.get("version") != EXAM_SNAPSHOT_VERSION:
        return None
    raw_paper = data.get("paper")
    if not isinstance(raw_paper, dict):
        return None
    try:
        paper = AIPaper.from_payload(raw_paper)
    except (KeyError, TypeError, ValueError):
        return None
    if not paper.id or not paper.questions:
        return None
    if cards is not None:
        known = {card.id for card in cards}
        if any(item.card_id not in known for item in paper.questions):
            return None
    exam_id = str(data.get("exam_id", "")).strip()
    if not exam_id:
        return None
    try:
        started_at = datetime.fromisoformat(str(data["started_at"]))
        time_limit_s = int(data.get("time_limit_s", 0))
        index = int(data.get("index", 0))
    except (KeyError, TypeError, ValueError):
        return None
    if started_at.tzinfo is None or time_limit_s <= 0:
        return None
    if not 0 <= index < len(paper.questions):
        return None
    if bool(data.get("finished", False)):
        return None
    known_exercises = {item.exercise_id for item in paper.questions}
    raw_answers = data.get("answers")
    answers: dict[str, str] = {}
    if isinstance(raw_answers, Mapping):
        for key, value in raw_answers.items():
            if (
                isinstance(key, str)
                and isinstance(value, str)
                and key in known_exercises
            ):
                answers[key] = value
    stage = str(
        data.get("stage", paper.params.get("stage", "")) or ""
    )
    return ExamState(
        exam_id=exam_id,
        paper=paper,
        stage=stage,
        time_limit_s=time_limit_s,
        started_at=started_at,
        answers=answers,
        index=index,
    )
