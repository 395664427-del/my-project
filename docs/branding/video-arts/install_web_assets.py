#!/usr/bin/env python3
"""把定稿品牌资产安装到 web/ 静态资源目录。

- 浅色 / 深色组合标按内容边界裁紧（去掉方形大留白），适配顶栏 height:26px 的 contain 规则。
- 图形标与 favicon 原样拷贝；showcase 深色 mark 单独刷新。

运行：python3 docs/branding/video-arts/install_web_assets.py
"""

from pathlib import Path

from PIL import Image

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
WEB_ASSETS = ROOT / "web" / "assets"
SHOWCASE_IMG = ROOT / "web" / "showcase" / "assets" / "img"

MARGIN = 48


def crop_light(src: Path, dst: Path) -> None:
    im = Image.open(src).convert("RGBA")
    # 透明底按 alpha 内容边界裁紧，保留透明通道
    mask = im.getchannel("A")
    bbox = mask.getbbox()
    if bbox:
        left, top, right, bottom = bbox
        left = max(0, left - MARGIN)
        top = max(0, top - MARGIN)
        right = min(im.width, right + MARGIN)
        bottom = min(im.height, bottom + MARGIN)
        im = im.crop((left, top, right, bottom))
    im.save(dst)


def crop_dark(src: Path, dst: Path) -> None:
    im = Image.open(src).convert("RGB")
    # 深底上的亮文字 / 浅色标记：亮度过阈取内容边界
    mask = im.convert("L").point(lambda p: 255 if p > 110 else 0)
    bbox = mask.getbbox()
    if bbox:
        left, top, right, bottom = bbox
        left = max(0, left - MARGIN)
        top = max(0, top - MARGIN)
        right = min(im.width, right + MARGIN)
        bottom = min(im.height, bottom + MARGIN)
        im = im.crop((left, top, right, bottom))
    im.save(dst)


def main() -> None:
    WEB_ASSETS.mkdir(parents=True, exist_ok=True)
    SHOWCASE_IMG.mkdir(parents=True, exist_ok=True)

    crop_light(HERE / "light-logo.png", WEB_ASSETS / "logo.png")
    crop_dark(HERE / "dark-logo.png", WEB_ASSETS / "logo-dark.png")

    Image.open(HERE / "favicon.png").save(WEB_ASSETS / "favicon.png")
    Image.open(HERE / "mark-light.png").save(WEB_ASSETS / "mark-light.png")
    Image.open(HERE / "mark-dark.png").save(SHOWCASE_IMG / "mark-dark.png")

    for p in [
        WEB_ASSETS / "logo.png",
        WEB_ASSETS / "logo-dark.png",
        WEB_ASSETS / "favicon.png",
        WEB_ASSETS / "mark-light.png",
        SHOWCASE_IMG / "mark-dark.png",
    ]:
        print(f"installed: {p.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
