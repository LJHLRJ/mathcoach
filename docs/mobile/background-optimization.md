# 移动端后台运行机制优化文档

日期：2026-12-24  
适用工程：`mobile/android`（Android 8.0+，minSdk 26 / targetSdk 35）、`mobile/ios`（iOS 14.0+）  
相关文档：[移动壳说明](../../mobile/README.md) · [移动端安装与信任指引](install-and-trust-guide.md) · [移动端兼容性测试报告](compatibility-test-report.md)

## 0. 结论与验证边界

- 当前移动端是**局域网 WebView 轻客户端**：学习数据、AI 密钥和 Streamlit 会话都在运行 `scripts/serve_mobile.py` 的电脑上；改造前双端都没有任何后台 Service、JobScheduler/WorkManager 或 BGTaskScheduler 任务。因此不存在“既有后台任务被系统终止 / 后台常驻耗电”的历史基线，也无法在现有代码上直接测出“耗电降低 40%”的对比值。
- 本次实际发现并修复的耗电/稳定性问题：Android 切后台后未暂停 WebView 定时器、未中断未完成加载；iOS 切后台后未停止加载与媒体播放；双端均缺少用户可控的轻量后台检查与 OEM 引导；iOS 未处理 Web Content 进程被系统回收后的自动恢复。
- 本次实现采用**默认关闭、用户显式开启、由系统调度的轻量 HTTPS 健康检查**：Android 使用 `JobScheduler`（约 60 分钟），iOS 使用 `BGTaskScheduler`（最早 1 小时，由系统按预算决定）；只请求已保存服务器的 `/_stcore/health`，不读取或上传任何学习数据。
- **真机 72 小时测试未执行**：本机为 Windows，无 Android/iOS 真机，也无 macOS/Xcode；iOS 模拟器编译已由 GitHub Actions `mobile-build.yml`（run `51594512764`，commit `ca34f89`）验证通过。第 7 节给出完整可复现的 72 小时多机型测试方案、采集命令、指标口径与报告模板；“后台耗电降低 40% / 稳定性提升 30%”是待真机验收的目标，不是已达成结论，本文档不填写任何虚构测试数据。

## 1. 现状梳理与问题识别

### 1.1 当前架构

```text
电脑：python scripts/serve_mobile.py
        ├─ Streamlit 127.0.0.1:8501
        └─ 本地 TLS 代理 0.0.0.0:8443
手机：Android WebView 壳 / iOS WKWebView 壳
        └─ 仅通过 HTTPS 加载远程页面；本机只保存服务器地址
```

### 1.2 双平台后台运行规则与资源限制

#### Android

| 规则/机制 | 约束 | 对本应用的影响 |
|---|---|---|
| Doze / App Standby（API 23+） | 屏幕关闭且静止后推迟网络、Job、Alarm；进入浅/深度休眠 | 周期任务可能被合并、延后；不能依赖准点执行 |
| 后台执行限制（API 26+） | 后台 Service 受限，隐式广播大多禁止；推荐 `JobScheduler`/`WorkManager` | 不采用常驻 Service；周期检查交由系统调度 |
| 前台服务限制（API 34+） | 需声明 `foregroundServiceType`、通知与对应权限，审核严格 | 本应用无需常驻前台服务，不申请任何前台服务权限 |
| 精确闹钟（API 31+） | `SCHEDULE_EXACT_ALARM` 默认不授予，`USE_EXACT_ALARM` 用途受限 | 不申请精确闹钟，避免诱导用户授权 |
| 电池优化白名单 | 应用不能自动加入，需用户手动在系统设置中允许；`REQUEST_IGNORE_BATTERY_OPTIMIZATIONS` 受商店政策限制 | 只提供设置页跳转指引，不申请忽略电池优化权限 |
| 国内 OEM 省电策略 | 华为/荣耀/小米/OPPO/vivo 等有自启动、关联启动、后台冻结、电池优化等额外开关，入口与行为各异 | 提供按厂商匹配的设置跳转，失败回退应用详情；不自动修改系统配置 |
| 后台网络与唤醒 | 唤醒锁、AlarmManager、前台服务都会增加耗电与被查杀风险 | 不使用 WakeLock、AlarmManager、前台服务；`JobScheduler` 由系统统一调度 |

#### iOS

