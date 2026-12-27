# MathCoach 系统性优化报告（2026-12-27）

- 基线：分支 `feat/security-self-check`，提交 `edfc1e7`（离线本地 AI 模型功能），工作区初始干净
- 运行环境：Windows 11，Python 3.14.7（`.venv`），Streamlit 1.67.0，pytest 9.2.0，ruff 0.17.8
- 变更规模：25 个已跟踪文件修改（`+453 / -210` 行统计口径含长行），新增 `mathcoach/llm_budget.py`、`tests/test_system_optimization_round2.py` 与 3 份文档
- 提交状态：本轮改动尚未提交（等待明确授权）；未修改 `.github/workflows/`、`domain/` 判定逻辑、`safety/` 安全层与调度核心行为；既有测试仅在授权后同步更新推荐展示契约（`tests/test_recommend_ui.py`、`tests/test_kc_ui.py`，见第 7.4 节）

## 1. 结论摘要

本轮按“功能缺陷 → 架构与重复代码 → 性能 → 界面体验 → 安全 → 兼容性 → 文档 → 全量回归”的顺序完成第二轮系统优化，共落地 **7 组修复/优化、16 项新增回归测试与 3 份文档**：

1. **功能与稳定性**：修复后台自检通知在后台跳过/异常后仍每轮重读设置库的问题；修复备份恢复中途失败只恢复一部分数据库的高风险缺口（新增自动回滚）；修复本地模型并发下载登记竞争与状态文件并发写入在 Windows 上的共享冲突。
2. **架构与复用**：抽出统一的 LLM 时间预算模块 `mathcoach/llm_budget.py`，追问、报告叙事、归因叙事与 AI 出题共用同一套超时/并发控制；仓储新增两个定向聚合接口并提供旧仓储回退助手；周报、复习包与页面快照复用同一批读取结果。
3. **性能**：在 3000 收据 / 1500 错题 / 600 到期复习项 / 800 掌握历史的本机探针下，空载复跑周报聚合中位数由 **85.1 ms 降至 38.4 ms（约 2.2×）**，智能复习包由 **77.9 ms 降至 20.3 ms（约 3.8×）**（与测试并行的有负载轮次分别为 61.7 ms、30.7 ms）；慢 LLM 归因调用由 **2000.4 ms 降至约 1505 ms** 的预算上限。
4. **体验与无障碍**：移除新手引导的重复等价按钮；清理优化器禁用按钮下不可达的确认分支；多处界面错误不再暴露异常类名；主题新增键盘 `:focus-visible` 焦点描边（不改变既有截图基线）。
5. **安全**：备份恢复失败自动回滚；本地模型状态写入唯一临时文件 + fsync + 冲突重试；同版本下载任务原子去重；可选 LLM 在途线程上限防止超时线程累积；错误文案不泄露异常类名与内部细节。
6. **兼容性**：新增代码保持 Python 3.11 语法与跨平台路径处理；回滚、权限与并发逻辑不依赖 POSIX 专有行为；未新增运行依赖。
7. **文档**：新增[用户操作手册](user-guide.md)、[系统运维文档](operations.md)、[接口开发文档](api-reference.md)，README 增加文档入口，CHANGELOG 与优化计划同步。
8. **验证**：`ruff check .` 0 错误、`compileall` 通过、`git diff --check` 无空白错误、新增 Python 行禁用措辞/TODO 扫描 0 命中；新增 16 项回归全部通过；全量 `MATHCOACH_CONTENT_STRICT=1 python -m pytest -q` 结果见第 6 节。

## 2. 审计方法

1. 先读取 CHANGELOG、上一轮优化报告（`docs/optimization-update-report-2026-12-26.md`）、优化计划第 13 节遗留项与 `git log`，确认上一轮已完成内容，避免重复修改。
2. 按模块盘点 `app.py`（3981 行）、`memory/`、`backup/`、`security/`、`local_models/`、`ui/`、叙事层与 LLM 调用链，结合既有测试断言确定“可安全修改”边界（例如仪表盘推荐行最初被既有测试固定为原始卡片 ID，本轮先不改，随后按授权完成卡片名展示与测试契约同步，见第 7.4 节）。
3. 对热点路径用临时目录 SQLite 探针量化前后耗时与仓储读取次数（探针脚本位于系统临时目录，不纳入仓库）。
4. 所有修复先写/同步回归断言，再运行定向测试与全量测试；除授权后的推荐展示测试契约同步外，不修改任何既有测试文件。

