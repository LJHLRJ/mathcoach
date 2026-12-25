# MathCoach 兼容性部署与升级操作指引

日期：2026-12-25  
适用版本：v0.12.0 及 Unreleased 兼容性补丁（基线 `1c20b2a`）  
配套文档：[系统资产台账](asset-ledger.md) · [兼容性补丁与测试报告](compatibility-patch-report.md) · [安装指南](../install.md)

## 1. 运行环境要求

| 场景 | 最低要求 | 推荐 | 说明 |
|---|---|---|---|
| 源码 / 服务端 | Python 3.11+；Windows 10/11 x64、macOS 11+、主流 Linux | Python 3.12（打包）/ 3.11–3.14（运行） | CI 覆盖 Ubuntu 3.11–3.14、Windows 3.12；依赖见 `requirements.txt` |
| Windows 桌面 | Windows 10/11 x64、Edge WebView2 Runtime、.NET Framework > 4.0 | Python 3.12 构建 | 安装器已声明 `MinVersion=10.0`；未签名产物需 SmartScreen 放行 |
| macOS 桌面 | macOS 11+；Python 3.11/3.12 构建 | Python 3.12 | 未签名/未公证需右键打开或 `xattr -cr`；架构取决于构建机 |
| Linux | Python 3.11+；无桌面环境也可运行 Web 服务 | Python 3.12+ | 无官方桌面安装包；原生窗口需 Qt/GTK 后端 |
| Android 壳 | JDK 17、Android SDK 35、Gradle 8.13、AGP 8.7.3；设备 Android 8.0+ | 更新 Android System WebView | minSdk 26 / targetSdk 35；release 仅信任系统 CA |
| iOS 壳 | macOS + Xcode 15+、XcodeGen；设备 iOS 14.0+ | Xcode 16.4（CI） | 正式 IPA 需 Apple 开发者签名 |
| 移动 HTTPS 代理 | Python 3.11+、`cryptography>=42`、电脑与手机同一可信局域网 | — | 仅监听回环 Streamlit（8501）+ 局域网 TLS（8443） |
| 可选扩展 | `requirements-visual.txt`（视觉回归）、`requirements-voice.txt`（本地 Whisper）、`requirements-packaging.txt`（桌面打包）、`requirements-mobile.txt`（证书生成） | — | 按需安装，不进入运行时 `requirements.txt` |

## 2. 各系统部署步骤

### 2.1 源码运行（通用）

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
python -m pip install -r requirements.txt
MATHCOACH_CONTENT_STRICT=1 python -m pytest -q
streamlit run app.py
```

- 数据库默认位于用户数据目录，可用 `MATHCOACH_DB` 指向其他位置；首次启动自动建库并迁移到 schema v5。
- 未配置 AI Key 时完全离线模板运行；AI 配置可在应用“设置”页填写或写入 `~/.mathcoach/secrets.local`。
- 浏览器访问 `http://127.0.0.1:8501`（默认不对外监听）。

### 2.2 Windows 桌面安装包

在 Windows 10/11 x64 上使用 **Python 3.11/3.12**（Python 3.13+ 未在打包链路验证）：

```powershell
python -m venv .venv-build
.\.venv-build\Scripts\Activate.ps1
python -m pip install -r requirements.txt -r requirements-packaging.txt
python scripts/build_desktop.py --dry-run   # 先核对 PyInstaller 参数
python scripts/build_desktop.py             # 输出 dist\MathCoach\MathCoach.exe
```

- 便携版：将 `dist\MathCoach` 压缩为 `MathCoach-windows.zip`，解压后运行 `MathCoach.exe`。
- 安装器：安装 Inno Setup 6 后执行 `ISCC.exe /DMyAppVersion=<版本> scripts\installer\MathCoach.iss`，输出 `dist\installer\MathCoachSetup-<版本>.exe`（按用户安装，无需管理员权限，`MinVersion=10.0`）。
- 产物未签名：首次运行 SmartScreen 提示“更多信息 → 仍要运行”；若窗口未出现，安装 Microsoft Edge WebView2 Runtime 后重试。
- 启动器健康检查已绕过系统代理；如仍异常，用 `--console` 构建或从终端运行 `--streamlit-server 8501` 查看日志并访问 `http://127.0.0.1:8501`。

### 2.3 macOS 桌面

在 macOS 11+ 上使用 Python 3.11/3.12 构建：

