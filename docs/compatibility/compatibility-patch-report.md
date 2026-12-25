# MathCoach 兼容性扫描、补丁开发与测试报告

日期：2026-12-25  
审查基线：`1c20b2a`（v0.12.0 后 Unreleased 分支）  
配套文档：[系统资产台账](asset-ledger.md) · [部署操作指引](deployment-guide.md) · [全量代码审查报告](../project-audit-report.md)

## 1. 扫描范围与方法

### 1.1 对象

- 已发行版本：21 个正式标签（`v0.1.0`–`v0.13.0`）的数据库 schema、快照格式、设置与导出兼容性；本轮补丁已随 v0.13.0 发布。
- 运行系统：Windows x64 桌面、macOS 桌面、Linux 源码/服务端、Web 本地浏览器、Android WebView 壳、iOS WKWebView 壳、移动端 HTTPS 代理、可选后台优化服务、可选 AI/语音扩展。
- 文件范围：工作区 793 个文件（Python 394、YAML 66、XML 13、JSON 4、TOML 2、Plist 1、其它资源/文档 313）。

### 1.2 执行的检查

| 检查项 | 方法 / 命令 | 结果 |
|---|---|---|
| Python 3.11 语法兼容 | 全仓 `.py` 以 `ast.parse(..., feature_version=(3, 11))` 解析 | 0 失败（394 个文件全部通过；3.12+ 语法/typing 特性 0 处） |
| 非 UTF-8 文件读写 | AST 扫描 `open/read_text/write_text` 的 `encoding` 参数 | 运行时代码全部显式 UTF-8；仅二进制/测试/图片脚本命中反例（`optimization/db.py` 为 `"rb"`，`build_brand_icons.py` 为 PIL `Image.open`） |
| 平台相关 API | 检索 `os.getuid/setsid/start_new_session/signal/fcntl/msvcrt/os.startfile` 等 | 仅 `platform_service.py` 对 `os.getuid` 做 `hasattr` 防护；其余无裸平台假设 |
| 依赖与下界 | 对照 `pyproject.toml`、`requirements*.txt` 与本机实际安装版本；下载 Streamlit 1.59.0 wheel 静态核对关键 API 签名 | 见第 4 节；下界 API 均存在 |
| 数据库跨版本 | 比对 20 个标签的建表/迁移语句；构造 v1/v2/v3 旧库验证迁移；损坏/未来版本号测试 | 历史迁移路径完整；本轮补强损坏版本号容错 |
| 会话快照跨版本 | 核对主小测 `version=2`、每日挑战 `version=1` 校验与失败清理 | 版本不符/题目缺失/过期均安全丢弃 |
| 移动壳 API 级别 | Android Java/Manifest/Gradle 与 iOS Swift/Info.plist 逐项核对 `minSdk 26`/`iOS 14.0` 与 `#available` 守卫 | 未发现越级 API；见第 3.2 节说明 |
| 安装与发布配置 | 核对 Inno Setup、macOS DMG 脚本、`build_desktop.py`、release/tests/visual/mobile 工作流 | 发现并修复安装器最低系统版本缺失 |
| CLI/脚本编码鲁棒性 | 以 `PYTHONIOENCODING=cp1252 PYTHONUTF8=0` + 管道重定向运行各入口 `--help` | 修复前 4 个入口均 `UnicodeEncodeError`；修复后全部退出码 0 |
| 桌面启动健康检查 | 本地 HTTP 服务 + 失效 `HTTP_PROXY` 调用 `wait_for_health` | 修复前 3 秒超时；修复后直连成功 |
| 移动 HTTPS 证书 | `cryptography` 生成 CA/服务器证书，校验 SAN/有效期/签发链/私钥匹配，并执行真实 TLS 1.2+ 握手 | 修复前存在旧 CA 链/离线 IP 缺陷；修复后测试通过 |
| 全量回归 | `MATHCOACH_CONTENT_STRICT=1 python -m pytest -q` | **1122 passed, 6 skipped in 295.12s** |
| 构建与打包 | `gradlew.bat assembleDebug --offline`（Android）；`python scripts/build_desktop.py --dry-run` | Android 构建退出码 0；桌面命令参数生成正常 |
| 性能抽样 | 本机 Windows 11 / Python 3.14.7 测量内容加载、判题、AI 生成/批改/提示、汇总与导入耗时 | 见第 5 节；原有延迟测试 `test_ui_latency.py`/`test_mastery_speed.py` 14 passed |

