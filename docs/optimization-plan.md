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
4. **批次 D（核心体验）**：NF-03 知识检索、筛选与收藏已完成（见第 11 节）；NF-02 模拟考试模式与 OPT-18 剩余项（侧栏分组、学段折叠懒渲染、最近使用）已完成（见第 12 节）。
5. **批次 C1（启动性能与重跑减负，已完成）**：OPT-16（openai/Plotly 延迟导入 + `app.py` 按页面/模式懒加载 + `analytics` 首屏解耦）+ 知识点树与先修/叙事 YAML 的重跑缓存 + 错题先修缺口单查询去重；未触及批次 C 计划项，实施与验证记录见第 9 节。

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

## 9. 批次 C1 实施记录（2026-12-26）

| 任务 | 状态 | 实施内容 | 验证结果 |
|---|---|---|---|
| OPT-16 启动导入懒加载（首段） | 已完成 | `mathcoach/llm/openai_provider.py` 仅在未注入客户端、真正创建客户端时导入 `openai`；`mathcoach/board/render.py` 与 `mathcoach/scenario/render.py` 仅在构建图形时导入 Plotly 与图形构建器（`TYPE_CHECKING` 保留注解）；未改判分、调度或安全行为 | 隔离进程探针（各 2 次取中位）：`import mathcoach.llm` 2414.2 → 465.3 ms；`import mathcoach.board` 2556.3 → 1939.8 ms；`import mathcoach.scenario` 934.2 → 501.5 ms；既有冷导入链路 `mathcoach + session.engine + ai_practice` 2717.2 → 786.2 ms；裸 `import app` 9914.9 → 6302.9 ms；导入后 `sys.modules` 确认 llm 不再含 openai、scenario 不含 plotly/numpy、board 不含 plotly（仍含 sympy，来自导入期板书预检，属既有设计未改） |
| 重跑 YAML 解析减负 | 已完成 | `mathcoach/ui/knowledge_browser.py` 新增 `_cached_knowledge_tree()`（`st.cache_resource`）替换每次浏览重跑的 `load_knowledge_tree()`；`app.py` 新增 `_load_prerequisites_cached()` 与 `_load_narrative_cached()` 缓存先修关系与叙事线，保持原异常提示与中止路径 | 本机直接计时：知识点树解析约 74 ms/次，缓存命中 0.035 ms/次且返回同一对象（两次调用 74.17 ms / 0.035 ms）；先修 1.78 ms + 叙事 4.19 ms 每次重跑不再重复解析；相关 AppTest 38 passed |
| 错题先修缺口单查询 | 已完成 | `app.py::_collect_gaps` 由两次全量 `list_mistakes(limit=None)` 改为一次全量读取，内存过滤 `ReviewState.MASTERED` 后复用同一份统计输入 | 与旧两次查询逐项等价（两后端 `list_mistakes` 均按 `created_at` 倒序，过滤不改变相对顺序）；相关 AppTest 与全量回归通过 |
| OPT-16 续：`app.py` 按页面/模式懒加载 | 已完成 | 将 `app.py` 顶层的 `mathcoach.board`、`mathcoach.paths`、`mathcoach.scenario`、`mathcoach.voice`、`mathcoach.report`、`mathcoach.export.package`、`mathcoach.insights`、`mathcoach.ui.ai_practice_page`、`mathcoach.ui.grade_page` 移入实际渲染函数（或分支）内导入；新增 `from __future__ import annotations` 与 `if TYPE_CHECKING:` 保留 `BoardFrameSpec`/`SolutionPath`/`ExplainableReport` 注解；渲染顺序与行为不变 | 同口径探针（合并 `app.py` 顶层 import 语句、隔离进程）：**4719.6 → 3186.0 ms（−32.5%）**；裸 `import app` 6302.9 → 5196.3 ms；导入阶段 `sys.modules` 不再出现 `sympy`（原先由 `board`/`paths` 导入期 verify 预检触发，导入链中占约 1.48 s）；`tests/test_import_laziness.py` 新增 AST 回归锁定顶层不导入上述模块；全量 **1140 passed, 6 skipped in 316.48s** |
| OPT-16 续二：消除 `mathcoach.analytics` 首屏间接导入 | 已完成 | `app.py` 将 `TemplateNarrator`/`build_attribution`/`build_narrator` 移入 `_render_attribution_feedback` 与 `_render_quiz_attributions`；`mathcoach/ui/settings.py` 将 `..analytics.credentials` 移入 `_render_analysis_ai_config`（原先顶层导入会先执行 `analytics/__init__.py` 全量加载） | 隔离进程探针确认执行 `app.py` 顶层导入与裸 `import app` 后 `sys.modules` 均不含 `mathcoach.analytics`；新增 `import mathcoach.ui.settings` 不加载 analytics 的子进程回归；同口径导入探针 3186.0 → 3142.3 ms（净降约 44 ms，因 pydantic 等共享依赖仍由其他首屏模块加载）；学情分析配置页/归因定向测试与全量 **1141 passed, 6 skipped in 315.91s** 通过 |
| OPT-16 续三：消除 `mathcoach.steps` 首屏加载（含步骤目录解析） | 已完成 | `mathcoach/steps/__init__.py` 改为 PEP 562 懒导出：`if TYPE_CHECKING:` 保留静态类型解析，`__getattr__` 首次访问时导入对应子模块（`.catalog`/`.checker`/`.models`/`.service`/`.store`）并写入模块命名空间，`__dir__` 返回含 `__all__` 的公开名；`import mathcoach.steps` 不再执行模块级 `CATALOG = load_step_catalog()`；`app.py` 将 `_load_dependence_signal`、`_load_step_insights` 改为从 `mathcoach.steps.store` 直接导入 `StepStore`/`step_db_path`，首屏 `_restore_session → _build_session_engine → _load_dependence_signal` 链路只加载步骤存储与模型 | AppTest 首屏探针（隔离子进程）：`mathcoach.steps.catalog` 由 True → False，`mathcoach.steps` 仅余轻量包入口，`mathcoach.analytics`/`mathcoach.board`/`mathcoach.paths`/`sympy`/`openai` 保持 False、`exception False`；独立进程 `import mathcoach.steps` 41.1/41.5 ms（原 `import mathcoach.steps.catalog` 冷导入 779.2/790.3 ms，其中 `yaml`/`pydantic` 等与首屏其他模块共享）；在 `app.py` 顶层导入后追加 `import mathcoach.steps.catalog` 的增量成本 36.0/39.1 ms（其中 `load_step_catalog()` 本体 21.4/24.1 ms）；同口径 `app.py` 顶层导入合并探针 median 3359.0 → 3340.4 ms（`tutor.catalog` 等仍由 `planner`/`mastery` 加载，净降约 19 ms，与增量成本同量级）；新增子进程回归断言导入包与访问 `StepVerdict`/`StepStore` 不加载目录、访问 `STEP_SPECS` 时按需加载；步骤相关定向测试 55 passed；全量 **1143 passed, 6 skipped in 324.48s** |
| OPT-16 续四：`mathcoach.memory` 懒导出 + memory 页面模块与 `planner`/`worksheet` 移入渲染函数 | 已完成 | `mathcoach/memory/__init__.py` 改为 PEP 562 懒导出（`__getattr__` 首次访问时导入 `.dashboard`/`.path`/`.recheck`/`.report`/`.repository`/`.review_package`/`.scheduler` 对应符号并写入模块命名空间，`__dir__` 返回含 `__all__` 的公开名，`if TYPE_CHECKING:` 保留静态类型解析）；`app.py` 顶层仅保留首屏需要的 `mathcoach.memory.repository`，`memory.dashboard`/`memory.path`/`memory.report`/`memory.review_package`/`memory.scheduler` 分别移入 `_render_dashboard`/`_render_learning_path`/`_collect_gaps`/`_render_mistake_book`/`_render_weekly_report`/`_render_review_package`/`_render_review_plan`，`mathcoach.planner` 移入 `_render_planner`、`mathcoach.worksheet` 移入 `_render_worksheet`/`_render_planner` | AppTest 首屏探针（隔离子进程）：`mathcoach.planner`、`mathcoach.worksheet`、`mathcoach.memory.dashboard`/`path`/`recheck`/`report`/`review_package` 均由 True → False，仅 `mathcoach.memory`、`repository`、`scheduler`（`repository` 直接导入 `next_review`）保留，`exception False`；在 `app.py` 顶层导入后追加各模块的增量成本：`memory.dashboard` 2.5–2.7 ms、`memory.path` 3.1–3.5 ms、`memory.recheck` 2.8 ms、`memory.report` 3.1–3.2 ms、`memory.review_package` 2.4–2.5 ms、`planner` 31.9–32.0 ms（`worksheet` 随 `planner` 加载计 0.0 ms）；同口径 `app.py` 顶层导入合并探针 median 3340.4 → 3312.3 ms（本机波动，净降约 28 ms）；独立进程 `import mathcoach.memory` 仅加载包入口（`sys.modules` 仅 `mathcoach.memory`）；新增 `tests/test_import_laziness.py` 回归（memory 包懒导出 + `app.py` 顶层 AST 集合）；memory/planner/worksheet UI 与调度定向 112 passed；全量 **1144 passed, 6 skipped in 324.07s** |
| OPT-16 续五：`mathcoach.optimization` 包、启动接入与界面懒加载 | 已完成 | `mathcoach/optimization/__init__.py` 改为 PEP 562 懒导出（`__getattr__` 首次访问时导入 `.engine`/`.models` 对应符号并写入模块命名空间，`__dir__` 返回含 `__all__` 的公开名，`if TYPE_CHECKING:` 保留静态类型解析），导入设置或模型不再连带加载执行引擎；`mathcoach/optimization/startup.py` 将 `.audit`/`.engine` 移入 `_execute`，未启用或未授权时不再加载执行链；`mathcoach/ui/optimization.py` 将 `platform_service`/`audit`/`engine`/`experience`/`models`/`preview`/`rollback`/`settings`/`strategy` 分别移入 `render_optimizer_first_run_prompt`、`render_optimization_section`、`_action_title`、`_sync_experience_session_state`（`AuditLog` 注解经 `TYPE_CHECKING` 保留） | AppTest 首屏探针（隔离子进程）：首屏加载的 `mathcoach` 模块 123 → 113，`mathcoach.optimization.engine`/`audit`/`db`/`experience`/`platform_service`/`preview`/`prewarm`/`rollback`/`self_heal`/`strategy` 全部不再加载，仅保留首次询问与设置读取所需的 `optimization`/`models`/`guard`/`settings`/`startup`，`exception False`；importtime：`mathcoach.ui.optimization` 62.8 → 2.3 ms，导入阶段不再出现任何 `mathcoach.optimization.*` 子模块；在 `app.py` 顶层导入后的增量成本：首屏仍需的 `optimization.settings` 13.1–13.5 ms、`optimization.startup` 3.2–8.4 ms，原链额外加载的 `optimization.engine` 36.3–37.9 ms + `platform_service` 23.1–24.0 ms（合计约 59–62 ms 已移除）；同口径 `app.py` 顶层导入合并探针 median 3312.3 → 3197.0 ms（本机波动，净降约 115 ms）；新增 `tests/test_import_laziness.py` 回归；优化器定向 45 passed、1 skipped；全量 **1145 passed, 6 skipped in 329.03s** |
| OPT-16 续六：知识点浏览的学习页/学习存储按需导入 + 相似题召回 `recall` 移入业务函数 | 已完成 | `mathcoach/ui/knowledge_browser.py` 将 `.learning_page`（`render_learning_gate`/`render_structured_learning`）与 `.study_runtime`（`get_study_store`）从顶层移入 `render_knowledge_browser`；`app.py` 移除顶层 `mathcoach.ui.study_runtime` 与 `mathcoach.recall` 导入，分别移入 `_render_ai_hint_section`/`_render_dashboard` 与 `_start_similar_recall`/`_render_independent_check`/`_render_similar_practice` 内嵌 `_on_submission`；其余 `mathcoach.study` 引用位于已延后的 `ui.learning_page`/`ui.ai_practice_page`/`learning/*`/`ai_practice/*`/`memory/cleanup.py` 链内，不在首屏链路故未改动 | AppTest 首屏探针（隔离子进程）：首屏加载的 `mathcoach` 模块 113 → 102，`mathcoach.learning`/`learning.content`/`learning.progress`、`mathcoach.study`/`study.metrics`/`study.store`、`mathcoach.recall`/`recall.similar`/`recall.store`、`mathcoach.ui.learning_page`/`ui.study_runtime` 全部不再加载，`exception False`；importtime：`mathcoach.ui.knowledge_browser` 37.1 → 11.4 ms，导入阶段不再出现 learning/study/recall 子模块；在 `app.py` 顶层导入后追加的增量成本：`ui.learning_page` 26.2–27.1 ms、`ui.study_runtime` 2.4–2.6 ms、`recall` 10.2–10.5 ms（合计约 39–40 ms 已移除）；同口径 `app.py` 顶层导入合并探针 median 3197.0 → 3192.6 ms（差值在环境噪声内，以模块探针与增量成本为准）；新增 `tests/test_import_laziness.py` 回归（knowledge_browser 子进程探针 + 顶层 AST 集合加入 `recall`/`ui.study_runtime`）；召回/学习/知识点相关定向 131 passed；全量 **1146 passed, 6 skipped in 329.88s** |
| OPT-16 续七：`verify.symbolic` 延后 `multiprocessing`、`mastery` 包懒导出与页面按需导入、设置页子模块按需导入 | 已完成 | `mathcoach/verify/symbolic.py` 将 `import multiprocessing as mp` 与 `Connection` 移入 `TYPE_CHECKING`，仅在 `_SymbolicWorkerPool._spawn` 内局部导入 `multiprocessing`（静态白名单校验不再加载多进程框架）；`mathcoach/mastery/__init__.py` 改为 PEP 562 懒导出（`__getattr__` 按需导入 `.kc_view`/`.repair`/`.speed`，`__dir__` 返回含 `__all__` 的公开名，`if TYPE_CHECKING:` 保留静态类型解析）；`app.py` 移除顶层 `mathcoach.mastery` 导入，将 `weak_kc_recommendations`/`build_kc_progress`/`build_repair_plan`/`WEAK_KC_THRESHOLD`/`observation_weight`/`quality_for_correct`/`reference_seconds_from_history` 分别移入 `_next_recommendations`/`_render_dashboard`/`_render_learning_path`/`_record_review_write`/`_render_review_package`（`RepairPlan` 注解经 `TYPE_CHECKING` 保留）；`mathcoach/ui/settings.py` 将 `.grade_page` 与 `.focus_audio` 移入 `_render_grade_default_form` 与 `render_settings_page` | AppTest 首屏探针（隔离子进程）：首屏加载的 `mathcoach` 模块 102 → 97，`mathcoach.mastery.kc_view`/`mastery.repair`/`tutor.kc_graph`/`ui.grade_page`/`ui.focus_audio` 不再加载、`multiprocessing` 不在 `sys.modules`，仅保留 `session.engine` 需要的 `mastery` 与 `mastery.speed`，`exception False`；importtime：`mathcoach.verify.symbolic` 30.9 → 6.2 ms cum；在 `app.py` 顶层导入后追加的增量成本：`mastery.kc_view` 2.4–2.5 ms、`mastery.repair` 9.4–9.9 ms、`ui.grade_page` 2.2–4.1 ms、`ui.focus_audio` 2.4–3.6 ms、`multiprocessing` 10.6–14.1 ms（合计约 27–34 ms 已移除）；同口径 `app.py` 顶层导入合并探针 median 3192.6 → 3019.7 ms（runs 3035.9/3019.7/2718.2，波动较大仅作方向参考）；新增 `tests/test_import_laziness.py` 3 项回归；符号/掌握度/设置/音频/复习相关定向 97 passed；全量 **1149 passed, 6 skipped in 291.41s** |
| OPT-16 续八：`tutor`/`tutor.dialog` 包懒导出、会话引擎追问按需加载与 KC 目录/掌握度存储移出首屏 | 已完成 | `mathcoach/tutor/__init__.py` 改为 PEP 562 懒导出（`__getattr__` 首次访问时按 `.attempts`/`.catalog`/`.gate`/`.generation`/`.lesson`/`.mastery_store`/`.models`/`.pipeline` 导入并写入模块命名空间，`__dir__` 返回含 `__all__` 的公开名，`if TYPE_CHECKING:` 保留静态类型解析），导入包不再执行 `CATALOG = load_catalog()`；`mathcoach/tutor/dialog/__init__.py` 同模式懒导出（`.builder`/`.catalog`/`.judge`/`.models`/`.store`/`.wording`），导入包不再执行 `CATALOG = load_dialog_catalog()`；`mathcoach/session/engine.py` 顶层仅直接导入 `.dialog.models` 的 `DialogEvent`/`DialogEventKind`/`DialogOutcome`，`FollowUpSpec`/`FollowUpClient`/`VerifyFn`/`FollowUpBuild`/`DialogCatalog` 移入 `TYPE_CHECKING`，并以模块级 `build_follow_up`/`judge_follow_up` 包装函数在调用时局部导入 `builder`/`judge`（保持 `monkeypatch.setattr("mathcoach.session.engine.build_follow_up", ...)` 兼容）；`app.py` 移除顶层 `mathcoach.tutor.catalog`（`KC_BY_ID`）与 `mathcoach.tutor.mastery_store`（`KCMasteryStore`/`shadow_db_path`），分别移入 `_render_kc_visual_hint`、`_step_recorder`、`_load_kc_mastery` | AppTest 首屏探针（隔离子进程）：首屏加载的 `mathcoach` 模块 97 → 85，`tutor.catalog`/`tutor.mastery_store`/`tutor.attempts`/`tutor.gate`/`tutor.generation`/`tutor.lesson`/`tutor.models`/`tutor.pipeline`/`tutor.prompts`/`tutor.kc_graph` 与 `tutor.dialog.catalog`/`tutor.dialog.builder`/`tutor.dialog.judge` 均不再加载，仅保留 `tutor`/`tutor.dialog` 包与 `tutor.dialog.models`/`store`/`wording`，`exception False`（单独运行 elapsed 6022.3 ms，与上一轮 5934–6056 ms 区间持平）；importtime：`mathcoach.tutor` 3.1 ms cum、`mathcoach.tutor.dialog` 7.6 ms cum，导入阶段不再出现 `tutor.catalog`（上一轮 56.4 ms cum）/`tutor.dialog.catalog`（15.8 ms cum）/`builder`（22.6 ms cum）/`judge`；在 `app.py` 顶层导入后追加的增量成本：`tutor.catalog` 28.6–29.8 ms、`tutor.mastery_store` 5.3–5.9 ms、`tutor.dialog.catalog` 9.9–10.4 ms、`tutor.generation` 5.3–5.7 ms、`tutor.gate` 2.6–2.8 ms、`tutor.lesson` 2.5–2.6 ms、`tutor.pipeline` 2.1–2.2 ms、`tutor.dialog.builder` 2.4–2.6 ms、`tutor.dialog.judge` 3.2 ms（`attempts`/`models`/`prompts` 已随其他链加载计 0.0 ms；合计约 63–64 ms 已移除）；全量包导出核对：`tutor` 60/60、`dialog` 33/33 名均可按需解析并缓存，未知属性抛 `AttributeError`；同口径 `app.py` 顶层导入合并探针 median 3069.8 ms（首测 3130.1 ms；上一轮 3019.7 ms，差值在环境波动内，以模块探针与增量成本为准）；新增 `tests/test_import_laziness.py` 3 项回归（`tutor` 包懒导出、`dialog` 包懒导出、`session.engine` 导入不加载 dialog catalog/builder），该文件共 16 项；定向 144 passed；全量 **1152 passed, 6 skipped in 337.35s** |
| 回归测试 | 已完成 | 新增 `tests/test_import_laziness.py`（4 项隔离子进程探针 + 1 项 `app.py` 顶层导入 AST 回归）：导入 `mathcoach.llm` 不加载 openai、导入 `mathcoach.board`/`mathcoach.scenario` 不加载 plotly 且构建器仍能返回图形、导入 `mathcoach.ui.settings` 不加载 analytics；`app.py` 顶层不再导入按页面/模式使用的模块 | 新增 5 passed；全量 `MATHCOACH_CONTENT_STRICT=1 python -m pytest -q`：**1141 passed, 6 skipped in 315.91s**（基线 1136 + 新增 5，0 失败）；`ruff check .` 0 错误，`compileall` 通过 |

