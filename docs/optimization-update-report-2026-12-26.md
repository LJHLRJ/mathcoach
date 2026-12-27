# MathCoach 全面优化更新说明（2026-12-26）

- 基线：分支 `feat/security-self-check`，提交 `ebf17c0`
- 运行环境：Windows 11，Python 3.14.7（`.venv`），Streamlit 1.67.0，pytest 9.2.0，ruff 0.17.8
- 变更范围：25 个源码/配置文件修改（`+426 / -94` 行），新增 `tests/test_quality_audit_fixes.py`（788 行、16 项回归），并同步 `CHANGELOG.md`、`docs/optimization-plan.md` 与新增本报告
- 提交状态：本轮改动尚未提交（等待明确授权），未修改既有测试、`.github/workflows/`、`domain/` 判定逻辑、安全层与调度核心

## 1. 结论摘要

1. **功能与边界**：修复 9 类可复现缺陷，包括 AI 出题挑战应用题三角函数题干与答案矛盾、AI 提示遮蔽误伤步骤编号、知识点浏览“开始练习此知识点”未同步卡片选择器/模式/引擎装配、清除数据与恢复备份后会话清理不完整、优化器自库维护遗漏学习库、损坏 `service.json` 崩溃、备份清单无大小上限、移动 HTTPS 私钥权限未收紧，以及多处空数据/未知枚举/失效选择值崩溃。
2. **性能**：落地 7 项确定性优化（难度索引缓存、掌握度批量查询、收据按卡索引查询、审计日志尾部读取、练习单题目索引、相似题查询特征复用、先修图记忆化）并复用仪表盘快照；本机探针显示热点路径提升 6.8×–48.7×，先修校验在 18 层菱形图上由 333 ms 降至 0.014 ms。
3. **体验与配置**：开始练习直达目标卡片与正确模式、清除/恢复后无旧状态残留、空数据边界不再出现“第 1/0 题”或异常；关闭 Streamlit 使用统计；POSIX 下私钥/证书目录权限收紧。
4. **验证**：`ruff check .` 0 错误、`compileall` 通过、新增 16 项回归通过、定向 UI/契约/性能测试 115 项通过、优化/召回/校验定向通过；全量 `MATHCOACH_CONTENT_STRICT=1 pytest -q`：`1225 passed, 8 skipped in 419.24s`；新增代码行禁用措辞/待办标记扫描 0 命中。
5. **未改动边界**：未修改 `domain/` 判定逻辑、`safety/` 安全层、调度算法核心、既有测试与工作流；未新增运行依赖；界面既有文案仅按行为驱动同步优化器“6 个旁路库 → 7 个旁路库”。

## 2. 代码层与功能层改动

### 2.1 正确性与边界修复

