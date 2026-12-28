# MathCoach 最小移动壳工程

本目录是一个最小可打开的原生 WebView 壳，用于把现有 MathCoach Streamlit Web 界面装进 Android / iOS 应用。图标已从 `assets/branding/mathcoach-mascot` 接入。

移动壳只接受 HTTPS；Android 明文流量与 iOS ATS 放行均已移除。

> Android 已在本机用 Android SDK 35 / AGP 8.7.3 编译通过 debug 与 release（release 未签名）；iOS 需要 macOS + Xcode，本机 Windows 未编译，已提供 `.github/workflows/mobile-build.yml` 的 macOS CI 构建模拟器版本。仓库不包含编译产物。

## 1. 架构

```text
电脑：python scripts/serve_mobile.py
        ├─ Streamlit 只监听 127.0.0.1:8501（明文不出回环）
        └─ 本地 TLS 代理监听 0.0.0.0:8443
              ├─ 文本类 HTTP 响应 gzip 压缩（带 ETag 有界缓存）
              ├─ HTTP/1.1 keep-alive 与请求体转发
              └─ WebSocket / Upgrade 连接原始双向转发
手机：MathCoachShell（WebView / WKWebView）
        └─ 通过 https://<电脑IP>:8443 加载现有页面
```

- 学习数据、AI 密钥仍保存在运行 Streamlit 的电脑上。
- 手机壳只保存一个 HTTPS 服务器地址，不保存学习数据。
- Streamlit 没有登录鉴权；仅限可信局域网，不要映射到公网。
- 页面布局、触控尺寸与 320–768px 响应式规则见 [移动端适配说明文档](../docs/mobile/adaptation-guide.md)；多机型自动化结果与未执行的真机项见 [移动端适配测试验证报告](../docs/mobile/mobile-adaptation-test-report-2026-12-28.md)。

## 2. 启动 HTTPS 服务

首次运行先安装证书生成依赖：

```bash
pip install -r requirements-mobile.txt
```

启动：

```bash
python scripts/serve_mobile.py
```

脚本会在 `mobile/certs/` 生成本地 CA 与服务器证书（含当前局域网 IP，目录已 gitignore），并打印：

```text
手机 / 平板：     https://192.168.x.x:8443
Android 模拟器：  https://10.0.2.2:8443
iOS 模拟器：      https://127.0.0.1:8443
```

- `--port` / `--upstream-port` 可改 HTTPS 与 Streamlit 端口。
- `--certfile` / `--keyfile` 可改用已有证书；`--dry-run` 只生成证书并打印地址。
- 离线局域网、多网卡或 VPN 场景自动探测不到手机可达地址时，用可重复的 `--extra-host <IP或主机名>` 把地址写入证书 SAN；脚本也会在无默认路由时回退主机名解析出的局域网 IP。
- 局域网 IP 变化后重新启动，脚本会自动重签覆盖新 IP 的服务器证书；若 `mobile/certs/ca.key` / `ca.crt` 缺失、损坏或过期，会自动重建 CA 并重签服务器证书，此时所有设备需重新安装并完全信任新的 `ca.crt`。
- Windows 首次启动如果弹出防火墙提示，只允许“专用网络”。手机与电脑必须在同一局域网。
- 代理会对文本类 HTTP 响应（HTML/CSS/JS/JSON/XML/SVG 等，排除 `text/event-stream`、Range、HEAD、304 与已编码响应）启用 gzip 压缩，按 `ETag + Content-Type + 长度` 在进程内有界缓存压缩结果；静态资源保留 `immutable` 缓存头，WebSocket 等协议升级连接保持原始双向转发。实测首次加载传输量由 3,059,229 B 降至 1,209,119 B（−60.5%），Slow 4G 模拟首屏可交互由 16,557 ms 降至 7,482 ms（−54.8%），重复访问仅传输 856 B。

## 3. 信任本地 CA

自签名证书必须让设备信任，否则 WebView 会报证书错误。

### Android

