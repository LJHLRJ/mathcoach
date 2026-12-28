# MathCoach 移动端适配说明文档

- 文档日期：2026-12-28
- 适用版本：MathCoach v0.14.1 及之后（`main` 分支）
- 适用范围：手机浏览器、Android WebView 壳（`mobile/android`）、iOS WKWebView 壳（`mobile/ios`）
- 配套报告：[移动端适配测试验证报告（2026-12-28）](mobile-adaptation-test-report-2026-12-28.md)
- 相关文档：[移动壳说明](../../mobile/README.md) · [安装与信任指引](install-and-trust-guide.md) · [后台优化文档](background-optimization.md) · [图标兼容性测试报告](compatibility-test-report.md)

## 1. 目标与交付范围

本适配在**不复制一套独立前端**的前提下，让同一份 Streamlit 应用（`app.py` 与 `mathcoach/`）在 320px–768px 宽度的移动设备上完成响应式布局、触控交互、功能对齐与加载性能优化，并补齐移动壳长期缺失的文件选择上传能力。

| 目标 | 实现位置 | 验证方式 |
|---|---|---|
| 320px–768px 全响应式布局 | `mathcoach/ui/theme.py::THEME_CSS` | 8 个视口矩阵自动化 + 15 模式遍历 + 既有 390px 视觉基线 |
| 触控操作与尺寸规范 | `THEME_CSS` 粗指针/无悬停规则、`motion.py` 微交互 CSS | 浏览器实测按钮/输入框/选项高度与字号断言 |
| 桌面端功能完整对齐 | 同一 Streamlit 应用；Android/iOS 壳补文件选择；全部 15 模式与 4 页签可达 | 15 模式遍历、设置页文件上传控件、触摸学习闭环 |
| 移动网络加载性能 | `scripts/serve_mobile.py` gzip 压缩代理与压缩缓存 | 本地 HTTPS 代理探针、Slow 4G 节流对比 |
| 多机型兼容性验证 | `tests/test_mobile_adaptation_browser.py` 等 | Chromium 设备模拟矩阵；**真机与 WebKit 未执行**（见第 9 节） |
| 可部署代码与文档 | 源码、壳工程、测试、本说明与测试报告 | `pytest`、`ruff`、`compileall`、Android Gradle 构建 |

## 2. 架构与访问方式

```text
电脑：python scripts/serve_mobile.py
        ├─ Streamlit 仅监听 127.0.0.1:8501（明文不出回环）
        └─ 本地 TLS 代理 0.0.0.0:8443
              ├─ 文本类 HTTP 响应 gzip 压缩（带 ETag 的有界内存缓存）
              ├─ HTTP/1.1 keep-alive 与请求体转发
              └─ WebSocket / Upgrade 连接原始双向转发
手机：手机浏览器 或 MathCoach 移动壳（Android WebView / iOS WKWebView）
        └─ 通过 https://<电脑IP>:8443 加载同一份页面
```

- 所有页面、功能与数据仍在运行 Streamlit 的电脑上；手机端只保存服务器地址，不保存学习数据与 AI 密钥。
- 手机浏览器直接访问 `https://<电脑IP>:8443` 并信任本地 CA 后即可使用全部页面；移动壳在相同地址外补充原生下载、文件选择、后台轻量检查与生命周期管理。
- 局域网代理没有账号鉴权，仅限可信局域网使用，不要映射到公网。

## 3. 响应式布局适配

### 3.1 断点与规则

所有样式均为 `THEME_CSS` 内的常量 CSS，不拼接外部输入、不加载外部字体或脚本。

