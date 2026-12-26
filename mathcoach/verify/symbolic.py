"""符号验证拒绝门（设计文档 §7）。

执行顺序：
1. ``ast.parse(mode="eval")``；
2. 只允许 Expression / BinOp(+ - * / **) / UnaryOp / 白名单函数 Call /
   白名单变量 Name / 有限数值常量；属性、下标、lambda、推导式、f-string、
   容器、字符串常量一律拒绝；
3. 用 sympy ``parse_expr`` 转换，``local_dict`` 只含显式变量，
   ``global_dict`` 只含安全子集且不暴露真实 builtins；
4. 二次检查 ``free_symbols``；
5. 在常驻子进程内执行 ``simplify(a - b) == 0``，超时/异常返回 UNVERIFIED；
   结论按表达式对写入 LRU 缓存，超时结论不缓存；显式传 ``timeout_s=None``
   时在当前进程计算，用于已知可控的离线场景。

上层拿到 UNVERIFIED 时必须标注“需人工核对”，不得伪装成确定判分。
"""
from __future__ import annotations

import ast
import atexit
import sys
import threading
import time
from collections import OrderedDict
from enum import Enum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import multiprocessing as mp
    from multiprocessing.connection import Connection

    import sympy

ALLOWED_FUNCTIONS: frozenset[str] = frozenset(
    {
        "sin",
        "cos",
        "tan",
        "cot",
        "sec",
        "csc",
        "asin",
        "acos",
        "atan",
        "sinh",
        "cosh",
        "tanh",
        "log",
        "ln",
        "exp",
        "sqrt",
        "abs",
    }
)
_BIN_OPS = (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow)
_UNARY_OPS = (ast.UAdd, ast.USub)
# 单次化简等待上限；worker 冷启动不计入，正常内容化简实测均在毫秒级。
# 上限只用于拦截病态输入，避免学生提交后长时间无反馈。
DEFAULT_TIMEOUT_S: float = 8.0
# worker 冷启动需要重新导入 sympy，慢机器/打包环境可能超过 10 秒；
# 该等待只发生在预热或首次判题，不计入单次化简超时。
WORKER_STARTUP_TIMEOUT_S: float = 30.0
# 启动失败后短暂冷却，避免每次判题都重新等待启动超时
WORKER_FAILURE_COOLDOWN_S: float = 30.0
# 缓存键带版本号；判题语义变化时递增，避免旧进程/旧缓存复用错误结论
VERDICT_CACHE_VERSION: int = 2
VERDICT_CACHE_MAX: int = 512


class SymbolicVerdict(str, Enum):
    """符号比较的四种结论；“不等”和“无法确认”必须分开处理。"""

    EQUIVALENT = "equivalent"          # 差值化简为 0
    NOT_EQUIVALENT = "not_equivalent"  # 差值化简后不为 0
    UNVERIFIED = "unverified"          # 超时、解析失败或结果含 nan/oo，需人工核对
    REJECTED = "rejected"              # 输入未通过 AST 白名单


class _Rejected(Exception):
    """AST 不在白名单内。"""


def _check_node(node: ast.AST, variables: frozenset[str]) -> None:
    """递归检查一个 AST 节点是否落在白名单内。

    只放行数值常量、白名单变量、``+ - * / **``、正负号与白名单数学函数；
    其余节点一律抛 ``_Rejected``。变量名必须既是合法标识符又在 ``variables`` 中。
    """
    if isinstance(node, ast.Constant):
        if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
            raise _Rejected("只允许数值常量，字符串/布尔常量被拒绝")
        if isinstance(node.value, float) and (
            node.value != node.value or node.value in (float("inf"), float("-inf"))
        ):
            raise _Rejected("数值常量必须是有限值")
        return
    if isinstance(node, ast.Name):
        if not node.id.isidentifier() or node.id not in variables:
            raise _Rejected(f"变量 {node.id!r} 不在白名单")
        return
    if isinstance(node, ast.BinOp):
        if not isinstance(node.op, _BIN_OPS):
            raise _Rejected(f"不允许的运算符 {type(node.op).__name__}")
        _check_node(node.left, variables)
        _check_node(node.right, variables)
        return
    if isinstance(node, ast.UnaryOp):
        if not isinstance(node.op, _UNARY_OPS):
            raise _Rejected("只允许正负号")
        _check_node(node.operand, variables)
        return
    if isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name) or node.func.id not in ALLOWED_FUNCTIONS:
            raise _Rejected("只允许白名单数学函数")
        if node.keywords:
            raise _Rejected("不允许关键字参数")
        if not 1 <= len(node.args) <= 2:
            raise _Rejected("函数参数数量不合法")
        for arg in node.args:
            _check_node(arg, variables)
        return
    raise _Rejected(f"不允许的语法节点 {type(node).__name__}")


