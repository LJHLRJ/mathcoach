# 数学陪练（MathCoach）

[![License: Apache-2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)

本地优先的数学陪练 Streamlit 应用。核心循环为：目标确认 → 分层讲解 → 小测 → 错因反馈 → 收据 → 错题本 → 复习。

## 功能

- 覆盖高中 11 个模块、本科 6 门课、研究生 6 门课，共 122 张知识卡片、366 道练习。
- 8 种题型判定：选择、多选、判断、填空、表达式（sympy 等价）、步骤排序、找错、配对。
- 教学链路：KC 目录、教案与出题 Gate、L3/L4 追问式提示，以及步骤级 KC 影子掌握度。
- 分步错误定位与草稿行为信号：步骤判定、耗时/缺失/放弃回流 KC 影子库；错题可召回相似题或生成变式。
- 智能练习册与可解释学情报告：按薄弱 KC、到期复习与迁移题选题；报告以结论—证据结构展示，可选受限 AI 叙事。
- KC 前置依赖图与修复建议：只读回溯薄弱先修，不改 FSRS 队列或正式 BKT。
- KC 动态可视化讲解：象限符号、补角公式、振幅与周期、余弦定理。
- REMSJ 元认知支架（小切片）：提示页按 L1–L6 标注复述题意、提取条件、关联概念、求解与说明理由；步骤判定新增步骤级错因映射。
- 草稿原位标注：步骤判定贴在该行，显示输入、判定徽标与可展开原因；错误步骤给出步骤级错因与 KC 动态讲解，不展示标准答案。
- 情境化仿真入口：讲解页新增切点斜率与向量合成两个参数可调情境，探索不计入掌握度。
- 分步板书与语音追问（可选）：振幅周期/余弦定理按步骤展示图形帧，帧内数学声明先过 verify；语音仅在本机转写，失败回退文字。
- 交互优化：周报 AI 叙事按需生成，仪表盘/周报单次快照，小测表单与片段化渲染减少整页 rerun。
- 每题草稿纸：作答区旁的本地草稿文本域，自动保存、刷新或重进后按题恢复、支持一键清空；仅本机可见，不参与判分，游客模式仅会话内保留。
- 会话恢复：主小测、每日挑战与挑战赛刷新或重新进入后恢复进度；快照 24 小时过期，收尾页自动清理，游客模式仍只存内存。
- AI 依赖度主动防护：只读汇总收据、追问与步骤信号；连续半独立完成时把主动请求提示暂时限制到 L2，两错、独立答对、换题或手动恢复即解除；另提供可跳过的无提示独立验证题。
- 多解策略检验：静态登记备选解法的关键检查点，加载期过 verify；收据后先验证关键一步，通过后才揭示路径，不影响判分与掌握度。
- 本地步骤洞察：只读本机步骤库，聚合近期反复出错的步骤并锚定到该步追问；不做跨用户同伴聚合。
- 提示阶梯 L1–L6、连错 2 次错因诊断、连错 3 次收尾、独立/半独立收据；诊断后可去复习先修卡、看学习卡片或练同类题，收据页支持 L6 复述质量记录。
- SQLite 本地记忆：收据、错题本、复习队列；游客模式只存内存。
- 学习仪表盘、每日挑战、挑战赛、学习路径、周报、错因趋势、智能复习包、错题变式。
- 侧栏分组与最近使用（OPT-18）：侧栏功能按「学习 / 复习 / 工具」三组折叠展示，当前分组默认展开，其余可点击展开或收起，同时保留“功能”下拉框快速切换；新增“最近使用”区域自动记录最近访问的功能项与知识点条目，按访问时间倒序最多展示 8 条，点击可直接跳转，支持一键清空；持久模式写入设置表，游客仅保存于当前会话。
- 知识点树与学习卡片：122 个知识点、122 张学习卡片、366 道题绑定、答题前“先学习”入口、解析与错因定位、掌握度/待复习学习闭环；知识点浏览支持名称/课程/关键词搜索、学段与学习状态筛选、收藏与最近查看快捷入口（持久模式写入设置表，游客仅会话内保存）；各学段默认折叠，仅在展开对应学段时才渲染该学段下的课程与知识点按钮。
- 年级/难度标注与按年级筛选入口：题目级 `grade`/`difficulty`、知识点 `grade_span`、难度分组与“先学习本年级知识点”。
- 导出学习包：Markdown 学习包、独立收据/错题文件、Anki TSV（不生成 `.apkg`）。
- 学习数据备份与恢复：设置页“备份与恢复”区块与 CLI（`python -m mathcoach.backup`）支持主库与 7 个旁路 SQLite 库的在线快照；清单记录 schema 版本、生成时间与逐库 SHA-256；可选口令加密（scrypt + AES-256-GCM）；恢复前校验完整性、版本兼容与口令，并自动备份当前数据；游客模式禁用；不打包 API 密钥。
- 本应用安全自检：设置页新增“后台风险自检（仅本应用）”开关（默认关闭，实时生效）与“立即执行本应用自检”；仅扫描 MathCoach 自有数据目录、SQLite 数据库、备份归档与本地密钥文件（不遍历其他应用或系统文件，不含病毒库/杀毒引擎），识别权限过宽、符号链接、损坏数据库/备份、异常可执行扩展名等风险并按高/中/低分级；开启后按 24 小时间隔以守护线程低优先级后台自检；完成后展示通知（文件总数、风险项数量、高/中/低风险计数与明细，正文末尾固定“结果仅供参考”）、右下角固定完整免责声明与本地存储告知；报告与开关仅保存在本机设置表或游客会话；移动壳仅展示同一设置/报告界面，不执行系统级扫描。详见 [docs/security-self-check.md](docs/security-self-check.md)。
- 运行优化（后台）：首次启动询问一次授权，支持自库维护（先备份再压缩）、启动与判题预热、内存与进程自愈、可逆体验优化四类动作；策略参数可动态调整，执行前展示范围与预期效果并需手动确认，支持一键回滚；审计日志为追加式 JSONL 并带 SHA-256 哈希链；可选安装用户级后台服务（Windows 用户任务 / macOS LaunchAgent / Linux systemd user timer），不删除用户文件、不写系统级配置、不联网。详见 [docs/optimization/user-guide.md](docs/optimization/user-guide.md)。
- 先学后做：按知识点组装「知识点讲解、基础概念说明、典型例题分步解析」三节结构化学习内容；三节全部浏览后解锁对应练习题集，未完成时练习入口禁用；学习过程中可随时标记存疑，存疑自动关联后续练习考点与 AI 提示上下文。
- AI 出题模式：独立入口支持自定义知识点范围（全部 122 个）、难度、题目数量与题型（选择/填空/计算/应用题）；13 个代表知识点采用本地确定性模板实时生成新题（含参考答案与分步解析），其余知识点由现有题库按条件组卷并明确标注；生成专属练习卷，提交后自动批改、标注错题并给出针对性错题解析；错题同步现有错题本/收据体系。
- 模拟考试模式（NF-02）：按学段范围与知识点配置题量（5/10/15/20 题）与限时（10/20/30/45/60 分钟）自动组卷，作答期间不显示提示与即时对错；交卷或超时自动批改，报告展示正确率、用时、薄弱知识点与可展开的错题解析；作答记录写入学习库，收据与错题按“记录学习收据/记录错题本”开关同步，BKT 仅随既有收据与错题规则更新；刷新或重进后恢复进度与计时，支持再考一次与放弃考试，游客模式仅保存在会话内存。
- AI 阶梯提示与答疑：主陪练与 AI 练习卷全流程提供醒目的“获取AI提示”按钮，按“思路方向 → 关键步骤 → 部分推导”三阶递进且不展示最终答案（受依赖度提示上限约束）；支持结合当前知识点/题目与存疑标记自由提问，无关请求拒答、注入拦截；默认本地确定性规则保证离线与 2 秒内响应，配置 API Key 时可选 LLM 增强并在 1.5 秒超时或校验失败时回退本地。
- 安全层：注入守卫、数学伪装检测、写操作红线、脱敏与审计日志。

## 界面预览

| 目标确认 / 首屏 | 小测与提示阶梯 | 收据 |
|---|---|---|
| ![首屏](tests/visual/baselines/first_screen.png) | ![小测](tests/visual/baselines/quiz.png) | ![收据](tests/visual/baselines/receipt.png) |

截图与视觉回归基线一致，位于 `tests/visual/baselines/`；桌面端覆盖首屏/小测/收据，390px 移动端覆盖首屏、侧栏分组与模拟考试配置（`first_screen_390.png`、`sidebar_390.png`、`exam_config_390.png`）。基线以 CI（Ubuntu Chrome + Streamlit 1.59）截图为准，本地 Windows/Chromium 运行时使用 6% 宽松阈值做冒烟；如需刷新基线，请使用 CI 产物或与 CI 一致的环境：`UPDATE_VISUAL_BASELINES=1 python -m pytest tests/test_visual_regression.py -v`（优先系统 Chrome，缺失时回退 Playwright Chromium 或系统 Edge）。

## 架构与数据流

```mermaid
flowchart LR
  U[浏览器 / 桌面窗口] --> A[app.py<br/>Streamlit 装配]
  A --> S[session/<br/>状态机]
  S --> D[domain/<br/>判题 · 诊断 · 收据]
  S --> V[verify/<br/>AST 白名单 + 子进程符号验证]
  S --> L[llm/<br/>离线模板 / OpenAI 兼容]
  S --> SF[safety/<br/>注入守卫 · 写操作红线]
  A --> M[(SQLite<br/>本机用户数据目录)]
  M --> R[memory/<br/>仪表盘 · 周报 · 复习调度]
  C[content/<br/>卡片 YAML · 学习卡片] --> D
  C --> L

  classDef det fill:#eef,stroke:#446,color:#000;
  class D,V,SF det;
```

一句话契约：层级升降、判分、诊断、收据、复习调度与安全红线全部由确定性代码决定；LLM 只输出讲解措辞，请求失败时降级为离线模板，判分结果不变。

## 安全与边界

安全判定全部在本地执行，不依赖模型自检；写操作受同意状态、观察状态与确认语句约束。

### 安全测试覆盖

- 安全相关测试用例：22 项（`tests/test_guards.py` 9、`tests/test_redlines.py` 13；`test_safety*.py` 暂无用例）
- 注入样本拦截：9 / 10（按测试函数统计；反向用例计入样本，但不计入拦截）
- 脱敏样本替换：6 / 6（按测试函数统计）
- 数据来源：由 CI 在每次 push 时运行，结果见 GitHub Actions 的 pytest 输出。

统计口径：按文件名匹配 `test_safety*.py` / `test_guards*.py` / `test_redlines*.py`，统计以 `test_` 开头的函数；同一函数内多个样本只计 1 项。注入样本按函数名匹配 block / reject / inject，或函数体断言含 blocked / rejected / injection 识别；`test_safe_learning_text_is_allowed` 作为反向用例计入样本但不计入拦截。脱敏样本按 redact / masked / 已脱敏 识别；同一函数可同时命中两类。`test_audit.py`（2 项）与 `test_engine_safety.py`（4 项）不属于本小节文件口径，未计入。

## 下载与安装

当前版本：**v0.14.2**（2026-12-28）。下载入口以 GitHub Releases 为准：

- 最新稳定版：<https://github.com/LJHLRJ/mathcoach/releases/latest>
- 全部版本与 Release Notes：<https://github.com/LJHLRJ/mathcoach/releases>

| 平台 | 文件 | 安装方式 |
|---|---|---|
| Windows x64 | `MathCoachSetup-0.14.2.exe` | Inno Setup 安装器；按用户安装，无需管理员权限 |
| Windows x64 | `MathCoach-windows.zip` | 便携版；解压后运行 `MathCoach.exe` |
| macOS | `MathCoach-0.14.2.dmg` | 打开后将 `MathCoach.app` 拖到“应用程序” |
| macOS | `MathCoach-macos.zip` | 便携版；解压后打开 `MathCoach.app` |

- 当前仅提供稳定版，没有预览通道；变更记录见 GitHub Releases。
- v0.14.2 桌面资产将在 Release 发布后由 `release-desktop` 工作流构建并上传（校验值见 [docs/install.md](docs/install.md)）；发布前可从源码运行，已发布的 v0.14.1 资产仍可从 Releases 下载。
- 首次启动无需登录，也不要求配置 AI；未配置 Key 时使用离线模板。
- 应用“设置”Tab 中的“关于与更新”可检查新版本并打开下载页；启动时不自动联网，点击“检查更新”才请求 GitHub，不自动下载或安装。
- macOS 产物未签名、未公证；桌面资产由 GitHub Actions `macos-15-intel`（Intel x64）Runner 在 Release 发布后构建，未单独提供 Apple Silicon 原生包（Apple Silicon 设备可通过 Rosetta 2 运行）。
- Linux 未提供桌面安装包，请按下方“从源码安装”章节运行。

Windows 版 .exe 和 macOS 版 .dmg 未签名。首次运行时：Windows 可能弹出 SmartScreen 提示，点击“更多信息”→“仍要运行”；macOS 可能提示“无法验证开发者”或“已损坏”，前者可在“系统设置 → 隐私与安全性”中允许，后者需执行 `xattr -cr /Applications/MathCoach.app`。这是未签名应用的正常行为，不影响功能。

完整安装步骤、安装向导页面与当前限制、SHA256 校验、版本更新说明见 [docs/install.md](docs/install.md)。构建说明见 [desktop-packaging-plan.md](docs/packaging/desktop-packaging-plan.md)。

原创角色应用图标与全平台资源说明见 [docs/branding/app-icon.md](docs/branding/app-icon.md)；Android / iOS 图标接入、分发与安装方案见 [docs/mobile/install-and-trust-guide.md](docs/mobile/install-and-trust-guide.md)。最小移动壳工程见 [mobile/README.md](mobile/README.md)，通过 `scripts/serve_mobile.py` 在局域网提供 HTTPS 8443 访问，手机需先信任本地 CA。仓库不提供已签名的 APK / IPA，需按 `mobile/README.md` 自行构建。

移动端响应式与触控适配（320–768px、粗指针 44px 触控目标、安全区、文件选择上传与 gzip 压缩代理）见 [移动端适配说明文档](docs/mobile/adaptation-guide.md)；多机型模拟测试、性能前后对比与真机未执行项见 [移动端适配测试验证报告（2026-12-28）](docs/mobile/mobile-adaptation-test-report-2026-12-28.md)。

运行优化（后台）文档：[功能实现文档](docs/optimization/implementation.md) · [操作日志规范](docs/optimization/audit-log-spec.md) · [兼容性测试报告](docs/optimization/compatibility-test-report.md) · [用户操作指引](docs/optimization/user-guide.md)。

移动端后台运行优化（Android 可选 JobScheduler 轻量检查、iOS 可选 BGTaskScheduler 轻量检查、生命周期资源控制与 72 小时真机测试方案）见 [docs/mobile/background-optimization.md](docs/mobile/background-optimization.md)。

先学后做与 AI 双模式（结构化学习门禁、存疑关联、AI 出题/批改、AI 三阶提示与上下文答疑、行为数据与 13 知识点场景测试）见 [docs/learning-ai-modes.md](docs/learning-ai-modes.md)。AI 出题支持“最近练习卷”恢复与已批改结果回看，学习档案/仪表盘内置“学习行为数据概览”；全量代码审查与修复明细（问题位置、根因、优化项、新功能与测试结果）见 [docs/project-audit-report.md](docs/project-audit-report.md)。

跨版本与多平台兼容性资料：[系统资产台账（已发行版本与平台）](docs/compatibility/asset-ledger.md) · [兼容性扫描、补丁与测试报告](docs/compatibility/compatibility-patch-report.md) · [兼容性部署与升级操作指引](docs/compatibility/deployment-guide.md)。

完整文档入口：[用户操作手册](docs/user-guide.md) · [系统运维文档](docs/operations.md) · [接口开发文档](docs/api-reference.md) · [离线本地 AI 模型](docs/local-models.md) · [本应用安全自检](docs/security-self-check.md) · [全面优化更新说明（2026-12-26）](docs/optimization-update-report-2026-12-26.md) · [系统优化报告（2026-12-27）](docs/system-optimization-report-2026-12-27.md)。

## 目录

```text
app.py                  Streamlit 装配
mathcoach/
  domain/               纯数据模型与判定/诊断/收据
  session/              状态机、每日挑战、挑战赛
  content/              卡片加载与严格校验
  tutor/                KC 目录、教案/出题 Gate、追问引擎
  steps/                分步判定、运行存储与 KC 观测
  mastery/              KC 影子视图、速度权重与前置修复
  planner/              智能练习册选题与渲染
  report/               可解释学情报告与受限叙事
  analytics/            错因归因反馈
  recall/               相似题召回与错因变式
  worksheet/            可打印练习单
  ui/                   主题、布局、可视化与页面组件
  memory/               SQLite/内存仓储、调度、周报、学习路径、导出
  safety/               注入守卫与写操作红线
  verify/               受限 AST 符号验证门
  optimization/         运行优化（后台）：策略、审计、自库维护、预热、自愈、回滚、用户级服务
  learning/             先学后做：三节结构化内容、学习门禁与存疑关联
  ai_practice/          AI 出题模板/组卷/批改与三阶提示答疑
  exam/                 模拟考试：范围筛选、组卷、计时、交卷报告与快照
  security/             本地安全能力：密钥文件加固与本应用安全自检
  study/                学习进度、存疑、AI 练习与提示事件统一存储与指标
  llm/                  Provider 与运行时提示词常量
content/                知识卡片与 curriculum.yaml
prompts/                提示词评审副本（运行时不读取）
tests/                  单元测试与 AppTest 冒烟
docs/                   设计文档与实施计划
```

## 从源码安装

仅本地运行，默认不联网。未提供桌面安装包的平台（包括 Linux）按本节运行。

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

如需接入 OpenAI 兼容模型，可设置：

```bash
export OPENAI_BASE_URL="https://your-endpoint/v1"
export OPENAI_API_KEY="..."
export MODEL="your-model"
```

未配置 Key 或请求失败时自动使用离线模板模式，判分逻辑不变。

## 运行

从源码运行：

```bash
streamlit run app.py
```

也可以安装为本地包后运行（安装包包含 `app.py` 与全部知识卡片）：

```bash
pip install .
mathcoach
```

## 测试

```bash
MATHCOACH_CONTENT_STRICT=1 python -m pytest -q
```

`MATHCOACH_CONTENT_STRICT=1` 会强制校验 `curriculum.yaml` 与卡片双向一致、每道 `expr` 题通过 AST 白名单。

视觉回归测试：通过 `.github/workflows/visual-regression.yml` 在 CI 中运行，基线图位于 `tests/visual/baselines/`；本地按 `requirements-visual.txt` 安装 `playwright` 后可直接运行 `python -m pytest tests/test_visual_regression.py tests/test_visual_workflow.py -v`，无需额外配置浏览器路径。

## 打包（仅记录命令，不在仓库内自动执行）

```bash
pip install build
python -m build
```

产物位于 `dist/`，仅包含源代码与内容，不包含学习数据。

## 学习数据与隐私

- SQLite 默认位于用户数据目录（`platformdirs.user_data_dir("mathcoach")`），可用 `MATHCOACH_DB` 覆盖。
- 学习数据不写入仓库、不写日志文件、不参与训练或共享。
- 游客模式（consent 全关）使用内存仓储，进程结束即丢弃。
- 导出目录必须在仓库之外；导出前展示摘要并要求输入完整确认语句「我确认执行此操作」。
- `audit_log` 只记录操作类型、时间与结果，不含 Token 与学习内容。
- 运行优化日志与自库备份位于数据目录下 `optimization/`（`audit.jsonl`、`backups/`、`state/`）；日志只记录操作元数据，不含题目、作答与草稿内容；优化器不联网、不自动删除任何文件或备份。
- 学习数据备份位于数据目录下 `backups/`（扩展名 `.mcbak`，已加入 `.gitignore`），只包含主库与 7 个登记旁路学习库，不包含 API 密钥、secrets 文件或内容资产；备份与恢复目标必须在仓库目录之外，恢复前默认自动生成 `-pre-restore` 备份。
- 备份 CLI：`python -m mathcoach.backup backup [--output 文件] [--encrypt]`、`verify 备份文件`、`restore 备份文件 --confirm`；加密口令只从环境变量 `MATHCOACH_BACKUP_PASSPHRASE` 读取，不出现在命令行参数中；口令加密依赖 `cryptography`（已列入 `requirements.txt`），缺少时明文备份不受影响。
- 本地凭据加固：教学 AI 与分析 AI 密钥分别写入 `~/.mathcoach/secrets.local` 与 `~/.mathcoach/analysis-secrets.local`；POSIX 目录 0700/文件 0600，Windows 使用 `icacls` 仅保留当前账户访问；写入采用旧值 `.bak` 备份 + 原子替换，清空凭据同时删除备份；设置 `MATHCOACH_SECRETS_ENCRYPTION=dpapi` 时在 Windows 使用 DPAPI 版本化信封（`dpapi-v1`）加密存储，不可用时明文回退并给出提示。

## 提示词

- 运行时唯一来源：`mathcoach/llm/prompts.py`（代码内常量，带 `prompt_version`）。
- `prompts/` 仅为评审副本，运行时不读取，避免文件被篡改后改变行为。

## 里程碑

| 里程碑 | 内容 | 状态 |
|---|---|---|
| M1 | 骨架 + 单卡片单闭环 | 已完成 |
| M2 | 8 种题型判定 + 符号验证门 + 连错诊断 | 已完成 |
| M3 | SQLite 记忆层 + 侧边栏 | 已完成 |
| M4 | 卡片扩容至约 120 张 | 已完成（122 张） |
| M5 | 安全层 | 已完成 |
| M6a | 仪表盘 + 每日挑战 + 错题变式 | 已完成 |
| M6b | 学习路径 + 周报 + 挑战赛 + 智能复习包 + 错因趋势 | 已完成 |
| M7 | 文档与提示词文件 + 导出学习包 | 已完成 |

### 后续里程碑（进行中/已完成）

| 里程碑 | 内容 | 状态 | 证据 |
|---|---|---|---|
| M8 | SM-2 简化调度 + 先修链诊断 | 已完成 | `mathcoach/domain/spaced_repetition.py`、`mathcoach/domain/prerequisites.py` |
| M9 | FSRS 调度 | 已完成 | `mathcoach/domain/fsrs.py` |
| M10 | 收据与诊断“依据”字段 | 已完成 | `mathcoach/domain/basis.py` |
| M11 | 交互式可视化试点 | 已完成 | `mathcoach/ui/visuals/` |
| M12 | BKT 掌握概率 | 已完成 | `mathcoach/domain/bkt.py` |
| M13 | 智能复习包混合队列 | 已完成 | `mathcoach/domain/review_pack.py` |
| M14 | 学习路径推荐 | 已完成 | `mathcoach/domain/learning_path.py` |
| M15 | 叙事化游戏化 | 已完成 | `mathcoach/domain/narrative.py`、`content/narrative.yaml` |
| M16 | GitHub Actions 自动打包 | 已完成 | `.github/workflows/build-desktop.yml` |
| M17 | 界面优化与美化 | 已完成（v0.5.0） | `.streamlit/config.toml`、`mathcoach/ui/layout.py`、`mathcoach/ui/icons.py` |
| M18 | 知识点树 + 学习卡片 + 解析/错因定位 + 学习闭环 | 已完成 | `content/knowledge_tree.yaml`、`content/learning_cards/`、`mathcoach/domain/explanation.py` |
| M19 | 年级/难度标注与按年级筛选入口 | 已完成 | `mathcoach/domain/grade_index.py`、`mathcoach/ui/grade_page.py`、`docs/grade-navigation.md` |
| M20 | 做题驱动学习闭环补强 | 已完成（v0.8.0） | `app.py`、`mathcoach/session/engine.py`、`mathcoach/domain/learning_path.py`、`mathcoach/memory/report.py` |
| M21 | 教学链路、分步定位、练习册、报告与 KC 动态可视化 | 已完成（v0.9.0） | `mathcoach/tutor/`、`mathcoach/steps/`、`mathcoach/mastery/`、`mathcoach/planner/`、`mathcoach/report/`、`mathcoach/ui/visuals/` |
| M22 | REMSJ 支架、草稿原位标注、情境仿真、分步板书与语音追问 | 已完成（v0.10.0） | `mathcoach/domain/scaffold.py`、`mathcoach/steps/presentation.py`、`mathcoach/scenario/`、`mathcoach/board/`、`mathcoach/voice/` |
| M23 | 依赖度防护、多解策略检验与本地步骤洞察 | 已完成（v0.11.0） | `mathcoach/domain/dependence.py`、`mathcoach/paths/`、`mathcoach/insights/` |
| M24 | 每题草稿纸与全量回归 | 已完成（v0.12.0） | `mathcoach/scratchpad/`、`app.py` |
| M25 | 安全合规的运行优化（后台） | 已完成（v0.13.0） | `mathcoach/optimization/`、`mathcoach/ui/optimization.py`、`docs/optimization/` |
| M26 | 先学后做与 AI 双模式（AI 出题 + AI 提示答疑） | 已完成（v0.13.0） | `mathcoach/learning/`、`mathcoach/ai_practice/`、`mathcoach/study/`、`docs/learning-ai-modes.md` |
| M27 | 模拟考试模式与侧栏分组、学段折叠懒渲染、最近使用（NF-02 / OPT-18） | 已完成（v0.14.0） | `mathcoach/exam/`、`mathcoach/ui/exam_page.py`、`mathcoach/ui/navigation.py`、`mathcoach/ui/recent_usage.py`、`mathcoach/ui/knowledge_browser.py` |
| M28 | 离线本地 AI 模型、学习数据备份恢复、本应用安全自检与系统优化第二轮 | 已完成（v0.14.0） | `mathcoach/local_models/`、`mathcoach/backup/`、`mathcoach/security/self_check.py`、`docs/system-optimization-report-2026-12-27.md` |
| M29 | 移动端完整适配（320–768px 响应式与触控、文件选择上传、gzip 代理）与收尾修复 | 已完成（v0.14.2） | `mathcoach/ui/theme.py`、`scripts/serve_mobile.py`、`mobile/`、`docs/mobile/adaptation-guide.md` |

当前发布：**v0.14.2**（2026-12-28），包含移动端完整适配与收尾修复；v0.14.2 桌面安装包资产将在 Release 发布后由 `release-desktop` 工作流构建。变更记录见 [CHANGELOG.md](CHANGELOG.md) 与 [v0.14.2 Release Notes](docs/releases/v0.14.2.md)。

## 第三方资源与许可证

背景图案、反馈音与专注音频入口的来源、许可证和使用方式见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)；背景、声音与专注音频的使用边界见 [docs/audio-and-backgrounds.md](docs/audio-and-backgrounds.md)。