| 条件 | 关键规则 | 作用 |
|---|---|---|
| 基础 | `html { -webkit-text-size-adjust: 100%; text-size-adjust: 100%; }`；交互元素 `touch-action: manipulation` | 禁止 iOS 横屏自动放大文字；消除移动端 300ms 点击延迟与双击缩放误触 |
| `max-width: 768px` | 主容器左右内边距 `.75rem`；横向块自动换行、列宽 100%；按钮最小高度 `2.75rem`；输入框字号 `16px`；表格/代码/Plotly/DataFrame/上传区 `max-width: 100%` 与横向滚动；块与列 `min-width: 0` | 手机与竖屏平板单列堆叠，长内容不撑破视口 |
| `max-width: 360px` | 主容器左右内边距 `.5rem`；横向间距 `.5rem`；`h1 2rem`、`h2 1.6rem`、`h3 1.4rem`、指标值 `1.5rem`；页签与按钮内边距收紧；全部 Streamlit 按钮最小高度 `2.75rem` | 320px 小屏不挤压标题、按钮不换行溢出 |
| `pointer: coarse` | 按钮/页签/折叠标题最小高度 `2.75rem`；头部图标按钮最小宽度与高度 `2.75rem`；选择框与文本输入最小高度 `2.75rem`；输入类字号 `16px`；勾选/单选/开关标签最小高度 `2.75rem` 并垂直居中；自定义点击高亮 | 触摸设备触控目标不小于 44×44px，避免 iOS 聚焦输入框时页面缩放 |
| `hover: none` | 取消按钮 `translateY(-1px)` 与悬停阴影（`theme.py` 与 `motion.py` 微交互 CSS 同步） | 避免触摸后悬停态“粘住”不消失 |
| `max-width: 768px and pointer: coarse` | 左右内边距 `max(.75rem, env(safe-area-inset-left/right))`；底部 `max(1.5rem, env(safe-area-inset-bottom))`；侧栏左侧与头部顶部安全区 | 刘海屏、圆角屏与底部指示条不遮挡内容 |
| `max-width: 360px and pointer: coarse` | 左右内边距 `max(.5rem, env(safe-area-inset-left/right))` | 320px 小屏叠加安全区后仍保留足够内容宽度 |
| `max-width: 768px and orientation: landscape and max-height: 500px` | 主容器顶部内边距 `.5rem`；`h1 1.75rem` | 手机横屏首屏可见区域更大 |

### 3.2 溢出保护

- 所有功能页统一由同一主容器渲染，手机端不再出现主容器级横向滚动。
- Markdown 表格与 `st.table` 在窄屏改为块级容器并横向滚动；`pre` 代码块最大宽度 100% 且横向滚动；`img`、Plotly 图表、DataFrame、Vega-Lite、文件上传区限制在容器宽度内。
- 侧栏展开后宽度由 Streamlit 自适应（320px 视口实测 288px，360px 及以上 300px），不超出视口；收起时侧栏整体平移出屏幕左侧，不计入横向溢出。
- 既有 390×844 桌面指针视觉回归基线（`first_screen_390`、`sidebar_390`、`exam_config_390`）保持不变：新增规则限定在 `≤360px`、`pointer: coarse`、`hover: none` 或非布局属性，不影响原 390px 桌面指针渲染。

### 3.3 页面结构适配

- 主区域四个页签（当前任务 / 学习档案 / 错题本 / 设置）按需渲染：只有当前打开的页签执行页面代码，减少移动端单次重跑耗时与网络负载。
- 侧栏“学习 / 复习 / 工具”分组只渲染当前展开分组内的按钮；收起分组不生成按钮节点。
- 页面标题、卡片、指标行、表单在窄屏均按单列排列，指标行换行后保持可读。

## 4. 触控交互适配

| 交互元素 | 移动端规格 | 实现 |
|---|---|---|
| 主/次按钮、表单提交、下载按钮、链接按钮 | 最小高度 44px（`2.75rem`）；头部图标按钮最小 44×44px | `[data-testid^="stBaseButton"]`、`stExpandSidebarButton`、`stMainMenuButton`、`stSidebarCollapseButton` |
| 页签 | 最小高度 44px | `[data-testid="stTab"]` |
| 展开/折叠标题 | 最小高度 44px，内容垂直居中 | `[data-testid="stExpander"] summary` |
| 文本/密码/数字/搜索/邮箱/网址/电话输入框、文本域、下拉选择框 | 最小高度 44px，字号不小于 16px | `input[type=...]`、`textarea`、`[data-baseweb="select"] > div` |
| 复选框、单选框、开关 | 标签可点区域最小高度 44px | `[data-testid="stCheckbox/stRadio/stToggle"] label` |
| 点击反馈 | `touch-action: manipulation`；淡蓝色点击高亮 `rgba(79,139,249,.16)`；无悬停上移与阴影 | 基础规则 + `(hover: none)` |
| 键盘 | Android 清单 `windowSoftInputMode="adjustResize"`；iOS `scrollView.keyboardDismissMode = .interactive` | 壳工程 |
| 横竖屏切换 | Android `configChanges` 增加 `screenLayout|smallestScreenSize`，旋转不重建 Activity、不丢会话；iOS 支持横竖屏 | 壳工程 |
| 文字缩放 | `-webkit-text-size-adjust: 100%` 防止 iOS 横屏字号膨胀；保留系统缩放与页面双指缩放可访问性 | `THEME_CSS` |

