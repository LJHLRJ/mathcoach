"""后台服务适配器、调度执行与命令行接口测试（注入假执行器，不改真实系统）。"""
from __future__ import annotations

import json
import os
import plistlib
import sqlite3
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from mathcoach.optimization import cli, platform_service, service
from mathcoach.optimization.audit import AuditLog
from mathcoach.optimization.models import ActionId, OptimizationSettings, StrategyParams
from mathcoach.optimization.settings import (
    load_service_state,
    read_raw_values,
    save_optimization_settings,
)


@dataclass
class FakeCompleted:
    """模拟 subprocess 返回。"""

    returncode: int = 0
    stdout: str = ""
    stderr: str = ""


class FakeRunner:
    """记录命令并返回预设退出码的假执行器。"""

    def __init__(self, returncodes: dict[str, int] | None = None) -> None:
        self.calls: list[list[str]] = []
        self.returncodes = returncodes or {}

    def __call__(self, argv: list[str]) -> FakeCompleted:
        self.calls.append(list(argv))
        return FakeCompleted(self.returncodes.get(argv[0], 0))


@pytest.fixture()
def temp_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """临时数据目录，避免读写真实用户数据。"""
    monkeypatch.setenv("MATHCOACH_DB", str(tmp_path / "mathcoach.sqlite3"))
    return tmp_path


def _enable(actions: set[ActionId], **strategy: object) -> None:
    """启用优化器并授权指定动作。"""
    settings = OptimizationSettings(
        first_prompt_done=True,
        enabled=True,
        actions=frozenset(actions),
        strategy=StrategyParams.from_mapping(strategy) if strategy else StrategyParams(),
    )
    assert save_optimization_settings(settings)


def test_optimizer_command_contains_service_flags():
    """默认服务命令携带优化服务入口与单次执行标记。"""
    command = platform_service.optimizer_command()
    assert "--optimize-service" in command
    assert "--once" in command and "--scheduled" in command
    assert Path(command[1]).name in {"launch_desktop.py", "platform_service.py"} or (
        "-m" in command
    )


def test_windows_plan_and_status():
    """Windows 使用当前用户级 schtasks，不创建系统服务或启动项。"""
    plan = platform_service.build_install_plan(
        60,
        platform_name="win32",
        home=Path("C:/Users/demo"),
        command=["python", "svc.py"],
    )
    assert plan.backend == "windows-task"
    assert plan.label == "MathCoachOptimization"
    assert plan.files == ()
    create = plan.commands[0].argv
    assert create[:4] == ("schtasks", "/Create", "/TN", "MathCoachOptimization")
    assert "60" in create and "/SC" in create
    assert "python svc.py" in create[create.index("/TR") + 1]
    assert any("不创建系统服务" in item for item in plan.changes)
    assert "schtasks" in plan.summary()

    remove = platform_service.build_remove_plan(
        platform_name="win32", command=["python", "svc.py"]
    )
    assert remove.commands[0].argv[:4] == (
        "schtasks",
        "/Delete",
        "/TN",
        "MathCoachOptimization",
    )

    installed = platform_service.service_status(
        platform_name="win32", runner=FakeRunner({"schtasks": 0})
    )
    assert installed.installed is True
    missing = platform_service.service_status(
        platform_name="win32", runner=FakeRunner({"schtasks": 1})
    )
    assert missing.installed is False


def test_macos_plan_apply_status_and_remove(tmp_path: Path):
    """macOS 写入用户 LaunchAgent，演练不落盘，卸载只移除优化器 plist。"""
    home = tmp_path / "home"
    command = ["/usr/bin/python3", "-m", "mathcoach.optimization.service", "--once"]
    plan = platform_service.build_install_plan(
        30, platform_name="darwin", home=home, command=command
    )
    assert plan.backend == "macos-launchagent"
    assert len(plan.files) == 1
    plist_path = plan.files[0].path
    assert plist_path == home / "Library" / "LaunchAgents" / (
        "com.mathcoach.optimizer.plist"
    )
    payload = plistlib.loads(plan.files[0].content.encode("utf-8"))
    assert payload["Label"] == "com.mathcoach.optimizer"
    assert payload["ProgramArguments"] == command
    assert payload["StartInterval"] == 1800
    assert payload["RunAtLoad"] is False
    assert any("launchctl" in item.argv[0] for item in plan.commands)

    dry_runner = FakeRunner()
    dry = platform_service.apply_plan(plan, runner=dry_runner, dry_run=True)
    assert dry.success and dry_runner.calls == []
    assert not plist_path.exists()

    runner = FakeRunner()
    applied = platform_service.apply_plan(plan, runner=runner)
    assert applied.success
    assert plist_path.exists()
    assert any("bootstrap" in call for call in runner.calls)
    assert platform_service.service_status(
        home=home, platform_name="darwin"
    ).installed is True

    sibling = plist_path.parent / "other-agent.plist"
    sibling.write_text("do not touch", encoding="utf-8")
    remove_plan = platform_service.build_remove_plan(
        home=home, platform_name="darwin", command=command
    )
    removed = platform_service.apply_plan(
        remove_plan, runner=FakeRunner({"launchctl": 1})
    )
    assert removed.success
    assert not plist_path.exists()
    assert sibling.exists()
    assert platform_service.service_status(
        home=home, platform_name="darwin"
    ).installed is False


