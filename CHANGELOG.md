# Changelog

## [Unreleased]

## [0.14.2] - 2026-12-28

### 新增

- 移动端完整适配（2026-12-28）：
  - 响应式与触控：`mathcoach/ui/theme.py::THEME_CSS` 新增 `≤360px` 小屏规则、`(pointer: coarse)` 触控规则（Streamlit 按钮/页签/折叠标题/头部图标按钮/选择框/输入框/勾选与单选标签最小高度 44px，头部图标按钮最小宽度 44px，输入类字号 16px）、`(hover: none)` 取消悬停上移与阴影（`mathcoach/ui/motion.py::MICRO_INTERACTIONS_CSS` 同步）、四向 `env(safe-area-inset-*)` 安全区、横屏矮屏规则、表格/代码/Plotly/DataFrame/上传区横向滚动与块级 `min-width: 0` 溢出保护、`-webkit-text-size-adjust: 100%` 与 `touch-action: manipulation`；既有 390px 桌面指针视觉基线保持不变。
  - 移动壳文件选择：Android `MainActivity.java` 新增 `WebChromeClient.onShowFileChooser` 与 `onActivityResult`（优先 `FileChooserParams.createIntent()`，失败回退 `ACTION_OPEN_DOCUMENT`，支持多选；`setAllowContentAccess(true)` 读取系统选择器返回的 `content://` 文件，保持 `setAllowFileAccess(false)` 与 `INTERNET` 单权限；`AndroidManifest.xml` 的 `configChanges` 增加 `screenLayout|smallestScreenSize`；新增字符串 `file_picker_unavailable`）；iOS `WebViewController.swift` 新增 `WKUIDelegate.webView(_:runOpenPanelWith:initiatedByFrame:completionHandler:)` + `UIDocumentPickerViewController(forOpeningContentTypes: [.item], asCopy: true)` + `UIDocumentPickerDelegate`，并设置 `scrollView.keyboardDismissMode = .interactive`；`Info.plist` 无新增权限与 ATS 放行。
  - 加载性能：`scripts/serve_mobile.py` 由原始 TCP 隧道升级为 HTTP 感知 TLS 代理：对文本类 HTTP 响应启用 gzip（512 B–16 MiB，排除 HEAD、Range、304、已编码、`Cache-Control: no-transform` 与 `text/event-stream`），同步 `Content-Length`/`Content-Encoding`/`Vary: Accept-Encoding`，弱化 `ETag` 并移除 `Accept-Ranges`；按 `ETag + Content-Type + 长度` 维护 128 条 / 32 MiB 有界压缩缓存；支持 HTTP/1.1 keep-alive、`Content-Length`/chunked 请求体转发、`Expect: 100-continue`、chunked/无长度响应流式转发；WebSocket 等 `Upgrade` 连接保持原始双向转发；启动提示新增压缩说明。
  - 测试与文档：新增 `tests/test_mobile_adaptation.py`（11 项：CSS/壳静态契约、gzip 判定与压缩缓存、真实 TLS 代理下的 gzip/keep-alive/identity/Range/请求体/chunked/WebSocket 隧道）与 `tests/test_mobile_adaptation_browser.py`（11 项：320/360/375/390/414/430/768 与横屏 8 视口矩阵、390 触摸学习闭环与设置页、15/15 模式遍历、320px 关键页面）；新增 [移动端适配说明文档](docs/mobile/adaptation-guide.md) 与 [移动端适配测试验证报告（2026-12-28）](docs/mobile/mobile-adaptation-test-report-2026-12-28.md)，同步更新 `mobile/README.md`、`docs/user-guide.md`、`docs/operations.md`、`docs/mobile/compatibility-test-report.md` 与 `README.md` 文档索引。

### 优化

- 移动端加载性能（2026-12-28）：同一电脑实测（Chromium 移动上下文，390×844），经 gzip 代理后首次加载传输量由 3,059,229 B 降至 1,209,119 B（−60.5%，其中 JS −73.7%、CSS −71.2%、woff2 字体不重复压缩），Slow 4G 节流（150ms RTT、下行 1.6 Mbps）下首屏可交互由 16,557 ms 降至 7,482 ms（−54.8%）、FCP 由 12,624 ms 降至 4,824 ms（−61.8%）、DOMContentLoaded 由 12,206 ms 降至 4,370 ms（−64.2%）；静态资源保留 `immutable` 缓存头，重复访问 97/99 项命中浏览器缓存、仅传输 856 B。详见测试验证报告第 3 节。
- 移动端交互与布局（2026-12-28）：触摸设备按钮、页签、选项与输入框触控目标不小于 44px，输入字号 16px 避免 iOS 聚焦缩放，安全区与横屏矮屏规则避免刘海/底部指示条遮挡；主区域页签与侧栏分组继续按需渲染，未打开页签不产生组件与请求。

### 修复

- 移动壳此前无法从设置页“从备份恢复”选择 `.mcbak` 文件：Android 补齐 `onShowFileChooser`/`onActivityResult` 并使用系统文档选择器（无新增权限），iOS 补齐 `runOpenPanelWith` 文档选择器；移动壳旋转/多窗口变化不再重建 Activity 导致会话丢失。
- 修复移动端设置页部分控件触控目标过小：`(pointer: coarse)` 下选择框下拉按钮、密码可见性按钮扩大至 44×44px，帮助图标通过 `::after` 伪元素提供 44×44px 命中区域且不改变布局，数字输入步进按钮在触摸设备隐藏（改由数字键盘直接输入），同时保持 320px 宽度下主容器无横向溢出。
- 修复文档链接可移植性：`docs/system-optimization-report-2026-12-27.md` 中 14 处 `file:///d:/测试/mathcoach/...` 绝对链接改为相对路径，换机与 GitHub 渲染可正常访问。
- 依赖声明：`requirements.txt` 与 `pyproject.toml` 显式声明 `numpy>=1.26`，与可视化模块直接导入及 `requirements-visual.txt` 保持一致。
- 版本升级：项目版本统一升级至 `0.14.2`（`pyproject.toml`、`mathcoach/__init__.py`、README、安装文档与发布说明），新增 `docs/releases/v0.14.2.md`。

### 已知限制与注意事项

- 移动端适配：真机 Android 8–16 / iOS 14–18 与 WebKit/Safari 引擎均未验证，自动化仅覆盖 Chromium 149 设备模拟（`is_mobile`/`has_touch`/Android 与 iOS UA/320–768px 与横屏）；iOS 壳新增代码本机 Windows 未编译，需 macOS CI 或 Xcode 确认；Android/iOS 壳仍不申请麦克风/相机权限，可选语音追问仅在服务端安装 `faster-whisper` 且使用手机浏览器授权麦克风时可用，文字追问不受影响；72 小时真机后台测试未执行；仓库不提供已签名 APK/IPA；性能数据为单机模拟结果，不作为 CI 硬阈值。
- 发布产物：v0.14.2 已发布 GitHub Release（tag `v0.14.2` 指向 `8f71cd0`），桌面资产由 `release-desktop` 工作流 run `52313098507` 构建并上传（Windows 与 macOS 作业均成功）；4 个资产的大小与 SHA256 已回填 `docs/install.md`；v0.14.1 资产与校验值保留为历史记录。

### 验证

- 移动端适配（2026-12-28）：新增 `tests/test_mobile_adaptation.py` **11 passed**（11.74s）与 `tests/test_mobile_adaptation_browser.py` **11 passed**（89.54s：320/360/375/390/414/430/768 与 844×390 横屏 8 视口矩阵、390 触摸学习闭环与设置页、15/15 模式遍历、320px 关键页面）；既有视觉回归（含 390px 三张基线）、移动后台、主题、动效、兼容性与质量审计定向 **54 passed**（63.74s）；全量 `MATHCOACH_CONTENT_STRICT=1 python -m pytest -q`：**1278 passed, 8 skipped in 1276.56s**（上一轮基线 1256 passed, 8 skipped，新增 22 项）；`ruff check .` All checks passed、`compileall` 通过、`git diff --check` 无空白错误；新增 Python 行（1760 行）禁用措辞/待办标记扫描 0 命中。
- 移动端壳与性能：Android `gradlew.bat assembleDebug assembleRelease` 通过（release 未签名），`aapt2` 确认 APK 权限仅 `android.permission.INTERNET`、`configChanges=0xda0`；性能探针（390×844，Chromium 移动上下文）经 gzip 代理后传输字节 3,059,229 → 1,209,119 B（−60.5%），Slow 4G 节流下首屏可交互 16,557 → 7,482 ms（−54.8%），重复访问 97/99 项命中缓存、传输 856 B。真机 Android 8–16 / iOS 14–18、WebKit 引擎与 iOS 壳 Xcode 编译未执行，已在 [移动端适配测试验证报告（2026-12-28）](docs/mobile/mobile-adaptation-test-report-2026-12-28.md) 第 4、5 节逐项标注。
- v0.14.2 收尾修复（2026-12-28）：新增 `tests/test_release_0_14_2.py` 4 passed（版本 0.14.2 一致性、numpy 依赖声明、优化报告相对链接、临时检查报告无残留）；`tests/test_mobile_adaptation.py`、`tests/test_mobile_adaptation_browser.py` 与 `tests/test_release_0_14_2.py` 共 **26 passed**（56.03s）；桌面 1440×900 15 模式与 4 页签、移动端 320/360/390/430/768 与 844×390 横屏共 6 视口 × 15 模式全量探针无异常、无横向溢出、无控制台错误；320px 设置页触控探针无小于 44px 的控件、主容器 320/320 无溢出；Playwright 移动端 `.mcbak` 文件上传控件可正常显示已选文件且无异常；`ruff check .` All checks passed、`compileall` 通过、`git diff --check` 无空白错误、221 个 `mathcoach` 模块全部可导入；全量 `MATHCOACH_CONTENT_STRICT=1 python -m pytest -q`：**1282 passed, 8 skipped in 718.99s**（上一轮 1278 passed, 8 skipped，新增 4 项）。

## [0.14.1] - 2026-12-27

### 修复

- 修复本地模型状态文件多线程并发写入在 Windows CI 高负载下偶发 `os.replace` 共享冲突耗尽重试的问题：`local_models/storage.py::save_state` 为同一状态文件增加进程内互斥锁串行化同路径写入，并将 Windows 共享冲突退避重试由 5 次延长到 8 次（步进 20 ms）；状态格式与对外接口不变。该修复消除了 `tests/test_system_optimization_round2.py::test_save_state_concurrent_writers_keep_valid_json` 在 CI Windows 上的偶发失败。

### 验证