## 2. 识别的问题与适配补丁

### COMP-01 非 UTF-8 控制台/重定向下中文输出崩溃（Windows cp1252、CI/计划任务重定向）

- **位置**：`scripts/serve_mobile.py`、`scripts/collect_android_bg_metrics.py`、`scripts/build_brand_icons.py`、`mathcoach/optimization/cli.py`、`mathcoach/optimization/service.py`、`mathcoach/launcher.py`。
- **根因**：Python 在 Windows 非 UTF-8 代码页或管道重定向时按 locale 编码输出；这些入口直接 `print`/argparse 输出中文，触发 `UnicodeEncodeError: 'charmap' codec can't encode characters`。`scripts/launch_desktop.py` 与 `scripts/build_desktop.py` 已有 UTF-8 重配置，其余入口遗漏。
- **影响**：`python -m mathcoach.optimization --help/status/preview`、后台服务计划任务日志、移动 HTTPS 启动提示、Android 采集与图标脚本在非 UTF-8 重定向下直接崩溃（退出码 1），计划任务失败且无有效输出。
- **修复**：将 UTF-8 标准流重配置统一抽取为 `mathcoach/console.py::configure_utf8_stdio()`（对 `sys.stdout/stderr` 的 `reconfigure(encoding="utf-8")` 做能力检测与异常保护），8 个包入口与脚本入口（含既有 `launch_desktop.py`、`build_desktop.py`）在 `main()` 最前统一复用；不改动业务输出内容。
- **验证**：`tests/test_compatibility_patches.py::test_cli_help_output_works_under_non_utf8_locale`（4 个入口参数化，cp1252 + 重定向），全部退出码 0 且输出非空；修复前实测 4 个入口均失败。

### COMP-02 配置系统代理时桌面健康检查超时（Windows / macOS / Linux）

- **位置**：`scripts/launch_desktop.py` `wait_for_health`。
- **根因**：使用 `urllib.request.urlopen` 默认 opener，会读取 `HTTP_PROXY/HTTPS_PROXY` 等环境变量，将 `http://127.0.0.1:<port>/_stcore/health` 请求转发给代理；企业代理环境下回环地址被代理拒绝或超时。
- **影响**：本地 Streamlit 实际已启动，但启动器等待 40 秒后报“Streamlit 服务启动超时”，原生窗口无法打开（白屏/启动失败）。
- **修复**：使用 `urllib.request.build_opener(urllib.request.ProxyHandler({}))` 直连回环健康检查；其余功能（应用内更新检查）仍遵循系统代理，行为不变。
- **验证**：`test_desktop_health_check_bypasses_http_proxy`（设置失效代理指向 `127.0.0.1:9`，本地 HTTP 200 服务，修复前 `TimeoutError`，修复后成功返回）。

### COMP-03 离线局域网/多网卡下 HTTPS 地址探测与证书 SAN 覆盖不足

- **位置**：`scripts/serve_mobile.py` `lan_ip()`、`main()`。
- **根因**：`lan_ip()` 仅通过 UDP 连接 `8.8.8.8:80` 做路由探测；在无默认路由的隔离局域网中 `connect` 抛 `OSError` 后直接回退 `127.0.0.1`，证书 SAN 也只含 `localhost/127.0.0.1/10.0.2.2/127.0.0.1`，手机无法通过打印地址或局域网 IP 连接；多网卡/VPN 场景无法把其他网段 IP 或主机名写入 SAN。
- **影响**：离线教室/实验室网络下移动壳连接失败；多网卡机器需手动替换服务器地址且证书不覆盖导致 TLS 校验失败。
- **修复**：
  1. 新增 `_candidate_lan_ips()`：保留路由探测为主，失败时回退 `socket.getaddrinfo(socket.gethostname())` 的非回环/非链路本地 IPv4；`lan_ip()` 无候选时仍回退 `127.0.0.1`（向后兼容）。
  2. 新增 CLI `--extra-host HOST`（可重复），校验主机名/IP 合法性后加入证书 SAN 并打印对应访问地址；非法值在写证书前返回 2。