| 规则/机制 | 约束 | 对本应用的影响 |
|---|---|---|
| 应用挂起 | 进入后台数秒后进程被挂起，不能再执行代码或保持 WebSocket | 切后台后页面不保持实时连接；回到前台按需恢复 |
| `BGTaskScheduler`（iOS 13+） | `BGAppRefreshTask` 由系统根据电量、使用习惯、网络与预算决定是否及何时执行；不保证周期 | 只提交请求并处理系统回调，不承诺准点与必达 |
| 后台模式审核 | 只有 Info.plist 声明的 `UIBackgroundModes` 才允许对应后台能力；滥用音频/定位/VoIP 保活会被 App Store 拒审 | 仅声明 `fetch`，不使用音频、定位、VoIP、静音推送等保活方式 |
| `beginBackgroundTask` | 仅用于短时间收尾，超时会终止 | 不用于拖延挂起或后台常驻 |
| 低电量模式 | 系统可能显著减少后台刷新甚至暂停 | 任务跳过属正常行为，界面注明“由系统调度” |
| 隐私与数据 | 后台检查不应上传数据或采集设备标识 | 仅在本机 `UserDefaults` 记录检查时间、成功与否与延迟 |

### 1.3 问题点清单

| 编号 | 平台 | 问题点 | 资源/体验影响 | 处理方式 |
|---|---|---|---|---|
| P1 | 双端 | 无后台任务与后台策略，用户无法控制应用后台行为 | 无后台基线；无法回答耗电与调度状态 | 增加默认关闭的可选后台轻量检查与状态展示 |
| P2 | Android | `onPause` 只调用 `webView.onPause()`，切后台后 WebView 定时器仍在运行 | 后台 JS 定时器/动画消耗 CPU 与电量 | `onStop` 调用 `pauseTimers()`，`onStart` 调用 `resumeTimers()` |
| P3 | Android | 页面加载中切后台不会中断加载 | 后台继续占用网络与电量 | `onStop` 检测加载中则 `stopLoading()` 并标记回前台重载 |
| P4 | Android | 国内厂商省电策略可能冻结后台调度，用户无处查看/调整 | 后台检查被延迟或跳过 | “后台设置指引”按厂商跳转系统设置，失败回退应用详情 |
| P5 | iOS | 切后台未主动停止加载与媒体播放 | 挂起前短暂后台网络/媒体耗电 | 监听 `didEnterBackgroundNotification`，`stopLoading()` + iOS 15+ `pauseAllMediaPlayback` |
| P6 | iOS | Web 内容进程被系统内存回收后页面白屏 | 回前台需手动刷新 | 实现 `webViewWebContentProcessDidTerminate` 自动恢复 |
| P7 | iOS | 切后台取消加载会触发 `NSURLErrorCancelled` 错误弹窗 | 回前台误报“无法连接服务器” | 过滤取消错误，仅中断加载后回前台恢复 |
| P8 | 双端 | 无公开的权限/后台说明与维护规范 | 审核与后续迭代易引入不合规保活 | 本文档 + 静态契约测试 + CI 清单校验 |

## 2. 设计原则

1. **默认零后台任务**：用户未在“后台设置”中开启前，不注册周期任务、不产生后台唤醒。
2. **系统调度优先**：只使用官方 API（Android `JobScheduler` / iOS `BGTaskScheduler`），不绕过 Doze、App Standby、后台刷新预算或厂商省电策略。
3. **最小权限**：Android 清单仍只有 `INTERNET`；iOS 只增加 `fetch` 后台模式与登记的任务标识，不加通知、定位、音频等权限。
4. **最小网络与隐私**：仅 HTTPS 请求已保存服务器的 `/_stcore/health`；短超时、单次请求、失败不重试、不携带 Cookie、不缓存响应、不读取学习数据、不上传任何信息。
5. **用户可见可控**：应用内菜单/导航栏提供“后台设置”，展示状态、上次检查结果与系统设置入口；关闭后立即取消已登记的系统任务。
6. **权限与系统配置由用户手动决定**：应用只打开系统设置页，不自动加入白名单、不申请忽略电池优化权限。

## 3. Android 端优化实现

### 3.1 可选后台轻量检查

