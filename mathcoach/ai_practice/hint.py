"""AI 阶梯提示与上下文答疑：三阶引导、答案屏蔽、场景限制与超时降级。"""
from __future__ import annotations

import json
import re
import time
from collections.abc import Sequence

from ..domain.models import Exercise, KnowledgeCard
from ..safety.guards import REFUSAL_TEXT, detect_injection
from .llm import DEFAULT_LLM_BUDGET_S, call_complete_with_budget, parse_json_payload
from .models import AIHint, QAAnswer

HINT_TITLES: dict[int, str] = {
    1: "思路方向提示",
    2: "关键步骤点拨",
    3: "部分推导过程",
}
MAX_AI_HINT_LEVEL: int = 3

_OFF_TOPIC = (
    "写诗",
    "写作文",
    "作文",
    "天气",
    "股票",
    "基金",
    "翻译成",
    "电影",
    "电视剧",
    "游戏攻略",
    "写代码",
    "python",
    "java",
    "恋爱",
    "星座",
    "旅游",
    "菜谱",
    "做饭",
    "世界杯",
    "新闻",
)
_GUIDANCE_WORDS = (
    "题",
    "这",
    "怎么",
    "为什么",
    "思路",
    "提示",
    "步骤",
    "公式",
    "定理",
    "概念",
    "定义",
    "不懂",
    "不会",
    "看不懂",
    "条件",
    "已知",
    "求",
    "证明",
    "计算",
    "考点",
    "下一步",
    "这里",
    "答案",
    "对吗",
    "检查",
    "哪里错",
    "卡住",
    "解释",
)
_MATH_HINT = re.compile(r"[0-9+\-*/=<>^√²³π]")
_STEP_NUMBER = re.compile(r"(?:步骤\s*\d+|第\s*\d+\s*[步题])")


def split_steps(outline: str, answer: str = "") -> tuple[str, ...]:
    """把题解拆成步骤数组；用于无显式步骤的题目。"""
    parts = [
        part.strip()
        for part in re.split(r"[；;。\n]+", outline or "")
        if part.strip()
    ]
    steps = [f"步骤 {index}：{part}" for index, part in enumerate(parts, 1)]
    if not steps:
        steps = ["步骤 1：先明确已知条件与所求目标。"]
    if answer:
        steps.append(f"结论：{answer}")
    return tuple(steps)


def mask_answer(text: str, answer: str) -> str:
    """把最终答案替换为占位提示，避免提示直接展示完整答案。

    “步骤 2”“第 3 步”等步骤编号中的数字不是答案，不参与替换与泄漏判定。
    """
    if not answer or not text:
        return text
    escaped = re.escape(answer)
    if re.fullmatch(r"[A-Za-z0-9./+\-]+", answer):
        pattern = rf"(?<![A-Za-z0-9]){escaped}(?![A-Za-z0-9])"
    else:
        pattern = escaped
    protected = [match.span() for match in _STEP_NUMBER.finditer(text)]

    def _replace(match: re.Match[str]) -> str:
        start, end = match.span()
        if any(left <= start and end <= right for left, right in protected):
            return match.group(0)
        return "（最后一步请自己完成）"

    return re.sub(pattern, _replace, text)


def answer_leaked(text: str, answer: str) -> bool:
    """判断文本中是否出现了最终答案（按词边界匹配短数字）。"""
    if not answer or not text:
        return False
    return mask_answer(text, answer) != text


def resolve_max_hint_level(hint_ceiling: int | None) -> int:
    """结合依赖度上限决定 AI 提示最高层级。"""
    if hint_ceiling is None:
        return MAX_AI_HINT_LEVEL
    return max(1, min(MAX_AI_HINT_LEVEL, int(hint_ceiling)))


def next_hint_level(current_level: int, max_level: int = MAX_AI_HINT_LEVEL) -> int:
    """逐级推进 AI 提示层级，不超过依赖度上限。"""
    ceiling = max(1, min(MAX_AI_HINT_LEVEL, int(max_level)))
    if current_level < 1:
        return 1
    return min(ceiling, int(current_level) + 1)


def _steps_for(
    exercise: Exercise, extra_steps: Sequence[str] = ()
) -> tuple[str, ...]:
    if extra_steps:
        steps = tuple(str(item).strip() for item in extra_steps if str(item).strip())
        if steps:
            return steps
    return split_steps(exercise.solution_outline, exercise.answer)


