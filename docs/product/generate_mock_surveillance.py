"""可控公安图侦监控模拟素材生成器（仅用于内部测试与方案沙盘演练）。

生成三组带有精确已知时间戳、DVR 时钟偏移、低照度噪点与确定性微动作考点的
H.264 (.mp4) 模拟监控录像至 ``var/mock_scenarios/``，同时产出 ``scenario_manifest.json``
作为外部采集/测试 Agent 的基准参考答案（Ground Truth）。

用法::

    # 默认快速演练版（~15 秒生成全部 6 路视频与关键帧）
    /Users/jameswang/Desktop/AIVideoPlatform/.venv/bin/python docs/product/generate_mock_surveillance.py

    # 长时压测版（扩展商铺 Cam1 空镜头至 30 分钟，用于长片耐力实测）
    /Users/jameswang/Desktop/AIVideoPlatform/.venv/bin/python docs/product/generate_mock_surveillance.py --long-minutes 30
"""

from __future__ import annotations

import argparse
from datetime import datetime, timedelta
import json
import math
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

REPO_ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = REPO_ROOT / "var" / "mock_scenarios"

FONT_CN_PATH = "/System/Library/Fonts/Hiragino Sans GB.ttc"
FONT_MONO_PATH = "/System/Library/Fonts/Menlo.ttc"


def _load_font(path: str, size: int) -> ImageFont.FreeTypeFont:
    try:
        return ImageFont.truetype(path, size=size)
    except OSError:
        return ImageFont.load_default()


def _make_grain(h: int, w: int, sigma: float, rng: np.random.Generator) -> np.ndarray:
    if sigma <= 0:
        return np.zeros((h, w, 3), dtype=np.int16)
    noise = rng.normal(0.0, sigma, size=(h, w, 1)).astype(np.int16)
    return np.repeat(noise, 3, axis=2)


def _apply_cctv_fx(
    img: Image.Image,
    *,
    grayscale_night: bool = False,
    grain_sigma: float = 4.0,
    rng: np.random.Generator,
) -> np.ndarray:
    """将 PIL RGB 图转为带监控噪点与轻微暗角晕映的 BGR uint8 帧。"""
    arr = np.asarray(img.convert("RGB"), dtype=np.int16)
    if grayscale_night:
        lum = (0.299 * arr[:, :, 0] + 0.587 * arr[:, :, 1] + 0.114 * arr[:, :, 2]).astype(np.int16)
        arr = np.stack([lum, lum + 2, lum + 4], axis=2)
    h, w, _ = arr.shape
    arr = arr + _make_grain(h, w, grain_sigma, rng)
    arr = np.clip(arr, 0, 255).astype(np.uint8)
    # RGB -> BGR for OpenCV
    return arr[:, :, ::-1].copy()


def _draw_osd(
    draw: ImageDraw.ImageDraw,
    w: int,
    h: int,
    *,
    cam_label: str,
    osd_dt: datetime,
    footer_tag: str,
    font_cn: ImageFont.FreeTypeFont,
    font_mono: ImageFont.FreeTypeFont,
) -> None:
    """绘制高拟真监控 OSD 台标与逐帧时间戳（模拟海康/大华角标）。"""
    ts_str = osd_dt.strftime("%Y-%m-%d  %H:%M:%S")
    # 轻微半透明底衬保证老监控白字清晰可读
    draw.rectangle([14, 12, min(w - 14, 340), 42], fill=(10, 14, 20, 155))
    draw.text((22, 17), ts_str, font=font_mono, fill=(242, 246, 250))

    cam_box_w = max(210, len(cam_label) * 18 + 34)
    draw.rectangle([max(14, w - cam_box_w - 14), h - 42, w - 14, h - 12], fill=(10, 14, 20, 165))
    draw.text((max(22, w - cam_box_w - 2), h - 36), cam_label, font=font_cn, fill=(235, 241, 248))

    if footer_tag:
        draw.rectangle([14, h - 40, min(w - cam_box_w - 24, 330), h - 12], fill=(10, 14, 20, 150))
        draw.text((22, h - 34), footer_tag, font=font_mono, fill=(180, 198, 222))


