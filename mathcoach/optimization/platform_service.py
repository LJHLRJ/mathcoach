"""平台后台服务适配器：仅在用户明确确认后注册/移除用户级后台任务。

支持：
- Windows：当前用户级任务计划程序（schtasks），无需管理员权限；
- macOS：~/Library/LaunchAgents 下的用户 LaunchAgent；
- Linux：~/.config/systemd/user 下的用户 systemd timer。

所有平台均不写入系统级配置，不删除用户数据；卸载只移除优化器自己创建的任务/文件。
"""
from __future__ import annotations

import os
import plistlib
import shlex
import subprocess
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from . import settings as settings_store
from .audit import AuditLog
from .strategy import current_utc

WINDOWS_TASK_NAME: str = "MathCoachOptimization"
MACOS_LABEL: str = "com.mathcoach.optimizer"
LINUX_SERVICE_NAME: str = "mathcoach-optimizer.service"
LINUX_TIMER_NAME: str = "mathcoach-optimizer.timer"
MIN_INTERVAL_MINUTES: int = 15
MAX_INTERVAL_MINUTES: int = 720

Runner = Callable[..., Any]


class ServiceUnavailableError(RuntimeError):
    """当前平台不支持后台服务适配器。"""


@dataclass(frozen=True)
class ServiceCommand:
    """计划执行的一条系统命令；``ignore_failure`` 用于已加载/已卸载的幂等清理。"""

    argv: tuple[str, ...]
    ignore_failure: bool = False


@dataclass(frozen=True)
class ServiceFile:
    """计划写入或移除的优化器自有配置文件；``content`` 为 None 表示移除。"""

    path: Path
    content: str | None
    description: str


@dataclass(frozen=True)
class ServicePlan:
    """后台服务安装/移除计划；先展示给用户确认再执行。"""

    backend: str
    label: str
    action: str
    description: str
    changes: tuple[str, ...]
    commands: tuple[ServiceCommand, ...]
    files: tuple[ServiceFile, ...]
    interval_minutes: int

    def summary(self) -> str:
        """返回含精确变更与命令的纯文本清单。"""
        lines = [self.description, "", "将进行的变更："]
        lines.extend(f"- {item}" for item in self.changes)
        if self.files:
            lines.append("")
            lines.append("配置文件：")
            for item in self.files:
                verb = "写入" if item.content is not None else "移除"
                lines.append(f"- {verb} {item.path}（{item.description}）")
        if self.commands:
            lines.append("")
            lines.append("将执行的命令：")
            for command in self.commands:
                suffix = "（失败可忽略）" if command.ignore_failure else ""
                lines.append(f"- {shlex.join(list(command.argv))}{suffix}")
        return "\n".join(lines)


@dataclass(frozen=True)
class ServiceApplyResult:
    """后台服务计划实际执行结果。"""

    success: bool
    plan: ServicePlan
    messages: tuple[str, ...]


@dataclass(frozen=True)
class ServiceStatus:
    """后台服务当前安装状态。"""

    backend: str
    supported: bool
    installed: bool
    label: str
    detail: str


def detect_backend(platform_name: str | None = None) -> str:
    """按平台名称选择服务后端。"""
    name = (platform_name or sys.platform).lower()
    if name in {"win32", "windows", "cygwin", "msys"}:
        return "windows-task"
    if name in {"darwin", "macos"}:
        return "macos-launchagent"
    if name.startswith("linux"):
        return "linux-systemd"
    return "unsupported"


def optimizer_command(command: Sequence[str] | None = None) -> list[str]:
    """返回供后台服务调用的优化器单次执行命令。"""
    if command is not None:
        return list(command)
    base: list[str]
    if getattr(sys, "frozen", False):
        base = [sys.executable]
    else:
        repo_launcher = (
            Path(__file__).resolve().parents[2] / "scripts" / "launch_desktop.py"
        )
        if repo_launcher.exists():
            base = [sys.executable, str(repo_launcher)]
        else:
            base = [sys.executable, "-m", "mathcoach.optimization.service"]
    return [*base, "--optimize-service", "--once", "--scheduled"]


