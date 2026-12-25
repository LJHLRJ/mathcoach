# MathCoach 系统更新报告与审计记录（2026-12-25）

- 更新会话：`20261225-222024`
- 执行时间：2026-12-25 22:20:35 – 22:32:39（Asia/Shanghai）
- 工作目录：仓库根目录
- 更新前版本：MathCoach `0.12.0`（`main` @ `db270ec8875d2855ad5de99f4332c006088b3cbd`，`v0.12.0-29-gdb270ec`）
- 更新后版本：MathCoach `0.12.0`（`main` @ `db270ec8875d2855ad5de99f4332c006088b3cbd`，未发生变化）
- 本机审计资料目录：`artifacts/system-update/20261225-222024/`（已被 `.gitignore` 排除，含备份、原始日志、性能探针 JSON 与未脱敏报告）

## 1. 执行结论

1. **备份**：已完成源码、配置、环境快照与本地学习数据备份，并生成 SHA-256 清单与完整性校验结果；备份可回滚。
2. **兼容性**：Python 3.14.7、全部运行/开发依赖与当前应用兼容，`pip check` 无冲突，`requirements.txt` 全部已满足；本地 `main` 与 `origin/main` 完全一致；GitHub 最新 Release 为 `v0.12.0`，与当前应用版本一致，**官方渠道无可用新版本更新包**。
3. **更新操作**：按官方源码更新流程执行 `git pull --ff-only origin main`，首次因网络临时超时失败，重试成功并返回 `Already up to date.`；未安装/升级/卸载任何依赖，未修改配置，未修改用户数据。
4. **功能验证**：`ruff check .`、`compileall` 通过；全量回归 **1136 passed, 6 skipped, 0 failed**；核心业务、接口、AppTest 页面交互、安全/兼容性/迁移/数据性能测试全部通过。
5. **性能对比**：受控探针（冷导入、内容加载、判题、AI 出题/批改/提示答疑、学习指标、8 线程并发、内存/CPU）与历史基线相比整体持平或更优；更新前后探针结果在测量波动范围内一致。全量/快速回归墙钟因宿主机其他桌面进程（Steam、LagunaRosa 等）占用而高于历史记录，详见第 5.3 节。
6. **是否回滚**：本次更新未改变任何代码、依赖、配置或用户数据，**无需回滚**；第 6 节给出完整可执行回滚方案。

## 2. 更新前后版本对比

| 项目 | 更新前 | 更新后 | 说明 |
|---|---|---|---|
| 应用版本 | `0.12.0` | `0.12.0` | 无变化 |
| 代码提交 | `db270ec8875d2855ad5de99f4332c006088b3cbd` | 同左 | `main` = `origin/main`，`v0.12.0-29-gdb270ec` |
| 官方最新 Release | `v0.12.0` | `v0.12.0` | 官方渠道无更新包 |
| Python | 3.14.7（CPython） | 3.14.7 | `requires-python >= 3.11`，classifiers 覆盖 3.11–3.14 |
| streamlit | 1.67.0 | 1.67.0 | 无变化 |
| plotly | 7.1.0 | 7.1.0 | 无变化 |
| pydantic | 2.14.4 | 2.14.4 | 无变化 |
| PyYAML | 6.0.4 | 6.0.4 | 无变化 |
| openai | 3.58.0 | 3.58.0 | 无变化 |
| sympy | 1.14.0 | 1.14.0 | 无变化 |
| platformdirs | 4.14.8 | 4.14.8 | 无变化 |
| pytest / ruff | 9.2.0 / 0.17.8 | 9.2.0 / 0.17.8 | 无变化 |
| `pip freeze` | 60 行快照 | 60 行完全一致 | 规范化 diff 为空 |
| `.streamlit/config.toml` | SHA-256 记录于备份 | 与备份一致 | 配置未修改 |
| 用户主库 | schema v4，102400 B，SHA-256 `6DBF67D7…33C56` | 完全一致（未打开、未迁移） | 当前应用 schema 期望 v5，下次正常启动时自动迁移 |