```bash
python -m venv .venv-build && source .venv-build/bin/activate
python -m pip install -r requirements.txt -r requirements-packaging.txt
python scripts/build_desktop.py
bash scripts/build_macos_dmg.sh   # 输出 dist/installer/MathCoach-<版本>.dmg
```

- 未签名/未公证：首次右键“打开”，或确认 SHA256 后执行 `xattr -cr /Applications/MathCoach.app`。
- 若 Gatekeeper 提示“已损坏”，优先核对 Release 页面 SHA256 与来源，不要全局关闭 Gatekeeper。
- 架构说明：产物架构与构建机一致；需要 Intel/Apple Silicon 双架构时在对应 Runner/机器上分别构建，或自行构建 universal2（需 universal2 Python 与依赖）。

### 2.4 Linux（源码 / 服务模式）

```bash
python3 -m venv .venv && source .venv/bin/activate
python -m pip install -r requirements.txt
streamlit run app.py
# 或复用桌面产物服务模式（若已自行构建）：
./MathCoach --streamlit-server 8501
```

- 原生窗口依赖 Qt/GTK 后端；无 GUI 后端时会只启动本地服务，按 `docs/install.md` 提示改用浏览器访问或安装后端后重新构建。
- 数据目录由 `platformdirs` 决定（通常 `~/.local/share/mathcoach/mathcoach.sqlite3`），可用 `MATHCOACH_DB` 覆盖。

### 2.5 手机 / 平板局域网访问（HTTPS 代理）

1. 电脑端安装证书依赖并启动：

```bash
python -m pip install -r requirements-mobile.txt
python scripts/serve_mobile.py --dry-run   # 只生成/检查证书并打印地址
python scripts/serve_mobile.py             # 启动 Streamlit(127.0.0.1:8501) + HTTPS(0.0.0.0:8443)
```

2. 多网卡、VPN 或离线局域网（无默认路由导致自动探测不到正确 IP）时，用 `--extra-host` 显式补充 SAN（可重复）：

```bash
python scripts/serve_mobile.py --extra-host 192.168.31.88 --extra-host study.local
```

- `--port` 改 HTTPS 端口（默认 8443），`--upstream-port` 改 Streamlit 端口（默认 8501），`--bind` 改监听地址（默认 `0.0.0.0`）。
- Windows 首次防火墙提示只允许“专用网络”；确认手机与电脑在同一局域网。

3. 信任本地 CA：

- Android：将 `mobile/certs/ca.crt` 传到设备 → 设置 → 安全 → 加密与凭据 → 安装 CA 证书；**仅 debug 壳**通过 `debug-overrides` 信任用户 CA，release 壳只信任系统 CA，正式发布请使用公网可信证书或反向代理终止 TLS。
- iOS：将 `ca.crt` 发送到设备安装描述文件 → 设置 → 通用 → 关于本机 → 证书信任设置 → 对 “MathCoach Local CA” 启用完全信任。
- **重要**：若 `mobile/certs/ca.key` / `ca.crt` 丢失、损坏或过期，脚本会自动重建 CA 并重签服务器证书；此时所有手机需重新安装并信任新的 `ca.crt`。服务器证书会随局域网 IP、`--extra-host` 或有效期变化自动重签。

4. 验证连通性：

```bash
# 电脑本机（跳过代理）
curl.exe --noproxy "*" -k https://127.0.0.1:8443/_stcore/health   # Windows
curl --noproxy "*" -k https://127.0.0.1:8443/_stcore/health       # macOS/Linux
# 手机浏览器打开 https://<电脑局域网IP>:8443，应显示 MathCoach 页面
```

- 安全边界：Streamlit 无登录鉴权，只暴露在可信局域网，禁止端口映射到公网；AI 密钥只保存在电脑端。

### 2.6 移动壳构建

**Android（`mobile/android`）**

```bash
cd mobile/android
gradlew.bat assembleDebug          # Windows；macOS/Linux 用 ./gradlew
# 产物：app/build/outputs/apk/debug/app-debug.apk
```

- 构建要求：JDK 17、Android SDK 35、Gradle 8.13、AGP 8.7.3；仓库路径含中文时已通过 `android.overridePathCheck=true` 适配。
- 首次启动填写服务器地址（模拟器 `https://10.0.2.2:8443`，真机 `https://<电脑IP>:8443`），右上角菜单可修改；“后台”菜单可选开启 JobScheduler 轻量健康检查（默认关闭）。
- release 构建需自备 keystore 签名；不要将 debug 的“信任用户 CA”配置带入 release。

