"""T040：`measure` 主子（gap_scan.v1）与三份参考实现的同素材对比。

纪律（033 · T035/T040 · FR-014/015/016）：

1. **唯一口径 = `signals.gap_scan.scan_gap`**。`measure_window` 的 ``method`` /
   ``method_owner`` / ``validity`` / ``value`` 只能由像素扫描决定。
2. `perception.geometry.bbox_gap`、`pipeline.p4_measure` 的框间隙、
   `perception.features` 的框级特征都是**参考实现**：只出现在
   ``cross_check`` / ``per_frame[*].box_gap_px`` / ``geometry_box_gap_px`` 这类
   参考字段里，不得影响 validity（本文件用"把参考值改成 0 / 抛错"来证明）。
3. **框重叠 0 ≠ 像素接触**（FR-016）：框是模型粗框，像素扫描看到间隙就是有间隙；
   像素扫描退化且框重叠时必须 ``invalid(box_overlap_unverified)``，绝不报接触。

私有助手（``p4_measure._box_gap`` / ``features._box_gap``）是仓库当前的真实入口；
若将来被移除，相关用例 ``pytest.skip`` 并说明原因，而不是改断言迁就实现。
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pytest

from panoptes.agent.tools import measure
from panoptes.perception import features, geometry
from panoptes.perception.geometry import default_calibration
from panoptes.perception.types import RoadUserFrame, RoadUserTrack, TrackQuality
from panoptes.pipeline import p4_measure
from panoptes.signals import gap_scan

WHITE = 255
DARK = 0

#: 两个分离目标的"标准素材"：框间距 = 内容边界间距 = 20px。
BOX_A = (10, 30, 40, 40)
BOX_B = (70, 30, 40, 40)


def _frame(
    boxes: tuple[tuple[int, int, int, int], ...] = (),
    *,
    width: int = 140,
    height: int = 100,
) -> np.ndarray:
    """白底 + 指定矩形涂黑（坐标是 x, y, w, h）。"""
    frame = np.full((height, width), WHITE, dtype=np.uint8)
    for x, y, w, h in boxes:
        frame[max(0, y):y + h, max(0, x):x + w] = DARK
    return frame


SEPARATED = _frame((BOX_A, BOX_B))

#: 框重叠 30px，但画面内容之间仍有 40px 白底（框是粗框）。
OVERLAP_A = (-10, 30, 70, 40)
OVERLAP_B = (30, 30, 70, 40)
OVERLAP_WITH_PIXEL_GAP = _frame(((0, 30, 40, 40), (80, 30, 40, 40)))


def _pixel_contact_frame() -> np.ndarray:
    """两个框分离，但内容之间补了暗条：像素边界连成一片（像素扫描应判 0）。"""
    return _frame(((10, 30, 40, 40), (50, 30, 20, 40), (70, 30, 40, 40)))


def _reference_box_gaps() -> dict[str, Any]:
    """三份参考实现的真实入口（geometry 是公开 API，其余是仓库现有私有助手）。"""
    refs: dict[str, Any] = {"perception.geometry.bbox_gap": geometry.bbox_gap}
    p4_fn = getattr(p4_measure, "_box_gap", None)
    if p4_fn is not None:
        refs["pipeline.p4_measure._box_gap"] = p4_fn
    feat_fn = getattr(features, "_box_gap", None)
    if feat_fn is not None:
        refs["perception.features._box_gap"] = feat_fn
    return refs


#: `measure_window` 只内联接入了 geometry.bbox_gap；另外两份是仓库里同口径的参考实现。
_REQUIRED_PRIVATE_REFS = {
    "pipeline.p4_measure._box_gap",
    "perception.features._box_gap",
}


def _require_all_reference_impls() -> dict[str, Any]:
    refs = _reference_box_gaps()
    missing = sorted(_REQUIRED_PRIVATE_REFS - set(refs))
    if missing:
        pytest.skip(
            "参考实现的真实 API 入口不存在，无法做四实现对比："
            + "、".join(missing)
            + "（主子 gap_scan 不受影响）"
        )
    return refs


def _track(track_id: int, boxes: list[tuple[int, int, int, int]], *, fps: float = 10.0):
    return RoadUserTrack(
        track_id=track_id,
        **{"class": "car"},
        t_start=0.0,
        t_end=(len(boxes) - 1) / fps,
        frames=[
            RoadUserFrame(t_s=i / fps, frame_index=i, bbox=list(box), score=0.9)
            for i, box in enumerate(boxes)
        ],
        quality=TrackQuality(detection_support=0.9),
        source_model="unit",
        scene_route_id="fixed_intersection",
    )


# ---------------------------------------------------------------------------
# 1. 同一组框上，四份框级间隙实现数值一致（这只是参考基线，不是判据）
# ---------------------------------------------------------------------------
BOX_CASES = [
    ("separated_20px", BOX_A, BOX_B, 20.0),
    ("touching_edges", (10, 30, 40, 40), (50, 30, 40, 40), 0.0),
    ("overlapping", OVERLAP_A, OVERLAP_B, 0.0),
    ("diagonal", (10, 10, 20, 20), (50, 60, 20, 20), float(np.hypot(20.0, 30.0))),
]


def test_four_implementations_agree_on_the_same_box_pairs() -> None:
    refs = _require_all_reference_impls()
    for name, box_a, box_b, expected in BOX_CASES:
        owner_box_gap = gap_scan.gap_between_boxes(box_a, box_b)
        assert owner_box_gap == pytest.approx(expected), name
        for ref_name, fn in refs.items():
            assert fn(box_a, box_b) == pytest.approx(expected), f"{ref_name} 在 {name} 上不一致"


# ---------------------------------------------------------------------------
# 2. 主子声明 method/owner/validity，参考实现只出现在 cross_check
# ---------------------------------------------------------------------------
def test_owner_declares_gap_scan_method_and_cross_check_role() -> None:
    result = measure.measure_window(
        [SEPARATED],
        boxes_a=[BOX_A],
        boxes_b=[BOX_B],
        span={"t_start": 0.0, "t_end": 0.1},
        fps=10,
    )
    assert result["method"] == "gap_scan.v1"
    assert result["method"] == gap_scan.METHOD == measure.METHOD
    assert result["method_owner"] == "gap_scan" == measure.METHOD_OWNER
    assert result["validity"] == "valid"
    assert result["value"] == pytest.approx(20.0)
    assert result["unit"] == "px"
    assert result["reason"] and result["reason_en"] and result["reason_code"]

    cross = result["cross_check"]
    assert cross["role"] == "cross_check"
    assert cross["owner"] == "gap_scan"
    assert cross["method"] == "bbox_gap"
    assert cross["per_frame_px"] == pytest.approx([gap_scan.gap_between_boxes(BOX_A, BOX_B)])
    assert cross["min_px"] == pytest.approx(20.0)
    assert cross["geometry_min_px"] == pytest.approx(geometry.bbox_gap(BOX_A, BOX_B))
    assert cross["note_zh"] and cross["note_en"]


def test_reference_values_live_in_reference_fields_only() -> None:
    """多帧窗口：框间距参考值只落在 cross_check / per_frame 的参考字段。"""
    refs = _require_all_reference_impls()
    boxes_b = [(90, 30, 40, 40), (70, 30, 40, 40), (60, 30, 40, 40)]
    frames = [_frame(((10, 30, 40, 40), box_b)) for box_b in boxes_b]
    result = measure.measure_window(
        frames,
        boxes_a=[BOX_A] * len(boxes_b),
        boxes_b=boxes_b,
        span={"t_start": 0.0, "t_end": 0.3},
        fps=10,
    )
    # 主子：像素扫描的最小间隙；与框间距在这组"内容=框"的素材上一致。
    assert result["method"] == gap_scan.METHOD
    assert result["method_owner"] == "gap_scan"
    assert result["validity"] == "valid"
    assert result["value"] == pytest.approx(10.0)

    expected = [gap_scan.gap_between_boxes(BOX_A, box_b) for box_b in boxes_b]
    assert expected == pytest.approx([40.0, 20.0, 10.0])
    assert [p["gap_px"] for p in result["per_frame"]] == pytest.approx(expected)
    assert [p["box_gap_px"] for p in result["per_frame"]] == pytest.approx(expected)
    assert [p["geometry_box_gap_px"] for p in result["per_frame"]] == pytest.approx(expected)
    # 每一帧的 validity 只有一个来源：per_frame 里没有第二套 validity 字段。
    assert all("validity" not in point for point in result["per_frame"])

    cross = result["cross_check"]
    assert cross["role"] == "cross_check"
    assert cross["per_frame_px"] == pytest.approx(expected)
    assert cross["min_px"] == pytest.approx(10.0)
    assert cross["geometry_min_px"] == pytest.approx(10.0)
    assert cross["agrees_on_zero"] is True
    for ref_name, fn in refs.items():
        assert min(fn(BOX_A, box_b) for box_b in boxes_b) == pytest.approx(
            cross["geometry_min_px"]
        ), ref_name


def test_cross_check_switch_only_drops_the_geometry_reference() -> None:
    """`cross_check=False` 只关掉 geometry 参考值；FR-016 依赖的框间距仍然保留。"""
    with_ref = measure.measure_window(
        [SEPARATED], boxes_a=[BOX_A], boxes_b=[BOX_B], fps=10,
    )
    no_ref = measure.measure_window(
        [SEPARATED], boxes_a=[BOX_A], boxes_b=[BOX_B], fps=10, cross_check=False,
    )
    assert no_ref["validity"] == with_ref["validity"] == "valid"
    assert no_ref["value"] == with_ref["value"] == pytest.approx(20.0)
    assert no_ref["per_frame"][0]["geometry_box_gap_px"] is None
    assert no_ref["cross_check"]["geometry_min_px"] is None
    assert no_ref["per_frame"][0]["box_gap_px"] == pytest.approx(20.0)


# ---------------------------------------------------------------------------
# 3. 参考实现不能改 validity（把参考值改成 0 / 直接抛错都不行）
# ---------------------------------------------------------------------------
def test_reference_implementations_cannot_flip_validity(monkeypatch) -> None:
    _require_all_reference_impls()
    kwargs = {
        "boxes_a": [BOX_A],
        "boxes_b": [BOX_B],
        "span": {"t_start": 0.0, "t_end": 0.1},
        "fps": 10,
    }
    baseline = measure.measure_window([SEPARATED], **kwargs)
    assert baseline["validity"] == "valid" and baseline["value"] == pytest.approx(20.0)

    # 三份参考实现全部改口说 0（框重叠）：主子只把它记进 cross_check，判据仍是像素扫描。
    monkeypatch.setattr(geometry, "bbox_gap", lambda a, b: 0.0)
    if hasattr(p4_measure, "_box_gap"):
        monkeypatch.setattr(p4_measure, "_box_gap", lambda a, b: 0.0)
    if hasattr(features, "_box_gap"):
        monkeypatch.setattr(features, "_box_gap", lambda a, b: 0.0)
    flipped = measure.measure_window([SEPARATED], **kwargs)
    assert flipped["validity"] == baseline["validity"] == "valid"
    assert flipped["value"] == baseline["value"] == pytest.approx(20.0)
    assert flipped["cross_check"]["geometry_min_px"] == 0.0
    assert flipped["reason_code"] == "gap_valid"

    # 参考实现直接抛错：geometry 参考值置 None，主子照常有效。
    def _boom(box_a, box_b):
        raise RuntimeError("reference implementation down")

    monkeypatch.setattr(geometry, "bbox_gap", _boom)
    broken = measure.measure_window([SEPARATED], **kwargs)
    assert broken["validity"] == "valid"
    assert broken["value"] == pytest.approx(20.0)
    assert broken["cross_check"]["geometry_min_px"] is None


# ---------------------------------------------------------------------------
# 4. FR-016：框重叠 0 ≠ 像素接触
# ---------------------------------------------------------------------------
def test_box_overlap_without_pixel_contact_is_not_a_valid_contact() -> None:
    refs = _require_all_reference_impls()
    # 前提：三份参考实现都认为框间距 0（框重叠）。
    assert {name: fn(OVERLAP_A, OVERLAP_B) for name, fn in refs.items()} == {
        name: 0.0 for name in refs
    }

    gap = measure.measure_window(
        [OVERLAP_WITH_PIXEL_GAP] * 3,
        boxes_a=[OVERLAP_A] * 3,
        boxes_b=[OVERLAP_B] * 3,
        span={"t_start": 0.0, "t_end": 0.2},
        fps=10,
    )
    # 像素扫描看到 40px 间隙：以像素为准，且不是"接触"。
    assert gap["value"] == pytest.approx(40.0)
    assert gap["validity"] == "valid"
    assert gap["reason_code"] == "gap_valid"
    assert gap["zero_kind"] is None
    assert gap["contact_frames"] == 0
    assert gap["cross_check"]["min_px"] == 0.0
    assert gap["cross_check"]["agrees_on_zero"] is False
    assert "框重叠" in gap["reason"]

    contact = measure.measure_window(
        [OVERLAP_WITH_PIXEL_GAP] * 3,
        boxes_a=[OVERLAP_A] * 3,
        boxes_b=[OVERLAP_B] * 3,
        span={"t_start": 0.0, "t_end": 0.2},
        fps=10,
        metric="contact",
    )
    # "有效"的是"窗口内没有接触"这个否定测量，不是接触本身。
    assert contact["reason_code"] == "contact_none"
    assert contact["reason_code"] != "contact_valid"
    assert contact["value"] == 0.0
    assert contact["contact_frames"] == 0
    assert contact["zero_kind"] is None
    assert "未出现接触" in contact["reason"]


def test_overlapping_boxes_with_degenerate_scan_are_invalid_not_contact() -> None:
    """空白帧 + 框重叠：0 是"没看清"，必须 invalid，不能写成接触。"""
    refs = _require_all_reference_impls()
    assert all(fn(OVERLAP_A, OVERLAP_B) == 0.0 for fn in refs.values())

    result = measure.measure_window(
        [_frame()],
        boxes_a=[OVERLAP_A],
        boxes_b=[OVERLAP_B],
        span={"t_start": 0.0, "t_end": 0.1},
        fps=10,
    )
    assert result["validity"] == "invalid"
    assert result["reason_code"] == "box_overlap_unverified"
    assert result["value"] is None
    assert result["zero_kind"] is None
    assert result["contact_frames"] == 0
    assert result["reason"] and result["reason_en"]
    assert "无法区分" in result["reason"]


def test_reference_box_gap_cannot_veto_pixel_contact() -> None:
    """框分离(参考值 20px)，但内容连成一片：主子按像素判 0（contact_pixel_only）。"""
    refs = _require_all_reference_impls()
    assert all(fn(BOX_A, BOX_B) > 0.0 for fn in refs.values())

    result = measure.measure_window(
        [_pixel_contact_frame()],
        boxes_a=[BOX_A],
        boxes_b=[BOX_B],
        span={"t_start": 0.0, "t_end": 0.1},
        fps=10,
    )
    assert result["value"] == 0.0
    assert result["validity"] == "valid"
    assert result["zero_kind"] == "contact_pixel_only"
    assert result["contact_frames"] == 1
    assert result["cross_check"]["min_px"] == pytest.approx(20.0)
    assert result["cross_check"]["agrees_on_zero"] is False
    assert "以像素" in result["reason"]


# ---------------------------------------------------------------------------
# 5. features 的公开 API 也是框级参考，无权判定接触
# ---------------------------------------------------------------------------
def test_features_public_api_is_a_box_level_reference_only() -> None:
    pair = features.extract_pair_features(
        _track(1, [BOX_A] * 3),
        _track(2, [BOX_B] * 3),
        default_calibration("fixed_intersection"),
        fps=10.0,
    )
    assert pair is not None
    assert pair.min_gap_px == pytest.approx(20.0)
    assert pair.geometry.gap_px_series == pytest.approx([20.0, 20.0, 20.0])
    # 特征对象不带 validity：它不是测量主子，不能就"接触与否"下结论。
    assert not hasattr(pair, "validity")

    owner = measure.measure_window(
        [_pixel_contact_frame()],
        boxes_a=[BOX_A],
        boxes_b=[BOX_B],
        fps=10,
    )
    # 同一组框：features 报 20px（框级参考），主子按像素判 0。
    assert pair.min_gap_px > 0.0
    assert owner["value"] == 0.0
    assert owner["zero_kind"] == "contact_pixel_only"
