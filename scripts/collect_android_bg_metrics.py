#!/usr/bin/env python3
"""采集 Android 设备信息、batterystats 与 jobscheduler 状态并生成记录文件。

用法：
    python scripts/collect_android_bg_metrics.py --label "新壳-开启"
    python scripts/collect_android_bg_metrics.py --serial <序列号> --label "旧壳基线"

脚本只通过 adb 读取诊断信息，不修改设备状态、不自动重置 batterystats、不杀进程。
默认输出到 ``artifacts/android-bg-metrics/<时间>_<序列号>/``，包含 ``record.md``
与原始采集文本；重复采集会创建新的目录，不会覆盖历史记录。
"""
from __future__ import annotations

import argparse
import datetime
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT: Path = Path(__file__).resolve().parents[1]
DEFAULT_OUT_DIR: Path = ROOT / "artifacts" / "android-bg-metrics"
DEFAULT_PACKAGE = "com.mathcoach.mobile"
DEFAULT_JOB_ID = 3101
DEFAULT_TIMEOUT = 60.0
PREFS_RELATIVE_PATH = "shared_prefs/mathcoach_shell.xml"


class CollectionError(Exception):
    """设备不可用或无法开始采集。"""


@dataclass(frozen=True)
class CommandResult:
    """一次命令执行结果。"""

    args: tuple[str, ...]
    ok: bool
    returncode: int
    stdout: str
    stderr: str


Runner = Callable[[Sequence[str], float], CommandResult]


def run_command(args: Sequence[str], timeout: float = DEFAULT_TIMEOUT) -> CommandResult:
    """执行命令并捕获输出；不经过 shell，不因非零退出抛出异常。"""
    command = [str(part) for part in args]
    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError:
        return CommandResult(
            tuple(command), False, 127, "", f"未找到可执行文件：{command[0]}"
        )
    except subprocess.TimeoutExpired:
        return CommandResult(
            tuple(command), False, 124, "", f"命令执行超时（{timeout:g}s）"
        )
    except OSError as exc:
        return CommandResult(tuple(command), False, 1, "", str(exc))
    return CommandResult(
        tuple(command),
        completed.returncode == 0,
        completed.returncode,
        completed.stdout,
        completed.stderr,
    )


def adb_command(adb: str, serial: str | None, *args: str) -> list[str]:
    """构造 adb 参数列表；有序列号时附加 ``-s``。"""
    command = [adb]
    if serial:
        command.extend(["-s", serial])
    command.extend(args)
    return command


def resolve_serial(
    adb: str,
    explicit: str | None,
    runner: Runner,
    timeout: float,
) -> str:
    """确认并返回唯一可用设备序列号。"""
    result = runner([adb, "devices", "-l"], timeout)
    if not result.ok:
        detail = (result.stderr or result.stdout).strip() or "未知错误"
        raise CollectionError(f"无法执行 adb devices：{detail}")
    devices: dict[str, str] = {}
    for line in result.stdout.splitlines():
        stripped = line.strip()
        if (
            not stripped
            or stripped.startswith(("List of devices", "*"))
        ):
            continue
        parts = stripped.split()
        if len(parts) >= 2:
            devices[parts[0]] = parts[1]

    if explicit:
        state = devices.get(explicit)
        if state is None:
            known = "、".join(sorted(devices)) or "无"
            raise CollectionError(
                f"未找到设备 {explicit}；当前检测到的设备：{known}"
            )
        if state != "device":
            raise CollectionError(
                f"设备 {explicit} 状态为 {state}，需要已授权且在线（device）"
            )
        return explicit

    ready = [serial for serial, state in devices.items() if state == "device"]
    if not ready:
        states = "、".join(
            f"{serial}={state}" for serial, state in sorted(devices.items())
        )
        hint = f"当前设备状态：{states}" if states else "请检查数据线/无线调试"
        raise CollectionError(f"没有可用的 Android 设备（{hint}）")
    if len(ready) > 1:
        raise CollectionError(
            "检测到多个在线设备，请用 --serial 指定：" + "、".join(ready)
        )
    return ready[0]