def _clamp_interval(value: int) -> int:
    """把后台运行间隔钳制到平台允许的安全区间。"""
    try:
        number = int(value)
    except (TypeError, ValueError):
        number = 60
    return max(MIN_INTERVAL_MINUTES, min(MAX_INTERVAL_MINUTES, number))


def _home(home: Path | str | None) -> Path:
    """返回用户主目录。"""
    return Path(home) if home is not None else Path.home()


def _macos_plist_content(
    command: Sequence[str], interval_minutes: int
) -> str:
    """生成 LaunchAgent plist 内容。"""
    payload = {
        "Label": MACOS_LABEL,
        "ProgramArguments": list(command),
        "StartInterval": interval_minutes * 60,
        "RunAtLoad": False,
        "ProcessType": "Background",
    }
    return plistlib.dumps(payload, fmt=plistlib.FMT_XML).decode("utf-8")


def _linux_service_content(command: Sequence[str]) -> str:
    """生成 systemd 用户服务单元。"""
    return (
        "[Unit]\n"
        "Description=MathCoach periodic local optimization\n"
        "\n"
        "[Service]\n"
        "Type=oneshot\n"
        f"ExecStart={shlex.join(list(command))}\n"
    )


def _linux_timer_content(interval_minutes: int) -> str:
    """生成 systemd 用户定时器单元。"""
    return (
        "[Unit]\n"
        "Description=MathCoach periodic local optimization timer\n"
        "\n"
        "[Timer]\n"
        "OnBootSec=2min\n"
        f"OnUnitActiveSec={interval_minutes}min\n"
        f"Unit={LINUX_SERVICE_NAME}\n"
        "\n"
        "[Install]\n"
        "WantedBy=timers.target\n"
    )


def build_install_plan(
    interval_minutes: int,
    *,
    home: Path | str | None = None,
    platform_name: str | None = None,
    command: Sequence[str] | None = None,
) -> ServicePlan:
    """构建安装计划（只生成变更清单，不执行）。"""
    backend = detect_backend(platform_name)
    if backend == "unsupported":
        raise ServiceUnavailableError(
            "当前平台不支持后台服务；仍可在 MathCoach 设置页手动执行优化"
        )
    interval = _clamp_interval(interval_minutes)
    cmd = list(command) if command is not None else optimizer_command()
    return _build_plan(
        backend,
        "install",
        interval,
        cmd,
        _home(home),
    )


def build_remove_plan(
    *,
    home: Path | str | None = None,
    platform_name: str | None = None,
    command: Sequence[str] | None = None,
) -> ServicePlan:
    """构建卸载计划（只移除优化器自己创建的任务/文件）。"""
    backend = detect_backend(platform_name)
    if backend == "unsupported":
        raise ServiceUnavailableError("当前平台没有可卸载的后台服务")
    cmd = list(command) if command is not None else optimizer_command()
    return _build_plan(backend, "remove", 0, cmd, _home(home))


