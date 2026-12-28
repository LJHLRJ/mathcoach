# MathCoach 系统资产台账（已发行版本与运行平台）

日期：2026-12-28

数据来源：仓库 Git 标签（24 个正式 tag）、`CHANGELOG.md`、`docs/releases/`、`docs/install.md`、`docs/packaging/desktop-packaging-plan.md`、`mobile/README.md`、`.github/workflows/`、`pyproject.toml` 与 `requirements*.txt`。

说明：台账只记录仓库可验证的事实；“未验证/未执行”项如实标注，不将静态检查或 CI 模拟器构建等同于真机验证。

## 1. 概览

- 正式发行标签：**24 个**（`v0.1.0` 至 `v0.14.2`），最新正式版本 **v0.14.2（2026-12-28）**。
- 运行系统：桌面端（Windows x64、macOS）、Linux 源码/服务端、Web 本地浏览器、Android WebView 壳、iOS WKWebView 壳，以及可选的后台优化服务与移动端 HTTPS 代理。
- 运行时：Python `>=3.11`（CI 覆盖 3.11–3.14，本机 3.14.7）；核心依赖声明区间见第 4 节。
- 数据契约：主库 `mathcoach.sqlite3` schema v5（迁移 1→5 + 增量表）、多套独立旁路 SQLite 库、会话快照版本化、文本导出格式。

## 2. 已发行版本台账

