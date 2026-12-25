# MathCoach 系统性评估与优化 / 新增功能执行方案

日期：2026-12-25  
评估基线：`main` 分支 `3b9022d`（版本 0.12.0 + Unreleased 优化/兼容性补丁）  
评估依据：代码与目录盘点、README/CHANGELOG/docs、`pyproject.toml`、`.github/workflows/`、本机全量测试（`1122 passed, 6 skipped in 295.12s`）、近期 CI 结果与性能抽样。  
说明：本文件为评估与执行方案，不改变当前业务代码；所有条目按优先级、实现路径与可量化验收标准组织，实施时须遵守既定安全/依赖/提交约束。

## 1. 评估结论摘要

MathCoach 已具备较完整的本地优先数学学习闭环、内容驱动架构与企业级安全边界，处于“功能成熟、工程质量可再上一个台阶”的阶段。核心优势是确定性判定 + 可选 LLM 仅做受校验增强、数据全本地、测试与兼容性覆盖较扎实；主要短板集中在 **单体装配文件过大、工程门禁缺失（静态检查/类型/覆盖率/锁依赖）、聚合查询与首屏性能仍有优化空间、局域网移动访问缺少可选鉴权、可观测性与备份恢复能力不足**。

| 维度 | 评级 | 主要依据 | 关键风险 / 提升点 |
|---|---|---|---|
| 功能完整性 | A- | 122 卡/366 题、讲解→小测→收据→错题→复习闭环、BKT/FSRS、分步/追问/练习册/报告/AI 双模式/后台优化/移动壳 | 14 个侧栏模式信息架构偏重；缺少模拟考试、整库备份恢复、多档案等场景化能力 |
| 架构设计 | B+ | 28 个核心模块分层清晰：`domain/session/verify/llm/safety/memory/study/ai_practice/optimization/ui`；内容 YAML 驱动；旁路库与主库隔离 | `app.py` 3696 行集中装配；`ui/` 6986 行中多个大页面文件；部分 UI 直接全表读取仓储 |
| 用户体验 | B | 卡片式布局、加载骨架、动效/音效可关闭、390px 移动适配、知识点门禁与存疑、错误可读提示 | 侧栏模式多、知识树 122 节点逐按钮渲染、移动端连接/证书排障仍偏手工 |
| 性能表现 | B+ | 常驻 sympy worker + LRU 缓存、仪表盘单次快照、按需生成周报、关卡/渲染片段化；本机判题 2.4µs、AI 生成 3 题 166ms | 冷导入约 2.86s；`build_study_metrics` 与部分页面仍全表/大 limit 读取；122 节点导航渲染开销 |
| 安全性 | B+ | 注入守卫、写操作红线、脱敏、审计、HTTPS-only 移动壳、本地回环、密钥不入库/导出、U 盘式仓库导出拦截 | 局域网 HTTPS 共享无登录鉴权（同网段可访问）；Windows 密钥文件权限加固有限；缺供应链/SAST 自动门禁 |
| 可维护性 | B- | 模块职责与命名较清晰、188 个测试文件/22.8k 行、文档 29 份、兼容与迁移测试完善 | 无 Ruff/类型检查配置、无锁文件与覆盖率门禁、重复样板（如 UTF-8 stdio 6 处）、宽泛异常 60 处缺少结构化日志 |
| 扩展性 | B+ | Provider 协议、Repository/StudyStore Protocol、内容与可视化/板书/情境配置化 | 13 个 AI 模板硬编码在 Python；内容创作/校验缺统一 CLI；插件与领域错误码未形式化 |

## 2. 现状盘点（评估证据）

### 2.1 功能与内容资产

- 学习主链路：目标确认 → 分层讲解（可视化/情境/板书）→ 小测（8 种题型）→ 错因诊断 → 收据（L1–L6 提示、独立/半独立、L6 复述）→ 错题本/FSRS/SM-2 调度 → 周报/练习册/变式/复习包。
- 知识与教学内容：122 张知识卡片、122 份学习卡片、366 道题、步骤/追问/多解路径/情境/板书/前置依赖 YAML。
- 先学后做 + AI 双模式：三节结构化学习与门禁、存疑联动；13 个知识点确定性出题模板 + 题库混合组卷、批改/错题解析、最近练习卷恢复；三阶提示 + 上下文档疑 + 超时/泄露答案回退。
- 系统化能力：会话快照恢复（24h TTL）、草稿纸、学习行为指标、可解释报告与受限叙事、运行优化与哈希链审计、用户级后台服务、Android/iOS 最小 WebView 壳与局域网 HTTPS 代理。
- 测试与文档：187 个测试文件（Python 测试代码约 22.8k 行），全量 `1122 passed, 6 skipped`；`docs/` 29 份文档（约 4.6k 行），另有兼容性台账/补丁/部署指引与全量审查报告。

### 2.2 架构与代码规模（按模块统计）