1. 把 `mobile/certs/ca.crt` 传到手机。
2. 设置 → 安全 → 加密与凭据 → 安装证书 → CA 证书（不同品牌路径略有差异）。
3. 只有 debug 构建信任用户 CA（`network_security_config.xml` 的 `debug-overrides`）。
4. release 构建只信任系统 CA。正式发布请使用公网可信证书或在反向代理终止 TLS，不要把“信任用户 CA”带进 release。

### iOS

1. 把 `ca.crt` 通过 AirDrop 或“文件”App 传到设备，安装描述文件。
2. 设置 → 通用 → 关于本机 → 证书信任设置 → 对 “MathCoach Local CA” 启用“完全信任”。
3. 卸载或更换证书后需要重新安装并开启完全信任。

## 4. Android

目录：`mobile/android/`

- 工具：Android Studio（JDK 17）、Android SDK 35、Gradle 8.13。
- 用 Android Studio 打开 `mobile/android`，等待 Gradle Sync。
- 首次打开如果提示缺少 SDK，按提示安装 Android SDK Platform 35 与 Build-Tools。
- 构建调试包：

```bash
./gradlew assembleDebug
# Windows
gradlew.bat assembleDebug
```

- 产物：`app/build/outputs/apk/debug/app-debug.apk`。
- 工程已在 `gradle.properties` 启用 `android.overridePathCheck=true`，以支持含中文的仓库路径。
- CI（`.github/workflows/mobile-build.yml`）在 Ubuntu 上编译 debug/release，并用 `aapt2` 校验 APK 清单与网络安全配置为 HTTPS-only。
- 安装后首次启动会要求填写服务器地址：
  - 模拟器填 `https://10.0.2.2:8443`；
  - 真机填 `https://<电脑局域网IP>:8443`。
- 右上角菜单可修改服务器地址、重新加载。

### Android 已实现

- Android 8.0+（minSdk 26）WebView 加载。
- 自适应图标、圆形图标、通知栏图标资源。
- HTTPS-only：拒绝 `http://` 导航，`cleartextTrafficPermitted=false`，混合内容 `NEVER_ALLOW`。
- debug 构建通过 `debug-overrides` 信任本地 CA；release 只信任系统 CA。
- 系统下载管理器下载页面文件（保存到应用专属下载目录）。
- 文件选择上传：`WebChromeClient.onShowFileChooser` 调用系统文档选择器（`FileChooserParams.createIntent()`，失败回退 `ACTION_OPEN_DOCUMENT`，支持多选），`onActivityResult` 通过 `FileChooserParams.parseResult` 回传；使用 Storage Access Framework，不新增存储权限，`setAllowFileAccess(false)` 保持关闭，仅为读取所选 `content://` 文件开启 `setAllowContentAccess(true)`。
- 横竖屏与多窗口变化不重建 Activity（`configChanges` 含 `orientation|screenSize|screenLayout|smallestScreenSize|keyboardHidden`），键盘弹出使用 `adjustResize`。
- 页面外链交给系统浏览器。
- 返回键优先 WebView 后退。
- 可选后台轻量检查（默认关闭）：在菜单“后台设置”手动开启后，由系统 `JobScheduler` 约每 60 分钟调度一次 HTTPS 健康检查（仅 `/_stcore/health`，5 秒超时、最多读取 256 字节、失败不重试）；清单仍仅保留 `INTERNET` 权限，不使用前台服务、唤醒锁、开机广播或精确闹钟。
- 生命周期优化：切后台暂停 WebView 定时器并中断未完成加载，回前台按需重载；后台设置对话框提供“后台设置指引”，可按厂商跳转电池优化/自启动/应用详情，由用户手动决定，应用不会自动修改系统设置。

### Android 未实现

- 麦克风/相机权限、WebRTC 与 `onPermissionRequest`（可选语音追问在移动壳内不可用，手机浏览器访问时可授权麦克风；文字输入不受影响）。
- 常驻后台保活与实时 WebSocket 推送（按平台规范不提供；后台仅可选的系统调度轻量健康检查，切到后台后 WebSocket 会断开，回前台按需重载）。
- 证书固定（certificate pinning）。

