# 运行优化（后台）用户操作指引

适用版本：MathCoach 0.12.0 开发分支（Unreleased）  
适用平台：Windows x64、macOS、Linux（源码运行）

> 重要说明：运行优化只操作 MathCoach 自己的数据目录与设置，不会删除你的文件、不会读取其他应用数据、不会联网、不会收集或上传隐私。所有动作默认不启用，必须由你明确授权并确认。

## 1. 首次启动：一次询问

第一次打开新版本时，主界面底部会出现“是否启用本机后台优化？”卡片，包含三个选项：

| 选项 | 作用 |
|---|---|
| **启用推荐策略** | 启用优化器并授权四类动作：自库维护、启动/判题预热、内存与进程自愈、可逆体验优化。不会自动安装系统后台服务。 |
| **仅启用只读诊断** | 只允许查看优化计划与审计日志，不执行任何写操作；之后可在设置页再授权具体动作。 |
| **暂不启用** | 不启用优化器；之后仍可在“设置 → 运行优化（后台）”中开启。 |

无论选择哪项，都会记录到本机审计与设置中，之后不再重复询问。

## 2. 在设置页调整授权与策略

进入 **设置** 标签页，找到 **运行优化（后台）** 区块。

### 2.1 授权与动作开关

- 打开“启用本机优化”总开关。
- 按需勾选四个动作（每个动作下方展示范围、预期效果与可逆性）：
  - **自库维护（备份 + 压缩）**：只维护 MathCoach 的 SQLite 库，先备份再检查、截断 WAL 与回收空闲页。
  - **启动与判题预热**：应用启动时后台预热符号验证 worker，缩短首次表达式题等待。
  - **内存与进程自愈**：调整判题缓存上限、重置僵死 worker、修复非法优化器设置。
  - **可逆体验优化（轻量流畅档）**：关闭动态背景/背景纹理/庆祝动效并开启减少动效，下次界面加载生效。
- 修改后点击 **保存优化设置**。

### 2.2 策略参数说明

| 参数 | 默认 | 说明 |
|---|---|---|
| 后台运行间隔（分钟） | 60 | 安装后台服务后，系统多久调用一次优化器；15–720。 |
| 自库维护最小间隔（小时） | 24 | 两次成功维护之间的最短间隔；1–720。 |
| WAL 截断阈值（MB） | 8 | WAL 体积参考阈值；1–1024。 |
| VACUUM 最小回收空间（MB） | 4 | 后台自动维护只有空闲页达到该值才执行 VACUUM；0–4096。手动确认时只要存在空闲页就会压缩。 |
| 判题缓存上限（条） | 512 | 内存中判题结论 LRU 上限；64–4096；自愈时应用并裁剪。 |
| 启动时预热符号验证 worker | 开 | 需同时授权“启动与判题预热”。 |
| 启动时自动执行轻量自愈 | 开 | 需同时授权“内存与进程自愈”。 |

### 2.3 执行前查看计划并确认

- “优化计划与预期效果（执行前告知）”列出每个动作的范围、预期效果、可逆性与当前估算（库大小/WAL/可回收空闲页、worker 状态、缓存占用、待调整设置项）。预览过程不写任何文件。
- 在“立即执行”区域勾选 **我已知晓上述优化范围与预期效果，确认立即执行已授权动作**，再点击 **执行已授权优化**。
- 执行完成后，“最近一次执行结果”列出每个动作的状态与说明，详情写入审计日志。

## 3. 一键回滚

- 体验优化执行前会把被修改的 4 个设置原值记录到 `optimization/state/rollback.json`。
- 点击 **一键回滚优化改动** 会把这些设置恢复到优化前取值（多次优化时恢复到最早一次优化前的值），并写入回滚审计记录。
- 数据库维护不修改数据行，不需要回滚；修改前的备份保留在 `optimization/backups/<run_id>/`，供人工核验或恢复。
- 当前没有待回滚改动时按钮为禁用状态。

## 4. 后台服务（独立常驻，可选）

后台服务只负责按间隔执行到期的自库维护，使用当前用户级机制，**不需要管理员权限**，不写入系统级配置。安装前会展示完整变更清单与将执行的命令，必须勾选确认后才会执行。

### 4.1 Windows

- **变更**：在当前用户的任务计划程序中创建任务 `MathCoachOptimization`，每 N 分钟运行一次优化器。
- **安装**：设置页勾选确认后点击“安装后台服务”；或命令行 `python -m mathcoach.optimization service install --confirm`。
- **移除**：设置页“移除后台服务”；或命令行 `service remove --confirm`，等价于：

```powershell
schtasks /Delete /TN MathCoachOptimization /F
```

- 不会创建 Windows 系统服务、不写入开机启动注册表项。

### 4.2 macOS

- **变更**：写入 `~/Library/LaunchAgents/com.mathcoach.optimizer.plist` 并加载到当前用户图形会话（由 launchd 按间隔调度）。
- **安装**：设置页确认安装，或 `service install --confirm`。
- **移除**：设置页移除，或命令行 `service remove --confirm`；手动清理：

```bash
launchctl bootout gui/$(id -u) ~/Library/LaunchAgents/com.mathcoach.optimizer.plist
rm ~/Library/LaunchAgents/com.mathcoach.optimizer.plist
```

