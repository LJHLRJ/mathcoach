# 全量代码审查与修复说明报告

日期：2026-12-25  
审查基线：`6d587c0`（`feat: 新增先学后做学习门禁与 AI 出题提示双模式`）  
适用版本：MathCoach 0.12.0 开发分支（Unreleased）  
相关文档：[先学后做与 AI 双模式](learning-ai-modes.md) · [知识点树](knowledge-tree.md) · [运行优化实现](optimization/implementation.md) · [移动端后台优化](mobile/background-optimization.md)

## 1. 审查范围与方法

### 1.1 覆盖范围

遍历工作区全部目录层级下的文件，共 **793 个**（不含 `.git`、`.venv`、缓存目录）：

| 文件类型 | 数量 | 解析/检查结果 |
|---|---|---|
| Python（`app.py`、`mathcoach/`、`tests/`、`scripts/`） | 394 | 全部 `ast.parse` + `compileall` 通过，0 语法错误 |
| YAML（`content/`、`.github/workflows/`、`mobile/` 等） | 66 | 全部 `yaml.safe_load` 通过 |
| XML（Android 资源/清单） | 13 | 全部 `ElementTree` 解析通过 |
| JSON | 4 | 全部 `json.loads` 通过 |
| TOML（`pyproject.toml`、`.streamlit/config.toml`） | 2 | 全部 `tomllib.loads` 通过 |
| Plist（iOS `Info.plist`） | 1 | `plistlib.loads` 通过 |
| 其它（Markdown、JS/CSS、HTML、Gradle、图标/资源等） | 313 | 相对链接、资源引用、敏感模式与编码抽查 |

### 1.2 检查方法

1. **自写 AST/资源审计脚本**：编译与多格式解析、模块导入可用性、未使用导入、裸 `except`、可变默认参数、危险调用模式（`yaml.load`/`pickle`/`os.system`/`shell=True`/`verify=False`/`md5` 等）、硬编码密钥（`sk-`/`AKIA`）、Markdown 相对链接失效、TODO/FIXME。
2. **Ruff 0.17.8 静态分析**（`mathcoach/`、`app.py`、`tests/`、`scripts/`）：修复前共 332 条，按规则分类逐项判定。
3. **依赖与配置核对**：`pyproject.toml`、`requirements*.txt`、`MANIFEST.in`、`.github/workflows/*.yml`，确认依赖版本区间一致、无缺失或冲突。
4. **定向与全量测试**：`MATHCOACH_CONTENT_STRICT=1 python -m pytest -q`。

### 1.3 审查结论总览

| 类别 | 数量 | 处理结果 |
|---|---|---|
| 语法/解析/导入错误 | 0 | 无需修复 |
| 敏感信息/危险调用模式 | 0 | 无需修复 |
| 功能与交互 BUG | 3 | 已全部修复并补回归测试 |
| 代码规范与冗余问题（未用导入、死代码、重复判断等） | 19 | 已全部清理 |
| 有意保留的静态告警（异常兜底降级、导入排序、`timezone.utc` 写法等） | 其余 | 记录说明，不改动行为 |
| 可优化项落地 | 4 | 已完成 |
| 新增实用功能 | 2 | 已完成并联调测试 |

## 2. 问题清单与修复明细

### 2.1 功能与交互 BUG

#### BUG-1：主陪练 AI 提示状态跨会话残留（中高）

- **位置**：`mathcoach/ui/ai_practice_page.py` `render_session_ai_hint`（原 L459–461、L506–508）；调用方 `app.py` `_render_ai_hint_section`（L1687）。
- **根因**：提示层级、提示文本与答疑结果的 `session_state` 键与控件键只包含 `exercise.id`（如 `_ai_session_level_{exercise.id}`），而同一张卡的题目 ID 固定。用户点击“重置会话”重新练习同一知识点时，新会话会直接沿用上一轮的 L3 提示层级、旧提示内容和旧提问。
- **影响**：新会话一开始就显示旧提示；再点“获取AI提示”时 `next_hint_level(3, max_level)` 停留在最高层，无法获得新一轮 L1–L3 递进提示；旧提问输入框内容同样残留。
- **修复**：
  - `render_session_ai_hint` 新增 `session_key: str = ""` 参数，按键名统一加前缀 `_ai_session_{session_key}_`；默认空字符串保持向后兼容。
  - `app.py` 传入 `engine.state.started_at.isoformat()`（未开始时为 `"none"`），与既有 `_step_state_key`（`app.py` L791）的会话标识约定保持一致。
  - 提示层级、提示对象、答疑对象、按钮与提问输入框键全部按会话隔离。