- **验证**：`test_lan_ip_falls_back_to_hostname_when_offline`、`test_lan_ip_falls_back_to_loopback_when_no_network`、`test_extra_host_validation_and_invalid_cli_host`、`test_ensure_certificates_expands_san_for_extra_hosts`。

### COMP-04 本地 CA/服务器证书链不一致、过期或损坏导致移动端 TLS 失败

- **位置**：`scripts/serve_mobile.py` `ensure_certificates`、`_server_cert_usable` 等。
- **根因**：旧逻辑只检查服务器证书是否存在、SAN 是否覆盖当前主机、是否未过期；未校验服务器证书是否由**当前** CA 私钥签发、私钥是否与证书匹配、CA 是否过期/尚未生效。当 `ca.key/ca.crt` 被删除后重建（脚本会生成新 CA），旧 `server.crt` 仍覆盖主机且未过期，被误认为可用，导致信任新 `ca.crt` 的手机握手失败；CA 文件损坏时启动抛异常；服务器证书尚未生效时也未处理。
- **影响**：移动端出现无法建立安全连接/证书不受信任，且仅重启脚本无法自愈。
- **修复**：
  - 新增 `_cert_window_ok`（同时检查 `not_valid_before` 与 `not_valid_after`，兼容 cryptography 42+ 与旧属性回退）、`_server_cert_signed_by_ca`（RSA PKCS1v15 验签）、`_key_matches_cert`（公钥 DER 比对）、`_server_cert_usable`（覆盖 + 有效期 + 当前 CA 签发 + 私钥匹配）。
  - `ensure_certificates` 加载 CA 失败或 CA 无效/与私钥不匹配时重建 CA，并强制重签服务器证书；CA 重建后旧服务器证书因验签失败自动刷新。
  - 保留 `_server_cert_covers` 原签名供兼容调用，内部复用有效期校验。
- **验证**：`test_ensure_certificates_recovers_when_ca_is_replaced_or_corrupted`、`test_https_certificates_cover_hosts_and_handshake`（仅信任生成 CA 的真实 TLS 1.2+ 握手与 `127.0.0.1` IP SAN 校验）、`test_certificate_validity_window_checks_both_bounds`。
- **部署注意**：CA 被重建后，手机需重新安装并完全信任新的 `mobile/certs/ca.crt`（见部署指引）。

### COMP-05 本地化系统命令输出解码异常导致后台服务安装/状态崩溃

- **位置**：`mathcoach/optimization/platform_service.py` `_default_runner`。
- **根因**：`subprocess.run(..., text=True)` 使用 locale 编码严格解码；`schtasks/launchctl/systemctl` 在部分系统/语言环境输出非当前代码页字节时抛 `UnicodeDecodeError`（`ValueError` 子类，不在 `OSError/SubprocessError` 捕获范围），会中断 `apply_plan`/`service_status`。
- **影响**：后台服务安装、移除或状态查询在特定系统语言/代码页下异常退出，设置页报错。
- **修复**：`subprocess.run` 增加 `errors="replace"`（保持默认 locale 编码与既有输出语义，仅替换不可解码字节）。
- **验证**：`test_default_service_runner_replaces_undecodable_output`（子进程输出 `b"ok\x81\xff"`，修复前在 UTF-8/cp1252 下抛 `UnicodeDecodeError`，修复后正常返回）。

### COMP-06 `schema_version` 记录损坏/非数值时出现非预期异常

- **位置**：`mathcoach/memory/sqlite_repo.py` `_create_schema`。
- **根因**：直接比较 `row["version"] < SCHEMA_VERSION`；若 `schema_version` 表被人工修改、旧实验版本或磁盘损坏写入非数值/布尔/负值，会抛 `TypeError` 或落入迁移索引错误，而不是可读的 `RuntimeError`；`ui/first_run.py` 仅将 `RuntimeError` 转换为“数据库版本可能高于当前应用版本”的面向用户提示。
- **影响**：损坏数据库启动时显示原始 traceback，用户无法获得可操作提示。
- **修复**：新增 `_parse_schema_version`，仅接受整数或数字字符串且 `>=1`，其余抛 `RuntimeError("数据库版本记录无效：...")`；高于 `SCHEMA_VERSION` 继续沿用原有“数据库版本 N 高于当前版本 M”提示；迁移顺序与正常历史库行为不变。
- **验证**：`test_corrupted_schema_version_raises_clean_runtime_error`、`test_corrupted_schema_version_maps_to_first_run_error`、`test_newer_schema_version_is_rejected`、`test_legacy_v2_database_migrates_and_preserves_learning_data`。

