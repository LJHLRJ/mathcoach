#!/usr/bin/env python3
"""生成 MathCoach 原创二次元角色应用图标全平台资源。

输入：``assets/branding/mathcoach-mascot/source/mascot-chroma.jpg``
（纯绿幕背景的原创角色插画）。脚本会完成抠图、合成、全尺寸导出、
Android/iOS/Web 资源集、清单与静态校验。

用法：
    python scripts/build_brand_icons.py
    python scripts/build_brand_icons.py --no-zip

依赖：Pillow、numpy（仅构建图标时需要，应用运行不依赖）。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import zipfile
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

ROOT: Path = Path(__file__).resolve().parents[1]
BRAND: Path = ROOT / "assets" / "branding" / "mathcoach-mascot"
SOURCE: Path = BRAND / "source" / "mascot-chroma.jpg"
MASTER: Path = BRAND / "master"
ANDROID: Path = BRAND / "android" / "res"
IOS: Path = BRAND / "ios" / "AppIcon.appiconset"
WEB: Path = BRAND / "web"
PACK: Path = BRAND / "pack"

# 品牌色
CREAM_TOP = (252, 243, 222)
CREAM_BOTTOM = (238, 211, 160)
NAVY = (18, 45, 78)
GOLD = (201, 152, 56)
CORAL = (224, 112, 88)
TEAL = (20, 150, 150)

# Android 启动图标规格：密度 -> (传统图标边长, 自适应层边长)
ANDROID_DENSITIES: dict[str, tuple[int, int]] = {
    "mdpi": (48, 108),
    "hdpi": (72, 162),
    "xhdpi": (96, 216),
    "xxhdpi": (144, 324),
    "xxxhdpi": (192, 432),
}

# iOS AppIcon.appiconset：idiom, size(点), scale, 像素
IOS_ENTRIES: list[tuple[str, str, int, int]] = [
    ("iphone", "20x20", 2, 40),
    ("iphone", "20x20", 3, 60),
    ("iphone", "29x29", 2, 58),
    ("iphone", "29x29", 3, 87),
    ("iphone", "40x40", 2, 80),
    ("iphone", "40x40", 3, 120),
    ("iphone", "60x60", 2, 120),
    ("iphone", "60x60", 3, 180),
    ("ipad", "20x20", 1, 20),
    ("ipad", "20x20", 2, 40),
    ("ipad", "29x29", 1, 29),
    ("ipad", "29x29", 2, 58),
    ("ipad", "40x40", 1, 40),
    ("ipad", "40x40", 2, 80),
    ("ipad", "76x76", 1, 76),
    ("ipad", "76x76", 2, 152),
    ("ipad", "83.5x83.5", 2, 167),
    ("ios-marketing", "1024x1024", 1, 1024),
]

VERIFY: list[dict[str, object]] = []


def _rgb(source: Image.Image) -> Image.Image:
    """统一转 RGB，避免调色板/灰度源图导致后续通道异常。"""
    return source.convert("RGB")


def cutout_character(source: Image.Image) -> Image.Image:
    """把纯绿背景抠成透明，并对边缘做去绿溢出处理。"""
    image = _rgb(source)
    data = np.asarray(image).astype(np.int16)
    red, green, blue = (data[..., index] for index in range(3))
    # 绿幕判定：绿色明显高于红/蓝；青色头发（绿≈蓝）不会被误删
    background = (green > 140) & (green > red + 40) & (green > blue + 40)
    alpha = np.where(background, 0, 255).astype(np.uint8)

    # 去绿边：凡绿色高于红/蓝的像素，把绿色压到红蓝最大值
    greenish = green > np.maximum(red, blue)
    green = np.where(greenish, np.maximum(red, blue), green)
    rgba = np.dstack([red, green, blue, alpha]).astype(np.uint8)
    cutout = Image.fromarray(rgba, "RGBA")
    # 1px 羽化，避免 16px 缩小时出现硬锯齿
    alpha_image = cutout.getchannel("A").filter(ImageFilter.GaussianBlur(1.0))
    cutout.putalpha(alpha_image)
    return cutout


def content_bbox(image: Image.Image, threshold: int = 8) -> tuple[int, int, int, int]:
    """返回不透明内容的包围盒。"""
    alpha = np.asarray(image.getchannel("A"))
    rows = np.where(alpha.max(axis=1) > threshold)[0]
    cols = np.where(alpha.max(axis=0) > threshold)[0]
    if rows.size == 0 or cols.size == 0:
        raise ValueError("角色抠图后为空，请检查绿幕源图")
    return int(cols[0]), int(rows[0]), int(cols[-1]) + 1, int(rows[-1]) + 1


def fit_character(
    character: Image.Image,
    size: int,
    *,
    height_ratio: float = 1.0,
    bottom_margin: int = 0,
) -> Image.Image:
    """把扣好的角色按高度比例放到透明画布上，底部对齐。"""
    cropped = character.crop(content_bbox(character))
    target_height = max(1, round(size * height_ratio))
    ratio = target_height / cropped.height
    target_width = max(1, round(cropped.width * ratio))
    resized = cropped.resize((target_width, target_height), Image.LANCZOS)
    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    left = (size - target_width) // 2
    top = size - target_height - bottom_margin
    canvas.alpha_composite(resized, (left, max(0, top)))
    return canvas


def make_background(size: int) -> Image.Image:
    """奶油色数学纸背景：柔和渐变、浅网格、π 与珊瑚弧线。"""
    gradient = Image.new("RGBA", (size, size), CREAM_TOP + (255,))
    draw = ImageDraw.Draw(gradient)
    for y in range(size):
        t = y / max(1, size - 1)
        colour = tuple(
            round(CREAM_TOP[index] * (1 - t) + CREAM_BOTTOM[index] * t)
            for index in range(3)
        )
        draw.line([(0, y), (size, y)], fill=colour + (255,))

    grid = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    grid_draw = ImageDraw.Draw(grid)
    step = max(8, round(size * 0.12))
    line_width = max(1, round(size * 0.004))
    for offset in range(step, size, step):
        grid_draw.line(
            [(offset, 0), (offset, size)], fill=NAVY + (20,), width=line_width
        )
        grid_draw.line(
            [(0, offset), (size, offset)], fill=NAVY + (20,), width=line_width
        )
    gradient = Image.alpha_composite(gradient, grid)

    accent = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    accent_draw = ImageDraw.Draw(accent)
    # π 符号
    pi_height = size * 0.16
    pi_width = pi_height * 0.95
    left = size * 0.07
    top = size * 0.07
    stroke = max(2, round(size * 0.018))
    accent_draw.line(
        [(left, top), (left + pi_width, top)],
        fill=GOLD + (150,),
        width=stroke,
    )
    leg_y = top + pi_height
    accent_draw.line(
        [(left + pi_width * 0.16, top + stroke / 2), (left + pi_width * 0.16, leg_y)],
        fill=GOLD + (150,),
        width=stroke,
    )
    accent_draw.line(
        [(left + pi_width * 0.82, top + stroke / 2), (left + pi_width * 0.82, leg_y)],
        fill=GOLD + (150,),
        width=stroke,
    )
    # 右下角珊瑚弧线
    arc_size = size * 0.72
    accent_draw.arc(
        [size - arc_size * 0.55, size - arc_size * 0.35, size + arc_size * 0.45, size + arc_size * 0.65],
        start=180,
        end=310,
        fill=CORAL + (170,),
        width=max(2, round(size * 0.03)),
    )
    # 小十字与圆点
    cross_x, cross_y = size * 0.82, size * 0.2
    cross = max(2, round(size * 0.018))
    accent_draw.line(
        [(cross_x - cross, cross_y), (cross_x + cross, cross_y)],
        fill=TEAL + (170,),
        width=max(1, round(size * 0.008)),
    )
    accent_draw.line(
        [(cross_x, cross_y - cross), (cross_x, cross_y + cross)],
        fill=TEAL + (170,),
        width=max(1, round(size * 0.008)),
    )
    accent_draw.ellipse(
        [size * 0.13, size * 0.86, size * 0.13 + size * 0.035, size * 0.86 + size * 0.035],
        fill=CORAL + (170,),
    )
    return Image.alpha_composite(gradient, accent)


def compose_square(character: Image.Image, size: int) -> Image.Image:
    """透明角色合成到奶油背景，得到满幅方形图标。"""
    canvas = make_background(size)
    canvas.alpha_composite(fit_character(character, size, height_ratio=1.0))
    return canvas


def compose_compact(character: Image.Image, size: int) -> Image.Image:
    """头部特写构图，用于 16/32px 等极小尺寸，保证五官可辨识。"""
    bbox = content_bbox(character)
    head_height = max(1, round((bbox[3] - bbox[1]) * 0.62))
    head = character.crop(
        (bbox[0], bbox[1], bbox[2], min(bbox[3], bbox[1] + head_height))
    )
    canvas = make_background(size)
    target_height = max(1, round(size * 1.18))
    ratio = target_height / head.height
    target_width = max(1, round(head.width * ratio))
    resized = head.resize((target_width, target_height), Image.LANCZOS)
    left = (size - target_width) // 2
    top = -round(size * 0.06)
    canvas.alpha_composite(resized, (left, top))
    return canvas


def notification_icon(size: int) -> Image.Image:
    """Android 通知栏小图标：白色 π 剪影 + 透明背景。"""
    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    margin = size * 0.2
    top = size * 0.3
    width = size * 0.6
    height = size * 0.44
    stroke = max(1, round(size * 0.085))
    draw.line(
        [(margin, top), (margin + width, top)],
        fill=(255, 255, 255, 255),
        width=stroke,
    )
    draw.line(
        [(margin + width * 0.16, top), (margin + width * 0.16, top + height)],
        fill=(255, 255, 255, 255),
        width=stroke,
    )
    draw.line(
        [(margin + width * 0.84, top), (margin + width * 0.84, top + height)],
        fill=(255, 255, 255, 255),
        width=stroke,
    )
    return image


def rounded(image: Image.Image, radius_ratio: float = 0.225) -> Image.Image:
    """给方形图标加透明圆角，用于预览或 Android 传统圆形/圆角图标。"""
    size = image.width
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        [0, 0, size - 1, size - 1],
        radius=round(size * radius_ratio),
        fill=255,
    )
    result = image.copy().convert("RGBA")
    result.putalpha(mask)
    return result


def circle(image: Image.Image) -> Image.Image:
    """圆形裁切，用于 Android 传统圆形启动图标。"""
    size = image.width
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).ellipse([0, 0, size - 1, size - 1], fill=255)
    result = image.copy().convert("RGBA")
    result.putalpha(mask)
    return result


def monochrome(character: Image.Image, size: int) -> Image.Image:
    """Android 13 主题图标单色层：白色剪影 + 透明背景。"""
    shaped = fit_character(character, size, height_ratio=0.96)
    alpha = shaped.getchannel("A")
    layer = Image.new("RGBA", (size, size), (255, 255, 255, 0))
    layer.putalpha(alpha)
    return layer


def save_png(image: Image.Image, path: Path, *, mode: str | None = None) -> None:
    """保存 PNG，并按需转换颜色模式（iOS 需要无 alpha）。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    target = image if mode is None else image.convert(mode)
    target.save(path, "PNG", optimize=True)
    _record(path, target)


