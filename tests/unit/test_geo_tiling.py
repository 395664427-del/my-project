"""切片几何：512–1024px、20% 重叠、不越界、覆盖全图、确定性。"""

from __future__ import annotations

from panoptes.geo.tiling import TILE_MAX, TILE_MIN, covers, tile_grid


def test_tile_size_and_overlap():
    tiles = tile_grid(4096, 2160, tile_size=768, overlap_ratio=0.2)
    assert tiles
    assert all(TILE_MIN <= tile.w <= TILE_MAX and TILE_MIN <= tile.h <= TILE_MAX
               for tile in tiles)
    assert all(tile.overlap_px == round(0.2 * 768) for tile in tiles)


def test_tiles_stay_inside_parent():
    for width, height in ((4096, 2160), (800, 600), (10000, 10000)):
        tiles = tile_grid(width, height)
        assert all(tile.x >= 0 and tile.y >= 0 for tile in tiles)
        assert all(tile.x + tile.w <= width and tile.y + tile.h <= height for tile in tiles)


def test_grid_covers_small_and_large_images():
    assert covers(tile_grid(800, 600, tile_size=768), 800, 600)
    assert covers(tile_grid(4096, 2160, tile_size=768), 4096, 2160)


def test_tiling_is_deterministic():
    first = [tile.as_spec(run_id="spr_abcdef")["tile_id"] for tile in tile_grid(4096, 2160)]
    second = [tile.as_spec(run_id="spr_abcdef")["tile_id"] for tile in tile_grid(4096, 2160)]
    assert first == second
    assert len(first) == len(set(first))


def test_single_tile_for_small_raster():
    tiles = tile_grid(320, 240)
    assert len(tiles) == 1
    assert tiles[0].w == 320 and tiles[0].h == 240