### COMP-07 旧 WebKit（iOS 14.0–14.4）不支持 CSS `inset` 导致庆祝 iframe 定位退化

- **位置**：`mathcoach/ui/motion.py` `CELEBRATION_IFRAME`。
- **根因**：庆祝 iframe 内联样式仅使用 `position:fixed; inset:0;`；`inset` 简写在 Safari 14.1/iOS 14.5 才完整支持，旧版 WKWebView 会忽略该声明，固定元素缺少四边偏移。
- **影响**：iOS 14.0–14.4 设备上庆祝动效覆盖层位置/尺寸异常（不影响核心答题流程）。
- **修复**：在 `inset:0` 前补充 `top:0;left:0;right:0;bottom:0;` 传统偏移回退，现代浏览器行为不变。
- **验证**：`test_celebration_iframe_has_legacy_offset_fallback`；既有 `test_motion_celebration.py` 通过。

### COMP-08 Windows 安装器未声明最低支持系统版本

- **位置**：`scripts/installer/MathCoach.iss`。
- **根因**：安装器未设置 `MinVersion`，理论上可在 Windows 7/8.1 安装；而应用运行依赖 Python 3.12 + Edge WebView2 Runtime，官方仅支持 Windows 10/11 x64（文档与打包方案一致）。
- **影响**：不合规安装到不受支持系统后出现无法启动/缺少 WebView2 等难以诊断的问题。
- **修复**：新增 `MinVersion=10.0`（及注释说明运行时要求）。
- **验证**：`test_windows_installer_declares_minimum_windows_version`；`test_installer_config.py` 通过。

### COMP-09 包元数据未声明已验证的 Python 3.13/3.14

- **位置**：`pyproject.toml` classifiers。
- **根因**：CI 已在 Ubuntu Python 3.13/3.14 运行全量测试，但元数据仅声明 3.11/3.12，导致打包索引/工具对 3.13/3.14 环境展示不准确。
- **修复**：追加 `Programming Language :: Python :: 3.13` 与 `3.14` 分类器（`requires-python` 保持 `>=3.11`，不改变安装约束）。
- **验证**：`tests/test_packaging.py`、`tests/test_docs.py` 通过。

## 3. 已核查的兼容项（无需补丁或已由现有机制覆盖）

### 3.1 依赖与运行时

- **Python 3.11–3.14**：全仓按 3.11 语法解析 0 失败；CI `Tests` 在 Ubuntu 3.11/3.12/3.13/3.14 与 Windows 3.12 全量通过（历史 run `51782649450` / `51782649514`，commit `1c20b2a`）。
- **Streamlit 下界 1.59**：从 PyPI 下载 `streamlit==1.59.0` wheel 静态核对代码使用的全部关键 API 参数（`st.tabs(tabs, default, key, on_change)`、`st.plotly_chart(width=)`、`st.container(border, key)`、`st.skeleton(height)`、`st.form(enter_to_submit, border)`、`st.button/form_submit_button(icon)`、`st.toggle/multiselect/number_input/selectbox/radio/text_input` 等）均存在；CI 视觉回归以固定 `streamlit==1.59.0` 通过三态截图。本机 1.67.0 下全量通过。
- **可选依赖**：`cryptography` 仅移动 HTTPS 证书生成需要，缺失时脚本给出安装提示，不影响桌面/Web；`faster-whisper` 未安装时 `voice_available()` 返回 False 隐藏入口；`openai` 无 Key 时使用离线模板；打包依赖不进入运行 requirements。
- **依赖版本声明一致性**：`pyproject.toml` 与 `requirements.txt` 运行依赖完全对应（`plotly` 自 v0.7.2 起补齐）；wheel 冒烟由 CI 覆盖。

### 3.2 平台与移动壳

