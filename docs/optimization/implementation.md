# 运行优化（后台）功能实现文档

版本：0.12.0 开发分支（Unreleased）  
适用对象：MathCoach 桌面版（Windows / macOS）与源码运行环境（Linux）  
相关文档：[操作日志规范](audit-log-spec.md) · [兼容性测试报告](compatibility-test-report.md) · [用户操作指引](user-guide.md)

## 1. 目标与边界

运行优化功能用于在用户明确授权的范围内，持续改善 MathCoach 的启动等待、判题响应、存储空间与异常恢复能力。

### 1.1 合规红线对照

| 红线 | 实现方式 |
|---|---|
| 不删除用户本地文件 | 优化器没有任何删除用户文件或学习数据行的代码路径；自库维护只做备份、完整性检查、WAL checkpoint 与 VACUUM。唯一的删除动作是用户显式确认“移除后台服务”时，移除优化器自己写入的 LaunchAgent plist / systemd 单元文件。 |
| 不未经授权修改系统配置 | 首次启动询问只启应用内优化授权；系统后台服务必须由用户在设置页或 CLI 查看精确变更清单并勾选确认/传入 `--confirm` 后才会注册；只使用当前用户级机制（Windows 用户任务、macOS LaunchAgent、Linux `systemctl --user`），不需要管理员/root 权限，不写系统级配置。 |
| 不未经许可收集隐私数据 | 全部数据与日志只保存在本机；不联网、不上传；日志只记录操作元数据（时间、动作、参数、耗时、体积、结果、异常类名），不记录题目、作答、草稿、姓名、API Key。 |
| 不篡改其他应用数据 | 路径守卫把数据库操作限定在登记表内的 MathCoach 自有 SQLite（主库 + 6 个旁路库）；拒绝越界路径与符号链接；其他应用文件不会被打开或修改。 |
| 所有优化行为在明确授权范围内 | 每个动作都必须在设置中被启用并勾选授权，执行时再次校验；未启用/未授权/未确认的动作只记录日志，不执行。 |

### 1.2 设计假设与限制

- 后台服务按“用户登录会话内运行”设计，不注册系统服务（Windows Service / LaunchDaemon），不需要密码或提权。
- 后台服务只执行周期性的自库维护；启动预热、自愈与体验优化发生在应用进程内或用户手动确认时，因为预热与缓存位于应用进程内存，外部进程无法替其预热。
- 不清理日志与备份文件：避免任何自动删除风险，长期使用后磁盘占用需用户自行管理（文档已说明路径）。
- 数据库维护（VACUUM）需要独占锁；应用正在写入时可能失败，失败会被记录并跳过，不影响数据完整性。

## 2. 架构与模块

```mermaid
flowchart LR
  U[用户] --> UI[设置页 / 首次启动询问]
  U --> CLI[python -m mathcoach.optimization]
  U --> SVC[系统后台服务<br/>用户级计划任务/timer]
  UI --> ENG[engine.py<br/>授权校验 · 执行前告知 · 异常隔离]
  CLI --> ENG
  SVC --> RUN[service.py<br/>到期判定]
  RUN --> ENG
  APP[app.py 启动钩子] --> ST[optimization/startup.py]
  ST --> ENG
  ENG --> P[preview.py<br/>范围与预期效果]
  ENG --> A1[db.py 自库维护]
  ENG --> A2[prewarm.py 启动/判题预热]
  ENG --> A3[self_heal.py 内存与进程自愈]
  ENG --> A4[experience.py 可逆体验优化]
  A1 --> G[guard.py 路径守卫]
  A1 --> BK[(optimization/backups/)]
  A4 --> RB[rollback.py 一键回滚]
  ENG --> AU[audit.py<br/>JSONL + 哈希链]
  UI --> PS[platform_service.py<br/>Windows/macOS/Linux 适配器]
  CLI --> PS
```

