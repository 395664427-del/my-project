"""栅格读取：仿射/CRS 解析与“一次加载、多次裁块”。"""

from __future__ import annotations

import numpy as np
from PIL import Image, TiffImagePlugin

from panoptes.geo.raster import RasterReader, read_raster


def _geotiff(path):
    img = np.zeros((64, 96, 3), dtype=np.uint8)
    img[:, :32] = (255, 0, 0)
    img[:, 32:] = (0, 0, 255)
    info = TiffImagePlugin.ImageFileDirectory_v2()
    info[33550] = (0.5, 0.5, 0.0)
    info[33922] = (0.0, 0.0, 0.0, 100.0, 200.0, 0.0)
    info[34735] = (1, 1, 0, 1, 3072, 0, 1, 32637)
    info[34737] = "WGS 84 / UTM zone 37N|"
    Image.fromarray(img).save(path, tiffinfo=info)
    return img


def test_read_raster_parses_affine_and_crs(tmp_path):
    source = _geotiff(tmp_path / "scene.tif")
    info = read_raster(tmp_path / "scene.tif")
    assert (info.width, info.height) == (96, 64)
    assert info.crs == "EPSG:32637"
    assert info.affine == [0.5, 0.0, 100.0, 0.0, -0.5, 200.0]
    assert source.shape == (64, 96, 3)


def test_raster_reader_crops_match_source_without_reloading(tmp_path):
    _geotiff(tmp_path / "scene.tif")
    with RasterReader(tmp_path / "scene.tif") as reader:
        first = reader.read_block(0, 0, 32, 32)
        second = reader.read_block(40, 10, 40, 30)
        again = reader.read_block(40, 10, 40, 30)
    with Image.open(tmp_path / "scene.tif") as img:
        assert np.array_equal(first, np.asarray(img.crop((0, 0, 32, 32)).convert("RGB")))
        assert np.array_equal(second, np.asarray(img.crop((40, 10, 80, 40)).convert("RGB")))
    assert np.array_equal(second, again)
    assert first[0, 0].tolist() == [255, 0, 0]
    assert second[0, 0].tolist() == [0, 0, 255]