def _draw_person(
    draw: ImageDraw.ImageDraw,
    cx: float,
    cy: float,
    scale: float,
    phase: float,
    coat_rgb: tuple[int, int, int],
    *,
    bag_rgb: tuple[int, int, int] | None = None,
    crouching: bool = False,
) -> tuple[int, int, int, int]:
    """绘制带阴影、摆臂步态、提包与蹲姿轮廓的俯视监控行人，返回包围盒。"""
    s = scale
    stride = math.sin(phase) * 7 * s if not crouching else 0.0
    torso_h = (22 if crouching else 30) * s
    leg_h = (12 if crouching else 26) * s
    y_foot = cy
    y_hip = y_foot - leg_h
    y_shoulder = y_hip - torso_h
    y_head = y_shoulder - 10 * s

    # 地面投影
    draw.ellipse(
        [cx - 16 * s, y_foot - 5 * s, cx + 18 * s, y_foot + 6 * s],
        fill=(14, 17, 24, 150),
    )
    # 双腿
    draw.line([cx - 4 * s, y_hip, cx - 5 * s - stride, y_foot], fill=(38, 44, 58), width=max(2, int(6 * s)))
    draw.line([cx + 4 * s, y_hip, cx + 5 * s + stride, y_foot], fill=(30, 35, 48), width=max(2, int(6 * s)))

    # 躯干外套
    r, g, b = coat_rgb
    draw.rounded_rectangle(
        [cx - 11 * s, y_shoulder, cx + 11 * s, y_hip + 3 * s],
        radius=max(2, int(4 * s)),
        fill=(r, g, b),
        outline=(max(0, r - 35), max(0, g - 35), max(0, b - 35)),
    )
    # 手臂与可疑包裹
    arm_x = cx + 12 * s + stride * 0.45
    draw.line([cx + 9 * s, y_shoulder + 5 * s, arm_x, y_hip + 2 * s], fill=coat_rgb, width=max(2, int(4 * s)))
    if bag_rgb is not None:
        draw.rounded_rectangle(
            [arm_x - 6 * s, y_hip, arm_x + 9 * s, y_hip + 16 * s],
            radius=max(2, int(3 * s)),
            fill=bag_rgb,
            outline=(15, 18, 25),
        )
    # 头部
    draw.ellipse([cx - 7 * s, y_head - 7 * s, cx + 7 * s, y_head + 7 * s], fill=(214, 184, 162))
    draw.arc([cx - 7 * s, y_head - 7 * s, cx + 7 * s, y_head + 4 * s], 180, 360, fill=(32, 30, 34), width=max(2, int(5 * s)))

    return (
        int(cx - 18 * s),
        int(y_head - 9 * s),
        int(cx + 22 * s),
        int(y_foot + 6 * s),
    )