## 5. 桌面端功能对齐矩阵

移动壳与手机浏览器加载的是同一份 Streamlit 应用，因此除下表标注的原生能力外，所有功能模块、业务规则、离线模板、AI 可选增强与数据存储逻辑与桌面端一致。

| 功能模块 | 手机浏览器 | Android 壳 | iOS 壳 | 说明 |
|---|---|---|---|---|
| 陪练主闭环（目标确认→讲解→小测→提示阶梯→收据） | 支持 | 支持 | 支持 | 触摸流程自动化覆盖 |
| 先学后做 / 知识点浏览（搜索、筛选、收藏） | 支持 | 支持 | 支持 | 侧栏分组与模式切换 |
| 按年级 | 支持 | 支持 | 支持 | 与桌面同页面 |
| AI 出题与 AI 提示/答疑 | 支持 | 支持 | 支持 | 在线增强需在服务端配置密钥 |
| 模拟考试（组卷、计时、交卷报告、刷新恢复） | 支持 | 支持 | 支持 | 390px 与 320px 无溢出 |
| 每日挑战 / 挑战赛 | 支持 | 支持 | 支持 | 与桌面同页面 |
| 智能复习包 / 错题变式 / 错题本 | 支持 | 支持 | 支持 | 与桌面同页面 |
| 学习路径 / 周报 / 仪表盘 / 可解释报告 | 支持 | 支持 | 支持 | 390px 全模式遍历通过 |
| 智能练习册 / 可打印练习单 | 支持 | 支持 | 支持 | 与桌面同页面 |
| 导出学习包 / 设置页导出 | 支持 | 支持 | 支持 | 导出路径为服务端电脑路径 |
| 设置页全部区块（外观、声音、AI、备份恢复、安全自检、运行优化、本地模型） | 支持 | 支持 | 支持 | 设置页无溢出，输入框 16px |
| 备份生成 `.mcbak` 下载 | 支持 | 支持（系统下载管理器） | 支持（iOS 14.5+ 文档目录） | 与桌面同页面 |
| 从 `.mcbak` 恢复（文件选择上传） | 支持（浏览器文件选择） | **新增支持**（系统文档选择器，无需存储权限） | **新增支持**（`UIDocumentPickerViewController`，复制到沙盒） | Android `onShowFileChooser` / iOS `runOpenPanelWith` |
| 离线本地 AI 模型管理 | 支持 | 支持 | 支持 | 默认关闭；模型文件在服务端电脑 |
| 可选语音追问（`faster_whisper` 已安装时） | 支持（浏览器授权麦克风） | **不支持**（不申请 `RECORD_AUDIO`） | **不支持**（不申请麦克风权限） | 移动壳保持最小权限；文字输入始终可用 |
| 相机拍照上传 | 不适用 | 不支持 | 不支持 | 应用无相机业务入口 |

说明：

- Android 清单仍只声明 `android.permission.INTERNET`；文件选择使用 Storage Access Framework（`ACTION_OPEN_DOCUMENT` / `createIntent`），不新增存储或相机权限。`setAllowFileAccess(false)` 保持关闭，仅为读取系统选择器返回的 `content://` 地址开启 `setAllowContentAccess(true)`。
- iOS `Info.plist` 未新增权限说明与 ATS 放行；文档选择器以 `asCopy: true` 返回应用沙盒内临时副本。
- 语音追问仅在服务端安装 `faster-whisper` 时显示；移动壳未实现麦克风采集与 `onPermissionRequest`，属于已披露的能力边界，不是本次回归缺陷。

## 6. 移动壳适配说明

### 6.1 Android（`mobile/android`）