def _build_plan(
    backend: str,
    action: str,
    interval: int,
    command: list[str],
    home: Path,
) -> ServicePlan:
    """按平台构造安装或卸载计划。"""
    if backend == "windows-task":
        if action == "install":
            tr = subprocess.list2cmdline(command)
            return ServicePlan(
                backend=backend,
                label=WINDOWS_TASK_NAME,
                action=action,
                description=(
                    f"安装 Windows 用户级后台优化任务（每 {interval} 分钟运行一次）"
                ),
                changes=(
                    f"在当前用户的 Windows 任务计划程序中创建任务 {WINDOWS_TASK_NAME}（无需管理员权限）",
                    f"运行命令：{tr}",
                    "不创建系统服务、不写入开机启动注册表项、不修改系统安全设置",
                ),
                commands=(
                    ServiceCommand(
                        (
                            "schtasks",
                            "/Create",
                            "/TN",
                            WINDOWS_TASK_NAME,
                            "/TR",
                            tr,
                            "/SC",
                            "MINUTE",
                            "/MO",
                            str(interval),
                            "/F",
                        )
                    ),
                ),
                files=(),
                interval_minutes=interval,
            )
        return ServicePlan(
            backend=backend,
            label=WINDOWS_TASK_NAME,
            action=action,
            description="移除 Windows 用户级后台优化任务",
            changes=(
                f"删除当前用户任务计划程序中的任务 {WINDOWS_TASK_NAME}",
                "不会删除学习数据、优化日志或备份",
            ),
            commands=(
                ServiceCommand(
                    (
                        "schtasks",
                        "/Delete",
                        "/TN",
                        WINDOWS_TASK_NAME,
                        "/F",
                    ),
                    ignore_failure=True,
                ),
            ),
            files=(),
            interval_minutes=0,
        )

    if backend == "macos-launchagent":
        plist_path = home / "Library" / "LaunchAgents" / f"{MACOS_LABEL}.plist"
        uid = os.getuid() if hasattr(os, "getuid") else 0
        domain = f"gui/{uid}"
        if action == "install":
            return ServicePlan(
                backend=backend,
                label=MACOS_LABEL,
                action=action,
                description=(
                    f"安装 macOS 用户级 LaunchAgent（每 {interval} 分钟运行一次）"
                ),
                changes=(
                    f"写入 ~/Library/LaunchAgents/{MACOS_LABEL}.plist",
                    "通过 launchctl bootstrap 加载到当前用户图形会话（无需管理员权限）",
                    "不写入系统级 LaunchDaemon，不修改系统安全设置",
                ),
                commands=(
                    ServiceCommand(
                        ("launchctl", "bootout", domain, str(plist_path)),
                        ignore_failure=True,
                    ),
                    ServiceCommand(
                        ("launchctl", "bootstrap", domain, str(plist_path))
                    ),
                ),
                files=(
                    ServiceFile(
                        plist_path,
                        _macos_plist_content(command, interval),
                        "LaunchAgent 配置文件",
                    ),
                ),
                interval_minutes=interval,
            )
        return ServicePlan(
            backend=backend,
            label=MACOS_LABEL,
            action=action,
            description="移除 macOS 用户级 LaunchAgent",
            changes=(
                f"卸载并删除优化器创建的 ~/Library/LaunchAgents/{MACOS_LABEL}.plist",
                "不会删除学习数据、优化日志或备份",
            ),
            commands=(
                ServiceCommand(
                    ("launchctl", "bootout", domain, str(plist_path)),
                    ignore_failure=True,
                ),
            ),
            files=(
                ServiceFile(
                    plist_path,
                    None,
                    "移除优化器创建的 LaunchAgent 配置文件",
                ),
            ),
            interval_minutes=0,
        )

    # linux-systemd
    unit_dir = home / ".config" / "systemd" / "user"
    service_path = unit_dir / LINUX_SERVICE_NAME
    timer_path = unit_dir / LINUX_TIMER_NAME
    if action == "install":
        return ServicePlan(
            backend=backend,
            label=LINUX_TIMER_NAME,
            action=action,
            description=(
                f"安装 Linux 用户级 systemd timer（每 {interval} 分钟运行一次）"
            ),
            changes=(
                f"写入 ~/.config/systemd/user/{LINUX_SERVICE_NAME} 与 {LINUX_TIMER_NAME}",
                "通过 systemctl --user 启用定时器（无需 root 权限）",
                "不写入系统级 /etc/systemd，不修改系统安全设置",
            ),
            commands=(
                ServiceCommand(("systemctl", "--user", "daemon-reload")),
                ServiceCommand(
                    (
                        "systemctl",
                        "--user",
                        "enable",
                        "--now",
                        LINUX_TIMER_NAME,
                    )
                ),
            ),
            files=(
                ServiceFile(
                    service_path,
                    _linux_service_content(command),
                    "systemd 用户服务单元",
                ),
                ServiceFile(
                    timer_path,
                    _linux_timer_content(interval),
                    "systemd 用户定时器单元",
                ),
            ),
            interval_minutes=interval,
        )
    return ServicePlan(
        backend=backend,
        label=LINUX_TIMER_NAME,
        action=action,
        description="移除 Linux 用户级 systemd timer",
        changes=(
            "停止并禁用 mathcoach-optimizer.timer",
            f"删除优化器创建的 ~/.config/systemd/user/{LINUX_SERVICE_NAME} 与 {LINUX_TIMER_NAME}",
            "不会删除学习数据、优化日志或备份",
        ),
        commands=(
            ServiceCommand(
                (
                    "systemctl",
                    "--user",
                    "disable",
                    "--now",
                    LINUX_TIMER_NAME,
                ),
                ignore_failure=True,
            ),
            ServiceCommand(
                ("systemctl", "--user", "daemon-reload"),
                ignore_failure=True,
            ),
        ),
        files=(
            ServiceFile(service_path, None, "移除 systemd 用户服务单元"),
            ServiceFile(timer_path, None, "移除 systemd 用户定时器单元"),
        ),
        interval_minutes=0,
    )


