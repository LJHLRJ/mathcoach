# MathCoach 系统运维文档

本文档面向部署与维护 MathCoach 的管理员，覆盖运行环境、目录与文件、环境变量、备份恢复、安全加固、性能与资源、升级兼容与故障排查。

## 1. 运行环境

- Python：`>=3.11`（`pyproject.toml` 声明支持 3.11–3.14；CI 使用 3.12，本机验证环境为 Windows 11 + Python 3.14.7）。
- 运行依赖：`streamlit>=1.59`、`plotly>=5`、`pydantic>=2.7`、`PyYAML>=6`、`openai>=1.30`、`sympy>=1.12`、`platformdirs>=4`、`cryptography>=42`。
- 可选依赖：`requirements-voice.txt`（本机语音转写）、`requirements-visual.txt`（视觉回归）、`requirements-mobile.txt`、`requirements-packaging.txt`。
- 支持平台：Windows、macOS、Linux；移动端通过最小 WebView 壳 + 局域网 HTTPS 访问（见 `mobile/README.md`）。

## 2. 启动与进程管理

```powershell
# 源码启动
.\.venv\Scripts\python.exe -m streamlit run app.py
# 安装包命令
mathcoach
# 移动端局域网 HTTPS（8443 终止 TLS，Streamlit 仅监听 127.0.0.1:8501）
python scripts/serve_mobile.py
```

- 应用为单进程 Streamlit 服务；首屏仅加载必要模块，页面与功能按需懒加载。
- 移动端 HTTPS 代理（`scripts/serve_mobile.py`）对文本类 HTTP 响应启用 gzip 压缩（按 `ETag + Content-Type + 长度` 做 128 条 / 32 MiB 有界内存缓存），保留 Streamlit 静态资源的 `immutable` 缓存头，支持 HTTP/1.1 keep-alive、请求体转发与 chunked 响应流式转发，WebSocket 等 `Upgrade` 连接保持原始双向转发；详见 [移动端适配说明文档](mobile/adaptation-guide.md)。
- 后台线程：符号验证 worker（常驻子进程池，按需预热）、优化器启动预热/自愈、安全自检（默认关闭，24 小时间隔）、本地模型下载（守护线程）与可选 LLM 调用线程（在途上限 8，单次预算 1.5 秒）。
- 停止应用即结束进程内后台线程；移动端后台轻量检查为壳工程可选能力，与 Python 进程无关。

## 3. 数据目录与文件清单

默认数据目录由 `platformdirs.user_data_dir("mathcoach")` 决定（Windows 通常为 `%LOCALAPPDATA%\mathcoach`，macOS 为 `~/Library/Application Support/mathcoach`，Linux 为 `~/.local/share/mathcoach`）。

| 文件/目录 | 用途 | 覆盖环境变量 |
|---|---|---|
| `mathcoach.sqlite3` | 主库：收据、错题、复习队列、掌握度、设置、会话快照、审计 | `MATHCOACH_DB` |
| `steps.sqlite3` | 分步判定运行记录 | `MATHCOACH_STEP_DB` |
| `dialog.sqlite3` | 追问事件与效果信号 | `MATHCOACH_DIALOG_DB` |
| `kc.sqlite3` | KC 影子掌握度 | `MATHCOACH_KC_DB` |
| `recall.sqlite3` | 相似题召回记录 | `MATHCOACH_RECALL_DB` |
| `representation.sqlite3` | 表示信号 | `MATHCOACH_REPRESENTATION_DB` |
| `scratch.sqlite3` | 草稿行为信号 | `MATHCOACH_SCRATCH_DB` |
| `study-signals.sqlite3` | 学习进度、存疑、AI 练习卷与提示/答疑事件 | `MATHCOACH_STUDY_DB` |
| `backups/*.mcbak` | 学习数据备份（可选加密） | 设置页/CLI 指定 |
| `optimization/audit.jsonl` | 运行优化追加式审计（哈希链） | 数据目录内固定 |
| `optimization/backups/`、`optimization/state/` | 优化器自库备份与回滚状态 | 数据目录内固定 |
| `local_models/state.json` | 离线本地模型状态（默认不存在） | `MATHCOACH_LOCAL_MODELS_STATE` |
| `models/` | 离线本地模型存储根目录（默认不存在） | `MATHCOACH_MODELS_DIR` |
| `~/.mathcoach/secrets.local` | 教学 AI 凭据（原子写入、权限加固） | — |
| `~/.mathcoach/analysis-secrets.local` | 分析 AI 凭据（独立开关） | — |