补充说明：
- 未修改 `domain/`、安全层、调度或判分核心逻辑；未修改既有测试；未新增运行依赖；未改界面文案。
- 探针为本机前后对比（Windows 11 / Python 3.14.7，同一 venv），仅用于验证方向与量级，未纳入 CI 硬阈值。
- OPT-16 未完成部分：`mathcoach.board`/`mathcoach.paths` 首次渲染板书或备选路径时仍会一次性导入 sympy（原启动期成本后移至使用时刻，总量不变）；已完成 `memory`/`steps`/`optimization`/`mastery`/`tutor`/`tutor.dialog` 包懒导出与 memory 页面模块、`planner`/`worksheet`、优化执行链、知识点学习页/学习存储、`recall`、`verify.symbolic` 多进程框架、`tutor` 教学管线与追问目录的延后加载；剩余首屏开销主要为共享第三方依赖（`llm.base`/`tutor.dialog.models`/`optimization` 模型所需 pydantic、内容与目录解析所需 yaml，均为必需）以及 `ui.first_run`/`ui.settings`、`session.engine` 等运行必需链，单点收益 ≤3.4 ms 的 `session.daily`/`update_check` 未处理。
- 上述改动尚未提交；批次 C 已于 2026-12-26 实施（见第 10 节）；批次 D（NF-02 模拟考试 / NF-03 知识检索）及 OPT-02/04/05/06/07/08/09/10/13/14/15/18/19/20/21/22/24/25/26/27/28/29 仍待排期。