## 3. 功能缺陷与交互修复

| 编号 | 问题 | 修复 | 涉及文件 |
|---|---|---|---|
| FIX-R2-01 | 后台自检线程启动后，界面在每次 Streamlit 重跑都调用 `load_last_report()` 打开设置库；若后台线程因开关关闭/未到期跳过或异常结束而未写报告，轮询永不停止（单次读取约 6.8 ms） | `self_check` 新增线程状态 `idle/running/completed/skipped/failed` 与 `background_self_check_state()`；`app.py` 通知逻辑在 `running` 时直接返回，`completed` 后只读一次报告并通知，`skipped/failed/idle` 直接标记已通知停止轮询 | `mathcoach/security/self_check.py`、`app.py` |
| FIX-R2-02 | 备份恢复按存储逐个替换，若中途某个库失败（如 Windows 文件占用），前面的库已替换、后面的库未处理，数据不一致且无回滚 | 恢复前为每个现有数据库（含 `-wal/-shm/-journal` 旁文件）复制回滚快照；任一存储准备/替换/移除失败时，按逆序还原所有已修改存储并恢复被移除文件；回滚本身失败时明确提示使用恢复前备份 | `mathcoach/backup/service.py` |
| FIX-R2-03 | 本地模型同一版本的并发下载在“检查活动任务 → 登记任务”之间存在竞态，可能启动两个下载并竞争同一暂存/最终目录 | `TaskRegistry.reserve()` 在同一把锁内检查同版本活动任务并原子登记；`start_download` 改用 `reserve` | `mathcoach/local_models/manager.py` |
| FIX-R2-04 | `save_state` 临时文件名只含 PID，同进程并发写会共用临时文件；Windows 上并发 `os.replace` 同一目标可能共享冲突 | 改用 `tempfile.mkstemp` 生成唯一临时文件，写入后 `flush + fsync`，替换走 `_replace_with_retry`（仅对 `PermissionError` 退避重试 5 次），`finally` 清理临时文件 | `mathcoach/local_models/storage.py` |
| FIX-R2-05 | 新手引导同时提供“知道了”和“跳过引导”两个按钮，二者行为完全相同（都只调用 `dismiss_onboarding`） | 合并为单个“知道了”按钮（保留 `onboarding_dismiss` key 与持久化逻辑） | `mathcoach/ui/onboarding.py` |
| FIX-R2-06 | 优化器“执行已授权优化 / 安装后台服务 / 移除后台服务”按钮已用 `disabled=not confirm` 禁用，点击分支内仍保留 `if not confirm: st.warning(...)` 不可达代码 | 移除 3 处不可达分支，保留禁用态与勾选确认语义 | `mathcoach/ui/optimization.py` |
| FIX-R2-07 | 多处界面错误直接拼接 `type(exc).__name__`，向学习者暴露内部异常类型；考试结果写入失败还会把异常类名写入 `ExamState.save_error` 并显示 | AI 提示、学习行为统计、安全自检、考试写入、备份恢复 OSError 回退均改为固定可操作中文提示；`save_error` 改为非空标记 `failed`，考试报告固定展示“考试结果写入失败，报告仍可查看。”；本地模型下载/调用未预期异常同样改为固定提示（`ModelDownloadError`/`ModelBackendError` 等业务异常仍保留可读消息） | `app.py`、`mathcoach/ui/security_self_check.py`、`mathcoach/ui/exam_page.py`、`mathcoach/exam/mock.py`、`mathcoach/ui/settings.py`、`mathcoach/local_models/manager.py` |