- `MainActivity.java`
  - `WebChromeClient.onShowFileChooser` 保存 `ValueCallback<Uri[]>`，优先调用 `FileChooserParams.createIntent()`，异常或空 Intent 时回退 `ACTION_OPEN_DOCUMENT` + `CATEGORY_OPENABLE` + `*/*`，多选模式附加 `EXTRA_ALLOW_MULTIPLE`。
  - `onActivityResult` 使用 `FileChooserParams.parseResult(resultCode, data)` 返回结果并清空回调；无可用选择器时回调 `null` 并提示“未找到可用的文件选择器”。
  - 设置 `setAllowContentAccess(true)`、保持 `setAllowFileAccess(false)`、`MIXED_CONTENT_NEVER_ALLOW`、HTTPS-only 导航与下载管理器不变。
- `AndroidManifest.xml`：`MainActivity` 的 `configChanges` 为 `orientation|screenSize|screenLayout|smallestScreenSize|keyboardHidden`，`windowSoftInputMode="adjustResize"`；权限仍仅 `INTERNET`，后台 `JobService` 非导出。
- `res/values/strings.xml`：新增 `file_picker_unavailable`。
- 构建：`gradlew.bat assembleDebug assembleRelease`（本机验证通过，release 未签名）；产物位于 `app/build/outputs/apk/`，仓库不包含编译产物。

### 6.2 iOS（`mobile/ios`）

- `WebViewController.swift`
  - 实现 `WKUIDelegate.webView(_:runOpenPanelWith:initiatedByFrame:completionHandler:)`，使用 `UIDocumentPickerViewController(forOpeningContentTypes: [.item], asCopy: true)`，按 `parameters.allowsMultipleSelection` 支持多选。
  - 通过 `UIDocumentPickerDelegate` 的 `didPickDocumentsAt` 与 `documentPickerWasCancelled` 回传结果；重复触发时先以 `nil` 结束上一个回调。
  - `scrollView.keyboardDismissMode = .interactive`，支持下滑收起键盘。
  - 新增 `import UniformTypeIdentifiers`（iOS 14.0+）。
- `Info.plist` 与后台策略未变：无 `NSAppTransportSecurity`，仅 `fetch` 后台模式与 `com.mathcoach.mobile.refresh` 标识。
- 构建：需 macOS + XcodeGen，或使用 `.github/workflows/mobile-build.yml` 的 macOS CI；本机 Windows 未编译 iOS 壳。

## 7. 加载性能优化

### 7.1 HTTPS 代理压缩（`scripts/serve_mobile.py`）

原代理只做 TLS 终止与原始 TCP 双向转发，Streamlit 静态资源与页面全部以 `identity`（未压缩）传输。本次改为 HTTP 感知代理，并对协议升级连接保持原始转发：

- **压缩范围**：状态 200、非 HEAD、非 Range、无 `Content-Encoding`、无 `Cache-Control: no-transform`，媒体类型为 `text/*`（排除 `text/event-stream`）、`application/javascript`、`application/x-javascript`、`application/json`、`application/manifest+json`、`application/xml`、`application/xhtml+xml`、`image/svg+xml`；长度 512 字节至 16 MiB。
- **压缩方式**：gzip 级别 6；仅当压缩后更小才替换响应体；同步 `Content-Length`、`Content-Encoding: gzip`、`Vary: Accept-Encoding`；移除 `Accept-Ranges` 并把强 `ETag` 降级为弱校验 `W/...`。
- **压缩缓存**：按 `ETag + Content-Type + 长度` 缓存已压缩结果，最多 128 条、总大小 32 MiB，先进先出淘汰；静态资源带内容哈希与 `immutable` 缓存头，重复访问与多设备首次访问不再重复压缩。
- **连接与协议**：客户端连接支持 HTTP/1.1 keep-alive；请求体支持 `Content-Length` 与 `Transfer-Encoding: chunked`；处理 `Expect: 100-continue`；无长度或 chunked 响应原样流式转发后关闭连接；WebSocket 等 `Upgrade` 请求在读取请求头后进入原始双向转发，不经过 HTTP 压缩逻辑。
- **安全边界**：仍只监听局域网 TLS 端口，上游固定连接 `127.0.0.1`；不修改 Streamlit 响应中的缓存与内容安全策略；不记录请求体或学习数据。