- 修复后定向回归：`tests/test_system_optimization_round2.py`（本地模型/状态写入用例）与 `tests/test_local_models.py` 共 17 passed；`ruff check .` All checks passed。
- v0.14.0 的 `release-desktop` 工作流在 Windows 测试阶段因上述并发用例偶发失败，未生成桌面资产；v0.14.1 重新触发 `release-desktop` 工作流（run `52120775728`），Windows 与 macOS 作业均成功（含全量测试）并上传 4 个桌面资产，大小与 SHA256 已回填 `docs/install.md` 与 `docs/releases/v0.14.1.md`。v0.14.0 标签保留为历史版本，功能内容与 v0.14.1 相同（仅差本修复）。

## [0.14.0] - 2026-12-27

### 新增

- 离线本地 AI 模型集成部署：新增 `mathcoach/local_models/`（`models.py` 数据模型与状态、`catalog.py` 内置目录与扩展清单合并、`storage.py` 状态与存储路径、`download.py` 标准下载器与 HTTP/HF 解析、`runtime.py` 标准化后端协议与 HTTP/CLI/Python 适配器、`manager.py` 管理器、`provider.py` Provider 适配、`integration.py` 接入环境同步）与 `mathcoach/ui/local_models.py` 设置页管理区块。内置目录覆盖大语言模型、多模态、图像生成、视频生成、语音识别、语音合成、向量嵌入 7 类共 56 个系列、325 个公开版本，所有类型与版本均可在设置页自主选择；支持 `MATHCOACH_LOCAL_MODELS_CATALOG` 或模型目录下 `catalog.yaml`/`catalog.json` 扩展新系列与新版本。默认关闭总开关、默认不下载任何模型、默认不接入任何本地模型（不创建模型目录/状态文件、不访问网络）；仅显式开启后可下载、取消、启用/禁用、校验、确认卸载、管理存储路径并查看实时下载进度。标准化接口支持 HTTP（OpenAI 兼容本地服务）、CLI 命令模板、Python 模块/自定义后端与入口点注册，覆盖 chat/vision/image/video/transcribe/speech/embed 能力；显式开启接入后 `build_provider()` 使用 `LocalModelProvider` 并在失败时自动回退离线模板。使用说明见 [离线本地 AI 模型集成部署](docs/local-models.md)。
- 模拟考试模式（NF-02）：新增 `mathcoach/exam/`（`mock.py` 组卷、计时、交卷报告与快照）与 `mathcoach/ui/exam_page.py`，侧栏新增“模拟考试”入口。配置学段范围、知识点范围、题量（5/10/15/20 题）与限时（10/20/30/45/60 分钟），复用 `ai_practice` 的模板/题库组卷与 `grade_paper` 批改；作答期间不显示提示与即时对错，交卷或超时自动批改并给出正确率、用时、薄弱知识点与可展开的错题解析；注入特征作答按未作答处理；作答记录写入学习库，收据与错题经 `record_paper_result` 按同意开关同步（新增可选 `goal_prefix`/`audit_op` 参数，默认行为不变），BKT 仅随既有收据与错题规则更新；进行中考试支持刷新恢复进度与计时，交卷后清理快照，支持“再考一次”“放弃本次考试”与查看错题本，游客模式仅保存在会话内存。
- 本应用安全自检：新增 `mathcoach/security/self_check.py` 与 `mathcoach/ui/security_self_check.py`，设置页新增“后台风险自检（仅本应用）”区块。只检查 MathCoach 自有数据目录、SQLite 数据库（只读 `PRAGMA quick_check`）、`.mcbak` 备份与本地密钥文件，不遍历其他应用或系统文件，不含病毒库/杀毒引擎；识别数据库损坏、备份为空/损坏/缺清单、符号链接、异常可执行/脚本扩展名、POSIX 权限过宽等风险并按高/中/低分级。独立开关默认关闭，开启后每 24 小时最多一次以守护线程低优先级后台自检，关闭后立即停止后续自动扫描；手动自检可立即执行。完成后展示通知（文件总数、风险项数、高/中/低风险数量与明细，正文末尾固定“结果仅供参考”）、右下角固定完整免责声明与本地存储告知；报告与开关仅保存在本机设置表或游客会话。移动壳仅展示 Streamlit 设置/报告界面，不提供原生全盘扫描与系统通知；使用说明见 `docs/security-self-check.md`。
- 学习数据备份与恢复（NF-01）：新增 `mathcoach/backup/`（`archive.py`/`service.py`/`cli.py`/`__main__.py`）与设置页“备份与恢复”区块。备份覆盖主库与 7 个旁路 SQLite 库，使用 SQLite 在线备份 API 并做 `PRAGMA quick_check`；`manifest.json` 记录格式版本、时间、应用版本、主库 schema 版本与逐库大小/SHA-256/schema/表名；恢复前校验成员摘要、归档白名单、schema 兼容性（主库高于 `SCHEMA_VERSION` 拒绝）与口令，默认先自动备份当前数据（加密来源以同一口令加密恢复前备份），再清理旧 WAL/SHM/journal 并原子替换，并移除备份中不存在的旁路库；备份与恢复路径在仓库内或符号链接时拒绝；不打包 API 密钥；支持可选口令加密（scrypt + AES-256-GCM）。CLI：`python -m mathcoach.backup backup|verify|restore`，口令仅从 `MATHCOACH_BACKUP_PASSPHRASE` 读取，restore 需 `--confirm`。设置页游客模式禁用，生成后提供 `.mcbak` 下载，恢复需输入 `RESTORE` 确认并重置会话缓存。`cryptography>=42` 已加入 `requirements.txt` 与 `pyproject.toml` 的 `dependencies`，用于口令加密备份（及移动端 HTTPS 证书）。

### 优化

