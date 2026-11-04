#!/usr/bin/env python3
"""从 web/paris/video/raw/ 的真实 B 站素材裁切出演示用 clip。

只做三件事：按时窗截取 → 用 crop 去掉台标/字幕带（竖屏素材取中间 16:9 横带；
横屏新闻取上方 640×360 避开底部字幕）→ 统一 640×360 / H.264 / 无音频。
不做任何生成式加工，不改变原始画面内容。

四路「同时刻不同景别」来自同一个 10s 窗口（paris_street_6m 1.0–11.0s），
先取出共同的 base 区域 `src_crop`，再各自 `crop` 成 全景 / 中景 / 左半 / 右半放大。

用法：
    python web/paris/tools/video/build_clips.py            # 全部重建
    python web/paris/tools/video/build_clips.py --only cam02_wide
    python web/paris/tools/video/build_clips.py --force    # 覆盖已有
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]  # web/paris
RAW = ROOT / "video" / "raw"
OUT = ROOT / "video" / "clips"

W, H = 640, 360
FPS = 25

# 四路同源多镜的公共 base（源像素）。CAM-02 全景 = base 本身。
BASE = [0, 60, 640, 360]

CLIPS: list[dict] = [
    # ================= 主事件源：真实共和国广场（BV1AmnE61EkC / RT今日俄罗斯）=================
    # 竖屏 480×852：取 y=250 起 480×270 的中间横带，避开顶部标题块与底部滚动字幕。
    dict(name="rep_square_smoke", src="chaos_25s.mp4", start=0.5, dur=8.0,
         src_crop=[0, 250, 480, 270],
         note="广场全景：黑烟柱 + 纪念碑 + 人群"),
    dict(name="rep_square_monument", src="chaos_25s.mp4", start=11.5, dur=8.0,
         src_crop=[0, 250, 480, 270],
         note="纪念碑特写：攀爬者、雕像、RÉPUBLIQUE 铭文"),
    dict(name="rep_square_aerial", src="chaos_25s.mp4", start=16.0, dur=8.0,
         src_crop=[0, 250, 480, 270],
         note="俯拍广场：万人聚集"),
    # ================= 同时刻四景别（BV1kPH36RExq / 东方正义大熊猫，852×480）=================
    # base 取源视频 (0,60) 起 640×360：切掉顶部台标（y<40）与右下角水印（y>440）。
    dict(name="cam02_wide", src="paris_street_6m.mp4", start=1.0, dur=10.0,
         src_crop=BASE, crop=[0, 0, 640, 360],
         note="CAM-02 全景：街面 + 起火店面 + CRS 队列"),
    dict(name="cam03_mid", src="paris_street_6m.mp4", start=1.0, dur=10.0,
         src_crop=BASE, crop=[120, 60, 400, 225],
         note="CAM-03 中景：CRS 队列与起火店面"),
    dict(name="cam04_left", src="paris_street_6m.mp4", start=1.0, dur=10.0,
         src_crop=BASE, crop=[0, 80, 380, 214],
         note="CAM-04 左半：近景警员与左侧街面"),
    dict(name="cam07_right", src="paris_street_6m.mp4", start=1.0, dur=10.0,
         src_crop=BASE, crop=[280, 50, 340, 191],
         note="CAM-07 右半放大：远处人群与大道纵深"),
    # ================= 基线街面（同一素材后半段）=================
    dict(name="boulevard_patrol", src="paris_street_6m.mp4", start=150.0, dur=14.0,
         src_crop=BASE,
         note="大道巡逻：军警车辆、自行车、行人（日常基线）"),
    # ================= République / Magenta 街头（BV1vung6zE3d / 大话零零发，640×360）=================
    dict(name="street_crowd_banner", src="republique_looting.mp4", start=6.0, dur=14.0,
         src_crop=[53, 0, 533, 300],
         note="人群举横幅行进，商铺玻璃破碎"),
    # ================= 事后（BV1Jgnj6AEM2 / 海客新闻，852×480）=================
    # 取 y=0 起 640×360：去掉底部新闻字幕（约 y 373–418）与左右台标。
    dict(name="aftermath_square", src="aftermath_68s.mp4", start=12.0, dur=14.0,
         src_crop=[150, 40, 551, 310],
         note="广场周边事后：碎玻璃、警察、围观者（白天）"),
    dict(name="aftermath_shop", src="aftermath_68s.mp4", start=26.0, dur=14.0,
         src_crop=[150, 40, 551, 310],
         note="街面事后：被打砸店面与满地碎玻璃"),
    # ================= 警盾/火光/夜间人流（BV1Bzxn64EkZ / 青蜂侠，竖屏 480×852）=================
    dict(name="shield_line_night", src="police_shield.mp4", start=42.0, dur=10.0,
         src_crop=[0, 290, 480, 270],
         note="夜间警盾线列队推进（头盔/盾牌）"),
    dict(name="burning_car", src="police_shield.mp4", start=33.0, dur=10.0,
         src_crop=[0, 290, 480, 270],
         note="夜间燃烧的车辆（火光/浓烟）"),
    dict(name="dusk_crowd_walk", src="police_shield.mp4", start=12.0, dur=14.0,
         src_crop=[0, 290, 480, 270],
         note="黄昏人群在警力注视下行进"),
    # ================= 夜间火光/冲突（同一 BV1Bzxn64EkZ 的 0–8s 段）=================
    dict(name="night_clash_fire", src="police_shield.mp4", start=0.0, dur=8.0,
         src_crop=[0, 290, 480, 270],
         note="夜间火光、信号弹与警察队列，浓烟弥漫"),
]


def build(spec: dict, force: bool) -> dict:
    out = OUT / f"{spec['name']}.mp4"
    src = RAW / spec["src"]
    if not src.exists():
        raise SystemExit(f"缺源文件：{src}")
    if out.exists() and not force:
        return {**spec, "path": str(out), "skipped": True}

    sx, sy, sw, sh = spec["src_crop"]
    chain = [f"crop={sw}:{sh}:{sx}:{sy}"]
    crop = spec.get("crop")
    if crop and list(crop) != [0, 0, sw, sh]:
        x, y, w, h = crop
        chain.append(f"crop={w}:{h}:{x}:{y}")
    else:
        w, h = sw, sh
    chain.append(f"scale={W}:{H}:flags=lanczos")
    if w < 480:  # 小区域放大时轻微锐化，抵消上采样糊
        chain.append("unsharp=5:5:0.5:5:5:0.0")
    vf = ",".join(chain)

    cmd = [
        "ffmpeg", "-v", "error", "-y",
        "-ss", f"{spec['start']:.3f}", "-t", f"{spec['dur']:.3f}",
        "-i", str(src),
        "-vf", vf, "-an", "-sn",
        "-c:v", "libx264", "-preset", "slow", "-crf", "20",
        "-pix_fmt", "yuv420p", "-r", str(FPS),
        "-movflags", "+faststart",
        str(out),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise SystemExit(f"ffmpeg 失败 {spec['name']}:\n{proc.stderr[-1500:]}")
    return {**spec, "path": str(out), "vf": vf, "skipped": False}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="")
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    specs = [c for c in CLIPS if not args.only or c["name"] == args.only]
    if not specs:
        raise SystemExit(f"没有匹配的 clip：{args.only}")
    for spec in specs:
        info = build(spec, args.force or bool(args.only))
        size = Path(info["path"]).stat().st_size
        print(f"{'skip' if info['skipped'] else 'ok  '} {info['name']:22s} {size/1024:7.1f} KB  {spec.get('note','')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
