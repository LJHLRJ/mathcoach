# Android 图标适配与分发方案（Android 8.0+）

> 适用基线：Android 8.0（API 26）及以上主流版本，包括 8.1、9、10、11、12、12L、13、14、15、16。
> 重要：本仓库提供最小 WebView 壳（`mobile/android/`），已在本机用 Android SDK 35 / AGP 8.7.3 编译 debug 与 release，但 release 未签名、未做真机验证，仓库不提供已签名安装包。以下“接入”与“分发”是可直接执行的工程/运营方案，不是已经完成的签名安装包或真机测试结果。

## 1. Android 如何显示应用图标

Android 8.0 起，启动图标由系统按启动器（Launcher）规则渲染，应用不能假设“系统会原样显示一张方图”。

| 场景 | 使用的资源 | 渲染方式 |
|---|---|---|
| 桌面 / 应用抽屉 | `@mipmap/ic_launcher` | 自适应图标（API 26+）或传统图标 |
| 圆形图标开关 | `@mipmap/ic_launcher_round` | 系统圆形/圆角遮罩 |
| 设置 → 应用信息 | 启动图标 | 由系统按当前主题缩放 |
| 最近任务 / 任务切换 | 启动图标 | 通常带圆形或圆角底 |
| 通知栏 | `@drawable/ic_stat_mathcoach` | 只读取 alpha，颜色由系统着色；必须是白色剪影 |
| Android 13+ 主题图标 | `monochrome` 层 | 系统取单色层并套用壁纸主题色 |

### 1.1 自适应图标规格

- 画布：`108dp × 108dp`。
- 安全区：中间 `66dp × 66dp`（约 61%）；圆形、圆角方形、水滴等遮罩都会裁掉外侧。
- 前景层：角色与关键细节放在安全区内；背景层必须铺满 108dp。
- 不要给前景或背景预加圆角；遮罩由系统完成。
- 系统可能做轻微视差位移，因此不要把关键元素贴边。

本资源包已导出：

| 密度 | 传统图标 | 自适应层 | 通知栏 |
|---|---|---|---|
| mdpi | 48×48 | 108×108 | 24×24 |
| hdpi | 72×72 | 162×162 | 36×36 |
| xhdpi | 96×96 | 216×216 | 48×48 |
| xxhdpi | 144×144 | 324×324 | 72×72 |
| xxxhdpi | 192×192 | 432×432 | 96×96 |

### 1.2 接入步骤

1. 复制 `assets/branding/mathcoach-mascot/android/res/*` 到移动工程 `app/src/main/res/`。
2. 确认以下文件存在：
   - `mipmap-anydpi-v26/ic_launcher.xml`
   - `mipmap-anydpi-v33/ic_launcher.xml`
   - `mipmap-*/ic_launcher_foreground.png`
   - `mipmap-*/ic_launcher_background.png`
   - `mipmap-*/ic_launcher_monochrome.png`
   - `drawable-*/ic_stat_mathcoach.png`
3. 在 `AndroidManifest.xml` 中声明：

```xml
<application
    android:icon="@mipmap/ic_launcher"
    android:roundIcon="@mipmap/ic_launcher_round"
    android:label="@string/app_name"
    ... />
```

4. 通知代码中使用小图标：

```kotlin
NotificationCompat.Builder(context, CHANNEL_ID)
    .setSmallIcon(R.drawable.ic_stat_mathcoach)
    ...
```

不要用彩色启动图标作为 `setSmallIcon`：Android 会把它渲染成白色剪影，细节会丢失。

5. 用 Android Studio 的 **Image Asset** 预览或在真机/模拟器上切换不同启动器验证；不要只依赖 IDE 预览。

### 1.3 不同品牌启动器的差异

| 品牌 / 系统 | 常见行为 | 注意点 |
|---|---|---|
| 原生 Android / Pixel | 自适应图标、圆形/圆角遮罩、主题图标 | 以安全区为准 |
| 小米 MIUI / HyperOS | 自定义圆角/方形遮罩，可能强制圆角 | 关键内容放安全区 |
| 华为 EMUI / HarmonyOS | 可能使用自有图标底板与圆角 | 避免透明边缘出现黑底 |
| OPPO ColorOS / 一加 | 圆角矩形遮罩，支持主题图标 | 单色层需可辨识 |
| vivo OriginOS | 自有圆角与动效 | 前景不要贴边 |
| 三星 One UI | 圆角方形/圆形选项 | 检查圆形模式 |

各品牌对“圆形图标开关”的支持不同，因此不要只提供一张圆角图；自适应图层是兼容性最好的方案。

### 1.4 本仓库提供的最小 Android 壳

`mobile/android/` 是一个可被 Android Studio 打开的最小 WebView 壳，已接入本资源包的图标：

```bash
python scripts/serve_mobile.py       # 电脑端启动局域网服务
# Android Studio 打开 mobile/android，Sync 后运行
```

