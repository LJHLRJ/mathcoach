"""运行优化的数据模型：动作规格、策略参数、权限设置与执行结果。"""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime
from enum import Enum
from typing import Any

SCHEMA_VERSION: int = 1
MEGABYTE: int = 1024 * 1024


class ActionId(str, Enum):
    """可配置的优化动作标识。"""

    DB_MAINTENANCE = "db_maintenance"
    PREWARM = "prewarm"
    SELF_HEAL = "self_heal"
    EXPERIENCE = "experience"


ACTION_ORDER: tuple[ActionId, ...] = (
    ActionId.DB_MAINTENANCE,
    ActionId.PREWARM,
    ActionId.SELF_HEAL,
    ActionId.EXPERIENCE,
)
ACTION_KEYS: frozenset[str] = frozenset(action.value for action in ACTION_ORDER)


@dataclass(frozen=True)
class ActionSpec:
    """一个优化动作的固定说明；用于执行前告知用户范围与预期效果。"""

    action_id: ActionId
    title: str
    scope: str
    expected_effect: str
    reversible: str
    mutates: str


ACTION_SPECS: dict[ActionId, ActionSpec] = {
    ActionId.DB_MAINTENANCE: ActionSpec(
        action_id=ActionId.DB_MAINTENANCE,
        title="自库维护（备份 + 压缩）",
        scope=(
            "仅 MathCoach 自有 SQLite：主库与 7 个旁路库；"
            "修改前备份到 MathCoach 数据目录的 optimization/backups/"
        ),
        expected_effect=(
            "检查完整性、截断 WAL 并按阈值回收空闲页；"
            "不删除任何学习数据行，不访问其他应用文件"
        ),
        reversible="数据保持不变；备份文件保留在 optimization/backups/，可人工恢复",
        mutates="database",
    ),
    ActionId.PREWARM: ActionSpec(
        action_id=ActionId.PREWARM,
        title="启动与判题预热",
        scope="预热本机表达式符号验证 worker，并记录首屏准备耗时；仅影响当前进程内存",
        expected_effect="首次表达式判题无需再冷启动 sympy，降低首次作答等待",
        reversible="仅内存状态，重启或关闭 worker 即消失",
        mutates="memory",
    ),
    ActionId.SELF_HEAL: ActionSpec(
        action_id=ActionId.SELF_HEAL,
        title="内存与进程自愈",
        scope=(
            "限制判题 LRU 缓存上限；worker 僵死时重置连接池；"
            "把无法解析的优化器设置修复为合法默认值"
        ),
        expected_effect="降低异常状态导致的卡顿或“需人工核对”，使运行状态回到安全基线",
        reversible="缓存与 worker 可重建；设置修复保留默认值并写入优化审计日志",
        mutates="memory",
    ),
    ActionId.EXPERIENCE: ActionSpec(
        action_id=ActionId.EXPERIENCE,
        title="可逆体验优化（轻量流畅档）",
        scope=(
            "关闭应用内动态背景、背景纹理与庆祝动效，并开启减少动效；"
            "不改学习数据、判分与 AI 配置"
        ),
        expected_effect="减少页面动画与合成开销，改善低配设备滚动与切换流畅度；下次界面加载生效",
        reversible="执行前记录原取值，可在设置页一键回滚",
        mutates="settings",
    ),
}


def parse_bool(value: object, default: bool = False) -> bool:
    """严格解析布尔值；无法识别时回落到默认值。"""
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        text = value.strip().lower()
        if text in {"true", "1", "yes", "on"}:
            return True
        if text in {"false", "0", "no", "off"}:
            return False
    return default


def _clamped_int(value: object, default: int, low: int, high: int) -> int:
    """把输入截断到 [low, high] 区间；非法输入回落默认值。"""
    try:
        number = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        number = default
    return max(low, min(high, number))


STRATEGY_BOUNDS: dict[str, tuple[int, int]] = {
    "interval_minutes": (15, 720),
    "maintenance_min_interval_hours": (1, 720),
    "wal_checkpoint_threshold_mb": (1, 1024),
    "vacuum_min_reclaim_mb": (0, 4096),
    "verdict_cache_max": (64, 4096),
}