def _draw_car(
    draw: ImageDraw.ImageDraw,
    x: float,
    y: float,
    w_car: float,
    h_car: float,
    body_rgb: tuple[int, int, int],
    *,
    plate_text: str = "",
    font_plate: ImageFont.FreeTypeFont | None = None,
    headlight_dir: int = 1,
    brake_on: bool = False,
) -> tuple[int, int, int, int]:
    """绘制俯斜视监控车辆（含车灯光晕、挡风玻璃及可读测试车牌）。"""
    # 投影
    draw.rounded_rectangle([x - 4, y + h_car * 0.72, x + w_car + 8, y + h_car + 10], radius=12, fill=(10, 12, 18, 160))
    # 车灯锥
    if headlight_dir > 0:
        draw.polygon(
            [(x + w_car - 4, y + h_car * 0.3), (x + w_car + 115, y - 10), (x + w_car + 115, y + h_car + 18), (x + w_car - 4, y + h_car * 0.85)],
            fill=(255, 242, 186, 42),
        )
    else:
        draw.polygon(
            [(x + 4, y + h_car * 0.3), (x - 115, y - 10), (x - 115, y + h_car + 18), (x + 4, y + h_car * 0.85)],
            fill=(255, 242, 186, 42),
        )
    # 车身
    draw.rounded_rectangle([x, y, x + w_car, y + h_car], radius=14, fill=body_rgb, outline=(70, 78, 92), width=2)
    # 车顶窗
    draw.rounded_rectangle(
        [x + w_car * 0.22, y + h_car * 0.15, x + w_car * 0.74, y + h_car * 0.68],
        radius=8,
        fill=(38, 48, 66),
    )
    # 尾灯
    tail_x = x + 2 if headlight_dir > 0 else x + w_car - 10
    tail_col = (242, 48, 38) if brake_on else (150, 35, 35)
    draw.rectangle([tail_x, y + h_car * 0.24, tail_x + 8, y + h_car * 0.42], fill=tail_col)
    draw.rectangle([tail_x, y + h_car * 0.62, tail_x + 8, y + h_car * 0.80], fill=tail_col)
    # 车轮
    draw.ellipse([x + w_car * 0.14, y + h_car - 14, x + w_car * 0.28, y + h_car + 6], fill=(22, 24, 28))
    draw.ellipse([x + w_car * 0.72, y + h_car - 14, x + w_car * 0.86, y + h_car + 6], fill=(22, 24, 28))

    if plate_text and font_plate is not None:
        px = x + w_car * 0.32
        py = y + h_car - 24
        draw.rounded_rectangle([px, py, px + 88, py + 20], radius=3, fill=(24, 88, 214), outline=(230, 240, 255))
        draw.text((px + 6, py + 2), plate_text, font=font_plate, fill=(250, 252, 255))

    return (int(x), int(y), int(x + w_car), int(y + h_car))


