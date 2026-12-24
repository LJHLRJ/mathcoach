# 运行优化（后台）兼容性测试报告

测试日期：2026-12-24  
测试对象：MathCoach 运行优化模块（`mathcoach/optimization/`、`mathcoach/ui/optimization.py` 及接入点）  
相关文档：[功能实现文档](implementation.md) · [操作日志规范](audit-log-spec.md) · [用户操作指引](user-guide.md)

## 1. 结论摘要

- 优化模块全部基于 Python 标准库与现有依赖，未引入新依赖；打包配置通过 `include = ["mathcoach*", ...]` 与 PyInstaller `--collect-submodules mathcoach` 自动包含。
- 本机（Windows 11 x64 / Python 3.14.7 / pytest 9.2.0）定向测试：**36 passed, 1 skipped**（耗时 25.11s；跳过项为当前账户无创建符号链接权限的 `test_guard_rejects_symlink`）。
- Windows / macOS / Linux 三平台服务计划、命令、配置文件内容与卸载范围均由平台无关单测覆盖，通过注入假执行器验证，不在自动化测试中修改真实系统。
- 应用内首次询问、设置页预览、确认执行、一键回滚与审计导出已通过 Streamlit AppTest 验证；既有 AppTest 冒烟无回归。
- 全量回归：`MATHCOACH_CONTENT_STRICT=1 python -m pytest -q` 为 **1013 passed, 6 skipped**（耗时 338.60s），无失败与回归。
- GitHub Actions 验证：推送提交 `f1079ad` / `44fbc46` 后，`Tests`（run `51589044791`）全部 9 个 job success，其中 `optimization-compat` 在 `ubuntu-latest`、`windows-latest`、`macos-15-intel`（Python 3.12）均通过；`Visual regression`（run `51589044767`）通过。
- 未执行项（已在第 7 节列明）：macOS/Linux 本机真实运行、三平台真实注册系统后台服务、跨机型毫秒级性能基准、真机长时间稳定性观察。CI 新增 `optimization-compat` 三平台矩阵 job，待提交推送后在 GitHub Actions 上运行并回填结果。

## 2. 测试环境

### 2.1 本机实测环境

| 项目 | 值 |
|---|---|
| 操作系统 | Windows 11 x64（`Windows-11-10.0.26100-SP0`，NT 10.0.26100.0） |
| Python | 3.14.7（`.venv` 虚拟环境） |
| pytest | 9.2.0 |
| 运行方式 | 源码运行（`streamlit run app.py` / `python -m mathcoach.optimization`） |
| 数据目录 | 测试统一使用 `MATHCOACH_DB` 指向临时目录，不触碰真实用户数据 |

### 2.2 CI 兼容性矩阵（`.github/workflows/tests.yml`）

新增 job `optimization-compat`，Python 3.12，`fail-fast: false`，设置 `MATHCOACH_CONTENT_STRICT=1`，运行四个优化测试文件：

| 运行器 | 对应正式支持平台 | 覆盖重点 |
|---|---|---|
| `windows-latest` | Windows x64 桌面发行版 | 用户级计划任务计划与命令、路径分隔符、文件占用 |
| `macos-15-intel` | macOS 桌面发行版 | LaunchAgent plist 内容、`launchctl` 命令、家目录路径 |
| `ubuntu-latest` | Linux 源码运行 | systemd user 单元与 timer 内容、`systemctl --user` 命令 |

该 job 已在推送后实际运行通过：`Tests` run `51589044791` 中三个平台 job 结论均为 `success`；工作流 YAML 与 action 版本固定已通过 `tests/test_workflow_actions.py` 校验（2 passed）。wheel 冒烟步骤新增 `import mathcoach.optimization` 断言并通过。

## 3. 定向测试统计

执行命令：

```bash
MATHCOACH_CONTENT_STRICT=1 python -m pytest -q tests/test_optimization_core.py tests/test_optimization_actions.py tests/test_optimization_service.py tests/test_optimization_ui.py
```