| 编号 | 原问题 | 修复内容 | 文件 |
|---|---|---|---|
| FIX-01 | 三角函数模板在“挑战 + 应用题”下生成第二象限负余弦答案，但题干限定直角三角形锐角，题干与答案矛盾 | 仅非应用题挑战难度取负余弦/第二象限；应用题恒取正余弦/第一象限，并补注释说明 | `mathcoach/ai_practice/templates.py` |
| FIX-02 | `mask_answer` 将答案数字替换到“步骤 2”“第 3 步”等步骤编号中，导致提示文本被破坏、`answer_leaked` 误报 | 增加步骤编号区间识别，落在编号内的匹配保持原样，其余仍遮蔽；`answer_leaked` 复用同一逻辑 | `mathcoach/ai_practice/hint.py` |
| FIX-03 | 知识点浏览点击“开始练习此知识点”直接构造 `SessionEngine`，未装配追问客户端/记录器/提示上限，未同步 `card_selector`/`app_mode`/查询参数，切到其他卡片后会被侧栏旧选择拉回 | `render_knowledge_browser` 新增可选 `on_start_practice` 回调；`app.py` 新增 `_start_practice_from_knowledge` 统一弃置步骤运行、清理相似题状态、重建引擎、同步卡片选择器/页签/模式并清理 `kp` 查询参数；两处调用点接入；独立挂载仍保留默认路径兼容 | `mathcoach/ui/knowledge_browser.py`、`app.py` |
| FIX-04 | 清除全部学习数据与恢复备份后只清理少量会话键，每日挑战/挑战赛/复习/考试/周报叙事/步骤/测验归因等缓存残留；恢复后设置缓存（收藏、最近使用、布局密度等）仍为旧值 | 抽出 `_clear_session_data_state` 统一清理 15 个数据键与 8 类前缀键；恢复后额外清理 6 个设置缓存键，同时保留提示与控件键 | `mathcoach/ui/settings.py` |
| FIX-05 | 优化器“自库维护”清单遗漏 `study-signals.sqlite3`，备份/压缩/自愈不覆盖学习库 | 在 `managed_sqlite_paths()` 增加 `study` 存储（主库 + 7 个旁路库），同步更新 docstring 与 `ACTION_SPECS` 范围文案 | `mathcoach/optimization/guard.py`、`mathcoach/optimization/models.py` |
| FIX-06 | `service.json` 中 `interval_minutes` 为非法字符串时 `load_service_state` 抛 `ValueError`，阻断设置页与优化器读取 | 解析加 `try/except (TypeError, ValueError)` 回退为 0，其余字段行为不变 | `mathcoach/optimization/settings.py` |
| FIX-07 | 备份归档解析对 `manifest.json` 无大小限制，恶意/损坏归档可触发超大 JSON 解压与解析 | 增加 256 KB 上限（先校验 ZIP 头声明大小，再以 `MAX+1` 有界读取兜底），超限抛 `BackupError("备份清单过大")` | `mathcoach/backup/archive.py` |
| FIX-08 | 移动端 HTTPS 生成私钥时直接 `write_bytes`，POSIX 下默认权限可能过宽；证书目录权限未收紧 | 新增 `_ensure_cert_dir`（0700）与 `_restrict_file_mode`（0600），私钥改为同目录临时文件 + 权限收紧 + `os.replace` 原子写入，加载已有证书后再次收紧权限；Windows 保持跳过 | `scripts/serve_mobile.py` |
| FIX-09 | 空检查点路径取 `len-1` 得到 -1 崩溃；空题集倒计时显示“第 1/0 题”；未知学段直接索引 `STAGE_LABELS` 触发 `KeyError`；题库更新后旧 `card_selector` 值越界 | 空检查点直接返回；空题集不渲染倒计时；学段标签统一 `.get(..., stage.value)` 回退；渲染下拉框前丢弃不在当前卡列表的旧选择值 | `app.py` |
| FIX-10 | 先修关系 DFS 无访问记忆，菱形先修图会指数级重复遍历 | 增加 `checked` 集合，已完整遍历的节点不再重复访问；环检测与报错文案不变 | `mathcoach/content/validator.py` |
| FIX-11 | 优化预览存在未使用的 `settings` 参数、无效 `current_utc(now)` 调用与过期导入 | 移除无操作调用与未用导入，`_db_estimate()` 改为无参；保留 `build_previews(..., now=None)` 签名兼容调用方 | `mathcoach/optimization/preview.py` |
| FIX-12 | `requirements.txt` 中 openai 注释称“import 仍需要 openai 已安装”，与当前延迟导入实现不符 | 更新注释为“在线模型依赖；延迟导入，仅配置 API Key 时加载，离线模式不导入” | `requirements.txt` |

### 2.2 代码质量与可维护性