| 版本 | 标签日期（UTC/本地） | 标签提交 | 核心功能与主要变更 | 已知问题 / 兼容性备注 | 运行环境 / 产物 |
|---|---|---|---|---|---|
| v0.1.0 | 2026-11-20 | `b2679e9` | 首个可运行版本：讲解→小测→收据主循环、SQLite 记忆层（收据/错题/复习队列）、SM-2 简化调度、先修链诊断、学习包导出、桌面打包脚本；mistakes v2 迁移（SM-2 三列） | 早期版本无自动更新/安装器；后续版本补齐 | 源码运行（Python 3.11+）；Windows/macOS 打包脚本 |
| v0.2.0 | 2026-11-20 | `e7de8f0` | 新增桌面发布工作流（Release 资产自动构建） | Windows 构建输出路径问题在 0.2.2 修复 | 源码 / Release 工作流 |
| v0.2.1 | 2026-11-20 | `894a918` | 修正 CI 下 AppTest 入口路径 | — | 源码 / CI |
| v0.2.2 | 2026-11-20 | `78bf4bb` | 修复 Windows 构建输出 | 符号验证超时在 0.2.3 放宽 | Windows 桌面 |
| v0.2.3 | 2026-11-20 | `44fff2d` | 延长 Windows 符号验证超时 | 仅改等待时间；根因（spawn 重跑整页）在 0.8.0 修复 | Windows 桌面 |
| v0.3.0 | 2026-11-20 | `af92aae` | GitHub Release 更新检查、侧边栏“关于与更新”、Windows Inno Setup 安装器、macOS DMG 脚本 | 安装器输出路径在 0.3.1 修正 | Windows 安装器 / macOS DMG |
| v0.3.1 | 2026-11-20 | `1de2e81` | 修正 Windows 安装器输出路径 | — | Windows 安装器 |
| v0.4.0 | 2026-11-20 | `39f415a` | BKT 掌握度表与概率展示、叙事进度 UI、下一步推荐、先修缺口混合复习包、构建输出目录参数 | 掌握度与复习调度的重复推进问题在 0.8.0 修复 | 源码 / 桌面 |
| v0.5.0 | 2026-11-21 | `62ba9c3` | 界面布局重构（卡片/标签页/主题）、Material 图标、语义反馈与进度条、可访问性与对比度测试、CI 截图视觉回归 | 视觉基线依赖 CI Chrome | 桌面 / Web |
| v0.5.1 | 2026-11-21 | `de78097` | 未签名首次运行文档、安全测试覆盖文档、CI 默认严格内容模式 | — | 文档 / CI |
| v0.6.0 | 2026-11-21 | `9e2274e` | 设置页 MVP：AI 配置、调度选项、新卡占比、字号/主题、复习提醒、审计查看、数据隐私控制 | 不保存明文密钥到导出/跟踪文件 | 桌面 / Web |
| v0.6.1 | 2026-11-21 | `d6728bd` | Windows 跳过 POSIX 密钥权限断言 | — | 测试适配 |
| v0.7.0 | 2026-11-21 | `bb33d6a` | 知识点树、学习卡片、按年级/难度浏览、错因定位、学习闭环；动态 shader 背景与庆祝动效；跨浏览器与 pywebview 验证文档 | Linux 原生窗口需 Qt/GTK 后端；macOS 未签名；依赖无锁文件 | Windows / macOS / 源码 |
| v0.7.1 | 2026-11-22 | `3bb16b6` | 本地文件/导出/密钥/YAML 非 UTF-8 容错；年级深链同步；wheel 补齐学习卡片与静态资源；CHANGELOG | Windows/macOS 安装包与签名未在对应系统验证；Chrome 视觉基线 | 桌面 / Python 包 |
| v0.7.2 | 2026-11-24 | `346a70f` | Apache-2.0 许可证与社区文件；声明 plotly 依赖；Windows 符号超时放宽至 20s；CHANGELOG/截图/架构图；独立单测 CI（Ubuntu 3.11/3.12 + Windows 3.12）与 wheel 冒烟 | 无锁文件；`openai>=1.30` 无上界；仅本地单用户定位 | 桌面 / CI |
| v0.8.0 | 2026-11-27 | `ba2489f` | 诊断后复习/学习卡片/同类题入口；L6 费曼复述质量；推荐接入 BKT；掌握度历史与周报变化；修复 FSRS 提示后答对、BKT 重复推进/半权、当天到期统计、三维平面、**Windows spawn 重跑整页根因** | 553 passed，5 skipped | 桌面 / 源码 |
| v0.9.0 | 2026-11-28 | `c9b0cc4` | 教学链路（KC 目录/教案与出题 Gate/L3–L4 追问）、分步判定与影子掌握度、草稿行为信号、智能练习册、可解释学情报告、相似题召回/错题变式/练习单、KC 前置依赖修复建议、KC 动态可视化、交互延迟优化 | 步骤判定 NFKC 归一化、影子库缺失与叙事降级在 0.9.0 同版修复；816 passed，5 skipped | 桌面 / 源码 |
| v0.10.0 | 2026-11-28 | `076eb00` | REMSJ 元认知支架、草稿原位标注、切点斜率/向量合成情境仿真、分步板书、余弦定理动态讲解、可选本地 Whisper 语音、行为信号驱动表示降级 | 语音为可选依赖（`faster-whisper>=1.0`），缺失时隐藏入口；900 passed，5 skipped | 桌面 / 源码 |
| v0.11.0 | 2026-12-06 | `ab3a365` | 依赖度主动防护（提示上限 L2 与恢复）、独立验证邀请、多解路径检查点、本地步骤洞察 | 只读本机数据；942 passed，5 skipped | 桌面 / 源码 |
| v0.12.0 | 2026-12-10 | `3b53329` | 每题草稿纸与本地自动保存（`scratchpad.sqlite3`）、一键清空、游客内存回退、修复按钮顺序回归；Release 资产：`MathCoachSetup-0.12.0.exe`、`MathCoach-windows.zip`、`MathCoach-0.12.0.dmg`、`MathCoach-macos.zip`（SHA256 见 `docs/install.md`） | 952 passed，5 skipped；Windows/macOS 产物未签名 | Windows x64 / macOS 安装包 |
| v0.13.0 | 2026-12-25 | `ebdffa6` | 汇总 v0.12.0 后 Unreleased：答题会话持久化与 TTL 清理；原创角色全平台图标；Android/iOS WebView 壳、局域网 HTTPS 代理与移动后台轻量检查；安全合规运行优化（后台）与哈希链审计；先学后做 + AI 出题/三阶提示/上下文档疑及学习旁路库；全量代码审查与兼容性补丁（UTF-8/代理/证书/旧 WebKit/数据容错）；工程基线（Ruff 门禁、测试分层、统一 UTF-8 启动工具）；数据与性能优化（仓储定向聚合、学习指标 SQL 聚合下推）；Release 资产：`MathCoachSetup-0.13.0.exe`、`MathCoach-windows.zip`、`MathCoach-0.13.0.dmg`、`MathCoach-macos.zip`（SHA256 见 `docs/install.md`） | 1136 passed，6 skipped；双端 72h 真机与签名上架未执行；Windows/macOS 产物未签名；资产经 `release-desktop` workflow_dispatch（run `51811298447`）构建上传，macOS 产物由 `macos-15-intel`（x64）Runner 构建；兼容性补丁见 [compatibility-patch-report.md](compatibility-patch-report.md) | Windows x64 / macOS 安装包 / 移动壳 / Python 包 |
| v0.14.0 | 2026-12-27 | `0a6fa25` | 汇总 v0.13.0 后 Unreleased：离线本地 AI 模型集成部署（7 类 56 系列 325 版本，默认不下载不接入，HTTP/CLI/Python 后端与扩展目录）；模拟考试模式；学习数据备份与恢复（可选口令加密、恢复失败自动回滚）；本应用安全自检；系统优化第二轮（LLM 1.5s 预算、仓储定向聚合与懒加载快照、自检状态门控、错误文案脱敏、推荐显示卡片名、键盘焦点样式）；用户手册/运维/API 文档 | `release-desktop` 工作流在 Windows 测试阶段因并发测试偶发失败未生成桌面资产；已由 v0.14.1 取代，标签保留为历史版本 | 源码 / 无桌面资产 |
| v0.14.1 | 2026-12-27 | `38737c1` | v0.14.0 补丁：`local_models/storage.py::save_state` 增加同路径进程内互斥锁并将 Windows `os.replace` 冲突重试延长到 8 次，修复状态文件并发写入偶发失败；重新构建桌面资产：`MathCoachSetup-0.14.1.exe`、`MathCoach-windows.zip`、`MathCoach-0.14.1.dmg`、`MathCoach-macos.zip`（SHA256 见 `docs/install.md`） | 1256 passed，8 skipped（代码提交 `205fc53`）；`release-desktop` run `52120775728` Windows 与 macOS 作业均成功（含全量测试）；双端 72h 真机与签名上架未执行；Windows/macOS 产物未签名；macOS 由 `macos-15-intel`（x64）Runner 构建 | Windows x64 / macOS 安装包 / 移动壳 / Python 包 |
| v0.14.2 | 2026-12-28 | `8f71cd0` | 移动端完整适配（320–768px 响应式与触控、44px 触控目标、Android/iOS 壳文件选择上传、HTTPS 代理 gzip 与有界压缩缓存）与收尾修复（设置页触控目标、显式声明 `numpy>=1.26`、文档相对链接、版本与变更记录统一）；Release 资产：`MathCoachSetup-0.14.2.exe`、`MathCoach-windows.zip`、`MathCoach-0.14.2.dmg`、`MathCoach-macos.zip`（SHA256 见 `docs/install.md`） | 1282 passed，8 skipped；`release-desktop` run `52313098507` Windows 与 macOS 作业均成功（含全量测试）；真机 Android 8–16 / iOS 14–18、WebKit 引擎与 iOS 壳 Xcode 编译未执行；Windows/macOS 产物未签名；macOS 由 `macos-15-intel`（x64）Runner 构建 | Windows x64 / macOS 安装包 / 移动壳 / Python 包 |