| 范围 | 规模 | 评估 |
|---|---|---|
| `app.py` | 3696 行 | Streamlit 装配、会话渲染、各模式入口与辅助函数集中；拆分收益最大 |
| `mathcoach/ui/` | 30 文件 / 约 6986 行 | `motion.py` 1033、`settings.py` 972、`ai_practice_page.py` 629、`optimization.py` 537 等；页面与组件职责基本清晰 |
| `mathcoach/session/` | 6 文件 / 2039 行 | `engine.py` 1415 行状态机与快照；核心逻辑稳定、测试充分 |
| `mathcoach/memory/` | 11 文件 / 2788 行 | `sqlite_repo.py` 1042 行；迁移链完整，需补聚合查询与备份前快照 |
| `mathcoach/domain/` | 21 文件 / 3658 行 | 判定/诊断/收据/BKT/FSRS 纯逻辑，保持稳定（变更需高等级评审） |
| `mathcoach/ai_practice/` | 7 文件 / 2068 行 | 模板 `templates.py` 709 行硬编码 13 模板；提示/LLM 预算封装较完善 |
| `mathcoach/optimization/` | 18 文件 / 3474 行 | 授权/审计/策略/平台服务/UI 均有覆盖，可观测性与菜单文案可整理 |
| `mathcoach/study/` | 3 文件 / 895 行 | 旁路库与指标；聚合当前为内存统计，存在下推空间 |
| 其余核心模块 | 约 12k 行 | `verify` 742、`tutor` 2816、`steps` 1231、`analytics` 1722、`planner` 725、`recall` 596、`safety` 386 等 |
| `tests/` | 188 文件 / 约 22826 行 | 覆盖广泛但全量 295s；缺分层标记、覆盖率门禁与性能基线固化 |
| `scripts/` | 5 文件 / 2457 行 | 桌面/移动服务/构建/图标/采集脚本；存在脚本入口样板重复 |
| `content/` | 122 学习卡 + 多套 YAML | 内容驱动好；缺统一校验/覆盖报告 CLI |

### 2.3 工程化与运行环境

- 运行环境：Python `>=3.11`（实测 3.14.7，CI 覆盖 Ubuntu 3.11–3.14、Windows 3.12）；Streamlit `>=1.59`（本机 1.67.0，视觉回归固定 1.59.0）；依赖区间较宽、无锁文件。
- CI：5 个工作流（`tests.yml` 含 pytest 矩阵 + wheel 冒烟 + optimization 三平台兼容；`visual-regression.yml`；`mobile-build.yml`；`build-desktop.yml`；`release-desktop.yml`）；无 lint/type/coverage/依赖漏洞扫描门禁。
- 配置：`pyproject.toml` 仅 setuptools 与 pytest `pythonpath/testpaths`；未配置 Ruff、mypy/pyright、coverage、pytest markers。
- 数据：主库 schema v5 + 7 个旁路 SQLite；环境变量覆盖完整；无自动化整库备份/恢复入口（仅优化器维护前备份）。
- 性能基准（本机 Windows 11 / Python 3.14.7）：冷导入约 2858.6ms；严格加载 122 卡 184.2ms；选择判题 2.4µs；表达式判题预热后 0.04ms；AI 出题 3 题 166.2ms；AI 提示+答疑 0.32ms；学习指标汇总 0.02ms。

## 3. 可优化方向清单（含实现路径、预期效果、优先级、验收标准）

优先级定义：**P0** 立即实施、低风险高收益；**P1** 近中期核心改进；**P2** 中长期增强或需较大设计/迁移。

### 3.1 工程化与质量门禁