- 系统优化第二轮（2026-12-27）：新增 `mathcoach/llm_budget.py` 统一可选 LLM 调用预算（默认 1.5 秒）与在途线程上限（8），追问/报告叙事/归因叙事全部接入并在超时后回退，归因客户端底层超时收紧到 6 秒且不重试（慢客户端归因调用 2000 ms → 1515 ms）；`Repository`/内存/SQLite 新增 `receipt_card_ids()` 与 `count_due_review_items()` 及旧仓储回退助手，周报合并重复错题全表读取并改用到期计数（3000 收据/1500 错题/600 到期探针 85–110 ms → 62 ms，单次读取 receipts 1、mistakes 2→1、review_items 1→0），复习包复用同一份到期项、错题与收据卡片集合（78–80 ms → 31 ms，单次读取 5→3）且页面构建改用 `RepositorySnapshot`；`RepositorySnapshot` 三集合改为首次访问懒加载，未用集合不再查询；后台自检新增线程状态跟踪（`idle/running/completed/skipped/failed`），界面仅在完成后读取一次报告并弹出通知，运行中与跳过时不再每轮重读设置库（单次 `load_last_report` 约 6.8 ms）；`local_models/storage.py` 状态写入改用唯一临时文件 + fsync + Windows 共享冲突退避重试，`TaskRegistry.reserve` 原子去重同版本并发下载；`ui/theme.py` 增加 `:focus-visible` 键盘焦点描边。
- 全面梳理与定向优化（2026-12-26）：`mathcoach/ai_practice/paper.py` 题库难度索引按进程缓存（`load_grade_index` 约 170 ms 仅首次解析）；`Repository`/`InMemoryRepository`/`SQLiteRepository` 新增 `mastery_map()` 与 `list_receipts_for_card()`，`planner`/`analytics`/`report`/`app.py` 掌握度读取由逐卡 N+1 改为一次批量查询（122 卡 0.371→0.054 ms），`session/engine.py` 参考用时与收据写入改走按卡索引（1 万收据单卡过滤 43.3→0.89 ms）；`optimization/audit.py` 的 `_tail_meta`/`recent` 改为按 64 KB 块从尾部读取并兼容损坏行与超长单行（2.03 MB 日志 `recent(20)` 15.3→1.16 ms）；`worksheet/builder.py` 错题/待复习来源构建一次题目索引（300 错题×366 题 2.49→0.34 ms）；`recall/similar.py` 预计算查询题特征（特征提取 731→366 次，召回 2.38 ms）；`content/validator.py` 先修 DFS 记忆化（18 层菱形图 333 ms→0.014 ms）；`app.py` 仪表盘复用 `RepositorySnapshot` 错题列表；移除 `optimization/preview.py` 无效调用/未用导入并同步 `requirements.txt` openai 注释；关闭 `.streamlit/config.toml` 与 `mathcoach/launcher.py` 的 Streamlit 使用统计。
- 视觉回归本地化与 390px 截图验证：安装 `playwright==1.61.0` 到本地虚拟环境后，`tests/test_visual_regression.py` 启动浏览器时优先使用系统 Chrome，缺失时依次回退 Playwright Chromium 与系统 Edge；视觉回归数据库增加会话快照与 `recent_usage` 清理，保证各截图用例起始状态一致；新增 `test_visual_mobile_390_first_screen_sidebar_and_exam`，在 390×844 视口下验证首屏、侧栏分组展开与模拟考试配置页，断言文档与主容器均无横向溢出并比对基线；六张基线（`first_screen`/`quiz`/`receipt` 与 `first_screen_390`/`sidebar_390`/`exam_config_390`）已按 CI Ubuntu Chrome 实际截图对齐，本地 Windows/Chromium 冒烟阈值调整为 6%（CI 严格阈值仍为 0.5%），跨平台 CI 严格比对通过。
- 侧栏模式分组、学段折叠懒渲染与最近使用（OPT-18）：新增 `mathcoach/ui/navigation.py`（“学习 / 复习 / 工具”三组与分组标识 `learning`/`review`/`tools`，当前分组默认展开，支持展开/收起，收起时不渲染组内按钮）与 `mathcoach/ui/recent_usage.py`（功能项与知识点条目按访问时间倒序、去重保序、上限 8 条、持久模式写设置表 `recent_usage`、游客仅会话、可清空）；`app.py` 侧栏接入分组与最近使用区域并提供点击直达，保留“功能”下拉快速切换，新增“模拟考试”模式路由；`mathcoach/ui/knowledge_browser.py` 各学段默认折叠，仅展开对应学段时才遍历并渲染课程与知识点按钮，折叠状态不再预先构建子节点映射，同时把访问的知识点记入统一最近使用。
- 启动导入懒加载（OPT-16）：`mathcoach/llm/openai_provider.py` 仅在真正创建客户端时导入 `openai`；`mathcoach/board/render.py`、`mathcoach/scenario/render.py` 仅在构建图形时导入 Plotly 与图形构建器；`app.py` 将 `board`/`paths`/`scenario`/`voice`/`report`/`export.package`/`insights`/`ui.ai_practice_page`/`ui.grade_page` 移入实际渲染函数（或分支）内导入，并以 `from __future__ import annotations` + `TYPE_CHECKING` 保留 `BoardFrameSpec`/`SolutionPath`/`ExplainableReport` 注解；`app.py` 将归因相关符号移入 `_render_attribution_feedback`/`_render_quiz_attributions`，`mathcoach/ui/settings.py` 将 `..analytics.credentials` 移入 `_render_analysis_ai_config`，首屏与 `import mathcoach.ui.settings` 均不再加载 `mathcoach.analytics`。本机隔离进程探针：`import mathcoach.llm` 2414.2→465.3 ms、`import mathcoach.board` 2556.3→1939.8 ms、`import mathcoach.scenario` 934.2→501.5 ms；既有冷导入链路（`mathcoach` + `session.engine` + `ai_practice`）2717.2→786.2 ms；裸 `import app` 9914.9→6302.9→5196.3 ms；同口径 `app.py` 顶层导入合并探针 4719.6→3186.0→3142.3 ms，导入阶段不再加载 `sympy`（原由 `board`/`paths` 导入期 verify 预检触发，约 1.48 s）与 `mathcoach.analytics`。
- 重跑减负：`mathcoach/ui/knowledge_browser.py` 以 `st.cache_resource` 缓存知识点树（74.17→0.035 ms/次，返回同一对象）；`app.py` 缓存先修关系与叙事线 YAML 解析（1.78 + 4.19 ms/次）；`_collect_gaps` 合并为单次全量错题查询并在内存过滤未掌握条目，与旧两次查询等价。
- 步骤包懒导出（OPT-16 续）：`mathcoach/steps/__init__.py` 改为 PEP 562 `__getattr__` 懒导出（`if TYPE_CHECKING:` 保留静态类型解析），`import mathcoach.steps` 不再在导入期执行 `load_step_catalog()`；`app.py` 将步骤相关顶层导入全部移入实际使用函数：`_load_dependence_signal`/`_load_step_insights` 直接导入 `mathcoach.steps.store`，`STEP_VERDICT_LABELS` 改为 `_step_verdict_labels()`，`Step*` 注解经 `TYPE_CHECKING` 保留；`mathcoach/ui/settings.py` 将 `memory.cleanup` 移入 `_render_clear`。AppTest 首屏探针 `mathcoach.steps.catalog` 不再加载；独立进程 `import mathcoach.steps` 41.1 ms；在 `app.py` 顶层导入后追加 `import mathcoach.steps.catalog` 的增量成本 36.0/39.1 ms（其中 `load_step_catalog()` 本体 21.4/24.1 ms）；同口径 `app.py` 顶层导入合并探针 median 3359.0 → 3340.4 ms。
- 记忆层与练习单懒加载（OPT-16 续四）：`mathcoach/memory/__init__.py` 改为 PEP 562 `__getattr__` 懒导出（`if TYPE_CHECKING:` 保留静态类型解析），仅访问仓储不再预先加载页面聚合子模块；`app.py` 顶层仅保留首屏需要的 `mathcoach.memory.repository`，将 `memory.dashboard`/`memory.path`/`memory.report`/`memory.review_package`/`memory.scheduler` 分别移入 `_render_dashboard`/`_render_learning_path`/`_collect_gaps`/`_render_mistake_book`/`_render_weekly_report`/`_render_review_package`/`_render_review_plan`，将 `mathcoach.planner` 移入 `_render_planner`、`mathcoach.worksheet` 移入 `_render_worksheet`/`_render_planner`。AppTest 首屏探针 `mathcoach.planner`/`mathcoach.worksheet` 与 `mathcoach.memory.dashboard`/`path`/`recheck`/`report`/`review_package` 均不再加载；在 `app.py` 顶层导入后的增量成本约 46 ms（`planner` ≈32 ms、memory 页面模块合计 ≈14 ms）；同口径 `app.py` 顶层导入合并探针 median 3340.4 → 3312.3 ms。
- 运行优化模块懒加载（OPT-16 续五）：`mathcoach/optimization/__init__.py` 改为 PEP 562 懒导出（`if TYPE_CHECKING:` 保留静态类型解析）；`mathcoach/optimization/startup.py` 将 `.audit`/`.engine` 移入 `_execute`，未启用或未授权时不再加载执行链；`mathcoach/ui/optimization.py` 将平台服务、执行引擎、预览、回滚、审计导出与设置等导入移入 `render_optimizer_first_run_prompt`/`render_optimization_section`/`_action_title`/`_sync_experience_session_state`。AppTest 首屏探针首屏 `mathcoach` 模块 123 → 113，`mathcoach.optimization.engine`/`platform_service`/`preview`/`rollback`/`self_heal`/`prewarm` 等不再加载；importtime `mathcoach.ui.optimization` 62.8 → 2.3 ms；同口径 `app.py` 顶层导入合并探针 median 3312.3 → 3197.0 ms。
- 学习页与相似题召回懒加载（OPT-16 续六）：`mathcoach/ui/knowledge_browser.py` 将 `.learning_page` 与 `.study_runtime` 导入移入 `render_knowledge_browser`；`app.py` 移除顶层 `mathcoach.ui.study_runtime` 与 `mathcoach.recall` 导入，分别移入 `_render_ai_hint_section`/`_render_dashboard` 与 `_start_similar_recall`/`_render_independent_check`/`_render_similar_practice` 内嵌 `_on_submission`。AppTest 首屏探针首屏 `mathcoach` 模块 113 → 102，`mathcoach.learning`/`mathcoach.study`/`mathcoach.recall`/`ui.learning_page`/`ui.study_runtime` 等 11 个模块不再加载；importtime `mathcoach.ui.knowledge_browser` 37.1 → 11.4 ms；在 `app.py` 顶层导入后的增量成本约 39–40 ms（`ui.learning_page` ≈26–27 ms、`ui.study_runtime` ≈2.5 ms、`recall` ≈10 ms）；同口径顶层导入探针 median 3197.0 → 3192.6 ms（噪声范围内）。
- 符号验证与掌握度懒加载（OPT-16 续七）：`mathcoach/verify/symbolic.py` 将 `multiprocessing`/`Connection` 移入 `TYPE_CHECKING` 并在 `_SymbolicWorkerPool._spawn` 内局部导入；`mathcoach/mastery/__init__.py` 改为 PEP 562 懒导出（`if TYPE_CHECKING:` 保留静态类型解析）；`app.py` 移除顶层 `mathcoach.mastery` 导入，按使用点移入 `_next_recommendations`/`_render_dashboard`/`_render_learning_path`/`_record_review_write`/`_render_review_package`；`mathcoach/ui/settings.py` 将 `.grade_page` 与 `.focus_audio` 移入 `_render_grade_default_form`/`render_settings_page`。AppTest 首屏探针首屏 `mathcoach` 模块 102 → 97，`mastery.kc_view`/`mastery.repair`/`tutor.kc_graph`/`ui.grade_page`/`ui.focus_audio` 与 `multiprocessing` 不再加载；importtime `mathcoach.verify.symbolic` 30.9 → 6.2 ms；顶层导入后的增量成本约 27–34 ms；同口径顶层导入探针 median 3192.6 → 3019.7 ms（波动较大）。
- 教学与追问链懒加载（OPT-16 续八）：`mathcoach/tutor/__init__.py` 与 `mathcoach/tutor/dialog/__init__.py` 改为 PEP 562 懒导出（`__getattr__` 按需加载子模块并写入命名空间，`__dir__` 返回含 `__all__` 的公开名，`if TYPE_CHECKING:` 保留静态类型解析），导入包不再执行 `load_catalog()`/`load_dialog_catalog()`；`mathcoach/session/engine.py` 仅直接导入 `.dialog.models`，其余追问类型移入 `TYPE_CHECKING`，以模块级 `build_follow_up`/`judge_follow_up` 包装函数延迟导入 `builder`/`judge`（保持模块属性可 monkeypatch）；`app.py` 移除顶层 `mathcoach.tutor.catalog` 与 `mathcoach.tutor.mastery_store` 导入，移入 `_render_kc_visual_hint`/`_step_recorder`/`_load_kc_mastery`。AppTest 首屏探针首屏 `mathcoach` 模块 97 → 85，`tutor.catalog`/`tutor.mastery_store`/`tutor.gate`/`tutor.generation`/`tutor.lesson`/`tutor.pipeline`/`tutor.attempts`/`tutor.models`/`tutor.prompts`/`tutor.dialog.catalog`/`tutor.dialog.builder`/`tutor.dialog.judge` 等不再加载；importtime `mathcoach.tutor` 3.1 ms、`mathcoach.tutor.dialog` 7.6 ms（原 `tutor.catalog` 56.4 ms / `tutor.dialog.catalog` 15.8 ms / `builder` 22.6 ms cum 消失）；顶层导入后的增量成本约 63–64 ms。
- 知识点搜索、筛选与收藏（NF-03）：`mathcoach/ui/knowledge_browser.py` 新增知识浏览搜索框（名称/课程/章节/定义/说明，多关键词 AND、80 字符上限）、学段筛选（仅含卡片的学段）与学习状态筛选（未开始/学习中/待复习/已熟练，批量复用定向计数）、匹配计数与清空筛选；默认态增加“最近查看”“我的收藏”快捷入口与右栏收藏切换；收藏与最近查看写入设置表（游客仅会话内），对存储值做类型校验、去重与最近 6 条截断；左栏树与筛选共用一次遍历构建的子节点映射。新增 `tests/test_knowledge_search_filters.py` 7 项回归（单测与 AppTest）。
- 首次启动与设置页子模块惰性拆分（OPT-16 续九）：新增 `mathcoach/ui/settings_runtime.py` 承载设置读取、环境同步、字号与背景样式注入；`mathcoach/ui/first_run.py` 移除非启动必需的顶层导入并保留 `load_settings`/`current_settings`/`build_repository` 模块级包装（兼容既有 monkeypatch）；`mathcoach/ui/settings.py` 将 `.knowledge_browser`/`.milestones`/`.motion`/`.optimization`/`.sound`/`.theme`/`.theme_background`/`domain.fsrs`/`llm`/`memory.settings_repo`/`domain.settings` 导出函数改为使用点导入；`app.py` 改为从 `ui.settings_runtime` 导入启动函数，`render_settings_page` 与 `ui.milestones` 移入实际调用点。AppTest 首屏探针首屏 `mathcoach` 模块 85 → 84（`ui.settings`/`ui.milestones` 移出、新增 `ui.settings_runtime`），接入密钥加固模块后为 86，`mathcoach.backup` 不加载；同轮 AppTest elapsed 4830.7–4868.5 ms；顶层导入合并探针 median 2516.0 ms（上一轮 3069.8 ms，波动较大）。
- 新增 `tests/test_import_laziness.py` 18 项回归：17 项隔离子进程探针断言 llm/board/scenario 导入不加载 openai/plotly 且延迟导入后仍能构建图形、`mathcoach.ui.settings` 导入不加载 `mathcoach.analytics`/`mathcoach.steps`/`ui.grade_page`/`ui.focus_audio`、`mathcoach.steps` 包导入与访问 `StepVerdict`/`StepStore` 不加载 `mathcoach.steps.catalog` 而访问 `STEP_SPECS` 时按需加载、`mathcoach.memory` 包导入与访问 `Repository` 不加载页面聚合子模块而访问 `build_dashboard` 时按需加载、导入 `mathcoach.ui.optimization` 与 `mathcoach.optimization.startup` 不加载执行引擎/平台服务/审计等且访问 `run_actions`/`ACTION_ORDER` 时按需加载、导入 `mathcoach.ui.knowledge_browser` 不加载 `ui.learning_page`/`mathcoach.learning`/`mathcoach.study`/`ui.study_runtime`/`recall`、导入 `mathcoach.verify.symbolic` 并做静态校验不加载 `multiprocessing`、`mathcoach.mastery` 包导入不加载 `kc_view`/`repair`/`speed` 而访问 `observation_weight` 仅加载 `speed`、访问 `build_repair_plan` 才加载 `repair`、`mathcoach.tutor` 与 `mathcoach.tutor.dialog` 包导入不加载子模块而访问 `KC_BY_ID`/`DialogStore`/`build_follow_up` 时按需加载、导入 `mathcoach.session.engine` 不加载 `tutor.dialog.catalog`/`builder`/`tutor.catalog`、导入 `mathcoach.ui.first_run` 不加载设置页/设置运行时/界面组件/llm/仓储、导入 `mathcoach.ui.settings` 不加载页面专属子模块与 `mathcoach.backup`/`mathcoach.security`；1 项 AST 断言 `app.py` 顶层不再导入按页面/模式使用的模块（集合新增 `mathcoach.recall`、`mathcoach.ui.study_runtime`、`mathcoach.mastery`、`mathcoach.tutor.catalog`、`mathcoach.tutor.mastery_store`、`mathcoach.ui.settings`、`mathcoach.ui.milestones`）。
- 新增测试文件：`tests/test_secret_security.py` 9 项（原子写入与备份、清空删除备份、权限失败降级、icacls 失败提示、损坏/未知信封回退、符号链接拒绝、DPAPI 加密往返、加密不可用降级）、`tests/test_backup_restore.py` 10 项（往返、篡改/损坏/版本拒绝、密钥与仓库守卫、加解密、CLI 全流程）、`tests/test_backup_ui.py` 2 项（游客禁用与备份生成下载 AppTest）。