def _record(path: Path, image: Image.Image) -> None:
    """记录资源元数据，供 manifest 与静态校验报告使用。"""
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    VERIFY.append(
        {
            "path": str(path.relative_to(BRAND)).replace("\\", "/"),
            "width": image.width,
            "height": image.height,
            "mode": image.mode,
            "has_alpha": "A" in image.getbands(),
            "bytes": path.stat().st_size,
            "sha256": digest,
        }
    )


def write_android_xml() -> None:
    """写入 Android 自适应图标 XML（26+ 与 33+ 单色层）。"""
    adaptive = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<adaptive-icon xmlns:android="http://schemas.android.com/apk/res/android">\n'
        '    <background android:drawable="@mipmap/ic_launcher_background" />\n'
        '    <foreground android:drawable="@mipmap/ic_launcher_foreground" />\n'
        "</adaptive-icon>\n"
    )
    for folder in ("mipmap-anydpi-v26", "mipmap-anydpi-v33"):
        target = ANDROID / folder / "ic_launcher.xml"
        target.parent.mkdir(parents=True, exist_ok=True)
        content = adaptive
        if folder.endswith("v33"):
            content = adaptive.replace(
                "</adaptive-icon>",
                '    <monochrome android:drawable="@mipmap/ic_launcher_monochrome" />\n'
                "</adaptive-icon>",
            )
        target.write_text(content, encoding="utf-8")
        (ANDROID / folder / "ic_launcher_round.xml").write_text(
            content, encoding="utf-8"
        )