## 10. 批次 C 实施记录（2026-12-26）

| 任务 | 状态 | 实施内容 | 验证结果 |
|---|---|---|---|
| OPT-16 续九：`ui.first_run`/`ui.settings` 内部子模块评估与惰性拆分 | 已完成 | 新增 `mathcoach/ui/settings_runtime.py` 承载首次启动所需的 `load_settings`/`current_settings`/`_save_settings`/`apply_runtime_settings`/`inject_font_size_css`/`_rebuild_provider`，运行时按使用点导入 `memory.settings_repo`/`llm`/`theme_background`/`domain.settings`；`ui/first_run.py` 顶层移除 `.settings`/`memory.repository`/`domain.settings`，保留可被 monkeypatch 的模块级 `load_settings`/`current_settings`/`build_repository` 包装；`ui/settings.py` 仅在渲染时局部导入 `.knowledge_browser`/`.milestones`/`.motion`/`.optimization`/`.sound`/`.theme`/`.theme_background`/`domain.fsrs`/`llm`/`memory.settings_repo`/`domain.settings` 导出函数，并保留运行时函数重导出兼容既有导入；`app.py` 改为从 `ui.settings_runtime` 导入启动函数、`render_settings_page` 移入 `_render_settings_tab`、`ui.milestones` 移入两处庆祝调用点 | AppTest 首屏探针：仅完成拆分后首屏 `mathcoach` 模块 85 → 84（`ui.settings`、`ui.milestones` 不再加载，新增 `ui.settings_runtime`），随后接入密钥加固模块 `security`/`security.secret_files` 为 86；`mathcoach.backup`/`ui.settings`/`ui.milestones` 在首屏均为 False、`exception False`；同轮 AppTest elapsed 4830.7–4868.5 ms（上一轮 5934–6056 ms，环境波动）；同口径 `app.py` 顶层导入合并探针 median 2516.0 ms（runs 2511.5/2516.0/2534.2；上一轮 3069.8 ms，波动较大仅作方向参考）；`tests/test_import_laziness.py` 新增 2 项（`first_run` 导入不加载设置页/组件/llm/仓储；`ui.settings` 导入不加载页面专属子模块与 backup/security）共 18 项；相关定向 136 passed、1 skipped |
| OPT-23：本地密钥文件权限加固与可选系统加密 | 已完成 | 新增 `mathcoach/security/secret_files.py`：写入采用同目录临时文件 + fsync + `os.replace` 原子替换，替换前把旧文件备份为 `.bak`；POSIX 目录 0700/文件 0600；Windows 通过 `icacls /inheritance:r /grant:r *SID:(F)` 仅保留当前账户访问；权限或加密失败返回提示文本不阻断保存；`MATHCOACH_SECRETS_ENCRYPTION=dpapi` 时在 Windows 使用 DPAPI 生成版本化信封 `dpapi-v1`，不可用时明文回退并提示；清空凭据同时删除 `.bak`；拒绝写入符号链接；`memory/settings_repo.py` 与 `analytics/credentials.py` 改走统一读写并支持 `warnings` 参数；设置页保存凭据后把加固提示存入会话并在通知区展示 | 本机 Windows 实测 `icacls` 后密钥文件 ACL 仅剩当前账户 `(F)`（目录保留系统与管理员项）；`tests/test_secret_security.py` 9 项（原子/备份清理/权限失败降级/icacls 失败/损坏信封回退/符号链接拒绝/DPAPI 加密往返/加密降级，其中符号链接用例在当前环境跳过）；既有凭据往返、分析凭据与设置页测试全部通过；POSIX 权限位断言未在当前 Windows 环境执行，需由 Linux/macOS CI 验证 |
| NF-01：备份与恢复核心（含清单/SHA-256/版本校验/加密/自动备份） | 已完成 | 新增 `mathcoach/backup/archive.py`、`service.py`、`cli.py`、`__main__.py` 与包入口：登记主库与 7 个旁路库（steps/dialog/recall/kc/representation/scratch/study），用 SQLite 在线备份 API 生成快照并做 `PRAGMA quick_check`；`manifest.json` 记录格式版本、生成时间、应用版本、主库 schema 版本与逐库 exists/大小/SHA-256/schema/表名；归档成员白名单校验，拒绝额外成员、篡改成员与路径穿越；恢复前校验 schema 不高于 `SCHEMA_VERSION`、成员摘要与暂存库完整性；默认先自动备份当前数据（加密来源用同口令加密恢复前备份）；恢复时清理旧 WAL/SHM/journal 后原子替换并移除备份中不存在的旁路库；拒绝仓库内写入与符号链接目标；不触碰密钥文件；支持可选口令加密（scrypt + AES-256-GCM，版本化头）；CLI 提供 backup/verify/restore，口令仅读 `MATHCOACH_BACKUP_PASSPHRASE`，restore 需 `--confirm` | `tests/test_backup_restore.py` 10 项通过：备份→修改→恢复往返一致（含自动恢复前备份可再次恢复验证）、篡改成员拒绝且当前数据不变、损坏 ZIP/错误清单拒绝、主库 schema 更高版本拒绝、仓库内目标与密钥路径拒绝、加密备份不含明文/SQLite 头且错误口令拒绝/正确口令往返、默认 8 库清单随 `MATHCOACH_DB` 解析、CLI 全流程与缺口令/未确认保护；恢复后主库可正常加载授权与写入 |
| NF-01 设置页“备份与恢复”区块 | 已完成 | `ui/settings.py::_render_backup_section` 增加备份与恢复区块：游客模式显示禁用提示；非游客可按需生成备份（可选口令、会话内缓存、下载 `.mcbak`）并写入审计 `settings_backup`；上传备份后可先校验并展示清单摘要；恢复需输入 `RESTORE` 确认，执行前关闭会话内仓储/学习存储连接，成功后清理会话缓存并在下次重跑重建状态，失败也清理会话并显示错误；恢复/加固提示经 `_render_notices` 展示 | `tests/test_backup_ui.py` 2 项 AppTest 通过：游客模式无生成按钮并显示禁用提示；非游客模式展示区块、口令/确认输入与生成按钮，点击生成后出现“下载备份文件”入口与未加密提示；既有设置页 AppTest（`test_settings_ui.py`/`test_settings_p2.py`/`test_ui_theme_interactions.py`/`test_analytics_settings_ui.py`）保持通过 |