### 修复

- 仪表盘“下一步推荐”由显示内部卡片 ID 改为显示知识点名称（未知卡片回退原 ID），同步更新 `tests/test_recommend_ui.py` 与 `tests/test_kc_ui.py` 的推荐展示测试契约；推荐算法、按钮与依据不变。
- 修复后台自检线程被跳过或异常结束后界面每轮重跑持续读取最近报告的问题；移除新手引导中与“知道了”等价的“跳过引导”重复按钮；移除优化器执行/安装/移除按钮禁用态下不可达的确认分支。
- 界面错误文案不再拼接异常类名：AI 提示与学习行为统计降级提示、安全自检失败提示、考试结果写入失败提示、备份恢复 OSError 回退提示改为固定可操作文案；本地模型下载与调用遇到未预期异常时改为固定提示，不暴露异常类名与内部细节。
- 修复备份恢复中途替换失败只恢复一部分数据库的问题：恢复前为每个现有数据库（含 WAL/SHM/日志旁文件）保存回滚快照，任一存储替换或移除失败时按逆序还原已改动与已移除的数据库并返回“已自动回滚”错误；回滚失败时提示使用恢复前备份。
- 修复 AI 出题“挑战 + 应用题”三角函数模板题干限定直角三角形锐角却给出第二象限负余弦答案的矛盾；修复 AI 提示 `mask_answer` 将答案数字替换进“步骤 2 / 第 3 步”等步骤编号导致提示文本损坏与 `answer_leaked` 误报。
- 修复知识点浏览“开始练习此知识点”未装配追问客户端/记录器/提示上限、未同步 `card_selector`/`app_mode`/查询参数导致从其他卡片开始练习后被侧栏旧选择拉回的问题；新增 `app.py::_start_practice_from_knowledge` 统一重建引擎、清理步骤与相似题状态并切换到对应模式。
- 修复“清除全部学习数据”与“恢复备份”后每日挑战/挑战赛/复习/考试/周报叙事/步骤/测验归因等会话缓存清理不完整，以及恢复后收藏、最近使用、布局密度等设置缓存残留；恢复后保留提示与控件键。
- 修复优化器自库维护清单遗漏 `study-signals.sqlite3`（清单与范围文案同步为主库 + 7 个旁路库）；修复损坏 `service.json` 的 `interval_minutes` 导致 `load_service_state` 抛 `ValueError`；备份归档 `manifest.json` 增加 256 KB 上限并拒绝超限归档。
- 修复移动 HTTPS 脚本私钥直接写入权限过宽：新增证书目录 0700 与私钥临时文件 + 0600（POSIX）+ `os.replace` 原子替换，加载已有证书后再次收紧；修复空检查点路径索引 -1、空题集倒计时显示“第 1/0 题”、未知学段 `STAGE_LABELS` 触发 `KeyError` 与题库更新后失效 `card_selector` 值导致的异常。

### 安全

- 本地模型状态文件并发写入使用唯一临时文件、fsync 与 Windows 共享冲突重试，下载任务同版本并发登记由 `TaskRegistry.reserve` 原子去重；可选 LLM 调用达到在途上限时直接降级，避免超时遗留线程累积；备份恢复失败自动回滚（见“修复”）。
- 本地密钥文件加固（OPT-23）：新增 `mathcoach/security/secret_files.py`，教学 AI 与分析 AI 凭据改为同目录临时文件 + fsync + `os.replace` 原子写入，替换前保留 `.bak` 旧值备份；POSIX 目录 0700/文件 0600，Windows 使用 `icacls /inheritance:r /grant:r *SID:(F)` 仅保留当前账户访问；权限或加密失败返回提示而不阻断保存，并在设置页通知区展示；`MATHCOACH_SECRETS_ENCRYPTION=dpapi` 时在 Windows 使用 DPAPI 版本化信封 `dpapi-v1` 加密，缺平台/失败时明文回退并提示；清空凭据同时删除 `.bak`，拒绝写入符号链接；本机实测 icacls 后凭据文件 ACL 仅剩当前账户。

### 已知限制与注意事项

- **离线本地 AI 模型**：内置目录为静态元数据（7 类 56 系列 325 个公开版本），上游仓库地址、文件清单与许可证可能随上游变化；应用不捆绑推理引擎，需自备本地 OpenAI 兼容服务或配置 CLI/Python 后端；自动化测试使用本地 file/HTTP 夹具，未下载真实模型权重；默认关闭总开关，默认不下载也不接入任何本地模型。
- **本应用安全自检**：只检查 MathCoach 自有数据目录、SQLite 数据库、`.mcbak` 备份与本地密钥文件，不含病毒库或杀毒引擎，结果仅供参考；移动壳仅展示设置/报告界面，不提供原生全盘扫描与系统通知。
- **桌面与移动产物**：Windows/macOS 桌面产物未签名、未公证；v0.14.0 的 macOS 资产由 `macos-15-intel`（Intel x64）Runner 构建，未单独提供 Apple Silicon 原生包；Android release 未签名、iOS 无签名 IPA，双端 72 小时真机测试未执行。
- **界面与待排期项**：仪表盘“下一步推荐”已显示知识点名称，但掌握度列表仍显示原始 `card_id`；`optimization/strategy.py` 的 WAL 阈值死分支、`app.py` 单体装配拆分、周报收据/掌握历史 SQL 聚合下推等见 [系统优化报告（2026-12-27）](docs/system-optimization-report-2026-12-27.md) 第 7 节。
- **备份与升级**：恢复失败会自动回滚，但仍建议升级或恢复前手动保留一份 `.mcbak` 备份；口令加密依赖 `cryptography`，口令只从 `MATHCOACH_BACKUP_PASSPHRASE` 读取；主库 schema v5，恢复时拒绝主库版本高于当前应用的备份，升级后不要用旧版本打开同一数据库。
- **性能与视觉基线**：性能探针为单机临时库中位数，不构成 CI 硬阈值；本地 Windows 视觉回归使用 6% 宽松阈值，CI 严格阈值保持 0.5%。

### 验证