def parse_props(text: str) -> dict[str, str]:
    """解析 ``getprop`` 输出为属性映射。"""
    props: dict[str, str] = {}
    for line in text.splitlines():
        match = re.match(r"^\[([^\]]+)\]: \[(.*)\]\s*$", line.strip())
        if match:
            props[match.group(1)] = match.group(2)
    return props


def format_battery(text: str) -> list[tuple[str, str]]:
    """解析 ``dumpsys battery`` 输出并返回用于记录表的键值对。"""
    fields: dict[str, str] = {}
    for line in text.splitlines():
        if ":" not in line:
            continue
        key, _, value = line.partition(":")
        fields[key.strip().lower()] = value.strip()

    level = fields.get("level", "")
    scale = fields.get("scale", "100") or "100"
    powered = [
        label
        for key, label in (
            ("ac powered", "AC"),
            ("usb powered", "USB"),
            ("wireless powered", "无线"),
        )
        if fields.get(key, "").lower() == "true"
    ]
    status_map = {
        "1": "未知",
        "2": "充电中",
        "3": "放电中",
        "4": "未充电",
        "5": "已充满",
    }
    status = status_map.get(fields.get("status", ""), fields.get("status", ""))
    if powered:
        charging = f"充电中（{'/'.join(powered)}）"
    elif status:
        charging = status
    else:
        charging = "未读取"

    temperature = fields.get("temperature", "")
    if temperature.lstrip("-").isdigit():
        temperature_text = f"{int(temperature) / 10:.1f} °C"
    else:
        temperature_text = temperature or "未读取"
    voltage = fields.get("voltage", "")
    voltage_text = f"{voltage} mV" if voltage else "未读取"

    return [
        ("电量", f"{level}/{scale}" if level else "未读取"),
        ("充电状态", charging),
        ("温度", temperature_text),
        ("电压", voltage_text),
        ("电池健康状态码", fields.get("health", "未读取")),
        ("电池技术", fields.get("technology", "未读取")),
    ]


def parse_package_info(text: str) -> dict[str, str]:
    """从 ``dumpsys package <包名>`` 提取版本信息。"""
    info: dict[str, str] = {}
    patterns = {
        "versionName": r"versionName=(\S+)",
        "versionCode": r"versionCode=(\d+)",
        "minSdk": r"minSdk=(\d+)",
        "targetSdk": r"targetSdk=(\d+)",
    }
    for key, pattern in patterns.items():
        match = re.search(pattern, text)
        if match:
            info[key] = match.group(1)
    return info


def summarize_batterystats(
    text: str, package: str, limit: int = 20
) -> list[str]:
    """提取 batterystats 中总览行与含包名的关键行。"""
    summary: list[str] = []
    lines = text.splitlines()
    for line in lines:
        stripped = line.strip()
        lower = stripped.lower()
        if (
            stripped.startswith("Battery History")
            or lower.startswith(("time on battery", "estimated battery capacity"))
        ):
            if stripped and stripped not in summary:
                summary.append(stripped)
    package_lines = [line.strip() for line in lines if package in line]
    for line in package_lines[:limit]:
        if line and line not in summary:
            summary.append(line)
    return summary[: limit + 5]


def summarize_jobscheduler(
    text: str, package: str, job_id: int, limit: int = 30
) -> dict[str, Any]:
    """提取 JobScheduler 中与包名/任务 ID 相关的行并判断任务是否登记。"""
    lines: list[str] = []
    for raw in text.splitlines():
        if (
            package in raw
            or f"/{job_id}" in raw
            or "BackgroundRefreshJobService" in raw
        ):
            line = raw.rstrip()
            if line and line not in lines:
                lines.append(line)
    registered = bool(
        re.search(rf"(?:^|[^0-9])/{job_id}\b", text)
        or "BackgroundRefreshJobService" in text
    )
    return {
        "registered": registered,
        "matched": len(lines),
        "truncated": len(lines) > limit,
        "lines": lines[:limit],
    }


def summarize_logcat(text: str) -> dict[str, Any]:
    """统计后台健康检查日志成功/失败次数并保留最近记录。"""
    lines = [
        line.rstrip()
        for line in text.splitlines()
        if line.strip()
        and ("MathCoachBg" in line or "background health check" in line)
    ]
    ok_count = sum("background health check ok" in line for line in lines)
    failed_count = sum(
        "background health check failed" in line
        or "background health check skipped" in line
        for line in lines
    )
    return {
        "total": len(lines),
        "ok": ok_count,
        "failed": failed_count,
        "recent": lines[-10:],
    }