补充说明：
- 未修改既有测试文件（仅扩充新增的 `tests/test_import_laziness.py` 并新增 `tests/test_secret_security.py`、`tests/test_backup_restore.py`、`tests/test_backup_ui.py`）；未修改 `domain/`、`safety/`、判分/调度核心行为；未新增依赖清单条目；除新增的备份区块与加固提示外未改动既有界面文案。
- 加密备份使用 `cryptography`（已按授权写入 `requirements.txt` 与 `pyproject.toml`：`cryptography>=42`；本机实装 51.0.1）；缺少该库时明文备份与恢复保持可用，加密创建/解密返回明确错误，相关加密测试由 `importorskip` 跳过。
- 平台验证限制：DPAPI、`icacls` 与 Windows ACL 结果已在本机 Windows 11 / Python 3.14.7 实跑验证；POSIX 0600/0700 断言与 Ubuntu/macOS 路径未在本机执行；口令加密测试在本机通过（`cryptography` 可用），无该库环境会由 `importorskip` 跳过。
- 全量回归：`MATHCOACH_CONTENT_STRICT=1 python -m pytest -q`：**1174 passed, 7 skipped in 334.45s**（上一轮 1152 passed, 6 skipped；本轮新增 22 项通过 + 1 项平台跳过）；`ruff check .` All checks passed；`compileall` 通过；未提交 diff 与新增文件禁用措辞与待办标记扫描 0 命中。

