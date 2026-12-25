"""后台服务单次执行入口：按已授权策略周期性执行自库维护。"""
from __future__ import annotations

import argparse
import sys
from datetime import datetime

from .audit import AuditLog
from .engine import run_actions
from .models import ActionId, RunSummary
from .settings import load_optimization_settings
from .strategy import current_utc, parse_timestamp, service_actions


def last_maintenance_at(audit: AuditLog) -> datetime | None:
    """从审计日志读取最近一次成功的自库维护时间。"""
    for record in reversed(audit.read_all()):
        if (
            record.get("action_id") == ActionId.DB_MAINTENANCE.value
            and record.get("phase") == "execute"
            and record.get("result") in {"success", "noop"}
        ):
            parsed = parse_timestamp(record.get("ts"))
            if parsed is not None:
                return parsed
    return None


def run_scheduled(
    *,
    now: datetime | None = None,
    audit: AuditLog | None = None,
) -> RunSummary:
    """后台服务一次调度：仅执行到期且已授权的自库维护。"""
    when = current_utc(now)
    settings = load_optimization_settings()
    audit = audit or AuditLog()
    if not settings.enabled:
        return RunSummary(
            run_id="",
            trigger="service",
            confirmed=True,
            started_at=when,
            duration_ms=0,
            results=(),
            previews=(),
            skipped_reason="优化器未启用",
        )
    actions, reason = service_actions(
        settings,
        now=when,
        last_maintenance_at=last_maintenance_at(audit),
    )
    if not actions:
        return RunSummary(
            run_id="",
            trigger="service",
            confirmed=True,
            started_at=when,
            duration_ms=0,
            results=(),
            previews=(),
            skipped_reason=reason,
        )
    return run_actions(
        trigger="service",
        actions=actions,
        confirmed=True,
        settings=settings,
        audit=audit,
        now=when,
        force=False,
    )


def _configure_utf8_stdio() -> None:
    """统一标准输出为 UTF-8，避免计划任务/重定向环境下打印中文失败。"""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8")
            except (ValueError, OSError):
                pass


def main(argv: list[str] | None = None) -> int:
    """后台服务命令行入口；单次执行后退出，由系统计划任务/定时器调度。"""
    _configure_utf8_stdio()
    parser = argparse.ArgumentParser(
        description="MathCoach 后台优化服务（单次执行模式）"
    )
    parser.add_argument(
        "--once", action="store_true", help="执行一次后退出（默认行为）"
    )
    parser.add_argument(
        "--scheduled",
        action="store_true",
        help="由系统计划任务/定时器触发（仅用于日志标识）",
    )
    parser.parse_args(argv)
    try:
        summary = run_scheduled()
    except Exception as exc:  # 服务进程异常不得向调度器输出未处理堆栈
        print(f"MathCoach 优化服务异常：{type(exc).__name__}", file=sys.stderr)
        return 1
    if summary.skipped_reason and not summary.results:
        print(f"跳过：{summary.skipped_reason}")
        return 0
    for result in summary.results:
        print(f"{result.action_id}: {result.status} - {result.detail}")
    return 0 if summary.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