| 项目 | 实现 |
|---|---|
| 调度 API | `android.app.job.JobScheduler` + `JobService`（纯系统 API，无新增依赖） |
| 组件 | `BackgroundRefreshJobService`：`exported=false`、`android:permission="android.permission.BIND_JOB_SERVICE"` |
| 默认状态 | 关闭；`bg_refresh_enabled` 默认 `false` |
| 周期 | `INTERVAL_MINUTES = 60`（`JobInfo.Builder.setPeriodic`，系统可合并/延后） |
| 约束 | `NETWORK_TYPE_ANY`、`setPrefetch(false)`；不设 `setPersisted`、不申请 `RECEIVE_BOOT_COMPLETED`、不使用 `AlarmManager`/`WakeLock` |
| 请求 | `GET https://<已保存服务器>/_stcore/health`，仅允许 HTTPS，不跟随重定向 |
| 超时与体量 | 连接/读取超时各 5 秒；最多读取 256 字节；仅 HTTP 200 视为成功 |
| 失败策略 | 不重试、不补跑；`onStopJob` 中断连接并返回 `false` |
| 本地记录 | `SharedPreferences` 保存 `bg_refresh_last_at/ok/latency_ms/error`；`logcat` 标签 `MathCoachBg`（不含 URL、学习内容） |
| 启停入口 | 菜单“后台设置”：勾选开启/关闭；应用启动时仅在已开启时补齐排程（`ensureScheduledIfEnabled`） |
| 状态展示 | 当前开关、是否已登记系统排程、上次检查时间/状态/延迟/简短原因 |

### 3.2 生命周期与资源控制

- `onStart` → `webView.resumeTimers()`；`onResume` → `webView.onResume()`，若后台中断过加载则 `reload()` 恢复。
- `onPause` → `webView.onPause()`；`onStop` → `webView.pauseTimers()`，若检测到页面仍在加载则 `stopLoading()`、隐藏进度条并标记回前台重载。
- `onDestroy` 保持停止加载、置空并销毁 WebView。
- 页面加载成功/失败/进度到 100% 时清理加载标记，避免正常页面被误重载。
- 不实现常驻后台 Service、不持有 WakeLock、不注册开机广播或精确闹钟。

### 3.3 权限与系统版本适配

| Android 版本/厂商 | 适配策略 |
|---|---|
| Android 8.0–11（API 26–30） | 使用 `JobScheduler` 周期任务；无额外权限 |
| Android 12–13（API 31–33） | 不申请 `SCHEDULE_EXACT_ALARM`；不申请通知权限（无前台服务通知） |
| Android 14–15（API 34–35） | 不声明前台服务及 `foregroundServiceType`；遵循后台启动限制；`JobService` 使用非导出声明 |
| 华为 / 荣耀 | 提供 `StartupNormalAppListActivity` / 电池管理相关入口，失败回退应用详情 |
| 小米 / Redmi | 提供 `com.miui.securitycenter` 自启动管理入口，失败回退应用详情 |
| OPPO / realme / OnePlus | 提供 ColorOS / OPlus 自启动列表或 OnePlus 链式启动入口，失败回退应用详情 |
| vivo / iQOO | 提供 `BgStartUpManagerActivity` / iQOO 白名单入口，失败回退应用详情 |
| 其他厂商 | 提供系统电池优化设置列表 + 应用详情两个通用入口 |

> 厂商设置页组件名随系统版本可能变化；应用只做 `resolveActivity` 探测与异常捕获，不保证所有 ROM 都存在；不存在时回退到应用详情，由用户自行查找。应用不会自动修改系统配置或替用户授予权限。

## 4. iOS 端优化实现

### 4.1 后台规则遵循

- 仅使用 `BackgroundTasks` 框架的 `BGAppRefreshTask`，不申请后台音频、定位、VoIP、远程通知、后台处理等模式。
- 不调用 `beginBackgroundTask` 拖延挂起，不注册静音音频或定位保活。
- 不承诺后台常驻或准点执行；界面明确说明由 iOS 根据电量、使用习惯与预算调度。
- 符合 App Store 审核对后台模式最小化与隐私的要求：后台仅访问用户配置的局域网服务器健康接口，不采集设备信息、不上传数据、不发起推送。

### 4.2 可选后台轻量检查（`BackgroundRefreshManager.swift`）

