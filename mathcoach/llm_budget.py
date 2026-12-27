"""可选 LLM 调用的统一时间预算与在途并发上限。

增强型模型调用都在守护线程中执行，超过预算立即返回本地降级，
避免弱网或外部服务异常阻塞界面；在途线程达到上限时直接拒绝新调用，
防止超时遗留线程持续累积。
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass

DEFAULT_LLM_BUDGET_S: float = 1.5
MAX_INFLIGHT_CALLS: int = 8

_inflight_lock = threading.Lock()
_inflight_calls: list[int] = [0]


@dataclass(frozen=True)
class LLMResult:
    """一次受时间预算约束的 LLM 调用结果。

    Attributes:
        text: 模型返回的非空文本；超时、并发已满或异常时为 None。
        latency_ms: 调用耗时毫秒数。
        timed_out: 是否因预算耗尽或并发已满未取得结果。
        error: 异常类型名、``busy`` 或 ``empty`` 等失败标记。
    """

    text: str | None
    latency_ms: int
    timed_out: bool = False
    error: str = ""


def inflight_call_count() -> int:
    """返回当前尚未结束的调用线程数量。"""
    with _inflight_lock:
        return _inflight_calls[0]


def call_complete_with_budget(
    provider: object | None,
    system_prompt: str,
    user_prompt: str,
    *,
    budget_s: float | None = None,
) -> LLMResult:
    """在守护线程中调用 ``provider.complete``，超时立即降级。

    Args:
        provider: 带 ``complete(system_prompt, user_prompt)`` 方法的对象。
        system_prompt: 系统提示词。
        user_prompt: 输入提示词。
        budget_s: 等待上限秒数；None 时使用 ``DEFAULT_LLM_BUDGET_S``。

    Returns:
        ``LLMResult``；未取得有效文本时 ``text`` 为 None。
    """
    if provider is None:
        return LLMResult(None, 0)
    complete = getattr(provider, "complete", None)
    if not callable(complete):
        return LLMResult(None, 0)
    limit_s = DEFAULT_LLM_BUDGET_S if budget_s is None else float(budget_s)
    with _inflight_lock:
        if _inflight_calls[0] >= MAX_INFLIGHT_CALLS:
            return LLMResult(None, 0, timed_out=True, error="busy")
        _inflight_calls[0] += 1
    started = time.perf_counter()
    box: dict[str, object] = {}

    def worker() -> None:
        """执行一次补全并把结果或异常写入共享字典。"""
        try:
            box["text"] = complete(system_prompt, user_prompt)
        except Exception as exc:  # 外部服务异常统一降级
            box["error"] = type(exc).__name__
        finally:
            with _inflight_lock:
                _inflight_calls[0] -= 1

    thread = threading.Thread(
        target=worker,
        name="mathcoach-llm-call",
        daemon=True,
    )
    thread.start()
    thread.join(max(0.05, limit_s))
    latency_ms = int((time.perf_counter() - started) * 1000)
    if thread.is_alive():
        return LLMResult(None, latency_ms, timed_out=True)
    raw = box.get("text")
    if not isinstance(raw, str) or not raw.strip():
        return LLMResult(
            None, latency_ms, error=str(box.get("error", "empty"))
        )
    return LLMResult(raw.strip(), latency_ms)


__all__ = [
    "DEFAULT_LLM_BUDGET_S",
    "LLMResult",
    "MAX_INFLIGHT_CALLS",
    "call_complete_with_budget",
    "inflight_call_count",
]
