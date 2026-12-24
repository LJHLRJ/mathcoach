"""移动端后台优化静态契约：权限最小集、可选后台检查、App Store 合规与文档完整性。"""
from __future__ import annotations

import plistlib
import xml.etree.ElementTree as ET
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
ANDROID_SRC = ROOT / "mobile/android/app/src/main"
ANDROID_JAVA = ANDROID_SRC / "java/com/mathcoach/mobile"
IOS = ROOT / "mobile/ios/MathCoachShell"
WORKFLOW = ROOT / ".github/workflows/mobile-build.yml"
DOC = ROOT / "docs/mobile/background-optimization.md"
ANDROID_NS = "{http://schemas.android.com/apk/res/android}"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_android_manifest_only_declares_internet_and_job_service():
    """Android 仅保留 INTERNET 权限，后台任务使用非导出 JobService。"""
    manifest_text = _read(ANDROID_SRC / "AndroidManifest.xml")
    root = ET.fromstring(manifest_text)
    permissions = {
        element.attrib.get(f"{ANDROID_NS}name")
        for element in root.findall("uses-permission")
    }
    assert permissions == {"android.permission.INTERNET"}

    application = root.find("application")
    assert application is not None
    assert application.attrib.get(f"{ANDROID_NS}usesCleartextTraffic") == "false"
    assert application.findall("receiver") == []
    services = application.findall("service")
    assert len(services) == 1
    service = services[0]
    assert service.attrib.get(f"{ANDROID_NS}name") == ".BackgroundRefreshJobService"
    assert (
        service.attrib.get(f"{ANDROID_NS}permission")
        == "android.permission.BIND_JOB_SERVICE"
    )
    assert service.attrib.get(f"{ANDROID_NS}exported") == "false"
    assert "foregroundServiceType" not in manifest_text


def test_android_background_refresh_is_opt_in_and_bounded():
    """Android 后台检查默认关闭、60 分钟周期、短超时、不重试、无常驻组件。"""
    scheduler = _read(ANDROID_JAVA / "BackgroundRefreshScheduler.java")
    service = _read(ANDROID_JAVA / "BackgroundRefreshJobService.java")
    activity = _read(ANDROID_JAVA / "MainActivity.java")

    assert "getBoolean(KEY_ENABLED, false)" in scheduler
    assert "INTERVAL_MINUTES = 60L" in scheduler
    assert "setPeriodic(INTERVAL_MS)" in scheduler
    assert "setPrefetch(false)" in scheduler
    assert "setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY)" in scheduler
    assert "setPersisted(true)" not in scheduler
    assert "AlarmManager" not in scheduler
    assert "WakeLock" not in scheduler
    assert "/_stcore/health" in scheduler
    assert '"https".equals(scheme)' in scheduler
    assert "getPendingJob(JOB_ID)" in scheduler

    assert "extends JobService" in service
    assert "TIMEOUT_MS = 5000" in service
    assert "MAX_RESPONSE_BYTES = 256" in service
    assert "setConnectTimeout(TIMEOUT_MS)" in service
    assert "setReadTimeout(TIMEOUT_MS)" in service
    assert "setInstanceFollowRedirects(false)" in service
    assert "return false;" in service
    assert "startForeground" not in service
    assert "startForeground" not in activity

    assert "ensureScheduledIfEnabled(this)" in activity
    assert "pauseTimers()" in activity
    assert "resumeTimers()" in activity
    assert "stopLoading()" in activity
    assert "ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS" not in activity
    assert "ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS" in activity
    assert "resolveVendorAutoStartIntent" in activity
    for manufacturer in ("xiaomi", "huawei", "honor", "oppo", "vivo"):
        assert f'"{manufacturer}"' in activity


def test_ios_info_plist_declares_fetch_only_background_mode():
    """iOS 仅声明标准 fetch 后台模式与登记的后台任务标识，无 ATS 放行。"""
    data = plistlib.loads((IOS / "Info.plist").read_bytes())
    assert "NSAppTransportSecurity" not in data
    assert data["BGTaskSchedulerPermittedIdentifiers"] == [
        "com.mathcoach.mobile.refresh"
    ]
    assert data["UIBackgroundModes"] == ["fetch"]
    assert data["NSLocalNetworkUsageDescription"]


def test_ios_background_refresh_uses_bg_task_scheduler_safely():
    """iOS 遵循 BGTaskScheduler 规范：默认关闭、可过期取消、无后台保活技巧。"""
    manager = _read(IOS / "BackgroundRefreshManager.swift")
    app = _read(IOS / "AppDelegate.swift")
    controller = _read(IOS / "WebViewController.swift")

    assert "BGTaskScheduler.shared.register" in manager
    assert "BGAppRefreshTaskRequest" in manager
    assert "earliestBeginDate" in manager
    assert "minimumInterval: TimeInterval = 60 * 60" in manager
    assert "expirationHandler" in manager
    assert "setTaskCompleted" in manager
    assert "URLSessionConfiguration.ephemeral" in manager
    assert "httpShouldSetCookies = false" in manager
    assert "urlCache = nil" in manager
    assert "timeout: TimeInterval = 8" in manager
    assert "/_stcore/health" in manager
    assert 'url.scheme?.lowercased() == "https"' in manager
    assert "UserDefaults.standard.bool(forKey: enabledKey)" in manager
    for forbidden in (
        "AVAudioSession",
        "CLLocationManager",
        "beginBackgroundTask",
        "setMinimumBackgroundFetchInterval",
    ):
        assert forbidden not in manager

    assert "BackgroundRefreshManager.shared.register()" in app
    assert "applicationDidEnterBackground" in app
    assert "BackgroundRefreshManager.shared.scheduleNext()" in app

    assert "didEnterBackgroundNotification" in controller
    assert "willEnterForegroundNotification" in controller
    assert "webView.stopLoading()" in controller
    assert "pauseAllMediaPlayback" in controller
    assert "webViewWebContentProcessDidTerminate" in controller
    assert "NSURLErrorCancelled" in controller


def test_mobile_build_workflow_validates_background_policy():
    """移动构建 CI 校验 Android 权限最小集与 iOS 仅 fetch 后台声明。"""
    workflow_text = _read(WORKFLOW)
    data = yaml.safe_load(workflow_text)
    assert "android" in data["jobs"]
    assert "ios" in data["jobs"]
    for token in (
        "BackgroundRefreshJobService",
        "android.permission.BIND_JOB_SERVICE",
        "REQUEST_IGNORE_BATTERY_OPTIMIZATIONS",
        "dump permissions",
        "BGTaskSchedulerPermittedIdentifiers",
        "UIBackgroundModes",
        "<string>fetch</string>",
    ):
        assert token in workflow_text


def test_background_optimization_doc_and_mobile_readme():
    """优化文档覆盖平台规则、72 小时真机测试方案并如实标注未执行。"""
    assert DOC.is_file()
    doc = _read(DOC)
    for keyword in (
        "Doze",
        "JobScheduler",
        "BGTaskScheduler",
        "App Store",
        "72 小时",
        "adb shell",
        "collect_android_bg_metrics.py",
        "Instruments",
        "维护规范",
        "未执行",
    ):
        assert keyword in doc, keyword
    readme = _read(ROOT / "mobile/README.md")
    assert "后台轻量检查" in readme
    assert "background-optimization.md" in readme