**iOS（`mobile/ios`）**

```bash
brew install xcodegen
cd mobile/ios
xcodegen generate
xcodebuild -project MathCoachShell.xcodeproj -scheme MathCoachShell \
  -sdk iphonesimulator -configuration Debug CODE_SIGNING_ALLOWED=NO build
```

- 或直接运行 `.github/workflows/mobile-build.yml` 的 `ios` job（`macos-15-intel`、Xcode 16.4）完成模拟器构建与 `Info.plist` 校验。
- 真机/上架需在 Xcode 选择自己的 Team 与 Bundle ID 并签名；默认服务器地址 `https://127.0.0.1:8443`（模拟器），真机填写电脑局域网地址。

### 2.7 可选后台优化服务

```bash
# 预览变更（不执行）
python -m mathcoach.optimization service install
# 确认安装（Windows 用户任务 / macOS LaunchAgent / Linux systemd user timer）
python -m mathcoach.optimization service install --interval 60 --confirm
# 查看状态与审计
python -m mathcoach.optimization status
python -m mathcoach.optimization service status
python -m mathcoach.optimization audit --verify
# 移除（仅移除优化器创建的任务/单元文件）
python -m mathcoach.optimization service remove --confirm
```

- 必须先在应用“设置 → 运行优化（后台）”完成授权并启用相应动作，后台服务才会实际执行；未启用时安全跳过并返回 0。
- 所有平台只写用户级配置，不写系统级目录、不修改系统安全设置；Linux 需存在可用的 user systemd 会话。

## 3. 数据备份、升级与回退

### 3.1 数据位置

