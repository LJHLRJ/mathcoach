# Changelog

## [Unreleased]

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