- **Windows/macOS/Linux**：路径读写全部使用 `pathlib`/显式 UTF-8；数据目录由 `platformdirs` 决定；后台服务按平台分别生成 `schtasks`/LaunchAgent plist/systemd user unit，`os.getuid` 有 `hasattr` 防护；Linux 原生窗口限制已有文档化规避（源码运行或 `--streamlit-server`）。
- **Android 壳**：`minSdk 26` / `targetSdk 35` / `compileSdk 35`、JDK 17、AGP 8.7.3、Gradle 8.13；使用的 `shouldOverrideUrlLoading(WebResourceRequest)`（API 24+）、`onReceivedError(WebResourceRequest)`（API 23+）、`getPendingJob`（API 24+）、`JobScheduler.setPeriodic/setPrefetch`（API 21+）均不高于 minSdk；Android 15 强制边到边通过 `windowOptOutEdgeToEdgeEnforcement=true` 显式退出（targetSdk 35 有效）；release 仅信任系统 CA、debug 才信任用户 CA；本轮离线重新 `assembleDebug` 构建通过（退出码 0）。
- **iOS 壳**：部署目标 iOS 14.0；`WKDownload`（iOS 14.5+）使用 `@available(iOS 14.5, *)` 与 `#available(iOS 14.5, *)` 守卫；`pauseAllMediaPlayback` 使用 `#available(iOS 15.0, *)`；`BGTaskScheduler`/`BGAppRefreshTask`（iOS 13+）满足 14.0；ATS 使用系统默认（无 `NSAppTransportSecurity` 放行），本地网络用途说明存在；CI `macos-15-intel` 模拟器 Debug 构建通过。
- **浏览器 CSS/JS**：全仓仅 `theme.py`/`motion.py` 各 1 处 `:has(style)`（仅隐藏空样式占位块，旧浏览器降级为无隐藏，不影响功能）；未使用 `backdrop-filter`/`aspect-ratio`/`color-mix`/`@container`/`dvh`/`structuredClone` 等高风险特性；`motion.py` 内联 shader JS 使用 ES5/ES6 基础语法且带 reduced-motion 保护。

### 3.3 数据与接口

- **主库迁移**：v1→v2（SM-2 三列）、v2→v3（FSRS 四列）、v3→v5（`mastery`/`active_session`）既有测试通过；`mastery_history` 增量创建与回填在每次打开幂等；本轮新增 **旧版 v2 完整学习库**（含收据/错题/复习队列）升级后通过 API 读取与掌握度历史写入测试。
- **会话快照**：主小测 `version=2`、每日挑战/挑战赛 `version=1`；字段缺失/类型非法/题目不存在/过期（24h）/版本不符均返回失败并清理快照，不崩溃、不串题；既有 `test_session_persist.py` 覆盖刷新恢复、过期与收尾清理。
- **设置与导出**：`AppSettings.from_mapping` 对旧版/非法值回落默认；设置导出仅含白名单字段；导出包为稳定文本格式（Markdown + Anki TSV），无二进制格式版本问题。
- **移动 HTTPS 接口**：Streamlit 仅监听 `127.0.0.1:8501`；TLS 最低 1.2；服务器证书 RSA 2048、SHA-256、有效期 397 天、SAN 覆盖 `localhost`/`127.0.0.1`/`10.0.2.2`/局域网 IP/额外主机，满足 Android 8+ 与 iOS 14+ ATS 对 TLS 1.2+/SHA-256/有效期要求；CA 有效期 10 年且 `path_length=0`。
- **更新检查**：仅用户点击触发，3 秒超时，校验 `html_url` 必须为官方仓库前缀，异常转为可读错误，不影响离线使用。

## 4. 补丁修改文件清单