def _default_runner(
    argv: Sequence[str],
) -> subprocess.CompletedProcess[str]:
    """默认命令执行器；不经过 shell，避免参数注入。"""
    return subprocess.run(
        list(argv),
        capture_output=True,
        text=True,
        errors="replace",
        timeout=60,
        check=False,
    )


def apply_plan(
    plan: ServicePlan,
    *,
    runner: Runner | None = None,
    dry_run: bool = False,
) -> ServiceApplyResult:
    """执行服务计划；``runner`` 可注入用于测试。"""
    messages: list[str] = []
    run = runner or _default_runner
    if dry_run:
        messages.append(f"演练模式：{plan.description}")
        for item in plan.files:
            verb = "写入" if item.content is not None else "移除"
            messages.append(f"计划{verb}：{item.path.name}")
        for command in plan.commands:
            messages.append(f"计划执行：{shlex.join(list(command.argv))}")
        return ServiceApplyResult(success=True, plan=plan, messages=tuple(messages))

    for item in plan.files:
        try:
            if item.content is None:
                if item.path.exists():
                    item.path.unlink()
                    messages.append(f"已移除：{item.path.name}")
                else:
                    messages.append(f"文件不存在，跳过移除：{item.path.name}")
            else:
                item.path.parent.mkdir(parents=True, exist_ok=True)
                item.path.write_text(item.content, encoding="utf-8")
                messages.append(f"已写入：{item.path.name}")
        except OSError as exc:
            messages.append(f"文件操作失败（{item.path.name}）：{type(exc).__name__}")
            return ServiceApplyResult(success=False, plan=plan, messages=tuple(messages))

    for command in plan.commands:
        try:
            completed = run(list(command.argv))
            code = int(getattr(completed, "returncode", 1))
        except (OSError, subprocess.SubprocessError) as exc:
            messages.append(
                f"命令执行失败：{command.argv[0]}（{type(exc).__name__}）"
            )
            if command.ignore_failure:
                continue
            return ServiceApplyResult(success=False, plan=plan, messages=tuple(messages))
        if code != 0:
            detail = (
                getattr(completed, "stderr", "")
                or getattr(completed, "stdout", "")
                or ""
            ).strip()
            if len(detail) > 200:
                detail = detail[-200:]
            messages.append(
                f"命令返回 {code}：{command.argv[0]}"
                + (f"（{detail}）" if detail else "")
            )
            if command.ignore_failure:
                continue
            return ServiceApplyResult(success=False, plan=plan, messages=tuple(messages))
        messages.append(f"命令完成：{command.argv[0]}")
    return ServiceApplyResult(success=True, plan=plan, messages=tuple(messages))


