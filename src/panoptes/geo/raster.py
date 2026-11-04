"""栅格读取：尺寸/波段/GeoTIFF 标签、分块读取、内存上限。

**不引入 rasterio**：Pillow 能读 GeoTIFF 的关键标签（33550 像素尺度、33922 控制点、
34735 GeoKey），足够完成"像素 + 仿射"口径。COG/重投影/超大图按显式拒绝处理，
绝不"假装读到了"（FR-067）。
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image

MAX_MEGAPIXELS = 200.0
#: 让 Pillow 的解压炸弹阈值与本模块的 200MP 上限一致；否则 179–200MP 的影像
#: 会在 `Image.open` 阶段被 Pillow 先拒绝，用户看到的是库错误而不是我们的口径。
Image.MAX_IMAGE_PIXELS = int(MAX_MEGAPIXELS * 1_000_000)
PIXEL_SCALE_TAG = 33550
TIE_POINT_TAG = 33922
GEO_KEY_TAG = 34735
PROJECTED_CS_KEY = 3072
GEOGRAPHIC_CS_KEY = 2048


class RasterError(RuntimeError):
    def __init__(self, code: str, detail_zh: str, detail_en: str) -> None:
        super().__init__(code)
        self.code = code
        self.detail_zh = detail_zh
        self.detail_en = detail_en

    def as_dict(self) -> dict:
        return {"code": self.code, "detail_zh": self.detail_zh, "detail_en": self.detail_en}


@dataclass
class RasterInfo:
    path: str
    width: int
    height: int
    bands: int
    mode: str
    affine: list[float] | None = None
    crs: str | None = None
    megapixels: float = 0.0

    def as_dict(self) -> dict:
        return {"path": self.path, "width": self.width, "height": self.height,
                "bands": self.bands, "mode": self.mode, "affine": self.affine,
                "crs": self.crs, "megapixels": self.megapixels}


def _affine_from_tags(tags) -> list[float] | None:
    scale = tags.get(PIXEL_SCALE_TAG)
    tie = tags.get(TIE_POINT_TAG)
    if not scale or not tie or len(scale) < 2 or len(tie) < 6:
        return None
    sx, sy = float(scale[0]), float(scale[1])
    i, j = float(tie[0]), float(tie[1])
    x, y = float(tie[3]), float(tie[4])
    # 北向上的常见情形：像素 (i,j) → 地理 (x,y)
    return [sx, 0.0, x - i * sx, 0.0, -sy, y + j * sy]


def _crs_from_tags(tags) -> str | None:
    keys = tags.get(GEO_KEY_TAG)
    if not keys or len(keys) < 4:
        return None
    count = int(keys[3])
    for idx in range(count):
        base = 4 + idx * 4
        if base + 3 >= len(keys):
            break
        key_id, location, _count, value = (int(keys[base]), int(keys[base + 1]),
                                           int(keys[base + 2]), int(keys[base + 3]))
        if location == 0 and key_id in (PROJECTED_CS_KEY, GEOGRAPHIC_CS_KEY) and value > 0:
            return f"EPSG:{value}"
    return None


def read_raster(path: str | Path, *, max_mp: float = MAX_MEGAPIXELS) -> RasterInfo:
    p = Path(path)
    if not p.is_file():
        raise RasterError("not_found", "栅格文件不存在", "Raster file does not exist")
    try:
        with Image.open(p) as img:
            width, height = img.size
            bands = len(img.getbands())
            mode = img.mode
            tags = getattr(img, "tag_v2", {}) or {}
            affine = _affine_from_tags(tags)
            crs = _crs_from_tags(tags)
    except Image.DecompressionBombError:
        raise RasterError(
            "media_too_large",
            f"影像超过 {max_mp}MP 上限（Pillow 解码保护）；请先降采样或切片",
            f"Raster exceeds the {max_mp}MP limit (Pillow decode guard); downsample or tile it first",
        )
    except OSError as exc:
        raise RasterError("unavailable", f"无法读取栅格：{exc}", f"Cannot read raster: {exc}")
    mp = round(width * height / 1_000_000.0, 3)
    if mp > max_mp:
        raise RasterError(
            "media_too_large",
            f"影像 {mp}MP 超过上限 {max_mp}MP；请先降采样或切片后重新提交",
            f"Raster is {mp}MP, above the {max_mp}MP limit; downsample or tile it first",
        )
    return RasterInfo(path=str(p), width=width, height=height, bands=bands, mode=mode,
                      affine=affine, crs=crs, megapixels=mp)


def read_block(path: str | Path, x: int, y: int, w: int, h: int, *,
               max_pixels: int = 8_000_000) -> np.ndarray:
    """按块读取（RGB）；块太大时显式拒绝，不做静默降采样。

    **每次调用都会解码整幅图**（Pillow 的 TIFF 解码器不支持按 tile 随机读）。
    同一幅图要读多个块时必须复用 `RasterReader`，否则 N 个 tile 会把全图解码 N 次。
    """
    if w * h > max_pixels:
        raise RasterError("block_too_large",
                          f"块 {w}x{h} 超过 {max_pixels} 像素上限",
                          f"Block {w}x{h} exceeds the {max_pixels} pixel limit")
    with RasterReader(path) as reader:
        return reader.read_block(x, y, w, h, max_pixels=max_pixels)


class RasterReader:
    """一次打开、多次裁块；用于卫星/大图的 tile 扫描。

    首次读取才 `load()` 全图（Pillow 没有 tiled TIFF 的随机读），之后每个 tile
    只是内存裁剪。`crop` 串行化：裁剪本身是毫秒级，避免多线程同时操作同一个
    `PIL.Image` 的解码状态。内存上限由 `read_raster` 的 `max_mp` 拒绝策略保证。
    """

    def __init__(self, path: str | Path, *, max_mp: float = MAX_MEGAPIXELS) -> None:
        self.path = str(path)
        self.info = read_raster(self.path, max_mp=max_mp)
        self._img: Image.Image | None = None
        self._lock = threading.RLock()

    def _ensure(self) -> Image.Image:
        if self._img is None:
            img = Image.open(self.path)
            try:
                if img.mode != "RGB":
                    img = img.convert("RGB")
                img.load()
            except Exception:
                img.close()
                raise
            self._img = img
        return self._img

    def read_block(self, x: int, y: int, w: int, h: int, *,
                   max_pixels: int = 8_000_000) -> np.ndarray:
        if w * h > max_pixels:
            raise RasterError("block_too_large",
                              f"块 {w}x{h} 超过 {max_pixels} 像素上限",
                              f"Block {w}x{h} exceeds the {max_pixels} pixel limit")
        with self._lock:
            img = self._ensure()
            x0, y0 = max(0, x), max(0, y)
            x1, y1 = min(img.width, x + w), min(img.height, y + h)
            if x1 <= x0 or y1 <= y0:
                raise RasterError("empty_block", "块超出影像范围",
                                  "Block is outside the raster")
            return np.asarray(img.crop((x0, y0, x1, y1)))

    def overview(self, *, max_side: int = 1024) -> Image.Image:
        with self._lock:
            img = self._ensure()
            ratio = min(1.0, max_side / max(1, max(img.width, img.height)))
            size = (max(1, int(img.width * ratio)), max(1, int(img.height * ratio)))
            return img.resize(size)

    def close(self) -> None:
        with self._lock:
            if self._img is not None:
                self._img.close()
                self._img = None

    def __enter__(self) -> "RasterReader":
        return self

    def __exit__(self, *_exc) -> None:
        self.close()


def overview(path: str | Path, *, max_side: int = 1024) -> Image.Image:
    """全局概览：等比缩放到最长边 ≤max_side（用于先看全局再切块）。"""
    with Image.open(path) as img:
        ratio = min(1.0, max_side / max(1, max(img.width, img.height)))
        size = (max(1, int(img.width * ratio)), max(1, int(img.height * ratio)))
        return img.convert("RGB").resize(size)