def validate_expression(expression: str, variables: set[str] | frozenset[str]) -> str | None:
    """检查表达式是否只使用白名单语法，返回拒绝原因或 None。

    空串、语法错误、变量不在 ``variables``、函数不在 ``ALLOWED_FUNCTIONS``、
    关键字参数，以及属性、下标、lambda、推导式、容器、字符串常量都会被拒绝。
    只做静态检查，不执行表达式，也不判断数学等价。

    Args:
        expression: 待检查的表达式文本。
        variables: 允许出现的变量名；通常由标准答案经 ``expr_variables`` 提取。

    Returns:
        通过时返回 ``None``；否则返回一句可直接展示的中文原因。
    """
    if not isinstance(expression, str) or not expression.strip():
        return "表达式为空"
    try:
        tree = ast.parse(expression.strip(), mode="eval")
    except SyntaxError as exc:
        return f"无法解析：{exc.msg}"
    try:
        _check_node(tree.body, frozenset(variables))
    except _Rejected as exc:
        return str(exc)
    return None


def expr_variables(expression: str) -> set[str]:
    """从可信来源（标准答案）提取变量名，供白名单使用。

    只收集 ``ast.Name`` 节点并剔除函数名；语法错误时返回空集合。
    只能用于标准答案或 accepted，不能拿学生的原始输入放宽白名单。

    Args:
        expression: 标准答案或被接受答案的表达式文本。

    Returns:
        变量名集合；解析失败时为空集。
    """
    try:
        tree = ast.parse(str(expression).strip(), mode="eval")
    except SyntaxError:
        return set()
    names = {node.id for node in ast.walk(tree.body) if isinstance(node, ast.Name)}
    return names - ALLOWED_FUNCTIONS


def _safe_globals() -> dict:
    """构造 sympy 的全局命名空间。

    只放白名单数学函数与符号构造器，``__builtins__`` 置空，
    避免 ``parse_expr`` 通过表达式访问导入、文件或系统能力。
    """
    import sympy

    return {
        "__builtins__": {},  # 不暴露真实 builtins
        "Symbol": sympy.Symbol,
        "Integer": sympy.Integer,
        "Float": sympy.Float,
        "Rational": sympy.Rational,
        "Add": sympy.Add,
        "Mul": sympy.Mul,
        "Pow": sympy.Pow,
        "sin": sympy.sin,
        "cos": sympy.cos,
        "tan": sympy.tan,
        "cot": sympy.cot,
        "sec": sympy.sec,
        "csc": sympy.csc,
        "asin": sympy.asin,
        "acos": sympy.acos,
        "atan": sympy.atan,
        "sinh": sympy.sinh,
        "cosh": sympy.cosh,
        "tanh": sympy.tanh,
        "log": sympy.log,
        "ln": sympy.log,
        "exp": sympy.exp,
        "sqrt": sympy.sqrt,
        "abs": sympy.Abs,
    }


def _parse(expression: str, variables: frozenset[str]) -> sympy.Expr | None:
    """把表达式转成 sympy 对象；无法转换时返回 None。

    变量按实数域解析：本应用的内容均为实值表达式，实变量假设能让
    ``log(exp(x))`` 正确化简为 ``x``，同时不改变定义域检查。
    ``local_dict`` 只含 ``variables`` 中的符号，转换后再检查一次自由变量，
    防止解析器自动引入额外符号。

    Args:
        expression: 已通过 ``validate_expression`` 的表达式文本。
        variables: 允许的自由变量集合。

    Returns:
        ``sympy.Expr``，或无法安全转换时的 ``None``。
    """
    import sympy
    from sympy.parsing.sympy_parser import parse_expr

    local_dict = {
        name: sympy.Symbol(name, real=True) for name in variables
    }
    value = parse_expr(
        expression.strip(),
        local_dict=local_dict,
        global_dict=_safe_globals(),
        evaluate=True,
    )
    value = sympy.sympify(value)
    if not isinstance(value, sympy.Expr):
        return None
    if {str(symbol) for symbol in value.free_symbols} - set(variables):
        return None
    return value