结果：**36 passed, 1 skipped in 25.11s**（收集 37 项）。

| 测试文件 | 用例数 | 结果 | 覆盖内容 |
|---|---|---|---|
| `tests/test_optimization_core.py` | 11 | 10 passed, 1 skipped | 策略钳制、动作归一化、设置读写与非法修复、缺失库只读不建表、路径守卫（越界/非法 run_id/存储白名单/符号链接）、审计哈希链与篡改检测、脱敏、导出、回滚恢复最早值、只读预览、到期与阈值策略 |
| `tests/test_optimization_actions.py` | 10 | 10 passed | 自库备份 + 完整性 + 压缩且保留数据与兄弟文件、备份失败中止、无库 noop、体验轻量档与一键回滚、未启用/未授权/未确认/未知动作、异常隔离、自愈裁剪缓存与重置僵死 worker、预热 mock、启动授权门控与 `startup_ms` 记录 |
| `tests/test_optimization_service.py` | 12 | 12 passed | Windows/macOS/Linux 安装与卸载计划、命令列表与配置文件内容、演练不落盘、假执行器应用/卸载、仅删自身文件且保留兄弟文件、不支持平台、确认门控与审计、安装失败记录、服务到期调度与跳过不写日志、`service.main` 与 `launch_desktop.py --optimize-service` 子进程、CLI 全部子命令与退出码 |
| `tests/test_optimization_ui.py` | 4 | 4 passed | 首次询问启用推荐策略（持久化 + 审计 + 横幅消失）、暂不启用、设置页边界与预览渲染、勾选确认后执行体验优化 → 最近执行结果 → 一键回滚恢复原值并写审计 |

跳过项说明：`test_guard_rejects_symlink` 需要在临时目录创建符号链接；Windows 非管理员/未开启开发者模式时无该权限，测试按设计 `pytest.skip`，未实际验证符号链接拒绝分支。符号链接拒绝逻辑本身为 `Path.is_symlink()` 判定，代码路径在 macOS/Linux CI 上可执行。

既有回归抽查：

- `tests/test_app_smoke.py` + `tests/test_optimization_ui.py`：24 passed（确认首次询问横幅放在主标签页之后不改变既有控件索引）。
- `tests/test_workflow_actions.py`：2 passed。
- `tests/test_docs.py`：随全量回归执行。

## 4. 全量回归

执行命令：

```bash
MATHCOACH_CONTENT_STRICT=1 python -m pytest -q
```

结果：**1013 passed, 6 skipped in 338.60s (0:05:38)**（Windows 11 x64 / Python 3.14.7 / pytest 9.2.0）。6 项跳过均为测试自身条件跳过（含本次新增的符号链接创建权限 1 项与既有 5 项），无失败用例。

## 5. 跨平台兼容性验证

### 5.1 平台服务后端

| 平台 | 验证内容 | 验证方式 | 结果 |
|---|---|---|---|
| Windows（`win32`） | `schtasks /Create /TN MathCoachOptimization /SC MINUTE /MO N /F` 与 `/Delete` 参数列表，不经过 shell；用户级、无需管理员 | 单测构造计划 + 假执行器 + 状态文件与审计断言 | 通过 |
| macOS（`darwin`） | `~/Library/LaunchAgents/com.mathcoach.optimizer.plist` 内容（`StartInterval`、`RunAtLoad=false`、日志路径）与 `launchctl bootout/bootstrap gui/<uid>`；卸载仅移除自身 plist | 单测构造计划、演练不落盘、假执行器实际写入临时家目录后卸载，断言兄弟文件保留 | 通过 |
| Linux（`linux`） | `~/.config/systemd/user/mathcoach-optimizer.service` 与 `.timer` 内容、`systemctl --user daemon-reload`/`enable --now`/`disable --now`；卸载仅移除两个单元文件 | 单测构造计划、演练、假执行器应用与卸载，断言兄弟文件保留 | 通过 |
| 其他平台 | 返回 `unsupported`，拒绝安装，不执行任何命令 | 单测 | 通过 |