| 项目 | 实现 |
|---|---|
| 任务标识 | `com.mathcoach.mobile.refresh`（在 `Info.plist` 的 `BGTaskSchedulerPermittedIdentifiers` 登记） |
| 注册时机 | `AppDelegate.application(_:didFinishLaunchingWithOptions:)` 中调用 `register()` |
| 默认状态 | 关闭；`UserDefaults` 键 `mathcoach.bg_refresh.enabled`，默认 `false` |
| 调度 | 开启后提交 `BGAppRefreshTaskRequest`，`earliestBeginDate = 60 * 60` 秒；进入后台时重新提交下一次；关闭时 `cancel(taskRequestWithIdentifier:)` |
| 执行 | `expirationHandler` 取消会话并回报未完成；任务开始时先安排下一次 |
| 网络 | `URLSessionConfiguration.ephemeral`，请求/资源超时 8 秒，无缓存、无 Cookie、不等待网络连通；仅 HTTPS 的 `/_stcore/health`，GET 单次请求 |
| 结果记录 | `UserDefaults` 保存时间、成功标记、延迟、最多 80 字符错误；`NSLog` 前缀 `[MathCoachBg]`，不含 URL 与学习内容 |
| 任务完成 | `TaskCompletion` 用锁保证 `setTaskCompleted(success:)` 只调用一次，避免超时与网络回调竞态 |
| 提交失败 | 捕获异常仅写本地日志，不崩溃；下次开启/进入后台重试 |

### 4.3 生命周期与稳定性（`WebViewController.swift`）

- 监听 `UIApplication.didEnterBackgroundNotification`：加载中则 `stopLoading()` 并标记回前台恢复；iOS 15+ 调用 `pauseAllMediaPlayback` 暂停媒体。
- 监听 `UIApplication.willEnterForegroundNotification`：仅在加载被中断时恢复，普通切后台保留页面状态，不强制整页刷新。
- `handleNavigationError` 过滤 `NSURLErrorCancelled`，避免切后台取消加载后回前台弹出错误框。
- 实现 `webViewWebContentProcessDidTerminate`：系统内存回收 Web 内容进程后自动恢复页面。
- 保留原有 HTTPS-only、外链 Safari、下载到文档目录与服务器地址切换逻辑。

### 4.4 Info.plist 与审核合规

| 键 | 值 | 说明 |
|---|---|---|
| `BGTaskSchedulerPermittedIdentifiers` | `["com.mathcoach.mobile.refresh"]` | 仅登记一个刷新任务 |
| `UIBackgroundModes` | `["fetch"]` | 仅标准后台获取，不含 `audio`/`location`/`voip`/`processing` |
| `NSAppTransportSecurity` | 不存在 | 保持 ATS 默认策略，HTTPS-only |
| `NSLocalNetworkUsageDescription` | 保留 | 局域网连接说明 |

## 5. 资源控制对照

| 维度 | 改造前 | 改造后 |
|---|---|---|
| 后台常驻 | 无 | 仍无常驻；仅系统调度的可选单次健康检查 |
| 后台唤醒源 | 无显式管理，WebView 定时器/加载可能随系统延迟挂起继续运行 | 切后台即暂停 WebView 定时器、停止未完成加载与媒体；后台任务仅系统 Job/BGTask |
| 网络请求 | 仅页面加载，切后台可能继续 | 页面加载切后台中断；后台检查每周期最多 1 次 HTTPS GET、≤256 字节、无重试 |
| 后台检查频率 | 无 | Android 约 60 分钟（系统可合并/延后）；iOS 最早 1 小时且由系统决定 |
| 权限 | INTERNET | Android 仍仅 INTERNET；iOS 仅 `fetch` + 任务标识 |
| 隐私 | 不采集 | 本地仅记录时间/成功/延迟/简短错误，不上传 |

## 6. 自动化验证结果

### 6.1 本机已完成

| 项目 | 命令/方式 | 结果 |
|---|---|---|
| Android 编译 | `gradlew.bat --no-daemon assembleDebug assembleRelease`（JDK 17 / AGP 8.7.3 / Gradle 8.13 / SDK 35） | **BUILD SUCCESSFUL**（1m 4s），debug 与 release 均生成 |
| Android 权限检查 | `aapt2 dump permissions app-debug.apk` | 仅 `android.permission.INTERNET` |
| Android 清单检查 | `aapt2 dump xmltree`（debug/release） | 含 `BackgroundRefreshJobService` 与 `android.permission.BIND_JOB_SERVICE`；`exported=false`；`usesCleartextTraffic=false` |
| 静态契约测试 | `pytest -q tests/test_mobile_background.py` | **6 passed**（0.50s） |
| 关联回归 | `pytest -q tests/test_mobile_background.py tests/test_docs.py tests/test_workflow_actions.py` | **18 passed**（3.99s） |