| ID | 优化项 / 现状问题 | 实现路径 | 预期效果 / 指标 | 优先级 | 验收标准 |
|---|---|---|---|---|---|
| OPT-01 | 无静态检查配置，Ruff 默认规则噪声大（历史 332 条中含大量 `BLE001/UP017` 等约定告警） | 在 `pyproject.toml` 增加 `[tool.ruff]`：显式 `select = ["F","E4","E7","E9","I","PLW","PIE"]`（先以现有真实问题为基线，`ignore` 明确记录样式约定）；修复剩余真实项；`tests.yml` 增加 lint job | 防止未使用导入/死代码/危险 subprocess 等回归；PR 静态门禁自动化 | P0 | `ruff check .` 0 错误；CI 新增 lint job 成功；不修改业务行为 |
| OPT-02 | 无依赖锁文件，依赖下界与最新大版本跨度大（如 `openai>=1.30` 实测 3.58） | 生成 `requirements.lock`（约束当前已验证版本，附哈希）或维护 `constraints.txt`；CI 增加 `min-deps` 定期任务（按声明下界安装并跑核心/兼容测试）；文档记录升级流程 | 构建可复现、升级风险前置发现 | P1 | 锁文件可在干净环境一致安装；CI 下界核心用例通过；文档更新 |
| OPT-03 | 全量测试 295s，缺测试分层与耗时治理 | 给测试加 markers（`unit/contract/apptest/visual/perf`）与 `pytest` 选项；记录 `--durations`，优化最慢 AppTest（复用 fixture、合并重复启动）；CI PR 跑快分层 + 定时全量；保留现有全部用例 | 提高迭代反馈速度（目标快分层 ≤90s），不牺牲覆盖 | P0 | markers 配置生效；CI 分层运行通过；全量用例数与通过率不降 |
| OPT-04 | 无覆盖率统计与门禁 | 引入 `coverage.py`（开发可选依赖，需授权）配置 `pyproject`；先统计基线，对 `domain/verify/safety/memory/study` 等核心模块设分阶段阈值；生成报告上传 | 核心逻辑回归防护可量化 | P1 | CI 输出覆盖率报告；约定核心模块阈值达标且不低于基线 |
| OPT-05 | 无静态类型检查，Protocol 与模型价值未完全发挥 | 渐进引入 mypy/pyright（先检查 `mathcoach/domain`、`verify`、`safety`、`study`、`memory/repository.py` 与新代码），用 `ignore_missing_imports` 隔离三方库；纳入 CI | 接口契约与重构安全性提升 | P1 | 目标子集检查通过；新增类型错误阻断 CI；无运行时行为变化 |
| OPT-06 | 60 处宽泛 `except Exception` 与 10 处 `except: pass` 缺少日志，排障困难 | 新增 `mathcoach/logging.py`（标准库 logging，按 `MATHCOACH_LOG_LEVEL` 输出脱敏日志/滚动文件）；优先替换存储、优化器、AI 降级路径中的静默分支；保留“降级不阻断主流程”语义 | 故障可定位、不泄露题目/密钥/答案 | P1 | 日志含错误类型与操作上下文且经脱敏测试；降级行为不变；日志不写敏感数据 |
| OPT-07 | 数据库升级/恢复前无自动安全备份；迁移失败后依赖人工备份 | 启动迁移前若 schema 版本落后且库存在，使用 SQLite backup API 在同目录 `backups/` 生成带版本号的快照（保留最近 N 份）；`clear_learning_data` 前可选备份；失败自动回滚/回退提示 | 升级/清理可恢复，兼容跨版本数据 | P1 | 旧库迁移测试生成备份且可恢复；失败不破坏原库；备份清理策略测试 |
| OPT-08 | 缺供应链与密钥扫描门禁 | 新增 GitHub Actions job：`pip-audit`（或等价只读检查）+ 轻量正则 secrets 扫描（已有自定义审计无命中）；启用 Dependabot（pip + github-actions）配置文件；依赖升级走 PR | 降低依赖漏洞与密钥误提交风险 | P1 | CI 新增 job 绿灯；Dependabot 配置生效；无高危未处理 |
| OPT-09 | 文档 29+ 份缺统一入口与架构/数据字典/ADR | 新增 `docs/README.md` 索引（按用户/开发/运维/兼容性分类）；补 `docs/architecture.md`（模块图、数据流、扩展点）、`docs/data-dictionary.md`（库/表/env）、`docs/adr/`（关键决策：本地优先、确定性判定、旁路库、移动壳 HTTPS）；扩展 `test_docs.py` 校验关键索引与相对链接 | 降低上手与维护成本，文档可追溯 | P1 | 索引链接检查通过；新成员按文档可完成环境搭建与测试；断链 0 |

### 3.2 代码结构与可维护性

| ID | 优化项 / 现状问题 | 实现路径 | 预期效果 / 指标 | 优先级 | 验收标准 |
|---|---|---|---|---|---|
| OPT-10 | `app.py` 3696 行承担路由、会话渲染、导入与辅助逻辑，修改冲突面大 | 按职责拆分：`mathcoach/ui/router.py`（模式选择/查询参数）、`session_view.py`（主流程分阶段渲染）、`dashboard_page.py`、`daily_page.py`、`export_page.py` 等；`app.py` 仅保留初始化、侧栏和页面调度；保留全部 `key`/按钮文案/调用顺序 | 单文件 <300 行目标，提升可读性与测试定位效率 | P1 | 现有全部 AppTest/视觉基线不变通过；无行为差异；新文件职责单一 |
| OPT-11 | `_configure_utf8_stdio` 在 6 个入口重复；脚本引导样板重复 | 抽到 `mathcoach/console.py::configure_utf8_stdio()`，脚本通过轻量导入（必要时显式 `sys.path` 注入仓库根）复用；补单一实现测试 | 消除重复、保证新入口默认带编码保护 | P0 | 所有入口非 UTF-8 子进程测试通过；重复定义删除 |
| OPT-12 | UI 直接调用仓储全量查询：`learning_status_for`、`_mastery_rows` 等每次 `list(limit=None)` | 扩展 `Repository`/`SQLiteRepository` 定向查询（按 card_id 聚合、计数、待复习数）并加索引；UI 改用定向接口；保留 Protocol 兼容默认实现 | 知识页/仪表盘查询从 O(N) 全表到索引查询，大规模数据不退化 | P1 | SQL 查询测试与旧行为等价；10k 收据/错题样例响应下降；现有测试通过 |
| OPT-13 | 错误分类不统一，UI 多处用 `type(exc).__name__` 直接呈现 | 定义领域异常层级与用户可读文案映射（`mathcoach/errors.py`）；存储/网络/AI/导出边界统一转换；保留内部堆栈日志（配合 OPT-06） | 错误提示更专业、可定位且不泄露内部细节 | P1 | 新增错误映射单测；AppTest 错误提示可读；不改变降级与安全拒绝行为 |
| OPT-14 | 模拟/安全/业务边界文档与代码注释分散 | 将安全红线、隐私同意矩阵、LLM 校验规则整理入 `docs/architecture.md`/`SECURITY.md` 并加测试化断言（规则文本与代码常量同步） | 合规审计与交接更清晰 | P2 | 文档与常量一致性测试通过 |
| OPT-15 | 大模块内聚高但拆分风险高（`engine.py` 1415、`sqlite_repo.py` 1042、`motion.py` 1033） | 优先在不改行为前提下提取纯函数/常量到子模块（如 SQLite schema/migrations 单独 `schema.py`、motion 资源常量 `motion_assets.py`、步进策略函数）；保持旧导入路径兼容重导出 | 降低单文件认知负担，便于单测 | P2 | 导入兼容测试通过；全量回归通过；单文件行数下降 30%+ |