## 3. 运行平台与系统台账

| 系统/平台 | 最低与推荐环境 | 构建/运行产物 | 核心功能模块 | 历史已知问题与当前状态 |
|---|---|---|---|---|
| Windows x64 桌面 | Windows 10/11 x64；Python 3.11/3.12 构建（CI 3.12）；WebView2 Runtime；.NET Framework > 4.0 | `MathCoachSetup-<ver>.exe`（Inno Setup 按用户安装）、`MathCoach-windows.zip`（便携版） | Streamlit 本地服务 + pywebview 原生窗口；全部学习功能与本机 SQLite | 未签名 SmartScreen；缺少 WebView2 时需手动安装；历史符号验证超时（0.2.3/0.7.2 放宽，0.8.0 根治）；本轮补充安装器 `MinVersion=10.0` 与 UTF-8 输出/代理绕过补丁 |
| macOS 桌面 | macOS 11+；Python 3.11/3.12 构建；Cocoa/WebKit（无 .NET/WebView2） | `MathCoach-<ver>.dmg`、`MathCoach-macos.zip` | 同 Windows 桌面 | 未签名/未公证需右键打开或 `xattr -cr`；v0.14.1/v0.14.2 由 `macos-15-intel`（x64）Runner 构建，未单独提供 Apple Silicon 原生包；无本地 macOS 真机验证 |
| Linux（源码/服务端） | 现代发行版；Python 3.11–3.14；无需桌面 GUI（源码运行或 `--streamlit-server` 模式） | 无官方桌面安装包；wheel 可用 | Streamlit Web + 可选用户级 systemd timer | PyInstaller 原生窗口缺 Qt/GTK 后端（已在 `docs/install.md` 给出规避）；systemd `--user` 需用户会话；运行优化测试已覆盖 Linux 3.12 |
| Web 本地浏览器 | 最新版 Chrome / Edge / Firefox / Safari；Streamlit `>=1.59`（本机 1.67.0，CI 视觉回归固定 1.59.0） | `streamlit run app.py`；`http://127.0.0.1:8501` | 全部页面与组件（含 Plotly 可视化、`st.fragment`、`st.skeleton`、文件导出、更新检查） | 无登录鉴权，仅本机监听；`serve_mobile.py` 代理时仅限可信局域网；iOS 14 旧 WebKit 对 `:has()`/`inset` 支持有限（本轮为庆祝 iframe 补 `top/left/right/bottom` 回退） |
| Android WebView 壳 | Android 8.0+（minSdk 26），targetSdk/compileSdk 35；JDK 17；AGP 8.7.3；Gradle 8.13；Android SDK 35 | 源码工程 `mobile/android`（debug/release APK 本机与 CI 可编译；release 未签名） | HTTPS-only WKWebView/WebView 加载 PC 端服务、地址配置、下载/外链、可选 JobScheduler 后台健康检查（默认关闭）、生命周期暂停/恢复、厂商后台设置指引 | release 仅信任系统 CA、debug 才信任用户 CA；无真机矩阵与签名发布；targetSdk 35 通过 `windowOptOutEdgeToEdgeEnforcement` 保持系统栏留白；本轮重新离线构建 debug 通过 |
| iOS WKWebView 壳 | iOS 14.0+；Xcode 15+（CI 使用 `macos-15-intel` Xcode 16.4）；Swift 5 | 源码工程 `mobile/ios`（XcodeGen 生成）；CI 模拟器 Debug 构建；无签名 IPA | HTTPS-only WKWebView、Safari 外链、iOS 14.5+ 附件下载、可选 BGTaskScheduler 后台健康检查（默认关闭）、前台/后台加载与媒体控制 | 仅 CI 模拟器编译与 Info.plist 校验，无真机/上架；`pauseAllMediaPlayback` 等 API 已按 iOS 15/14.5 做 `#available` 守卫；本地 CA 需安装并完全信任 |
| 移动 HTTPS 服务（PC 代理） | Python 3.11+；`cryptography>=42`（`requirements.txt` / `requirements-mobile.txt`）；局域网 8443 可入站 | `scripts/serve_mobile.py`；证书位于 `mobile/certs/`（gitignore） | Streamlit 仅监听 127.0.0.1:8501；TLS 1.2+ 终止、HTTP 感知 gzip 压缩与有界压缩缓存、keep-alive/请求体转发、WebSocket 原始双向转发；本地 CA/服务器证书生成与按 IP 重签 | 首次/重装设备需信任本地 CA；离线或多网卡时旧版 IP 探测可能退回 127.0.0.1、CA 丢失后旧服务器证书链失效（已补丁修复并支持 `--extra-host`）；代理不记录请求体与学习数据 |
| 可选后台优化服务 | Windows 任务计划程序 / macOS LaunchAgent / Linux systemd user timer；Python 3.11+ | `python -m mathcoach.optimization service install --confirm` | 周期自库维护（先备份再压缩）、启动预热、自愈、可逆体验优化；追加式哈希链审计与回滚 | 不写入系统级配置、不联网；CI 三平台兼容 job 覆盖；真实注册系统服务需用户确认与对应系统环境 |
| 可选 AI / 语音扩展 | OpenAI 兼容接口（`openai>=1.30`，本机 3.58.0）；`faster-whisper>=1.0`（语音） | 环境变量或 `~/.mathcoach/secrets.local` | LLM 仅做受校验措辞/答疑增强，1.5s 超时回退本地；语音仅本机转写，失败回退文字 | 无 Key 时完全离线模板运行；不联网、不上传学习数据；密钥文件损坏按未配置处理 |