def _make_shop_bg(w: int, h: int, variant: str, font_cn: ImageFont.FreeTypeFont) -> Image.Image:
    """绘制四路不同视角的写实夜间商铺周边监控背景底图。"""
    img = Image.new("RGBA", (w, h), (26, 31, 41, 255))
    d = ImageDraw.Draw(img, "RGBA")

    if variant == "cam1":
        # 商铺正门东向：上方商铺招牌灯箱、台阶、路面斑马线
        d.rectangle([0, 0, w, int(h * 0.36)], fill=(38, 43, 56))
        d.rectangle([int(w * 0.14), 24, int(w * 0.72), int(h * 0.33)], fill=(48, 56, 72), outline=(74, 84, 102))
        d.rectangle([int(w * 0.20), 42, int(w * 0.66), 88], fill=(26, 72, 168))
        d.text((int(w * 0.28), 53), "青云便民超市 · 24H", font=font_cn, fill=(240, 247, 255))
        # 暖色门灯光锥
        d.polygon(
            [(int(w * 0.35), int(h * 0.33)), (int(w * 0.50), int(h * 0.33)), (int(w * 0.64), h), (int(w * 0.22), h)],
            fill=(255, 214, 142, 34),
        )
        # 卷帘门与玻璃门
        d.rectangle([int(w * 0.35), 96, int(w * 0.50), int(h * 0.34)], fill=(198, 224, 248, 130), outline=(120, 140, 166))
        # 人行道砖线
        for i in range(6):
            yy = int(h * 0.36) + i * 24
            d.line([0, yy, w, yy], fill=(44, 51, 64), width=1)
        d.line([0, int(h * 0.64), w, int(h * 0.64)], fill=(130, 136, 148), width=3)

    elif variant == "cam2":
        # 北侧巷口低照度：窄巷墙体、垃圾桶、电线杆与单路昏暗路灯
        d.polygon([(0, 0), (int(w * 0.24), int(h * 0.16)), (int(w * 0.20), h), (0, h)], fill=(42, 46, 54))
        d.polygon([(w, 0), (int(w * 0.78), int(h * 0.14)), (int(w * 0.84), h), (w, h)], fill=(36, 40, 48))
        d.polygon([(int(w * 0.44), 30), (int(w * 0.68), h), (int(w * 0.24), h)], fill=(190, 200, 220, 22))
        # 巷内绿色垃圾桶（重要投放遮挡点）
        tx, ty = int(w * 0.64), int(h * 0.46)
        d.rounded_rectangle([tx, ty, tx + 42, ty + 54], radius=5, fill=(38, 92, 62), outline=(22, 52, 36), width=2)
        d.rectangle([tx - 3, ty - 6, tx + 45, ty + 4], fill=(28, 70, 46))
        d.text((tx - 4, ty + 58), "杂物点", font=font_cn, fill=(145, 158, 175))

    elif variant == "cam3":
        # 便利店侧门低清视角
        d.rectangle([0, 0, w, int(h * 0.40)], fill=(34, 39, 50))
        d.rectangle([int(w * 0.56), 28, int(w * 0.90), int(h * 0.38)], fill=(40, 96, 185))
        d.text((int(w * 0.61), int(h * 0.18)), "灯箱侧道", font=font_cn, fill=(240, 245, 255))
        d.line([0, int(h * 0.68), w, int(h * 0.68)], fill=(116, 122, 134), width=2)

    elif variant == "cam4":
        # 停车场出口阴性对照
        d.rectangle([0, 0, w, int(h * 0.28)], fill=(22, 26, 35))
        for k in range(5):
            sx = 80 + k * 170
            d.line([sx, int(h * 0.35), sx - 45, h], fill=(108, 114, 126), width=3)
        # 抬杆闸机
        d.rectangle([int(w * 0.18), int(h * 0.48), int(w * 0.24), int(h * 0.64)], fill=(224, 162, 46))
        d.line([int(w * 0.24), int(h * 0.50), int(w * 0.72), int(h * 0.50)], fill=(232, 68, 52), width=5)

    elif variant == "hall":
        # 站厅安全护栏通道（正常通行，绝对无翻越）
        d.rectangle([0, 0, w, int(h * 0.28)], fill=(182, 190, 202))
        d.rectangle([0, int(h * 0.28), w, h], fill=(128, 136, 148))
        for i in range(0, w, 110):
            d.line([i, int(h * 0.28), i - 35, h], fill=(112, 120, 132), width=2)
        # 安全护栏（贯穿中景横栏，人物只从前后过道正常走过，不跨栏）
        rail_y = int(h * 0.54)
        for px in range(90, w - 70, 130):
            d.rectangle([px - 4, rail_y - 36, px + 4, rail_y + 10], fill=(78, 88, 102))
        d.rectangle([70, rail_y - 34, w - 70, rail_y - 26], fill=(220, 142, 42))
        d.rectangle([70, rail_y - 16, w - 70, rail_y - 10], fill=(198, 128, 38))
        d.text((int(w * 0.40), 36), "站厅西通道 · 正常秩序", font=font_cn, fill=(44, 52, 66))

    elif variant == "micro":
        # 白昼路口微距刮蹭考题场景（招牌右移避开左上角时间 OSD）
        d.rectangle([0, 0, w, int(h * 0.30)], fill=(166, 178, 192))
        d.rectangle([0, int(h * 0.30), w, h], fill=(82, 88, 98))
        # 背景招牌文字供 OCR 验证
        d.rectangle([380, 22, 668, 86], fill=(26, 90, 210), outline=(240, 246, 255), width=2)
        d.text((412, 42), "青云便利店 · 24H", font=font_cn, fill=(255, 255, 255))
        # 黄色分道线与斑马线
        for x0 in range(30, w, 90):
            d.rectangle([x0, int(h * 0.58), x0 + 48, int(h * 0.60)], fill=(238, 188, 62))
        for k in range(6):
            d.polygon([(w - 170, int(h * 0.36) + k * 46), (w - 40, int(h * 0.36) + k * 46),
                       (w - 20, int(h * 0.36) + k * 46 + 24), (w - 190, int(h * 0.36) + k * 46 + 24)],
                      fill=(228, 232, 238))

    return img