@dataclass(frozen=True)
class StrategyParams:
    """可动态调整的优化策略参数；所有数值都会钳制到安全区间。"""

    interval_minutes: int = 60
    maintenance_min_interval_hours: int = 24
    wal_checkpoint_threshold_mb: int = 8
    vacuum_min_reclaim_mb: int = 4
    verdict_cache_max: int = 512
    warm_symbolic_on_startup: bool = True
    auto_heal: bool = True

    @classmethod
    def from_mapping(cls, values: Mapping[str, Any] | None) -> StrategyParams:
        """从设置映射恢复策略参数并钳制越界值。"""
        data = values or {}
        defaults = cls()
        bounds = STRATEGY_BOUNDS
        return cls(
            interval_minutes=_clamped_int(
                data.get("interval_minutes"),
                defaults.interval_minutes,
                *bounds["interval_minutes"],
            ),
            maintenance_min_interval_hours=_clamped_int(
                data.get("maintenance_min_interval_hours"),
                defaults.maintenance_min_interval_hours,
                *bounds["maintenance_min_interval_hours"],
            ),
            wal_checkpoint_threshold_mb=_clamped_int(
                data.get("wal_checkpoint_threshold_mb"),
                defaults.wal_checkpoint_threshold_mb,
                *bounds["wal_checkpoint_threshold_mb"],
            ),
            vacuum_min_reclaim_mb=_clamped_int(
                data.get("vacuum_min_reclaim_mb"),
                defaults.vacuum_min_reclaim_mb,
                *bounds["vacuum_min_reclaim_mb"],
            ),
            verdict_cache_max=_clamped_int(
                data.get("verdict_cache_max"),
                defaults.verdict_cache_max,
                *bounds["verdict_cache_max"],
            ),
            warm_symbolic_on_startup=parse_bool(
                data.get("warm_symbolic_on_startup"),
                defaults.warm_symbolic_on_startup,
            ),
            auto_heal=parse_bool(data.get("auto_heal"), defaults.auto_heal),
        )

    def to_mapping(self) -> dict[str, Any]:
        """序列化为可写入 settings 表的纯数据映射。"""
        return {
            "interval_minutes": self.interval_minutes,
            "maintenance_min_interval_hours": self.maintenance_min_interval_hours,
            "wal_checkpoint_threshold_mb": self.wal_checkpoint_threshold_mb,
            "vacuum_min_reclaim_mb": self.vacuum_min_reclaim_mb,
            "verdict_cache_max": self.verdict_cache_max,
            "warm_symbolic_on_startup": self.warm_symbolic_on_startup,
            "auto_heal": self.auto_heal,
        }

    def describe(self) -> str:
        """返回可直接展示的中文策略摘要。"""
        return (
            f"后台间隔 {self.interval_minutes} 分钟；"
            f"自库维护最小间隔 {self.maintenance_min_interval_hours} 小时；"
            f"WAL 阈值 {self.wal_checkpoint_threshold_mb} MB；"
            f"VACUUM 最小回收 {self.vacuum_min_reclaim_mb} MB；"
            f"判题缓存上限 {self.verdict_cache_max} 条；"
            f"启动预热{'开' if self.warm_symbolic_on_startup else '关'}；"
            f"自动自愈{'开' if self.auto_heal else '关'}"
        )


def normalize_action_ids(values: object) -> frozenset[ActionId]:
    """把动作列表解析为合法 ActionId 集合；未知项忽略。"""
    if isinstance(values, (str, ActionId)):
        items: Iterable[object] = (values,)
    elif isinstance(values, Iterable):
        items = values
    else:
        return frozenset()
    result: set[ActionId] = set()
    for item in items:
        if isinstance(item, ActionId):
            result.add(item)
            continue
        key = str(item).strip().lower()
        if key in ACTION_KEYS:
            result.add(ActionId(key))
    return frozenset(result)


@dataclass(frozen=True)
class OptimizationSettings:
    """优化器授权与策略设置。"""

    first_prompt_done: bool = False
    enabled: bool = False
    actions: frozenset[ActionId] = field(default_factory=frozenset)
    strategy: StrategyParams = field(default_factory=StrategyParams)

    def authorized(self, action_id: ActionId) -> bool:
        """用户是否明确授权该动作。"""
        return self.enabled and action_id in self.actions

    def to_mapping(self) -> dict[str, Any]:
        """序列化为设置映射。"""
        return {
            "first_prompt_done": self.first_prompt_done,
            "enabled": self.enabled,
            "actions": sorted(action.value for action in self.actions),
            "strategy": self.strategy.to_mapping(),
        }

    @classmethod
    def from_mapping(cls, values: Mapping[str, Any] | None) -> OptimizationSettings:
        """从设置映射恢复授权与策略。"""
        data = values or {}
        return cls(
            first_prompt_done=parse_bool(data.get("first_prompt_done"), False),
            enabled=parse_bool(data.get("enabled"), False),
            actions=normalize_action_ids(data.get("actions", ())),
            strategy=StrategyParams.from_mapping(data.get("strategy")),
        )


@dataclass(frozen=True)
class ActionPreview:
    """执行前展示给用户的范围、预期效果与当前估算。"""

    action_id: ActionId
    title: str
    scope: str
    expected_effect: str
    reversible: str
    estimated: str
    authorized: bool
    will_change: bool


@dataclass(frozen=True)
class ActionResult:
    """单个优化动作的执行结果。"""

    action_id: str
    status: str
    detail: str
    metrics: dict[str, Any] = field(default_factory=dict)
    error_type: str = ""
    duration_ms: int = 0

    def with_duration(self, duration_ms: int) -> ActionResult:
        """返回带耗时的新结果对象。"""
        return replace(self, duration_ms=max(0, int(duration_ms)))


@dataclass(frozen=True)
class RunSummary:
    """一次优化运行的汇总结果。"""

    run_id: str
    trigger: str
    confirmed: bool
    started_at: datetime
    duration_ms: int
    results: tuple[ActionResult, ...]
    previews: tuple[ActionPreview, ...]
    skipped_reason: str = ""

    @property
    def ok(self) -> bool:
        """所有结果均处于成功/无需操作时返回 True。"""
        return all(result.status in {"success", "noop"} for result in self.results)

    def result_for(self, action_id: str) -> ActionResult | None:
        """按动作 id 查找结果。"""
        for result in self.results:
            if result.action_id == action_id:
                return result
        return None
