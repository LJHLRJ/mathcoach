"""符号验证拒绝门：恶意表达式必须全部被拒（设计文档 §7、§9）。"""
import sys
import threading
import types
from pathlib import Path

import mathcoach.verify.symbolic as symbolic
from mathcoach.verify.symbolic import (
    SymbolicVerdict,
    are_equivalent,
    clear_verdict_cache,
    close_symbolic_pool,
    expr_variables,
    symbolic_worker_ready,
    validate_expression,
    warm_symbolic_worker,
)

MALICIOUS = [
    "__import__('os')",
    "open('/etc/passwd')",
    "[Symbol('x')]",
    "Symbol(('x',))",
    "x.__class__",
    "x[0]",
    "lambda: 1",
    "f'{x}'",
    "'abc'",
    "x if x else 0",
    "x and y",
    "not x",
    "{'x': 1}",
    "(x, 1)",
]


def test_malicious_expressions_are_rejected():
    """恶意表达式全部被拒绝。"""
    for expression in MALICIOUS:
        assert validate_expression(expression, {"x"}) is not None, expression


def test_safe_expression_passes():
    """安全表达式通过校验。"""
    assert validate_expression("x**2 + sin(x) - 1/2", {"x"}) is None
    assert validate_expression("sqrt(x) + log(x, 2)", {"x"}) is None


def test_variable_whitelist_is_explicit():
    """变量白名单之外的名字被拒绝。"""
    assert validate_expression("x + 1", {"x"}) is None
    assert validate_expression("y + 1", {"x"}) is not None


def test_expr_variables_excludes_function_names():
    """变量提取排除函数名。"""
    assert expr_variables("x**2 + sin(y) + exp(z)") == {"x", "y", "z"}


def test_equivalence_verdicts():
    """等价与不等价判定正确。"""
    assert (
        are_equivalent("(x + 1)**2", "x**2 + 2*x + 1", {"x"}) is SymbolicVerdict.EQUIVALENT
    )
    assert (
        are_equivalent("x + 1", "x + 2", {"x"}) is SymbolicVerdict.NOT_EQUIVALENT
    )


def test_equivalence_rejects_malicious_input():
    """恶意输入返回拒绝状态。"""
    assert (
        are_equivalent("__import__('os')", "x", {"x"}) is SymbolicVerdict.REJECTED
    )


def test_equivalence_ignores_streamlit_fake_main(monkeypatch):
    """Streamlit 会把 app.py 装进 __main__；spawn 不应重跑整页。"""
    clear_verdict_cache()
    # 前面的用例可能已启动常驻 worker，先关掉以强制在假 __main__ 下重启
    close_symbolic_pool()
    fake_main = types.ModuleType("__main__")
    fake_main.__file__ = str(Path(__file__).resolve().parents[1] / "app.py")
    monkeypatch.setitem(sys.modules, "__main__", fake_main)

    verdict = are_equivalent("(x + 1)**2", "x**2 + 2*x + 1", {"x"})

    assert verdict is SymbolicVerdict.EQUIVALENT


def test_verdict_cache_avoids_recompute(monkeypatch):
    """同一表达式对第二次判题直接命中缓存，不再进入化简。"""
    clear_verdict_cache()
    calls: list[tuple[str, str]] = []
    original = symbolic._compute_verdict

    def counting(left, right, variables):
        calls.append((left, right))
        return original(left, right, variables)

    monkeypatch.setattr(symbolic, "_compute_verdict", counting)
    for _ in range(2):
        assert (
            are_equivalent("x + 4", "4 + x", {"x"}, timeout_s=None)
            is SymbolicVerdict.EQUIVALENT
        )
    assert calls == [("x + 4", "4 + x")]