- **回归测试**：`tests/test_learning_ai_ui.py::test_session_ai_hint_resets_after_new_session`（重置会话后不再出现旧提示，首次点击重新从 L1 开始）。

#### BUG-2：先学后做会话无法返回知识点列表（中）

- **位置**：`app.py` `_render_current_mode` 的 `MODE_LEARN` 分支（L3636–3641）。
- **根因**：从“先学后做”知识点页点击“开始练习此知识点”后，`_learn_session_active` 置真，页面直接渲染陪练会话；离开该状态的唯一方式是切换侧边栏功能模式或直接点“重置会话”，缺少返回入口。
- **影响**：用户在练习中想回看其他知识点或核对学习进度时操作路径不直观，易误重置会话丢失进度。
- **修复**：在 `MODE_LEARN` 且会话激活时，于会话顶部提供“返回知识点列表”按钮，点击清除 `_learn_session_active` 并 `rerun`，回到以当前卡片为焦点的知识点浏览页；会话对象本身保留，再次进入仍可继续。
- **回归测试**：`tests/test_learning_ai_ui.py::test_learning_gate_doubt_and_session_hint_ui` 末尾新增返回列表断言。

#### BUG-3：知识点浏览“返回当前任务”在“先学后做”模式下误跳会话（低）

- **位置**：`mathcoach/ui/knowledge_browser.py` `render_knowledge_browser` 返回按钮（原 L372–376）。
- **根因**：按钮无条件在 `app_mode == "先学后做"` 时设置 `_learn_session_active = True`。用户直接从侧边栏进入“先学后做”浏览知识点列表时，点击“返回当前任务”会被带入引擎当前卡片的练习会话（可能是其他卡片或目标确认页）。
- **影响**：浏览列表时的返回行为与按钮文案不符，产生意外跳转。
- **修复**：移除该处的 `_learn_session_active = True` 赋值。由会话内“先学习此知识点”进入浏览页时标志本就保持为真，返回行为不变；纯浏览场景点击后仅清除 `kp` 查询参数并停留在知识点列表。
- **回归测试**：`tests/test_learning_ai_ui.py::test_learning_gate_doubt_and_session_hint_ui` 新增“返回当前任务后仍在知识点浏览页”断言；既有 `tests/test_knowledge_tree_learning_cards.py::test_answer_page_entry_opens_learning_card` 保持通过。

### 2.2 代码规范与冗余问题

#### 未使用导入（13 处，F401）

| 文件 | 清理项 |
|---|---|
| `mathcoach/ai_practice/grading.py` | `Exercise`、`Receipt` |
| `mathcoach/ai_practice/paper.py` | `pathlib.Path` |
| `mathcoach/ai_practice/templates.py` | `typing.Any` |
| `mathcoach/board/catalog.py` | `dataclasses.dataclass` |
| `mathcoach/planner/selector.py` | `Worksheet`、`WorksheetItem` |
| `mathcoach/scenario/catalog.py` | `dataclasses.dataclass` |
| `mathcoach/study/metrics.py` | `STUDY_TABLES` |
| `mathcoach/study/store.py` | `dataclasses.field` |
| `tests/test_learning_and_ai_practice.py` | `AIPaperRecord` |
| `tests/test_optimization_actions.py` | `save_optimization_settings` |
| `tests/test_tutor_pipeline.py` | `UNIT_TRIG_002` |

- **根因**：模块迭代后残留导入。
- **影响**：增加阅读负担、可能掩盖循环依赖与拼写错误；不影响运行结果。
- **修复**：逐一移除并重新编译/导入校验通过。

#### 死代码与冗余逻辑（6 处）