def service_status(
    *,
    home: Path | str | None = None,
    platform_name: str | None = None,
    runner: Runner | None = None,
) -> ServiceStatus:
    """检查后台服务是否已安装；只读取状态，不修改系统。"""
    backend = detect_backend(platform_name)
    if backend == "unsupported":
        return ServiceStatus(
            backend=backend,
            supported=False,
            installed=False,
            label="",
            detail="当前平台不支持后台服务，可在设置页手动执行优化",
        )
    if backend == "windows-task":
        run = runner or _default_runner
        try:
            completed = run(
                ["schtasks", "/Query", "/TN", WINDOWS_TASK_NAME]
            )
            installed = int(getattr(completed, "returncode", 1)) == 0
        except (OSError, subprocess.SubprocessError):
            installed = False
        detail = (
            f"用户级计划任务 {WINDOWS_TASK_NAME}"
            if installed
            else f"未安装用户级计划任务 {WINDOWS_TASK_NAME}"
        )
        return ServiceStatus(
            backend=backend,
            supported=True,
            installed=installed,
            label=WINDOWS_TASK_NAME,
            detail=detail,
        )
    root = _home(home)
    if backend == "macos-launchagent":
        plist_path = root / "Library" / "LaunchAgents" / f"{MACOS_LABEL}.plist"
        installed = plist_path.exists()
        return ServiceStatus(
            backend=backend,
            supported=True,
            installed=installed,
            label=MACOS_LABEL,
            detail=(
                "LaunchAgent 配置存在"
                if installed
                else "未安装 LaunchAgent"
            ),
        )
    unit_dir = root / ".config" / "systemd" / "user"
    timer_path = unit_dir / LINUX_TIMER_NAME
    service_path = unit_dir / LINUX_SERVICE_NAME
    installed = timer_path.exists() and service_path.exists()
    return ServiceStatus(
        backend=backend,
        supported=True,
        installed=installed,
        label=LINUX_TIMER_NAME,
        detail="systemd 用户定时器已安装" if installed else "未安装 systemd 用户定时器",
    )


def install_service(
    interval_minutes: int,
    *,
    confirmed: bool,
    audit: AuditLog | None = None,
    trigger: str = "manual",
    home: Path | str | None = None,
    platform_name: str | None = None,
    command: Sequence[str] | None = None,
    runner: Runner | None = None,
    now: datetime | None = None,
) -> tuple[bool, str]:
    """安装后台服务；必须 ``confirmed=True`` 才会修改系统。

    Returns:
        (是否成功, 可直接展示的说明文本)。
    """
    if not confirmed:
        return False, "需要用户明确确认后才能安装后台服务"
    when = current_utc(now)
    log = audit or AuditLog()
    try:
        plan = build_install_plan(
            interval_minutes,
            home=home,
            platform_name=platform_name,
            command=command,
        )
    except ServiceUnavailableError as exc:
        return False, str(exc)
    result = apply_plan(plan, runner=runner)
    if result.success:
        settings_store.save_service_state(
            {
                "installed": True,
                "backend": plan.backend,
                "label": plan.label,
                "interval_minutes": plan.interval_minutes,
            }
        )
    text = "\n".join(result.messages)
    log.append(
        run_id=f"service-install-{when.timestamp():.0f}",
        trigger=trigger,
        action_id="service_install",
        phase="service_install",
        authorized=True,
        detail=f"{plan.description}：{text}"[:240],
        params={"interval_minutes": plan.interval_minutes, "backend": plan.backend},
        metrics={"success": result.success},
        result="success" if result.success else "failed",
        error_type="" if result.success else "ServiceInstallFailed",
        when=when,
    )
    return result.success, text or plan.description


def remove_service(
    *,
    confirmed: bool,
    audit: AuditLog | None = None,
    trigger: str = "manual",
    home: Path | str | None = None,
    platform_name: str | None = None,
    command: Sequence[str] | None = None,
    runner: Runner | None = None,
    now: datetime | None = None,
) -> tuple[bool, str]:
    """移除后台服务；只删除优化器自己创建的任务/配置文件。"""
    if not confirmed:
        return False, "需要用户明确确认后才能移除后台服务"
    when = current_utc(now)
    log = audit or AuditLog()
    try:
        plan = build_remove_plan(
            home=home, platform_name=platform_name, command=command
        )
    except ServiceUnavailableError as exc:
        return False, str(exc)
    result = apply_plan(plan, runner=runner)
    if result.success:
        settings_store.save_service_state(
            {
                "installed": False,
                "backend": plan.backend,
                "label": plan.label,
                "interval_minutes": 0,
            }
        )
    text = "\n".join(result.messages)
    log.append(
        run_id=f"service-remove-{when.timestamp():.0f}",
        trigger=trigger,
        action_id="service_remove",
        phase="service_remove",
        authorized=True,
        detail=f"{plan.description}：{text}"[:240],
        params={"backend": plan.backend},
        metrics={"success": result.success},
        result="success" if result.success else "failed",
        error_type="" if result.success else "ServiceRemoveFailed",
        when=when,
    )
    return result.success, text or plan.description