- 系统优化第二轮（2026-12-27）：新增 `tests/test_system_optimization_round2.py` 16 项全部通过；联合 `tests/test_security_self_check.py` 24 passed、2 skipped；改动面定向批次 220 passed、2 skipped（含备份恢复、周报/复习包/快照/性能、三层叙事、AI 练习、引导、优化 UI、本地模型、导入懒加载、App 冒烟与延迟）；`ruff check .` All checks passed、`compileall` 通过、`git diff --check` 无空白错误；新增 Python 行（1533 行）禁用措辞/待办标记扫描 0 命中；全量 `MATHCOACH_CONTENT_STRICT=1 python -m pytest -q`：**1256 passed, 8 skipped in 357.46s**（基线 1240 passed, 8 skipped）；本机探针：周报 85.1→38.4 ms、复习包 77.9→20.3 ms、慢 LLM 归因 2000.4→1504.8 ms。授权后同步仪表盘推荐展示卡片名与测试契约：定向 `tests/test_recommend_ui.py`、`tests/test_kc_ui.py`、`tests/test_mastery_ui.py`、`tests/test_ui_latency.py`、`tests/test_app_smoke_theme.py` 22 passed，全量 **1256 passed, 8 skipped in 337.10s**。详细改动与前后对比见 [系统优化报告（2026-12-27）](docs/system-optimization-report-2026-12-27.md)。
- 离线本地 AI 模型批次（2026-12-27）：`tests/test_local_models.py` 15 passed（覆盖默认不下载不接入、内置 7 类 56 系列 325 版本目录、扩展目录合并、全部版本下载与状态持久化、进度监控与取消、SHA-256 失败清理、HF 仓库解析、存储路径切换与安全校验、启用/禁用/卸载、HTTP/CLI/Python 后端与六类能力、不同版本接口调用、本地 Provider 接入与失败回退、导入懒加载、设置页 AppTest 全流程）；设置/Provider/懒加载定向 69 passed、2 skipped；全量 `MATHCOACH_CONTENT_STRICT=1 python -m pytest -q`：**1240 passed, 8 skipped in 483.90s**（上一轮 1225 passed, 8 skipped）；`ruff check .` All checks passed；`compileall` 通过；新增代码禁用措辞/待办标记扫描 0 命中。
- 全面优化批次（2026-12-26）：`tests/test_quality_audit_fixes.py` 新增 16 项回归全部通过；`ruff check .` All checks passed；`compileall` 通过；UI/契约/性能定向 115 passed，优化/召回定向 42 passed、1 skipped，内容校验定向 18 passed；全量 `MATHCOACH_CONTENT_STRICT=1 python -m pytest -q`：**1225 passed, 8 skipped in 419.24s**；新增代码行禁用措辞/待办标记扫描 0 命中；详细改动与量化探针见 [全面优化更新说明](docs/optimization-update-report-2026-12-26.md)。
- `MATHCOACH_CONTENT_STRICT=1 python -m pytest -q`：**1201 passed, 6 skipped in 391.35s**（上一轮 1199 passed, 7 skipped；新增 18 项模拟考试/侧栏/懒渲染通过，安装 Playwright 后视觉回归模块由跳过转为 2 项通过）；`ruff check .` 0 错误；`compileall` 通过；新增行与新增文件禁用措辞/待办标记扫描 0 命中。
- 视觉回归：`tests/test_visual_regression.py` 2 passed、`tests/test_visual_workflow.py` 4 passed；在临时 Streamlit 1.59.0 环境与 `VISUAL_MAX_DIFF_RATIO=0.005` 严格阈值下 6 passed；主环境 Streamlit 1.67.0 同样 6 passed。GitHub Actions `Visual regression`（run `51927795210`，分支 `ci/visual-regression-check` commit `61badf5`）Screenshot regression job 成功；首次跨平台运行 `51927303624` 因 Windows 与 Ubuntu Chrome 字体渲染差异（1.461%–3.960%）失败，已改用 CI 产物截图作为基线并复跑通过。
- 本应用安全自检：`tests/test_security_self_check.py` Windows 本机 8 passed、2 skipped（符号链接创建与 POSIX 权限位用例按平台跳过）；GitHub Actions 跨平台运行 `51942962453`（Python 3.12）确认 **Ubuntu latest 10 passed、macOS-15-intel 10 passed**（含符号链接与 POSIX 权限用例）；全量 `MATHCOACH_CONTENT_STRICT=1 python -m pytest -q`：**1209 passed, 8 skipped in 509.30s**（上一轮 1201 passed, 6 skipped + 本轮新增 8 项通过与 2 项平台跳过）；定向回归 `tests/test_import_laziness.py`、`tests/test_settings_ui.py`、`tests/test_p1`/`p2`/备份设置页/交互测试合计 46 passed、2 skipped；103 文件临时范围连续 5 次自检中位约 82 ms；`ruff check .` All checks passed；`compileall` 通过；移动壳未进行真机原生后台扫描验证，不提供原生全盘扫描与系统通知，详见 `docs/security-self-check.md`。
- 定向回归：改动相关单测 23 passed、App 冒烟与延迟相关 AppTest 22 passed；analytics/settings 相关 31 passed；步骤与导入延迟相关 55 passed；记忆层/练习单与调度相关 112 passed；优化器与导入延迟相关 45 passed、1 skipped；召回/学习/知识点相关 131 passed；符号/掌握度/设置/音频/复习相关 97 passed；教学/追问链相关页面与引擎 144 passed；导入延迟回归 18 passed；批次 C 相关设置/凭据/备份/导入延迟定向 136 passed、1 skipped；备份恢复核心与 CLI 10 passed；密钥加固 9 passed、1 skipped；备份设置页 AppTest 2 passed；知识点搜索筛选收藏相关定向 42 passed；知识点搜索、收藏持久化与游客隔离 AppTest 7 passed。

## [0.13.0] - 2026-12-25

### 新增

- 答题会话持久化：主小测、每日挑战与挑战赛刷新或重新进入后恢复题目序号、已答记录、提示层级与收据；游客模式仍不落盘。
- 会话快照增加 24 小时 TTL 与一次性恢复提示；主小测、每日挑战与挑战赛进入收尾页后自动清理快照。
- 新增原创二次元角色应用图标：1024 源图、透明/圆角版、Android 8+ 自适应与通知栏图标、iOS 14+ 全尺寸 AppIcon、Web/PWA 图标，以及生成脚本、清单与分发/安装文档。
- 新增最小 Android/iOS WebView 壳工程：接入现有 Streamlit 页面与图标，支持首次启动填写服务器地址、菜单修改地址、外链与下载处理；配套 `scripts/serve_mobile.py` HTTPS 启动脚本。
- 移动端局域网链路改为 HTTPS：`serve_mobile.py` 在 8443 终止 TLS，Streamlit 仅监听 `127.0.0.1:8501`；自动生成本地 CA 与包含当前局域网 IP 的服务器证书。
- 新增 `.github/workflows/mobile-build.yml`：Ubuntu 上编译 Android debug/release 并用 `aapt2` 校验 APK 为 HTTPS-only；`macos-15-intel` 上生成并编译 iOS 模拟器版本，校验产物 Info.plist 不含 ATS 放行。
- 新增安全合规的运行优化（后台）功能 `mathcoach/optimization/`：首次启动询问一次授权，四类动作（自库维护先备份再压缩、启动与判题预热、内存与进程自愈、可逆体验轻量档）全部受授权与确认门控；策略参数可动态调整并在读取时钳制；执行前只读展示范围与预期效果，支持一键回滚。
- 优化操作审计使用追加式 JSONL（`optimization/audit.jsonl`），每条记录带 `seq`、前后 SHA-256 哈希链与脱敏字段，支持 `audit --verify`、设置页 JSON/CSV 导出与 CLI 导出；备份与审计均不自动删除。
- 新增用户级后台服务适配器（Windows `schtasks` 用户任务、macOS LaunchAgent、Linux `systemd --user` timer）：先生成精确变更清单，经确认后执行，命令不经过 shell；卸载仅移除优化器自身创建的 plist/单元文件；提供 `python -m mathcoach.optimization` 的 `status/preview/run/rollback/audit/service` 子命令。
- 设置页新增“运行优化（后台）”区块（授权/动作/策略表单、执行计划与预期效果、手动确认执行、最近结果、一键回滚、服务安装/移除、审计查看与下载）；`app.py` 首屏后按授权在守护线程执行启动预热/自愈，不阻塞界面；`launch_desktop.py` 与 `mathcoach/launcher.py` 支持 `--optimize-service` 分派。
- 新增 `.github/workflows/tests.yml` 的 `optimization-compat` job：Ubuntu / Windows / macOS 三平台 Python 3.12 运行优化定向测试，wheel 冒烟增加 `import mathcoach.optimization`。
- 新增运行优化文档：[功能实现文档](docs/optimization/implementation.md)、[操作日志规范](docs/optimization/audit-log-spec.md)、[兼容性测试报告](docs/optimization/compatibility-test-report.md)、[用户操作指引](docs/optimization/user-guide.md)。
- 移动端后台运行优化：Android 新增默认关闭的可选后台轻量检查（系统 `JobScheduler` 约 60 分钟访问 `/_stcore/health`，5 秒超时、最多读取 256 字节、失败不重试；仅保留 `INTERNET` 权限，无前台服务/唤醒锁/开机广播/精确闹钟），新增按厂商跳转的“后台设置指引”，并在 `onStop/onStart` 暂停/恢复 WebView 定时器与中断未完成加载；iOS 新增默认关闭的可选 `BGTaskScheduler` 任务 `com.mathcoach.mobile.refresh`（仅声明 `fetch` 后台模式，ephemeral 会话 8 秒超时、过期取消），切后台停止加载并暂停媒体、过滤取消误报、Web 内容进程终止后自动恢复。
- 新增 [移动端后台优化文档](docs/mobile/background-optimization.md)：双平台后台规则与限制、问题点、优化实现、权限与审核合规、自动化验证结果、72 小时多机型真机测试方案/采集命令/报告模板与维护规范；同步更新 `mobile/README.md` 与 `tests/test_mobile_background.py` 静态契约测试。
- 新增“先学后做”学习模块：`mathcoach/learning/` 从现有知识卡片与学习卡片组装「知识点讲解、基础概念说明、典型例题分步解析」三节结构化内容；三节全部浏览才解锁知识点页“开始练习此知识点”（未完成时禁用并提示进度）；支持逐节标记存疑/备注/已解决，存疑自动关联后续练习考点、AI 练习卷题目与 AI 提示/答疑上下文；侧边栏新增“先学后做”入口，知识点页同步展示学习进度与练习门禁。
- 新增“AI 出题”模式：侧边栏独立入口，支持知识点范围（122 个多选）、难度（基础/进阶/挑战/混合）、题目数量（1–10）、题型（选择/填空/计算/应用题）；13 个跨学段代表知识点使用本地确定性参数化模板实时生成新题（含参考答案与分步解析），其余知识点从现有 366 题库按条件组卷并明确标注；练习卷提交后复用现有判题器批改，标注正确/错误/需人工核对并给出错因解析；正确题写入现有收据推进 BKT、错题写入现有错题本/复习队列，均受既有同意开关与游客模式约束。
- 新增 AI 三阶提示与上下文答疑：主陪练 QUIZ/HINT 与 AI 练习卷每题提供醒目的“获取AI提示”按钮，按“思路方向 → 关键步骤 → 部分推导”逐级递进并屏蔽最终答案（选择题不暴露正确选项，受 `hint_ceiling` 约束）；支持结合当前知识点/题目与存疑标记自由提问，明显无关请求拒绝并拉回当前场景，注入输入由 `detect_injection` 拦截；默认本地确定性路径保证离线与 2 秒内响应，配置 API Key 时可选用 LLM 做受校验的题目措辞增强/提示答疑，1.5 秒超时或泄露答案自动回退本地。
- 新增 `mathcoach/study/` 旁路库 `study-signals.sqlite3`（`MATHCOACH_STUDY_DB` 可覆盖，游客模式使用内存实现）保存学习进度、存疑、AI 练习卷、作答与提示/答疑事件；统一汇总学习时长、AI 练习正确率、AI 提示/提问频次与平均响应延迟；已纳入“清除全部学习数据”清理清单；`theme.py` 增加 `max-width: 768px` 小屏适配（列堆叠、触控按钮高度、输入字号与长文本换行）。
- 新增 [先学后做与 AI 双模式实现文档](docs/learning-ai-modes.md)，覆盖模块职责、学习门禁、出题模板与题库混合、批改与数据打通、三阶提示与安全边界、数据模型、移动端适配、13 个知识点全流程测试与已知限制。
- AI 出题新增“最近练习卷”恢复：表单与当前卷下方列出最近 6 份历史练习卷，支持重新打开应用后一键恢复；已批改卷通过 `load_paper` + `ai_attempts` 重建整卷结果直接回看参考答案、分步解析与错题解析（同一题多次提交取最新记录，回看不重复写入收据/错题），游客模式仅在当前会话内存恢复。