## 动效与第三方资源

- 动态背景：Radiant（MIT），仅用于仪表盘/空状态装饰面板。
- 全屏庆祝：canvas-confetti（ISC），仅在明确里程碑触发。
- 微交互：自写常量 CSS，未引入 streamlit-animate 工具链。
- 未集成：css-doodle、weft-ui、matanim、handanim；许可证或依赖条件不满足。
- 完整来源、版权声明与使用方式见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。

## 界面主题与交互

主题使用 Streamlit 原生 `[theme]` 配置；局部常量样式、按钮层级、骨架占位与布局密度集中在 `mathcoach/ui/theme.py` 与 `mathcoach/ui/components.py`。深浅色主题通过 `.streamlit/config.toml` 的 `base` 切换，修改后需重启；设置页“主题”只记录偏好，不会即时生效。完整说明、交互步骤与回退方式见 [docs/ui-polish.md](docs/ui-polish.md)。

## 知识点与学习闭环

知识点 ID 复用卡片 ID，层级与题目绑定集中在 `content/knowledge_tree.yaml`；学习卡片位于 `content/learning_cards/`。讲解页可“先学习此知识点”，答错后展示知识点定位、完整解析与错因定位；知识点页与练习结束页展示掌握度、收据/错题/待复习数量与下一步建议。完整说明、测试与回退方式见 [docs/knowledge-tree.md](docs/knowledge-tree.md)。

