# iOS 图标适配与分发方案（iOS 14.0+）

> 适用基线：iOS 14.0 及以上主流版本，覆盖 iPhone 与 iPad。
> 重要：本仓库提供最小 WKWebView 壳（`mobile/ios/`），但尚未生成 `.xcodeproj` 或 `.ipa`。以下内容是可直接执行的接入、TestFlight/App Store 与信任操作方案，不是已经完成的安装包或真机测试结果。

## 1. iOS 如何显示应用图标

| 场景 | 使用的资源 | 渲染方式 |
|---|---|---|
| 主屏幕 | AppIcon | 系统统一套用圆角矩形（superellipse）遮罩 |
| App 资源库 | AppIcon | 系统缩小显示，不改变图形 |
| 通知中心 | AppIcon | 圆形/圆角小图，系统裁切 |
| 设置 / 搜索 | AppIcon | 系统缩放 |
| App Store | 1024×1024 营销图标 | Apple 自行圆角与展示 |

### 1.1 Apple 的硬性要求

- 图标必须为 **1024×1024** 的 PNG（营销图标）。
- **不能含 alpha 透明通道**；透明图标会被 App Store Connect 校验拒绝。
- **不要预先加圆角**；系统会自动裁切，预圆角会导致“二次圆角/变形”。
- 系统一定会套用自己的圆角遮罩，这是 iOS 的规范行为，不是多余圆角；满幅方形源图可以避免二次圆角。
- 不要包含透明边、白边、投影，也不要试图模拟系统遮罩。
- 图形应满幅设计，关键内容留在中心安全区域。
- 本资源包的 iOS 文件全部为不透明 RGB PNG；`icon-rounded-1024.png` 只用于预览，不用于 AppIcon。

### 1.2 AppIcon 槽位

`assets/branding/mathcoach-mascot/ios/AppIcon.appiconset/` 已包含 18 个槽位：

| idiom | size | scale | 像素 |
|---|---|---|---|
| iphone | 20×20 | 2x / 3x | 40 / 60 |
| iphone | 29×29 | 2x / 3x | 58 / 87 |
| iphone | 40×40 | 2x / 3x | 80 / 120 |
| iphone | 60×60 | 2x / 3x | 120 / 180 |
| ipad | 20×20 | 1x / 2x | 20 / 40 |
| ipad | 29×29 | 1x / 2x | 29 / 58 |
| ipad | 40×40 | 1x / 2x | 40 / 80 |
| ipad | 76×76 | 1x / 2x | 76 / 152 |
| ipad | 83.5×83.5 | 2x | 167 |
| ios-marketing | 1024×1024 | 1x | 1024 |

`Contents.json` 已把这些槽位与文件一一对应。

### 1.3 Xcode 接入

1. 打开 Xcode 工程，进入 `Assets.xcassets`。
2. 删除旧的 AppIcon（或保留并替换内容）。
3. 把 `ios/AppIcon.appiconset` 拖入，确保名称是 `AppIcon`。
4. 在 Build Settings 中确认：

```text
ASSETCATALOG_COMPILER_APPICON_NAME = AppIcon
```

5. 在 `Info.plist` 中确认没有 `CFBundleIcons` 手工覆盖资源。
6. 用 Xcode 的 App Icon 预览检查 iPhone / iPad / App Store 三种视图。

Xcode 14+ 也支持“Single Size”1024 图标自动生成其他尺寸；本完整图标集可与该模式共存，不会产生冲突。

### 1.4 本仓库提供的最小 iOS 壳

`mobile/ios/` 是一个最小 WKWebView 壳，已接入 18 个 AppIcon 槽位：

```bash
python scripts/serve_mobile.py       # 电脑端启动局域网服务
cd mobile/ios && xcodegen generate   # 需要 macOS + XcodeGen
open MathCoachShell.xcodeproj
```

- 模拟器默认 `https://127.0.0.1:8443`，真机填写 `https://<电脑局域网IP>:8443`；首次连接前安装并完全信任 `mobile/certs/ca.crt`。
- 首次启动与右上角“设置”均可修改服务器地址。
- 工程结构已静态校验；本机（Windows）没有 Xcode，未本地编译 IPA。`.github/workflows/mobile-build.yml` 已在 `macos-15-intel`（Xcode 16.4）runner 上编译通过模拟器 Debug 版本并校验 Info.plist；正式 IPA 仍需 Apple 开发者签名。
- 详细说明见 [mobile/README.md](../../mobile/README.md)。

### 1.5 iOS 18+ 深色 / 着色图标