### 修复

- 修复 iOS 壳下载代理编译错误：`WKDownloadDelegate` 改为在 `webView(_:navigationResponse:didBecome:)` 中设置 `WKDownload.delegate`，移除不存在的 `WKWebView.downloadDelegate`。
- 修复表达式判题的定义域盲区：`x/x` 与 `1`、`(x²−1)/(x−1)` 与 `x+1` 化简后虽相等，但原式在部分点无定义，现按“需人工核对”处理；`log(exp(x))` 与 `x`、`sqrt(x²)` 与 `|x|` 按实数域判等价，`sqrt(x²)` 与 `x` 判不等价。
- 修复“清除全部学习数据”不彻底：补齐 `mastery_history` 与 `active_session`，并清理步骤、追问、召回、影子掌握、表示信号与草稿 6 个旁路库；清除后同时重置当前会话与草稿控件。
- 清除数据后对主库执行 WAL checkpoint 与 VACUUM；旁路库清理失败会在设置页提示，不再静默跳过。
- 修复主陪练 AI 提示状态跨会话残留：提示层级、旧提示、答疑与提问输入框键改为按 `engine.state.started_at` 会话标识隔离，重置会话或新会话重新从 L1 开始（与既有 `_step_state_key` 约定一致）。
- 修复“先学后做”进入练习后缺少返回入口：会话顶部新增“返回知识点列表”按钮，清除临时会话标志回到以当前卡片为焦点的知识点浏览页。
- 修复“先学后做”模式下知识点浏览“返回当前任务”误跳回练习会话的问题：浏览列表时仅清除 `kp` 查询参数并停留在列表。
- 代码审查清理：移除 11 个文件中 13 处未使用导入、`mathcoach/learning/progress.py` 未使用常量 `_SECTION_INDEX`、`_doubt_lines` 冗余空分支、无占位符 f-string、未使用解包变量、冗余 `Z` 替换与重复 `startswith` 判断，并为两处 `subprocess.run` 显式补 `check=False`。
- 兼容性补丁（控制台/代理/证书/数据/旧 WebKit）：
  - `serve_mobile.py`、`collect_android_bg_metrics.py`、`build_brand_icons.py`、`optimization.cli/service`、`mathcoach.launcher` 统一 UTF-8 标准输出，修复非 UTF-8 控制台或重定向（如 cp1252、计划任务）打印中文抛 `UnicodeEncodeError`。
  - 修复 `launch_desktop.wait_for_health` 在配置 `HTTP_PROXY` 等系统代理时回环健康检查被代理转发而超时的问题，改用无代理 opener 直连 `127.0.0.1`。
  - 修复 `serve_mobile.py` 离线局域网/多网卡地址探测回退 `127.0.0.1` 与证书 SAN 覆盖不足：新增主机名解析回退与可重复 `--extra-host`；新增 CA/服务器证书有效期、当前 CA 签发链与私钥匹配校验，CA 丢失/损坏/过期时自动重建并重签服务器证书。
  - 系统命令执行器 `_default_runner` 增加 `errors="replace"`，避免本地化 `schtasks/launchctl/systemctl` 输出在非当前编码下抛 `UnicodeDecodeError`。
  - 修复 `schema_version` 记录损坏/非数值导致 `TypeError` 的问题，统一转为可读 `RuntimeError` 并映射为首次启动可操作提示；补充旧版 v2 完整学习库升级与数据保留回归。
  - 庆祝 iframe 增加 `top/left/right/bottom` 定位回退，兼容不支持 CSS `inset` 的 iOS 14.0–14.4 WebKit。

### 优化

- 表达式判题改为常驻校验进程 + LRU 结论缓存：sympy 只导入一次，同一表达式对跨题目、跨刷新直接命中缓存；worker 统一使用 spawn，启动失败冷却 30 秒，首次渲染表达式题时预热；单次化简超时由 20 秒收紧到 8 秒，超时后自动重建 worker，且不缓存 UNVERIFIED 结论。
- 移动壳移除明文放行：Android 关闭 cleartext 与混合内容、仅 debug 构建通过 `debug-overrides` 信任用户 CA；iOS 移除 ATS 任意加载放行。两端只接受 `https://` 服务器地址并拒绝 `http://` 导航。
- `mathcoach/verify/symbolic.py` 的判题结论 LRU 缓存上限改为可动态配置（`configure_verdict_cache_limit`，范围 16–8192，默认仍为 512），并新增缓存上限/条目数与 worker 存活查询，供自愈动作调整与裁剪；不改变既有判题结果。
- 学习档案/仪表盘接入“学习行为数据概览”：在仪表盘与“学习档案”Tab 末尾以默认折叠的 expander 展示学习完成度、先学/AI/既有练习时长、存疑总数与未解决数、AI 练习卷与正确率、AI 提示/提问次数与平均响应延迟；统计异常仅提示不阻断既有仪表盘。
- 兼容性元数据：Windows 安装器声明 `MinVersion=10.0`（仅 Windows 10/11）；`pyproject.toml` 补充 Python 3.13/3.14 classifiers；新增 [系统资产台账](docs/compatibility/asset-ledger.md)、[兼容性补丁与测试报告](docs/compatibility/compatibility-patch-report.md)、[部署操作指引](docs/compatibility/deployment-guide.md)。
- 工程静态检查（OPT-01）：`pyproject.toml` 新增 `[tool.ruff]`（`target-version="py311"`、`line-length=100`、排除 `docs/mobile/static/assets`）与规则集 `F/E4/E7/E9/I/PLW/PIE`；`requirements.txt` 锁定 `ruff==0.17.8`；`.github/workflows/tests.yml` 新增 `Ruff lint` job，任意分支 push 与 PR 同步均自动执行 `python -m ruff check . --output-format=github`（问题直接注释到 PR 文件行），失败即阻断流水线，配合分支保护必需状态检查拦截不合规合并；清理 31 个文件的导入排序与 3 处规则告警（含 `study/store.py` 嵌套 `max` 等价展平），其余告警按既有约定用 `# noqa` 说明原因。
- UTF-8 启动样板统一（OPT-11）：新增 `mathcoach/console.py::configure_utf8_stdio()`（对 `sys.stdout/stderr` 的 `reconfigure(encoding="utf-8")` 做能力检测与异常保护），替换 `mathcoach/launcher.py`、`optimization/cli.py`、`optimization/service.py` 与 `scripts/serve_mobile.py`、`collect_android_bg_metrics.py`、`build_brand_icons.py`、`build_desktop.py`、`launch_desktop.py` 共 8 处重复实现；独立脚本在导入前显式注入仓库根路径，`launch_desktop.py` 冻结环境保持跳过路径注入，行为与此前等价。
- 测试分层与反馈提速（OPT-03）：`pyproject.toml` 注册 `unit/apptest/perf/visual/slow` markers 并启用 `--strict-markers`；`tests/conftest.py` 按测试文件自动追加 marker（AppTest/视觉标记 `slow`，性能预算文件标记 `perf`）；CI PR 仅运行 `pytest -q -m "not slow" --durations=15` 快速子集，main push / `workflow_dispatch` / 每日 20:00 UTC 定时任务运行全量；所有非 lint job 限 main/PR/定时执行，避免特性分支重复消耗。
- 新增 [工程化配置回归测试](tests/test_engineering_config.py)，覆盖 Ruff 规则与版本锁定、CI lint 阻断与触发范围、pytest markers 与分层步骤、conftest 自动分类、`configure_utf8_stdio` 幂等与异常容忍、UTF-8 逻辑单一实现。
- 仓储定向聚合查询（OPT-12）：`Repository`、`InMemoryRepository`、`SQLiteRepository` 新增 `card_practice_counts(card_id)`（收据数/错题数/待复习数）、`practice_counts_by_card()`（按知识点分组）与 `receipt_totals()`（收据总数与有效用时）；SQLite 新增 `idx_receipts_card_id`、`idx_mistakes_card_state` 索引（旧库打开时自动补齐）；新增 `card_practice_counts_for`、`practice_counts_by_card_for`、`receipt_totals_for` 兼容辅助函数，未实现定向接口的旧仓储/页面快照自动退回全量过滤；`ui/knowledge_browser.py::learning_status_for` 与 `app.py::_mastery_rows` 改用定向聚合，展示结果与旧实现逐项一致。
- 学习指标 SQL 聚合下推（OPT-17）：`StudyStoreProtocol` 新增 `study_metrics_aggregate()` 与 `StudyAggregate`；SQLite `StudyStore` 用 `COUNT/SUM` 聚合学习进度、存疑、练习卷、作答题与提示/提问事件，保留旧接口的窗口语义（最新 10000 份练习卷、100000 条作答、100000 条事件），损坏 JSON 练习卷继续跳过；`InMemoryStudyStore` 提供等价实现；`build_study_metrics` 优先走聚合并在旧实现上兼容回退，既有收据数量与用时改走 `receipt_totals()`；`study-signals.sqlite3` 新增 `paper_id`/`exercise_id`/`created_at` 相关索引（旧库打开自动创建）。
- 新增 [数据聚合与性能基准测试](tests/test_data_performance.py)：覆盖 SQLite/内存仓储定向计数与旧全量过滤等价、旧仓储/页面快照回退、`learning_status_for` 行为一致、1 万收据 + 1 万错题响应对比；学习指标 SQL/内存/旧列举三方等价（含损坏练习卷与窗口上限截断）、10 万作答 + 10 万事件响应对比。

### 验证