### 7.2 实测对比（单机探针，2026-12-28）

测试方式：同一台电脑启动 Streamlit 与代理，Playwright 移动上下文访问；Slow 4G 通过 CDP `Network.emulateNetworkConditions`（150ms RTT、下行 1.6 Mbps、上行 750 kbps）。数值来自浏览器 Resource Timing，单机测量存在波动，不作为 CI 硬阈值。

| 指标（390×844，首次访问） | 直连 Streamlit | 经 gzip 代理 | 变化 |
|---|---|---|---|
| 资源请求数 | 99 | 99 | 不变 |
| 传输字节 | 3,059,229 B | 1,209,119 B | **−60.5%** |
| JS 传输字节（93 项） | 2,410,564 B | 634,551 B | **−73.7%** |
| CSS 传输字节（1 项） | 27,689 B | 7,984 B | **−71.2%** |
| 字体传输字节（2 项） | 545,528 B | 545,528 B | 不变（woff2 已压缩） |
| 响应编码（Slow 4G，100 个响应） | 100 identity | 78 gzip / 22 identity | 文本类全部 gzip |

| Slow 4G 指标（390×844，首次访问） | 直连 Streamlit | 经 gzip 代理 | 变化 |
|---|---|---|---|
| 首屏可交互（等待目标确认文本） | 16,557 ms | 7,482 ms | **−54.8%** |
| First Contentful Paint | 12,624 ms | 4,824 ms | **−61.8%** |
| DOMContentLoaded | 12,206 ms | 4,370 ms | **−64.2%** |
| load 事件 | 16,514 ms | 7,439 ms | **−55.0%** |

| 重复访问（390×844，经代理刷新） | 数值 |
|---|---|
| 资源请求数 | 99 |
| 命中浏览器缓存（transferSize = 0） | 97 / 99（JS 93、CSS 1、字体 2 与部分其他资源） |
| 传输字节 | 856 B（仅动态 HTML/配置/健康检查等） |
| 首屏可交互 | 856 ms（本机回环） |

- 本机回环下代理首次加载约 800–1,300 ms，与直连 670–1,180 ms 处于同一量级（差异来自 TLS 握手、压缩与单机调度波动）；在带宽受限的移动网络下压缩收益显著。
- Streamlit 静态资源自带 `Cache-Control: public, immutable, max-age=31536000`，代理完整保留该头；页面 HTML 与 `/_stcore/*` 仍为 `no-cache`，升级后不会读到旧页面。
- 首屏之外，侧栏分组与主区域页签均为按需渲染，未展开分组与未打开页签不产生对应组件请求。

## 8. 部署与上线步骤

1. **电脑端启动服务**

   ```bash
   pip install -r requirements.txt
   pip install -r requirements-mobile.txt   # 首次生成证书需要 cryptography
   python scripts/serve_mobile.py           # 默认 HTTPS 8443 -> 127.0.0.1:8501
   ```

   - 多网卡/离线局域网用 `--extra-host <IP或主机名>` 写入证书 SAN；`--dry-run` 只生成证书并打印地址。
   - 控制台会提示文本类响应自动 gzip 压缩、WebSocket 保持原始转发。

2. **手机信任本地 CA**
   - Android：安装 `mobile/certs/ca.crt` 为 CA 证书；仅 debug 构建信任用户 CA，release 构建只信任系统 CA。
   - iOS：安装描述文件并在“证书信任设置”中开启完全信任。

3. **访问**
   - 手机浏览器直接打开 `https://<电脑IP>:8443`。
   - Android 壳：`cd mobile/android && gradlew.bat assembleDebug`（或 Android Studio 构建），安装 APK 后填写服务器地址；release 发布需使用正式 keystore 与公网可信证书。
   - iOS 壳：`cd mobile/ios && xcodegen generate` 后用 Xcode 打开工程签名运行，或使用 `mobile-build.yml` 的 macOS CI 构建模拟器版本；正式 IPA 需 Apple 开发者签名。

