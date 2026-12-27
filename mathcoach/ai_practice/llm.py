"""可选 LLM 增强：严格时间预算 + 结构化校验 + 失败回退本地。"""
from __future__ import annotations

import dataclasses
import json
import re
from collections.abc import Callable

from ..llm_budget import (
    DEFAULT_LLM_BUDGET_S,
    LLMResult,
    call_complete_with_budget,
)
from .models import GeneratedQuestion

__all__ = [
    "DEFAULT_LLM_BUDGET_S",
    "LLMResult",
    "build_question_enhancer",
    "call_complete_with_budget",
    "parse_json_payload",
]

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