### 3.3 性能与体验

| ID | 优化项 / 现状问题 | 实现路径 | 预期效果 / 指标 | 优先级 | 验收标准 |
|---|---|---|---|---|---|
| OPT-16 | 首屏/冷启动导入约 2.86s；`app.py` 顶部集中导入全部 UI/Plotly/导出/语音模块 | 先做导入 profiling 定位热点；将 Plotly 图表、导出、语音、优化页面按模式懒加载（`mathcoach/ui/visuals` 仅在渲染时导入）；保持 `@st.cache_resource` 缓存 | 首屏可交互时间目标下降 20%–30%（冷导入 <2.0s 或首屏渲染降 25%） | P1 | 基准脚本对比不退化；查询模式 AppTest/视觉回归通过；无首次点击额外卡顿超阈值 |
| OPT-17 | 学习指标/仪表盘聚合全量读入内存（attempts/events limit 100000） | 在 `StudyStoreProtocol` 增加 SQL 聚合方法（`COUNT/SUM/AVG`、索引 `paper_id/exercise_id/created_at`），`build_study_metrics` 改为聚合查询 + 兼容内存实现；保留旧结果一致性测试 | 大数据量下指标 O(1) 页开销；指标结果与旧实现逐项相等 | P1 | 新旧实现结果对比测试通过；10 万条样例耗时 <50ms 或相对旧实现降 90%；内存实现兼容 |
| OPT-18 | 知识树 122 个节点每次渲染生成大量按钮；侧栏 14 个模式平铺 | 左栏增加搜索/学段课程折叠懒渲染（仅展开当前学段），使用 `st.fragment` 局部重渲染；侧栏模式按“学习 / 复习 / 工具”分组或保留兼容顺序并加分组标题；保存最近使用 | 知识点浏览渲染元素数量下降、切换更快；新用户更易找到入口 | P1 | 390px 截图与 AppTest 选择流程通过；122 节点场景渲染耗时下降；既有导航测试不破 |
| OPT-19 | 首屏与长页面缺乏统一加载/空态/错误恢复规范 | 抽取 `ui/states.py`（空态、加载骨架、可重试错误、离线提示）；各页面统一替换；保持已有骨架高度常量 | 体验一致、减少白屏/困惑 | P2 | 组件单测与 AppTest 通过；视觉回归基线按需更新；无重复样板 |
| OPT-20 | 可访问性与降级覆盖不均衡（已有对比度/键盘/减少动效测试） | 补自动化 axe/ARIA 检查到关键页面（若引入依赖需授权）或静态可访问性断言；补齐键盘焦点顺序、按钮 `help`/图标文案、高对比度与 390px 触控目标测试 | WCAG 基础项达标，移动/低视力用户可用 | P2 | 可访问性测试集通过；关键流程键盘可完成；对比度无回归 |
| OPT-21 | 性能无 CI 基线，仅零散延迟断言 | 将 `scripts/benchmark`（可用 `scripts/` 下轻脚本或 `tests/test_perf_budget.py` 标记）纳入定期 CI，记录冷导入/内容加载/判题/AI 指标耗时；设宽松防退化阈值并保留趋势 artifact | 持续防止性能回退，量化优化收益 | P2 | 定期 CI 产出基准表；超阈值告警不误报（多轮稳定） |

### 3.4 安全与合规

| ID | 优化项 / 现状问题 | 实现路径 | 预期效果 / 指标 | 优先级 | 验收标准 |
|---|---|---|---|---|---|
| OPT-22 | 移动局域网 HTTPS 共享无鉴权，同网段可访问学习数据 | `serve_mobile.py` 增加可选配对模式（`--pairing-code` 或启动随机码）：代理层校验签名 Cookie/一次性口令，未授权返回 401 引导页；WebSocket 同源 Cookie 透传；默认行为保持兼容（文档明确风险）；移动壳增加配对码输入框 | 降低局域网共享数据暴露风险，同时不破坏现有直连模式 | P1 | 未带令牌 HTTP/WS 被拒绝；正确配对后可正常加载与重连；测试覆盖 Cookie 过期/错误码；双端壳静态契约与文档更新 |
| OPT-23 | Windows 下 `os.chmod` 无法真正限制 `secrets.local` 权限；密钥存储缺系统级保护 | 写入凭据后：POSIX 保持 0600；Windows 使用 `icacls` 仅授予当前用户（或提供可选 DPAPI 加密存储，保留明文回退）；写入前备份/原子替换；权限异常仅提示不阻断 | 本机密钥文件最小权限，降低其他账户读取风险 | P1 | 权限设置函数单测（mock/真实平台）；凭据读写往返与损坏回退测试；不改变无 Key 离线路径 |
| OPT-24 | AI 安全边界测试为样例型，缺对抗语料回归与输出审计 | 扩展 `test_guards/redlines/ai_practice` 对抗样例库（注入变体、答案泄漏、越狱、超长输入、异常编码）；建立固定拒绝/脱敏回归集；LLM 输出校验失败回退路径全覆盖 | 防止回归引入提示注入或答案泄露 | P1 | 对抗语料测试 100% 通过；新增用例纳入全量 CI；覆盖率与误拦截率有记录 |
| OPT-25 | 本地 Web/代理缺安全响应头与配置基线文档 | 梳理 Streamlit 安全配置（CORS/XSRF/静态服务/端口绑定）写入部署基线；如采用反向代理模板，提供 Nginx/Caddy 安全头、TLS 与鉴权示例；对 `serve_mobile.py` 自定义错误页不泄露堆栈 | 部署层面降低误暴露风险 | P2 | 安全配置检查清单文档化；代理模板静态校验；无默认公网暴露路径 |

