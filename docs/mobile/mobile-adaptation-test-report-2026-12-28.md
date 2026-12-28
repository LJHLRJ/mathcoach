# MathCoach 移动端适配测试验证报告

- 报告日期：2026-12-28
- 测试对象：MathCoach v0.14.1 工作区（移动端响应式布局、触控交互、功能对齐、gzip 代理与壳文件选择改动；随 v0.14.2 发布）
- 配套文档：[移动端适配说明文档](adaptation-guide.md) · [移动壳说明](../../mobile/README.md) · [后台优化文档](background-optimization.md) · [图标兼容性测试报告](compatibility-test-report.md)

## 0. 结论摘要

| 项目 | 结果 |
|---|---|
| 静态契约与代理测试（`tests/test_mobile_adaptation.py`） | **11 passed** |
| 多机型浏览器适配测试（`tests/test_mobile_adaptation_browser.py`） | **11 passed**（8 视口矩阵 + 触摸闭环 + 15 模式遍历 + 320px 关键页面） |
| 既有视觉回归、移动后台、主题、动效、兼容性与质量审计回归 | **54 passed**（含 390px 三张视觉基线比对） |
| 全量 `MATHCOACH_CONTENT_STRICT=1 pytest -q` | **1278 passed, 8 skipped**（1276.56s；基线 1256 passed, 8 skipped，新增 22 项移动端适配用例） |
| Android 构建（SDK 35 / AGP 8.7.3 / Gradle 8.13） | debug 与 release 均编译通过；release 未签名；`aapt2` 确认仅 `INTERNET` 权限、`configChanges=0xda0` |
| iOS 构建 | **未执行**（本机 Windows 无 Xcode；仅静态契约检查通过，需 macOS CI 或真机编译） |
| 移动网络性能（Slow 4G 节流，390×844） | 首屏可交互 16,557 → 7,482 ms（−54.8%）；传输字节 3,059,229 → 1,209,119 B（−60.5%）；重复访问 856 B / 97 项命中缓存 |
| Android / iOS 真机测试 | **未执行**（无真机；第 4、5 节如实列出） |
| 结论 | 代码、自动化回归与文档满足交付条件；真机、WebKit 引擎与 iOS 壳编译属于上线前必须补测项，本报告不将其记为通过 |

## 1. 测试环境与方法

| 项目 | 内容 |
|---|---|
| 操作系统 | Windows 11（中文路径 `d:\测试\mathcoach`） |
| Python / 依赖 | Python 3.14.7（`.venv`）、Streamlit 1.67.0、pytest 9.2.0、ruff 0.17.8、Playwright 1.61.0 |
| 浏览器 | Playwright 自带 Chromium 149.0.7827.55（本机未安装系统 Chrome，按既有回退链使用 `channel=None`） |
| 设备模拟方式 | Playwright `new_context(viewport=..., device_scale_factor=..., is_mobile=True, has_touch=True, user_agent=..., locale="zh-CN", reduced_motion="reduce")` |
| Android 构建 | Android SDK Platform 35、Build-Tools 35、AGP 8.7.3、Gradle 8.13、JDK 17 |
| 数据隔离 | 每次测试模块使用临时 SQLite 主库与 7 个旁路库；测试前清理 `active_session` 与 `recent_usage` |
| 性能采集 | 同一电脑启动 Streamlit 与移动 TLS 代理；浏览器 Resource Timing + CDP `Network.emulateNetworkConditions`（150ms RTT、下行 1.6 Mbps、上行 750 kbps） |

方法边界：

- 设备矩阵为 **Chromium 内核 + 移动视口/触摸/UA 模拟**，不是 Android/iOS 真机，也不是 WebKit/Safari 内核。
- Android UA 使用 Pixel 7 / Android 13，iOS UA 使用 iPhone iOS 17；UA 仅影响页面识别，不改变系统 WebView 渲染引擎差异。
- 性能数据为单机临时库测量，存在调度波动，不作为 CI 硬阈值；结论以同条件前后对比为准。

## 2. 自动化测试结果

### 2.1 静态契约与代理测试（11 passed）