- **仓储定向接口**：`Repository` 协议、`InMemoryRepository`、`SQLiteRepository` 新增 `list_receipts_for_card(card_id, limit)` 与 `mastery_map()`；补齐内存实现 `list_due_mistakes(now)` 与 SQLite 语义对齐；新增兼容助手 `list_receipts_for_card_for`、`mastery_map_for`，对未实现新接口的旧仓储/测试替身自动回退全量过滤与逐卡读取，保证行为等价。
- **调用点迁移**：`session/engine.py` 参考用时与收据写入改为按卡查询；`planner/selector.py`、`analytics/stats.py`、`report/builder.py`、`app.py` 掌握度读取改为一次批量查询；`app.py::_render_dashboard` 复用 `RepositorySnapshot` 读取错题供先修缺口使用，避免同轮二次全表读取。
- **注释与规范**：新增/修改函数均带中文 Google 风格 docstring（英文段标题），行内注释只解释“为什么”（如步骤编号保护、回调时机、块首半行处理）；新增代码行禁用措辞与 TODO/FIXME 扫描 0 命中。
- **测试文件**：新增 `tests/test_quality_audit_fixes.py` 16 项，覆盖上述修复、双后端等价、兼容回退、AppTest 会话状态同步与性能回归断言；未修改任何既有测试文件。

## 3. 性能层优化与量化效果

探针环境：Windows 11 / Python 3.14.7 / 同一 `.venv`，每项取多次运行中位数；探针脚本位于本机临时目录，不纳入仓库与 CI 硬阈值。

| 优化点 | 位置 | 实现手段 | 本机探针结果 |
|---|---|---|---|
| 题库难度索引缓存 | `mathcoach/ai_practice/paper.py` | `_exercise_difficulties` 增加 `@lru_cache(maxsize=1)`，避免每次 `generate_paper` 重复解析年级索引 | `load_grade_index` 174.29 ms；首次调用 169.85 ms，缓存命中 0.0001 ms（每次组卷后续调用不再重复约 170 ms） |
| 掌握度批量读取 | `memory/repository.py`、`memory/sqlite_repo.py`、`planner/selector.py`、`analytics/stats.py`、`report/builder.py`、`app.py` | 新增 `mastery_map()` 一次查询全部掌握度，替换 122 次逐卡 `get_mastery` | 122 卡 N+1 读取 0.371 ms → 批量 0.054 ms（约 6.8×；SQL 查询 122 → 1） |
| 收据按卡索引查询 | `session/engine.py`、`memory/sqlite_repo.py` | 作答/收据参考用时改用 `list_receipts_for_card`（走既有 `idx_receipts_card_id`），不再全表读收据 | 1 万收据单卡过滤：全量 43.268 ms → 索引 0.889 ms（约 48.7×） |
| 审计日志尾部读取 | `mathcoach/optimization/audit.py` | `_tail_meta` 与 `recent(limit)` 按 64 KB 块从文件尾部读取并按需倍增；处理块首半行、损坏行与超长单行回退 | 2.03 MB 日志：`_tail_meta` 0.972 ms（全量 2.722 ms）；`recent(20)` 1.159 ms（全量 15.267 ms，约 13×） |
| 练习单题目索引 | `mathcoach/worksheet/builder.py` | 错题/待复习来源构建一次题目 ID 索引，替换逐条线性扫描 | 300 错题 × 366 题：线性扫描 2.488 ms → 索引构建 0.337 ms（约 7.4×） |
| 相似题查询特征复用 | `mathcoach/recall/similar.py` | 预计算查询题的 KC、题目结构与题干特征（`_QueryContext`），候选逐题只提取自身特征 | 366 题内容：特征提取调用 731 → 366（约 −50%），召回耗时 2.38 ms，结果与既有测试一致 |
| 先修图记忆化 | `mathcoach/content/validator.py` | DFS 增加 `checked` 集合跳过已完整遍历节点 | 18 层菱形图：旧逻辑 333.46 ms → 记忆化 0.0136 ms（约 2.4 万×；层数越高差距越大） |
| 仪表盘错题复用 | `app.py` | `_collect_gaps` 改用同轮 `RepositorySnapshot`，避免与 `build_dashboard` 重复全表读取错题 | 单次仪表盘渲染少一次 `list_mistakes(limit=None)` 全量读取 |