def _parse_unevaluated(
    expression: str, variables: frozenset[str]
) -> sympy.Expr | None:
    """保留原始结构解析表达式，供定义域检查使用。

    ``evaluate=False`` 避免 sympy 先把 ``x/x`` 约分成 ``1``；
    否则定义域信息会在解析阶段丢失。只允许已通过白名单的表达式进入。

    Args:
        expression: 已通过白名单的表达式文本。
        variables: 允许的自由变量集合。

    Returns:
        ``sympy.Expr``，或无法安全转换时的 ``None``。
    """
    import sympy
    from sympy.parsing.sympy_parser import parse_expr

    local_dict = {
        name: sympy.Symbol(name, real=True) for name in variables
    }
    try:
        value = parse_expr(
            expression.strip(),
            local_dict=local_dict,
            global_dict=_safe_globals(),
            evaluate=False,
        )
    except (SyntaxError, TypeError, ValueError):
        return None
    if not isinstance(value, sympy.Expr):
        return None
    if {str(symbol) for symbol in value.free_symbols} - set(variables):
        return None
    return value


def _domains_match(
    left: str, right: str, variables: frozenset[str]
) -> bool | None:
    """检查两个表达式的实数定义域是否一致。

    只在差值化简为 0 后调用，用来拦截 ``x/x`` 与 ``1`` 这类
    “化简后相等、但原式在部分点无定义”的假阳性。
    无法可靠计算定义域时返回 ``None``，由上层按“需人工核对”处理。

    Args:
        left: 待比较表达式。
        right: 参照表达式。
        variables: 允许的自由变量集合。

    Returns:
        True 表示每个变量的定义域都一致；False 表示存在差异；
        None 表示无法可靠判断。
    """
    if not variables:
        return True
    import sympy
    from sympy.calculus.util import continuous_domain

    a = _parse_unevaluated(left, variables)
    b = _parse_unevaluated(right, variables)
    if a is None or b is None:
        return None
    try:
        for name in sorted(variables):
            symbol = sympy.Symbol(name, real=True)
            domain_a = continuous_domain(a, symbol, sympy.S.Reals)
            domain_b = continuous_domain(b, symbol, sympy.S.Reals)
            if domain_a != domain_b:
                return False
    except Exception:
        return None
    return True


def _cache_key(
    left: str, right: str, variables: frozenset[str]
) -> tuple[str, str, tuple[str, ...], int]:
    """构造判题缓存键；变量排序保证集合顺序不影响命中。"""
    return (
        left.strip(),
        right.strip(),
        tuple(sorted(variables)),
        VERDICT_CACHE_VERSION,
    )


_CACHE_LOCK = threading.Lock()
_VERDICT_CACHE: OrderedDict[
    tuple[str, str, tuple[str, ...], int], SymbolicVerdict
] = OrderedDict()
# 可由运行优化策略动态调整的缓存上限；默认与 VERDICT_CACHE_MAX 保持一致
_VERDICT_CACHE_LIMIT = VERDICT_CACHE_MAX


def configure_verdict_cache_limit(limit: int) -> dict[str, int]:
    """动态调整判题 LRU 缓存上限并立即裁剪超出条目。

    Args:
        limit: 目标条数，钳制到 16–8192。

    Returns:
        含调整前后上限、条目数与裁剪条数的统计字典。
    """
    global _VERDICT_CACHE_LIMIT  # noqa: PLW0603 运行优化策略需要动态调整模块级缓存上限
    try:
        target = int(limit)
    except (TypeError, ValueError):
        target = VERDICT_CACHE_MAX
    target = max(16, min(8192, target))
    with _CACHE_LOCK:
        before_limit = _VERDICT_CACHE_LIMIT
        entries_before = len(_VERDICT_CACHE)
        _VERDICT_CACHE_LIMIT = target
        while len(_VERDICT_CACHE) > target:
            _VERDICT_CACHE.popitem(last=False)
        entries_after = len(_VERDICT_CACHE)
    return {
        "limit_before": before_limit,
        "limit_after": target,
        "entries_before": entries_before,
        "entries_after": entries_after,
        "trimmed": entries_before - entries_after,
    }


