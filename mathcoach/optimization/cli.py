"""命令行入口：状态、预览、执行、回滚、审计与服务管理。"""
from __future__ import annotations

import argparse
import sys
from typing import Any

from . import platform_service
from .audit import AuditLog, export_csv, export_json
from .engine import run_actions
from .models import OptimizationSettings
from .preview import build_previews, format_preview_text
from .rollback import rollback_pending
from .settings import load_optimization_settings
from .strategy import authorized_actions, current_utc


def _configure_utf8_stdio() -> None:
    """统一标准输出为 UTF-8，避免非 UTF-8 控制台或重定向打印中文失败。"""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8")
            except (ValueError, OSError):
                pass


def _settings_line(settings: OptimizationSettings) -> str:
    """返回授权与策略的单行摘要。"""
    if not settings.enabled:
        return "优化器：未启用（首次询问：已完成）" if settings.first_prompt_done else (
            "优化器：未启用（首次询问：未完成）"
        )
    action_names = "、".join(action.value for action in authorized_actions(settings))
    return f"优化器：已启用；已授权动作：{action_names or '无（仅只读诊断）'}"


def _print_run(summary: Any) -> None:
    """打印一次运行的结果。"""
    for result in summary.results:
        print(f"- {result.action_id}: {result.status} - {result.detail}")
    if not summary.results and summary.skipped_reason:
        print(f"跳过：{summary.skipped_reason}")


def _cmd_status(_args: argparse.Namespace) -> int:
    """显示优化器、后台服务与审计状态。"""
    settings = load_optimization_settings()
    print(_settings_line(settings))
    print(f"策略：{settings.strategy.describe()}")
    status = platform_service.service_status()
    print(
        f"后台服务：{status.detail}"
        f"（后端：{status.backend}{'' if status.supported else '，不支持'}）"
    )
    audit = AuditLog()
    ok, _count, message = audit.verify_chain()
    print(f"审计日志：{len(audit.read_all())} 条；哈希链：{'通过' if ok else '异常'}（{message}）")
    return 0 if ok else 1


def _cmd_preview(_args: argparse.Namespace) -> int:
    """生成优化预览（不写任何文件）。"""
    settings = load_optimization_settings()
    previews = build_previews(settings, now=current_utc())
    print(format_preview_text(previews))
    if not settings.enabled or not settings.actions:
        print("\n当前没有已授权动作；请在应用设置页启用并授权，或通过首次启动询问完成授权。")
    return 0


def _parse_actions(raw: str | None) -> list[str] | None:
    """解析逗号分隔的动作列表。"""
    if not raw:
        return None
    return [item.strip() for item in raw.split(",") if item.strip()]


def _cmd_run(args: argparse.Namespace) -> int:
    """执行已授权优化动作；必须显式传入 --confirm。"""
    actions = _parse_actions(args.actions)
    if not args.confirm:
        print("未执行：需要 --confirm 明确确认后才会执行优化。")
        print("可先运行 preview 查看优化范围与预期效果。")
        return 2
    summary = run_actions(
        trigger="cli",
        actions=actions,
        confirmed=True,
        force=True,
    )
    _print_run(summary)
    if any(result.status == "failed" for result in summary.results):
        return 1
    if any(result.status == "unauthorized" for result in summary.results):
        return 3
    return 0


def _cmd_rollback(args: argparse.Namespace) -> int:
    """一键回滚优化器改过的应用内设置。"""
    if not args.confirm:
        print("未执行：需要 --confirm 明确确认后才会回滚。")
        return 2
    result = rollback_pending(audit=AuditLog(), trigger="cli")
    print(f"{result.status}：{result.detail}")
    if result.status == "failed":
        return 1
    return 0


def _cmd_audit(args: argparse.Namespace) -> int:
    """查看、校验或导出优化审计日志。"""
    audit = AuditLog()
    records = audit.read_all()
    recent = records[-args.limit :] if args.limit > 0 else records
    exit_code = 0
    if args.verify:
        ok, count, message = audit.verify_chain()
        print(f"哈希链校验：{'通过' if ok else '失败'}（{count} 条）：{message}")
        exit_code = 0 if ok else 1
    if args.format == "json":
        print(export_json(recent, current_utc()))
    elif args.format == "csv":
        print(export_csv(recent))
    else:
        if not recent:
            print("暂无审计记录")
        for record in recent:
            print(
                f"{record.get('ts', '')} | {record.get('trigger', '')} | "
                f"{record.get('action_id', '')} | {record.get('phase', '')} | "
                f"{record.get('result', '')} | {record.get('detail', '')}"
            )
    return exit_code