### 6.2 CI 校验（`mobile-build.yml`）

- Android job 新增：`aapt2 dump permissions` 断言存在 `INTERNET` 且不包含 `FOREGROUND_SERVICE`、`RECEIVE_BOOT_COMPLETED`、`WAKE_LOCK`、`REQUEST_IGNORE_BATTERY_OPTIMIZATIONS`、`ACCESS_FINE_LOCATION`、`ACCESS_COARSE_LOCATION`、`SCHEDULE_EXACT_ALARM`、`USE_EXACT_ALARM`、`POST_NOTIFICATIONS`；debug/release 清单断言包含后台 `JobService` 与 `BIND_JOB_SERVICE`。
- iOS job 新增：`plutil` 断言 `BGTaskSchedulerPermittedIdentifiers` 包含 `com.mathcoach.mobile.refresh`、`UIBackgroundModes` 包含且仅包含 `fetch`，并保留原有“无 NSAppTransportSecurity 放行”的检查。
- 状态：push 提交 `ca34f89` 后已实际运行通过（run `51594512764`）：`Android shell` 与 `iOS shell` 均为 `success`，iOS 模拟器版本完成编译并通过上述 `fetch` 后台声明与 ATS 校验；同一提交的 `Tests`（run `51594512670`，9/9 job）与 `Visual regression`（run `51594512660`）也均通过。

### 6.3 未执行项

- iOS 本机编译未执行（无 macOS/Xcode），已由 CI 在 `macos-15-intel` 完成模拟器编译与 Info.plist 校验；模拟器/真机交互运行未执行。
- Android/iOS 真机 72 小时连续后台运行、真实耗电与留存率采集未执行。
- 国内厂商真机（华为/荣耀/小米/OPPO/vivo）自启动设置页跳转未逐机型实测；不同 ROM 组件名可能变化，已设计失败回退。

## 7. 72 小时多机型真机测试方案

> 以下为待执行方案与报告模板。当前环境无法连接真机，未产生任何实测数值；不得将模板示例当作结论。

### 7.1 设备与系统矩阵

| 平台 | 建议机型/系统 | 覆盖点 |
|---|---|---|
| Android | 华为 P40 / HarmonyOS 4（Android 12 兼容） | EMUI/HarmonyOS 电池管理、自启动入口 |
| Android | 荣耀 Magic5 / MagicOS 8（Android 14） | 荣耀自启动/后台冻结 |
| Android | 小米 13 / HyperOS（Android 14） | MIUI 省电、自启动管理 |
| Android | OPPO Find X6 / ColorOS（Android 14） | ColorOS 电池优化 |
| Android | vivo X90 / OriginOS（Android 14） | vivo 后台高耗电策略 |
| Android | 三星 Galaxy S23 / One UI（Android 15） | 原生 Doze/App Standby 叠加 |
| Android | Pixel 6a 或低端机 / Android 10–12 | 旧版本后台限制与低内存场景 |
| iOS | iPhone SE（第 2 代）/ iOS 15–16 | 最低部署版本、低内存 Web 内容进程回收 |
| iOS | iPhone 12 / iOS 17 | 中代设备、低电量模式对比 |
| iOS | iPhone 15 或 16 Pro / iOS 18 | 新系统后台预算策略 |

每台设备至少测试 2 种状态（关闭后台检查 / 开启后台检查），有条件时增加“旧壳版本（无生命周期暂停）”对照。

### 7.2 测试步骤（每台设备 72 小时）

1. 安装 debug 或签名测试包；填写可用的 HTTPS 服务器地址并确认页面可打开；关闭其他无关应用与系统自动更新，使用固定 Wi‑Fi/蜂窝网络，记录网络类型。
2. 记录初始电量状态：亮度固定、关闭省电模式（另设一轮开启省电/低电量模式）、关闭蓝牙与定位；充满至 100% 后拔掉电源（或统一充电状态，全程保持一致）。
3. 重置系统耗电统计：Android `adb shell dumpsys batterystats --reset`；iOS 使用 Xcode Instruments Energy Log 或系统电池页记录起始截图/时间。
4. 打开应用进入主页面，确认加载完成；按测试组设置“后台 → 后台轻量检查”开关；按 Home 键退到后台，关闭屏幕。
5. 在 0h、24h、48h、72h 记录电量、`dumpsys`/日志指标与截图；48h 时可插入一次“后台切前台再切后台”的恢复检查（不重置统计），以及一次系统低内存/强制停止模拟。
6. 72h 结束后导出数据，按 7.3 口径计算并填写 7.5 报告。