## 4. 依赖与运行环境矩阵

| 组件 | 声明区间 | 本机验证版本 | CI / 证据 | 兼容性结论 |
|---|---|---|---|---|
| Python | `>=3.11` | 3.14.7 | Ubuntu 3.11/3.12/3.13/3.14；Windows 3.12 | 全仓 394 个 Python 文件按 3.11 语法解析通过；CI 全矩阵通过 |
| streamlit | `>=1.59` | 1.67.0 | 视觉回归固定 1.59.0 通过；1.59 wheel 静态核对 `tabs(default/key/on_change)`、`plotly_chart(width=)`、`container(key=)`、`skeleton`、`form(enter_to_submit=)` 均存在 | 下界 API 兼容；无上界锁定，升级前需回归视觉与关键 AppTest |
| plotly | `>=5.0` | 7.1.0 | 使用 `graph_objects` 基础 API | 5.x–7.x 兼容（仅标准 Figure/Scatter/Surface 等） |
| pydantic | `>=2.7` | 2.14.4 | 使用 `BaseModel/model_validate_json/ConfigDict` | 2.x 兼容 |
| PyYAML | `>=6.0` | 6.0.4 | `safe_load` 与内容校验 | 兼容 |
| openai | `>=1.30` | 3.58.0 | `OpenAI(...).chat.completions.create` 与 `response_format` | 1.x/3.x 基础接口兼容；无 Key 时离线 |
| sympy | `>=1.12` | 1.14.0 | 白名单解析与符号验证 worker | 使用稳定 API；与 Python 3.11–3.14 组合已由 CI 覆盖 |
| platformdirs | `>=4.0` | 4.14.8 | `user_data_dir("mathcoach")` | 兼容 |
| cryptography | `>=42`（`requirements.txt`） | 51.0.1 | 备份口令加密 scrypt + AES-256-GCM；证书 `not_valid_after_utc` 等 API（含旧版回退） | 兼容；缺失时明文备份可用、加密备份返回明确错误，`serve_mobile.py` 给出安装提示 |
| pytest（开发） | `>=8.0` | 9.2.0 | 全量测试 | 兼容 |
| 打包依赖（可选） | `pyinstaller>=6.11,<7`、`pywebview>=5.3,<6` | 未安装于运行 venv | `release-desktop.yml` 使用 Python 3.12 构建 | 与 Python 3.13+ 未声明；构建建议 3.11/3.12 |
| 视觉依赖（可选） | `streamlit==1.59.0`、`playwright==1.61.0`、`Pillow>=10`、`numpy>=1.26` | playwright 未安装 | 视觉回归 CI 通过 | 基线绑定 Streamlit 1.59.0 |
| 语音依赖（可选） | `faster-whisper>=1.0` | 未安装（`voice_available()` 返回 False） | 单元测试以注入模拟验证 | 缺失时安全隐藏入口 |
| 移动证书依赖 | `cryptography>=42` | 51.0.1 | 本轮新增本地证书链/TLS 握手测试 | 兼容 |