def write_ios_contents() -> None:
    """写入 Xcode AppIcon.appiconset 的 Contents.json。"""
    images = []
    for idiom, size, scale, pixels in IOS_ENTRIES:
        filename = f"icon-{idiom}-{size.replace('x', '_')}@{scale}x.png"
        images.append(
            {
                "filename": filename,
                "idiom": idiom,
                "scale": f"{scale}x",
                "size": size,
            }
        )
    payload = {
        "images": images,
        "info": {"author": "xcode", "version": 1},
    }
    (IOS / "Contents.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def write_web_manifest() -> None:
    """写入可复用的 PWA manifest 示例。"""
    payload = {
        "name": "数学陪练 MathCoach",
        "short_name": "数学陪练",
        "icons": [
            {"src": "pwa-192.png", "sizes": "192x192", "type": "image/png"},
            {"src": "pwa-512.png", "sizes": "512x512", "type": "image/png"},
            {
                "src": "maskable-512.png",
                "sizes": "512x512",
                "type": "image/png",
                "purpose": "maskable",
            },
        ],
        "theme_color": "#122D4E",
        "background_color": "#FCF3DE",
        "display": "standalone",
    }
    (WEB / "site.webmanifest").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def build() -> None:
    """生成全部图标资源。"""
    if not SOURCE.exists():
        raise SystemExit(f"缺少绿幕源图：{SOURCE}")
    # 每次完整重建，避免旧尺寸/旧命名的 iOS 文件混入资源集
    for folder in (MASTER, ANDROID, IOS, WEB):
        if folder.exists():
            shutil.rmtree(folder)
    for folder in (MASTER, ANDROID, IOS, WEB, PACK):
        folder.mkdir(parents=True, exist_ok=True)

    character = cutout_character(Image.open(SOURCE))
    square_1024 = compose_square(character, 1024)
    rounded_1024 = rounded(square_1024)
    transparent_1024 = fit_character(character, 1024, height_ratio=1.0)

    save_png(square_1024, MASTER / "icon-square-1024.png", mode="RGB")
    save_png(rounded_1024, MASTER / "icon-rounded-1024.png")
    save_png(transparent_1024, MASTER / "icon-transparent-1024.png")
    save_png(
        fit_character(character, 1024, height_ratio=1.0),
        BRAND / "source" / "character-cutout-1024.png",
    )

    # Android 传统图标 + 圆形图标 + 自适应图层 + 单色层
    adaptive_background = make_background(432)
    for density, (legacy_size, adaptive_size) in ANDROID_DENSITIES.items():
        folder = ANDROID / f"mipmap-{density}"
        legacy = square_1024.resize((legacy_size, legacy_size), Image.LANCZOS)
        save_png(legacy, folder / "ic_launcher.png", mode="RGB")
        save_png(circle(legacy), folder / "ic_launcher_round.png")
        save_png(
            fit_character(character, adaptive_size, height_ratio=0.96),
            folder / "ic_launcher_foreground.png",
        )
        save_png(
            adaptive_background.resize(
                (adaptive_size, adaptive_size), Image.LANCZOS
            ),
            folder / "ic_launcher_background.png",
            mode="RGB",
        )
        save_png(
            monochrome(character, adaptive_size),
            folder / "ic_launcher_monochrome.png",
        )
        # 通知栏小图标使用独立 drawable 目录，必须是白色剪影
        notification_size = round(legacy_size / 2)
        save_png(
            notification_icon(notification_size),
            ANDROID / f"drawable-{density}" / "ic_stat_mathcoach.png",
        )
    write_android_xml()
    save_png(
        square_1024.resize((512, 512), Image.LANCZOS),
        BRAND / "android" / "play-store" / "icon-512.png",
        mode="RGB",
    )

    # iOS：满幅、不透明、无预圆角；系统自行裁切
    for idiom, size, scale, pixels in IOS_ENTRIES:
        filename = f"icon-{idiom}-{size.replace('x', '_')}@{scale}x.png"
        save_png(
            square_1024.resize((pixels, pixels), Image.LANCZOS),
            IOS / filename,
            mode="RGB",
        )
    write_ios_contents()

    # Web / PWA：16/32px 使用头部特写，避免五官在全景缩略图里糊成一团
    for pixels in (16, 32):
        save_png(
            compose_compact(character, pixels),
            WEB / f"favicon-{pixels}.png",
            mode="RGB",
        )
    save_png(
        square_1024.resize((48, 48), Image.LANCZOS),
        WEB / "favicon-48.png",
        mode="RGB",
    )
    save_png(
        square_1024.resize((180, 180), Image.LANCZOS),
        WEB / "apple-touch-icon-180.png",
        mode="RGB",
    )
    save_png(
        square_1024.resize((192, 192), Image.LANCZOS),
        WEB / "pwa-192.png",
        mode="RGB",
    )
    save_png(
        square_1024.resize((512, 512), Image.LANCZOS),
        WEB / "pwa-512.png",
        mode="RGB",
    )
    save_png(
        square_1024.resize((512, 512), Image.LANCZOS),
        WEB / "maskable-512.png",
        mode="RGB",
    )
    write_web_manifest()


def verify() -> dict[str, object]:
    """静态校验：尺寸、透明通道、圆角、安全区与 iOS 不透明。"""
    report: dict[str, object] = {"checks": [], "summary": {}}
    checks: list[dict[str, object]] = report["checks"]  # type: ignore[assignment]

    def check(name: str, passed: bool, detail: str) -> None:
        checks.append({"name": name, "passed": bool(passed), "detail": detail})

    # 必需资源存在性
    required = [
        MASTER / "icon-square-1024.png",
        MASTER / "icon-rounded-1024.png",
        MASTER / "icon-transparent-1024.png",
        IOS / "Contents.json",
        WEB / "site.webmanifest",
        WEB / "favicon-16.png",
        WEB / "favicon-32.png",
    ]
    for path in required:
        check(
            f"存在 {path.relative_to(BRAND)}",
            path.exists(),
            "文件存在" if path.exists() else "缺失",
        )

    # Android 尺寸与自适应层
    for density, (legacy_size, adaptive_size) in ANDROID_DENSITIES.items():
        folder = ANDROID / f"mipmap-{density}"
        for name, expected in (
            ("ic_launcher.png", legacy_size),
            ("ic_launcher_round.png", legacy_size),
            ("ic_launcher_foreground.png", adaptive_size),
            ("ic_launcher_background.png", adaptive_size),
            ("ic_launcher_monochrome.png", adaptive_size),
        ):
            target = folder / name
            actual = Image.open(target).size if target.exists() else (0, 0)
            check(
                f"Android {density}/{name}",
                actual == (expected, expected),
                f"期望 {expected}x{expected}，实际 {actual[0]}x{actual[1]}",
            )
        notification = ANDROID / f"drawable-{density}" / "ic_stat_mathcoach.png"
        notification_size = legacy_size // 2
        notification_actual = (
            Image.open(notification).size if notification.exists() else (0, 0)
        )
        check(
            f"Android {density}/通知栏小图标",
            notification_actual == (notification_size, notification_size),
            f"期望 {notification_size}x{notification_size}，"
            f"实际 {notification_actual[0]}x{notification_actual[1]}",
        )
    foreground = Image.open(
        ANDROID / "mipmap-xxxhdpi" / "ic_launcher_foreground.png"
    ).convert("RGBA")
    safe = round(foreground.width * 66 / 108)
    offset = (foreground.width - safe) // 2
    alpha = np.asarray(foreground.getchannel("A"))[offset : offset + safe, offset : offset + safe]
    coverage = float((alpha > 8).mean())
    check(
        "Android 自适应安全区有一定内容",
        coverage > 0.15,
        f"66/108 安全区内不透明像素占比 {coverage:.1%}",
    )

    # iOS：全部为不透明 RGB
    ios_bad = []
    for entry in VERIFY:
        if entry["path"].startswith("ios/") and entry["path"].endswith(".png"):
            if entry["has_alpha"]:
                ios_bad.append(entry["path"])
    check("iOS 全部无 alpha 通道", not ios_bad, "；".join(ios_bad) or "全部不透明")

    # 圆角版本四角透明
    rounded_image = Image.open(MASTER / "icon-rounded-1024.png").convert("RGBA")
    corners = [
        rounded_image.getpixel((0, 0))[3],
        rounded_image.getpixel((1023, 0))[3],
        rounded_image.getpixel((0, 1023))[3],
        rounded_image.getpixel((1023, 1023))[3],
    ]
    check("圆角版四角透明", max(corners) == 0, f"alpha={corners}")

    # 透明版确实有透明区域
    transparent = Image.open(MASTER / "icon-transparent-1024.png").convert("RGBA")
    transparency = float(
        (np.asarray(transparent.getchannel("A")) < 8).mean()
    )
    check(
        "透明背景版包含透明区域",
        transparency > 0.05,
        f"透明像素占比 {transparency:.1%}",
    )

    # iOS Contents.json 引用文件齐全
    contents = json.loads((IOS / "Contents.json").read_text(encoding="utf-8"))
    missing = [
        item["filename"]
        for item in contents.get("images", [])
        if not (IOS / item["filename"]).exists()
    ]
    check(
        "Contents.json 引用文件齐全",
        not missing,
        "全部存在" if not missing else "缺失：" + "、".join(missing),
    )

    report["summary"] = {
        "asset_count": len(VERIFY),
        "checks": len(checks),
        "passed": sum(1 for item in checks if item["passed"]),
        "failed": sum(1 for item in checks if not item["passed"]),
    }
    return report


def write_manifest(report: dict[str, object]) -> None:
    """写入资源清单与静态校验结果。"""
    manifest = {
        "name": "MathCoach 原创二次元角色应用图标",
        "source": "assets/branding/mathcoach-mascot/source/mascot-chroma.jpg",
        "design": {
            "character": "青绿色短发、金色 π 发夹、琥珀色眼睛、藏青制服与珊瑚色领结的原创数学陪练少女",
            "background": "奶油色数学纸、浅网格、金色 π 与珊瑚弧线",
            "palette": {
                "cream": "#FCF3DE",
                "navy": "#122D4E",
                "gold": "#C99838",
                "coral": "#E07058",
                "teal": "#149696",
            },
        },
        "assets": VERIFY,
        "static_verification": report,
    }
    (BRAND / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def write_zip() -> Path:
    """打包除 pack 与 source 绿幕原图外的全部交付资源。"""
    target = PACK / "mathcoach-app-icon-pack.zip"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(BRAND.rglob("*")):
            if not path.is_file():
                continue
            relative = path.relative_to(BRAND)
            if relative.parts[0] in {"pack"}:
                continue
            if relative.as_posix() == "source/mascot-chroma.jpg":
                continue
            archive.write(path, relative.as_posix())
    return target


def _configure_utf8_stdio() -> None:
    """统一标准输出为 UTF-8，避免非 UTF-8 控制台或重定向打印中文失败。"""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8")
            except (ValueError, OSError):
                pass


def main() -> int:
    """构建、校验并输出摘要。"""
    _configure_utf8_stdio()
    parser = argparse.ArgumentParser(description="生成 MathCoach 全平台应用图标")
    parser.add_argument("--no-zip", action="store_true", help="不生成资源包 zip")
    args = parser.parse_args()

    VERIFY.clear()
    build()
    report = verify()
    write_manifest(report)
    if not args.no_zip:
        target = write_zip()
        print(f"资源包：{target.relative_to(ROOT)}")
    summary = report["summary"]
    print(
        "静态校验："
        f"{summary['passed']}/{summary['checks']} 通过，"
        f"失败 {summary['failed']} 项；共 {summary['asset_count']} 个资源"
    )
    return 0 if summary["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