## 11. 批次 D 实施记录（2026-12-26）

| 任务 | 状态 | 实施内容 | 验证结果 |
|---|---|---|---|
| NF-03：知识点搜索、学段/状态筛选、收藏与最近查看 | 已完成 | `mathcoach/ui/knowledge_browser.py` 新增纯函数 `search_text_for_node`/`query_tokens`/`filter_knowledge_nodes`/`stage_filter_options`/`status_for_tree_nodes` 与持久化辅助函数：搜索覆盖名称、说明、学段/课程名、卡片课程/章节/定义，空格分词 AND 匹配并限制 80 字符；学段选项仅保留含卡片的根学段；状态筛选复用 `practice_counts_by_card_for` 批量计数与单卡掌握度，仅对搜索/学段候选计算；左栏增加搜索框、学段与学习状态筛选、匹配计数与“清空筛选”，筛选态展示结果列表，默认态展示“最近查看/我的收藏”快捷入口与完整树；右栏增加收藏切换；收藏与最近查看存 `settings` 表（`knowledge_favorites`/`knowledge_recent`，最近 6 条），游客仅存会话；存储值经类型检查、去重与截断；`_render_tree` 与筛选共用一次遍历构建的子节点映射，减少重复全表扫描 | 新增 `tests/test_knowledge_search_filters.py` 7 项通过（122 节点无筛选全覆盖、名称/课程/多关键词搜索、学段/状态组合筛选与批量状态、收藏/最近往返与损坏值清洗、控件渲染 AppTest、搜索直达/收藏持久化/空结果/清空筛选 AppTest、游客会话隔离）；相关定向（新测试 + 知识点树 + 数据性能 + UI 延迟 + 导入延迟）42 passed；AppTest 探针：知识点页打开 326.0 → 331.1 ms、重跑 133.1 → 135.5 ms（控件新增 1 文本框/2 下拉框，122 节点默认渲染元素数基本不变），`exception False`；全量 **1181 passed, 7 skipped in 335.70s** |

补充说明：
- 本轮仅修改 `mathcoach/ui/knowledge_browser.py`、新增 `tests/test_knowledge_search_filters.py` 并同步 README/CHANGELOG/优化计划；未修改 `domain/`、安全层、判分与调度逻辑，未修改既有测试，未新增依赖。
- 收藏/最近查看与学习卡开关共用设置表，游客模式只写 `st.session_state`；查询串做 80 字符截断与 `max_chars` 限制，存储值只接受字符串列表；状态筛选只对候选节点批量查询，空筛选默认渲染路径不计算全量状态。
- 未完成部分：OPT-18 的侧栏模式分组与学段折叠懒渲染、NF-02 模拟考试模式仍待排期；顶部当前仅保留知识点页本地筛选，未把筛选状态写入 URL 查询参数。
- 全量回归：`MATHCOACH_CONTENT_STRICT=1 python -m pytest -q`：**1181 passed, 7 skipped in 335.70s**（上一轮 1174 passed, 7 skipped + 新增 7 项）；`ruff check .` All checks passed；`compileall` 通过；新增行与新增文件禁用措辞/待办标记扫描 0 命中。

## 12. 批次 D 续：OPT-18 剩余项与 NF-02 实施记录（2026-12-26）