iOS 18 起支持深色与着色（tinted）图标变体，但属于可选增强。本资源包保证 iOS 14+ 的标准图标完整可用，未提供深色/着色变体；如需上架 iOS 18 新样式，应在 Xcode 的 AppIcon 中新增对应 appearance，并单独做对比度检查。

## 2. TestFlight 测试分发

### 2.1 前置条件

- 加入 Apple Developer Program。
- 在 App Store Connect 创建 App 记录，设置唯一的 Bundle ID。
- 准备可归档的 Xcode 工程；图标使用本资源包。

### 2.2 上传与测试流程

1. 在 Xcode 选择 **Any iOS Device**，执行 Archive。
2. 在 Organizer 中点击 Distribute App → App Store Connect → Upload。
3. 在 App Store Connect → TestFlight 填写测试信息：
   - 测试说明、联系邮箱；
   - 导出合规信息；
   - Beta App Description。
4. **内部测试**：添加 App Store Connect 用户，通常无需 Beta App Review。
5. **外部测试**：创建测试组并提交 Beta App Review；首个外部构建需要审核，后续构建通常自动通过（以 Apple 当期规则为准）。
6. 测试者通过 TestFlight 邀请链接安装；构建有效期以 TestFlight 页面提示为准（通常为 90 天）。
7. 每次新构建需要递增 `CFBundleVersion`。

### 2.3 TestFlight 安装注意

- TestFlight 版本由 Apple 签名，**不需要手动信任证书**。
- 如果提示“无法安装”，优先检查：构建是否过期、设备系统版本是否满足最低要求、TestFlight 是否仍登录正确 Apple ID。
- 外部测试需要测试者接受邀请并安装 TestFlight App。

## 3. App Store 上架

| 项目 | 要求 |
|---|---|
| 开发者账号 | Apple Developer Program |
| 构建产物 | Archive 上传的 `.ipa` / App Store Connect 构建 |
| 图标 | AppIcon 完整、1024 营销图标不透明 |
| 截图 | 按当前 App Store Connect 要求的设备尺寸提供 |
| 隐私 | App 隐私信息、隐私政策 URL、数据收集声明 |
| 审核 | 遵守 App Review Guidelines；首次上架审核时间以 Apple 为准 |
| 年龄分级 | 完成年龄分级问卷 |

### 3.1 重要审核风险

如果 iOS 端只是把现有 Streamlit Web 页面套一层 WebView，可能触发 **Guideline 4.2 Minimum Functionality**（最低功能要求）而被拒。建议至少补充原生价值，例如：

- 本地通知/复习提醒；
- 离线题目缓存与断网做题；
- 原生分享、文件导出；
- 原生手势、深色模式适配；
- 清晰的原生导航与错误恢复。

不要试图通过隐藏 WebView、伪造原生界面规避审核。

## 4. iOS 安装信任证书指引

> 本节指应用分发签名证书的信任。连接本地 HTTPS 开发服务所需的自建 CA 信任步骤见 [mobile/README.md](../../mobile/README.md) 第 3 节。

### 4.1 App Store / TestFlight

- App Store 与 TestFlight 应用由 Apple 签名和分发，**不需要**在设置中信任任何证书。
- 如系统提示“未受信任的开发者”，通常不是 App Store 版本，应核对安装来源。

### 4.2 企业分发（Apple Developer Enterprise Program）

仅适用于企业内部员工分发，不得面向公众分发。测试者首次打开时：

1. 打开“设置” → “通用” → “VPN 与设备管理”。
2. 在“企业级应用”下找到对应开发者证书。
3. 点击“信任 <开发者名称>”。
4. 返回桌面打开 App，按提示确认。

### 4.3 开发版 / Ad Hoc

- 开发版需要在“VPN 与设备管理”中信任开发者证书；Ad Hoc 设备需提前注册 UDID。
- 不要引导用户信任来源不明的描述文件或证书；这类操作会带来安全风险。

## 5. 兼容性检查清单

- [ ] iOS 14 / 15 / 16 / 17 / 18：主屏幕、App 资源库、通知中心、设置。
- [ ] iPhone SE 小屏、标准屏、Pro Max 大屏。
- [ ] iPad 各尺寸与分屏模式。
- [ ] 浅色 / 深色外观、放大显示模式。
- [ ] 图标无 alpha、无预圆角、无白边、无二次遮罩。
- [ ] TestFlight 安装、升级、过期提示。
- [ ] App Store Connect 图标校验通过。

当前仓库未执行以上真机项，详见 [兼容性测试报告](compatibility-test-report.md)。