| 文件 | 对应问题 | 修改摘要 |
|---|---|---|
| `scripts/serve_mobile.py` | COMP-01/03/04 | UTF-8 stdio；局域网 IP 候选回退；`--extra-host` 校验；证书有效期/签发链/私钥匹配校验与 CA 失效自动重建 |
| `scripts/collect_android_bg_metrics.py` | COMP-01 | UTF-8 stdio |
| `scripts/build_brand_icons.py` | COMP-01 | UTF-8 stdio（新增 `import sys`） |
| `mathcoach/optimization/cli.py` | COMP-01 | UTF-8 stdio |
| `mathcoach/optimization/service.py` | COMP-01 | UTF-8 stdio |
| `mathcoach/launcher.py` | COMP-01 | UTF-8 stdio |
| `scripts/launch_desktop.py` | COMP-02 | 本地健康检查使用无代理 opener |
| `mathcoach/optimization/platform_service.py` | COMP-05 | `subprocess.run` 增加 `errors="replace"` |
| `mathcoach/memory/sqlite_repo.py` | COMP-06 | `_parse_schema_version` 容错与可读错误 |
| `mathcoach/ui/motion.py` | COMP-07 | 庆祝 iframe 增加 `top/left/right/bottom` 回退 |
| `scripts/installer/MathCoach.iss` | COMP-08 | `MinVersion=10.0` |
| `pyproject.toml` | COMP-09 | 追加 Python 3.13/3.14 classifiers |
| `tests/test_compatibility_patches.py` | 全部 | 新增 19 个兼容性回归测试（见第 5 节） |
| `docs/compatibility/*.md`、`README.md`、`mobile/README.md`、`CHANGELOG.md` | 交付物 | 台账、补丁报告、部署指引与索引更新 |

## 5. 测试报告

### 5.1 新增专项测试（`tests/test_compatibility_patches.py`，19 项）

- 控制台编码（4 项参数化）：`serve_mobile.py --help`、`collect_android_bg_metrics.py --help`、`python -m mathcoach.optimization --help`、`optimization.service --help`，在 `PYTHONIOENCODING=cp1252` + `PYTHONUTF8=0` + 管道重定向下退出码 0。
- 桌面启动：代理环境变量下 `wait_for_health` 直连本地 200 服务成功。
- 服务运行器：不可解码字节输出不抛异常。
- 数据库版本：损坏 `schema_version` 抛可读 `RuntimeError` 并转换为 `FirstRunError`；未来版本被拒绝；v2 完整旧库迁移到 v5 且收据/错题/复习项/掌握度历史可用。
- 移动端 HTTPS：离线回退主机名局域网 IP、完全无网回退回环、`--extra-host` 校验与非法 CLI 参数、证书 SAN/信任链/TLS 1.2+ 握手、CA 缺失/损坏自动重建、额外主机 SAN 扩展、有效期上下界。
- 旧 WebKit：庆祝 iframe 传统偏移回退。
- 安装器：`MinVersion=10.0`。

### 5.2 执行结果（Windows 11 x64 10.0.26100 / Python 3.14.7 / pytest 9.2.0）

| 范围 | 结果 |
|---|---|
| 新增兼容性专项 `tests/test_compatibility_patches.py` | **19 passed**（15.58s） |
| 关联定向回归（兼容性、庆祝动效、安装器、打包、优化服务/核心、记忆迁移 v1–v5、首次启动、移动后台、文档、构建参数、主题常量） | **97 passed, 1 skipped**（37.07s；跳过项为期望的符号链接权限用例） |
| 延迟相关 `tests/test_ui_latency.py`、`tests/test_mastery_speed.py` | **14 passed**（17.81s） |
| 全量回归 `MATHCOACH_CONTENT_STRICT=1 python -m pytest -q` | **1122 passed, 6 skipped in 295.12s**（基线 1103 passed → 新增 19 项全部通过，无回归） |
| `python -m compileall -q app.py mathcoach tests scripts` | 通过 |
| Ruff 定向规则 `F401,F541,RUF059,PIE810,PLW1510,FURB162` | `All checks passed!` |
| Android `gradlew.bat assembleDebug --offline` | 退出码 0（debug APK 构建通过） |
| `python scripts/build_desktop.py --dry-run` | 通过（命令含 `--add-data app.py;.`、`content;content`、`static;static`） |
| 既有 CI 矩阵（commit `1c20b2a`） | `Tests` run `51782649450` success（Ubuntu 3.11–3.14、Windows 3.12、优化兼容三平台、wheel 冒烟）；`Visual regression` run `51782649514` success（Streamlit 1.59.0） |
| 本次兼容性补丁 CI（commit `f6b9c7a`，2026-12-25） | `Tests` run `51786327420` **success**（9 项 job 全通过）；`Visual regression` run `51786327397` **success**；`Build mobile shells` run `51786327437` **success**（因 `mobile/README.md` 变更触发，Android 与 iOS 壳构建均通过） |