| 编号 | 位置 | 问题 | 修复 |
|---|---|---|---|
| C-1 | `mathcoach/learning/progress.py`（原 L11） | 模块级 `_SECTION_INDEX` 计算后从未被引用 | 删除死代码 |
| C-2 | `mathcoach/ui/ai_practice_page.py` `_doubt_lines`（原 L84–89） | `if not doubts: doubts = []` 重复空分支 | 简化为一次性条件表达式 |
| C-3 | `mathcoach/ai_practice/templates.py`（原 L224） | 无占位符的 `f"..."`（F541） | 改为普通字符串 |
| C-4 | `mathcoach/optimization/cli.py` `_cmd_status`（L47） | 解包变量 `count` 未使用（RUF059） | 改为 `_count`，不改变输出逻辑 |
| C-5 | `mathcoach/optimization/strategy.py` `parse_timestamp`（L25） | Python 3.11+ 的 `fromisoformat` 已原生支持 `Z`，`.replace("Z", "+00:00")` 冗余（FURB162） | 直接 `datetime.fromisoformat(value)` |
| C-6 | `mathcoach/ai_practice/llm.py`（L92）、`scripts/collect_android_bg_metrics.py`（L106、L230） | 多次 `startswith` 判断（PIE810） | 合并为 `startswith(tuple)`，语义不变 |

#### 子进程调用未显式声明返回码处理（2 处，PLW1510）

- **位置**：`mathcoach/optimization/platform_service.py` `_default_runner`（L443）、`tests/test_optimization_service.py`（L351）。
- **根因**：`subprocess.run(...)` 未显式传 `check`；调用方实际通过 `returncode` 判断成败。
- **修复**：补充 `check=False` 明确意图，避免后续维护误以为失败会抛异常。

### 2.3 经核查确认“非缺陷”的告警

| 告警 | 位置 | 结论 |
|---|---|---|
| `ISC004` 相邻字符串隐式拼接 | `mathcoach/memory/sqlite_repo.py:153`、`mathcoach/worksheet/render.py` 4 处、`scripts/collect_android_bg_metrics.py` 1 处 | 均为跨行 SQL/HTML 字面量有意拼接，语义正确，不是漏逗号 |
| Markdown 相对链接失效（1 条） | `content/learning_cards/grad-pde-006.md:9` | 数学公式 `F[f](ξ)=∫…` 被链接正则误判，并非真实链接 |
| TODO/FIXME（3 条） | `static/overlay/confetti.browser.js` 2 处、`docs/scratchpad-test-report.md` 1 处 | 第三方库原样保留与报告文字描述，无需处理 |
| `BLE001` 宽泛异常捕获（60 处）、`S110` `try/except/pass`（10 处） | 优化器自愈、AI 提示降级、符号验证 worker、语音与可视化可选增强等 | 产品要求“可选增强失败不阻断主流程”的显式降级路径，保留 |
| `UP017` `datetime.timezone.utc`（142 处）、`I001` 导入排序（32 处）、`TRY004` 异常类型提示（8 处）、`PYI034`、`SIM102` 等 | 全局 | 属于既有代码风格与兼容写法（项目声明支持 Python 3.11+），不影响功能；本次不对全库做无意义的大范围风格重排，避免引入噪声 diff |

## 3. 优化项落地

1. **学习档案/仪表盘接入“学习行为数据概览”**（`app.py` `_render_dashboard` L2655–2661）
   - 复用既有 `mathcoach/ui/study_runtime.py` 的 `render_study_metrics`，在仪表盘与“学习档案”Tab 末尾展示折叠式概览：学习完成知识点/节数、先学/AI 练习/既有练习时长、存疑总数与未解决数、AI 练习卷与正确率、AI 提示/提问次数与平均响应延迟。
   - 增加异常隔离：统计失败仅显示 `caption`，不阻断原仪表盘的收据、掌握度、修复建议、推荐等既有区块。
   - 默认折叠（`expanded=False`），不改变既有首屏信息层级与视觉回归三态截图。
2. **激活既有核心 API，消除“只存不读”**
   - 核心层 `mathcoach/ai_practice/paper.py::load_paper` 此前仅被导出、未在界面使用；本次接入历史练习卷恢复，避免 UI 重复解析 payload，核心与界面职责保持一致。