## 4. 环境变量

| 变量 | 默认值 | 说明 |
|---|---|---|
| `MATHCOACH_DB` | 平台数据目录 | 主库路径 |
| `MATHCOACH_*_DB` | 主库同目录 | 7 个旁路库路径（见上表） |
| `MATHCOACH_CONTENT_STRICT` | `0` | 设为 `1` 强制严格内容校验 |
| `MATHCOACH_SCHEDULER` | `fsrs` | 设为 `sm2` 切换简化调度 |
| `OPENAI_API_KEY` / `OPENAI_BASE_URL` / `MODEL` | 空 / 官方 / `gpt-4o-mini` | 教学 AI（在线增强） |
| `MATHCOACH_ANALYSIS_API_KEY` / `MATHCOACH_ANALYSIS_BASE_URL` / `MATHCOACH_ANALYSIS_MODEL` | 空 | 分析 AI（报告叙事/归因，独立于教学 AI） |
| `MATHCOACH_BACKUP_PASSPHRASE` | 空 | 备份 CLI 加密口令（不写入命令行参数） |
| `MATHCOACH_SECRETS_ENCRYPTION` | 空 | 设为 `dpapi` 在 Windows 加密凭据文件 |
| `MATHCOACH_LOCAL_MODELS_CATALOG` | 空 | 扩展模型清单路径（`os.pathsep` 分隔） |
| `MATHCOACH_LOCAL_MODELS_STATE` | 数据目录 | 本地模型状态文件 |
| `MATHCOACH_MODELS_DIR` | 数据目录 `models/` | 本地模型存储根目录 |
| `MATHCOACH_LOCAL_LLM_VERSION` | 空 | 显式开启本地模型接入的版本 ID（通常由设置页同步） |
| `MATHCOACH_LOCAL_MODEL_ENDPOINT` / `MATHCOACH_LOCAL_MODEL_TIMEOUT` / `MATHCOACH_LOCAL_MODEL_API_KEY` | 空 | HTTP 本地推理服务地址、超时与密钥 |
| `HF_ENDPOINT` / `HF_TOKEN` / `MATHCOACH_MODEL_TOKEN` | `https://huggingface.co` / 空 | 模型仓库镜像与只读访问令牌 |
| `MATHCOACH_WHISPER_MODEL` | `small` | 本机语音转写模型档位 |
| `MATHCOACH_SPEED_REFERENCE_S` 等 5 项 | 内置值 | KC 速度权重参数（参考用时、薄弱比、下限权重、最大时长、最小样本） |

## 5. 备份与恢复运维

- 日常备份：设置页“备份与恢复”生成 `.mcbak`，或 `python -m mathcoach.backup backup --output <path> [--encrypt]`。
- 校验：`python -m mathcoach.backup verify <file> [--encrypt]`（需要口令时自动读取 `MATHCOACH_BACKUP_PASSPHRASE`）。
- 恢复：先停止写入（关闭应用窗口）再执行 `python -m mathcoach.backup restore <file> --confirm`（可选 `--no-auto-backup`，不推荐）。
- 恢复机制：先校验归档成员 SHA-256、白名单、清单与主库 schema 兼容性；默认先创建 `-pre-restore` 备份；再对每个存储生成回滚快照并原子替换；任一存储失败时按逆序还原已改动/已移除数据库并返回错误。
- 演练建议：定期在隔离临时目录验证 `verify` 与 `restore`，确认 `.mcbak` 可读且 schema 不高于当前应用版本。

## 6. 安全加固清单

