"""检测适配：输出解析、NMS、tiling 合并与类别映射。"""

from __future__ import annotations

import numpy as np

from panoptes.perception.detector import (
    RoadUserDetector,
    _nms_detections,
    _parse_detections,
)
from panoptes.smallmodel.types import Detection


def test_parse_xyxy_six_column_format():
    raw = np.array([[[10, 20, 50, 80, 0.9, 3]]], dtype=np.float32)
    boxes, scores, labels = _parse_detections(raw)
    assert boxes.shape == (1, 4)
    assert scores[0] == 0.9
    assert labels[0] == 3


def test_parse_yolo_style_format():
    raw = np.zeros((1, 10, 10), dtype=np.float32)
    # 第 0 行是 cx,cy,w,h；第 4 类得 0.8
    raw[0, 0, 0] = 50
    raw[0, 0, 1] = 60
    raw[0, 0, 2] = 20
    raw[0, 0, 3] = 40
    raw[0, 0, 8] = 0.8
    boxes, scores, labels = _parse_detections(raw)
    assert boxes.shape == (10, 4)
    assert labels[0] == 4
    assert scores[0] == 0.8


def test_parse_named_boxes_logits():
    raw = {
        "boxes": np.array([[[0, 0, 10, 10], [20, 20, 40, 40]]], dtype=np.float32),
        "logits": np.array([[[0.0, 5.0], [5.0, 0.0]]], dtype=np.float32),
    }
    boxes, scores, labels = _parse_detections(raw)
    assert boxes.shape == (2, 4)
    assert labels.tolist() == [1, 0]
    assert scores[0] > 0.9


def test_nms_keeps_highest_of_overlapping_boxes():
    dets = [
        Detection(0, 0, "car", 0.9, (0, 0, 40, 40)),
        Detection(0, 0, "car", 0.5, (2, 2, 40, 40)),
        Detection(0, 0, "car", 0.7, (100, 100, 40, 40)),
    ]
    kept = _nms_detections(dets, iou_threshold=0.3)
    assert len(kept) == 2
    assert kept[0].confidence == 0.9


class _StubDetector(RoadUserDetector):
    available = True

    def __init__(self):
        self.notes = []

    def detect(self, frame, *, t_s, frame_index):
        # 每个切片都返回同一个相对框；tiling 后应被偏移并 NMS 合并/保留
        h, w = frame.shape[:2]
        return [
            Detection(
                t_s=t_s, frame_index=frame_index, label="person", confidence=0.8,
                bbox=(1.0, 1.0, max(2, w // 4), max(2, h // 4)), source="stub",
            )
        ]


def test_tiling_offsets_boxes_back_to_source_coordinates():
    det = _StubDetector()
    frame = np.zeros((100, 200, 3), dtype=np.uint8)
    out = det.detect_tiled(frame, t_s=0.0, frame_index=0, grid=2)
    assert out
    for d in out:
        x, y, w, h = d.bbox
        assert 0 <= x < 200 and 0 <= y < 100
        assert x + w <= 200 + 1e-6