- 默认服务器地址：模拟器 `https://10.0.2.2:8443`，真机填写 `https://<电脑局域网IP>:8443`。
- 首次启动与右上角菜单均可修改服务器地址；首次连接前先在手机上安装并信任 `mobile/certs/ca.crt`（仅 debug 构建信任用户 CA）。
- 工程结构已通过静态校验，并已在本机用 Android SDK 35 / AGP 8.7.3 编译 debug 与 release APK，GitHub Actions 也通过编译与 HTTPS-only 校验；尚未签名分发，**未做真机验证**。
- 详细说明见 [mobile/README.md](../../mobile/README.md)。

## 2. APK 分发方案

### 2.1 前置条件

当前仓库只有最小 WebView 壳，debug/release 已可编译，但尚未签名分发或做真机验证。要获得可分发 APK，需要在此基础上完成签名与真机验证：

- Capacitor / Cordova + WebView 承载现有 Web 界面；
- Flutter / React Native 原生壳；
- 原生 Android WebView 工程。

移动壳至少需要配置：`applicationId`、`versionCode` / `versionName`、签名、网络权限、HTTPS-only 与 network security config、WebView 域名白名单、本地数据策略。完成后再用 Android Studio 生成签名 APK 或 AAB。

### 2.2 官方直接下载（侧载）流程

1. 使用 **release keystore** 签名，禁止分发 debug APK。
2. 将 APK 托管在 HTTPS 站点或 GitHub Releases。
3. 同一页面提供：
   - 版本号、`versionCode`、发布日期；
   - SHA-256 校验值；
   - 更新说明与最低支持 Android 版本；
   - 隐私政策与数据存储说明。
4. 用户下载后，系统可能提示“为了安全，你的手机不允许安装未知来源应用”。按第 3 节开启权限。
5. 首次安装可能触发 Google Play Protect 扫描；未签名或新包可能出现警告，这是正常现象，不应引导用户关闭 Play Protect。
6. 升级安装必须使用同一签名证书，否则系统会拒绝覆盖安装。

### 2.3 Google Play 上架

| 项目 | 要求 |
|---|---|
| 开发者账号 | Google Play Console 注册，个人账号需完成身份验证 |
| 产物 | 推荐 Android App Bundle（`.aab`） |
| 签名 | 启用 Play App Signing，妥善保管上传密钥 |
| 图标 | 512×512 PNG，不透明；本包已提供 |
| 宣传图 | 1024×500 特征图、至少 2 张截图（以 Play Console 当前要求为准） |
| 隐私 | 隐私政策 URL、数据安全表单、权限声明 |
| 评级 | 完成内容分级问卷 |
| 目标 API | 满足 Google Play 当前目标 API 要求 |
| 测试 | 新个人账号通常需要先完成封闭测试，以 Play Console 提示为准 |

中国大陆应用商店（华为应用市场、小米应用商店、OPPO 软件商店、vivo 应用商店、应用宝等）通常还需要软件著作权、ICP 备案/主体资质等材料；具体要求以各商店当期审核规则为准。

## 3. Android 安装权限配置指引

Android 8.0 起，“允许安装未知应用”按来源应用授权，而不是全局开关。

### 3.1 用户侧

1. 用浏览器或文件管理器下载 APK。
2. 打开下载文件，系统提示“禁止安装”时点击“设置”。
3. 在“安装未知应用”列表中，为当前浏览器/文件管理器打开“允许来自此来源的应用”。
4. 返回安装页面，点击“安装”。
5. 若出现 Play Protect 提示，选择“仍然安装”前请确认下载来源与 SHA-256。

常见路径（不同品牌可能略有差异）：

- 原生 Android：设置 → 应用 → 特殊应用权限 → 安装未知应用。
- 小米：设置 → 应用设置 → 授权管理 → 特殊权限 → 安装未知应用。
- 华为：设置 → 安全 → 更多安全设置 → 安装外部来源应用。
- OPPO / 一加：设置 → 安全 → 安装外部来源应用。
- vivo：设置 → 更多设置 → 权限管理 → 安装未知应用。
- 三星：设置 → 应用程序 → 特殊访问权限 → 安装未知应用。

### 3.2 应用侧

如果应用本身要分发/安装其他 APK，才需要：

```xml
<uses-permission android:name="android.permission.REQUEST_INSTALL_PACKAGES" />
```

学习类应用通常不需要该权限；不要为了“方便”申请无关权限。应用也不需要存储、通讯录、定位等权限即可显示图标。

## 4. 兼容性检查清单

- [ ] Android 8.0 / 8.1：自适应图标、圆形开关、应用信息页。
- [ ] Android 9–12：桌面、应用抽屉、最近任务、通知栏。
- [ ] Android 13–16：主题图标（单色层）、通知权限、不同遮罩。
- [ ] 小米 / 华为 / OPPO / vivo / 三星各一台真机。
- [ ] 默认主题、深色主题、第三方启动器。
- [ ] 通知栏小图标在浅色/深色通知面板均清晰。
- [ ] 安装、覆盖升级、卸载重装后图标不丢失。
- [ ] 检查图标无拉伸、无黑边、无绿色抠图残留。

当前仓库未执行以上真机项，详见 [兼容性测试报告](compatibility-test-report.md)。