- `MATHCOACH_CONTENT_STRICT=1 python -m pytest -q`：1013 passed，6 skipped。
- CI pytest 矩阵新增 Ubuntu Python 3.13 / 3.14，覆盖本机使用的 3.14 与 spawn 启动方式。
- 图标资源静态校验：42/42 通过，共 60 个资源；真机与商店兼容性测试未执行。
- HTTPS 证书生成与地址输出（`--dry-run`）通过；本机 `https://127.0.0.1:8443` 健康接口与首页返回 200，WebSocket 握手返回 101。
- Android 壳已用 SDK 35 / AGP 8.7.3 / Gradle 8.13 编译通过 debug 与 release；APK 清单确认 `usesCleartextTraffic=false`，网络安全配置为 `cleartextTrafficPermitted=false`，debug 构建信任用户 CA；release APK 未签名。
- iOS 工程结构静态校验通过（XcodeGen 定义、Info.plist、18 个 AppIcon 槽位）；GitHub Actions（`macos-15-intel`，Xcode 16.4）已编译通过模拟器 Debug 版本并校验产物 Info.plist；本机 Windows 无 Xcode，未本地编译。
- 移动端 CI（commit `b0e820e`，run `51553842027`）：Android shell 与 iOS shell 两个 job 均 success；Android 编译 debug/release 并通过 `aapt2` HTTPS-only 校验，iOS 通过 `xcodegen generate` + `xcodebuild` 模拟器构建与 Info.plist 校验。
- 移动端 CI 工作流 YAML 与 `uses` 大版本固定通过 `tests/test_workflow_actions.py` 校验。
- 全量回归（Windows 11 x64 / Python 3.14.7 / pytest 9.2.0）：`MATHCOACH_CONTENT_STRICT=1 python -m pytest -q` 为 1013 passed，6 skipped，无失败。
- 运行优化定向测试：`tests/test_optimization_core.py`、`test_optimization_actions.py`、`test_optimization_service.py`、`test_optimization_ui.py` 共 36 passed，1 skipped（`test_guard_rejects_symlink` 因当前 Windows 账户无创建符号链接权限跳过），耗时 25.11s。
- 既有 AppTest 冒烟回归 `tests/test_app_smoke.py` + `tests/test_optimization_ui.py`：24 passed；`tests/test_docs.py` + `tests/test_workflow_actions.py`：12 passed。
- 临时数据目录冒烟：自库维护回收 380,928 字节、生成备份与 `manifest.json`、审计哈希链 6 条校验通过；体验优化一键回滚恢复原值。
- GitHub Actions 验证（commit `44fbc46`）：`Tests` run `51589044791` 全部 9 个 job success，其中 `optimization-compat` 三平台（ubuntu-latest / windows-latest / macos-15-intel，Python 3.12）与既有 pytest 矩阵、wheel 冒烟均通过；`Visual regression` run `51589044767` 通过。
- 视觉回归首轮（run `51587848619`）因新增首启询问横幅导致三态截图与既有基线差异失败；`tests/test_visual_regression.py` 在启动应用前预置 `optimizer.first_prompt_done=true` 隔离询问横幅后通过，询问流程仍由 AppTest 覆盖。
- 未执行项：macOS/Linux 真机交互与界面截图、三平台真实注册系统后台服务、跨机型毫秒级性能基准。
- 移动端后台优化验证：Android `assembleDebug assembleRelease` 本机构建通过（1m 4s），`aapt2` 确认 APK 仅 `INTERNET` 权限且包含非导出 `BackgroundRefreshJobService`（`BIND_JOB_SERVICE`、`usesCleartextTraffic=false`）；`tests/test_mobile_background.py` 6 passed，关联文档/工作流回归 18 passed。GitHub Actions 验证（commit `ca34f89`）：`Build mobile shells`（run `51594512764`）Android shell 与 iOS shell（`macos-15-intel` 模拟器编译及 `fetch` 后台声明/ATS 校验）均 success；`Tests`（run `51594512670`，9/9 job）与 `Visual regression`（run `51594512660`）均 success。双端 72 小时真机测试未执行（无真机环境，未编造耗电/留存率数据）。
- 先学后做与 AI 双模式测试：`tests/test_learning_and_ai_practice.py` 73 passed、`tests/test_learning_ai_ui.py` 6 passed（新增会话重置提示隔离、恢复最近练习卷、返回列表/返回当前任务、学习档案行为概览）；关联学习卡片/清理/核心回归 87 passed；扩大回归（AppTest 冒烟/端到端/会话/知识点/表示/依赖度/文档/视觉工作流）155 passed；全量回归 **1103 passed, 6 skipped in 319.66s**。覆盖 13 个知识点全流程场景（高中/本科/研究生、3 档难度、4 类题型）与 156 个模板组合，本地生成/批改/提示/答疑总耗时断言 <2 秒。
- 全量代码审查（2026-12-25）：工作区 793 个文件全部完成解析/导入/资源与敏感模式检查（0 语法错误、0 导入错误、0 裸 `except`、0 可变默认参数、0 危险调用/密钥命中）；Ruff 定向规则 `F401/F541/RUF059/PIE810/PLW1510/FURB162` 在 `mathcoach/`、`app.py`、`tests/`、`scripts/` 全部清零；`compileall` 通过；`tests/test_learning_ai_ui.py` 连续两次运行 6 passed；详细问题清单、修复、优化与新功能见 [全量代码审查与修复说明报告](docs/project-audit-report.md)。
- GitHub Actions 验证（commit `55acbbb`）：`Tests` run `51781698021` 9/9 job success（pytest 矩阵、optimization-compat 三平台、wheel 冒烟）；`Visual regression` run `51781698199` success。
- 兼容性补丁验证（2026-12-25，Windows 11 x64 / Python 3.14.7 / pytest 9.2.0）：新增 `tests/test_compatibility_patches.py` 19 passed；关联定向回归 97 passed、1 skipped；全量回归 **1122 passed, 6 skipped in 295.12s**；`compileall` 与 Ruff 定向规则通过；Android `gradlew.bat assembleDebug --offline` 退出码 0；`build_desktop.py --dry-run` 通过；性能抽样（冷导入约 2.86s、卡片加载 184ms、选择题判题 2.4µs、AI 出题 3 题 166ms、提示/答疑 0.32ms）无退化迹象。详细问题与未执行项见 [兼容性补丁与测试报告](docs/compatibility/compatibility-patch-report.md)。
- GitHub Actions 验证（commit `f6b9c7a`）：`Tests` run `51786327420` 9/9 job success；`Visual regression` run `51786327397` success；`Build mobile shells` run `51786327437` success（Android 与 iOS 壳构建均通过）。
- 批次 A 工程基线验证（2026-12-25，Windows 11 x64 / Python 3.14.7 / pytest 9.2.0）：`ruff check .` 0 错误且 `--output-format=github` 退出码 0，`compileall` 通过；新增 `tests/test_engineering_config.py` 7 passed，Ruff/workflow/文档/兼容性补丁关联测试 48 passed；PR 快速分层（`-m "not slow"`）909 passed、6 skipped、220 deselected，54.40s（墙钟 56.29s）；全量回归 **1129 passed, 6 skipped in 263.98s**（基线 1122 + 新增 7 项工程配置测试）。GitHub Actions 验证（commit `ba3ca7f`）：`Tests` run `51791887938` 10/10 job success（含 `Ruff lint`、五平台 pytest 全量矩阵、wheel 冒烟与 optimization-compat 三平台）；`Visual regression` run `51791887968` success。分支保护必需检查需在仓库设置中启用 `Ruff lint`。
- 批次 B 数据与性能验证（2026-12-25，Windows 11 x64 / Python 3.14.7 / pytest 9.2.0）：新增 `tests/test_data_performance.py` 7 passed；`ruff check .` 0 错误，`compileall` 通过；PR 快速分层（`-m "not slow"`）916 passed、6 skipped、220 deselected，59.34s（墙钟 61.39s，仍满足 ≤90s 目标）；全量回归 **1136 passed, 6 skipped in 270.93s**（基线 1129 + 新增 7 项数据聚合测试，0 失败）。本机基准：1 万收据 + 1 万错题旧全量聚合 160.9ms → 定向查询 1.6ms（单卡计数 0.05ms）；10 万作答 + 10 万事件旧全量列举约 786–814ms → SQL 聚合约 27–29ms（约降 96%，低于 50ms）。GitHub Actions 验证（commit `c6f859a`）：`Tests` run `51796892169` 10/10 job success（含 `Ruff lint`、Ubuntu 3.11–3.14 与 Windows 3.12 的 pytest 全量矩阵、wheel 冒烟、optimization-compat 三平台）；`Visual regression` run `51796892113` success。
- 系统更新操作验证（2026-12-25）：官方渠道确认 `v0.12.0` 为最新（本地 `main` = `origin/main` = `db270ec`，无更新包）；按标准流程完成完整备份（源码 bundle/zip、配置、环境快照、用户主库及 WAL，21 文件 25,759,611 字节，SHA-256 清单校验通过）、兼容性检查（Python/依赖/`pip check`/数据结构，无冲突）、幂等更新确认（`git pull --ff-only` 首次网络超时重试成功 `Already up to date`）、全量回归 **1136 passed, 6 skipped** 与性能对比（受控指标持平或优于历史基线；全量/快测墙钟受宿主机其他进程影响高于历史记录）；更新未改动代码、依赖、配置与用户数据。详见 [系统更新报告与审计记录](docs/system-update-report-2026-12-25.md)。

## [0.12.0] - 2026-12-10

### 新增

- 每题草稿纸：作答区旁新增独立草稿文本域，支持文字、公式与标注符号；变更后自动保存到本机独立 SQLite，刷新、切换题目或重新进入后按题恢复，支持一键清空。草稿不随作答提交，不参与判分、BKT 与 FSRS；游客模式仅保留在会话内存。

### 修复

- 修复新增草稿区后“再试一次”按钮顺序变化导致的 3 个 AppTest 回归；草稿读取或清空失败时回退会话内存并提示，不阻断答题。

### 验证

- `MATHCOACH_CONTENT_STRICT=1 python -m pytest -q`：952 passed，5 skipped。

## [0.11.0] - 2026-12-06

### 新增

- 依赖度主动防护：只读汇总收据、追问与步骤信号；连续出现半独立完成时，把主动请求提示暂时限制到 L2，连续两次答错、独立答对、换题或手动点击“恢复完整提示”都会解除。不改 BKT 公式、收据独立程度与 FSRS。
- 独立验证邀请：依赖度较高时，收据页提供一道无提示同类题，结果不计入收据、BKT 与错题本，可跳过。
- 多解策略检验：新增 `content/paths/*.yaml` 静态登记备选解法，检查点加载期过 verify 预检；收据后先验证关键一步，通过后才揭示路径名称与总结，不影响判分与掌握度。
- 本地步骤洞察：只读本机步骤库，聚合最近几次运行中反复出错的步骤，在分步填写区展示并提供到该步的追问锚点；不做跨用户同伴聚合。