def verdict_cache_limit() -> int:
    """返回当前判题 LRU 缓存上限。"""
    return _VERDICT_CACHE_LIMIT


def verdict_cache_size() -> int:
    """返回当前判题缓存条目数。"""
    with _CACHE_LOCK:
        return len(_VERDICT_CACHE)


def _cache_get(
    key: tuple[str, str, tuple[str, ...], int],
) -> SymbolicVerdict | None:
    """读取缓存并刷新 LRU 顺序。"""
    with _CACHE_LOCK:
        verdict = _VERDICT_CACHE.get(key)
        if verdict is not None:
            _VERDICT_CACHE.move_to_end(key)
        return verdict


def _cache_put(
    key: tuple[str, str, tuple[str, ...], int], verdict: SymbolicVerdict
) -> None:
    """写入缓存；UNVERIFIED 可能来自超时，不缓存以免锁死错误结论。"""
    if verdict is SymbolicVerdict.UNVERIFIED:
        return
    with _CACHE_LOCK:
        _VERDICT_CACHE[key] = verdict
        _VERDICT_CACHE.move_to_end(key)
        while len(_VERDICT_CACHE) > _VERDICT_CACHE_LIMIT:
            _VERDICT_CACHE.popitem(last=False)


def clear_verdict_cache() -> None:
    """清空判题缓存；供测试或内容/算法变更后的维护使用。"""
    with _CACHE_LOCK:
        _VERDICT_CACHE.clear()


def _compute_verdict(
    left: str, right: str, variables: frozenset[str]
) -> SymbolicVerdict:
    """化简 ``left - right`` 并给出结论，无法可靠化简时返回 UNVERIFIED。

    差值为 0 才算 EQUIVALENT；``nan``、``zoo``、``±oo`` 视为不可确认，
    不能当成“不相等”。这里不重复做 AST 检查，使用前必须已过白名单。

    Args:
        left: 待比较表达式。
        right: 参照表达式。
        variables: 允许的自由变量集合。

    Returns:
        ``EQUIVALENT``、``NOT_EQUIVALENT`` 或 ``UNVERIFIED``。
    """
    import sympy

    a = _parse(left, variables)
    b = _parse(right, variables)
    if a is None or b is None:
        return SymbolicVerdict.UNVERIFIED
    try:
        difference = sympy.simplify(a - b)
    except Exception:
        return SymbolicVerdict.UNVERIFIED
    if difference.has(sympy.nan, sympy.zoo, sympy.oo, -sympy.oo):
        return SymbolicVerdict.UNVERIFIED
    if difference != 0:
        return SymbolicVerdict.NOT_EQUIVALENT
    # 化简相等不代表原式处处有定义：x/x 会被约分成 1，但 x=0 时无定义。
    domain = _domains_match(left, right, variables)
    return (
        SymbolicVerdict.EQUIVALENT
        if domain is True
        else SymbolicVerdict.UNVERIFIED
    )


def _worker_loop(connection: Connection) -> None:
    """常驻子进程入口：预导入 sympy 后循环接收表达式对。

    启动完成后先回传 ``"ready"``，sympy 不可用时回传 ``"error"`` 并退出；
    每条任务只回传结论字符串。任何计算异常都降级为 UNVERIFIED，
    收到 ``None`` 或管道断开时正常退出。
    """
    try:
        import sympy  # noqa: F401  预热：把导入耗时从单次判题里移出去
    except Exception:
        try:
            connection.send("error")
        except (BrokenPipeError, OSError):
            pass
        finally:
            connection.close()
        return
    try:
        connection.send("ready")
        while True:
            try:
                task = connection.recv()
            except (EOFError, OSError):
                break
            if task is None:
                break
            left, right, variables = task
            try:
                verdict = _compute_verdict(left, right, variables)
            except Exception:
                verdict = SymbolicVerdict.UNVERIFIED
            try:
                connection.send(verdict.value)
            except (BrokenPipeError, OSError):
                break
    except (BrokenPipeError, OSError):
        pass
    finally:
        connection.close()