### 7.3 指标口径与采集命令

#### Android

```bash
# 应用与任务状态
adb shell dumpsys jobscheduler | grep -A 30 com.mathcoach.mobile
adb shell dumpsys battery
adb shell run-as com.mathcoach.mobile cat shared_prefs/mathcoach_shell.xml   # 仅 debug 包
adb logcat -d -s MathCoachBg

# 耗电、CPU、内存（72 小时前后对比）
adb shell dumpsys batterystats --charged com.mathcoach.mobile
adb shell dumpsys cpuinfo | grep com.mathcoach
adb shell dumpsys meminfo com.mathcoach.mobile
adb shell top -b -n 1 | grep com.mathcoach

# 系统约束模拟（可选）
adb shell am set-standby-bucket com.mathcoach.mobile rare
adb shell cmd deviceidle force-idle
adb shell am kill com.mathcoach.mobile   # 验证被杀后下次打开/调度行为
```

可使用仓库脚本一键采集设备信息、batterystats 与 jobscheduler 状态并生成记录文件：

```bash
python scripts/collect_android_bg_metrics.py \
  --serial <设备序列号> \
  --label "新壳-开启" \
  --notes "Wi-Fi 5G，屏幕 20%，省电模式关闭"
```

- 输出默认位于 `artifacts/android-bg-metrics/<时间>_<序列号>/`（已 gitignore）。
- `record.md` 汇总设备/系统、电池状态、应用版本、SharedPreferences（服务器地址已脱敏）、后台任务日志统计、JobScheduler 状态、batterystats 摘要与人工补充栏；同目录保存 `device_props.txt`、`battery.txt`、`batterystats.txt`、`jobscheduler.txt`、`package.txt`、`meminfo.txt`、`cpuinfo.txt`、`logcat_mathcoachbg.txt`，debug 包额外生成脱敏后的 `prefs.xml`。
- 单设备可省略 `--serial`；多设备时必须指定。脚本只读采集，不会重置统计、杀进程或修改设备配置；在 24h / 48h / 72h 各运行一次即可得到时间序列记录（运行间隔可用 `--out-dir` 指定保存目录）。

- **后台耗电**：用 `batterystats` 的 mAh 或系统电量百分比归一化为 `%/h`；耗电降幅 = `(基线耗电 − 优化后耗电) / 基线耗电 × 100%`。基线必须注明是旧版壳、关闭后台检查还是开启后台检查，避免把“开启额外检查”当作降耗。
- **后台任务留存率（Android）**：`实际完成的后台检查次数 / 72 小时理论周期数（约 72 次）`；同时记录 72h 后 `getPendingJob` 是否仍登记（任务是否被系统清理/厂商冻结）。理论周期=72，若系统合并导致延迟需如实列出实际时间戳。
- **前台恢复留存率**：从后台回前台 20 次，统计无需重新加载即恢复原页面状态的比例（旧壳对照）。
- **CPU/内存**：记录 72h 内采样的平均/峰值 `dumpsys cpuinfo` 与 `dumpsys meminfo`（PSS）；后台空闲时 CPU 应接近 0。

#### iOS

- Xcode → Window → Devices and Simulators → Open Console，按进程 `MathCoachShell` 过滤 `MathCoachBg`；或 `log stream --predicate 'eventMessage CONTAINS "MathCoachBg"'`（macOS 连接真机）。
- 调试后台任务可在 Xcode LLDB 模拟（仅测试用途）：

```text
e -l objc -- (void)[[BGTaskScheduler sharedScheduler] _simulateLaunchForTaskWithIdentifier:@"com.mathcoach.mobile.refresh"]
e -l objc -- (void)[[BGTaskScheduler sharedScheduler] _simulateExpirationForTaskWithIdentifier:@"com.mathcoach.mobile.refresh"]
```