### 验证

- `MATHCOACH_CONTENT_STRICT=1 python -m pytest -q`：942 passed，5 skipped。
- 新增 AppTest 覆盖：提示上限与手动恢复、依赖度收据观察与独立验证邀请、路径检查点通过后揭示、步骤卡点展示与追问锚点。

## [0.10.0] - 2026-11-28

### 新增

- REMSJ 元认知支架（小切片）：提示页按 L1–L6 映射复述题意、提取条件、关联概念、求解与说明理由；步骤判定新增步骤级错因映射，只做展示，不修改题级诊断、BKT 或 FSRS。
- 草稿原位标注：已判定步骤改为行内卡片，展示输入、判定徽标与可展开的“为什么这样判定”；错误步骤显示步骤级错因与对应 KC 动态讲解，不展示标准答案。
- 情境化仿真入口：讲解页新增切点斜率与向量合成两个参数可调情境，提供观察提示与做题衔接；情境探索不计入掌握度，不修改 BKT/FSRS/判分。
- 分步板书：为振幅周期与余弦定理题目配置 8 个步骤帧，含文字说明、图形状态、高亮元素与追问锚点；帧内数学声明先过 verify，失败或渲染异常自动回退文字。
- 余弦定理动态讲解：新增三角形边角图并注册为 `kc-hs-trig-005-f1` 动态讲解。
- 语音追问输入（可选）：新增本地 Whisper 转写与数学口语规范化，语音仅在本机转写；未安装依赖、转写失败或结果为空时回退文字输入。
- 行为信号驱动的表示降级：连续错误、追问未命中、提示请求、耗时异常等信号达到门槛时，把提示讲解降为具体例子；降级事件写入独立信号库并在下一次作答回填结果，不改 BKT/FSRS/verify。

### 验证

- `MATHCOACH_CONTENT_STRICT=1 python -m pytest -q`：900 passed，5 skipped。
- 新增 AppTest 覆盖：表示降级决策与回填、分步板书目录与渲染、余弦图、向量图、语音规范化与降级、草稿原位标注、REMSJ 阶段与步骤级错因、情境目录与参数。

## [0.9.0] - 2026-11-28

### 新增

- 教学链路：新增 KC 目录、教案生成与出题 Gate；提示阶梯 L3/L4 支持两级追问，试点范围为单一 KC `kc-hs-trig-002-f1`，所有追问内容经确定性生成并通过 verify 校验。
- 分步错误定位：hs-trig 全部 15 道题配置 29 个步骤，支持逐步判定、步骤库记录与步骤级 KC 影子掌握度；影子库独立存放，不写入正式 BKT。
- 草稿行为信号：记录步骤耗时、缺失步骤与放弃运行；快速正确、慢速/缺失/放弃分别映射到 KC 影子观测质量，不修改 BKT 公式。
- 智能练习册：按薄弱 KC、到期复习与迁移题配额选题，输出 Markdown/HTML 可打印练习册与选题理由。
- 可解释学情报告：以“结论—证据”结构展示统计结论；可选受限 AI 叙事，校验结论集合、数字白名单与因果词，失败时回退确定性模板。
- 相似题召回、错题变式与可打印练习单：错题可召回同知识点相似题，也可生成变式练习。
- KC 前置依赖图与修复建议：新增 `content/kc_prerequisites.yaml` 与只读 `RepairPlan`；仪表盘展示前置修复建议并优先推荐先修卡，不修改 FSRS 队列或正式 BKT。
- KC 动态可视化讲解：新增象限符号判定、补角公式、振幅与周期三个 KC 级组件，在知识点浏览页、答错步骤与错因诊断页按需展示。
- 交互延迟优化：周报 AI 叙事改为按需生成并按报告签名缓存；仪表盘/周报使用单次只读快照；KC 影子库批量读取并在步骤写入后失效；小测答案区改为表单，分步填写与可视化改为片段化渲染。

### 修复

- 步骤判定兼容上标、乘除号、负号与 NFKC 归一化，避免 `sin²x` 等写法被误判。
- KC 影子库不存在时不再创建空库；无数据或磁盘异常时展示与推荐自动回退为空结果。
- 周报叙事在无统计结论、模型不可用或输出不合规时保留确定性报告，不阻断周报展示。
- 步骤运行切换卡片、重置或重开时自动标记放弃，避免未结算运行长期挂起。

### 验证

- `MATHCOACH_CONTENT_STRICT=1 python -m pytest -q`：816 passed，5 skipped。
- 新增 AppTest 覆盖：分步填写与放弃、周报叙事按需生成、前置修复 UI、KC 动态讲解入口与渲染失败降级。

## [0.8.0] - 2026-11-27

### 新增

- 诊断页提供三个下一步动作：去复习先修卡、看学习卡片，以及按同卡其他题生成的「练同类题」小复习包。
- 收据页新增 L6 费曼复述入口，按标准思路的关键片段覆盖率记录 `restatement_quality`（完整 / 部分 / 待补充）；复述不改变判分与独立程度，待补充时回流复习状态。
- 仪表盘“下一步推荐”接入 BKT 掌握度：先修满足的卡片按掌握度从低到高排序，错题卡仍优先，依据中显示 BKT 掌握度。
- 仪表盘“下一步推荐”增加“推荐开始”按钮，一键切换到推荐第一张卡片并回到陪练页。
- 掌握度更新写入历史快照，周报新增“掌握度变化”，对比本周基准与最新值并展示变化最大的卡片。
- L6 复述结果回流：待补充的复述在本题已有错题记录时补记一次半独立复习，连续独立次数清零，掌握概率不变。

### 修复

- 提示后答对被 FSRS 记为 `AGAIN` 并重置稳定性：现在按最高提示层级映射为 `HINTED`，不再当作遗忘；SM-2 模式下同样按提示档位计算间隔。
- 复习登记与诊断确认重复推进 BKT 掌握概率：`record_review` 不再更新掌握度，诊断确认只改错因，收据与显式复习各推进一次。
- 提示后答对在 BKT 中与独立答对同等计权，掌握概率虚高：现在只按一半学习增益更新，独立答对与答错保持标准 BKT。
- “今天到期 / 今日待复习”把尚未到期的题目计入：统计现在截止到本地当天结束。
- 三维可视化把竖直平面画在 z=0：现在按平面法向选择 x/z 或 y/z 网格。
- Windows 上 Streamlit 会把 `app.py` 装入 `sys.modules["__main__"]`，符号验证的 spawn 子进程因此重跑整页，`expr` 题始终被判为“无法自动核对”；子进程启动时临时隐藏主脚本路径，只执行验证 worker。
- 0.7.2 将 Windows 符号验证超时放宽到 20 秒只改变了等待时间，未修复上述根因；本次一并更正。

### 验证

- `MATHCOACH_CONTENT_STRICT=1 python -m pytest -q`：553 passed，5 skipped。
- AppTest 端到端覆盖：讲解 → 小测 → 收据 → L6 复述 → 结算 → 仪表盘 → 周报 → 重启持久化。
- 本地启动 Streamlit 首页返回 HTTP 200，启动日志无异常。

## [0.7.2] - 2026-11-24

### 新增

- 以 Apache License 2.0 发布，新增 `LICENSE`、`NOTICE` 与包元数据（license、readme、authors、classifiers、project.urls）。
- 新增 `CONTRIBUTING.md`、`SECURITY.md`、`CODE_OF_CONDUCT.md`、Issue 表单与 PR 模板。
- README 新增界面截图与架构数据流图；补充贡献与许可证入口。
- 新增独立单元测试 CI（PR/push，Ubuntu 3.11/3.12 + Windows 3.12）。

### 修复

- `pip install .` 缺少 `plotly` 依赖，导致可视化页在包安装模式下 ImportError。
- Windows 上 Streamlit 已加载时，符号验证子进程冷启动约 8 秒，超过 5 秒超时，导致 `expr` 题被判为“无法自动核对”；Windows 超时上限调整为 20 秒。
- README 与 `docs/install.md` 的版本号、资产文件名已与当前版本对齐；`docs/install.md` 关于仓库无 CHANGELOG 的过时说明已更正。

## [0.7.1] - 2026-11-22

### 修复

- 本地 `secrets.local` 损坏或包含非 UTF-8 内容时，不再导致启动或设置页崩溃，按未配置密钥处理。
- 课程/卡片/先修/叙事 YAML 读取或解析失败时，统一转为可读的 `ContentError`，启动页显示错误而不是原始 traceback。
- 知识点树、年级索引与学习卡片遇到非 UTF-8 文件时安全降级，不再让知识点页或年级页崩溃。
- 导出目录不可写时，导出页显示失败原因，不再抛出未捕获异常。
- AI 配置保存到不可写位置时显示错误，不再中断设置页。
- 修正嵌入 shader 的第三方归属说明，明确代码以内联常量分发。

### 打包

- `pip install .` 生成的 wheel 现在包含 `content/learning_cards/*.md`（122 个学习卡片）和 `static/overlay/`（庆祝动效资源）。
- 新增打包配置回归测试，避免学习卡片或 static 资源再次从 wheel 中遗漏。

### 验证

- `MATHCOACH_CONTENT_STRICT=1 python -m pytest -q`：507 passed，1 skipped。
- Streamlit 冒烟覆盖 10 个功能模式、g1 空状态、g10 有内容与 390px 移动宽度；无页面错误或控制台错误。
- Linux PyInstaller 构建成功，产物约 600 MB；打包产物以 `--streamlit-server` 启动后健康检查通过，首页返回 HTTP 200。
- Linux 原生窗口、Windows/macOS 安装包与 Chrome 视觉基线未在当前环境验证。

### 已知限制

- 视觉回归基线依赖 Chrome，本地无 Chrome 时跳过；CI 仍使用 Chrome 执行。
- Windows/macOS 安装、卸载与签名流程需在对应系统验证。
- Linux 原生窗口需要 GTK/Qt 后端，当前构建只验证了本地服务启动。
- 依赖未提供锁文件；`openai` 使用 `>=1.30` 的下界，升级大版本前需重新跑连接测试。
- API Key 通过进程级环境变量接入，当前按本地单用户应用设计，不建议直接作为多用户 Web 服务部署。

## [0.7.0] - 2026-11-21

- 增加按年级/难度浏览与课程级年级映射。
- 增加知识点树、学习卡片、解析与错因定位、学习闭环状态。
- 增加桌面安装包、更新检查与安装文档。