| 模块 | 职责 |
|---|---|
| `mathcoach/optimization/models.py` | 动作标识与说明、策略参数及边界钳制、授权设置、预览/结果/汇总模型。 |
| `strategy.py` | 维护到期判定、VACUUM/WAL 阈值判断、后台服务动作筛选。 |
| `guard.py` | 数据目录解析、允许根校验、符号链接拒绝、登记 SQLite 存储白名单。 |
| `audit.py` | 追加式 JSONL 日志、SHA-256 哈希链校验、敏感键与文本脱敏、JSON/CSV 导出。 |
| `settings.py` | 在既有 `settings` 表持久化授权与策略；只读读取避免预览/服务产生写副作用；修复非法设置；服务状态文件。 |
| `preview.py` | 生成执行前告知清单：范围、预期效果、可逆性、当前估算；只读不写。 |
| `engine.py` | 统一执行入口：授权/确认校验、记录 `preview` 与 `execute` 审计、逐动作耗时与异常隔离。 |
| `db.py` | 自有 SQLite 维护：在线备份 → 完整性检查 → WAL checkpoint → 按阈值或手动强制 VACUUM。 |
| `prewarm.py` | 预热常驻符号验证 worker。 |
| `self_heal.py` | 调整判题 LRU 上限并裁剪、重置僵死 worker、修复非法优化器设置、检查主库可读。 |
| `experience.py` | 轻量流畅档：关闭动态背景/背景纹理/庆祝动效，开启减少动效；写入前记录回滚快照。 |
| `rollback.py` | 回滚快照持久化与一键回滚；只允许回滚白名单内的应用内设置。 |
| `platform_service.py` | 生成安装/移除计划（变更清单 + 命令 + 配置文件），显式确认后执行；状态查询。 |
| `service.py` | 后台服务单次执行入口与到期判定；供系统计划任务/定时器调用。 |
| `startup.py` | 应用启动接入：按授权在后台线程执行预热/自愈，不阻塞首屏。 |
| `cli.py` / `__main__.py` | 命令行：`status / preview / run / rollback / audit / service`。 |
| `mathcoach/ui/optimization.py` | 首次启动询问、设置页“运行优化（后台）”区块、预览/确认执行/回滚/服务管理/审计导出。 |
| `mathcoach/verify/symbolic.py`（改动） | 新增判题缓存上限动态配置、缓存大小/上限查询与 worker 存活查询。 |
| `scripts/launch_desktop.py`、`mathcoach/launcher.py`（改动） | 新增 `--optimize-service` 入口，使打包后的 exe 可被后台服务调用。 |

不引入任何新的第三方运行时依赖，全部基于 Python 标准库与现有依赖实现。

## 3. 四类优化动作

| 动作 | 作用范围 | 预期效果 | 可逆性 | 生效位置 |
|---|---|---|---|---|
| 自库维护（`db_maintenance`） | MathCoach 登记的 7 个 SQLite（主库 + steps/dialog/recall/kc/representation/scratch） | 备份、完整性检查、截断 WAL、回收空闲页；不删除任何学习数据行 | 数据保持不变；备份保留在 `optimization/backups/<run_id>/` | 应用手动、CLI、后台服务 |
| 启动与判题预热（`prewarm`） | 当前进程的符号验证 worker 与首屏耗时统计 | 首次表达式判题无需冷启动 sympy，降低首次作答等待 | 仅内存状态，重启即消失 | 应用启动、应用手动、CLI |
| 内存与进程自愈（`self_heal`） | 判题 LRU 上限、worker 连接池、优化器设置解析、主库可读性 | 限制缓存占用；僵死 worker 重置；修复非法设置；状态回到安全基线 | 缓存/worker 可重建；设置修复为合法默认值 | 应用启动、应用手动、CLI |
| 可逆体验优化（`experience`） | `dynamic_background_enabled`、`celebrations_enabled`、`reduce_motion`、`background_theme` | 关闭动态背景/背景纹理/庆祝动效并开启减少动效，减少合成开销 | 执行前记录原值，设置页一键回滚 | 应用手动、CLI（服务不自动调整体验） |

### 3.1 自库维护流程

1. 解析登记存储，校验路径与符号链接（`guard.ensure_managed_store`）；未通过直接失败且不修改。
2. 对每个已存在存储使用 SQLite 在线备份 API 写入 `optimization/backups/<run_id>/<name>.sqlite3`，并写 `manifest.json`（含 SHA-256、大小）；备份失败的存储不会被后续修改；整个备份阶段失败则中止维护。
3. 逐个执行 `PRAGMA integrity_check`；未通过或读取异常的存储跳过修改并记录失败。
4. 健康存储执行 `PRAGMA wal_checkpoint(TRUNCATE)`；再按策略决定 VACUUM：
   - 后台服务（`force=False`）：仅当空闲页字节数达到 `vacuum_min_reclaim_mb` 时 VACUUM；
   - 手动确认（`force=True`）：存在空闲页即 VACUUM。
5. 记录维护前后字节数与回收字节数；任何单库失败汇总为 `failed`，其余库继续处理，不吞掉失败。

### 3.2 自愈动作

- 调用 `configure_verdict_cache_limit(strategy.verdict_cache_max)` 调整上限并立即裁剪超出条目（钳制 16–8192，策略范围 64–4096）。
- 当 `symbolic_worker_ready()` 为真但 `symbolic_worker_alive()` 为假（僵死）时关闭连接池，下一次判题重新启动。
- 调用 `repair_optimization_settings()`：仅修复“已存在但非法”的优化器设置键（类型/越界/未知动作），不删除键。
- 只读检查主库是否可读；不可读会在结果中标记失败。

### 3.3 体验优化与回滚