- 使用 Xcode Instruments 的 Energy Log / Allocations 或系统“电池”页记录 72 小时耗电；在设置中分别测试“后台 App 刷新”开启/关闭与低电量模式。
- **后台留存率（iOS）**：`实际系统调度执行次数 / 72 小时`。由于 iOS 不保证周期，该值仅用于观测系统预算与不同设备差异，不构成应用承诺；不能以“准点执行率”作为验收标准。
- **后台耗电**：同样按 `%/h` 记录总电量变化并减去同设备空载基线（不安装/不打开 MathCoach 的 72 小时耗电），计算应用后台增量。

### 7.4 验收口径与目标

| 指标 | 计算方式 | 目标（待真机验证） |
|---|---|---|
| 后台耗电降幅 | `(基线耗电 − 优化后耗电) / 基线耗电`，需注明基线版本与开关 | 按需求目标 ≥ 40%（需用旧壳/泄漏场景对照，不能以开启额外检查对比关闭来宣称） |
| 后台稳定性提升 | 72h 内无崩溃/ANR/异常强制终止；调度任务留存率或前台恢复成功率相对基线提升 | 按需求目标 ≥ 30%，同时 72h 无异常崩溃与系统强制终止 |
| 资源占用 | 后台空闲 CPU、PSS 内存、单次检查网络流量与耗时 | 后台空闲 CPU 接近 0；单次检查 ≤ 5s/8s 超时、响应读取 ≤ 256 字节 |
| 合规 | 权限清单、后台模式、审核说明 | 仅 INTERNET / `fetch`；无自动改系统设置、无隐私上传 |

### 7.5 测试报告模板

```text
设备/系统：            测试包版本/commit：
测试组：关闭后台检查 / 开启后台检查 / 旧壳对照
网络与屏幕条件：       省电模式/低电量模式：
起始时间/电量：        结束时间/电量：
72h 耗电（mAh 或 %/h）：
后台检查实际次数 / 间隔分布：
后台任务留存率：       前台恢复成功率：
CPU（均值/峰值）：     内存 PSS（均值/峰值）：
崩溃/ANR/强制终止：    厂商白名单设置是否手动调整：
备注与截图路径：
```

## 8. 后续迭代维护规范

1. **新增后台能力前先对照平台规则**：确认是否必须后台执行；能前台完成的不放后台；禁止引入音频/定位/VoIP/静音推送/前台服务常驻等保活手段。
2. **权限最小化评审**：Android 清单新增任何权限必须同步更新 `tests/test_mobile_background.py` 与 `mobile-build.yml` 断言并在本文档说明理由；iOS `UIBackgroundModes` 仅允许 `fetch`，变更需重新评估 App Store 审核影响与隐私说明。
3. **频率与预算约束**：Android 周期不低于 60 分钟且使用系统 `JobScheduler`，不设 `setPersisted`、不使用精确闹钟；iOS 保持 `earliestBeginDate` ≥ 1 小时，尊重 `expirationHandler` 与系统跳过行为。
4. **网络请求约束**：仅 HTTPS 已保存服务器健康接口；超时、最大响应体、无重试与无 Cookie/缓存策略不得放宽；不读取页面内容或学习数据。
5. **变更验证门禁**：
   - 运行 `pytest -q tests/test_mobile_background.py tests/test_mobile_assets.py`（如该文件存在）及全量回归；
   - Android 本地或 CI 执行 `assembleDebug assembleRelease` 与 `aapt2` 权限/清单校验；
   - 推送后触发 `.github/workflows/mobile-build.yml`，确认 Android 与 iOS 两个 job 通过；
   - 修改后台逻辑后在至少 1 台 Android 与 1 台 iOS 真机复跑 72 小时测试并更新本文档测试结果表。
6. **文档与发布同步**：更新 `mobile/README.md` 的已实现/未实现与验证状态；正式发布 APK/IPA 前复核权限清单、后台模式与厂商设置跳转兼容性。

## 9. 已知限制

- iOS `BGAppRefreshTask` 的调度完全由系统决定，可能长时间不执行；本应用不承诺固定频率或必达。
- Android 厂商 ROM 可能冻结或清理 `JobScheduler` 周期任务；应用只能提供设置入口指引，无法保证白名单生效或被系统终止后立即恢复。
- 本机缺少 macOS/Xcode 与真机，iOS 编译和双端 72 小时真机指标待后续 CI/真机补齐。
- 改造前后台任务并不存在，“耗电降低 40% / 稳定性提升 30%”需要旧壳对照或长期基线数据才能验证，当前文档不提供虚构数值。