命令：`.venv\Scripts\python.exe -m pytest tests/test_mobile_adaptation.py -q` → `11 passed in 11.74s`。

| 用例 | 验证内容 | 结果 |
|---|---|---|
| `test_theme_css_covers_mobile_breakpoints_and_touch_rules` | `THEME_CSS` 包含 768px/360px 断点、粗指针、无悬停、横屏、四向安全区、`touch-action: manipulation`、`-webkit-text-size-adjust: 100%`、44px 最小高度、16px 输入字号、横向滚动保护与点击高亮；无脚本与外部 URL | 通过 |
| `test_motion_css_disables_sticky_hover_on_touch_devices` | 微交互 CSS 含 `(hover: none)` 取消上移/阴影并保留减少动效 | 通过 |
| `test_android_shell_supports_file_chooser_and_layout_changes` | `MainActivity.java` 含 `onShowFileChooser`、`FileChooserParams.parseResult`、`onActivityResult`、`ACTION_OPEN_DOCUMENT`、`EXTRA_ALLOW_MULTIPLE`、`setAllowContentAccess(true)`、`setAllowFileAccess(false)`；清单权限仅 `INTERNET`；`configChanges` 含 `screenLayout`/`smallestScreenSize`；`adjustResize`；字符串资源存在 | 通过 |
| `test_ios_shell_supports_file_chooser_and_keyboard_dismiss` | `WebViewController.swift` 含 `UniformTypeIdentifiers`、`runOpenPanelWith`、`UIDocumentPickerViewController(forOpeningContentTypes: [.item], asCopy: true)`、多选、代理回调、`keyboardDismissMode = .interactive`；`Info.plist` 无 ATS 放行且仅 `fetch` 后台模式 | 通过 |
| `test_accepts_gzip_parsing_handles_quality_and_wildcards` | `Accept-Encoding` 的 q 值、通配符与 `q=0` 拒绝 | 通过 |
| `test_prepare_response_headers_compression_decisions` | HEAD/304/Range/`no-transform`/已编码/二进制不压缩；JS + gzip 接受时压缩并加 `Vary: Accept-Encoding` 与 keep-alive | 通过 |
| `test_apply_compression_updates_length_etag_and_encoding` | gzip 解压往返一致；`Content-Length`、`Content-Encoding: gzip`、弱 `ETag`、移除 `Accept-Ranges` | 通过 |
| `test_compression_cache_reuses_result_and_evicts` | 相同缓存键仅压缩一次；超出条目上限淘汰最旧项并正确维护字节计数 | 通过 |
| `test_proxy_compresses_text_keeps_identity_and_reuses_connection` | 经真实 TLS 代理：JS 返回 gzip 且可解压；同连接继续请求 identity 文本、二进制、小文本与 Range 206 均正确 | 通过 |
| `test_proxy_forwards_request_body_and_streams_chunked_response` | POST 请求体完整转发；chunked 响应流式转发后连接关闭 | 通过 |
| `test_proxy_tunnels_protocol_upgrade_raw_bytes` | `Upgrade: websocket` 返回 101 后原始字节双向回显 | 通过 |

### 2.2 多机型浏览器适配测试（11 passed）

命令：`.venv\Scripts\python.exe -m pytest tests/test_mobile_adaptation_browser.py -q` → `11 passed in 89.54s`。

#### 2.2.1 视口矩阵（8 passed）

每个视口验证：首屏渲染正常、`(pointer: coarse)` 命中、可见 Streamlit 按钮/页签/头部图标按钮高度不小于 44px（图标按钮宽度同样不小于 44px）、可见文本/数字/密码输入与文本域字号不小于 16px 且高度不小于 44px、文档与主容器无横向溢出、点击展开侧栏后仍无溢出且侧栏不超出视口。

