"""可选 LLM 增强：严格时间预算 + 结构化校验 + 失败回退本地。"""
from __future__ import annotations

import dataclasses
import json
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

from .models import GeneratedQuestion

DEFAULT_LLM_BUDGET_S: float = 1.5
_JSON_BLOCK = re.compile(r"\{.*\}", re.DOTALL)
_NUMBER = re.compile(r"-?\d+(?:\.\d+)?(?:/\d+)?")


def _answer_leaked(text: str, answer: str) -> bool:
    """按词边界判断题干是否泄露答案，避免短数字命中表达式常数。"""
    if not answer or not text:
        return False
    escaped = re.escape(answer)
    if re.fullmatch(r"[A-Za-z0-9./+\-]+", answer):
        pattern = rf"(?<![A-Za-z0-9]){escaped}(?![A-Za-z0-9])"
    else:
        pattern = escaped
    return re.search(pattern, text) is not None


@dataclass(frozen=True)
class LLMResult:
    """一次受时间预算约束的 LLM 调用结果。"""

    text: str | None
    latency_ms: int
    timed_out: bool = False
    error: str = ""


def call_complete_with_budget(
    provider: object | None,
    system_prompt: str,
    user_prompt: str,
    *,
    budget_s: float = DEFAULT_LLM_BUDGET_S,
) -> LLMResult:
    """在守护线程中调用 ``provider.complete``，超时立即返回本地降级。"""
    if provider is None:
        return LLMResult(None, 0)
    complete = getattr(provider, "complete", None)
    if not callable(complete):
        return LLMResult(None, 0)
    started = time.perf_counter()
    box: dict[str, object] = {}

    def worker() -> None:
        """在守护线程内执行一次补全，把结果或异常写入共享字典。"""
        try:
            box["text"] = complete(system_prompt, user_prompt)
        except Exception as exc:  # 外部服务异常统一降级
            box["error"] = type(exc).__name__

    thread = threading.Thread(target=worker, daemon=True)
    thread.start()
    thread.join(max(0.05, float(budget_s)))
    latency_ms = int((time.perf_counter() - started) * 1000)
    if thread.is_alive():
        return LLMResult(None, latency_ms, timed_out=True)
    raw = box.get("text")
    if not isinstance(raw, str) or not raw.strip():
        return LLMResult(
            None, latency_ms, error=str(box.get("error", "empty"))
        )
    return LLMResult(raw.strip(), latency_ms)


def parse_json_payload(raw: str, keys: tuple[str, ...]) -> str | None:
    """从 LLM 回复中提取指定字符串字段；非 JSON 时返回原文。"""
    text = raw.strip()
    match = _JSON_BLOCK.search(text)
    if match:
        try:
            data = json.loads(match.group(0))
        except json.JSONDecodeError:
            data = None
        if isinstance(data, dict):
            for key in keys:
                value = data.get(key)
                if isinstance(value, str) and value.strip():
                    return value.strip()
            return None
    if text.startswith(("{", "[")):
        return None
    return text


_SYSTEM_REWRITE = (
    "你是数学题库的措辞编辑。只能改写题干与分步解析的表述，"
    "不得改变任何数字、条件、答案与解题步骤，不得在题干中泄露答案。"
    '只输出 JSON：{"stem": "...", "solution_steps": ["...", "..."], '
    '"error_analysis": "..."}。'
)


def build_question_enhancer(
    provider: object | None,
    *,
    budget_s: float = DEFAULT_LLM_BUDGET_S,
) -> Callable[[GeneratedQuestion], GeneratedQuestion | None] | None:
    """构造 AI 出题的可选措辞增强器；无可用 LLM 时返回 None。"""
    if provider is None or not callable(getattr(provider, "complete", None)):
        return None

    def enhance(question: GeneratedQuestion) -> GeneratedQuestion | None:
        """对单道题调用模型改写措辞；超时或校验失败时返回 None。"""
        prompt = (
            f"知识点：{question.kc_name}；题型：{question.ui_type}；难度：{question.difficulty}。\n"
            f"原题干：{question.stem}\n"
            f"参考答案：{question.answer}\n"
            f"分步解析：{'；'.join(question.solution_steps)}\n"
            "请保持所有数字与答案不变，改写为更清晰的题干与分步解析。"
        )
        result = call_complete_with_budget(
            provider, _SYSTEM_REWRITE, prompt, budget_s=budget_s
        )
        if result.text is None:
            return None
        try:
            data = json.loads(result.text)
        except json.JSONDecodeError:
            match = _JSON_BLOCK.search(result.text)
            if not match:
                return None
            try:
                data = json.loads(match.group(0))
            except json.JSONDecodeError:
                return None
        if not isinstance(data, dict):
            return None
        stem = str(data.get("stem", "")).strip()
        steps_raw = data.get("solution_steps")
        if not stem or len(stem) > 400 or not isinstance(steps_raw, list):
            return None
        steps = tuple(
            str(item).strip() for item in steps_raw if str(item).strip()
        )
        if not steps or len(steps) > 12:
            return None
        if _answer_leaked(stem, question.answer):
            return None
        for number in _NUMBER.findall(question.stem):
            if number not in stem:
                return None
        outline = " ".join(steps)
        if question.answer and question.answer not in outline:
            return None
        error = str(data.get("error_analysis", "")).strip() or question.error_analysis
        return dataclasses.replace(
            question,
            stem=stem,
            solution_steps=steps,
            solution_outline=outline,
            error_analysis=error[:400],
            source="llm",
        )

    return enhance