## 按年级与难度

题目级 `grade`/`difficulty` 与知识点 `grade_span` 已接入；侧边栏“按年级”提供年级/难度筛选、难度分组与“先学习本年级知识点”。当前按课程映射到 g10–g12、u1–u4、m1–m3；g1–g9 无对应内容。收据、错题本与复习队列保持全局共享。完整说明、分布与回退方式见 [docs/grade-navigation.md](docs/grade-navigation.md)。

## 免责声明

本项目集成的背景图案、音效与环境音来自第三方开源项目，其许可证以各项目仓库声明为准。我们已尽力核实许可证信息，但**不对第三方资源的版权状态作任何法律保证**，也不构成法律建议。

- CC0 / 公有领域资源：无需署名，但我们仍在 THIRD_PARTY_NOTICES.md 中列出来源以示尊重。
- MIT 资源：保留原版权声明与许可声明。
- 来源不明或许可证不清的资源：一律不使用。

若你是权利人并认为本项目使用不当，请通过仓库 Issue 联系，我们将在核实后移除相关内容。

用户自行选择的外部曲库与外部链接，其许可证与使用条款由对应项目负责，本项目仅提供入口，不承担相关责任。

### 动效与微交互

本项目的动态背景、庆祝动效与微交互参考了第三方开源资源，其许可证以各项目仓库声明为准。我们已尽力核实许可证信息，但**不对第三方资源的版权状态作任何法律保证**，也不构成法律建议。

- MIT / ISC / CC0 / 公有领域资源：按对应许可证使用；需要保留版权声明的，已在 THIRD_PARTY_NOTICES.md 中保留。
- 仅参考设计模式、未引入代码的资源：已注明“仅参考”。
- 来源不明或许可证不清的资源：一律不集成。

若你是权利人并认为本项目使用不当，请通过仓库 Issue 联系，我们将在核实后移除相关内容。

用户自行启用的动效与背景，其性能表现可能因设备而异，本项目不对特定设备上的帧率或耗电作保证。

## 贡献

开发环境、测试命令、代码边界、卡片贡献方式与 PR 流程见 [CONTRIBUTING.md](CONTRIBUTING.md)。参与本项目即表示同意遵守 [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)；安全漏洞请按 [SECURITY.md](SECURITY.md) 私下报告。

## 许可证

本项目以 [Apache License 2.0](LICENSE) 发布。第三方资源的来源与许可证见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。

## 设计文档

完整契约见 `docs/superpowers/specs/2026-11-20-math-coach-design.md`。