| 参数化用例 | 视口（宽×高） | DPR | UA | 结果 |
|---|---|---|---|---|
| `320-small-android` | 320×568 | 2 | Android 13 Pixel 7 | 通过 |
| `360-android` | 360×740 | 2 | Android 13 Pixel 7 | 通过 |
| `375-iphone-se` | 375×667 | 2 | iPhone iOS 17 | 通过 |
| `390-iphone` | 390×844 | 3 | iPhone iOS 17 | 通过 |
| `414-iphone` | 414×896 | 3 | iPhone iOS 17 | 通过 |
| `430-promax` | 430×932 | 3 | iPhone iOS 17 | 通过 |
| `768-tablet` | 768×1024 | 2 | iPhone iOS 17 | 通过 |
| `844-landscape` | 844×390 | 3 | iPhone iOS 17 | 通过 |

#### 2.2.2 触摸学习闭环与设置页（1 passed）

390×844 触摸上下文：

1. 点击目标输入框并填写“搞懂度量空间”，触摸“确认目标”→ 出现“讲解 · 度量空间”。
2. 触摸“开始小测”→ 等待“提交答案”与选项渲染；断言单选标签高度均不小于 44px；触摸“三角不等式”选项并触摸“提交答案”→ 出现“收据已生成”，无 `stException`、无横向溢出。
3. 触摸“设置”页签 → 出现“离线本地 AI 模型（默认关闭）”；断言存在“备份与恢复”与文件上传控件（`stFileUploader`）；断言所有可见文本类输入框字号不小于 16px、高度不小于 44px，复选框/单选框/开关标签高度不小于 44px；无异常、无溢出。
4. 依次触摸“学习档案”“错题本”页签 → 分别出现“学习仪表盘”“错题本”，无异常、无溢出。

#### 2.2.3 全模式遍历（1 passed）

390×844 下通过侧栏“功能”下拉框依次切换到全部 15 个模式，等待对应标记出现后断言无 `stException` 且无横向溢出，15/15 通过：

| 模式 | 页面标记 | 结果 |
|---|---|---|
| 陪练 | 目标确认 · 度量空间 | 通过 |
| 先学后做 | 知识点浏览 | 通过 |
| 按年级 | 按年级 | 通过 |
| AI 出题 | AI 出题 | 通过 |
| 模拟考试 | 模拟考试 | 通过 |
| 每日挑战 | 每日挑战 · 5 分钟 | 通过 |
| 挑战赛 | 挑战赛 · 10 题 5 分钟 | 通过 |
| 智能复习包 | 智能复习包 · 15 分钟 5 题 | 通过 |
| 错题变式 | 错题变式 | 通过 |
| 学习路径 | 学习路径 | 通过 |
| 周报 | 学习周报 · 最近 7 天 | 通过 |
| 仪表盘 | 学习仪表盘 | 通过 |
| 智能练习册 | 智能练习册 | 通过 |
| 可打印练习单 | 可打印练习单 | 通过 |
| 导出学习包 | 导出学习包 | 通过 |

#### 2.2.4 320px 小屏关键页面（1 passed）

320×568 下依次验证模拟考试、先学后做（知识点浏览）、仪表盘与设置页：页面标记出现、无 `stException`、无横向溢出；首次运行失败原因为侧栏保持展开遮挡主区域页签，测试在切换主区域页签前先触摸收起侧栏后通过。

### 2.3 既有回归（54 passed）

命令：`.venv\Scripts\python.exe -m pytest tests/test_visual_regression.py tests/test_mobile_background.py tests/test_ui_theme_constants.py tests/test_motion_celebration.py tests/test_compatibility_patches.py tests/test_quality_audit_fixes.py -q` → `54 passed in 63.74s`。

- `tests/test_visual_regression.py`：2 passed，包含 `first_screen_390`、`sidebar_390`、`exam_config_390` 三张 390px 视觉基线比对；新增 CSS 未改变桌面指针下 390px 渲染。
- `tests/test_mobile_background.py`：6 passed，Android 清单权限最小集、后台 `JobService`、iOS `fetch` 后台模式与文档契约保持。
- 其余主题常量、动效、跨环境兼容与质量审计用例全部通过。

### 2.4 全量回归