def _start_process(process: mp.Process) -> None:
    """启动子进程，并避免 spawn 重跑宿主主脚本。

    判题统一走 spawn：POSIX 的 fork 在多线程 Streamlit 进程里有死锁风险，
    而 Python 3.14 的默认 forkserver 在冻结环境中兼容性也不稳定。
    spawn 子进程会按 ``sys.modules["__main__"].__file__`` 重新执行主脚本；
    Streamlit 会把 ``app.py`` 装进 ``__main__``，于是子进程跑整页 UI 而不是
    ``_worker_loop``，还在 ``session_state`` 缺失处退出，管道不关闭。
    启动期间临时隐藏 ``__file__``，子进程只导入 worker 所在模块；prep data 在
    ``start()`` 内同步采集，返回后立即恢复。

    Args:
        process: 已构造、尚未启动的 ``mp.Process``。
    """
    main = sys.modules.get("__main__")
    if main is None or "__file__" not in main.__dict__:
        process.start()
        return
    script_path = main.__dict__.pop("__file__")
    try:
        process.start()
    finally:
        main.__dict__["__file__"] = script_path


class _SymbolicWorkerPool:
    """常驻判题进程：父进程加锁串行发送任务，超时后杀掉并重建。

    Streamlit 的多个会话可能在不同线程同时判题，用锁保证同一时刻只有
    一个任务占用管道。worker 启动时已完成 sympy 导入，判题超时只约束
    计算本身，不再把冷启动时间算进 ``timeout_s``。启动失败后进入短暂
    冷却，避免每次判题都重新等待启动超时。
    """

    def __init__(self) -> None:
        """初始化锁、进程与连接占位，首次预热时再启动 worker。"""
        self._lock = threading.Lock()
        self._process: mp.Process | None = None
        self._connection: Connection | None = None
        self._ready = False
        self._failed_until = 0.0

    @property
    def ready(self) -> bool:
        """worker 是否已通过握手；读取不加锁，避免被判题阻塞。"""
        return self._ready

    def _mark_failed(self) -> bool:
        """记录启动失败并进入冷却期；调用方必须持有 ``_lock``。"""
        self._failed_until = time.monotonic() + WORKER_FAILURE_COOLDOWN_S
        self._discard()
        return False

    def _warm_locked(self) -> bool:
        """确保 worker 已就绪；冷却期内直接返回 False。"""
        if self._ready:
            return True
        if time.monotonic() < self._failed_until:
            return False
        return self._spawn()

    def _spawn(self) -> bool:
        """启动 worker 并等待 ready 握手；失败时清理并返回 False。"""
        import multiprocessing as mp

        try:
            # 统一 spawn：POSIX fork 在多线程 Streamlit 中可能死锁
            context = mp.get_context("spawn")
            parent, child = context.Pipe(duplex=True)
        except Exception:
            self._failed_until = time.monotonic() + WORKER_FAILURE_COOLDOWN_S
            return False
        try:
            process = context.Process(
                target=_worker_loop, args=(child,), daemon=True
            )
        except Exception:
            parent.close()
            child.close()
            self._failed_until = time.monotonic() + WORKER_FAILURE_COOLDOWN_S
            return False
        try:
            _start_process(process)
        except Exception:
            parent.close()
            child.close()
            self._failed_until = time.monotonic() + WORKER_FAILURE_COOLDOWN_S
            return False
        child.close()
        self._process = process
        self._connection = parent
        try:
            if not parent.poll(WORKER_STARTUP_TIMEOUT_S):
                return self._mark_failed()
            status = parent.recv()
        except (EOFError, OSError):
            return self._mark_failed()
        if status != "ready":
            return self._mark_failed()
        self._ready = True
        self._failed_until = 0.0
        return True

    def _discard(self) -> None:
        """终止并清理当前 worker；调用方必须持有 ``_lock``。"""
        connection, process = self._connection, self._process
        self._connection = None
        self._process = None
        self._ready = False
        if connection is not None:
            connection.close()
        if process is not None:
            if process.is_alive():
                process.terminate()
            process.join(timeout=0.5)

    def warm(self) -> bool:
        """启动 worker 并等待就绪；已就绪或冷却期内立即返回。"""
        with self._lock:
            return self._warm_locked()

    def compute(
        self,
        left: str,
        right: str,
        variables: frozenset[str],
        timeout_s: float,
    ) -> SymbolicVerdict:
        """把一次判题任务交给常驻 worker，超时或管道异常返回 UNVERIFIED。

        管道断裂通常意味着 worker 意外退出；重建一次并重试，避免单次崩溃
        直接让学生看到“需人工核对”。超时不重试，否则病态表达式会等待两倍。
        """
        with self._lock:
            for attempt in range(2):
                if not self._warm_locked():
                    return SymbolicVerdict.UNVERIFIED
                connection = self._connection
                assert connection is not None
                try:
                    connection.send((left, right, variables))
                    if not connection.poll(timeout_s):
                        # 超时后 worker 可能仍被病态表达式占住，只能杀掉重建
                        self._discard()
                        return SymbolicVerdict.UNVERIFIED
                    value = connection.recv()
                except (BrokenPipeError, EOFError, OSError):
                    self._discard()
                    if attempt == 0:
                        continue
                    return SymbolicVerdict.UNVERIFIED
                try:
                    return SymbolicVerdict(value)
                except ValueError:
                    return SymbolicVerdict.UNVERIFIED
            return SymbolicVerdict.UNVERIFIED

    def close(self) -> None:
        """通知 worker 退出并回收进程；之后再次判题会重新启动。"""
        with self._lock:
            connection = self._connection
            if connection is not None:
                try:
                    connection.send(None)
                except (BrokenPipeError, OSError):
                    pass
            self._discard()
            # 手动关闭视为恢复入口，清掉失败冷却，方便测试与故障恢复
            self._failed_until = 0.0


