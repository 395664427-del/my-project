"""L4 小模型种子：左右半区各取一辆近景车，ROI/类别/面积过滤必须生效。"""

from __future__ import annotations

from types import SimpleNamespace

from panoptes.pipeline.p4_measure import _pick_pair
from panoptes.smallmodel.types import Detection


def _det(label: str, bbox, confidence: float = 0.8) -> Detection:
    return Detection(
        t_s=0.0, frame_index=0, label=label, confidence=confidence,
        bbox=tuple(float(v) for v in bbox), source="yolox_s",
    )


def _spec(**overrides):
    data = dict(
        roi=[0.0, 0.25, 1.0, 1.0],
        vehicle_classes=["car", "motorcycle", "bus", "truck"],
        min_area_ratio=0.0008,
        max_area_ratio=0.20,
    )
    data.update(overrides)
    return SimpleNamespace(**data)


def test_pick_pair_prefers_large_near_vehicles_and_ignores_horizon():
    dets = [
        _det("car", (10, 90, 100, 80), 0.9),    # 左半区近景车
        _det("car", (300, 100, 100, 70), 0.8),  # 右半区近景车
        _det("car", (200, 5, 30, 12), 0.99),    # 地平线远车：ROI 外
        _det("person", (120, 100, 40, 60), 0.99),  # 非车辆类别
    ]
    pair = _pick_pair(dets, width=480, height=270, spec=_spec())
    assert pair is not None
    left, right = pair
    assert left[0] < 240 <= right[0]
    assert left[2] > 80 and right[2] > 80


def test_pick_pair_requires_both_sides():
    dets = [_det("car", (10, 90, 100, 80))]
    assert _pick_pair(dets, width=480, height=270, spec=_spec()) is None


def test_pick_pair_respects_vehicle_classes():
    dets = [
        _det("car", (10, 90, 100, 80)),
        _det("person", (300, 100, 100, 70)),
    ]
    assert _pick_pair(dets, width=480, height=270, spec=_spec()) is None