### 3.5 扩展性与工程生态

| ID | 优化项 / 现状问题 | 实现路径 | 预期效果 / 指标 | 优先级 | 验收标准 |
|---|---|---|---|---|---|
| OPT-26 | 13 个 AI 出题模板硬编码在 `templates.py`，扩展新知识点需改核心代码 | 引入模板注册表（名称/适用 card/题型/难度/生成函数），模板按模块拆分并用方向校验；参数化定义可迁 YAML（复杂推导保留 Python 函数）；注册表启动时做唯一性与答案自检 | 新知识点模板增加从改核心到新增模块/YAML 即可 | P1 | 现有 13 模板 156 组合答案回归全通过；注册表唯一性/覆盖测试；新增一个示例模板无需改主逻辑 |
| OPT-27 | 内容资产缺统一创作/校验 CLI 与覆盖报表 | 新增 `python -m mathcoach.content`（或 `scripts/content_tool.py`）子命令：`validate`（复用现有严格校验）、`coverage`（各学段/难度/题型/步骤/模板覆盖）、`preview`（打印卡片摘要）；输出机器可读 JSON 供 CI；纳入 `test_content_files.py` 扩展 | 内容扩充更安全可追踪，避免漏配字段与题型缺口 | P1 | CLI 三子命令测试通过；严格校验模式 CI 接入；覆盖报表可生成 |
| OPT-28 | 数据访问与存储迁移规则分散（主库手写版本，旁路库各自 `_migrate`） | 抽象 `SchemaMigration` 小工具（版本列表/幂等/备份前钩子），主库与旁路库统一登记；补 golden DB 夹具（v0.1/v0.2/v0.3/v0.12 快照）回归 | 未来新增列/表有统一路径，降低跨版本回归风险 | P2 | 迁移工具单测；golden DB 跨版本测试全部通过；现有 schema v5 数据无损 |
| OPT-29 | 学习/报告/规划接口可复用性可进一步加强 | 对 `planner/report/analytics` 输出模型补 JSON schema/版本字段（已有 `analysis-snapshot/1` 等），定义稳定 Python Protocol 与导出示例；为外部集成本地 CLI 输出 `--json` | 便于后续新增导出、可视化与插件 | P2 | JSON 输出快照测试；协议文档与示例；不破坏现有 UI |

## 4. 具备实用价值的新增功能点