_POOL = _SymbolicWorkerPool()
atexit.register(_POOL.close)


def close_symbolic_pool() -> None:
    """关闭常驻判题进程；供测试或进程退出前调用。"""
    _POOL.close()


def symbolic_worker_ready() -> bool:
    """返回常驻判题进程是否已就绪。"""
    return _POOL.ready


def symbolic_worker_alive() -> bool:
    """返回常驻判题进程当前是否存活；未启动或已退出时为 False。"""
    process = _POOL._process
    try:
        return bool(process is not None and process.is_alive())
    except Exception:
        return False


def warm_symbolic_worker() -> bool:
    """预启动常驻判题进程，返回是否已就绪。

    应用可在渲染表达式题或开始小测时调用，把 sympy 冷启动从首次作答
    提前到页面准备阶段。启动失败会进入短暂冷却，避免反复等待超时。
    """
    return _POOL.warm()


def are_equivalent(
    left: str,
    right: str,
    variables: set[str] | frozenset[str],
    timeout_s: float = DEFAULT_TIMEOUT_S,
) -> SymbolicVerdict:
    """判断两个表达式是否数学等价，无法确认时返回 UNVERIFIED。

    先对两侧做白名单检查，任一不通过即 REJECTED；随后查询 LRU 结论缓存，
    未命中时在常驻子进程中化简 ``left - right``，超时、解析失败或异常
    都返回 UNVERIFIED。EQUIVALENT / NOT_EQUIVALENT 会写入缓存，
    UNVERIFIED 可能来自超时，不缓存。

    Args:
        left: 学生作答的表达式。
        right: 标准答案或被接受答案。
        variables: 允许的自由变量集合，通常来自标准答案。
        timeout_s: 单次计算等待上限（秒），不含 worker 冷启动。传 ``None``
            就在当前进程计算，不设超时，只用于已知可控的离线场景。

    Returns:
        ``EQUIVALENT``、``NOT_EQUIVALENT``、``UNVERIFIED`` 或 ``REJECTED``。

    Note:
        返回值不是布尔值：UNVERIFIED 与 REJECTED 必须由上层标注“需人工核对”，
        不能当成答错。判题统一走 spawn，常驻 worker 的 sympy 导入只发生一次。
    """
    scope = frozenset(variables)
    for expression in (left, right):
        if validate_expression(expression, scope) is not None:
            return SymbolicVerdict.REJECTED

    key = _cache_key(left, right, scope)
    cached = _cache_get(key)
    if cached is not None:
        return cached

    if timeout_s is None:
        try:
            verdict = _compute_verdict(left, right, scope)
        except Exception:
            verdict = SymbolicVerdict.UNVERIFIED
    else:
        verdict = _POOL.compute(left, right, scope, timeout_s)
    _cache_put(key, verdict)
    return verdict