- 命令：`$env:MATHCOACH_CONTENT_STRICT = "1"; .venv\Scripts\python.exe -m pytest -q`
- 结果：**1278 passed, 8 skipped in 1276.56s（0:21:16）**；上一轮基线为 1256 passed, 8 skipped，本轮新增 22 项移动端适配用例（11 项静态/代理 + 11 项浏览器），数量与结果一致。
- 本次全量运行期间本机同时存在其他高负载进程（测试耗时明显高于空闲基线），但无失败用例；8 项跳过为既有的平台/依赖条件跳过。
- 代码质量：`.venv\Scripts\python.exe -m ruff check .` → `All checks passed!`；`.venv\Scripts\python.exe -m compileall -q mathcoach scripts app.py` 通过；`git diff --check` 无空白错误；新增 Python 行（1760 行）禁用措辞与待办标记扫描 0 命中。
- 未修改任何既有测试文件，仅新增 `tests/test_mobile_adaptation.py` 与 `tests/test_mobile_adaptation_browser.py`。

## 3. 性能测试结果

### 3.1 首次加载传输量（390×844，经代理与直连对比）

| 资源类型 | 直连传输字节 | 经 gzip 代理传输字节 | 降幅 |
|---|---|---|---|
| JS（93 项） | 2,410,564 | 634,551 | −73.7% |
| CSS（1 项） | 27,689 | 7,984 | −71.2% |
| 字体（2 项，woff2） | 545,528 | 545,528 | 0%（已压缩格式不重复压缩） |
| 其他（3 项） | 75,448 | 21,056 | −72.1% |
| **合计（99 个资源请求）** | **3,059,229** | **1,209,119** | **−60.5%** |

- 改动前探针（2026-12-28 基线）：5 个视口下 99 个请求、3,059,229 B、全部响应 `content-encoding: identity`。
- 改动后经代理：Slow 4G 节流下 100 个响应中 78 个 `gzip`、22 个 `identity`（小响应、woff2 字体、健康检查等不压缩）；解压后内容与直连一致（代理集成测试逐字节断言）。

### 3.2 Slow 4G 节流对比（390×844，首次访问）

| 指标 | 直连 Streamlit | 经 gzip 代理 | 变化 |
|---|---|---|---|
| 首屏可交互（等待“目标确认 · 度量空间”） | 16,557 ms | 7,482 ms | **−54.8%** |
| First Contentful Paint | 12,624 ms | 4,824 ms | **−61.8%** |
| DOMContentLoaded | 12,206 ms | 4,370 ms | **−64.2%** |
| load 事件 | 16,514 ms | 7,439 ms | **−55.0%** |
| 传输字节 | 3,059,229 B | 1,209,119 B | **−60.5%** |

### 3.3 重复访问与缓存

| 指标（390×844，经代理刷新） | 数值 |
|---|---|
| 资源请求数 | 99 |
| 命中浏览器缓存（`transferSize = 0`） | 97（JS 93、CSS 1、字体 2 及其他资源中的缓存项） |
| 传输字节 | 856 B |
| 首屏可交互 | 856 ms（本机回环） |
| DCL / load | 31 ms / 31 ms |

- 静态资源保留 Streamlit 自带的 `Cache-Control: public, immutable, max-age=31536000`，版本升级通过哈希文件名更新。
- 代理进程内压缩缓存最多 128 条 / 32 MiB，键为 `ETag + Content-Type + 长度`，相同静态资源跨连接与跨设备复用压缩结果。
- 本机回环下经代理首次加载约 800–1,328 ms，直连约 669–1,179 ms，处于同一量级；代理主要收益体现在带宽受限链路与重复访问。

## 4. 多机型兼容性矩阵

### 4.1 已执行（Chromium 设备模拟）