def _local_hint_text(
    card: KnowledgeCard,
    exercise: Exercise,
    level: int,
    steps: tuple[str, ...],
    doubt_lines: Sequence[str],
) -> str:
    if level <= 1:
        lines = [
            f"先判断这道题考查的知识点：「{card.name}」。",
            f"核心概念：{card.definition}",
            "再读一遍题干，把已知条件与所求目标分别列出来，想一想它们之间用哪个关系式连接。",
        ]
        if card.mistakes:
            lines.append(f"注意常见误区：{card.mistakes[0]}。")
    elif level == 2:
        first = steps[0] if steps else "先把已知条件转化为数学表达式或方程。"
        lines = [
            f"关键第一步：{first}",
            "先只完成这一步，不要急着求出最终结果。",
        ]
        if card.intuition:
            lines.append(f"可以这样理解：{card.intuition}")
    else:
        partial = list(steps[: max(1, len(steps) - 1)])
        lines = ["下面是部分推导，最后一步请你自己完成并检查："]
        lines.extend(partial[:3])
        lines.append("对照题干检查每一步的条件，再尝试完成最后一步。")
    if doubt_lines:
        lines.insert(0, "你在学习时标记的存疑点：" + "；".join(doubt_lines))
    return mask_answer("\n".join(lines), exercise.answer)


def _context_terms(card: KnowledgeCard, exercise: Exercise) -> set[str]:
    text = f"{card.name} {card.course} {card.definition} {card.intuition} {exercise.stem}"
    terms: set[str] = set()
    for run in re.findall(r"[\u4e00-\u9fff]+", text):
        terms.update(run[index : index + 2] for index in range(len(run) - 1))
    for word in re.findall(r"[A-Za-z0-9]{2,}", text):
        terms.add(word.lower())
    return {term for term in terms if term}


def question_in_context(
    question: str, card: KnowledgeCard, exercise: Exercise
) -> bool:
    """判断自由提问是否围绕当前知识点/题目。"""
    text = question.strip().lower()
    if not text:
        return True
    if any(term in text for term in _OFF_TOPIC):
        if not any(
            word in text
            for word in ("题", "公式", "定理", "函数", "方程", "计算", "知识点", "这一步")
        ):
            return False
    if any(term in text for term in _context_terms(card, exercise)):
        return True
    if any(word in text for word in _GUIDANCE_WORDS):
        return True
    return bool(_MATH_HINT.search(text))


def _local_qa_text(
    card: KnowledgeCard,
    exercise: Exercise,
    question: str,
    level: int,
    steps: tuple[str, ...],
    doubt_lines: Sequence[str],
) -> str:
    text = question.strip()
    if not text:
        return "请先输入你想问的问题，例如：第一步该怎么想？这个公式为什么这样用？"
    lines: list[str] = []
    if doubt_lines:
        lines.append("你标记的存疑点：" + "；".join(doubt_lines))
    wants_answer = any(
        word in text for word in ("答案", "结果是什么", "直接告诉", "最终结果")
    )
    asks_concept = any(
        word in text for word in ("公式", "概念", "定义", "定理", "为什么", "原理")
    )
    asks_step = any(
        word in text
        for word in ("下一步", "怎么", "不会", "卡住", "看不懂", "思路", "步骤", "提示", "先做")
    )
    if wants_answer:
        first = steps[0] if steps else "先写出已知条件与所求目标之间的关系式。"
        lines.append(
            f"我不能直接给出最终答案，但可以带你走关键步骤：{first}"
        )
        lines.append("你先试着完成这一步，再告诉我你得到什么。")
    elif asks_concept:
        lines.append(f"回到「{card.name}」：{card.definition}")
        if card.intuition:
            lines.append(f"直观理解：{card.intuition}")
        if card.mistakes:
            lines.append(f"常见误区：{card.mistakes[0]}。")
        lines.append("再对照当前题目，看看这个关系式能用在哪个条件上。")
    elif asks_step:
        index = max(0, min(len(steps) - 1, max(0, level - 1)))
        step = steps[index] if steps else "先把已知条件转化为数学表达式。"
        lines.append(f"可以先看这一步：{step}")
        lines.append("想一想为什么这样做，以及它对最终目标有什么作用。")
    else:
        first = steps[0] if steps else "先把已知条件转化为数学表达式或方程。"
        lines.append(f"结合「{card.name}」：{card.intuition or card.definition}")
        lines.append(f"针对这道题，建议先：{first}")
        lines.append("你可以告诉我你卡在哪一步，我再继续追问引导。")
    return mask_answer("\n".join(lines), exercise.answer)


_SYSTEM_HINT = (
    "你是数学陪练 AI 助教。必须严格围绕当前知识点与当前题目进行阶梯式引导："
    "先给思路方向，再给关键步骤，最后只给部分推导；不得直接给出最终答案、"
    "完整解答或选择题正确选项，不得回答与当前数学场景无关的问题。"
    '只输出 JSON：{"hint": "..."}。'
)
_SYSTEM_QA = (
    "你是数学陪练 AI 助教。只能回答与当前知识点、当前题目相关的问题，"
    "用苏格拉底式提问引导；不得直接给出最终答案或完整解答；"
    "与当前学习场景无关的请求必须拒绝并拉回当前题目。"
    '只输出 JSON：{"answer": "..."}。'
)


def _llm_json_text(raw: str, key: str) -> str | None:
    match = re.search(r"\{.*\}", raw, re.DOTALL)
    if match:
        try:
            data = json.loads(match.group(0))
        except json.JSONDecodeError:
            data = None
        if isinstance(data, dict):
            value = data.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
            return None
    return parse_json_payload(raw, (key,))


