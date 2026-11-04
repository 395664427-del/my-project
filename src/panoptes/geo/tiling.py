"""tile 网格：512–1024px、20% 重叠、贴边不越界、覆盖全图。

切片是确定性的：同一张图与同一组参数必须得到同一组 tile（SC-009 的前提）。
"""

from __future__ import annotations

from dataclasses import dataclass

TILE_MIN = 512
TILE_MAX = 1024
DEFAULT_TILE = 768
DEFAULT_OVERLAP_RATIO = 0.2


@dataclass(frozen=True)
class Tile:
    tile_id: str
    x: int
    y: int
    w: int
    h: int
    overlap_px: int
    parent_width: int
    parent_height: int

    def as_spec(self, *, run_id: str, affine: list[float] | None = None,
                crs: str | None = None, state: str = "pending") -> dict:
        from .crs import pixel_to_geo

        return {
            "schema_version": 1, "run_id": run_id, "tile_id": self.tile_id,
            "x": self.x, "y": self.y, "w": self.w, "h": self.h,
            "overlap_px": self.overlap_px,
            "parent_width": self.parent_width, "parent_height": self.parent_height,
            "affine": affine, "crs": crs,
            "geo": pixel_to_geo(affine=affine, crs=crs, x=self.x, y=self.y),
            "state": state,
        }


def _axis_starts(total: int, tile: int, step: int) -> list[int]:
    if total <= tile:
        return [0]
    starts = list(range(0, max(1, total - tile) + 1, step))
    if starts[-1] + tile < total:
        starts.append(total - tile)
    return sorted(set(starts))


def tile_grid(width: int, height: int, *, tile_size: int = DEFAULT_TILE,
              overlap_ratio: float = DEFAULT_OVERLAP_RATIO) -> list[Tile]:
    if width <= 0 or height <= 0:
        raise ValueError("raster dimensions must be positive")
    tile = max(1, min(TILE_MAX, int(tile_size)))
    overlap = max(0, int(round(max(0.0, min(0.5, overlap_ratio)) * tile)))
    step = max(1, tile - overlap)
    xs = _axis_starts(int(width), tile, step)
    ys = _axis_starts(int(height), tile, step)
    tiles: list[Tile] = []
    idx = 0
    for y in ys:
        for x in xs:
            w = min(tile, width - x)
            h = min(tile, height - y)
            if w <= 0 or h <= 0:
                continue
            tiles.append(Tile(tile_id=f"t_{idx:04d}", x=x, y=y, w=w, h=h,
                              overlap_px=overlap, parent_width=width, parent_height=height))
            idx += 1
    return tiles


def covers(tiles: list[Tile], width: int, height: int) -> bool:
    """tile 并集是否覆盖整幅图（逐像素网格检查，仅用于测试/自检）。"""
    if not tiles:
        return False
    covered = [[False] * width for _ in range(height)]
    for tile in tiles:
        for y in range(tile.y, min(height, tile.y + tile.h)):
            row = covered[y]
            for x in range(tile.x, min(width, tile.x + tile.w)):
                row[x] = True
    return all(all(row) for row in covered)