补充：

- 核心操作响应仍满足既有延迟预算测试：`tests/test_ui_latency.py`、`tests/test_data_performance.py`、`tests/test_app_smoke_theme.py` 等在本轮定向批次中全部通过（共 115 项）。
- 未新增线程、进程、常驻缓存或第三方依赖；新增缓存仅为 `lru_cache(maxsize=1)` 与单次调用内局部索引/上下文对象，随调用结束释放。
- `.streamlit/config.toml` 与 `mathcoach/launcher.py` 关闭 `browser.gatherUsageStats`，避免启动与使用期间向外部发送 Streamlit 使用统计。

## 4. 体验层优化

- **操作反馈**：从知识点浏览点击“开始练习此知识点”后，立即进入目标卡片对应模式并清空 `kp` 查询参数，不再被侧栏旧卡片选择覆盖；同时补齐追问客户端、对话记录器、表示记录器与提示上限，使练习入口与主流程行为一致。
- **状态一致性**：清除学习数据与恢复备份后同步清理各模式状态、步骤运行、测验错题/归因缓存与草稿键，避免界面继续展示已删除数据或在下次刷新写回；恢复后收藏/最近使用/布局密度等设置缓存重新从恢复后的库读取。
- **边界体验**：空检查点、空题集、未知学段、失效卡片选择值均安全降级，不再抛出异常或展示“第 1/0 题”等异常文案。
- **隐私与移动端**：默认关闭 Streamlit 使用统计；移动 HTTPS 私钥/证书目录在 POSIX 下分别收紧为 0600/0700，私钥原子替换，避免半写文件与宽权限窗口。
- **兼容性**：新增代码保持 Python 3.11 语法兼容，不依赖平台特性；POSIX 权限路径通过 mock 单测验证，Windows 本机全量测试通过。真实 macOS/iOS/Android 设备、跨平台浏览器视觉基线未在本机验证（见第 6 节）。

## 5. 测试与验证

| 验证项 | 命令 | 结果 |
|---|---|---|
| 静态检查 | `.venv\Scripts\python.exe -m ruff check .` | `All checks passed!`（exit 0） |
| 字节码编译 | `.venv\Scripts\python.exe -m compileall -q app.py mathcoach scripts tests/test_quality_audit_fixes.py` | exit 0 |
| 空白/冲突检查 | `git diff --check` | 无空白错误（仅 CRLF 提示） |
| 新增回归 | `.venv\Scripts\python.exe -m pytest -q tests/test_quality_audit_fixes.py` | **16 passed** |
| UI/契约/性能定向 | `.venv\Scripts\python.exe -m pytest -q tests/test_ui_latency.py tests/test_app_smoke.py tests/test_sidebar_navigation.py tests/test_kc_visuals_ui.py tests/test_grade_difficulty_routing.py tests/test_mobile_background.py tests/test_packaging.py tests/test_import_laziness.py tests/test_visual_workflow.py tests/test_docs.py tests/test_data_performance.py tests/test_ui_snapshot.py tests/test_quality_audit_fixes.py` | **115 passed** |
| 优化/召回定向 | `.venv\Scripts\python.exe -m pytest -q tests/test_optimization_core.py tests/test_optimization_actions.py tests/test_optimization_service.py tests/test_optimization_ui.py tests/test_recall_similar.py` | **42 passed, 1 skipped** |
| 内容校验定向 | `.venv\Scripts\python.exe -m pytest -q tests/test_prerequisites_validation.py tests/test_content_validator.py` | **18 passed** |
| 视觉回归 | `.venv\Scripts\python.exe -m pytest -q tests/test_visual_regression.py` | `2 passed（Windows 本地 Chrome/Chromium，6% 阈值；CI 严格 0.5% 跨平台基线待推送后验证）` |
| 全量回归 | `$env:MATHCOACH_CONTENT_STRICT="1"; .venv\Scripts\python.exe -m pytest -q` | `1225 passed, 8 skipped in 419.24s` |
| 新增行扫描 | 临时脚本扫描 `git diff` 新增代码行与新增测试文件中的禁用措辞/TODO/FIXME | 0 命中 |