def build_ai_hint(
    *,
    card: KnowledgeCard,
    exercise: Exercise,
    level: int,
    solution_steps: Sequence[str] = (),
    doubt_lines: Sequence[str] = (),
    max_level: int = MAX_AI_HINT_LEVEL,
    hint_ceiling: int | None = None,
    provider: object | None = None,
    budget_s: float = DEFAULT_LLM_BUDGET_S,
) -> AIHint:
    """生成一次 AI 阶梯提示；LLM 超时或输出泄露答案时回退本地。"""
    started = time.perf_counter()
    ceiling = resolve_max_hint_level(
        hint_ceiling if hint_ceiling is not None else max_level
    )
    clamped = max(1, min(ceiling, int(level or 1)))
    steps = _steps_for(exercise, solution_steps)
    local_text = _local_hint_text(card, exercise, clamped, steps, doubt_lines)

    if provider is not None and callable(getattr(provider, "complete", None)):
        prompt = (
            f"当前知识点：{card.name}\n定义：{card.definition}\n直觉：{card.intuition}\n"
            f"常见误区：{'；'.join(card.mistakes)}\n"
            f"题目：{exercise.stem}\n"
            f"题型：{exercise.kind.value}\n"
            f"当前提示层级：{clamped}/3（{HINT_TITLES[clamped]}）\n"
            f"参考步骤（不得原样展示最终答案）：{'；'.join(steps)}\n"
            f"学生存疑：{'；'.join(doubt_lines) or '无'}\n"
            "请给出不超过 160 字的引导，不要出现最终答案。"
        )
        result = call_complete_with_budget(
            provider, _SYSTEM_HINT, prompt, budget_s=budget_s
        )
        if result.text is not None:
            candidate = _llm_json_text(result.text, "hint")
            if (
                candidate
                and 10 <= len(candidate) <= 600
                and not answer_leaked(candidate, exercise.answer)
            ):
                latency = int((time.perf_counter() - started) * 1000)
                return AIHint(
                    level=clamped,
                    title=HINT_TITLES[clamped],
                    text=candidate,
                    source="llm",
                    latency_ms=latency,
                )

    latency = int((time.perf_counter() - started) * 1000)
    return AIHint(
        level=clamped,
        title=HINT_TITLES[clamped],
        text=local_text,
        source="local",
        latency_ms=latency,
    )


def ask_ai_question(
    *,
    card: KnowledgeCard,
    exercise: Exercise,
    question: str,
    hint_level: int = 0,
    solution_steps: Sequence[str] = (),
    doubt_lines: Sequence[str] = (),
    provider: object | None = None,
    budget_s: float = DEFAULT_LLM_BUDGET_S,
) -> QAAnswer:
    """回答学生自由提问：注入拦截、场景限制、答案屏蔽与超时降级。"""
    started = time.perf_counter()
    text = question.strip()
    blocked = detect_injection(text)
    if blocked is not None:
        return QAAnswer(
            text=REFUSAL_TEXT,
            source="local",
            latency_ms=int((time.perf_counter() - started) * 1000),
            refused=True,
            blocked=True,
        )
    if not text:
        return QAAnswer(
            text="请先输入你想问的问题，例如：第一步该怎么想？这个公式为什么这样用？",
            source="local",
            latency_ms=int((time.perf_counter() - started) * 1000),
        )
    if not question_in_context(text, card, exercise):
        return QAAnswer(
            text=(
                f"当前我只能围绕「{card.name}」和这道题提供引导，"
                "请把问题改成与当前知识点或题目相关的内容。"
            ),
            source="local",
            latency_ms=int((time.perf_counter() - started) * 1000),
            refused=True,
        )

    steps = _steps_for(exercise, solution_steps)
    local_text = _local_qa_text(card, exercise, text, hint_level, steps, doubt_lines)
    if provider is not None and callable(getattr(provider, "complete", None)):
        prompt = (
            f"当前知识点：{card.name}\n定义：{card.definition}\n直觉：{card.intuition}\n"
            f"题目：{exercise.stem}\n"
            f"当前已给提示层级：{hint_level}/3\n"
            f"学生存疑：{'；'.join(doubt_lines) or '无'}\n"
            f"学生问题：{text}\n"
            "请结合当前场景回答，不超过 180 字，不要给出最终答案。"
        )
        result = call_complete_with_budget(
            provider, _SYSTEM_QA, prompt, budget_s=budget_s
        )
        if result.text is not None:
            candidate = _llm_json_text(result.text, "answer")
            if (
                candidate
                and 5 <= len(candidate) <= 600
                and not answer_leaked(candidate, exercise.answer)
            ):
                return QAAnswer(
                    text=candidate,
                    source="llm",
                    latency_ms=int((time.perf_counter() - started) * 1000),
                )
    return QAAnswer(
        text=local_text,
        source="local",
        latency_ms=int((time.perf_counter() - started) * 1000),
    )