| 任务 | 状态 | 实施内容 | 验证结果 |
|---|---|---|---|
| OPT-18：侧栏模式分组与展开/收起 | 已完成 | 新增 `mathcoach/ui/navigation.py`：`MODE_GROUPS` 定义“学习 / 复习 / 工具”三组与分组标识 `learning`/`review`/`tools`，覆盖全部 15 个模式（含新增“模拟考试”）；`render_mode_groups` 用 `st.expander(..., on_change="rerun")` 渲染分组，当前模式所在分组默认展开，`expander.open` 为假时跳过组内按钮渲染，按钮经 `on_click` 回调在控件实例化前切换模式并清理 `kp`/`grade` 查询参数；`app.py::_render_sidebar` 保留“功能”下拉框快速切换并接入分组导航与“最近使用”区域 | 新增 `tests/test_sidebar_navigation.py` 6 项通过：分组覆盖全部模式且分组标识/快捷键唯一；AppTest 首屏显示三组标题且默认仅当前分组渲染按钮；展开“工具”后出现仪表盘/导出等按钮并点击切换到“仪表盘”；收起后按钮消失；`nav_mode_daily` 切换持久化到设置表；新会话仍显示上次访问模式；知识点最近条目点击可回到对应知识点页。侧栏展开分组 AppTest 重跑中位 139.1 ms |
| OPT-18：最近使用 | 已完成 | 新增 `mathcoach/ui/recent_usage.py`：`RecentEntry(kind,id,label)`，`MAX_RECENT_USAGE=8`，记录时去除重复条目并置顶、截断标签、忽略非法类型/空 ID，存储值清洗损坏项；持久模式写 `settings.recent_usage`，游客仅写 `st.session_state["_recent_usage"]`；`app.py` 在侧栏渲染前记录当前功能模式或 `kp` 知识点，`knowledge_browser.render_knowledge_browser` 同步记录当前知识点；侧栏“最近使用（n）”按倒序渲染按钮，点击功能项或知识点直达，支持“清空最近使用” | 新增测试覆盖记录/去重置顶/上限 8 条/损坏值清洗/清空/游客不落盘；AppTest 验证切换模式后最近使用倒序展示、点击 `recent_mode_session` 返回陪练、点击最近知识点重新打开知识点页、清空后显示空态；当前条目在首位时重复渲染不重复写库 |
| OPT-18：学段折叠懒渲染 | 已完成 | `mathcoach/ui/knowledge_browser.py` 将 `_render_tree` 改为学段 `st.expander(..., expanded=False, key="knowledge_stage_<id>", on_change="rerun")`，仅在 `expander.open` 为真时调用 `_render_stage_children` 渲染课程与节点按钮；子节点映射由 `_children_map` 在首次展开时按需构建，折叠时不遍历子节点；右侧内容与搜索/筛选/收藏逻辑不变 | 新增 `tests/test_knowledge_stage_lazy.py` 2 项通过：默认 3 个学段面板均收起且 `knowledge_node_*` 按钮为 0；展开“高中”后按钮数与树内卡片数一致（55 个节点按钮，排除当前节点），点击节点切换 `kp` 且面板保持展开，收起后按钮归零；预热后单次树渲染折叠 0.60 ms、展开 5.13 ms（3 次采样 4.72–5.27 ms），测试断言展开 `< 200 ms`；AppTest 整页重跑折叠中位 135.8 ms、展开中位 141.6 ms（增量约 5.8 ms，均 `< 200 ms`） |
| NF-02：模拟考试核心 | 已完成 | 新增 `mathcoach/exam/__init__.py`、`mathcoach/exam/mock.py`：`ExamConfig`/`ExamState`/`ExamReport`/`WeakKnowledgePoint`/`ExamError`；`select_exam_cards` 校验学段与知识点范围；`build_exam_state` 按种子打乱卡片并分块调用 `generate_paper` 去重组卷（最多 20 题、每块 10 题）；`set_exam_answer`/`exam_answered_count`/`exam_elapsed_seconds`/`exam_remaining_seconds`/`exam_time_is_up`/`submit_exam` 实现作答、计时与交卷（空答按错、注入作答按未作答并计数）；`build_exam_report` 计算正确率、用时、薄弱知识点（仅统计已作答错题）与未答对明细；`exam_state_to_snapshot`/`exam_state_from_snapshot` 支持进行中快照并拒绝损坏/已交卷/内容移除数据；`record_exam_result` 复用 `record_paper_result`（`goal_prefix="模拟考试"`、`audit_op="exam"`）；`ai_practice/grading.py` 增加可选 `goal_prefix`/`audit_op` 默认参数，既有 AI 练习卷行为不变 | 新增 `tests/test_mock_exam.py` 5 项通过：学段/知识点筛选、同种子题目稳定、非法参数拒绝；交卷正确率/薄弱知识点/注入不上分；超时截断用时且未作答不计薄弱知识点；快照往返与非法快照拒绝；同意矩阵下收据/错题/BKT 行为（全开写入收据 1 张与错题 4 道并记 `exam` 审计；仅开收据无错题与 BKT 变化；游客不写收据/错题/BKT）。本机 10 题组卷中位 166.4 ms，交卷 0.35 ms，报告 0.02 ms |
| NF-02：模拟考试界面与会话恢复 | 已完成 | 新增 `mathcoach/ui/exam_page.py`：配置表单（学段范围、知识点多选、题量与限时）、单题无提示作答（上一题/下一题/交卷/放弃）、倒计时片段与超时自动交卷、报告页（正确率/用时 KPI、薄弱知识点、错题解析折叠面板、再考一次、查看错题本且按同意禁用）；`app.py` 新增 `MODE_EXAM` 与 `_render_exam`、`_exam_restore_text`、`_persist_exam_session`，扩展 `_restore_session` 支持 `kind="exam"` 恢复与过期清理；`mathcoach.exam`/`mathcoach.ui.exam_page` 保持按模式懒加载，并在 `test_import_laziness.py` 延迟导入集合中锁定 | 新增 `tests/test_mock_exam_ui.py` 5 项 AppTest 通过：配置组卷 5 题并全部答对（无提示按钮、作答前无参考答案，收据 5 张、错题 0）；答错与未答交卷写入 5 道错题、展示薄弱知识点并可切到错题本页签；刷新恢复第 2 题进度与作答、修改开始时间触发超时自动交卷并清空快照、再考一次回到配置；游客模式不写 SQLite 收据/错题/掌握度；响应式布局静态契约（`st.columns` + `theme.py` 768px 列堆叠） |
| 视觉基线刷新与 390px 截图验证 | 已完成 | 在 `.venv` 安装 `playwright==1.61.0`；`tests/test_visual_regression.py` 浏览器启动优先系统 Chrome，缺失时回退 Playwright Chromium 与系统 Edge；新增视觉数据库夹具 `visual_db` 与 `_reset_visual_state`，每个用例前清理 `active_session` 与 `settings.recent_usage` 避免跨用例状态污染；新增 `test_visual_mobile_390_first_screen_sidebar_and_exam`，在 390×844 视口截取首屏、侧栏分组展开、模拟考试配置三态，并在每态断言文档与主容器 `scrollWidth <= clientWidth + 1`；临时目录安装 Streamlit 1.59.0 后以 Playwright Chromium 生成初版 6 张基线（桌面 `first_screen`/`quiz`/`receipt` 与移动 `first_screen_390`/`sidebar_390`/`exam_config_390`）；CI 首次运行暴露出 Windows 与 Ubuntu Chrome 字体渲染差异后，改用 CI 产物实际截图替换 6 张基线，并将本地 Windows 非严格冒烟阈值由 3% 调整为 6%（CI 严格阈值保持 0.5%）；`requirements-visual.txt` 注释同步回退策略，`README.md`、`docs/ui-polish.md` 同步基线清单与本地命令 | 本地 `tests/test_visual_regression.py` 2 passed、`tests/test_visual_workflow.py` 4 passed；GitHub Actions `Visual regression` 首次运行 `51927303624`（commit `fb3cedb`）在 Ubuntu Chrome + `VISUAL_MAX_DIFF_RATIO=0.005` 下因跨平台字体渲染差异失败：`first_screen` 1.457%、`quiz` 2.495%、`receipt` 1.656%、`first_screen_390` 3.541%、`sidebar_390` 2.221%、`exam_config_390` 3.960%；按 CI 产物对齐基线并统一提交（分支 `ci/visual-regression-check` commit `61badf5`）后，第二次运行 `51927795210` 的 Screenshot regression job 成功，严格 0.5% 跨平台基线比对通过；390px 三态均无横向溢出 |