def _cmd_service(args: argparse.Namespace) -> int:
    """安装、移除或查询后台服务；修改必须显式 --confirm。"""
    action = args.service_action
    if action == "status":
        status = platform_service.service_status()
        print(f"后端：{status.backend}；支持：{'是' if status.supported else '否'}")
        print(f"状态：{status.detail}")
        print(f"已安装：{'是' if status.installed else '否'}")
        return 0
    if action == "install":
        interval = args.interval
        if interval is None:
            interval = load_optimization_settings().strategy.interval_minutes
        if not args.confirm:
            try:
                plan = platform_service.build_install_plan(interval)
            except platform_service.ServiceUnavailableError as exc:
                print(str(exc))
                return 2
            print(plan.summary())
            print("\n未执行：需要 --confirm 明确确认上述系统变更后才会安装。")
            return 2
        ok, text = platform_service.install_service(
            args.interval
            if args.interval is not None
            else load_optimization_settings().strategy.interval_minutes,
            confirmed=True,
            audit=AuditLog(),
            trigger="cli",
        )
        print(text)
        return 0 if ok else 1
    if action == "remove":
        if not args.confirm:
            try:
                plan = platform_service.build_remove_plan()
            except platform_service.ServiceUnavailableError as exc:
                print(str(exc))
                return 2
            print(plan.summary())
            print("\n未执行：需要 --confirm 明确确认后才会移除。")
            return 2
        ok, text = platform_service.remove_service(
            confirmed=True, audit=AuditLog(), trigger="cli"
        )
        print(text)
        return 0 if ok else 1
    print("未知的服务子命令", file=sys.stderr)
    return 2


def build_parser() -> argparse.ArgumentParser:
    """构建命令行解析器。"""
    parser = argparse.ArgumentParser(
        prog="python -m mathcoach.optimization",
        description="MathCoach 安全合规的持续优化后台工具",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    status = sub.add_parser("status", help="查看优化器与后台服务状态")
    status.set_defaults(func=_cmd_status)

    preview = sub.add_parser("preview", help="预览优化范围与预期效果（不写文件）")
    preview.set_defaults(func=_cmd_preview)

    run = sub.add_parser("run", help="执行已授权优化动作")
    run.add_argument(
        "--actions",
        help="逗号分隔的动作：db_maintenance,prewarm,self_heal,experience",
    )
    run.add_argument("--confirm", action="store_true", help="明确确认执行")
    run.set_defaults(func=_cmd_run)

    rollback = sub.add_parser("rollback", help="一键回滚优化器改过的应用内设置")
    rollback.add_argument("--confirm", action="store_true", help="明确确认回滚")
    rollback.set_defaults(func=_cmd_rollback)

    audit = sub.add_parser("audit", help="查看或校验优化审计日志")
    audit.add_argument("--limit", type=int, default=20, help="显示最近 N 条；0 为全部")
    audit.add_argument(
        "--format", choices=("text", "json", "csv"), default="text"
    )
    audit.add_argument("--verify", action="store_true", help="校验哈希链")
    audit.set_defaults(func=_cmd_audit)

    service = sub.add_parser("service", help="管理用户级后台服务")
    service_sub = service.add_subparsers(dest="service_action", required=True)
    svc_status = service_sub.add_parser("status", help="查询后台服务状态")
    svc_status.set_defaults(func=_cmd_service, confirm=False, interval=None)
    svc_install = service_sub.add_parser("install", help="安装后台服务")
    svc_install.add_argument("--interval", type=int, default=None, help="运行间隔（分钟）")
    svc_install.add_argument("--confirm", action="store_true", help="明确确认系统变更")
    svc_install.set_defaults(func=_cmd_service)
    svc_remove = service_sub.add_parser("remove", help="移除后台服务")
    svc_remove.add_argument("--confirm", action="store_true", help="明确确认系统变更")
    svc_remove.set_defaults(func=_cmd_service, interval=None)
    return parser


def main(argv: list[str] | None = None) -> int:
    """命令行入口。"""
    _configure_utf8_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)
    handler = getattr(args, "func", None)
    if handler is None:
        parser.print_help()
        return 2
    return int(handler(args))


if __name__ == "__main__":
    raise SystemExit(main())