## 5. 数据资产与跨版本契约

| 资产 | 位置 / 环境变量 | 版本/结构 | 兼容策略 |
|---|---|---|---|
| 主学习库 | `mathcoach.sqlite3`（`MATHCOACH_DB`） | schema v5：`receipts/mistakes/review_queue/audit_log/daily_challenge/challenge_results/mastery/mastery_history/active_session/profile/consent/settings/schema_version` | `schema_version` 逐级迁移 1→5；增量表每次打开 `IF NOT EXISTS` 并回填掌握度历史；高于当前版本明确拒绝并提示升级；记录损坏转为可读错误 |
| 步骤库 | `steps.sqlite3`（`MATHCOACH_STEP_DB`） | `step_runs` + `step_attempts`；`_migrate()` 补 `step_count/missing_steps/abandoned` | 旧库自动补列 |
| 追问库 | `dialog.sqlite3`（`MATHCOACH_DIALOG_DB`） | `dialog_events` 等 | 独立库，缺失/异常自动降级 |
| KC 影子掌握库 | `kc-mastery.sqlite3`（`MATHCOACH_KC_DB`） | 影子掌握度与样本量 | 不存在时不创建空库，读取失败回退空结果 |
| 召回库 | `recall.sqlite3`（`MATHCOACH_RECALL_DB`） | 召回历史 | 只读/写入失败不阻断 |
| 表示信号库 | `representation.sqlite3`（`MATHCOACH_REPRESENTATION_DB`） | 表示降级事件与回填 | 同上 |
| 草稿库 | `scratchpad.sqlite3`（`MATHCOACH_SCRATCH_DB`） | `scratch_entries(exercise_id, content, updated_at)` | 独立库；游客模式仅内存 |
| 学习/AI 旁路库 | `study-signals.sqlite3`（`MATHCOACH_STUDY_DB`） | `learning_sections/learning_doubts/ai_papers/ai_attempts/ai_tutor_events` | 与主库同目录；已纳入“清除全部学习数据” |
| 会话快照 | 主库 `active_session` 单行 JSON | 主小测 `version=2`；每日挑战/挑战赛 `version=1`；24h TTL | 版本不符、卡片/题目不匹配、过期或损坏均丢弃并新建，恢复失败清理快照 |
| 设置 | 主库 `settings` 表（JSON 值） | 键值映射 | `AppSettings.from_mapping` 对缺失/非法枚举/超界数值回落默认；损坏 JSON 跳过 |
| 导出包 | 用户指定目录（拒绝仓库内） | 4 个文本文件：学习包/收据/错题 Markdown + Anki TSV | 纯文本向后可读；不含密钥、不写 `.apkg` |
| 审计与优化 | `~/.mathcoach/optimization/`（审计 JSONL、备份、状态） | 审计 `schema_version=1`，SHA-256 哈希链 | 追加写入、不自动删除；备份保留供回滚 |