| ID | 新增功能 | 业务场景与价值 | 实现路径（复用现有能力） | 预期效果 | 优先级 | 质量验收标准 |
|---|---|---|---|---|---|---|
| NF-01 | 一键备份与恢复学习数据（含旁路库） | 用户在升级/换机/清理误操作时保护学习记录；家长/教师交接 | 设置页新增“备份与恢复”区块 + CLI；用 SQLite backup API 打包主库与 7 个旁路库 + `manifest.json`（schema 版本、时间、SHA256）；恢复前校验并自动备份当前库；密钥不打包；保留“仓库内禁止写入”红线 | 本地数据可迁移可恢复，兼容跨版本 | P1 | 备份→修改→恢复往返测试数据一致；损坏/版本不兼容包被拒绝并提示；游客模式禁用；导出不含 secrets；AppTest 覆盖 |
| NF-02 | 模拟考试 / 综合测验模式 | 学生需要按学段/知识点/题型配比进行限时自测并查看成绩报告 | 复用 `SessionEngine`/每日挑战计时/选题（`planner`、`ai_practice` 组卷）、错题本与收据；新增模式页：配置范围（学段/知识点/题量/限时）→ 作答（暂不显示提示）→ 交卷报告（正确率/用时/薄弱知识点/错题解析入口）；错题按同意开关写入错题本 | 形成“练习→模拟→诊断”闭环，提升备考价值 | P1 | 组卷/计时/交卷/超时/错题回写测试；AppTest 全流程与 390px 通过；不污染 BKT 除收据规则；数据可清理 |
| NF-03 | 知识点搜索、筛选与收藏 | 122 个知识点在移动端/新用户场景查找成本高 | 知识点浏览页增加搜索框（名称/课程/关键词）、学段筛选、状态筛选（未学/学习中/待复习/已熟练）、最近学习与收藏（本地设置存储）；左栏树与搜索联动 | 查找知识点从多次折叠到秒级直达，提升学习路径效率 | P1 | 搜索/筛选/收藏单测与 AppTest；122 节点下渲染性能不退化；收藏持久化与游客模式隔离；空结果提示 |
| NF-04 | 移动端安全配对与连接诊断 | 局域网共享给手机时防止同网段他人直接访问，并降低证书/地址排障成本 | 在 OPT-22 配对鉴权基础上，移动壳首次连接增加“配对码”输入与连接诊断卡片（DNS/端口/TLS/health 分步结果、当前地址与证书提示、复制地址）；`serve_mobile.py` 打印配对码与二维码文本提示（不引入必须的新依赖） | 安全共享 + 手机排障自助化，减少“连不上”支持成本 | P1 | 配对失败/成功/过期测试；壳内诊断静态契约测试；文档/部署指引更新；默认兼容旧直连模式 |
| NF-05 | 周学习计划与目标追踪 | 提升持续学习动机，连接“今天学什么”与长期目标 | 本地设置新增周目标（时长/题量/知识点数）与学习计划（按天建议任务）；仪表盘/周报显示达成进度与连续学习天数（基于收据/事件时间）；可关闭不影响主流程 | 增强目标感与留存，数据完全本地 | P2 | 目标 CRUD/统计单测；游客内存模式；周报/仪表盘 AppTest；时区跨天测试 |
| NF-06 | 多学习档案（本地多学生） | 家庭/家教场景多个学生共用一台电脑，数据不混淆 | 在数据层引入 `profile_id`（或独立目录命名空间）；默认 `default` 档案保持现有路径与数据；设置页支持切换/新建/重命名/删除档案（删除需确认与备份）；所有库路径按档案解析；迁移零破坏 | 扩展使用人群，提升软件复用价值 | P2 | 默认档案无损迁移测试；档案隔离（收据/错题/草稿/AI/步骤）；删除确认与备份；并发打开互斥提示；文档更新 |
| NF-07 | 个性化错题重练卷与掌握预测 | 现有错题本/复习包/练习册已具备，但缺乏“一键生成针对薄弱 KC 的周测卷” | 汇总 BKT 掌握度、FSRS 到期、KC 影子样本与错题高频错因，生成可打印/可作答的“薄弱点强化卷”；每题展示推荐理由与预期复习收益；支持导出练习单或进入模拟测验 | 把诊断数据转化为可执行练习，提升提分效率 | P2 | 推荐理由确定性测试；题量不足/全掌握回退；导出与作答 AppTest；与既有复习计划不重复计数 |
| NF-08 | 可打印学习报告（HTML/PDF 友好） | 现有周报/Markdown 导出与练习单 HTML，缺面向家长/教师的完整阶段报告 | 新增独立 HTML 报告渲染器（内联 CSS/Plotly 静态图或 SVG，不依赖外网），包含阶段概览、掌握度变化、错题分布、下阶段建议与数据来源说明；浏览器“打印为 PDF”即可归档；复用 `report/` 与 `analytics/` | 家校沟通与学习复盘更有说服力，离线可用 | P2 | HTML 快照测试（无外链）；空数据/大数据场景；打印样式与 390px 检查；不泄露密钥 |
| NF-09 | 移动壳 WebView 兼容诊断与最低版本提示 | 旧 Android System WebView 可能导致 Streamlit 前端样式/脚本异常，但用户难以定位 | Android 壳读取 `WebSettings.getUserAgentString()` 解析 Chromium 主版本，过低时弹出说明与更新入口；iOS 壳检查系统版本/内容进程异常时给出可操作提示；不阻断可用设备 | 降低移动端兼容类支持成本 | P2 | 静态契约测试（Manifest/Java/Swift 守卫）；版本阈值文档化；不新增权限；耗时仅启动一次 |
| NF-10 | 学习内容运营仪表盘（本地只读） | 内容维护者需要知道 122 知识点/366 题的难度、题型、步骤、模板覆盖与缺口 | 基于 OPT-27 内容 CLI，在设置/开发者面板展示或导出覆盖矩阵（学段/课程/题型/难度/步骤/板书/情境/AI 模板）；高亮缺口与未绑定内容 | 指导内容扩充与质量提升，避免人工盘点 | P2 | 覆盖统计单测与快照；只读不修改内容；与严格校验结果一致 |

## 5. 实施路线图与质量门禁

### 5.1 分阶段计划

| 阶段 | 范围 | 交付物 | 退出条件 |
|---|---|---|---|
| 阶段 0：基线与快赢（P0） | OPT-01 Ruff 配置与 CI lint、OPT-03 测试 markers 与分层、OPT-11 抽取 UTF-8 启动样板、OPT-12 定向仓储查询（先做接口与核心查询） | 配置、CI 变更、小范围代码整理 | 全量回归通过；lint 绿灯；快分层耗时下降；无行为变更 |
| 阶段 1：核心体验与安全（P1） | OPT-02 依赖锁定、OPT-04 覆盖率、OPT-05 类型检查试点、OPT-06 结构化日志、OPT-07 迁移前备份、OPT-08 供应链扫描、OPT-09 文档体系、OPT-10 拆分 `app.py`、OPT-13 领域错误、OPT-16 首屏懒加载、OPT-17 SQL 聚合、OPT-18 知识树/侧栏优化、OPT-22 安全配对、OPT-23 密钥加固、OPT-24 对抗语料、OPT-26 模板注册表、OPT-27 内容 CLI；功能 NF-01 备份恢复、NF-02 模拟考试、NF-03 知识检索、NF-04 移动配对与诊断 | 按迭代拆分 PR/提交，逐项附测试与文档 | 每项对应验收标准通过；全量回归 + 兼容性测试 + 视觉/移动壳 CI 通过；无新增高危安全项 |
| 阶段 2：深化与扩展（P2） | OPT-14/15/19/20/21/25/28/29、NF-05 周计划、NF-06 多档案、NF-07 薄弱强化卷、NF-08 可打印报告、NF-09 WebView 兼容提示、NF-10 内容运营面板 | 分阶段迭代与文档 | 兼容性矩阵扩展（旧库/快照/移动端）；性能基准不退化；无障碍与打印报告验收通过 |