所有命令以参数列表传给 `subprocess`（`shell=False`），不拼接 shell 字符串；命令缺失（`FileNotFoundError`）或返回非零时记录失败且不写入“已安装”状态。

### 5.2 路径与文件编码

- 全部路径基于 `pathlib.Path`、`platformdirs` 与 `sys.platform`/`os.name` 判断，未硬编码 `/` 或盘符。
- 路径守卫对登记 SQLite（主库 + steps/dialog/recall/kc/representation/scratch）做解析后白名单比对，拒绝越界路径与符号链接；优化器写入范围仅限 `<数据目录>/optimization/`（备份、审计、状态）。
- 审计 JSONL 使用 UTF-8 与 `\n` 换行、`ensure_ascii=False`；配置单元/plist 使用 UTF-8/LF 写入，读回按 UTF-8。中文文案在 Windows 11 本机 AppTest 与命令行中正常显示。
- Windows 文件占用场景：数据库维护失败（`database is locked` 等 `OSError`/`sqlite3.Error`）被捕获并记录为 `failed`，不中断其他存储或应用主流程。

### 5.3 语法与依赖兼容

- 支持范围与项目一致：Python ≥ 3.11；本机 3.14.7 与 CI 3.12 均兼容，未使用 3.13/3.14 独有特性。
- 仅使用标准库（`sqlite3`、`json`、`hashlib`、`pathlib`、`subprocess`、`threading`、`datetime`、`csv`、`argparse` 等）与项目既有依赖（`streamlit`、`platformdirs`、`pytest`）。
- 修改的 `mathcoach/verify/symbolic.py` 保持默认缓存上限 512 与既有判题行为不变；`scripts/launch_desktop.py` 与 `mathcoach/launcher.py` 仅在检测到 `--optimize-service` 时转交服务入口，其余参数原样透传。

## 6. 合规红线与体验效果验证

### 6.1 合规红线

| 红线 | 验证证据 | 结果 |
|---|---|---|
| 不删除用户本地文件 | 自库维护单测断言维护后原有学习行（10 行）与同目录兄弟文件均存在；回滚不删除快照文件；卸载服务单测断言仅移除优化器自身 plist/单元文件、兄弟文件保留 | 通过 |
| 不未经授权修改系统配置 | `install_service`/`remove_service` 未确认时返回计划/拒绝，不调用执行器、不落盘；UI 按钮需勾选确认；CLI 需 `--confirm`；未授权/未启用动作只记录审计不执行 | 通过 |
| 不未经许可收集隐私数据 | 审计脱敏单测：`api_key`、`token`、`password` 等敏感键整值替换为 `[已脱敏]`，手机号/身份证/内网地址等文本脱敏；优化模块无网络请求代码 | 通过 |
| 不篡改其他应用数据 | 路径守卫单测：越界路径、非法 `run_id`、未登记 SQLite 均被拒绝；符号链接拒绝逻辑存在（Windows 跳过） | 通过（符号链接分支在 Windows 跳过） |
| 执行前告知与确认、可一键回滚 | 预览只读单测（无库时不创建文件/表）；UI 未确认不能执行；执行体验优化后一键回滚恢复最早原值并写 `rollback` 审计；回滚白名单外键拒绝 | 通过 |

### 6.2 体验提升实测与预期