### 5.3 跨版本数据交互校验矩阵

| 场景 | 构造 | 结果 |
|---|---|---|
| v1 库（无 SM-2 列）→ 当前 | 既有 `test_memory_migration.py` | 迁移至 v5，默认列补齐，记录保留 |
| v2 库（无 FSRS 列）→ 当前 | 既有 `test_memory_migration_v3.py` + 本轮完整数据用例 | 迁移至 v5，收据/错题/复习队列保留 |
| v3 库（无 mastery/active_session）→ 当前 | 既有 `test_mastery_migration.py` | 建表并保留错题 |
| v5 库（无 mastery_history）→ 当前 | 增量表回填用例 | 幂等创建并由 mastery 回填历史 |
| 未来版本库（v6+）→ 当前 | 本轮用例 | 拒绝并提示“高于当前版本”，不破坏数据 |
| 损坏版本记录 | 本轮用例 | `RuntimeError` → `FirstRunError` 可读提示 |
| 主小测快照 v1/损坏 → 当前 | `SessionEngine.restore` 版本校验 | 返回 False，调用方丢弃重建，不崩溃 |
| 每日挑战/挑战赛旧版/缺题快照 | `daily_state_from_snapshot` 校验 | 返回 None，清理快照并新建 |

### 5.4 跨系统接口连通性与性能表现

**连通性**：
- 本地 CA → 服务器证书链：签发、SAN（IP/DNS）、私钥匹配、TLS 1.2+ 握手全部由自动化测试覆盖。
- HTTPS 代理链路保持原设计：`serve_mobile.py` 仅暴露 8443 TLS，Streamlit 仅监听 `127.0.0.1:8501`，WebSocket Upgrade 通过原始 TCP 转发；历史实测 health/首页 200、WebSocket 101 通过。
- 更新检查与 LLM 接口保持 HTTPS 客户端校验；离线时安全降级。

**性能抽样**（本机单次测量，仅用于趋势与基线记录，不作为跨机型绝对指标）：

| 指标 | 测量值 |
|---|---|
| 冷启动导入（`mathcoach` + `session.engine` + `ai_practice`，子进程） | 约 2858.6 ms |
| 严格模式加载 122 张卡片 / 366 道题 | 184.2 ms |
| 选择题判题平均耗时（500 次） | 2.4 µs/次 |
| 表达式题判题（预热后 20 次） | 平均 0.04 ms，最大 0.39 ms |
| AI 出题 3 题（模板） | 166.2 ms |
| AI 批改 3 题 | 0.04 ms |
| AI 提示 + 自由答疑（本地规则） | 0.32 ms |
| 学习行为指标汇总 | 0.02 ms |
| 全量回归总耗时 | 295.12 s（基线 319.66 s，差异来自环境负载，无性能退化迹象） |

**跨环境表现**：CI 已在 Ubuntu 3.11/3.12/3.13/3.14、Windows 3.12、macOS 3.12（优化兼容 job）执行并通过；Android 构建在本机 JDK 17 + SDK 35 下通过。macOS/iOS 桌面与真机性能未在本机测量（无对应设备）。

## 6. 未执行项与已知边界

1. **真机验证**：Android 各厂商/系统版本（8–16）与 iOS 14–18 真机安装、图标遮罩、后台调度与 72 小时耗电测试未执行（无真机环境与签名链路）；报告不将其记为通过。
2. **代码签名与上架**：Windows 产物未签名、macOS 未公证、Android release 未签名、iOS 无签名 IPA，需对应证书与账号。
3. **macOS 真机与架构**：本机为 Windows；macOS 桌面窗口、DMG 挂载与 Apple Silicon/Intel 通用二进制未在本机验证；Release 架构取决于 CI Runner。
4. **Linux 图形桌面**：无官方桌面包；PyInstaller 原生窗口需额外 Qt/GTK 后端，已验证源码/服务模式。
5. **跨系统性能基准**：未做跨机型毫秒级基准；仅记录本机抽样与 CI 通过历史。
6. **依赖下界实测运行**：Streamlit 1.59.0 已由 CI 视觉回归运行并通过、API 静态核对通过；其余依赖下界（如 openai 1.30、sympy 1.12）未在独立旧版本环境逐项重装实测，建议升级大版本前按部署指引回归。
