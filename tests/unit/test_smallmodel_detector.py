"""小模型检测器与双语文本工具（不依赖真实权重/网络）。"""

from __future__ import annotations

import math

import numpy as np

from panoptes.pipeline.report_narrative import localized_text
from panoptes.smallmodel.detector import (
    WhiteBlobDetector,
    _decode_yolox,
    _letterbox,
    resolve_model_path,
)


def test_resolve_model_path_maps_var_to_panoptes_var_dir(tmp_path, monkeypatch):
    """容器里 var 挂到 /data：默认的 var/models/... 不能解析到只读的 /app/var。"""
    monkeypatch.setenv("PANOPTES_VAR_DIR", str(tmp_path))
    assert resolve_model_path("var/models/yolox_s.onnx") == tmp_path / "models" / "yolox_s.onnx"


def test_resolve_model_path_keeps_absolute_paths(tmp_path, monkeypatch):
    monkeypatch.setenv("PANOPTES_VAR_DIR", str(tmp_path / "unused"))
    absolute = tmp_path / "custom" / "model.onnx"
    assert resolve_model_path(str(absolute)) == absolute


def test_white_blob_detector_finds_road_panel():
    import cv2

    frame = np.full((360, 640, 3), 70, dtype=np.uint8)
    # 灰黑色路面 + 一块白色横向板材
    frame[220:340, :] = 60
    cv2.rectangle(frame, (240, 260), (380, 300), (245, 245, 245), -1)
    dets = WhiteBlobDetector().detect(
        frame, t_s=1.0, frame_index=8, roi=[0.0, 0.32, 1.0, 1.0],
        min_area_ratio=0.0002, max_area_ratio=0.05,
    )
    assert dets, "合成白板应被检测到"
    x, y, w, h = dets[0].bbox
    assert 220 <= x <= 260 and 250 <= y <= 270
    assert w >= 100 and h >= 30


def test_decode_yolox_uses_stride8_16_32_order():
    raw = np.zeros((1, 8400, 85), dtype=np.float32)
    # 第 2000 行属于 stride=8 组（前 6400 行是 8，接着 1600 是 16，最后 400 是 32）
    raw[0, 2000, 0:4] = [0.5, 0.5, math.log(2.0), math.log(2.0)]
    raw[0, 2000, 4] = 1.0
    raw[0, 2000, 5 + 2] = 1.0  # class 2 = car
    pred = _decode_yolox(raw, input_size=640)
    boxes = pred[:, :4]
    hit = boxes[np.argmax(pred[:, 4:].max(axis=1))]
    # stride 8、网格 (gx=0, gy=25)：cx=4, cy=204, w=h=16 → x1=-4, y1=196, x2=12, y2=212
    assert abs(hit[0] - (-4.0)) < 0.5
    assert abs(hit[1] - 196.0) < 0.5
    assert abs(hit[2] - 12.0) < 0.5
    assert abs(hit[3] - 212.0) < 0.5


def test_letterbox_keeps_aspect_ratio_and_uses_rgb():
    frame = np.zeros((720, 1280, 3), dtype=np.uint8)
    frame[:, :] = (10, 20, 30)  # BGR
    canvas, ratio = _letterbox(frame, 640)
    assert canvas.shape == (640, 640, 3)
    assert abs(ratio - 0.5) < 1e-6
    # 左上角是原图转 RGB 后的像素
    assert tuple(int(v) for v in canvas[0, 0]) == (30, 20, 10)
    # 底部补 114 灰边，而不是把画面拉伸到 640 高
    assert tuple(int(v) for v in canvas[400, 0]) == (114, 114, 114)


def test_localized_text_replaces_every_bilingual_pair():
    text = "连续过程：[[zh]]中文一[[/zh]][[en]]English one[[/en]]；测量结论：[[zh]]中文二[[/zh]][[en]]English two[[/en]]"
    en = localized_text(text, "en")
    assert "English one" in en and "English two" in en
    assert "中文" not in en
    zh = localized_text(text, "zh")
    assert "中文一" in zh and "中文二" in zh
    assert "English" not in zh
