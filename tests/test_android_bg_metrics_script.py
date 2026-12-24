"""Android 后台测试采集脚本的解析、记录生成与错误处理测试。"""
from __future__ import annotations

import datetime
import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "collect_android_bg_metrics.py"


def _load_script():
    spec = importlib.util.spec_from_file_location(
        "collect_android_bg_metrics", SCRIPT
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


metrics = _load_script()
PACKAGE = metrics.DEFAULT_PACKAGE
DEVICES_ONE = (
    "List of devices attached\n"
    "ABC123\tdevice product:panther model:Pixel_7 device:panther\n"
)
PROPS = """[ro.product.manufacturer]: [Google]
[ro.product.brand]: [google]
[ro.product.model]: [Pixel 7]
[ro.product.device]: [panther]
[ro.build.version.release]: [14]
[ro.build.version.sdk]: [34]
[ro.product.cpu.abi]: [arm64-v8a]
[ro.build.display.id]: [AP2A.240905.003]
[ro.build.fingerprint]: [google/panther/panther:14/AP2A/1:user/release-keys]
[ro.build.version.security_patch]: [2024-09-05]
"""
BATTERY = """Current Battery Service state:
  AC powered: false
  USB powered: false
  Wireless powered: false
  status: 3
  health: 2
  present: true
  level: 76
  scale: 100
  voltage: 4000
  temperature: 290
  technology: Li-ion
"""
BATTERYSTATS = """Battery History (12% used, 450 mAh used, 5000 mAh capacity)
Time on battery: 1d 2h 3m 4s 567ms
Estimated battery capacity: 5000 mAh
  +com.mathcoach.mobile (): 12.3 mAh
  com.mathcoach.mobile Wake lock: 0ms
"""
JOBSCHEDULER = """Registered jobs:
  JOB #u0a123/3101: com.mathcoach.mobile/.BackgroundRefreshJobService
    uid=10123 package=com.mathcoach.mobile
    interval=+1h0m0s
    flex=+0s
"""
PACKAGE_INFO = """Packages:
  Package [com.mathcoach.mobile] (abc):
    versionCode=1 minSdk=26 targetSdk=35
    versionName=0.1.0
"""
MEMINFO = """Applications Memory Usage (in Kilobytes):
        TOTAL   123456   23456   30000   4000   5000   6000   7000   8000
"""
CPUINFO = """Load: 1.0 / 1.0 / 1.0
 2.3% 12345/com.mathcoach.mobile: 1.1% user + 0.5% kernel
 99% TOTAL: 50% user + 40% kernel
"""
LOGCAT = """12-24 21:00:00.000 I/MathCoachBg(12345): background health check ok latency_ms=12
12-24 22:00:00.000 W/MathCoachBg(12345): background health check failed error=SocketTimeoutException
12-24 23:00:00.000 I/MathCoachBg(12345): background health check ok latency_ms=10
"""
PREFS = """<?xml version='1.0' encoding='utf-8' standalone='yes' ?>
<map>
    <boolean name="bg_refresh_enabled" value="true" />
    <long name="bg_refresh_last_at" value="1766000000000" />
    <boolean name="bg_refresh_last_ok" value="true" />
    <long name="bg_refresh_last_latency_ms" value="18" />
    <string name="server_url">https://192.168.1.10:8443</string>
</map>
"""


def _responses() -> dict[tuple[str, ...], str]:
    return {
        ("shell", "getprop"): PROPS,
        ("shell", "dumpsys", "battery"): BATTERY,
        ("shell", "dumpsys", "batterystats", "--charged", PACKAGE): BATTERYSTATS,
        ("shell", "dumpsys", "jobscheduler"): JOBSCHEDULER,
        ("shell", "dumpsys", "package", PACKAGE): PACKAGE_INFO,
        ("shell", "pidof", PACKAGE): "12345\n",
        ("shell", "dumpsys", "meminfo", PACKAGE): MEMINFO,
        ("shell", "dumpsys", "cpuinfo"): CPUINFO,
        ("shell", "logcat", "-d", "-s", "MathCoachBg"): LOGCAT,
        (
            "shell",
            "run-as",
            PACKAGE,
            "cat",
            metrics.PREFS_RELATIVE_PATH,
        ): PREFS,
    }


class FakeAdb:
    def __init__(
        self,
        *,
        devices: str = DEVICES_ONE,
        responses: dict[tuple[str, ...], str] | None = None,
        prefs_ok: bool = True,
    ) -> None:
        self.devices = devices
        self.responses = dict(responses or _responses())
        self.prefs_ok = prefs_ok
        self.calls: list[list[str]] = []

    def __call__(self, args, timeout):
        args = tuple(args)
        self.calls.append(list(args))
        if args[:2] == ("adb", "devices"):
            return metrics.CommandResult(args, True, 0, self.devices, "")
        assert args[:3] == ("adb", "-s", "ABC123")
        key = args[3:]
        if key[:2] == ("shell", "run-as") and not self.prefs_ok:
            return metrics.CommandResult(
                args, False, 1, "", "run-as: package not debuggable"
            )
        if key in self.responses:
            return metrics.CommandResult(args, True, 0, self.responses[key], "")
        return metrics.CommandResult(args, False, 1, "", f"unexpected: {key}")


def test_collect_builds_markdown_record_and_raw_files(tmp_path):
    runner = FakeAdb()
    now = datetime.datetime(
        2026,
        12,
        24,
        21,
        0,
        0,
        tzinfo=datetime.timezone(datetime.timedelta(hours=8)),
    )
    record_path = metrics.collect(
        out_dir=tmp_path,
        label="新壳-开启",
        notes="Wi-Fi 5G，屏幕 20%",
        runner=runner,
        now=now,
    )

    assert record_path == (
        tmp_path / "20261224-210000_ABC123" / "record.md"
    )
    run_dir = record_path.parent
    for filename in (
        "device_props.txt",
        "battery.txt",
        "batterystats.txt",
        "jobscheduler.txt",
        "package.txt",
        "meminfo.txt",
        "cpuinfo.txt",
        "logcat_mathcoachbg.txt",
        "prefs.xml",
    ):
        assert (run_dir / filename).is_file(), filename

    report = record_path.read_text(encoding="utf-8")
    assert "# Android 后台运行测试记录" in report
    assert "新壳-开启" in report
    assert "Wi-Fi 5G，屏幕 20%" in report
    assert "Pixel 7" in report
    assert "arm64-v8a" in report
    assert "76/100" in report
    assert "放电中" in report
    assert "29.0 °C" in report
    assert "4000 mV" in report
    assert "0.1.0" in report
    assert "26 / 35" in report
    assert "12345" in report
    assert "已开启" in report
    assert "成功" in report
    assert "18 ms" in report
    assert "已配置（记录中已脱敏）" in report
    assert "192.168.1.10" not in report
    assert "任务是否已登记 | 是" in report
    assert "JOB #u0a123/3101" in report
    assert "BackgroundRefreshJobService" in report
    assert "成功检查次数（日志统计） | 2" in report
    assert "失败/跳过次数（日志统计） | 1" in report
    assert "Battery History" in report
    assert "+com.mathcoach.mobile" in report
    assert "123456" in report
    assert "prefs.xml" in report

    prefs_raw = (run_dir / "prefs.xml").read_text(encoding="utf-8")
    assert "[已脱敏]" in prefs_raw
    assert "192.168.1.10" not in prefs_raw


def test_collect_handles_unreadable_prefs_and_failed_commands(tmp_path):
    runner = FakeAdb(prefs_ok=False)
    record_path = metrics.collect(
        out_dir=tmp_path,
        serial="ABC123",
        runner=runner,
        now=datetime.datetime(2026, 12, 24, 21, 0, 0),
    )
    run_dir = record_path.parent
    assert record_path.is_file()
    assert not (run_dir / "prefs.xml").exists()
    report = record_path.read_text(encoding="utf-8")
    assert "无法读取 SharedPreferences" in report
    assert "失败（returncode=1）" in report


def test_collect_supports_serial_selection_and_multiple_device_error(tmp_path):
    runner = FakeAdb()
    record_path = metrics.collect(
        out_dir=tmp_path, serial="ABC123", runner=runner
    )
    assert record_path.is_file()
    assert any(call[:3] == ["adb", "-s", "ABC123"] for call in runner.calls)

    multi = (
        "List of devices attached\n"
        "ABC123\tdevice product:a model:A\n"
        "XYZ789\tdevice product:b model:B\n"
    )
    with pytest.raises(metrics.CollectionError, match="--serial"):
        metrics.collect(out_dir=tmp_path, runner=FakeAdb(devices=multi))

    offline = "List of devices attached\nABC123\tunauthorized\n"
    with pytest.raises(metrics.CollectionError, match="unauthorized"):
        metrics.collect(
            out_dir=tmp_path,
            serial="ABC123",
            runner=FakeAdb(devices=offline),
        )


def test_main_reports_no_device_and_prints_record_path(tmp_path, capsys):
    no_devices = FakeAdb(devices="List of devices attached\n")
    code = metrics.main(
        ["--out-dir", str(tmp_path)], runner=no_devices
    )
    assert code == 2
    captured = capsys.readouterr()
    assert "没有可用的 Android 设备" in captured.err

    ok = metrics.main(
        [
            "--out-dir",
            str(tmp_path),
            "--label",
            "新壳-关闭",
        ],
        runner=FakeAdb(),
    )
    assert ok == 0
    captured = capsys.readouterr()
    assert "已生成记录：" in captured.out
    assert "record.md" in captured.out


def test_parse_helpers_cover_edge_cases():
    assert metrics.parse_props("[a]: [b]\ninvalid") == {"a": "b"}
    rows = dict(
        metrics.format_battery(
            "  level: 50\n  scale: 100\n  AC powered: true\n"
            "  temperature: 315\n  voltage: 3900\n"
        )
    )
    assert rows["电量"] == "50/100"
    assert rows["充电状态"] == "充电中（AC）"
    assert rows["温度"] == "31.5 °C"
    assert rows["电压"] == "3900 mV"

    assert metrics.format_epoch_millis("bad") is None
    assert metrics.parse_prefs_xml("<not-xml") == {}
    assert metrics.parse_package_info("") == {}
    assert metrics.parse_meminfo_total("no total") == ""
    assert metrics.summarize_batterystats("", PACKAGE) == []

    no_job = metrics.summarize_jobscheduler("JOB #u0a1/1: other", PACKAGE, 3101)
    assert no_job["registered"] is False
    assert no_job["lines"] == []

    summary = metrics.prefs_summary(
        {
            "bg_refresh_enabled": "false",
            "bg_refresh_last_at": "0",
            "bg_refresh_last_ok": "false",
            "bg_refresh_last_error": "SocketTimeoutException",
        }
    )
    rows = dict(summary)
    assert rows["后台检查开关"] == "已关闭"
    assert rows["上次结果"] == "失败"
    assert rows["失败原因"] == "SocketTimeoutException"

    redacted = metrics.redact_prefs_xml(PREFS)
    assert "192.168.1.10" not in redacted
    assert "[已脱敏]" in redacted

    missing = metrics.run_command(["mathcoach-adb-not-exists"])
    assert missing.ok is False
    assert missing.returncode == 127