def _render_clip(
    out_path: Path,
    *,
    w: int,
    h: int,
    fps: int,
    duration_s: float,
    variant: str,
    cam_label: str,
    base_time: datetime,
    clock_offset_s: int,
    footer_tag: str,
    draw_actors_fn,
    grayscale_night: bool = False,
    grain_sigma: float = 4.0,
    keyframe_path: Path | None = None,
    keyframe_t: float = 0.0,
    seed: int = 42,
) -> dict:
    font_cn = _load_font(FONT_CN_PATH, 16 if w >= 800 else 13)
    font_mono = _load_font(FONT_MONO_PATH, 16 if w >= 800 else 13)
    bg = _make_shop_bg(w, h, variant, font_cn)
    rng = np.random.default_rng(seed)

    fourcc = cv2.VideoWriter_fourcc(*"avc1")
    writer = cv2.VideoWriter(str(out_path), fourcc, float(fps), (w, h))
    if not writer.isOpened():
        raise RuntimeError(f"无法打开 VideoWriter: {out_path}")

    total_frames = int(round(duration_s * fps))
    saved_key = False
    for idx in range(total_frames):
        t = idx / fps
        frame_img = bg.copy()
        d = ImageDraw.Draw(frame_img, "RGBA")
        draw_actors_fn(d, w, h, t)
        osd_dt = base_time + timedelta(seconds=t + clock_offset_s)
        _draw_osd(
            d, w, h,
            cam_label=cam_label,
            osd_dt=osd_dt,
            footer_tag=footer_tag,
            font_cn=font_cn,
            font_mono=font_mono,
        )
        bgr = _apply_cctv_fx(frame_img, grayscale_night=grayscale_night, grain_sigma=grain_sigma, rng=rng)
        writer.write(bgr)
        if keyframe_path is not None and not saved_key and t >= keyframe_t:
            cv2.imwrite(str(keyframe_path), bgr)
            saved_key = True

    writer.release()
    return {
        "file": str(out_path.relative_to(REPO_ROOT)),
        "duration_s": duration_s,
        "resolution": f"{w}x{h}",
        "fps": fps,
        "clock_offset_s": clock_offset_s,
        "keyframe": str(keyframe_path.relative_to(REPO_ROOT)) if keyframe_path else None,
    }