| 场景 | 验证内容 | 实测结果 | 性质 |
|---|---|---|---|
| 资源占用优化（自库维护） | 临时目录构造含空闲页的测试库，执行备份 → 完整性检查 → checkpoint → VACUUM | 回收 380,928 字节；备份文件与 `manifest.json` 生成；10 行学习数据完整保留；审计哈希链 6 条校验通过 | 本机实测（临时数据） |
| 内存与进程自愈 | 缓存上限设为 64、预置 80 条缓存条目后执行自愈 | 缓存裁剪 16 条（80 → 64），上限生效；僵死 worker 场景调用关闭连接池（mock） | 单测实测 |
| 异常状态自动修复 | 写入非法优化器设置值与未知动作，执行自愈 | 4 个非法键被规范化为合法值，非优化器设置不受影响 | 单测实测 |
| 启动速度优化 | 应用启动钩子按授权在守护线程执行预热/自愈 | 链路与 `startup_ms` 指标记录已通过单测（注入 123ms 假值）；不阻塞首屏由线程模型保证 | 链路验证，无真实毫秒级对比基准 |
| 运行流畅度（体验轻量档） | 执行体验优化后关闭动态背景/背景纹理/庆祝动效并开启减少动效 | 设置写入与生效字段符合轻量档定义；回滚可恢复原值 | 单测与 AppTest 验证配置效果；未做帧率/CPU 基准 |

## 7. 未执行项与已知限制

1. **真实系统后台服务注册/卸载**：Windows 计划任务、macOS LaunchAgent、Linux systemd user timer 均未在本机真实创建（避免污染测试机与影响用户环境），通过计划生成、假执行器、状态文件与审计覆盖。用户首次在设置页或 CLI 确认安装时才会真正写入。
2. **macOS / Linux 本机运行**：当前仅有 Windows 11 实机；macOS 与 Linux 已通过 GitHub Actions `optimization-compat`（`macos-15-intel` / `ubuntu-latest`，Python 3.12）无头单元测试验证，但尚无真机交互与界面截图验证。
3. **符号链接拒绝分支**：Windows 测试账户无创建符号链接权限，该用例为 skipped；在 macOS/Linux CI 上可覆盖。
4. **性能基准**：未进行跨机型启动耗时、判题首次响应耗时、内存占用的前后对比基准；当前“预期效果”为基于实现机制的定性预期，后续可在 CI 或目标机型上用 `run` 审计中的 `startup_ms`、`duration_ms`、`freed_bytes` 指标持续采集。
5. **长时间稳定性**：未进行数天连续后台运行观察；到期调度、跳过不写日志、连续两次运行各自备份目录已由单测覆盖。
6. **数据库锁竞争**：应用正在写入或外部占用数据库时 VACUUM 可能失败，已按失败记录并跳过，等下次维护重试，不影响数据完整性。
7. **日志与备份不自动清理**：避免任何自动删除行为，长期使用后需用户按文档路径手动归档。

## 8. 复现方式

```bash
# 1. 安装依赖（Python >= 3.11）
python -m venv .venv
.venv\Scripts\activate          # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt

# 2. 定向测试（Windows PowerShell 设置环境变量）
$env:MATHCOACH_CONTENT_STRICT = "1"
python -m pytest -q tests/test_optimization_core.py tests/test_optimization_actions.py tests/test_optimization_service.py tests/test_optimization_ui.py

# 3. 全量回归
python -m pytest -q

# 4. 手动体验（使用临时数据目录，不触碰真实数据）
$env:MATHCOACH_DB = "$env:TEMP\mathcoach-opt-demo\mathcoach.sqlite3"
python -m mathcoach.optimization preview
python -m mathcoach.optimization run --confirm
python -m mathcoach.optimization audit --verify
```

CI 结果在 GitHub Actions 的 `tests` 工作流（run `51589044791`）与 `visual-regression` 工作流（run `51589044767`）查看，均通过。视觉回归首次运行（run `51587848619`）因本次新增的首次启动询问横幅与既有三态基线存在差异而失败；已在 `tests/test_visual_regression.py` 启动应用前预置 `optimizer.first_prompt_done=true` 隔离该横幅，三态截图恢复通过，询问流程仍由 `tests/test_optimization_ui.py` 的 AppTest 覆盖。