4. **上线前检查**
   - 确认未把 8443 映射到公网；Streamlit 仍只监听 `127.0.0.1`。
   - 确认 release 证书为公网可信证书或反向代理终止 TLS；不要把“信任用户 CA”带进 release。
   - 按测试报告第 6 节在至少一台 Android 与一台 iOS 真机上补测文件上传、旋转、键盘与触控尺寸。

## 9. 已知限制与未验证项

1. **真机测试未执行**：本机为 Windows，无 Android/iOS 真机。已执行的是 Chromium 149 设备模拟（`is_mobile`、`has_touch`、Android/iOS UA、320–768px 与横屏视口）与 Android SDK 35 编译；不能等同于 Android 8–16 / iOS 14–18 真机验证。
2. **WebKit/Safari 引擎未验证**：自动化使用 Chromium 内核；iOS WKWebView 与 Safari 的 `env(safe-area-inset-*)`、`-webkit-text-size-adjust`、`-webkit-tap-highlight-color` 与虚拟键盘行为需真机确认。
3. **iOS 壳未在本机编译**：需 macOS + Xcode；新增 `runOpenPanelWith`、`UIDocumentPickerDelegate`、`UniformTypeIdentifiers` 尚未经 Xcode 编译与 CI 运行验证（本机仅做静态契约测试）。
4. **文件选择器真机交互未人工验证**：Android/iOS 壳的 `onShowFileChooser` / `runOpenPanelWith` 已通过静态契约与 Android 编译；真机系统选择器与 `.mcbak` 上传恢复链路需按第 6 节清单补测。
5. **麦克风/相机**：移动壳不申请 `RECORD_AUDIO`、麦克风或相机权限，不实现 WebRTC 与 `onPermissionRequest`；可选语音追问仅支持手机浏览器（HTTPS + 浏览器麦克风授权）与桌面端。
6. **后台与签名**：72 小时真机后台测试仍未执行（方案见 [后台优化文档](background-optimization.md) 第 7 节）；仓库不提供已签名 APK/IPA，release APK 未签名、iOS 无签名 IPA。
7. **性能探针口径**：前后对比为单机临时库与 Chromium 设备模拟的测量结果，未覆盖真实运营商网络、弱网抖动、低端真机 CPU 压缩/解码耗时；代理压缩缓存仅保存在当前进程内存，重启后首次访问会重新压缩一次。
8. **其他既有边界**：Streamlit 无登录鉴权，仅限可信局域网；本地模型推理依赖服务端环境；`.mcbak` 恢复仍需输入 `RESTORE` 确认。

## 10. 回归测试与维护

```bash
# 移动端静态契约、代理压缩与缓存回归
.venv\Scripts\python.exe -m pytest tests/test_mobile_adaptation.py -q

# 多机型浏览器矩阵、触摸闭环、15 模式遍历（缺少浏览器时自动跳过）
.venv\Scripts\python.exe -m pytest tests/test_mobile_adaptation_browser.py -q

# 既有 390px 视觉基线与移动后台契约
.venv\Scripts\python.exe -m pytest tests/test_visual_regression.py tests/test_mobile_background.py -q

# 代码质量
.venv\Scripts\python.exe -m ruff check .
.venv\Scripts\python.exe -m compileall -q mathcoach scripts app.py
```

维护约定：

- 修改 `THEME_CSS` 时同步检查 `tests/test_mobile_adaptation.py::test_theme_css_covers_mobile_breakpoints_and_touch_rules` 与 `tests/test_visual_regression.py` 的 390px 基线；新增移动端布局规则应限定在 `≤768px`、`≤360px`、`pointer: coarse`、`hover: none` 或非布局属性，避免影响桌面视觉基线。
- 修改 `scripts/serve_mobile.py` 代理逻辑时同步检查压缩判定、缓存淘汰、keep-alive、请求体转发与 WebSocket 隧道用例；不得在代理中记录请求体、Cookie 或学习数据。
- 调整移动壳原生能力时同步更新 `tests/test_mobile_adaptation.py` 静态契约与 [mobile/README.md](../../mobile/README.md)；新增 Android 权限会破坏现有最小权限契约，需先评估安全与合规影响。
- 真机补测完成后，在 [移动端适配测试验证报告](mobile-adaptation-test-report-2026-12-28.md) 第 4、5 节回填设备型号、系统版本与结果，不填写未实际执行的结论。
