# 草稿功能与全量回归报告

日期：2026-12-10
基线版本：v0.12.0（草稿功能与全量回归）

## 1. 交付内容

- 新增每题草稿纸：位于小测作答表单下方、提示/追问页内，独立于正式作答。
- 新增本地草稿存储：`mathcoach/scratchpad/`，默认 `scratchpad.sqlite3`，可用 `MATHCOACH_SCRATCH_DB` 覆盖。
- 新增专项测试：`tests/test_scratchpad_store.py`、`tests/test_scratchpad_persist_ui.py`。

## 2. 草稿功能设计

| 能力 | 实现 |
|---|---|
| 自由输入 | `st.text_area`，支持中文、公式符号、换行与标注 |
| 按题隔离 | 以 `exercise_id` 为主键；切换题目加载对应草稿 |
| 自动保存 | 文本域 `on_change` 回调立即写入；每次重跑对比值变化再补写 |
| 刷新恢复 | 新会话从 `scratchpad.sqlite3` 读取；同一会话按 widget key 保留 |
| 一键清空 | “清空草稿”按钮回调同时清空文本域、SQLite 与会话内存 |
| 仅本机 | 独立 SQLite；不进入作答、判分、BKT、FSRS、收据或导出 |
| 游客模式 | consent 全关时不创建草稿库，仅存 `session_state`，界面提示“仅本次会话保留” |
| 响应式 | 全宽文本域 + 展开容器，无固定宽度；桌面/平板/移动端由 Streamlit 自适应换行与堆叠 |
| 流畅性 | 草稿区使用 `@st.fragment`，输入变化只重跑草稿片段，不重建整页 |

异常回退：草稿库读取失败时回退会话内存；写入失败显示“草稿暂时只在本页保留”；清空失败同样提示，不阻断答题。

## 3. 测试结果

### 3.1 全量回归

```text
MATHCOACH_CONTENT_STRICT=1 python -m pytest -q
952 passed, 5 skipped
```

### 3.2 草稿专项

```text
python -m pytest -q tests/test_scratchpad_store.py tests/test_scratchpad_persist_ui.py
10 passed
```

覆盖场景：

| 场景 | 结果 |
|---|---|
| 中文、公式符号、换行保存与恢复 | 通过 |
| 同题覆盖保存 | 通过 |
| 清空后读取为空 | 通过 |
| 环境变量覆盖草稿库路径 | 通过 |
| 输入后新会话恢复 | 通过 |
| 清空按钮同时清空文本域与数据库 | 通过 |
| 换题草稿隔离，且不影响提交判分 | 通过 |
| 游客模式不创建草稿库、仅会话保留 | 通过 |
| 答错进入提示页后仍可编辑并持久化同题草稿 | 通过 |

### 3.3 静态与语法检查

```text
python -m compileall -q app.py mathcoach scripts
compileall=ok
```

全项目扫描结果：

- 未发现 `TODO` / `FIXME` / `XXX` / `HACK` 遗留标记。
- 未发现裸 `except:`。
- 未发现 `datetime.utcnow` / `utcfromtimestamp` 等过时时间调用。
- 27 处 `except Exception` 均位于可选能力降级路径（LLM、可视化、叙事、语音、verify 子进程等），不吞掉核心判分异常。
- 核心流程（目标确认、讲解、小测、提示、追问、诊断、收据、错题、复习、游客模式）由现有 952 项测试覆盖。

### 3.4 截图回归说明

草稿区是新增 UI，QUIZ 截图布局发生变化。已按 CI 固定环境（Streamlit 1.59 + headless Chrome）重新生成基线：

1. 推送提交后运行 `Visual regression`，确认首屏与收据截图不变、QUIZ 截图因新增草稿区产生预期差异；
2. 下载 `visual-regression-screenshots` 产物，用其中的 `quiz.png` 覆盖 `tests/visual/baselines/quiz.png`；
3. 提交基线更新并重跑 `Visual regression` 确认通过（SHA256：`DD9AD9E0DF07AD3DDC4BB1229DC9298E8FC12C70045CDE749E4813B295DF4784`）。

未在本地用 Streamlit 1.67 生成基线，避免与 CI 固定版本产生偏差。

## 4. BUG 修复清单

| 编号 | 问题 | 处理 | 验证 |
|---|---|---|---|
| 1 | 新增草稿区后，提示页 `at.button[0]` 变成“清空草稿”，导致 3 个 AppTest 误点 | 将提示页草稿区移到“再试一次”之后，保持主操作顺序 | 3 个原失败用例全部通过；全量 952 passed |
| 2 | 草稿库读取为空或读取失败时可能丢失会话内存中的最新内容 | 读取时优先返回非空数据库内容，否则回退会话内存 | 草稿专项测试通过 |
| 3 | 草稿清空写入失败时无提示 | 捕获异常并显示“草稿暂时只在本页保留” | 代码路径覆盖；不阻断答题 |

说明：本轮未发现其它可复现的既有功能缺陷。上述 1 为新增 UI 引入的回归，2/3 为本次新增功能的边界加固。

## 5. 已知限制

- Streamlit 原生文本域在失焦或提交时触发变更回调，不是逐按键网络保存；草稿为本地 SQLite，写入开销很小。
- 游客模式按产品既有隐私契约不落盘，重启后草稿不保留。
- 草稿不进入学习数据导出，也不参与任何统计。
- 截图基线已按 3.4 的流程刷新。

## 6. 复现命令

```powershell
$env:MATHCOACH_CONTENT_STRICT="1"
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m pytest -q tests/test_scratchpad_store.py tests/test_scratchpad_persist_ui.py
```

手工验证：

1. 进入任意卡片小测，展开“草稿纸（仅本机）”；
2. 输入中文、公式与换行，切换到下一题再返回，内容应恢复；
3. 关闭并重新打开应用，草稿应恢复；
4. 点击“清空草稿”，文本域与本地库均应为空；
5. 在侧栏关闭两个记忆开关，重复输入，草稿不应创建 `scratchpad.sqlite3`。