补充说明：
- 本轮修改：`app.py`、`mathcoach/ui/knowledge_browser.py`、`mathcoach/ai_practice/grading.py`、`tests/test_import_laziness.py`（扩充未跟踪的延迟导入回归集合，新增 `mathcoach.exam`、`mathcoach.ui.exam_page`）、`tests/test_visual_regression.py`（浏览器回退、状态隔离与 390px 截图用例）、`requirements-visual.txt`（注释说明回退策略）、`README.md`、`CHANGELOG.md`、`docs/ui-polish.md`、`docs/optimization-plan.md` 与 6 张视觉基线；新增 `mathcoach/exam/`、`mathcoach/ui/exam_page.py`、`mathcoach/ui/navigation.py`、`mathcoach/ui/recent_usage.py`、`tests/test_sidebar_navigation.py`、`tests/test_knowledge_stage_lazy.py`、`tests/test_mock_exam.py`、`tests/test_mock_exam_ui.py`；未修改 `.github/workflows/`、`domain/`、`safety/` 与判分/调度核心；运行时未新增依赖，`playwright==1.61.0` 已按授权安装到本地 `.venv`（仍仅列在视觉依赖 `requirements-visual.txt`）。
- 已知限制：视觉基线已按 CI（Ubuntu + Google Chrome + Streamlit 1.59.0）产物对齐并在 CI 严格 0.5% 阈值下通过；本地 Windows/Chromium 与 Linux 字体渲染存在差异（实测最大 `exam_config_390` 约 5.05%），因此非严格本地冒烟阈值为 6%，本地刷新基线可能产生 Windows 专用截图，应在 CI 或相同 Chrome/Streamlit 环境生成；390px 验证覆盖首屏、侧栏分组与模拟考试配置三态，未覆盖真机 WebView；侧栏分组展开/收起与学段展开均采用 `on_change="rerun"` 整页重跑，本机中位约 139–142 ms，满足 200 ms 要求，未进一步改为 `st.fragment` 局部重跑。
- 全量回归：`MATHCOACH_CONTENT_STRICT=1 python -m pytest -q`：**1201 passed, 6 skipped in 391.35s**（上一轮 1199 passed, 7 skipped；安装 Playwright 后视觉回归模块由跳过转为 2 项通过）；基线切换为 CI 截图并将本地非严格阈值调整为 6% 后，本地视觉回归 + workflow 静态检查 **6 passed**；相关既有 UI 回归定向（App 冒烟/端到端、先学后做与 AI 双模式、知识点树/学习卡/搜索筛选、交互改造、会话恢复、按年级、周报延迟）80 passed；新增功能定向 36 passed（含导入延迟 18 项）；CI `Visual regression` run `51927795210`（commit `61badf5`）Screenshot regression 成功；`ruff check .` All checks passed；`compileall` 通过；新增行与新增文件禁用措辞/待办标记扫描 0 命中。

## 13. 全面优化批次实施记录（2026-12-26）

| 任务 | 状态 | 实施内容 | 验证结果 |
|---|---|---|---|
| 功能与边界修复 | 已完成 | 修复挑战应用题三角函数模板负余弦矛盾（`templates.py`）与答案遮蔽误伤步骤编号（`hint.py`）；知识点浏览“开始练习此知识点”新增 `on_start_practice` 回调并在 `app.py::_start_practice_from_knowledge` 统一重建引擎、同步卡片选择器/模式/页签与查询参数；`ui/settings.py` 抽出 `_clear_session_data_state` 覆盖清除数据与恢复备份后的 15 个数据键与 8 类前缀键并清理 6 个设置缓存键；`optimization/guard.py` 自库清单加入 `study`（主库 + 7 个旁路库，同步 `models.py` 范围文案）；`optimization/settings.py` 容错损坏 `interval_minutes`；`backup/archive.py` 增加 256 KB 清单上限；`serve_mobile.py` 私钥原子写入与 0700/0600 权限收紧；`app.py` 空检查点/空题集/未知学段/失效卡片选择值防护；`content/validator.py` 先修 DFS 记忆化；清理 `optimization/preview.py` 死代码与 `requirements.txt` 过期注释 | 新增 `tests/test_quality_audit_fixes.py` 16 项通过；内容校验定向 18 passed；UI/契约/性能定向 115 passed；优化/召回定向 42 passed、1 skipped；`ruff check .` All checks passed；`compileall` 通过 |
| 定向性能优化 | 已完成 | `paper.py` 难度索引 `lru_cache`；`Repository` 双后端新增 `mastery_map()`/`list_receipts_for_card()` 并接入 `planner`/`analytics`/`report`/`app.py`/`session/engine.py`，兼容助手对旧仓储回退；`optimization/audit.py` 尾部块读取 `_tail_meta`/`recent`；`worksheet/builder.py` 错题题目索引；`recall/similar.py` 查询特征预计算；`app.py` 仪表盘 `_collect_gaps` 复用 `RepositorySnapshot` | 本机探针（中位数）：题库索引缓存 0.0001 ms（首次约 170 ms）；122 卡掌握度 0.371→0.054 ms（6.8×）；1 万收据单卡 43.268→0.889 ms（48.7×）；2.03 MB 审计 `recent(20)` 15.267→1.159 ms；300 错题×366 题 2.488→0.337 ms（7.4×）；相似题特征调用 731→366；18 层菱形先修图 333.46→0.0136 ms |
| 体验与配置 | 已完成 | 开始练习直达目标卡片与模式、清除/恢复后无旧状态残留、空数据边界不再异常；`.streamlit/config.toml` 与 `mathcoach/launcher.py` 关闭 `browser.gatherUsageStats`；POSIX 私钥/证书目录权限收紧；新增 [全面优化更新说明](optimization-update-report-2026-12-26.md) 并同步 CHANGELOG 与本节 | 全量 `MATHCOACH_CONTENT_STRICT=1 python -m pytest -q`：**1225 passed, 8 skipped in 419.24s**；`ruff check .` All checks passed；`compileall` 通过；新增行与新增文件禁用措辞/待办标记扫描 0 命中 |

