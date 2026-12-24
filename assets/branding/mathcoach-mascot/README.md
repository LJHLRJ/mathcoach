# MathCoach 应用图标资源包

本目录包含 MathCoach 原创二次元角色应用图标的全平台资源。

- 设计说明、尺寸表与再生成方式：[`docs/branding/app-icon.md`](../../../docs/branding/app-icon.md)
- Android 接入与分发：[`docs/mobile/android-icon-and-distribution.md`](../../../docs/mobile/android-icon-and-distribution.md)
- iOS 接入与分发：[`docs/mobile/ios-icon-and-distribution.md`](../../../docs/mobile/ios-icon-and-distribution.md)
- 安装与信任：[`docs/mobile/install-and-trust-guide.md`](../../../docs/mobile/install-and-trust-guide.md)
- 兼容性报告：[`docs/mobile/compatibility-test-report.md`](../../../docs/mobile/compatibility-test-report.md)

## 快速使用

```bash
python scripts/build_brand_icons.py
```

- `master/`：1024 方形、圆角、透明版本。
- `android/res/`：复制到 Android 工程 `app/src/main/res/`。
- `ios/AppIcon.appiconset/`：拖入 Xcode `Assets.xcassets`。
- `web/`：favicon、apple-touch-icon、PWA 图标。
- `manifest.json`：60 个资源的尺寸、颜色模式、alpha、SHA-256。
- `pack/mathcoach-app-icon-pack.zip`：完整资源包。

## 说明

- 图标角色由本项目专属提示词生成，源提示词见 `source/prompt.txt`。
- 未使用、描摹或拼贴任何现有动漫角色、商标或第三方图片。
- iOS 图标必须保持不透明、无预圆角；`master/icon-rounded-1024.png` 仅用于预览。
- 本仓库提供最小 Android/iOS WebView 壳工程，但未在本机编译，不包含 APK/IPA，也未执行真机兼容性测试。
