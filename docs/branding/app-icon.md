# MathCoach 原创角色应用图标

## 0. 范围说明（先读）

- 本仓库是 **Streamlit 桌面 / 本地 Web 应用**，并提供最小 Android/iOS WebView 壳工程；壳工程尚未在本机编译，也没有产出 APK / IPA。
- 本次交付：原创角色图标源图、全尺寸资源、生成脚本、静态校验、移动端接入与分发方案文档。
- 因此本仓库 **无法直接产出可安装的 APK / IPA**，也无法在这里完成 Android / iOS 真机兼容性测试；相关报告中的真机项目均明确标记为“未执行”。
- “原创”指角色插画由本项目专属提示词生成，未使用、描摹或拼贴任何现有动漫角色、商标或第三方图片。AI 生成内容的版权状态与可注册性因司法辖区而异，正式商用或商标注册前请做独立检索与法律咨询；本文不构成法律保证。

## 1. 角色与设计

| 项目 | 设定 |
|---|---|
| 角色 | 原创数学陪练少女 |
| 发型 | 青绿色短发，金色 π 形发夹 |
| 眼睛 | 琥珀色，高对比瞳孔高光 |
| 服装 | 藏青色制服、奶油色衬衫领、珊瑚色领结 |
| 道具 | 黄色铅笔，呼应讲解与书写 |
| 背景 | 奶油色数学纸、浅网格、金色 π、珊瑚弧线 |
| 目标 | 16px 仍保留“青绿头发 + 琥珀眼 + 金色 π”的识别组合 |

设计刻意使用大色块、少细节、深色描边和高对比配色，避免小尺寸下五官与发丝糊成一团。16px / 32px 使用头部特写构图，属于正常的图标光学修正，不是另一套角色。

### 色板

| 名称 | 色值 | 用途 |
|---|---|---|
| Cream | `#FCF3DE` | 背景主色 |
| Navy | `#122D4E` | 描边、制服、深色文字 |
| Gold | `#C99838` | π 发夹与背景 π |
| Coral | `#E07058` | 领结、背景弧线 |
| Teal | `#149696` | 头发与品牌强调色 |

## 2. 资源结构

```text
assets/branding/mathcoach-mascot/
├── source/
│   ├── mascot-chroma.jpg          # 绿幕原始生成图（1920×1920）
│   └── character-cutout-1024.png  # 透明角色抠图
├── master/
│   ├── icon-square-1024.png       # 满幅方形主图标
│   ├── icon-rounded-1024.png      # 圆角透明版（预览/Android 传统圆角）
│   └── icon-transparent-1024.png  # 透明背景角色版
├── android/res/                   # 可直接复制到 Android 工程
│   ├── mipmap-mdpi … xxxhdpi/     # 48–192px 传统图标 + 108–432px 自适应层
│   ├── mipmap-anydpi-v26/         # Android 8.0+ 自适应图标 XML
│   ├── mipmap-anydpi-v33/         # Android 13+ 单色主题图标 XML
│   └── drawable-mdpi … xxxhdpi/   # 24–96px 通知栏白色 π 图标
├── android/play-store/icon-512.png
├── ios/AppIcon.appiconset/        # iOS 14+ 全尺寸 AppIcon + Contents.json
├── web/                           # favicon、apple-touch-icon、PWA、maskable
├── pack/mathcoach-app-icon-pack.zip
└── manifest.json                  # 60 个资源的尺寸、哈希与静态校验结果
```

## 3. 尺寸覆盖

| 平台 | 尺寸 | 说明 |
|---|---|---|
| 主资源 | 1024×1024 | 方形、圆角、透明三种版本 |
| Android 传统图标 | 48 / 72 / 96 / 144 / 192 | mdpi–xxxhdpi |
| Android 自适应层 | 108 / 162 / 216 / 324 / 432 | 前景 + 背景 + 单色层 |
| Android 通知栏 | 24 / 36 / 48 / 72 / 96 | 白色 π 剪影，透明背景 |
| Google Play | 512×512 | 不透明 PNG |
| iOS | 20–1024 | 18 个 AppIcon 槽位，全部不透明 |
| Web | 16 / 32 / 48 / 180 / 192 / 512 | 16/32 为头部特写 |

## 4. 使用方式

### 4.1 重新生成

```bash
python scripts/build_brand_icons.py
```

脚本会清空 `master/`、`android/res/`、`ios/`、`web/` 后重建，并输出：

- `manifest.json`：每个资源的尺寸、颜色模式、alpha、大小、SHA-256。
- `pack/mathcoach-app-icon-pack.zip`：可直接分发的资源包。
- 终端静态校验摘要。

依赖仅构建时使用：`Pillow`、`numpy`。应用运行不依赖这两个包的新增版本。

### 4.2 Android

复制 `android/res/*` 到移动工程的 `app/src/main/res/`，并在 `AndroidManifest.xml` 中声明：

```xml
<application
    android:icon="@mipmap/ic_launcher"
    android:roundIcon="@mipmap/ic_launcher_round"
    ... />
```

详见 [Android 图标适配与分发](../mobile/android-icon-and-distribution.md)。

### 4.3 iOS

把 `ios/AppIcon.appiconset` 加入 Xcode 的 `Assets.xcassets`，并设置：

```text
ASSETCATALOG_COMPILER_APPICON_NAME = AppIcon
```

iOS 图标必须满幅、不透明、无预圆角；**不要**把 `icon-rounded-1024.png` 放进 AppIcon 集。

详见 [iOS 图标适配与分发](../mobile/ios-icon-and-distribution.md)。

### 4.4 Web / PWA

`web/` 可直接用于站点 favicon、`apple-touch-icon` 与 PWA manifest 示例。`site.webmanifest` 中的路径需要按实际部署目录调整。

## 5. 静态校验与限制

- 本次静态校验：**42 项全部通过**，覆盖尺寸、透明通道、圆角透明度、iOS 不透明、安全区内容、`Contents.json` 引用完整性。
- 真机 / 商店兼容性测试：**未执行**，原因见 [兼容性测试报告](../mobile/compatibility-test-report.md)。
- 本图标不会自动替换当前 Streamlit 页面的 `page_icon`，也不会自动写入桌面打包配置；如需接入，请按对应平台文档修改工程。