def test_worker_is_reused_across_calls(monkeypatch):
    """常驻 worker 只启动一次，后续判题复用同一进程。"""
    clear_verdict_cache()
    close_symbolic_pool()
    starts: list[object] = []
    original = symbolic._start_process

    def counting(process):
        starts.append(process)
        original(process)

    monkeypatch.setattr(symbolic, "_start_process", counting)
    assert warm_symbolic_worker() is True
    assert symbolic_worker_ready() is True
    assert are_equivalent("x + 5", "5 + x", {"x"}) is SymbolicVerdict.EQUIVALENT
    assert are_equivalent("x + 6", "6 + x", {"x"}) is SymbolicVerdict.EQUIVALENT
    assert len(starts) == 1


def test_worker_start_failure_enters_cooldown(monkeypatch):
    """worker 启动失败后进入冷却，后续判题不再反复等待启动超时。"""
    clear_verdict_cache()
    close_symbolic_pool()
    attempts: list[object] = []

    def failing(process):
        attempts.append(process)
        raise OSError("模拟启动失败")

    monkeypatch.setattr(symbolic, "_start_process", failing)
    try:
        assert warm_symbolic_worker() is False
        assert (
            are_equivalent("x + 7", "7 + x", {"x"})
            is SymbolicVerdict.UNVERIFIED
        )
        assert len(attempts) == 1
    finally:
        close_symbolic_pool()


def test_worker_recovers_after_crash():
    """worker 意外退出后自动重建并重试一次。"""
    clear_verdict_cache()
    close_symbolic_pool()
    assert are_equivalent("x + 8", "8 + x", {"x"}) is SymbolicVerdict.EQUIVALENT
    process = symbolic._POOL._process
    assert process is not None
    process.terminate()
    process.join(timeout=5)
    assert are_equivalent("x + 9", "9 + x", {"x"}) is SymbolicVerdict.EQUIVALENT


def test_concurrent_calls_share_one_worker():
    """多线程同时判题由同一常驻 worker 串行处理。"""
    clear_verdict_cache()
    close_symbolic_pool()
    results: list[SymbolicVerdict] = []
    errors: list[BaseException] = []

    def run(index: int) -> None:
        try:
            results.append(
                are_equivalent(
                    f"x + {index + 20}", f"{index + 20} + x", {"x"}
                )
            )
        except BaseException as exc:  # noqa: BLE001 - 测试线程需收集全部异常
            errors.append(exc)

    threads = [
        threading.Thread(target=run, args=(index,)) for index in range(3)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    assert not errors
    assert len(results) == 3
    assert set(results) == {SymbolicVerdict.EQUIVALENT}


def test_domains_must_match_after_simplification():
    """化简相等但定义域不同的表达式不能判等价。"""
    assert (
        are_equivalent("x/x", "1", {"x"}, timeout_s=None)
        is SymbolicVerdict.UNVERIFIED
    )
    assert (
        are_equivalent("(x**2 - 1)/(x - 1)", "x + 1", {"x"}, timeout_s=None)
        is SymbolicVerdict.UNVERIFIED
    )


def test_real_domain_identity_is_equivalent():
    """实数域上的恒等式仍应判等价。"""
    assert (
        are_equivalent("log(exp(x))", "x", {"x"}, timeout_s=None)
        is SymbolicVerdict.EQUIVALENT
    )
    assert (
        are_equivalent("sqrt(x**2)", "abs(x)", {"x"}, timeout_s=None)
        is SymbolicVerdict.EQUIVALENT
    )


def test_sqrt_square_is_not_x():
    """sqrt(x²) 与 x 在实数域上不等价。"""
    assert (
        are_equivalent("sqrt(x**2)", "x", {"x"}, timeout_s=None)
        is SymbolicVerdict.NOT_EQUIVALENT
    )


def test_equivalence_timeout_is_unverified():
    """超时返回未验证状态，且不把该结论写进缓存。"""
    clear_verdict_cache()
    verdict = are_equivalent("10**10**10", "0", {"x"}, timeout_s=0.01)
    assert verdict is SymbolicVerdict.UNVERIFIED
    key = symbolic._cache_key("10**10**10", "0", frozenset({"x"}))
    assert symbolic._cache_get(key) is None