### 5.2 每项交付的统一质量门禁

1. **功能与回归**：定向测试新增/更新（不修改既有测试绕过失败）；全量 `MATHCOACH_CONTENT_STRICT=1 python -m pytest -q` 保持全绿；AppTest 覆盖主流程、边缘使用（空数据/游客/重复操作/超时）与异常输入（注入、损坏数据、非法配置）。
2. **兼容性**：涉及 SQLite/快照/导出/环境入口的改动必须补充旧版本数据迁移/降级/回退测试；保持 Python 3.11–3.14 与 Windows/macOS/Linux CI 矩阵；移动壳改动须通过 `mobile-build.yml` 双端构建与静态契约测试。
3. **性能**：涉及聚合/首屏/渲染的改动附基准前后对比；不得使现有延迟断言或用户可感知耗时退化；不以放宽阈值作为通过手段。
4. **安全与隐私**：不降低既有注入/答案屏蔽/写红线/脱敏/同意边界；新增日志、导出、备份、网络功能必须测试不泄露密钥与学习数据；移动访问保持 HTTPS-only。
5. **工程与文档**：ruff/compileall 通过；新增配置/CLI/功能同步 README、CHANGELOG、对应 docs 与部署指引；提交按逻辑单元、英文 conventional commits、经明确授权后推送。

### 5.3 关键风险与应对

| 风险 | 影响 | 应对 |
|---|---|---|
| 拆分 `app.py` 改变控件顺序/`key` 导致 AppTest 与视觉回归失败 | 回归成本高 | 只做机械提取、不改渲染顺序；先补黄金 AppTest/截图基线；分批评审提交 |
| SQL 聚合与旧内存统计口径不一致 | 指标错误 | 保留旧实现作对照测试（随机数据集逐项相等）；先埋开关/灰度 |
| 多档案/备份恢复涉及数据库路径与迁移 | 数据丢失风险 | 默认档案保持现有路径；恢复/删除前强制备份；只做整库文件级操作，不修改现有表结构（多档案优先独立目录方案） |
| 局域网配对引入兼容问题（WebSocket/静态资源/Cookie） | 手机端无法使用 | 配对默认关闭保持兼容，开启模式做 HTTP+WS 端到端测试；Cookie 同源与过期策略；提供排障指引 |
| 新增工程依赖（coverage/mypy/axe/pip-audit）受“禁止擅自安装依赖”约束 | 阻塞 CI | 列入待授权清单，先设计配置与本地验证方案；经用户明确授权后再安装/写入 CI |
| 移动端真机/签名环境缺失 | 无法证明真实设备体验 | 静态契约 + CI 模拟器/构建 + 文档明确未执行项，不伪造通过结论 |

## 6. 建议的立即可执行首批任务（下一步授权后）

1. **批次 A（工程基线，已完成）**：OPT-01 Ruff 配置与 CI lint + OPT-03 测试 markers/分层 + OPT-11 抽取 UTF-8 启动样板（纯整理、风险最低）；实施与验证记录见第 7 节。
2. **批次 B（数据与性能，已完成）**：OPT-12 定向仓储查询 + OPT-17 学习指标 SQL 聚合下推 + 基准对比测试；实施与验证记录见第 8 节。
3. **批次 C（安全与数据保障）**：NF-01 一键备份与恢复（含 manifest/SHA256/版本校验）+ OPT-23 密钥文件权限加固。
4. **批次 D（核心体验）**：NF-02 模拟考试模式或 NF-03 知识检索（二选一先做，复用现有能力，独立 AppTest 闭环）。

> 以上批次均需按“一次逻辑单元一个提交、先测后改、全量验收”执行；涉及新增依赖或数据库结构变更时，先提交方案与回退计划并等待明确授权。

## 7. 批次 A 实施记录（2026-12-25）