补充说明：
- 未修改 `domain/`、`safety/` 安全层、调度/判分核心行为、既有测试文件与 `.github/workflows/`；未新增运行依赖；界面可见文案仅优化器“6 个旁路库 → 7 个旁路库”随行为同步并已披露。
- 本轮改动尚未提交/推送（等待明确授权）；待排期与需授权项（LLM 统一时间预算、备份恢复中途回滚、界面文案调整、OPT-10 拆分等）见 [全面优化更新说明](optimization-update-report-2026-12-26.md) 第 7 节。
- 环境限制：本机为 Windows 11 / Python 3.14.7；POSIX 权限通过 mock 断言，未在真实 Linux/macOS 与移动真机执行；跨平台 CI 与严格视觉基线待推送后验证。

## 14. 系统优化第二轮实施记录（2026-12-27）

| 任务 | 状态 | 实施内容 | 验证结果 |
|---|---|---|---|
| 统一 LLM 时间预算与在途上限 | 已完成 | 新增 `mathcoach/llm_budget.py`（`DEFAULT_LLM_BUDGET_S=1.5`、`MAX_INFLIGHT_CALLS=8`、`call_complete_with_budget`、`inflight_call_count`）；`ai_practice/llm.py` 改为重导出保持既有导入；`tutor/dialog/wording.py`、`report/narrative.py`、`analytics/narrative.py` 全部改用统一预算调用并保留 `llm_unavailable`/模板回退语义；`analytics/narrative.py::OpenAIChatClient` 底层超时 30 s/1 次重试收紧为 6 s/0 次重试 | 新增回归覆盖超时降级、异常记录、在途上限 `busy` 与三层叙事预算回退；慢客户端归因调用 2000.4 → 1514.8 ms；既有叙事/凭据/学习与 AI 练习定向通过 |
| 后台自检状态跟踪与通知轮询 | 已完成 | `security/self_check.py` 新增 `background_self_check_state()` 与 `idle/running/completed/skipped/failed` 状态；`maybe_start_background_self_check` 线程入口记录状态；`app.py::_maybe_notify_self_check_background` 运行中直接返回、完成后读取一次报告并通知、跳过/失败/空闲时标记已通知停止轮询 | 新增 AppTest 回归：运行中两次重跑 `load_last_report` 调用 0 次且未通知，完成后 1 次并通知，再次重跑仍为 1 次；跳过场景通知后读取 0 次；单次 `load_last_report` 约 6.8 ms |
| 仓储定向聚合与重复全表读取 | 已完成 | `Repository`/`InMemoryRepository`/`SQLiteRepository` 新增 `receipt_card_ids()` 与 `count_due_review_items(now)`，`repository.py` 新增 `receipt_card_ids_for`/`count_due_review_items_for` 旧仓储回退助手；`memory/report.py::build_weekly_report` 合并重复错题读取并改用到期计数；`memory/scheduler.py::build_review_pack` 支持传入已读取的到期项、合并错题读取并优先使用收据卡片集合；`memory/review_package.py` 复用到期项；`app.py::_render_review_package` 构建阶段改用 `RepositorySnapshot`；`ui/snapshot.py` 三集合改为首次访问懒加载 | 新增回归覆盖双后端与旧仓储回退一致、读取次数与懒加载；探针（3000 收据/1500 错题/600 到期/800 掌握历史）：周报 85.1–109.8 → 61.7 ms（单次读取 receipts 1、mistakes 2→1、review_items 1→0、count_due_review_items 1），复习包 77.9–79.7 → 30.7 ms（单次读取 5→3） |
| 备份恢复中途失败回滚 | 已完成 | `backup/service.py` 恢复前为现有数据库及 WAL/SHM/日志旁文件生成回滚快照；替换或移除失败时按逆序还原已改动/已移除数据库（含备份中不存在但当前存在的旁路库），错误消息追加“已自动回滚到恢复前状态”或回滚未完成提示 | 新增回归模拟第二个替换失败：主库、旁路库与被移除的旁路库全部恢复为恢复前内容，抛出含“已自动回滚”的 `BackupError`；既有备份恢复 10 项与备份 UI 通过 |
| 界面文案与交互清理 | 已完成 | `app.py` AI 提示/学习行为统计降级提示、`ui/security_self_check.py` 自检失败提示、`ui/exam_page.py` 考试结果写入失败提示、`ui/settings.py` 恢复 OSError 回退提示改为固定可操作文案，不再拼接异常类名；`ui/onboarding.py` 移除重复“跳过引导”按钮；`ui/optimization.py` 移除禁用按钮下不可达的确认分支；`local_models/manager.py` 下载/调用未预期异常改为固定提示；`ui/theme.py` 增加 `:focus-visible` 键盘焦点描边 | 新增回归覆盖引导单按钮、自检失败文案脱敏、界面源码不含异常类名拼接、主题焦点样式；既有引导/设置/优化/模拟考试 UI 定向通过 |
| 本地模型并发与状态写入加固 | 已完成 | `local_models/manager.py::TaskRegistry.reserve` 原子登记同版本任务并拒绝重复；`local_models/storage.py::save_state` 使用 `tempfile.mkstemp` 唯一临时文件 + flush/fsync + `_replace_with_retry`（Windows 共享冲突退避重试） | 新增回归：6 线程并发 `reserve` 仅 1 成功、8 线程×5 次并发 `save_state` 无异常且仅留有效 `state.json`、未预期异常文案不含类名与内部细节；既有本地模型 15 项定向通过 |
| 文档体系补齐 | 已完成 | 新增 [用户操作手册](user-guide.md)、[系统运维文档](operations.md)、[接口开发文档](api-reference.md)，README 增加完整文档入口，新增 [系统优化报告（2026-12-27）](system-optimization-report-2026-12-27.md) 并同步 CHANGELOG 与本节 | 文档与当前代码、环境变量、CLI 参数逐项核对；全量回归结果见报告 |

补充说明：
- 未修改 `domain/` 判定逻辑、`safety/` 安全层、调度核心与 `.github/workflows/`；既有测试仅在授权后同步推荐展示契约（`tests/test_recommend_ui.py`、`tests/test_kc_ui.py`，见报告 7.4 节）；未新增运行依赖；界面可见文案变化为固定错误提示、移除重复引导按钮与仪表盘推荐显示卡片名称，已在本节与 CHANGELOG 披露。
- 本轮改动尚未提交/推送（等待明确授权）；仍待排期项见 [系统优化报告（2026-12-27）](system-optimization-report-2026-12-27.md) 第 7 节。