- 轻量档目标值固定为：`dynamic_background_enabled=false`、`celebrations_enabled=false`、`reduce_motion=true`、`background_theme="none"`。
- 写入前先把每个键的“优化前生效值 → 新值”写入 `optimization/state/rollback.json`；写快照失败则不修改设置。
- 一键回滚倒序叠加所有未回滚记录，把每个键恢复为最早优化前取值；只写回白名单键，不删除记录文件（记录标记 `restored=true`）。
- 回滚仅针对优化器改过的应用内设置；数据库维护本身不改变数据，备份用于人工核验/恢复。

## 4. 策略参数

存储位置：主库 `settings` 表 `optimizer.strategy` JSON。修改入口：设置页表单、首次启动推荐策略、CLI 读取。所有数值在读取时钳制。

| 参数 | 默认值 | 范围 | 说明 |
|---|---|---|---|
| `interval_minutes` | 60 | 15–720 | 后台服务运行间隔（安装服务时写入系统任务/定时器）。 |
| `maintenance_min_interval_hours` | 24 | 1–720 | 两次成功自库维护的最小间隔。 |
| `wal_checkpoint_threshold_mb` | 8 | 1–1024 | WAL 阈值显示与策略参考。 |
| `vacuum_min_reclaim_mb` | 4 | 0–4096 | 后台自动维护执行 VACUUM 的最小可回收空闲空间；0 表示只要有空闲页就压缩。 |
| `verdict_cache_max` | 512 | 64–4096 | 判题 LRU 缓存上限；自愈时应用并裁剪。 |
| `warm_symbolic_on_startup` | true | 布尔 | 启动时后台预热符号 worker（需已授权 `prewarm`）。 |
| `auto_heal` | true | 布尔 | 启动时自动执行轻量自愈（需已授权 `self_heal`）。 |

后台服务的到期判定：最近一次成功（`result in {success, noop}`）的自库维护时间距当前超过最小间隔，或从未成功过，即到期；否则跳过且不写日志。

## 5. 授权与执行流程

### 5.1 首次启动询问

- 条件：`optimizer.first_prompt_done` 为 false。
- 三个选项：
  - **启用推荐策略**：`enabled=true`、授权全部 4 个动作；
  - **仅启用只读诊断**：`enabled=true`、不授权任何写动作（只能查看预览/审计，不会执行优化）；
  - **暂不启用**：`enabled=false`、无授权动作。
- 选择写入 `settings` 表并记录优化审计（`phase=first_run`）与既有审计日志（`optimizer_consent`），之后不再出现。
- 询问横幅渲染在主标签页之后，避免影响主流程控件的既有顺序。

### 5.2 执行前告知与确认

- 预览（`build_previews`）只读：展示每个动作的范围、预期效果、可逆性与当前估算（库大小/WAL/空闲页、worker 状态、缓存占用、待调整设置项）。
- 设置页：必须勾选“我已知晓上述优化范围与预期效果，确认立即执行已授权动作”后才能点击执行；未勾选按钮禁用。
- CLI：`run` 必须显式传入 `--confirm`。
- 后台服务：安装时已由用户确认系统变更；运行时按已保存授权自动执行到期维护（不再弹窗），每步写入审计。未授权/未启用时跳过。

### 5.3 引擎授权矩阵

| 情况 | 行为 | 审计结果 |
|---|---|---|
| 优化器未启用 | 不执行 | `unauthorized`，`authorized=false` |
| 动作未勾选授权 | 不执行 | `unauthorized`，`authorized=false` |
| 未确认（UI/CLI） | 不执行 | `skipped`，`authorized=true` |
| 未知动作 id | 不执行 | `failed`，`error_type=UnknownAction` |
| 已授权且已确认 | 执行动作 | 先写 `preview/prepared`，再写 `execute/<status>` |
| 单动作抛异常 | 隔离并继续其他动作 | `failed`，`error_type=<异常类名>` |

## 6. 后台服务生命周期

| 平台 | 后端 | 变更内容 | 卸载 |
|---|---|---|---|
| Windows | `windows-task` | `schtasks /Create /TN MathCoachOptimization /TR "<命令>" /SC MINUTE /MO <间隔> /F`（当前用户级，无需管理员） | `schtasks /Delete /TN MathCoachOptimization /F` |
| macOS | `macos-launchagent` | 写入 `~/Library/LaunchAgents/com.mathcoach.optimizer.plist`（`StartInterval=<间隔>*60`，`RunAtLoad=false`）并 `launchctl bootstrap gui/<uid> <plist>` | `launchctl bootout gui/<uid> <plist>`，再移除该 plist |
| Linux | `linux-systemd` | 写入 `~/.config/systemd/user/mathcoach-optimizer.service` 与 `.timer`（`OnUnitActiveSec=<间隔>min`），`systemctl --user daemon-reload` 与 `enable --now` | `systemctl --user disable --now`、`daemon-reload`，再移除两个单元文件 |
| 其他 | `unsupported` | 拒绝安装，提示可在应用内手动优化 | — |