> 说明：原用户数据目录（`%LOCALAPPDATA%\mathcoach\mathcoach\`）仅存在 `mathcoach.sqlite3`（schema v4）与 0 字节 `-wal`；无旁路库、无 `~/.mathcoach` 数据。本次更新过程未用默认数据路径启动应用，原始数据哈希保持不变。备份的是迁移前 v4 状态，可用于回退。

## 3. 执行步骤与操作日志

原始结构化日志位于本机审计目录 `update-log.jsonl` 与 `logs/`；摘要如下。

| 步骤 | 时间（+08:00） | 操作 | 结果 / 退出码 | 日志（审计目录内） |
|---|---|---|---|---|
| 1 | 22:20:35–22:20:38 | 采集更新前状态：git/版本/环境/进程/数据路径与 SHA-256 | 成功 | `logs/pre-state.log` |
| 2 | 22:21:16–22:21:20 | 完整备份源码（bundle + zip）、配置、环境、本地数据，生成 manifest 并校验 | 成功；`bundle verify` / `zip testzip` / 备份库 `integrity_check=ok` | `logs/backup.log`、`backup/manifest.json` |
| 3a | 22:21:35–22:21:45 | 版本兼容性：git fetch/上游比较、官方 Release 检查、Python/依赖/`pip check`/dry-run、数据结构版本核对 | 成功；exit 0 | `logs/compatibility.log` |
| 3b | 22:21:53–22:22:36 | 官方源码更新流程第 1 次：`git pull --ff-only origin main` | 失败：瞬时网络超时（curl 28，`Failed to connect to github.com:443`）；HEAD/工作区未改变 | `logs/update.log` |
| 3b-retry | 22:22:56 | 重试 `git pull --ff-only origin main` | 成功 exit 0：`Already up to date.`；`pip freeze` 规范化对比一致；配置与数据哈希未变 | `logs/update.log` |
| 4 | 22:23:07–22:29:17 | `ruff check .`、`compileall`、全量回归 `pytest -q -rs --durations=15` | 全部 exit 0；**1136 passed, 6 skipped**（pytest 364.06s，墙钟 367.52s） | `logs/verification.log` |
| 5 | 22:30:07–22:30:53 | 性能探针：更新前控制组与更新后复核（响应、内存、CPU、8 线程并发） | 成功，错误 0 | `logs/performance.log`、`performance/*.json` |
| 5b | 22:32:14 | 复核 PR 快速分层 `pytest -q -m "not slow"` | 成功；916 passed, 6 skipped, 220 deselected，66.37s（墙钟 68.41s） | `logs/fast-subset-post.log` |
| 6 | 22:32:39 | 更新后状态复核；按 manifest 重新校验备份哈希 | 成功；HEAD/版本/配置/原数据未变；备份 21 文件全部匹配 | `logs/post-state.log` |

### 3.1 备份清单与校验

- 路径：审计目录下 `backup/`
- 清单：`backup/manifest.json`（21 个文件，25,759,611 字节，逐文件 SHA-256；复核 21/21 匹配）
- 内容：
  - 源码：`source/mathcoach-repo-db270ec.bundle`（11,831,326 B，40 个 refs，`git bundle verify` 通过，完整历史）与 `source/mathcoach-source-db270ec.zip`（911 条目，`testzip=ok`，含 HEAD 源码）
  - 配置：`.streamlit/config.toml`、`pyproject.toml`、`requirements*.txt`、`MANIFEST.in`、`.gitignore`、5 个 GitHub Actions workflow
  - 环境：`environment/pip-freeze.txt`（60 行）、`python-version.txt`、`system-info.txt`
  - 数据：`data/mathcoach.sqlite3`（102400 B，与源文件 SHA-256 一致；备份副本只读校验 `integrity_check=ok`，`schema_version=4`）与 `data/mathcoach.sqlite3-wal`（0 B，哈希一致）
- 未纳入备份（已记录于 manifest 的 `excluded` 字段）：
  - `.streamlit/secrets.toml`（不存在；按项目规则不读取/不复制密钥）
  - `~/.mathcoach/secrets.local`（不存在）
  - `.venv/`（可由 `requirements.txt` 与 `pip-freeze.txt` 复现）

### 3.2 兼容性检查明细

- 上游：`git fetch origin --prune` exit 0；`HEAD = origin/main = db270ec…`；`ahead/behind = 0/0`。
- 官方更新渠道：`https://github.com/LJHLRJ/mathcoach/releases/latest` → `https://github.com/LJHLRJ/mathcoach/releases/tag/v0.12.0`；与当前应用 `0.12.0` 一致，无更新包。
- Python：3.14.7 满足 `>=3.11`，项目 classifiers 明确包含 3.11–3.14。
- 依赖：`pip install --dry-run --no-index -r requirements.txt` exit 0（全部 `Requirement already satisfied`）；`pip check` exit 0（`No broken requirements found.`）。
- 数据：用户主库 schema v4，当前应用 `SCHEMA_VERSION = 5`，属于支持自动迁移范围（v1–v5 迁移链有全量测试覆盖）；本次未触发迁移。

## 4. 全量功能验证结果

| 验证项 | 命令 | 结果 |
|---|---|---|
| 静态检查 | `python -m ruff check . --output-format=concise` | `All checks passed!`，exit 0 |
| 字节码编译 | `python -m compileall -q app.py mathcoach scripts tests` | exit 0 |
| 全量回归 | `MATHCOACH_CONTENT_STRICT=1 python -m pytest -q -rs --durations=15` | **1136 passed, 6 skipped, 0 failed**（pytest 364.06s，墙钟 367.52s） |
| 快速分层复核 | `MATHCOACH_CONTENT_STRICT=1 python -m pytest -q -m "not slow"` | 916 passed, 6 skipped, 220 deselected（66.37s） |

跳过项（均为环境限制/预期跳过，非失败）：

- `tests/test_visual_regression.py`：缺少浏览器视觉回归依赖 `playwright`（1 项跳过；浏览器视觉回归由远端 `Visual regression` workflow 覆盖）；
- `tests/test_optimization_core.py`：当前平台/账户不允许创建符号链接（1 项跳过）；
- `tests/test_timeutil.py`：当前 Windows 平台不支持 `tzset`（4 项跳过）。

覆盖说明：全量用例包含核心判题/会话/记忆/学习/AI 双模式/运行优化/安全红线/数据迁移/兼容性补丁/性能基准/文档与 workflow 契约，以及 AppTest 页面交互与主流程闭环；未出现报错或异常行为。未修改既有测试、未放宽阈值。

## 5. 性能指标对比

### 5.1 响应速度与资源占用

历史基线来自 [兼容性补丁与测试报告](compatibility/compatibility-patch-report.md)（2026-12-25 抽样）；控制组/更新后为本机同一无变更状态下的连续两次探针。

| 指标 | 历史基线 | 控制组（更新前探针） | 更新后探针 | 结论 |
|---|---|---|---|---|
| 冷启动导入（`mathcoach` + `session.engine` + `ai_practice`，子进程） | 约 2858.6 ms | 2778.45 ms | 2704.99 ms | 优于基线 |
| 严格模式加载 122 卡 / 366 题 | 184.2 ms | 189.46 ms | 187.48 ms | 与控制组一致；较历史抽样 +1.8%，属抽样波动 |
| 选择题判题（500 次平均） | 2.4 µs/次 | 2.01 µs/次 | 2.15 µs/次 | 持平/略优 |
| AI 出题 3 题（模板） | 166.2 ms | 167.68 ms | 164.44 ms | 持平/略优 |
| AI 批改 3 题 | 0.04 ms | 0.03 ms | 0.03 ms | 持平 |
| AI 提示 + 自由答疑（本地规则，50 次平均） | 0.32 ms | 0.033 ms | 0.034 ms | 明显优于基线 |
| 学习行为指标汇总（100 次平均） | 0.02 ms | 0.0034 ms | 0.0034 ms | 优于基线 |
| 进程内存（Working Set / Peak） | 未记录 | 32.83 / 32.92 MB | 32.72 / 32.82 MB | 稳定无增长 |
| 探针进程 CPU 时间 / 墙钟 | 未记录 | 1.016 s / 6.954 s | 0.953 s / 6.825 s | 稳定 |

### 5.2 并发处理能力

| 场景 | 并发 | 任务数 | 墙钟 | 吞吐 | P95 单任务 | 错误 |
|---|---|---|---|---|---|---|
| 提示 + 答疑并发调用（控制组） | 8 线程 | 160 | 7.97 ms | 20,075 tasks/s | 0.063 ms | 0 |
| 提示 + 答疑并发调用（更新后） | 8 线程 | 160 | 8.93 ms | 17,917 tasks/s | 0.069 ms | 0 |

两次波动约 ±10%，无失败/异常；并发吞吐量级一致。

### 5.3 测试墙钟与宿主机负载说明

- 全量回归：本次 364.06s（墙钟 367.52s），历史基线 270.93s（Batch B）/ 295.12s（兼容性报告）；快速分层：本次 66.37s，历史基线 59.34s。
- 测试期间宿主机同时运行无关桌面进程（`steam`、`LagunaRosa` 等，累计 CPU 与内存占用较高）；本次更新前后代码、依赖、配置、数据哈希完全一致，受控微基准与并发探针无退化，据此判断墙钟差异来自环境资源竞争而不是更新引入的性能回退。若发布流程对墙钟有严格 SLA，建议在空闲主机上复测确认。

## 6. 回滚方案

本次为幂等更新，无需回滚。若后续需要恢复到本备份状态，按以下步骤执行（当前未执行任何回滚写操作）：

1. **停止应用**：结束 MathCoach / Streamlit / 桌面启动器相关进程（本次开始时无相关进程运行）。
2. **校验备份**：按 `backup/manifest.json` 校验全部文件 SHA-256；`backup/data/mathcoach.sqlite3` 期望 SHA-256 为 `6DBF67D7E325323E248570AD555758C7409016CCF58FCB04F2F0C57328233C56`。
3. **恢复数据**（仅在数据被改动或迁移后需要）：
   - 先保留现场副本；
   - 将 `backup/data/mathcoach.sqlite3` 与 `backup/data/mathcoach.sqlite3-wal` 复制回 `%LOCALAPPDATA%\mathcoach\mathcoach\`，复制前移除目标目录现有 `.sqlite3-shm` / `-wal`（如应用已运行过 v5 迁移，建议同时保留迁移后的库副本以便审计）；
   - 启动前用只读连接执行 `PRAGMA integrity_check` 与 `SELECT version FROM schema_version` 确认（应为 `ok` / `4`）。
4. **恢复配置**：将 `backup/config/streamlit/config.toml` 复制回 `.streamlit/config.toml`；仓库配置由 `backup/config/repo/` 与 `backup/config/workflows/` 覆盖恢复（若代码未变则无需执行）。
5. **恢复源码**（若代码被改动）：
   - 方案 A：从 `backup/source/mathcoach-repo-db270ec.bundle` 恢复（`git bundle verify` 后 `git fetch <bundle> main` 并切到 `db270ec`）；
   - 方案 B：解压 `backup/source/mathcoach-source-db270ec.zip` 到空目录替换源码。
6. **恢复环境**（若 `.venv` 被改动）：重建虚拟环境并按 `backup/config/repo/requirements.txt` 安装；逐包版本以 `backup/environment/pip-freeze.txt` 为核对基线（含 `ruff==0.17.8`）。
7. **回退后验证**：运行 `MATHCOACH_CONTENT_STRICT=1 python -m pytest -q`（或最小定向测试）确认通过；启动应用核对版本 `0.12.0`。
8. **密钥**：本次未备份密钥（`.streamlit/secrets.toml` 与 `~/.mathcoach/secrets.local` 均不存在）；如存在，请从用户自己的密钥渠道恢复，不要写入仓库或备份目录。

## 7. 未执行项与边界

- 官方渠道无更新包，未执行新版本安装/替换；版本对比结果为前后一致。
- 本地未执行浏览器视觉回归（`playwright` 未安装，用例按设计跳过）；远端 GitHub Actions 视觉回归此前批次验证通过。
- 未执行 macOS/Linux/Android/iOS 真机或跨平台构建复测；本轮仅针对当前 Windows 11 / Python 3.14.7 工作环境。
- 未对用户原数据库执行迁移或写入（保留 v4 原状）；下次正常启动应用会自动迁移到 v5，届时可回滚至本次备份的 v4 快照。
