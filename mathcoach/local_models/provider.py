"""本地模型 Provider：把已启用的本地对话模型接入既有 AI 提示与答疑协议。"""
from __future__ import annotations

import json
import re

from ..domain.models import Exercise
from ..llm.base import ParsedAnswer, RenderTask
from ..llm.prompts import SYSTEM_PARSER, SYSTEM_TUTOR
from .manager import LocalModelManager
from .models import CAP_CHAT, LocalModelRequest

_JSON_BLOCK = re.compile(r"\{.*\}", re.DOTALL)


def _extract_json(text: str) -> dict[str, object]:
    """从模型输出中提取 JSON 对象；失败时抛出 ValueError。"""
    candidate = text.strip()
    if candidate.startswith("```"):
        lines = [
            line for line in candidate.splitlines() if not line.strip().startswith("```")
        ]
        candidate = "\n".join(lines).strip()
    try:
        parsed = json.loads(candidate)
    except json.JSONDecodeError:
        match = _JSON_BLOCK.search(candidate)
        if match is None:
            raise ValueError("本地模型未返回 JSON 对象") from None
        parsed = json.loads(match.group(0))
    if not isinstance(parsed, dict):
        raise ValueError("本地模型返回的不是 JSON 对象")
    return parsed


class LocalModelProvider:
    """实现既有 ``Provider`` 协议的本地对话模型包装。"""

    def __init__(self, manager: LocalModelManager, version_id: str) -> None:
        """绑定管理器与已启用的对话模型版本。"""
        self._manager = manager
        self._version_id = version_id

    def _complete(self, system_prompt: str, user_prompt: str) -> str:
        """调用本地对话模型并返回文本；失败时抛出异常供降级层处理。"""
        response = self._manager.invoke(
            self._version_id,
            LocalModelRequest(
                CAP_CHAT,
                {
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ]
                },
            ),
        )
        if not response.ok:
            raise RuntimeError(response.error or "本地模型调用失败")
        text = response.text.strip()
        if not text:
            raise RuntimeError("本地模型未返回文本内容")
        return text

    def render(self, task: RenderTask) -> str:
        """用本地模型润色确定性讲解素材。"""
        return self._complete(SYSTEM_TUTOR, task.content)

    def complete(self, system_prompt: str, user_prompt: str) -> str:
        """通用补全接口；供追问与结构化任务使用。"""
        return self._complete(system_prompt, user_prompt)

    def parse_freeform(self, text: str, exercise: Exercise) -> ParsedAnswer:
        """把自由文本作答归一为结构化答案；格式非法时抛出异常触发降级。"""
        prompt = (
            f"题目：{exercise.stem}\n"
            f"作答：{text}\n"
            "请仅输出 JSON："
            '{"normalized_value": string|null, "confidence": number, "reason": string}'
        )
        raw = self._complete(SYSTEM_PARSER, prompt)
        payload = _extract_json(raw)
        value = payload.get("normalized_value")
        normalized = None if value is None else str(value)
        try:
            confidence = float(payload.get("confidence", 0.0))
        except (TypeError, ValueError):
            confidence = 0.0
        confidence = max(0.0, min(1.0, confidence))
        reason = str(payload.get("reason", "")).strip()
        return ParsedAnswer(
            normalized_value=normalized,
            confidence=confidence,
            reason=reason or "本地模型归一",
        )


__all__ = ["LocalModelProvider"]