def parse_prefs_xml(text: str) -> dict[str, str]:
    """解析 SharedPreferences XML 为键值映射。"""
    if not text.strip():
        return {}
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        return {}
    values: dict[str, str] = {}
    for child in root:
        name = child.attrib.get("name")
        if not name:
            continue
        if "value" in child.attrib:
            values[name] = child.attrib.get("value", "")
        else:
            values[name] = (child.text or "").strip()
    return values


def redact_prefs_xml(text: str) -> str:
    """保存前脱敏服务器地址。"""
    return re.sub(
        r'(<string name="server_url">)[^<]*(</string>)',
        r"\1[已脱敏]\2",
        text,
    )


def format_epoch_millis(value: str) -> tuple[str, str] | None:
    """把毫秒时间戳格式化为本地时间与 UTC 时间。"""
    try:
        millis = int(value)
    except (TypeError, ValueError):
        return None
    try:
        moment = datetime.datetime.fromtimestamp(
            millis / 1000, tz=datetime.timezone.utc
        ).astimezone()
    except (OverflowError, OSError, ValueError):
        return None
    return (
        moment.strftime("%Y-%m-%d %H:%M:%S %z"),
        moment.astimezone(datetime.timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        ),
    )


def prefs_summary(values: dict[str, str]) -> list[tuple[str, str]]:
    """把 SharedPreferences 中的后台检查字段整理为记录表行。"""
    if not values:
        return [("读取状态", "未读取")]
    enabled_value = values.get("bg_refresh_enabled")
    if enabled_value == "true":
        enabled = "已开启"
    elif enabled_value is None:
        enabled = "未设置（默认关闭）"
    else:
        enabled = "已关闭"
    rows: list[tuple[str, str]] = [("后台检查开关", enabled)]

    formatted = format_epoch_millis(values.get("bg_refresh_last_at", ""))
    if formatted is None:
        rows.append(("上次后台检查", "尚未执行"))
    else:
        local_text, utc_text = formatted
        rows.append(("上次后台检查", f"{local_text}（UTC {utc_text}）"))
        ok = values.get("bg_refresh_last_ok") == "true"
        rows.append(("上次结果", "成功" if ok else "失败"))
        if ok:
            latency = values.get("bg_refresh_last_latency_ms", "0")
            rows.append(("上次延迟", f"{latency} ms"))
        else:
            reason = values.get("bg_refresh_last_error") or "未知错误"
            rows.append(("失败原因", reason))
    if "server_url" in values:
        rows.append(("服务器地址", "已配置（记录中已脱敏）"))
    return rows


def extract_matching_lines(
    text: str, needle: str, limit: int = 10
) -> list[str]:
    """提取包含指定文本的行（去重并限制数量）。"""
    result: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if needle in stripped and stripped not in result:
            result.append(stripped)
            if len(result) >= limit:
                break
    return result


def parse_meminfo_total(text: str) -> str:
    """提取 ``dumpsys meminfo`` 的 TOTAL 汇总行。"""
    for line in text.splitlines():
        if line.strip().startswith("TOTAL"):
            return " ".join(line.split())
    return ""