def test_linux_plan_apply_and_files(tmp_path: Path):
    """Linux 写入 systemd --user 单元并启用 timer；卸载只删除自身单元。"""
    home = tmp_path / "home"
    command = ["/usr/bin/python3", "/srv/mathcoach/scripts/launch_desktop.py"]
    plan = platform_service.build_install_plan(
        60, platform_name="linux", home=home, command=command
    )
    assert plan.backend == "linux-systemd"
    paths = {item.path.name: item for item in plan.files}
    assert set(paths) == {
        "mathcoach-optimizer.service",
        "mathcoach-optimizer.timer",
    }
    service_content = paths["mathcoach-optimizer.service"].content
    timer_content = paths["mathcoach-optimizer.timer"].content
    assert "ExecStart=" in service_content
    assert "launch_desktop.py" in service_content
    assert "OnUnitActiveSec=60min" in timer_content
    assert "WantedBy=timers.target" in timer_content
    assert any(
        "--user" in item.argv and "enable" in item.argv for item in plan.commands
    )

    runner = FakeRunner()
    assert platform_service.apply_plan(plan, runner=runner).success
    unit_dir = home / ".config" / "systemd" / "user"
    assert (unit_dir / "mathcoach-optimizer.service").exists()
    assert (unit_dir / "mathcoach-optimizer.timer").exists()
    assert platform_service.service_status(
        home=home, platform_name="linux"
    ).installed is True

    remove_plan = platform_service.build_remove_plan(
        home=home, platform_name="linux", command=command
    )
    assert platform_service.apply_plan(
        remove_plan, runner=FakeRunner({"systemctl": 1})
    ).success
    assert not (unit_dir / "mathcoach-optimizer.service").exists()
    assert not (unit_dir / "mathcoach-optimizer.timer").exists()


def test_unsupported_platform_is_reported():
    """未知平台既不能安装服务，也明确返回不支持。"""
    with pytest.raises(platform_service.ServiceUnavailableError):
        platform_service.build_install_plan(60, platform_name="freebsd")
    status = platform_service.service_status(platform_name="freebsd")
    assert status.supported is False and status.installed is False


def test_install_and_remove_service_require_confirm_and_audit(
    temp_env: Path, tmp_path: Path
):
    """未经确认不安装；确认后写入状态与审计，移除后状态复位。"""
    home = tmp_path / "home"
    audit = AuditLog(tmp_path / "audit.jsonl")
    command = ["/usr/bin/python3", "-m", "mathcoach.optimization.service"]

    ok, message = platform_service.install_service(
        60,
        confirmed=False,
        audit=audit,
        platform_name="darwin",
        home=home,
        command=command,
        runner=FakeRunner(),
    )
    assert ok is False and "确认" in message
    assert audit.read_all() == []
    assert not (home / "Library" / "LaunchAgents").exists()

    runner = FakeRunner()
    ok, _ = platform_service.install_service(
        60,
        confirmed=True,
        audit=audit,
        trigger="cli",
        platform_name="darwin",
        home=home,
        command=command,
        runner=runner,
    )
    assert ok is True
    state = load_service_state()
    assert state["installed"] is True
    assert state["backend"] == "macos-launchagent"
    assert state["interval_minutes"] == 60
    assert audit.read_all()[-1]["action_id"] == "service_install"
    assert audit.read_all()[-1]["result"] == "success"

    ok, _ = platform_service.remove_service(
        confirmed=True,
        audit=audit,
        trigger="cli",
        platform_name="darwin",
        home=home,
        command=command,
        runner=runner,
    )
    assert ok is True
    assert load_service_state()["installed"] is False
    assert audit.read_all()[-1]["action_id"] == "service_remove"


def test_install_service_failure_is_logged(temp_env: Path, tmp_path: Path):
    """系统命令失败时不标记已安装，并写入失败审计。"""
    home = tmp_path / "home"
    audit = AuditLog(tmp_path / "audit.jsonl")
    ok, text = platform_service.install_service(
        30,
        confirmed=True,
        audit=audit,
        platform_name="darwin",
        home=home,
        command=["python", "-m", "svc"],
        runner=FakeRunner({"launchctl": 1}),
    )
    assert ok is False
    assert "命令返回 1" in text
    assert load_service_state()["installed"] is False
    assert audit.read_all()[-1]["result"] == "failed"


def _fragmented_db(path: Path) -> None:
    """创建带空闲页的主库。"""
    connection = sqlite3.connect(path)
    try:
        connection.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, body TEXT)")
        connection.executemany(
            "INSERT INTO t(body) VALUES (?)", [("y" * 1000,) for _ in range(100)]
        )
        connection.commit()
        connection.execute("DELETE FROM t WHERE id > 5")
        connection.commit()
    finally:
        connection.close()