3. **会话级状态隔离约定统一**
   - `render_session_ai_hint` 会话键与既有 `_step_state_key` 统一采用 `started_at`，后续新增会话内状态可直接沿用。
4. **交互路径与可维护性**
   - “先学后做”会话新增返回知识点列表入口、修正浏览页“返回当前任务”语义；`_doubt_lines` 简化；模块依赖清理降低阅读成本。

## 4. 新增功能

### 4.1 AI 出题“最近练习卷”恢复（`mathcoach/ui/ai_practice_page.py`）

- **入口**：AI 出题页表单与当前练习卷下方新增折叠区“最近练习卷（N）”（最多 6 份，排除当前打开的练习卷），每份显示标题、生成时间与题数，并提供“恢复此练习卷”按钮。
- **行为**：
  - **未作答的历史卷**：恢复为可作答状态，作答计时重新开始，可继续作答并提交批改。
  - **已批改的历史卷**：由 `_restore_results`（L106）从 `study-signals.sqlite3` 的 `ai_papers` + `ai_attempts` 重建 `PaperResult`，直接回看每题的批改状态、你的答案、参考答案、分步解析与错题解析，并提示“已从历史记录恢复此练习卷与上次批改结果。”
  - **重复提交**：同一题存在多条作答记录时只取最新一次（列表按时间倒序 + `setdefault`）。
  - **需人工核对**：记录中 `error_type == "需人工核对"` 时恢复为 `correct=None`，其余以保存的正确标记还原。
  - **记录不完整/损坏**：任一道题缺少记录或 payload 无法解析时安全降级（不恢复结果或跳过该卷），不影响页面其他功能。
- **数据与隐私**：完全复用既有旁路库与同意模型——本机模式跨应用重启可恢复；游客模式仅在当前会话内存中可恢复，不落盘。
- **文件**：`mathcoach/ui/ai_practice_page.py`（`_restore_results`、`_restore_paper`、`_render_recent_papers`、`render_ai_practice_page`、`_render_paper`）。
- **测试**：`tests/test_learning_ai_ui.py::test_ai_practice_ui_restores_recent_paper` 模拟重新打开应用的新会话，验证最近练习卷列表、一键恢复与已批改结果重建。

### 4.2 学习档案内置“学习行为数据概览”

- 在仪表盘与“学习档案”Tab 统一呈现先学后做、AI 出题、AI 提示答疑、存疑与既有练习的汇总指标，无需进入 AI 出题页即可查看学习行为数据。
- 说明见上文 3.1。
- **测试**：`tests/test_learning_ai_ui.py::test_learning_gate_doubt_and_session_hint_ui` 校验“学习完成：1 个知识点（3 节）”与“存疑标记：1 条（未解决 1 条）”展示。

## 5. 修改文件清单

| 文件 | 类型 | 说明 |
|---|---|---|
| `app.py` | 修复 + 优化 | 会话键传入 AI 提示；仪表盘接入行为概览（异常隔离）；先学后做会话返回知识点列表按钮 |
| `mathcoach/ui/ai_practice_page.py` | 修复 + 新功能 | 会话级提示键隔离；最近练习卷恢复与批改结果重建；`_doubt_lines` 简化 |
| `mathcoach/ui/knowledge_browser.py` | 修复 | “返回当前任务”不再错误激活先学后做会话 |
| `mathcoach/ai_practice/grading.py`、`paper.py`、`templates.py`、`llm.py` | 规范清理 | 未用导入、无占位符 f-string、`startswith` 合并 |
| `mathcoach/board/catalog.py`、`planner/selector.py`、`scenario/catalog.py` | 规范清理 | 未用导入 |
| `mathcoach/learning/progress.py` | 规范清理 | 删除未使用的 `_SECTION_INDEX` |
| `mathcoach/study/metrics.py`、`store.py` | 规范清理 | 未用导入 |
| `mathcoach/optimization/cli.py`、`strategy.py`、`platform_service.py` | 规范清理 | 未使用解包变量、冗余 `Z` 替换、显式 `check=False` |
| `scripts/collect_android_bg_metrics.py` | 规范清理 | `startswith` 合并（语义不变） |
| `tests/test_learning_ai_ui.py` | 测试 | 新增会话重置隔离、恢复最近练习卷、返回列表/返回当前任务、行为概览断言 |
| `tests/test_learning_and_ai_practice.py`、`test_optimization_actions.py`、`test_optimization_service.py`、`test_tutor_pipeline.py` | 测试清理 | 未用导入清理、显式 `check=False` |
| `docs/learning-ai-modes.md`、`CHANGELOG.md`、`README.md` | 文档 | 同步本次修复、新功能与验证结果 |
| `docs/project-audit-report.md` | 新增文档 | 本报告 |