服务调用的命令：

- 打包环境（PyInstaller）：`<MathCoach 可执行文件> --optimize-service --once --scheduled`
- 源码运行：`<python> <仓库>/scripts/launch_desktop.py --optimize-service --once --scheduled`
- 已安装包（无仓库脚本时）：`<python> -m mathcoach.optimization.service --once --scheduled`

`platform_service.py` 只生成计划（变更清单、配置文件内容、命令参数），由 `apply_plan` 在用户确认后执行；命令不经过 shell，参数以列表传递。安装失败不会写入“已安装”状态，并记录失败审计。状态文件位于 `optimization/state/service.json`；实际状态查询以平台配置是否存在/任务查询结果为准。

## 7. 应用接入点

- `app.py`：
  - `st.set_page_config` 后记录首屏计时起点 `_OPTIMIZER_BOOT_PERF`；
  - 会话初始化后首次运行调用 `maybe_run_startup_optimizer(elapsed)`：未启用立即返回；已授权时在守护线程内执行 `prewarm`/`self_heal` 并写入 `startup_ms` 指标，异常被吞掉不阻断主流程；
  - 主标签页之后渲染 `render_optimizer_first_run_prompt(...)`。
- `mathcoach/ui/settings.py`：在动效与专注音频设置后插入 `render_optimization_section(repository, consent)`。
- `mathcoach/verify/symbolic.py`：新增 `configure_verdict_cache_limit`、`verdict_cache_limit`、`verdict_cache_size`、`symbolic_worker_alive`；`_cache_put` 使用可变上限，默认仍为 `VERDICT_CACHE_MAX=512`。
- `scripts/launch_desktop.py` 与 `mathcoach/launcher.py`：识别 `--optimize-service` 并转交 `mathcoach.optimization.service.main`，其余参数原样传递。
- 打包：`pyproject.toml` 的 `include = ["mathcoach*", ...]` 自动包含 `mathcoach.optimization` 子包；PyInstaller 的 `--collect-submodules mathcoach` 自动收集；无需新增依赖或数据文件。

## 8. 测试映射

| 测试文件 | 覆盖内容 |
|---|---|
| `tests/test_optimization_core.py` | 策略钳制、动作归一化、设置读写/缺失默认/修复、路径守卫（越界、符号链接、非法运行标识、存储白名单）、审计哈希链与篡改检测、隐私脱敏、导出、回滚恢复最早原值、只读预览、到期与阈值策略。 |
| `tests/test_optimization_actions.py` | 备份 + 完整性 + 压缩保留数据与兄弟文件、备份失败中止、无库 noop、体验优化与回滚、未授权/未确认/未知动作、异常隔离、自愈裁剪缓存与重置僵死 worker、预热状态、启动授权门控与 `startup_ms`。 |
| `tests/test_optimization_service.py` | Windows/macOS/Linux 计划与命令、演练不落盘、假执行器应用与卸载、不支持平台、确认门控与审计、安装失败、服务到期调度、服务入口与 `launch_desktop.py --optimize-service` 子进程、CLI `preview/run/rollback/audit/service/status` 与退出码。 |
| `tests/test_optimization_ui.py` | 首次询问启用/暂不启用与持久化、设置页边界与预览渲染、确认后执行体验优化、一键回滚。 |

兼容性与实际运行结果见 [兼容性测试报告](compatibility-test-report.md)。

## 9. 已知限制

1. **真实系统服务注册未在自动化测试中执行**：测试通过注入假执行器验证计划、参数与文件内容；在 Windows/macOS/Linux 上真实注册任务/LaunchAgent/systemd 需要用户本机确认，不做自动化系统修改。
2. **预热收益为定性预期**：符号 worker 预热逻辑已通过 mock 验证调用与审计，未做跨机型毫秒级基准对比。
3. **体验优化在下次界面加载生效**：设置写入 SQLite 后，已打开的 Streamlit 会话在优化/回滚时同步当前会话缓存；后台服务不会修改体验设置。
4. **日志与备份不自动清理**：`optimization/audit.jsonl` 与 `optimization/backups/` 会随使用增长，需要用户按需手动归档或清理。
5. **VACUUM 受锁影响**：数据库被其他连接长时间占用时 VACUUM 可能失败，已记录为失败且不影响数据；下次维护会重试。
6. **Linux 需要可用的 systemd user 会话**；无 systemd 环境只能使用应用内手动优化或 CLI。
7. **macOS 后台服务仅在用户图形登录后由 launchd 调度**；不创建 LaunchDaemon，不常驻系统级。