def test_run_scheduled_due_policy_and_audit(temp_env: Path):
    """后台服务仅到期时执行自库维护，未到期不产生日志与备份。"""
    _fragmented_db(temp_env / "mathcoach.sqlite3")
    audit = AuditLog()
    start = datetime(2026, 12, 24, 1, 0, tzinfo=timezone.utc)

    _enable({ActionId.DB_MAINTENANCE}, maintenance_min_interval_hours=24)
    first = service.run_scheduled(now=start, audit=audit)
    assert [result.action_id for result in first.results] == ["db_maintenance"]
    assert first.results[0].status == "success"
    backups = temp_env / "optimization" / "backups"
    assert len(list(backups.iterdir())) == 1
    records_after_first = len(audit.read_all())
    assert records_after_first == 2

    second = service.run_scheduled(
        now=start + timedelta(hours=2), audit=audit
    )
    assert second.results == ()
    assert second.skipped_reason == "未到最小维护间隔"
    assert len(list(backups.iterdir())) == 1
    assert len(audit.read_all()) == records_after_first

    third = service.run_scheduled(
        now=start + timedelta(hours=25), audit=audit
    )
    assert [result.status for result in third.results] == ["success"]
    assert len(list(backups.iterdir())) == 2

    _enable(set())
    unauthorized = service.run_scheduled(
        now=start + timedelta(hours=50), audit=audit
    )
    assert unauthorized.results == ()
    assert unauthorized.skipped_reason == "未授权自库维护"

    save_optimization_settings(OptimizationSettings())
    disabled = service.run_scheduled(now=start, audit=audit)
    assert disabled.skipped_reason == "优化器未启用"


def test_service_main_and_launcher_entry(temp_env: Path, capsys):
    """服务入口与打包启动器入口在未启用时安全跳过并返回 0。"""
    assert service.main(["--once", "--scheduled"]) == 0
    assert "跳过：优化器未启用" in capsys.readouterr().out

    env = os.environ.copy()
    env["MATHCOACH_DB"] = str(temp_env / "mathcoach.sqlite3")
    env["PYTHONIOENCODING"] = "utf-8"
    launcher = Path(__file__).resolve().parents[1] / "scripts" / "launch_desktop.py"
    completed = subprocess.run(
        [sys.executable, str(launcher), "--optimize-service", "--once", "--scheduled"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        timeout=90,
        check=False,
    )
    assert completed.returncode == 0
    assert "跳过：优化器未启用" in completed.stdout


def test_cli_preview_run_audit_and_rollback(temp_env: Path, capsys):
    """CLI 预览不改动；未确认拒绝执行；确认后可回滚与校验审计。"""
    _enable({ActionId.EXPERIENCE})
    assert cli.main(["preview"]) == 0
    out = capsys.readouterr().out
    assert "可逆体验优化" in out
    assert not (temp_env / "optimization").exists()

    assert cli.main(["run", "--actions", "experience"]) == 2
    assert "需要 --confirm" in capsys.readouterr().out
    assert not (temp_env / "optimization" / "audit.jsonl").exists()

    assert cli.main(["run", "--actions", "experience", "--confirm"]) == 0
    out = capsys.readouterr().out
    assert "experience: success" in out
    values = read_raw_values()
    assert values["celebrations_enabled"] is False
    assert values["reduce_motion"] is True

    assert cli.main(["audit", "--verify"]) == 0
    out = capsys.readouterr().out
    assert "哈希链校验：通过" in out

    assert cli.main(["audit", "--format", "json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert len(payload["audit"]) == 2
    assert payload["audit"][0]["action_id"] == "experience"

    assert cli.main(["rollback", "--confirm"]) == 0
    assert "success" in capsys.readouterr().out
    values = read_raw_values()
    assert values["celebrations_enabled"] is True
    assert values["reduce_motion"] is False

    assert cli.main(["rollback", "--confirm"]) == 0
    assert "noop" in capsys.readouterr().out


def test_cli_unauthorized_exit_code(temp_env: Path, capsys):
    """未授权动作返回退出码 3。"""
    _enable(set())
    assert cli.main(["run", "--actions", "self_heal", "--confirm"]) == 3
    assert "unauthorized" in capsys.readouterr().out


def test_cli_service_requires_confirm(temp_env: Path, capsys):
    """服务安装/移除未确认时只展示计划，不执行系统变更。"""
    _enable({ActionId.DB_MAINTENANCE})
    assert cli.main(["service", "install"]) == 2
    out = capsys.readouterr().out
    assert "将进行的变更" in out
    assert "需要 --confirm" in out
    assert cli.main(["service", "remove"]) == 2
    out = capsys.readouterr().out
    assert "将进行的变更" in out

    assert cli.main(["status"]) == 0
    out = capsys.readouterr().out
    assert "优化器：已启用" in out
    assert "后台服务：" in out