新增测试覆盖（`tests/test_quality_audit_fixes.py`）：

1. 三角函数挑战应用题恒为正余弦、挑战非应用题保持负余弦；
2. 答案遮蔽保留“步骤 2 / 第 3 步”编号且仍识别真实泄漏；
3. 自库维护清单包含 `study` 且总数为 8；
4. 损坏 `service.json` 间隔字段回退为 0；
5. 双后端定向查询与旧全量过滤等价、兼容回退调用次数、SQLite 查询次数；
6. 知识点浏览开始练习同步引擎/卡片选择器/模式/查询参数；
7. 清除学习数据清理旧会话与模式缓存键；
8. 恢复备份后清理学习状态与设置缓存并保留提示键；
9. 题库难度索引缓存只解析一次；
10. 练习单错题/待复习来源不再线性扫描题库并保留快照回退；
11. 相似题召回查询特征只提取一次；
12. 审计尾部读取与全量一致，覆盖损坏行、截断行与超长单行；
13. 备份清单超限被拒绝；
14. 移动私钥原子写入与 0600/0700 权限收紧（mock POSIX）；
15. 配置与启动器关闭 Streamlit 使用统计；
16. 多层菱形先修图线性耗时校验。

## 6. 未验证项与环境限制

- 未提交/未推送，因此未触发 GitHub Actions 的 Ubuntu/macOS/Windows CI 矩阵；跨平台结果待推送后由 CI 验证。
- 本机为 Windows 11 + Python 3.14.7；POSIX 文件权限（0600/0700）仅通过 mock `os.chmod` 断言验证，未在真实 Linux/macOS 文件系统执行。
- 未进行 Android/iOS 真机 WebView、macOS 桌面打包或桌面安装包构建验证。
- 视觉回归若本机通过，仅代表 Windows 本地 Chrome/Chromium 与 6% 阈值；CI 严格 0.5% 跨平台基线比对需在 CI 执行（本轮未改视觉基线）。
- 性能探针为单机中位数，仅用于验证优化方向与量级，未设为 CI 硬阈值。

## 7. 待排期 / 需授权项（本轮仅报告，未修改）

以下问题在审计中确认存在，但涉及行为语义、界面文案、测试同步或高风险回滚设计，按约束未擅自修改：

1. **LLM 调用时间预算不统一**：`tutor/dialog/wording.py`、`report/narrative.py`、`analytics/narrative.py` 的在线调用缺少统一 1.5 s 预算，弱网下可能拉长响应；需确认超时与降级文案语义。
2. **LLM 超时线程泄漏风险**：`ai_practice/llm.py` 超时封装可能遗留后台线程；需评估线程模型与资源上限。
3. **优化策略死分支**：`optimization/strategy.py` 的 `wal_checkpoint_threshold_mb` 分支当前不可达，既有测试 `tests/test_optimization_core.py` 固定了当前行为；修改需授权同步测试。
4. **恢复中途失败回滚**：`backup/service.py` 恢复过程若在替换多个库之间失败，缺少整体回滚；涉及数据安全，需要单独设计并评审。
5. **界面可见文案/行为调整（需确认后再改）**：仪表盘推荐展示原始 `card_id`；部分错误提示展示异常类名；部分操作按钮缺禁用态/二次确认；学习页 emoji 文案；onboarding 重复按钮；`_render_active_quiz` 超时文案与行为；`stage_labels` 重复映射。
6. **剩余重复全表读取**：`memory/report.py`、`memory/scheduler.py`、`memory/review_package.py` 仍有全量读取，可继续下推聚合或复用快照，但涉及较多调用面与契约扩展。
7. **后台自检提示轮询**：`app.py::_maybe_notify_self_check_background` 在后台自检完成前每次重跑都读取最近报告；可加退避或次数上限，但会改变提示时机。
8. **UI 优化页未用参数/不可达分支**：`mathcoach/ui/optimization.py` 保留 `consent` 参数兼容既有调用签名，`if not confirm_execute` 分支在按钮禁用下不可达。
9. **打包链 Python 3.13+ 警告**：`scripts/build_desktop.py` 的提示仍有效（PyInstaller/PyWebView 打包链未在 3.13+ 验证），未改动。
10. **既有优化计划未完成项**：`docs/optimization-plan.md` 中 OPT-02/04/05/06/07/08/09/10/13/14/15/19/20/21/22/24/25/26/27/28/29 与 NF-04..NF-10 仍待排期（其中 OPT-10 `app.py` 拆分、OPT-22 移动配对鉴权、OPT-06 结构化日志等需要独立迭代与授权）。