def _safe_component(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", value).strip("._-")
    return cleaned or "device"


def _unique_dir(path: Path) -> Path:
    if not path.exists():
        return path
    for index in range(2, 1000):
        candidate = path.with_name(f"{path.name}_{index}")
        if not candidate.exists():
            return candidate
    raise CollectionError(f"无法创建唯一输出目录：{path}")


def _write_raw(
    run_dir: Path, filename: str, result: CommandResult
) -> Path:
    body = result.stdout
    if result.stderr.strip():
        if body and not body.endswith("\n"):
            body += "\n"
        body += f"\n[stderr]\n{result.stderr.rstrip()}\n"
    if not result.ok:
        prefix = f"[命令失败 returncode={result.returncode}]\n"
        body = prefix + body
    if not body.strip():
        body = f"[无输出，returncode={result.returncode}]\n"
    elif not body.endswith("\n"):
        body += "\n"
    path = run_dir / filename
    path.write_text(body, encoding="utf-8")
    return path


def _md_table(headers: Sequence[str], rows: Sequence[Sequence[Any]]) -> list[str]:
    def cell(value: Any) -> str:
        text = str(value).replace("|", "\\|").replace("\n", " ").strip()
        return text or "-"

    lines = [
        "| " + " | ".join(headers) + " |",
        "|" + "|".join("---" for _ in headers) + "|",
    ]
    for row in rows:
        lines.append("| " + " | ".join(cell(item) for item in row) + " |")
    return lines


def _code_block(lines: Sequence[str]) -> list[str]:
    if not lines:
        return ["（无匹配内容）"]
    return ["```text", *lines, "```"]


def collect(
    *,
    adb: str = "adb",
    serial: str | None = None,
    label: str = "",
    notes: str = "",
    out_dir: Path | str = DEFAULT_OUT_DIR,
    package: str = DEFAULT_PACKAGE,
    job_id: int = DEFAULT_JOB_ID,
    timeout: float = DEFAULT_TIMEOUT,
    runner: Runner = run_command,
    now: datetime.datetime | None = None,
) -> Path:
    """采集设备诊断信息并写入记录文件，返回 record.md 路径。"""
    resolved_serial = resolve_serial(adb, serial, runner, timeout)
    stamp = now or datetime.datetime.now().astimezone()
    if stamp.tzinfo is None:
        stamp = stamp.astimezone()

    run_dir = _unique_dir(
        Path(out_dir)
        / f"{stamp.strftime('%Y%m%d-%H%M%S')}_{_safe_component(resolved_serial)}"
    )
    run_dir.mkdir(parents=True, exist_ok=True)

    def adb_run(*args: str) -> CommandResult:
        return runner(adb_command(adb, resolved_serial, *args), timeout)

    command_specs: list[tuple[str, tuple[str, ...]]] = [
        ("props", ("shell", "getprop")),
        ("battery", ("shell", "dumpsys", "battery")),
        (
            "batterystats",
            ("shell", "dumpsys", "batterystats", "--charged", package),
        ),
        ("jobscheduler", ("shell", "dumpsys", "jobscheduler")),
        ("package", ("shell", "dumpsys", "package", package)),
        ("pid", ("shell", "pidof", package)),
        ("meminfo", ("shell", "dumpsys", "meminfo", package)),
        ("cpuinfo", ("shell", "dumpsys", "cpuinfo")),
        ("logcat", ("shell", "logcat", "-d", "-s", "MathCoachBg")),
        ("prefs", ("shell", "run-as", package, "cat", PREFS_RELATIVE_PATH)),
    ]
    results: dict[str, CommandResult] = {}
    for key, args in command_specs:
        results[key] = adb_run(*args)

    raw_files: list[tuple[str, str]] = []
    raw_mapping = (
        ("props", "device_props.txt", "系统属性（getprop）"),
        ("battery", "battery.txt", "电池状态（dumpsys battery）"),
        (
            "batterystats",
            "batterystats.txt",
            f"耗电统计（dumpsys batterystats --charged {package}）",
        ),
        (
            "jobscheduler",
            "jobscheduler.txt",
            "后台任务调度（dumpsys jobscheduler）",
        ),
        ("package", "package.txt", f"应用包信息（dumpsys package {package}）"),
        ("meminfo", "meminfo.txt", "内存信息（dumpsys meminfo）"),
        ("cpuinfo", "cpuinfo.txt", "CPU 信息（dumpsys cpuinfo）"),
        ("logcat", "logcat_mathcoachbg.txt", "后台任务日志（logcat -s MathCoachBg）"),
    )
    for key, filename, description in raw_mapping:
        _write_raw(run_dir, filename, results[key])
        raw_files.append((filename, description))

    prefs_result = results["prefs"]
    prefs_values: dict[str, str] = {}
    prefs_note = ""
    if prefs_result.ok and prefs_result.stdout.strip():
        redacted_prefs = redact_prefs_xml(prefs_result.stdout)
        (run_dir / "prefs.xml").write_text(redacted_prefs, encoding="utf-8")
        raw_files.append(("prefs.xml", "SharedPreferences（服务器地址已脱敏）"))
        prefs_values = parse_prefs_xml(redacted_prefs)
    else:
        prefs_note = (
            "无法读取 SharedPreferences（release 包或未开启调试时属正常），"
            "请以后台日志与 JobScheduler 信息为准。"
        )

    props = parse_props(results["props"].stdout)
    battery_rows = format_battery(results["battery"].stdout)
    package_info = parse_package_info(results["package"].stdout)
    jobs = summarize_jobscheduler(results["jobscheduler"].stdout, package, job_id)
    log_summary = summarize_logcat(results["logcat"].stdout)
    battery_summary = summarize_batterystats(
        results["batterystats"].stdout, package
    )
    meminfo_total = parse_meminfo_total(results["meminfo"].stdout)
    cpu_lines = extract_matching_lines(results["cpuinfo"].stdout, package)
    pid_lines = [
        line.strip()
        for line in results["pid"].stdout.splitlines()
        if line.strip()
    ]
    pid_text = pid_lines[0] if pid_lines else "未运行或无法读取"

    local_time = stamp.strftime("%Y-%m-%d %H:%M:%S %z")
    utc_time = stamp.astimezone(datetime.timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )

    report: list[str] = [
        "# Android 后台运行测试记录",
        "",
        *_md_table(
            ["项目", "内容"],
            [
                ("采集时间", f"{local_time}（UTC {utc_time}）"),
                ("测试标签", label or "未填写"),
                ("备注", notes or "未填写"),
                ("设备序列号", resolved_serial),
                ("应用包名", package),
                ("后台任务 ID", job_id),
            ],
        ),
        "",
        "## 1. 设备与系统",
        "",
        *_md_table(
            ["项目", "值"],
            [
                ("厂商", props.get("ro.product.manufacturer", "未读取")),
                ("品牌", props.get("ro.product.brand", "未读取")),
                ("型号", props.get("ro.product.model", "未读取")),
                ("设备代号", props.get("ro.product.device", "未读取")),
                ("Android 版本", props.get("ro.build.version.release", "未读取")),
                ("SDK", props.get("ro.build.version.sdk", "未读取")),
                ("CPU ABI", props.get("ro.product.cpu.abi", "未读取")),
                ("构建号", props.get("ro.build.display.id", "未读取")),
                (
                    "安全补丁",
                    props.get("ro.build.version.security_patch", "未读取"),
                ),
                ("系统指纹", props.get("ro.build.fingerprint", "未读取")),
            ],
        ),
        "",
        "## 2. 电池状态（采集时）",
        "",
        *_md_table(["项目", "值"], battery_rows),
        "",
        "## 3. 应用与后台检查状态",
        "",
        "### 3.1 应用版本与进程",
        "",
        *_md_table(
            ["项目", "值"],
            [
                ("versionName", package_info.get("versionName", "未读取")),
                ("versionCode", package_info.get("versionCode", "未读取")),
                ("minSdk / targetSdk", f"{package_info.get('minSdk', '-')} / {package_info.get('targetSdk', '-')}"),
                ("PID", pid_text),
            ],
        ),
        "",
        "### 3.2 SharedPreferences（后台检查本地状态）",
        "",
        *_md_table(["项目", "值"], prefs_summary(prefs_values)),
        "",
    ]
    if prefs_note:
        report.extend([f"> {prefs_note}", ""])

    report.extend(
        [
            "### 3.3 后台任务日志（logcat -s MathCoachBg）",
            "",
            *_md_table(
                ["指标", "值"],
                [
                    ("匹配日志行数", log_summary["total"]),
                    ("成功检查次数（日志统计）", log_summary["ok"]),
                    ("失败/跳过次数（日志统计）", log_summary["failed"]),
                ],
            ),
            "",
            *_code_block(log_summary["recent"]),
            "",
            "### 3.4 JobScheduler",
            "",
            *_md_table(
                ["项目", "值"],
                [
                    ("任务是否已登记", "是" if jobs["registered"] else "否"),
                    ("匹配行数", jobs["matched"]),
                    (
                        "摘录",
                        "仅显示前 30 行" if jobs["truncated"] else "全部",
                    ),
                ],
            ),
            "",
            *_code_block(jobs["lines"]),
            "",
            "## 4. 资源占用摘要",
            "",
            *_md_table(
                ["项目", "值"],
                [
                    ("meminfo TOTAL", meminfo_total or "未读取"),
                    ("cpuinfo 匹配行数", len(cpu_lines)),
                ],
            ),
            "",
            *_code_block(cpu_lines),
            "",
            "## 5. batterystats 摘要",
            "",
            f"- 原始文件：`batterystats.txt`（{len(results['batterystats'].stdout.splitlines())} 行，"
            f"{len(results['batterystats'].stdout.encode('utf-8'))} 字节）",
            "",
            *_code_block(battery_summary),
            "",
            "## 6. 人工补充（测试条件）",
            "",
            "- 测试组（旧壳基线 / 新壳-关闭 / 新壳-开启）：",
            "- 是否手动加入厂商白名单：",
            "- 省电模式 / 低电量模式：",
            "- 网络与屏幕条件：",
            "- 48 小时恢复检查结果：",
            "",
            "## 7. 原始采集文件",
            "",
            *_md_table(
                ["文件", "说明", "大小（字节）"],
                [
                    (
                        filename,
                        description,
                        (run_dir / filename).stat().st_size,
                    )
                    for filename, description in raw_files
                ],
            ),
            "",
            "## 8. 采集命令状态",
            "",
            *_md_table(
                ["采集项", "命令", "状态"],
                [
                    (
                        key,
                        " ".join(result.args),
                        f"成功（returncode={result.returncode}）"
                        if result.ok
                        else f"失败（returncode={result.returncode}）",
                    )
                    for key, result in results.items()
                ],
            ),
            "",
            "---",
            "由 `scripts/collect_android_bg_metrics.py` 自动生成；只读采集，未修改设备状态。",
            "",
        ]
    )
    record_path = run_dir / "record.md"
    record_path.write_text("\n".join(report), encoding="utf-8")
    return record_path


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="采集 Android 设备信息、batterystats 与 jobscheduler 状态并生成记录文件。"
    )
    parser.add_argument(
        "--adb",
        default="adb",
        help="adb 可执行文件路径（默认：adb）",
    )
    parser.add_argument(
        "--serial",
        default=None,
        help="设备序列号；仅连接一台设备时可省略",
    )
    parser.add_argument(
        "--label",
        default="",
        help="测试标签，例如：旧壳基线 / 新壳-关闭 / 新壳-开启",
    )
    parser.add_argument(
        "--notes",
        default="",
        help="备注（测试条件等）",
    )
    parser.add_argument(
        "--out-dir",
        default=str(DEFAULT_OUT_DIR),
        help=f"输出根目录（默认：{DEFAULT_OUT_DIR}）",
    )
    parser.add_argument(
        "--package",
        default=DEFAULT_PACKAGE,
        help=f"应用包名（默认：{DEFAULT_PACKAGE}）",
    )
    parser.add_argument(
        "--job-id",
        type=int,
        default=DEFAULT_JOB_ID,
        help=f"后台任务 ID（默认：{DEFAULT_JOB_ID}）",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_TIMEOUT,
        help=f"单条 adb 命令超时秒数（默认：{DEFAULT_TIMEOUT:g}）",
    )
    return parser


def _configure_utf8_stdio() -> None:
    """统一标准输出为 UTF-8，避免非 UTF-8 控制台或重定向打印中文失败。"""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8")
            except (ValueError, OSError):
                pass


def main(
    argv: Sequence[str] | None = None,
    runner: Runner = run_command,
) -> int:
    _configure_utf8_stdio()
    args = build_parser().parse_args(argv)
    try:
        record_path = collect(
            adb=args.adb,
            serial=args.serial,
            label=args.label,
            notes=args.notes,
            out_dir=Path(args.out_dir),
            package=args.package,
            job_id=args.job_id,
            timeout=args.timeout,
            runner=runner,
        )
    except CollectionError as exc:
        print(f"采集失败：{exc}", file=sys.stderr)
        return 2
    print(f"已生成记录：{record_path}")
    print(f"原始文件目录：{record_path.parent}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