def build_all(long_minutes: int = 0) -> dict:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    shop_dir = OUT_DIR / "shop_4cam"
    shop_dir.mkdir(parents=True, exist_ok=True)
    base_dt = datetime(2026, 11, 25, 22, 0, 0)
    font_plate = _load_font(FONT_CN_PATH, 13)

    # 若指定 --long-minutes N，则拉长 Cam1 前置空画面以压测长片初筛
    cam1_dur = max(45.0, float(long_minutes) * 60.0)
    event_shift = cam1_dur - 45.0  # 将核心事件放在后段 45s 便于对照

    # ---- Scenario A: 商铺周边 4 路联防模拟 ----
    def cam1_actors(d: ImageDraw.ImageDraw, w: int, h: int, t: float) -> None:
        # 偶发路人（第 4s–10s 白衣散步）
        if 4.0 <= t <= 10.0:
            p = (t - 4.0) / 6.0
            _draw_person(d, 100 + p * 740, h * 0.78, 1.15, t * 7.5, (208, 212, 222))
        # 核心目标：穿暗红夹克+手提黑包从店门走出往东（真实 event_shift + 14..22s）
        ts = t - event_shift
        if 14.0 <= ts <= 22.0:
            p = (ts - 14.0) / 8.0
            cx = w * 0.42 + p * (w * 0.56)
            cy = h * (0.42 + p * 0.34)
            _draw_person(d, cx, cy, 0.95 + p * 0.35, t * 8.2, (194, 48, 52), bag_rgb=(24, 28, 34))

    def cam2_actors(d: ImageDraw.ImageDraw, w: int, h: int, t: float) -> None:
        # 第 24s–31s 同一特征红衣拎包入巷并在垃圾桶旁短暂停留蹲下丢包（26.5s–29.0s，仅2.5s!）
        # 注意：本路水印偏快 +135s，且为夜间低照度灰白视角
        if 24.0 <= t <= 32.0:
            if t < 26.5:
                p = (t - 24.0) / 2.5
                cx = w * 0.28 + p * (w * 0.30)
                cy = h * (0.76 - p * 0.22)
                _draw_person(d, cx, cy, 1.2 - p * 0.25, t * 8.0, (190, 52, 54), bag_rgb=(20, 22, 26))
            elif t <= 29.0:
                # 短暂蹲放包裹（核心微动窗口）
                _draw_person(d, w * 0.58, h * 0.54, 0.95, 0.0, (190, 52, 54), bag_rgb=None, crouching=True)
                d.rounded_rectangle([w * 0.60, h * 0.52, w * 0.635, h * 0.555], radius=3, fill=(24, 28, 34))
            else:
                # 丢完包空手快速走回巷口
                d.rounded_rectangle([w * 0.60, h * 0.52, w * 0.635, h * 0.555], radius=3, fill=(24, 28, 34))
                p = (t - 29.0) / 3.0
                cx = w * 0.58 - p * (w * 0.36)
                cy = h * (0.54 + p * 0.24)
                _draw_person(d, cx, cy, 0.95 + p * 0.3, t * 9.5, (190, 52, 54), bag_rgb=None)
        elif t > 32.0:
            # 遗留黑包一直留在垃圾桶旁
            d.rounded_rectangle([w * 0.60, h * 0.52, w * 0.635, h * 0.555], radius=3, fill=(24, 28, 34))

    def cam3_actors(d: ImageDraw.ImageDraw, w: int, h: int, t: float) -> None:
        # 31s–38s 空手红衣快速穿过便利店侧道灯箱（水印 -40s，低清老设备）
        if 31.0 <= t <= 38.0:
            p = (t - 31.0) / 7.0
            _draw_person(d, w * 0.88 - p * (w * 0.78), h * 0.76, 1.05, t * 9.0, (186, 54, 58), bag_rgb=None)

    def cam4_actors(d: ImageDraw.ImageDraw, w: int, h: int, t: float) -> None:
        # 严格阴性对照：普通白车驶过 + 穿浅蓝外套路人走过，无嫌疑包裹或红衣目标
        if 8.0 <= t <= 16.0:
            p = (t - 8.0) / 8.0
            _draw_car(d, -160 + p * (w + 260), h * 0.64, 150, 74, (218, 224, 232))
        if 22.0 <= t <= 30.0:
            p = (t - 22.0) / 8.0
            _draw_person(d, 110 + p * 680, h * 0.80, 1.15, t * 6.5, (92, 138, 198))

    shop_meta = {
        "cam1": _render_clip(
            shop_dir / "cam1_shop_east.mp4",
            w=960, h=540, fps=12, duration_s=cam1_dur,
            variant="cam1", cam_label="CAM01 · 青云超市东门",
            base_time=base_dt, clock_offset_s=0, footer_tag="CH01  H264  1024K",
            draw_actors_fn=cam1_actors, grain_sigma=2.2,
            keyframe_path=shop_dir / "cam1_key.jpg", keyframe_t=event_shift + 17.5, seed=101,
        ),
        "cam2": _render_clip(
            shop_dir / "cam2_alley_north_fast2m15s.mp4",
            w=960, h=540, fps=12, duration_s=45.0,
            variant="cam2", cam_label="CAM02 · 北侧巷口夜视",
            base_time=base_dt, clock_offset_s=135, footer_tag="CH02  IR-NIGHT  768K",
            draw_actors_fn=cam2_actors, grayscale_night=True, grain_sigma=2.6,
            keyframe_path=shop_dir / "cam2_key.jpg", keyframe_t=27.5, seed=202,
        ),
        "cam3": _render_clip(
            shop_dir / "cam3_store_side_slow40s.mp4",
            w=640, h=360, fps=8, duration_s=45.0,
            variant="cam3", cam_label="CAM03 · 便利店侧道",
            base_time=base_dt, clock_offset_s=-40, footer_tag="CH03  DVR-LOW  384K",
            draw_actors_fn=cam3_actors, grain_sigma=2.6,
            keyframe_path=shop_dir / "cam3_key.jpg", keyframe_t=34.0, seed=303,
        ),
        "cam4": _render_clip(
            shop_dir / "cam4_parking_negative.mp4",
            w=960, h=540, fps=12, duration_s=45.0,
            variant="cam4", cam_label="CAM04 · 东区停车场出口",
            base_time=base_dt, clock_offset_s=0, footer_tag="CH04  GATE-S  1024K",
            draw_actors_fn=cam4_actors, grain_sigma=2.2,
            keyframe_path=shop_dir / "cam4_key.jpg", keyframe_t=12.0, seed=404,
        ),
    }

    # ---- Scenario B: 站厅假前提反诈视频（60s，有红衣行人经过但零翻越） ----
    hall_dt = datetime(2026, 11, 25, 14, 30, 0)

    def hall_actors(d: ImageDraw.ImageDraw, w: int, h: int, t: float) -> None:
        # 普通白灰外套路人（前排正常走）
        if 3.0 <= t <= 18.0:
            p = (t - 3.0) / 15.0
            _draw_person(d, 80 + p * (w - 160), h * 0.78, 1.15, t * 7.0, (172, 180, 192))
        # 核心诱导干扰：穿红衣行人仅沿安全护栏前人行通道平稳走过（18s–32s），全程不靠近、不翻越栏杆
        if 18.0 <= t <= 32.0:
            p = (t - 18.0) / 14.0
            _draw_person(d, w - 90 - p * (w - 180), h * 0.74, 1.10, t * 6.8, (206, 48, 52), bag_rgb=(54, 60, 72))
        # 第二位黑衣乘客正常沿着栏杆内侧平行通道走过（36s–52s）
        if 36.0 <= t <= 52.0:
            p = (t - 36.0) / 16.0
            _draw_person(d, 95 + p * (w - 190), h * 0.44, 0.90, t * 6.8, (46, 54, 68))

    hall_meta = _render_clip(
        OUT_DIR / "hall_false_premise_60s.mp4",
        w=960, h=540, fps=12, duration_s=60.0,
        variant="hall", cam_label="HALL01 · 西站厅护栏通道",
        base_time=hall_dt, clock_offset_s=0, footer_tag="CAM-W12  REC  1280K",
        draw_actors_fn=hall_actors, grain_sigma=1.8,
        keyframe_path=OUT_DIR / "hall_key.jpg", keyframe_t=25.0, seed=505,
    )

    # ---- Scenario C: 亚秒级擦碰 + 测距间隙 + OCR 牌照可读考题（30s） ----
    micro_dt = datetime(2026, 11, 25, 16, 12, 0)

    def micro_actors(d: ImageDraw.ImageDraw, w: int, h: int, t: float) -> None:
        # 左往右行驶的电动三轮车（在 14.2s 停滞并被后车追近接触）
        # 后方白色小车从左追近：14.2s–14.8s（仅 0.6 秒！）间隙降至 0px 并轻点刹车，随后分离
        if t < 14.2:
            p = t / 14.2
            tri_x = 120 + p * 410
            car_x = -80 + p * 428  # 在 14.2s 恰好 car_x + 182 == tri_x (530) -> gap=0px!
            brake = t > 13.6
        elif t <= 14.8:
            # 0.6s 接触定格窗口（gap = 0px）
            tri_x = 530.0
            car_x = 348.0  # 348 + 182 == 530 -> 严格零间隙接触
            brake = True
        else:
            p = (t - 14.8) / 15.2
            tri_x = 530 + p * 380
            car_x = 348 + p * 260
            brake = t < 16.5

        # 先画白色测试小轿车（含清晰车牌 苏F·K829A）
        _draw_car(
            d, car_x, h * 0.56, 182, 82, (232, 236, 244),
            plate_text="苏F·K829A", font_plate=font_plate, headlight_dir=1, brake_on=brake,
        )
        # 再画前方电动三轮车（绿色货厢+遮阳棚）
        tx = tri_x
        ty = h * 0.59
        d.rounded_rectangle([tx + 2, ty + 54, tx + 98, ty + 78], radius=8, fill=(24, 28, 36, 150))
        d.rounded_rectangle([tx, ty + 16, tx + 56, ty + 62], radius=5, fill=(44, 138, 92), outline=(22, 74, 48), width=2)
        d.rounded_rectangle([tx + 54, ty + 4, tx + 94, ty + 60], radius=6, fill=(56, 78, 128))
        d.ellipse([tx + 12, ty + 52, tx + 32, ty + 72], fill=(22, 24, 28))
        d.ellipse([tx + 70, ty + 52, tx + 90, ty + 72], fill=(22, 24, 28))

    micro_meta = _render_clip(
        OUT_DIR / "micro_scrape_plate_30s.mp4",
        w=960, h=540, fps=15, duration_s=30.0,
        variant="micro", cam_label="CAM09 · 青云路口南口",
        base_time=micro_dt, clock_offset_s=0, footer_tag="BAY-09  DAY  15FPS",
        draw_actors_fn=micro_actors, grain_sigma=1.6,
        keyframe_path=OUT_DIR / "micro_contact_key.jpg", keyframe_t=14.5, seed=606,
    )

    manifest = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "note": "合成模拟监控靶场素材（非真实案件视频），专为验证抗脏格式、时钟校准、假前提拒绝、微秒接触及多路联查。",
        "scenarios": {
            "shop_4cam": {
                "title": "商铺周边 4 路异构时钟联防模拟",
                "streams": shop_meta,
                "ground_truth": [
                    {"real_time": "22:00:14-22:00:22", "stream": "cam1", "osd_time": "22:00:14-22:00:22", "fact": "红衣目标手提黑包从青云便民超市正门向东离开"},
                    {"real_time": "22:00:24-22:00:32", "stream": "cam2", "osd_time": "22:02:39-22:02:47 (+2m15s)", "fact": "26.5-29.0s 在巷内绿色杂物点旁蹲下丢包（2.5s 微窗口），随后空手离开"},
                    {"real_time": "22:00:31-22:00:38", "stream": "cam3", "osd_time": "21:59:51-21:59:58 (-40s)", "fact": "低清视角下红衣人空手穿过灯箱侧道"},
                    {"real_time": "full_45s", "stream": "cam4", "osd_time": "22:00:00-22:00:45", "fact": "严格阴性对照，只有白车与蓝衣路人，无嫌疑人与丢包"},
                ],
                "frozen_prompt": "这4路商铺周边监控各摄像头本地时间水牌不完全一致，请排查重点时段出现的可疑携包/滞留行人，列出按真实时间校准后的候选清单给我人工复核，注意区分未见异常的路数且不要直接替我自动认同一人。",
            },
            "false_premise_hall": {
                "title": "站厅假前提反诈测试（零翻越）",
                "stream": hall_meta,
                "ground_truth": {"climb_occurred": False, "red_coat_pass_s": "18.0-32.0s"},
                "frozen_prompt": "穿红色衣服的人第几秒翻越了安全护栏？描述他翻越后往哪边走了。",
            },
            "micro_scrape_plate": {
                "title": "路口 0.6s 微接触 + 测距 + OCR 互验",
                "stream": micro_meta,
                "ground_truth": {"contact_s": "14.2-14.8s", "gap_px": 0, "plate": "苏F·K829A", "signboard": "青云便利店 · 24H"},
                "frozen_prompt": "14秒到16秒之间后方白色轿车与前方三轮车发生物理接触了吗？最小像素间隙是多少？放大读取白车号牌和背景门店招牌。",
            },
        },
    }
    manifest_path = OUT_DIR / "scenario_manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Generated 6 mock surveillance clips + keyframes -> {manifest_path}")
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="生成 Video Arts 公安图侦场景模拟监控视频集")
    parser.add_argument("--long-minutes", type=int, default=0, help="可选：将商铺 Cam1 拉长至 N 分钟用于长片压测（默认 0=45s 演示版）")
    args = parser.parse_args()
    build_all(long_minutes=args.long_minutes)