| 任务 | 状态 | 实施内容 | 验证结果 |
|---|---|---|---|
| OPT-01 Ruff 静态检查与 CI 门禁 | 已完成 | `pyproject.toml` 增加 `[tool.ruff]`（`target-version="py311"`、`line-length=100`、排除 `docs/mobile/static/assets`）与 `select=["F","E4","E7","E9","I","PLW","PIE"]`；`requirements.txt` 锁定 `ruff==0.17.8`；`tests.yml` 新增 `Ruff lint` job，任意分支 push 与 PR 同步自动执行 `python -m ruff check . --output-format=github`，失败阻断；清理 31 个文件导入排序与 3 处规则告警（`judge.py`/`symbolic.py` 仅补 `# noqa` 不改行为、`study/store.py` 嵌套 `max` 等价展平）；新增 `tests/test_engineering_config.py` | `ruff check .` 0 错误；`--output-format=github` 退出码 0；lint 阻断与触发范围由 `test_ruff_version_pinned_and_ci_lint_job_blocks_merge` 校验 |
| OPT-11 UTF-8 启动样板统一 | 已完成 | 新增 `mathcoach/console.py::configure_utf8_stdio()`；替换 `mathcoach/launcher.py`、`optimization/cli.py`、`optimization/service.py`、`scripts/serve_mobile.py`、`collect_android_bg_metrics.py`、`build_brand_icons.py`、`build_desktop.py`、`launch_desktop.py` 共 8 处重复实现；独立脚本显式注入仓库根路径，冻结环境保持跳过 | 源码扫描仅 `mathcoach/console.py` 含 `reconfigure(encoding="utf-8")`；非 UTF-8 子进程与脚本回归通过；公共函数幂等/异常容忍/单一实现测试通过 |
| OPT-03 测试分层与反馈提速 | 已完成（首轮） | `pyproject.toml` 注册 `unit/apptest/perf/visual/slow` 并启用 `--strict-markers`；`tests/conftest.py` 自动按文件分类（AppTest/视觉为 `slow`，性能预算文件为 `perf`）；`tests.yml` PR 跑 `pytest -q -m "not slow" --durations=15`，main push / `workflow_dispatch` / 每日 20:00 UTC 定时跑全量；非 lint job 限制 main/PR/定时执行 | 收集分布 914 fast / 220 slow / 1134 total；PR 快速分层 909 passed、6 skipped、220 deselected，54.40s（目标 ≤90s）；全量 **1129 passed, 6 skipped in 263.98s**（基线 1122 + 新增 7 项，0 失败） |

补充说明：
- 合并拦截的强制生效需在 GitHub 仓库分支保护规则中把 `Tests / Ruff lint` 设为 required status check（属于仓库线上设置，当前未修改）。
- 批次 A 改动已提交（`ba3ca7f`）并推送；GitHub Actions 验证：`Tests` run `51791887938` 10/10 job success（含 `Ruff lint`、Ubuntu 3.11–3.14 与 Windows 3.12 的 pytest 全量矩阵、wheel 冒烟、optimization-compat 三平台），`Visual regression` run `51791887968` success。
- OPT-03 后续如需继续压缩，可针对全量最慢 AppTest 复用 fixture/合并启动，作为独立迭代推进；当前快分层已满足目标且未删减任何既有用例。

## 8. 批次 B 实施记录（2026-12-25）

| 任务 | 状态 | 实施内容 | 验证结果 |
|---|---|---|---|
| OPT-12 仓储定向聚合查询 | 已完成 | `Repository`/`InMemoryRepository`/`SQLiteRepository` 新增 `card_practice_counts(card_id)`、`practice_counts_by_card()`、`receipt_totals()`；SQLite 增加 `idx_receipts_card_id`、`idx_mistakes_card_state`（旧库打开自动补齐）；新增 `card_practice_counts_for`/`practice_counts_by_card_for`/`receipt_totals_for` 兼容回退，`learning_status_for` 与 `app._mastery_rows` 改用定向接口；主库 schema 仍为 v5，无表结构变更 | SQL 与内存实现相对旧全量过滤逐项一致；旧仓储/页面快照回退一致；`learning_status_for` 行为不变；1 万收据 + 1 万错题旧全量 160.9ms → 定向 1.6ms，单卡 0.05ms |
| OPT-17 学习指标 SQL 聚合下推 | 已完成 | `StudyStoreProtocol` 增加 `study_metrics_aggregate()` 返回 `StudyAggregate`；SQLite `StudyStore` 用 `COUNT/SUM` 聚合 5 张表并保持旧窗口上限（10000 练习卷 / 100000 作答 / 100000 事件）与损坏 JSON 跳过语义；`InMemoryStudyStore` 等价实现；`build_study_metrics` 优先聚合、对旧存储兼容回退，既有收据改走 `receipt_totals()`；学习库新增 `paper_id`/`exercise_id`/`created_at` 等索引 | SQL、内存与旧全量列举结果逐项一致（含损坏练习卷、窗口截断）；10 万作答 + 10 万事件旧列举约 786–814ms → SQL 聚合约 27–29ms（降约 96%，<50ms） |
| 基准与等价回归测试 | 已完成 | 新增 `tests/test_data_performance.py` 7 项，覆盖双后端等价、兼容回退、知识点状态、10k/100k 基准与窗口语义 | 7 passed；PR 快速分层 916 passed、6 skipped、220 deselected，59.34s（墙钟 61.39s）；全量 **1136 passed, 6 skipped in 270.93s**；Ruff 0 错误，`compileall` 通过 |

补充说明：
- 批次 B 改动已提交（`c6f859a`）并推送；GitHub Actions 验证：`Tests` run `51796892169` 10/10 job success（含 `Ruff lint`、Ubuntu 3.11–3.14 与 Windows 3.12 的 pytest 全量矩阵、wheel 冒烟、optimization-compat 三平台），`Visual regression` run `51796892113` success。
- 本轮未修改既有测试、未改变判题/调度/安全核心行为，未新增运行时依赖；索引均为 `CREATE INDEX IF NOT EXISTS`，旧库打开时自动补齐。