说明：`ui/settings.py::sanitized_connection_error` 仍保留异常类名（如 `AuthenticationError`），因为它是“测试连接”诊断摘要且会脱敏 API Key，属于有意保留的排障信息；该项在第 7 节列为可进一步统一的候选。

## 4. 架构、复用与性能

### 4.1 统一 LLM 时间预算（架构 + 性能 + 稳定性）

- 新增 [llm_budget.py](file:///d:/测试/mathcoach/mathcoach/llm_budget.py)：`LLMResult`、`call_complete_with_budget`、`DEFAULT_LLM_BUDGET_S=1.5`、`MAX_INFLIGHT_CALLS=8`、`inflight_call_count()`。
- [ai_practice/llm.py](file:///d:/测试/mathcoach/mathcoach/ai_practice/llm.py) 改为从统一模块重导出 `LLMResult`/`call_complete_with_budget`/`DEFAULT_LLM_BUDGET_S`，既有 `mathcoach.ai_practice` 导出与测试导入保持不变。
- [tutor/dialog/wording.py](file:///d:/测试/mathcoach/mathcoach/tutor/dialog/wording.py)、[report/narrative.py](file:///d:/测试/mathcoach/mathcoach/report/narrative.py)、[analytics/narrative.py](file:///d:/测试/mathcoach/mathcoach/analytics/narrative.py) 的直接 `client.complete` 调用全部改为预算调用；超时/空响应/异常统一映射为 `llm_unavailable` 或模板回退，校验逻辑与错误原因字符串不变。
- [analytics/narrative.py](file:///d:/测试/mathcoach/mathcoach/analytics/narrative.py) 的 OpenAI 客户端超时由 `30.0s + max_retries=1` 收紧为 `6.0s + max_retries=0`：界面在 1.5 秒降级，遗留线程最多约 6 秒自行退出，且不再触发无意义重试。

### 4.2 仓储定向聚合与读取合并

- `Repository` 协议、`InMemoryRepository`、`SQLiteRepository` 新增：
  - `receipt_card_ids() -> set[str]`：SQLite 走 `SELECT DISTINCT card_id FROM receipts`（探针中 3000 行约 0.1 ms，而解析全部收据对象约 17.5 ms）。
  - `count_due_review_items(now) -> int`：只读取未完成复习项的到期时间列并在 Python 侧按时间比较，避免构造完整 `ReviewItem/MistakeEntry` 对象。
- [repository.py](file:///d:/测试/mathcoach/mathcoach/memory/repository.py) 新增 `receipt_card_ids_for()` 与 `count_due_review_items_for()` 兼容助手：旧仓储/测试替身未实现新接口时自动回退全量读取，行为等价。
- [memory/report.py](file:///d:/测试/mathcoach/mathcoach/memory/report.py)：`build_weekly_report` 原来调用 `list_mistakes(limit=None)` 两次（本周过滤 + 错因趋势），改为一次读取复用；`due_today` 改用 `count_due_review_items_for`。
- [memory/scheduler.py](file:///d:/测试/mathcoach/mathcoach/memory/scheduler.py)：`build_review_pack` 新增仅限关键字参数 `review_items`，可复用上层已读取的到期项；错题只读取一次并同时用于变式与已见卡片集合；收据卡片集合优先走 `receipt_card_ids()`。
- [memory/review_package.py](file:///d:/测试/mathcoach/mathcoach/memory/review_package.py)：把已读取的 `items` 透传给 `build_review_pack`，消除第二次 `list_review_items()`。
- [ui/snapshot.py](file:///d:/测试/mathcoach/mathcoach/ui/snapshot.py)：`RepositorySnapshot` 的收据/错题/复习项三个全量集合由构造时预读改为首次访问懒加载，读取仍保证每轮每集合最多一次（既有 `test_ui_snapshot.py` 契约保持通过）。
- [app.py](file:///d:/测试/mathcoach/app.py) 的智能复习包构建阶段改用 `RepositorySnapshot`：`_collect_gaps`、`build_repair_plan`、`build_review_package` 共享同一轮错题/复习项快照；写操作仍使用原始仓储实例，不经过快照。

### 4.3 性能探针（本机、临时库、中位数）

数据规模：3000 条收据、1500 条错题（600 条在复习队列且到期）、800 条掌握历史；探针脚本位于 `%TEMP%\\mc_round2_probe.py`，不纳入仓库。

| 路径 | 优化前 | 优化后（空载复跑） | 读取次数变化（单次构建） |
|---|---:|---:|---|
| `build_weekly_report` | 85.149 ms（首次干净探针；另有负载轮 109.764 ms） | **38.362 ms**（样本 36.7–40.3 ms；与测试并行的有负载轮为 61.676 ms） | receipts 1、mistakes **2→1**、review_items **1→0**（改为 `count_due_review_items` 1 次）、mastery_history 1 |
| `build_review_package` | 77.933 ms（首次干净探针；另有负载轮 79.738 ms） | **20.320 ms**（样本 19.8–20.6 ms；有负载轮为 30.668 ms） | review_items **2→1**、mistakes **2→1**、receipts **1→0**（改为 `receipt_card_ids` 1 次） |
| 慢客户端归因叙事 | 2000.4 ms（无统一预算，直接等待客户端） | **1504.8 ms**（1.5 s 预算 + 模板回退） | 调用线程在预算外继续运行但不阻塞界面 |
| `load_last_report` | 6.838 ms（20 次中位数） | 4.467 ms（空载 20 次中位数）；调用次数优化：等待期间 **每轮 1 次 → 0 次**，完成后仅 1 次 | 由状态门控，不再轮询 |

补充：优化未引入新的常驻缓存或第三方依赖；懒加载快照与定向查询只减少重复对象构造与全表行解析，不改变任何统计口径（新增回归对内存/SQLite/旧仓储三端结果做了一致性断言）。

## 5. 界面、无障碍、兼容性与安全

### 5.1 界面与无障碍

- [ui/theme.py](file:///d:/测试/mathcoach/mathcoach/ui/theme.py) 增加统一键盘焦点样式：`button/a/input/textarea/select/[role=button]/summary` 的 `:focus-visible` 使用 2px `#4f8bf9` 描边与 2px 偏移；仅在键盘聚焦时出现，不改变鼠标点击后的截图基线。
- 保留既有 `@media (prefers-reduced-motion: reduce)` 与 768px 移动端堆叠规则；本轮未改动 390px 基线覆盖的首屏/侧栏/考试配置视觉结构。
- 移除重复引导按钮与不可达分支后，设置/引导页交互元素更少且状态语义不变。

### 5.2 兼容性

- 新增代码仅使用 Python 3.11 可用语法与标准库（`tempfile`、`threading`、`time`、`sqlite3` 既有接口）；未使用 3.12+ 专有 API。
- 路径处理沿用 `pathlib.Path` 与 `is_relative_to`，回滚快照、`os.replace` 与重试逻辑在 Windows/POSIX 均可运行；POSIX 专属权限逻辑未改动。
- 未修改 `.github/workflows/`、依赖清单与打包配置；新增模块 `mathcoach/llm_budget.py` 位于 `mathcoach*` 包内，setuptools 自动包含。
- 未进行真实 macOS/Linux 桌面、Android/iOS 真机 WebView 与跨浏览器视觉复测（见第 7 节）。

### 5.3 安全加固

- **数据完整性**：备份恢复具备中途失败自动回滚，避免半恢复状态。
- **并发与文件安全**：模型状态文件唯一临时名 + fsync + 原子替换 + 冲突重试；下载任务同版本原子去重；模型目录越界校验、文件名校验与 SHA-256 校验保持不变。
- **资源上限**：可选 LLM 调用统一 1.5 秒预算与 8 个在途线程上限，超时返回降级，弱网/异常外部服务不再无限占用界面时间与线程。
- **信息最小化**：界面错误提示不再回显异常类名与内部细节；既有 API Key 脱敏、备份口令环境变量、密钥文件 ACL/DPAPI、自检只扫描自有目录等机制不变。

## 6. 测试与验证

### 6.1 新增回归

新增 [tests/test_system_optimization_round2.py](file:///d:/测试/mathcoach/tests/test_system_optimization_round2.py)（16 项），覆盖：

1. LLM 预算超时返回、快速结果、异常类型记录与在途上限 `busy`；
2. 追问/报告/归因三层叙事在统一预算超时后回退；
3. 后台自检 `running/completed/skipped/failed` 状态迁移；
4. AppTest：后台自检运行中与完成前 `load_last_report` 0 次读取、完成后仅 1 次且通知置位、重跑不重复读取；
5. AppTest：后台线程跳过后通知置位且报告读取 0 次；
6. `receipt_card_ids`/`count_due_review_items` 在内存、SQLite 与旧仓储回退下一致；
7. 周报与复习包读取次数合并、复习包透传到期项、旧仓储回退结果一致；
8. `RepositorySnapshot` 集合懒加载且每集合仅读一次；
9. 备份恢复中途失败时主库/旁路库/被移除库全部回滚；
10. `TaskRegistry.reserve` 6 线程并发仅 1 个成功；
11. 8 线程 × 5 次并发写状态文件无异常、JSON 有效且无临时文件残留；
12. 本地模型下载/调用未预期异常不包含异常类名与内部细节；
13. 新手引导仅一个“知道了”按钮；
14. 主题包含 `:focus-visible` 与 `prefers-reduced-motion`；
15. AppTest：自检失败展示固定文案且不含 `RuntimeError`/内部信息；
16. 界面层源码不再把 `type(exc).__name__` 拼入可见错误（`app.py`、安全自检、考试页）。

### 6.2 定向与全量验证

| 验证项 | 命令 | 结果 |
|---|---|---|
| 静态检查 | `.venv\\Scripts\\python.exe -m ruff check .` | `All checks passed!` |
| 字节码编译 | `.venv\\Scripts\\python.exe -m compileall -q app.py mathcoach` | exit 0 |
| 空白检查 | `git diff --check` | 无错误（仅 CRLF 提示） |
| 禁用措辞扫描 | 扫描 `git diff` 新增 Python 行与新增测试文件（1533 行） | 0 命中（`用户/本函数/调用方/负责/职责/不变量/TODO/FIXME`） |
| 新增回归 | `pytest -q tests/test_system_optimization_round2.py` | 16 passed |
| 自检联合回归 | `pytest -q tests/test_system_optimization_round2.py tests/test_security_self_check.py` | 24 passed, 2 skipped |
| 改动面定向批次 | 备份/自检/周报/复习/快照/性能/叙事/AI 练习/追问/引导/优化 UI/本地模型/导入懒加载/App 冒烟与延迟等 22 个文件 | 220 passed, 2 skipped（首轮）；修正 1 个测试自身的全局替身恢复问题后联合复跑通过 |
| 全量回归 | `$env:MATHCOACH_CONTENT_STRICT="1"; .venv\\Scripts\\python.exe -m pytest -q` | **1256 passed, 8 skipped in 357.46s**（上一轮基线 1240 passed, 8 skipped；新增 16 项全部通过，无既有测试回归，exit 0） |

> 说明：定向批次曾出现 1 个失败，原因是新增 AppTest 脚本在进程内替换了 `ui.security_self_check.record_manual_self_check` 且未恢复，污染同进程后续测试；已在测试脚本中用 `try/finally` 恢复原函数，未改动既有测试或产品代码来迁就该测试。授权后的推荐展示测试契约同步与验证见第 7.4 节。

## 7. 未修改边界、未验证项与待授权事项

### 7.1 本轮刻意未改（避免突破约束或破坏既有契约）

1. **仪表盘掌握度列表仍显示原始 `card_id`**：按授权本轮已将“下一步推荐”改为显示知识点卡片名称并同步 `tests/test_recommend_ui.py`、`tests/test_kc_ui.py`（见第 7.4 节）；掌握度列表仍保留 `card_id`，如需同步展示名称可继续确认。
2. **`optimization/strategy.py::should_checkpoint_wal` 死分支**：`if wal_bytes > 0: return True` 使阈值比较不可达，`tests/test_optimization_core.py` 固定了当前行为；需授权同步测试后再调整语义（建议改为仅在达到 `wal_checkpoint_threshold_mb` 或手动 force 时触发）。
3. **`ui/settings.py::sanitized_connection_error` 保留异常类名**：用于“测试连接”诊断且已脱敏密钥；如需完全去除类名，建议先与文档/测试确认诊断信息口径。
4. **`memory/report.py` 全量收据读取与掌握历史**：周报仍需完整收据对象计算平均提示层级，掌握历史需要窗口前基线快照；进一步下推 SQL 聚合会扩大仓储契约，本轮未做。
5. **`app.py` 单体装配（3981 行）拆分（OPT-10）**：大量测试以 `app._render_*` 与 AppTest 入口绑定，直接移动函数会破坏 monkeypatch 目标；建议按页面域逐步抽出渲染模块并保留 `app` 内兼容包装，单独立项。
6. 未修改 `domain/`、`safety/`、调度核心与 `.github/workflows/`；除授权后的推荐展示测试契约同步外未修改其他既有测试；未新增运行依赖、未提交/推送。

### 7.2 未验证环境

- 本机为 Windows 11 + Python 3.14.7；POSIX 文件权限、Linux/macOS 路径与 systemd/LaunchAgent 行为未在真实跨平台系统复跑（由既有 CI 矩阵覆盖，待推送后验证）。
- 未进行 Android/iOS 真机 WebView、桌面安装包构建与浏览器矩阵复测；本轮未改视觉基线与移动端壳代码。
- 性能探针为单机临时库中位数，用于验证优化方向与量级，不是 CI 硬阈值；探针与测试并行时磁盘竞争会放大毫秒数。

### 7.3 后续候选（按价值/风险排序）

1. 仪表盘卡片名展示与对应测试契约同步（需授权修改既有断言）；
2. `should_checkpoint_wal` 阈值语义修正与测试同步；
3. 周报收据/掌握历史 SQL 聚合下推；
4. `app.py` 按页面域渐进拆分并保留兼容导出；
5. 连接测试诊断错误的结构化错误码（替代异常类名）；
6. 本地模型目录的真实上游 URL/许可证定期校验任务与下载引擎捆绑方案（当前为静态元数据 + 标准下载器，不捆绑推理引擎）。

### 7.4 授权后补充变更（2026-12-27）

- 按明确授权，将仪表盘“下一步推荐”由显示内部 `card_id` 改为显示知识点卡片名称（未知卡片 ID 回退原 ID），修改 `app.py::_render_dashboard`；推荐按钮、理由、依据与推荐算法不变。
- 同步更新测试契约：`tests/test_recommend_ui.py`（推荐行断言卡片名称且不以 `- hs-set-001` 开头；点击推荐开始按钮后由卡片名称反查卡片 ID 校验卡片选择器）、`tests/test_kc_ui.py`（KC 影子推荐与先修补齐推荐行断言卡片名称）。
- 验证：`ruff check .` All checks passed；`compileall` 通过；定向 `tests/test_recommend_ui.py tests/test_kc_ui.py tests/test_mastery_ui.py tests/test_ui_latency.py tests/test_app_smoke_theme.py` **22 passed**；全量 `MATHCOACH_CONTENT_STRICT=1 python -m pytest -q`：**1256 passed, 8 skipped in 337.10s**。

## 8. 复现验证命令

```powershell
cd d:\测试\mathcoach
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m compileall -q app.py mathcoach tests\test_system_optimization_round2.py
.\.venv\Scripts\python.exe -m pytest -q tests/test_system_optimization_round2.py
$env:MATHCOACH_CONTENT_STRICT="1"
.\.venv\Scripts\python.exe -m pytest -q
```

本轮新增/修改文件清单见 `git status` 与 `git diff --stat`；详细功能背景见 [用户操作手册](user-guide.md)、[系统运维文档](operations.md)、[接口开发文档](api-reference.md) 与 [CHANGELOG.md](../CHANGELOG.md)。