| 内容 | Windows | macOS | Linux | 环境变量覆盖 |
|---|---|---|---|---|
| 主库 | `%LOCALAPPDATA%\mathcoach\mathcoach.sqlite3` | `~/Library/Application Support/mathcoach/mathcoach.sqlite3` | `~/.local/share/mathcoach/mathcoach.sqlite3` | `MATHCOACH_DB` |
| 旁路库（与主库同目录） | `study-signals.sqlite3`、`steps.sqlite3`、`dialog.sqlite3`、`kc-mastery.sqlite3`、`recall.sqlite3`、`representation.sqlite3`、`scratchpad.sqlite3` | 同左 | 同左 | `MATHCOACH_STUDY_DB`、`MATHCOACH_STEP_DB`、`MATHCOACH_DIALOG_DB`、`MATHCOACH_KC_DB`、`MATHCOACH_RECALL_DB`、`MATHCOACH_REPRESENTATION_DB`、`MATHCOACH_SCRATCH_DB` |
| AI 密钥 | `%USERPROFILE%\.mathcoach\secrets.local` | `~/.mathcoach/secrets.local` | `~/.mathcoach/secrets.local` | 不进数据库/导出 |
| 优化与审计 | `%USERPROFILE%\.mathcoach\optimization\` | `~/.mathcoach/optimization/` | `~/.mathcoach/optimization/` | — |
| 移动证书 | `mobile/certs/`（仓库目录，已 gitignore） | 同左 | 同左 | — |

### 3.2 升级步骤（含跨版本数据）

1. 关闭 MathCoach，备份主库及其 `.sqlite3-wal` / `.sqlite3-shm`（若存在），并按需备份旁路库与 `~/.mathcoach`。
2. 安装新版本（覆盖安装/替换应用/替换源码）。
3. 启动应用：旧版 schema v1–v5 会自动迁移到 v5；旁路库缺失或旧版会自动补表/补列；旧会话快照版本不符会自动丢弃并新建，不会串题或崩溃。
4. 若提示“数据库版本可能高于当前应用版本 / 数据库版本记录无效”：请升级到匹配的新版本应用，**不要删除数据库**；如已损坏，先保留现场并用备份恢复。
5. 升级后不要立即用旧版应用打开同一数据库；如需回退到旧版本，先备份当前数据库，再安装旧版本，旧版可能无法读取新结构。

### 3.3 回退步骤

- **代码/应用回退**：切回上一版本安装包或 `git checkout <上一版本>`；兼容性补丁涉及的代码文件与文档清单见 [compatibility-patch-report.md](compatibility-patch-report.md) 第 4 节。
- **数据回退**：停止应用 → 恢复升级前备份的 `mathcoach.sqlite3`（连同 WAL/SHM，若保留）及旁路库 → 启动。
- **移动证书回退/重置**：停止 `serve_mobile.py`，删除 `mobile/certs/` 后重启会生成全新 CA 与服务器证书；所有设备需重新安装并信任新的 `ca.crt`（旧 CA 无法验证新证书）。
- **后台服务回退**：`python -m mathcoach.optimization service remove --confirm`；优化动作改过的应用设置可通过 `python -m mathcoach.optimization rollback --confirm` 一键回滚。

## 4. 兼容性故障排除

| 现象 | 可能原因 | 处理 |
|---|---|---|
| 脚本/CLI 输出中文报 `UnicodeEncodeError` | 旧版本在 cp1252 等非 UTF-8 控制台/重定向运行（本轮已内置 UTF-8 重配置） | 升级到包含本轮补丁的版本；临时可设 `PYTHONIOENCODING=utf-8` |
| 桌面窗口不出现，日志提示 Streamlit 启动超时 | 系统代理把 `127.0.0.1` 健康检查转发到代理；或本地端口/子进程异常 | 已升级版本会自动绕过代理；仍失败时用 `--console` 构建或运行 `python scripts/launch_desktop.py` 查看日志；检查防火墙/安全软件 |
| Windows 安装被拒绝/安装后无法启动 | 系统低于 Windows 10，或缺少 Edge WebView2 Runtime、.NET Framework > 4.0 | 升级到 Windows 10/11 x64，安装 WebView2 Runtime |
| 手机无法访问或证书不受信任 | 不在同一局域网；防火墙拦截；离线/多网卡导致 IP 不在 SAN；设备未信任 CA；release 壳不信任用户 CA | 使用 `--dry-run` 查看地址，必要时 `--extra-host` 指定 IP/主机名；防火墙允许专用网络；安装并完全信任 `mobile/certs/ca.crt`；release 改用公网可信证书/反向代理 |
| 之前能连，更新后手机证书报错 | CA 被重建（CA 文件缺失/损坏/过期）导致旧服务器证书链失效 | 重新安装并完全信任新的 `mobile/certs/ca.crt` |
| 启动提示数据库版本高于当前应用/记录无效 | 用旧版应用打开新版数据库，或数据库文件损坏 | 升级应用，不要删库；必要时从备份恢复 |
| 后台服务安装/状态报错 | 平台不支持（如 FreeBSD）、命令被安全策略限制、Linux 无 user systemd 会话 | 运行 `python -m mathcoach.optimization service status` 查看后端；查看 `audit` 日志；改用设置页手动执行优化 |
| Android 页面错位或样式异常 | 系统 WebView 版本过旧 | 更新 Android System WebView / Chrome；Android 15+ 已通过 `windowOptOutEdgeToEdgeEnforcement` 保持系统栏留白 |
| iOS 旧系统（14.0–14.4）庆祝动效位置异常 | 旧 WebKit 不支持部分新 CSS（本轮已为庆祝 iframe 补 `top/left/right/bottom` 回退） | 升级到包含补丁的版本；核心答题不受影响 |
| Linux 启动只有服务无窗口 | 缺少 Qt/GTK 后端 | 源码 `streamlit run app.py` 或 `--streamlit-server 8501` 浏览器访问；或安装 PySide6/qtpy 或 PyGObject+WebKit2GTK 后重构建 |

## 5. 上线前兼容性验收清单

```bash
# 1) 全量回归（Windows 11 / Python 3.14.7 实测 1122 passed, 6 skipped）
MATHCOACH_CONTENT_STRICT=1 python -m pytest -q

# 2) 兼容性专项（19 项，含编码、代理、证书、迁移、入口回退）
MATHCOACH_CONTENT_STRICT=1 python -m pytest tests/test_compatibility_patches.py -q

# 3) 静态与编码检查
python -m compileall -q app.py mathcoach tests scripts
python -m mathcoach.optimization --help

# 4) 桌面打包参数与 Android 构建
python scripts/build_desktop.py --dry-run
cd mobile/android && gradlew.bat assembleDebug --offline

# 5) 移动 HTTPS 证书与地址
python scripts/serve_mobile.py --dry-run
```

- 验收通过标准：上述命令退出码 0；浏览器首屏/答题/收据可完成；手机安装并信任 CA 后可打开页面；升级后历史收据/错题/草稿可读；无编码错误、证书错误或性能明显下降。
- 未在真实设备上验证的项目（iOS/Android 真机矩阵、签名安装包、macOS/Linux 桌面窗口、72 小时后台测试）需按对应专项方案另行验收并在发布说明中如实标注。