## 6. 历史已知问题与状态归档

| 编号 | 问题 | 引入/影响版本 | 状态 |
|---|---|---|---|
| H-01 | `pip install .` 缺 `plotly` 依赖导致可视化页 ImportError | v0.7.1 | 已在 v0.7.2 修复 |
| H-02 | Windows 上符号验证 spawn 子进程重跑整页，`expr` 题始终“无法自动核对” | v0.2.3–v0.7.2（超时放宽仅缓解） | 已在 v0.8.0 根治 |
| H-03 | `secrets.local`/YAML/学习卡片非 UTF-8 导致启动或页面崩溃 | v0.7.0 及以前 | 已在 v0.7.1 修复 |
| H-04 | 提示后答对被 FSRS 记为 `AGAIN`、BKT 重复推进或半权错误、当天到期统计越界、三维平面画在 z=0 | v0.7.x–v0.8.0 前 | 已在 v0.8.0 修复 |
| H-05 | `labels`/步骤判定对 `sin²x`、乘除号、负号未归一化 | v0.9.0 前 | 已在 v0.9.0 修复 |
| H-06 | 清除全部学习数据漏清 `mastery_history`/`active_session` 与 6 个旁路库 | v0.11.0 前 | 已在 v0.13.0 修复并纳入 `study` 库 |
| H-07 | iOS 壳 `WKDownloadDelegate` 编译错误 | 移动壳首版 | 已在 v0.13.0 修复 |
| H-08 | 表达式判题定义域盲区（`x/x` 等） | v0.12.0 前 | 已在 v0.13.0 修复 |
| H-09 | 主陪练 AI 提示跨会话残留、先学后做会话无返回入口、浏览器“返回当前任务”误跳会话 | v0.13.0 双模式 | 已在 commit `55acbbb` 修复 |
| H-10 | 非 UTF-8 控制台中文输出崩溃、HTTP_PROXY 下桌面健康检查超时、离线局域网 HTTPS 证书/地址问题、系统命令解码异常、schema_version 损坏崩溃、旧 WebKit `inset` 回退、安装器缺少最低系统版本 | 长期潜在兼容问题 | 本轮兼容性补丁修复，详见 [compatibility-patch-report.md](compatibility-patch-report.md) |