## 5. iOS

目录：`mobile/ios/`

- 工具：macOS、Xcode 15+、iOS 14+ 模拟器或真机。
- 使用 [XcodeGen](https://github.com/yonaskolb/XcodeGen) 生成工程：

```bash
brew install xcodegen
cd mobile/ios
xcodegen generate
open MathCoachShell.xcodeproj
```

- 在 Xcode 的 Signing & Capabilities 中选择自己的 Team，修改 Bundle ID（如 `com.yourname.mathcoach`）。
- 选择模拟器运行：
  - 模拟器与电脑共享网络，默认 `https://127.0.0.1:8443`；
  - 真机填写 `https://<电脑局域网IP>:8443`。
- 首次启动会弹出服务器地址输入框；右上角“设置”可修改。
- 没有 macOS 环境时，可推送后运行 `.github/workflows/mobile-build.yml` 的 `ios` job：在 `macos-15-intel` runner 上执行 `xcodegen generate` 与 `xcodebuild` 构建模拟器 Debug 版本（`CODE_SIGNING_ALLOWED=NO`），并校验产物 Info.plist 不含 `NSAppTransportSecurity`、保留本地网络说明与 HTTPS 默认地址。正式 IPA 仍需 Apple 开发者签名。

### iOS 已实现

- iOS 14.0+ WKWebView 加载。
- 18 个 AppIcon 尺寸 + 1024 营销图标。
- 本地网络权限说明；ATS 使用系统默认策略，不再放行任意明文加载。
- HTTPS-only：`http://` 导航被拒绝；混合内容由 ATS 拦截。
- 返回手势、下拉刷新按钮。
- 外链交给 Safari。
- 文件选择上传：`WKUIDelegate.webView(_:runOpenPanelWith:initiatedByFrame:completionHandler:)` 使用 `UIDocumentPickerViewController(forOpeningContentTypes: [.item], asCopy: true)` 选择文件并复制到应用沙盒，支持 `allowsMultipleSelection`；取消或重复触发时安全结束回调，不新增权限说明。
- 键盘交互：`scrollView.keyboardDismissMode = .interactive` 支持下滑收起键盘。
- iOS 14.5+ 的附件下载（保存到 App 文档目录）。
- 可选后台轻量检查（默认关闭）：导航栏“后台”中手动开启后，注册 `BGTaskScheduler` 任务 `com.mathcoach.mobile.refresh`（最早 1 小时后，由系统按预算调度），使用 ephemeral 会话检查 `/_stcore/health`，超时 8 秒、无缓存与 Cookie；`Info.plist` 仅声明 `fetch` 后台模式与任务标识，不申请音频/定位/VoIP/通知等权限。
- 生命周期优化：切后台停止未完成加载并暂停媒体（iOS 15+），回前台仅在加载被中断时恢复；Web 内容进程被系统回收后自动恢复；过滤切后台取消加载产生的误报错误。

### iOS 未实现

- 麦克风/相机权限、WebRTC 与媒体采集权限回调（`requestMediaCapturePermissionFor`，可选语音追问在移动壳内不可用，手机浏览器访问时可授权麦克风；文字输入不受影响）。
- TestFlight / App Store 签名与上架（需要 Apple 开发者账号）。
- 常驻后台保活（iOS 不支持任意常驻；仅系统按预算调度的可选轻量健康检查）。
- 证书固定（certificate pinning）。

## 6. 图标

- Android：`app/src/main/res/mipmap-*`、`mipmap-anydpi-v26/33`、`drawable-*` 已包含。
- iOS：`MathCoachShell/Assets.xcassets/AppIcon.appiconset` 已包含 18 个槽位。
- 图标源文件、设计与再生成：`assets/branding/mathcoach-mascot/`，说明见 [应用图标文档](../docs/branding/app-icon.md)。

## 7. 安全边界

- 局域网只暴露 HTTPS 8443；Streamlit 仅在 `127.0.0.1:8501` 监听，明文不出本机回环。
- 移动壳拒绝 `http://`；Android release 与 iOS 均不信任用户安装的 CA。
- 自签名 CA 仅用于本机/可信局域网调试；正式发布应使用公网可信证书或在反向代理终止 TLS。
- 不要在公网暴露 Streamlit；当前没有账号体系，同一网络内的人可直接访问学习数据。
- AI Key 只应保存在服务端环境变量或 `secrets.local`，不要写进移动壳。
- 发布 APK 必须使用 release keystore；发布 iOS 必须使用 Apple 开发者签名。

## 8. 验证状态

| 项目 | 状态 |
|---|---|
| 图标资源 | 已接入，静态校验 42/42 |
| 证书生成与地址输出 | `--dry-run` 通过 |
| 本机 HTTPS 端到端 | 已通过：health / 首页 200，WebSocket 101 |
| Android 构建 | debug / release 均通过（SDK 35、AGP 8.7.3、Gradle 8.13） |
| Android APK 配置 | 清单确认 `usesCleartextTraffic=false`；网络安全配置 `cleartextTrafficPermitted=false`，debug 信任用户 CA |
| iOS 工程结构 | 已生成（XcodeGen 定义）；本地未编译（需 macOS + Xcode），已由 `macos-15-intel` CI 编译模拟器 Debug 版本并通过 Info.plist 校验 |
| 移动端 CI | GitHub Actions 已通过：Android shell 与 iOS shell 均 success（run `51553842027`） |
| 后台优化静态契约测试 | `tests/test_mobile_background.py` 6 passed；关联文档/工作流回归 18 passed |
| 后台优化 Android 构建 | 本机 `assembleDebug assembleRelease` 通过，`aapt2` 确认仅 `INTERNET` 权限且含非导出 `JobService` |
| 后台优化 iOS 构建 | CI `mobile-build.yml`（run `51594512764`）在 `macos-15-intel` 编译模拟器版本通过，并校验 `fetch` 后台声明与 ATS 默认策略 |
| 移动端适配静态契约与代理压缩测试 | `tests/test_mobile_adaptation.py` 11 passed（gzip/keep-alive/请求体/chunked/WebSocket 隧道/压缩缓存/壳静态契约） |
| 多机型浏览器适配测试 | `tests/test_mobile_adaptation_browser.py` 11 passed：320/360/375/390/414/430/768 与横屏 8 视口矩阵、390 触摸学习闭环与设置页、15/15 模式遍历、320px 关键页面（Chromium 设备模拟） |
| 移动端适配既有回归 | 视觉回归（含 390px 三张基线）、移动后台、主题、动效、兼容性与质量审计 54 passed |
| 移动端适配 Android 构建 | 本机 `assembleDebug assembleRelease` 通过；`aapt2` 确认仅 `INTERNET` 权限、`configChanges=0xda0`；release 未签名 |
| 移动端适配 iOS 构建 | **未执行**（本机 Windows 无 Xcode；新增文档选择器与键盘代码仅通过静态契约检查，需 macOS CI/真机编译） |
| 移动端性能（Slow 4G 模拟） | 经 gzip 代理首屏可交互 16,557 → 7,482 ms（−54.8%），传输字节 3,059,229 → 1,209,119 B（−60.5%），重复访问 856 B / 97 项命中缓存 |
| 72 小时真机后台测试 | **未执行**（方案、采集命令与报告模板见后台优化文档第 7 节） |
| 真机兼容性 | **未执行**（Android 8–16 / iOS 14–18 真机与 WebKit 均未验证） |

真机验证步骤与矩阵见 [兼容性测试报告](../docs/mobile/compatibility-test-report.md)；移动端适配规则、功能对齐与部署说明见 [移动端适配说明文档](../docs/mobile/adaptation-guide.md)；自动化结果、性能对比与真机补测清单见 [移动端适配测试验证报告](../docs/mobile/mobile-adaptation-test-report-2026-12-28.md)；后台运行机制、优化点与 72 小时真机测试方案见 [后台优化文档](../docs/mobile/background-optimization.md)。