## 6. 测试与验证结果

### 6.1 静态与编译验证

- 自写审计脚本：793 文件解析通过，`PARSE_ERRORS 0`、`IMPORT_ISSUES 0`、`BARE_EXCEPTS 0`、`MUTABLE_DEFAULTS 0`、`SUSPICIOUS 0`；密钥/危险调用模式无命中。
- `python -m compileall -q app.py mathcoach tests scripts`：通过。
- Ruff 定向规则复核：`F401, F541, RUF059, PIE810, PLW1510, FURB162` 在 `mathcoach/`、`app.py`、`tests/`、`scripts/` 全部 `All checks passed!`。

### 6.2 自动化测试

- 定向 UI 测试：`tests/test_learning_ai_ui.py` **6 passed**（连续两次运行均通过，覆盖新增 2 个用例与原有 4 个用例）。
- 关联静态/核心回归：`tests/test_learning_and_ai_practice.py`、`tests/test_optimization_actions.py`、`tests/test_optimization_service.py`、`tests/test_tutor_pipeline.py` 随全量回归通过。
- 全量回归（Windows 11 x64 / Python 3.14.7 / pytest 9.2.0）：
  - 修复前基线：**1101 passed, 6 skipped in 370.71s**
  - 本次：`MATHCOACH_CONTENT_STRICT=1 python -m pytest -q` → **1103 passed, 6 skipped in 319.66s**，无失败（新增 2 个 AppTest 用例，原有功能无回归）。

### 6.3 GitHub Actions 验证与未执行项

- 提交并推送：commit `55acbbb`（`feat: 新增 AI 练习卷恢复并完成全量代码审查修复`）。
- GitHub Actions 验证（commit `55acbbb`）：
  - `Tests` run `51781698021`：**9/9 job success**（Ubuntu Python 3.11–3.14 pytest、Windows Python 3.12 pytest、Optimization compatibility 三平台、Wheel install smoke）。
  - `Visual regression` run `51781698199`：**Screenshot regression success**。
- 说明：新增行为概览为仪表盘/学习档案末尾的折叠 expander，视觉回归三态截图（首屏/答题/收据）不受影响；当前 Windows 本机未单独运行 Playwright 截图，已由 CI Visual regression 覆盖。
- 真机与跨平台手工验收不在本次范围；`docs/mobile/background-optimization.md` 中 72 小时真机测试仍为待执行项。

## 7. 风险与回退

- 所有改动局部且无数据库 schema、依赖或配置文件变更；未新增第三方依赖。
- `render_session_ai_hint` 的 `session_key` 默认值为空字符串，旧调用方式保持原键名；`app.py` 传入稳定时间戳，重置会话或新会话自动获得干净状态。
- 历史练习卷恢复为只读回看/继续作答：回看已批改结果不会重复写入收据/错题/尝试记录；仅未批改卷重新提交时按既有流程写入。
- 如需回退：还原上述 22 个已修改文件及本次更新的文档即可，旁路库数据均沿用既有表结构，无需数据迁移。

## 8. 后续建议（本次未改动）

1. **静态检查纳入 CI**：当前仓库无 Ruff 配置，默认规则集含大量与本项目约定冲突的风格规则（`BLE001`、`UP017` 等）。建议后续按 `F`、`E4`/`E7`/`E9` 子集显式配置 `[tool.ruff]` 并加入 CI，避免告警噪声掩盖真实问题。
2. **行为指标查询下推**：`build_study_metrics` 为聚合统计会读取全部作答与提示事件；在当前本地规模下耗时可以忽略，若后续数据量增长可改为 SQL 聚合查询。
3. **最近练习卷分页**：当前展示最近 6 份，后续可按知识点/日期筛选或分页。
