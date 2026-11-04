#!/usr/bin/env python3
"""生成 superpod 确定性 fixture（视频 / 4K / 8K / 无 CRS 栅格）。

**二进制不入库**：产物写到 `tests/fixtures/superpod/`，该目录已被 .gitignore 忽略。
生成完全确定性（固定尺寸/固定颜色/固定时间基），以便契约与回归测试可重复。

用法：
    .venv/bin/python scripts/make_superpod_fixtures.py            # 小视频 + 4K 栅格
    .venv/bin/python scripts/make_superpod_fixtures.py --long     # 追加 10/30 分钟视频
    .venv/bin/python scripts/make_superpod_fixtures.py --8k       # 追加 8K 栅格（约 100MB 内存）
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image, TiffImagePlugin

REPO = Path(__file__).resolve().parents[1]
OUT = REPO / "tests" / "fixtures" / "superpod"


def _video(path: Path, seconds: float, *, fps: int = 10, size: str = "320x240") -> None:
    """testsrc + 一个移动方块：确定性、无 drawtext（避开缺 libfreetype 的 ffmpeg）。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    vf = (f"testsrc=size={size}:rate={fps}:duration={seconds},"
          "drawbox=x='mod(t*40,200)':y=60:w=48:h=48:color=white:t=fill")
    proc = subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", vf,
         "-c:v", "libx264", "-pix_fmt", "yuv420p", "-g", str(fps), str(path)],
        capture_output=True, text=True,
    )
    if proc.returncode != 0:
        raise SystemExit(f"ffmpeg 生成失败：{proc.stderr[:400]}")


def _raster(path: Path, width: int, height: int, *, crs: str | None,
            affine: list[float] | None, targets: int = 2) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    img = np.zeros((height, width, 3), dtype=np.uint8)
    img[:, :] = (22, 26, 24)
    # 确定性目标：沿对角线分布，跨 tile 边界时仍然可被逐块检出
    step_x, step_y = width // (targets + 2), height // (targets + 2)
    for idx in range(targets):
        x0 = step_x * (idx + 1) + idx * 37
        y0 = step_y * (idx + 1) + idx * 23
        img[y0:y0 + 48, x0:x0 + 64] = (245, 240, 230)
    image = Image.fromarray(img)
    info = TiffImagePlugin.ImageFileDirectory_v2()
    if affine is not None and crs:
        sx, _b, tx, _d, sy, ty = affine
        info[33550] = (abs(sx), abs(sy), 0.0)
        info[33922] = (0.0, 0.0, 0.0, tx, ty, 0.0)
        epsg = int(crs.split(":")[-1])
        info[34735] = (1, 1, 0, 3, 1024, 0, 1, 1, 2048, 0, 1, epsg, 3072, 0, 1, epsg)
    image.save(path, "TIFF", tiffinfo=info)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--long", action="store_true", help="追加 10 分钟与 30 分钟视频")
    parser.add_argument("--8k", action="store_true", help="追加 8K 栅格")
    args = parser.parse_args(argv)
    OUT.mkdir(parents=True, exist_ok=True)
    _video(OUT / "clip_60s.mp4", 60)
    _video(OUT / "clip_12s.mp4", 12)
    if args.long:
        _video(OUT / "clip_10min.mp4", 600, fps=5)
        _video(OUT / "clip_30min.mp4", 1800, fps=2)
    affine = [0.5, 0.0, 500000.0, 0.0, -0.5, 3500000.0]
    _raster(OUT / "raster_4k.tif", 4096, 2160, crs="EPSG:32650", affine=affine, targets=3)
    _raster(OUT / "raster_4k_nocrs.tif", 4096, 2160, crs=None, affine=None, targets=2)
    _raster(OUT / "raster_4k_overlap.tif", 4096, 2160, crs="EPSG:32650",
            affine=affine, targets=2)
    if getattr(args, "8k", False):
        _raster(OUT / "raster_8k.tif", 7680, 4320, crs="EPSG:32650",
                affine=[0.3, 0.0, 500000.0, 0.0, -0.3, 3500000.0], targets=5)
    print(f"fixtures -> {OUT}")
    for path in sorted(OUT.glob("*")):
        print(f"  {path.name}  {path.stat().st_size / 1e6:.2f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