- 不使用 LaunchDaemon，不需要 root。

### 4.3 Linux

- **变更**：写入 `~/.config/systemd/user/mathcoach-optimizer.service` 与 `mathcoach-optimizer.timer`，通过 `systemctl --user` 启用定时器。
- **安装**：设置页确认安装，或 `service install --confirm`。
- **移除**：设置页移除，或 `service remove --confirm`；手动清理：

```bash
systemctl --user disable --now mathcoach-optimizer.timer
rm ~/.config/systemd/user/mathcoach-optimizer.service ~/.config/systemd/user/mathcoach-optimizer.timer
systemctl --user daemon-reload
```

- 不写入 `/etc/systemd`，不需要 root。无 systemd user 会话的环境请使用应用内手动优化或 CLI。

### 4.4 服务如何执行

- 系统任务调用优化器单次执行入口；优化器读取本机设置，只有已启用、已授权自库维护且距离上次成功维护超过最小间隔时才执行，否则直接跳过。
- 后台服务不会修改体验设置、不会弹窗、不会修改系统配置；每次执行写入审计日志。

## 5. 命令行使用

适用于源码运行、排查与批量审计：

```bash
# 查看授权、策略、后台服务与日志校验状态
python -m mathcoach.optimization status

# 预览优化范围与预期效果（只读）
python -m mathcoach.optimization preview

# 执行已授权动作（必须 --confirm；可用 --actions 指定子集）
python -m mathcoach.optimization run --actions db_maintenance,experience --confirm

# 一键回滚
python -m mathcoach.optimization rollback --confirm

# 查看 / 校验 / 导出审计日志
python -m mathcoach.optimization audit --limit 20
python -m mathcoach.optimization audit --verify
python -m mathcoach.optimization audit --format json --limit 0

# 后台服务预览（不加 --confirm 只展示变更清单，不执行）
python -m mathcoach.optimization service install
python -m mathcoach.optimization service install --confirm --interval 60
python -m mathcoach.optimization service status
python -m mathcoach.optimization service remove --confirm
```

退出码：`0` 成功/无需操作；`2` 缺少确认或用法错误；`3` 未授权/未启用；`1` 失败或日志校验失败。

> 使用 `MATHCOACH_DB` 环境变量可把数据目录指向其他位置，CLI 与桌面应用会使用同一份设置、日志与备份。

## 6. 审计日志与备份位置

| 内容 | 位置 |
|---|---|
| 优化审计日志（JSONL，可校验哈希链） | `<数据目录>/optimization/audit.jsonl` |
| 自库维护备份与清单 | `<数据目录>/optimization/backups/<run_id>/` |
| 回滚快照 | `<数据目录>/optimization/state/rollback.json` |
| 后台服务安装状态 | `<数据目录>/optimization/state/service.json` |

数据目录默认由系统用户数据目录决定（Windows 为 `%LOCALAPPDATA%`，macOS 为 `~/Library/Application Support`，Linux 为 `~/.local/share`，均位于 `mathcoach` 子目录）；可用环境变量 `MATHCOACH_DB` 覆盖。

在设置页“优化审计日志（本机）”中可查看最近 10 条、哈希链校验状态，并下载 JSON/CSV。

## 7. 常见问题

**Q：关闭“启用本机优化”后后台服务还会优化吗？**  
不会。服务每次运行都会读取设置，未启用或未授权时直接跳过。

**Q：为什么升级后首次启动没有看到询问？**  
只有 `optimizer.first_prompt_done` 为未完成时才会询问；如果选择过任意选项或曾在设置页保存，之后不再出现。

**Q：一键回滚会恢复数据库吗？**  
不会直接覆盖数据库。数据库维护不改变数据行，备份保留用于人工核验；回滚只恢复体验优化改过的设置并清理优化器内存状态。

**Q：备份和日志占空间怎么办？**  
优化器为了可审计性不自动删除任何备份或日志。可先关闭优化器后手动归档或删除 `optimization/backups/` 中不需要的旧目录；不建议删除 `audit.jsonl`，如要清理请先备份。

**Q：自库维护失败怎么办？**  
失败原因会写入审计日志与“最近一次执行结果”，通常是因为数据库被占用（VACUUM 需要独占锁）或数据文件损坏。失败不会删除或破坏数据；关闭占用程序后可重试。若完整性检查失败，请先通过备份目录核验数据并保留现场。

**Q：后台服务安装失败怎么办？**  
失败时不会标记已安装，也会记录失败审计。请确认系统命令（`schtasks` / `launchctl` / `systemctl --user`）可用；Windows 路径含空格时命令已自动加引号；Linux 无 systemd user 时请改用应用内手动优化。

**Q：游客模式可以使用吗？**  
可以查看与执行授权动作；优化设置、日志与体验调整写入本机 MathCoach 数据目录，但不涉及学习数据上传。游客模式下的学习数据仍仅保存在当前进程内存。

**Q：如何完全停用并清理？**  
在设置页移除后台服务、关闭“启用本机优化”并取消全部动作授权；如需清理本机优化器文件，手动删除 `<数据目录>/optimization/` 即可（该目录不属于学习数据）。

## 8. 相关文档

- [功能实现文档](implementation.md)
- [操作日志规范](audit-log-spec.md)
- [兼容性测试报告](compatibility-test-report.md)