| 设备/视口 | 宽度范围 | 首屏与侧栏 | 触控尺寸 | 关键页面/模式 | 结果 |
|---|---|---|---|---|---|
| 小屏 Android（320×568） | 320px | 无溢出、侧栏 288px 不超出 | 按钮/输入 ≥44px、字号 ≥16px | 模拟考试/知识点浏览/仪表盘/设置无溢出 | 通过 |
| Android（360×740） | 360px | 无溢出、侧栏 300px | 同上 | 首屏与侧栏 | 通过 |
| iPhone SE（375×667） | 375px | 无溢出 | 同上 | 首屏与侧栏 | 通过 |
| iPhone（390×844） | 390px | 无溢出 | 同上 | 15/15 模式、触摸学习闭环、设置页、四页签 | 通过 |
| iPhone（414×896） | 414px | 无溢出 | 同上 | 首屏与侧栏 | 通过 |
| iPhone Pro Max（430×932） | 430px | 无溢出 | 同上 | 首屏与侧栏 | 通过 |
| 平板/大屏（768×1024） | 768px | 无溢出 | 同上 | 首屏与侧栏 | 通过 |
| 横屏（844×390） | 844px 宽、390px 高 | 无溢出 | 同上 | 首屏与侧栏 | 通过 |

### 4.2 系统版本与真机矩阵（未执行）

| 平台 | 覆盖范围 | 状态 | 说明 |
|---|---|---|---|
| Android 8.0 / 8.1 | WebView、文件选择、下载、旋转 | **未执行** | 本机无真机；仅 Android SDK 35 编译与 Chromium 模拟 |
| Android 9 / 10 / 11 | 同上 | **未执行** | 同上 |
| Android 12 / 12L / 13 | 同上 | **未执行** | 同上 |
| Android 14 / 15 / 16 | 同上 | **未执行** | 同上 |
| iOS 14 / 15 | WKWebView、文档选择、安全区、键盘 | **未执行** | 本机 Windows 无 Xcode 与真机；iOS 壳未编译 |
| iOS 16 / 17 / 18+ | 同上 | **未执行** | 同上 |
| 小米 / 华为 / 荣耀 / OPPO / vivo / 三星等 OEM | 系统 WebView、字体缩放、省电策略 | **未执行** | 无真机与 OEM 环境 |

> 说明：Chromium 移动模拟可以验证响应式 CSS、触控尺寸、DOM 行为与代理压缩，但不能替代 iOS WebKit 与 Android OEM WebView 的渲染差异、虚拟键盘、安全区、文件选择器与系统调度验证。上述未执行项不得视为通过。

## 5. 未执行项、已知限制与风险

1. **真机验证未执行**：无 Android/iOS 真机，第 4.2 节矩阵全部为未执行；第 6 节提供补测清单。
2. **WebKit/Safari 未验证**：`env(safe-area-inset-*)`、`-webkit-text-size-adjust`、`-webkit-tap-highlight-color`、`dvh`/键盘弹出后的布局仅按标准写法实现，未在真实 Safari/WKWebView 验证。
3. **iOS 壳未编译**：新增 `runOpenPanelWith` 等 Swift 代码仅通过文本契约检查；需在 macOS + Xcode 或 `mobile-build.yml` 中编译确认无 API 可用性/签名问题。
4. **文件选择上传未真机人工验证**：Android/iOS 原生选择器回传 `.mcbak` 并完成恢复的端到端链路需真机确认；`st.file_uploader` 控件本身在 390px 设置页已确认渲染且无溢出。
5. **麦克风/相机未适配到壳**：移动壳不申请 `RECORD_AUDIO`/麦克风/相机权限，不实现 `onPermissionRequest` 与 WebRTC；可选语音追问仅在已安装 `faster-whisper` 且使用手机浏览器授权麦克风时可用，文字追问不受影响。
6. **后台 72 小时真机测试未执行**：沿用 [后台优化文档](background-optimization.md) 第 7 节方案，本次未执行。
7. **签名与发布产物**：Android release APK 未签名；iOS 无签名 IPA；仓库不包含编译产物。
8. **性能测量边界**：单机回环与 Chromium 节流模拟，未覆盖低端真机 gzip 解码 CPU 耗时、真实 4G/5G 抖动与代理进程并发上限压力测试；压缩缓存为进程内内存，重启后首次访问重新压缩。
9. **视觉基线覆盖**：既有基线只覆盖 390px 首屏、侧栏与模拟考试配置三个状态；320px 与其他模式通过无溢出/无异常断言而非像素基线验证。

## 6. 真机补测清单

### Android 真机