## 8. 变更文件清单与统计

```text
 .streamlit/config.toml             |  3 +    关闭 Streamlit 使用统计
 app.py                             | 36 + / 10 -   知识点开始练习回调、边界防护、批量掌握度、快照复用
 mathcoach/ai_practice/hint.py      | 14 + / 2 -    步骤编号保护
 mathcoach/ai_practice/paper.py     |  3 +    难度索引缓存
 mathcoach/ai_practice/templates.py |  3 + / 1 -     挑战应用题三角模板修复
 mathcoach/analytics/stats.py       |  3 + / 1 -     批量掌握度
 mathcoach/backup/archive.py        | 12 + / 3 -     清单大小上限
 mathcoach/content/validator.py     |  5 +    先修图记忆化
 mathcoach/launcher.py              |  7 + / 1 -     关闭使用统计参数
 mathcoach/memory/repository.py     | 72 +    定向查询接口、内存实现与兼容助手
 mathcoach/memory/sqlite_repo.py    | 21 +    定向查询 SQL
 mathcoach/optimization/audit.py    | 47 + / 4 -     尾部读取与 recent 优化
 mathcoach/optimization/guard.py    |  3 + / 1 -     自库清单加入 study
 mathcoach/optimization/models.py   |  1 + / 1 -     范围文案同步 7 个旁路库
 mathcoach/optimization/preview.py  |  2 + / 4 -     移除死代码/未用导入
 mathcoach/optimization/settings.py |  5 + / 1 -     service.json 容错
 mathcoach/planner/selector.py      |  3 + / 3 -     批量掌握度
 mathcoach/recall/similar.py        | 44 + / 11 -    查询特征预计算
 mathcoach/report/builder.py        |  4 + / 7 -     批量掌握度
 mathcoach/session/engine.py        |  7 + / 3 -     按卡收据查询
 mathcoach/ui/knowledge_browser.py  | 28 + / 8 -     开始练习回调
 mathcoach/ui/settings.py           | 47 + / 20 -    统一会话清理
 mathcoach/worksheet/builder.py     | 20 + / 3 -     题目索引
 requirements.txt                   |  1 + / 1 -     openai 注释同步
 scripts/serve_mobile.py            | 35 + / 9 -     私钥/证书目录权限收紧
 CHANGELOG.md                       | 10 +    本轮优化/修复/验证记录
 docs/optimization-plan.md          | 13 +    第 13 节实施记录
 tests/test_quality_audit_fixes.py  | 788 +（新增） 16 项回归
 docs/optimization-update-report-2026-12-26.md | 新增（本报告）
```

## 9. 复现验证命令

```powershell
cd d:\测试\mathcoach
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m compileall -q app.py mathcoach scripts tests/test_quality_audit_fixes.py
.\.venv\Scripts\python.exe -m pytest -q tests/test_quality_audit_fixes.py
$env:MATHCOACH_CONTENT_STRICT="1"; .\.venv\Scripts\python.exe -m pytest -q
```
