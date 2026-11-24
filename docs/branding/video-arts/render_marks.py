#!/usr/bin/env python3
"""Video Arts 图形标 / 组合标栅格化脚本。

以 mark-light.svg / mark-dark.svg 的同一套几何为准，用 PIL 渲染真透明底 PNG。
SVG 为矢量源文件；本脚本产出工作用位图（mark-*.png、favicon.png、lockup）。

色板锚点（web/app/tokens.css）：
  主蓝 #0A59F7  品牌紫 #7326FF  浅蓝灰 #C9D4E8
  浅蓝 #7CC4FF  浅紫 #B99CFF  墨 #1D2433  近白 #EAF1FE
"""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

S = 4                      # viewBox 256 -> 1024
SIZE = 256 * S

BLUE = (10, 89, 247)
PURPLE = (115, 38, 255)
GRAY = (201, 212, 232)
LBLUE = (124, 196, 255)
LPURPLE = (185, 156, 255)
WHITE = (255, 255, 255)
INK = (29, 36, 51)
NEAR_WHITE = (234, 241, 254)

# 几何（viewBox 256 坐标系，与 SVG 一致）
FRAME_W = 128
FRAME_H = 92
BACK = (80, 64)
MID = (64, 78)
FRONT = (48, 92)
TRIANGLE = [(95, 120), (95, 156), (129, 138)]
RADIUS = 18
STROKE = 6

FONT_PATH = "/System/Library/Fonts/HelveticaNeue.ttc"
FONT_INDEX = 1  # Bold


def lerp(c1, c2, t):
    return tuple(round(c1[i] + (c2[i] - c1[i]) * t) for i in range(3))


def diagonal_gradient(w, h, c1, c2):
    img = Image.new("RGB", (w, h))
    px = img.load()
    for y in range(h):
        for x in range(w):
            t = (x / w + y / h) / 2
            px[x, y] = lerp(c1, c2, t)
    return img


def _box(origin):
    x, y = origin
    return [x * S, y * S, (x + FRAME_W) * S, (y + FRAME_H) * S]


def render_mark(palette):
    img = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    # 后层 / 中层：描边框
    d.rounded_rectangle(_box(BACK), radius=RADIUS * S,
                        outline=palette["back"], width=STROKE * S)
    d.rounded_rectangle(_box(MID), radius=RADIUS * S,
                        outline=palette["mid"], width=STROKE * S)

    # 前层：渐变填充 + 圆角蒙版
    fx, fy = FRONT
    grad = diagonal_gradient(FRAME_W * S, FRAME_H * S, palette["f1"], palette["f2"])
    mask = Image.new("L", (SIZE, SIZE), 0)
    md = ImageDraw.Draw(mask)
    md.rounded_rectangle(_box(FRONT), radius=RADIUS * S, fill=255)
    crop = mask.crop((fx * S, fy * S, (fx + FRAME_W) * S, (fy + FRAME_H) * S))
    img.paste(grad, (fx * S, fy * S), crop)

    # 播放三角（白色负形）
    d.polygon([(x * S, y * S) for x, y in TRIANGLE], fill=WHITE)
    return img


def _content_bbox(im: Image.Image) -> tuple[int, int, int, int]:
    alpha = im.getchannel("A")
    return alpha.getbbox()


def _tight(im: Image.Image, pad_ratio: float = 0.06) -> Image.Image:
    """按不透明内容裁紧，四周留少量净空（按内容边长比例）。"""
    bbox = _content_bbox(im)
    if not bbox:
        return im
    left, top, right, bottom = bbox
    cw, ch = right - left, bottom - top
    pad = round(min(cw, ch) * pad_ratio)
    left = max(0, left - pad)
    top = max(0, top - pad)
    right = min(im.width, right + pad)
    bottom = min(im.height, bottom + pad)
    return im.crop((left, top, right, bottom))


def _fit(mark: Image.Image, box_h: int) -> Image.Image:
    bbox = _content_bbox(mark)
    cropped = mark.crop(bbox)
    ratio = box_h / cropped.height
    return cropped.resize(
        (round(cropped.width * ratio), box_h), Image.LANCZOS)


def render_lockup(mark: Image.Image, *, dark: bool) -> Image.Image:
    # 逻辑画布 640×240，按 2x 渲染后缩到 1280×480
    scale = 2
    W, H = 640 * scale, 240 * scale
    canvas = Image.new("RGBA", (W, H), (0, 0, 0, 0))

    if dark:
        bg = Image.new("RGB", (W, H))
        bp = bg.load()
        stops = [(0.0, (14, 27, 61)), (0.55, (16, 42, 99)), (1.0, (42, 30, 99))]
        for y in range(H):
            for x in range(W):
                t = (x / W + y / H) / 2
                for i in range(len(stops) - 1):
                    t0, c0 = stops[i]
                    t1, c1 = stops[i + 1]
                    if t0 <= t <= t1:
                        k = (t - t0) / (t1 - t0)
                        bp[x, y] = lerp(c0, c1, k)
                        break
        canvas.paste(bg, (0, 0))

    # 图形标：左侧垂直居中，高 160（逻辑）
    box_h = 160 * scale
    fitted = _fit(mark, box_h)
    mx = 32 * scale
    my = (H - fitted.height) // 2
    canvas.alpha_composite(fitted, (mx, my))

    # 字标：紧跟图形标右侧，留固定间距
    font = ImageFont.truetype(FONT_PATH, 62 * scale, index=FONT_INDEX)
    text = "Video Arts"
    tx = mx + fitted.width + 28 * scale
    td = ImageDraw.Draw(canvas)
    bbox = td.textbbox((0, 0), text, font=font)
    th = bbox[3] - bbox[1]
    ty = (H - th) // 2 - bbox[1]
    td.text((tx, ty), text, font=font,
            fill=NEAR_WHITE if dark else INK)
    return canvas


LIGHT = {"back": GRAY, "mid": BLUE, "f1": BLUE, "f2": PURPLE}
DARK = {"back": LPURPLE, "mid": LBLUE, "f1": LBLUE, "f2": LPURPLE}

HERE = Path(__file__).resolve().parent

if __name__ == "__main__":
    light = _tight(render_mark(LIGHT))
    dark = _tight(render_mark(DARK))
    light.save(HERE / "mark-light.png")
    dark.save(HERE / "mark-dark.png")
    light.resize((64, 64), Image.LANCZOS).save(HERE / "favicon.png")

    render_lockup(light, dark=False).save(HERE / "light-logo.png")
    render_lockup(dark, dark=True).save(HERE / "dark-logo.png")
    print("done: mark-light.png, mark-dark.png, favicon.png, light-logo.png, dark-logo.png")