1. 安装 debug APK 并信任 `mobile/certs/ca.crt`；确认首页加载、离线模板提示与四个页签可切换。
2. 320–430px 宽度与横屏旋转：确认旋转不重建页面、不丢当前会话；检查标题/按钮/输入框无横向滚动。
3. 触摸尺寸：用系统“显示大小/字体大小”默认与较大档位检查按钮、页签、单选项、输入框可点区域与文字不截断。
4. 键盘：聚焦目标输入框与追问输入框，确认 `adjustResize` 后提交按钮可滚动可见。
5. 文件选择：设置 → 备份与恢复 → 生成备份并下载；选择 `.mcbak` 上传，确认系统文档选择器可打开、取消无异常、文件被页面接收。
6. 触摸闭环：确认目标 → 开始小测 → 选择选项 → 提交 → 收据；检查侧栏展开/收起与“功能”切换。
7. 弱网：切换 4G/限速，观察首屏加载时间与设置页是否可操作。
8. 后台：开启后台轻量检查后按后台优化文档第 7 节执行 72 小时采集。

### iOS 真机

1. 使用 macOS + Xcode 编译 `mobile/ios`（`xcodegen generate`），确认新增文档选择器代码编译通过并签名安装。
2. 安装并完全信任 `ca.crt`；确认首页、页签、侧栏分组与 15 模式可切换。
3. 刘海/灵动岛/底部指示条机型：检查顶部标题、侧栏与底部内容不被安全区遮挡；横屏字体不膨胀。
4. 键盘：聚焦输入框后下滑收起键盘；确认输入框字号 16px 不触发自动缩放。
5. 文件选择：设置 → 备份与恢复 → 选择 `.mcbak`，确认文档选择器复制到沙盒并上传成功；取消选择不报错。
6. 触摸闭环与 390px/430px 页面展示；检查长按/点击高亮与无粘滞 hover。
7. 后台：按后台优化文档第 7 节用 Instruments/系统日志执行 72 小时验证。

## 7. 复现命令

```bash
# 移动端静态契约与代理压缩/缓存/隧道
.venv\Scripts\python.exe -m pytest tests/test_mobile_adaptation.py -q

# 多机型浏览器矩阵、触摸闭环、15 模式遍历、320px 关键页面
.venv\Scripts\python.exe -m pytest tests/test_mobile_adaptation_browser.py -q

# 既有 390px 视觉基线与移动后台契约
.venv\Scripts\python.exe -m pytest tests/test_visual_regression.py tests/test_mobile_background.py -q

# 全量严格内容校验
$env:MATHCOACH_CONTENT_STRICT = "1"; .venv\Scripts\python.exe -m pytest -q

# Android 构建与权限检查
cd mobile/android
$env:ANDROID_HOME = "C:\Users\xsy\.local\share\android-sdk"
.\gradlew.bat assembleDebug assembleRelease
# 用 build-tools 的 aapt2 dump permissions / dump xmltree 检查 APK
```

性能探针为临时脚本（不随仓库分发），口径与结果见第 3 节；如需复测，可在同一台电脑上分别以直连 `http://127.0.0.1:8501` 与代理 `https://127.0.0.1:8443` 打开页面，用 Chrome DevTools Network 或 Playwright Resource Timing 对比 `transferSize`、`decodedBodySize`、FCP 与 load。

## 8. 结论

- 响应式布局、触控尺寸、安全区、溢出保护、文件选择与 gzip 压缩代理均已完成实现并通过自动化回归；15 个功能模式与设置页在 390px 下全部正常渲染，320–768px 与横屏视口无横向溢出，触控目标达到 44px、输入字号达到 16px。
- 性能方面，经 gzip 代理后首次加载传输量下降 60.5%，Slow 4G 模拟下首屏可交互时间缩短 54.8%，重复访问仅传输 856 B。
- 既有 390px 视觉基线未发生回归，Android debug/release 构建通过且权限保持仅 `INTERNET`。
- **未完成项必须在上线前补齐**：Android/iOS 真机矩阵、WebKit 引擎验证、iOS 壳 Xcode 编译、真机文件选择上传与 72 小时后台测试；本报告已逐项标注“未执行”，不以模拟结果替代真机结论。