- 移动端局域网访问只通过 `scripts/serve_mobile.py` 的 HTTPS 8443，证书私钥 POSIX 0600、目录 0700、原子替换；代理不记录请求体、Cookie 或学习数据，上游固定为 `127.0.0.1`。
- 移动壳文件选择使用系统文档选择器，不新增存储权限：Android 仅 `setAllowContentAccess(true)` 读取所选 `content://` 文件且保持 `setAllowFileAccess(false)`；iOS 以 `asCopy: true` 复制到应用沙盒。移动壳仍不申请麦克风/相机权限。
- 本地凭据原子写入并收紧权限；日志与审计不记录 Token、作答原文或草稿内容。
- 输入注入由安全层拦截；判分与写操作红线不依赖模型；LLM 仅输出受校验措辞，超时/不合规自动回退。
- 可选加密备份（scrypt + AES-256-GCM）；口令只从环境变量读取。
- 后台风险自检（默认关闭）只检查 MathCoach 自有目录、SQLite 数据库、`.mcbak` 与密钥文件，结果仅供参考，不替代专业安全软件。
- 本地模型下载：只允许 `http/https/file` 协议，目标路径必须位于存储根目录内，文件名校验拒绝越界与绝对路径，支持 SHA-256 校验；下载临时目录与最终目录原子替换；状态文件并发写入带唯一临时文件、fsync 与 Windows 共享冲突重试。
- 界面错误文案不暴露异常类名与内部细节（连接测试诊断摘要除外，且自动脱敏 API Key）。

## 7. 性能与资源

- 首屏与设置页按需懒加载模块；知识点树、题库难度索引、先修关系与叙事线解析有进程内缓存。
- 仪表盘、周报与复习包复用同一轮只读快照（`RepositorySnapshot`，懒加载集合）；掌握度批量查询、收据按卡索引、周报单次错题读取、复习包定向收据卡片集合与到期计数。
- 优化器提供自库维护、预热、自愈与可逆体验轻量档，全部受授权与确认门控；可在设置页手动执行或回滚。
- 性能预算测试见 `tests/test_ui_latency.py`、`tests/test_data_performance.py`；基准脚本不在仓库内硬编码阈值。
- 本地模型体积较大时，建议把存储目录设置到独立磁盘（绝对路径、位于仓库之外、非符号链接、非磁盘根目录）。

## 8. 升级与兼容性

- 主库 schema 自动逐级迁移；恢复时拒绝主库 schema 高于当前应用的备份。
- 依赖变更记录在 `requirements.txt` 与 `pyproject.toml`；`cryptography` 同时用于加密备份与移动端证书。
- 升级前建议生成一次 `.mcbak`；升级后首次启动如遇内容严格校验失败，检查 `content/` 与 `MATHCOACH_CONTENT_STRICT`。
- 跨平台 CI 覆盖 Windows/macOS/Ubuntu 的测试、优化兼容与视觉回归；本地 Windows 视觉冒烟阈值较 CI 宽松，详见 `docs/ui-polish.md`。

## 9. 故障排查

| 类别 | 检查项 |
|---|---|
| 启动失败 | Python 版本、虚拟环境依赖、端口占用、数据目录可写；查看终端 traceback。 |
| 数据库占用/恢复失败 | 关闭其他占用进程后重试；确认磁盘空间；失败时数据已自动回滚，可用 `-pre-restore` 备份重试。 |
| 内容校验失败 | 运行 `MATHCOACH_CONTENT_STRICT=1 python -m pytest -q tests/test_content_validator.py tests/test_prerequisites_validation.py`，按报错修正 YAML。 |
| 优化器未执行 | 检查首次授权、动作勾选与手动确认；查看设置页“优化审计日志”哈希链校验。 |
| 安全自检无报告 | 确认开关、是否满 24 小时；手动点击“立即执行本应用自检”；查看 `security_self_check_last_report` 设置项。 |
| 本地模型下载失败 | 检查网络/镜像（`HF_ENDPOINT`）、许可证令牌（`HF_TOKEN`）、磁盘空间与文件 SHA-256；查看任务错误提示。 |
| 性能异常 | 检查数据量（收据/错题/掌握度历史）、是否启用大量动效、磁盘可用空间；可执行优化器自库维护并重启应用。 |
