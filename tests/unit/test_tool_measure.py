"""T035/T039：`measure` 唯一口径（gap_scan）+ 覆盖语义。

覆盖 FR-014（method/单位/有效性/原因齐全）、FR-015（只有 gap_scan 是主子）、
FR-016（框重叠 0 ≠ 真实接触）、T039（valid 且 ≥2fps 才写 measured）。
"""

from __future__ import annotations

import numpy as np
import pytest

from panoptes.agent.tools import measure
from panoptes.signals import gap_scan

WHITE = 255
DARK = 0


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


#: 两个分离目标的"标准素材"：框间距 = 内容边界间距 = 20px。
BOX_A = (10, 30, 40, 40)
BOX_B = (70, 30, 40, 40)
SEPARATED = _frame((BOX_A, BOX_B))


def _contact_frame() -> np.ndarray:
    """内容连成一片（中间补上 DARK）：像素扫描应判归零。"""
    return _frame(((10, 30, 40, 40), (50, 30, 20, 40), (70, 30, 40, 40)))


def test_gap_comes_from_pixel_scan_with_full_contract() -> None:
    result = measure.measure_window(
        [SEPARATED], boxes_a=[BOX_A], boxes_b=[BOX_B],
        span={"t_start": 0.0, "t_end": 1.0}, fps=10,
    )
    assert result["value"] == pytest.approx(20.0)
    assert result["unit"] == "px"
    assert result["method"] == "gap_scan.v1"
    assert result["method"] == gap_scan.METHOD
    assert result["method_owner"] == "gap_scan"
    assert result["validity"] == "valid"
    assert result["reason"] and result["reason_en"]
    assert result["reason_code"] == "gap_valid"
    assert result["cross_check"]["role"] == "cross_check"
    assert result["cross_check"]["owner"] == "gap_scan"


def test_measure_delegates_to_gap_scan(monkeypatch) -> None:
    """唯一口径：本工具必须逐帧调用 `signals.gap_scan.scan_gap`（不自己算几何）。"""
    calls: list[dict] = []
    real = gap_scan.scan_gap

    def spy(*args, **kwargs):
        calls.append(kwargs)
        return real(*args, **kwargs)

    monkeypatch.setattr(gap_scan, "scan_gap", spy)
    measure.measure_window(
        [SEPARATED], boxes_a=[BOX_A], boxes_b=[BOX_B], fps=10,
    )
    assert len(calls) == 1
    assert calls[0]["axis"] == "x"
    assert calls[0]["polarity"] == "dark"


def test_axis_y_passthrough() -> None:
    upper = (30, 10, 40, 40)
    lower = (30, 70, 40, 40)
    frame = _frame((upper, lower))
    result = measure.measure_window(
        [frame], boxes_a=[upper], boxes_b=[lower], axis="y", fps=10,
    )
    assert result["validity"] == "valid"
    assert result["value"] == pytest.approx(20.0)


def test_box_overlap_does_not_become_contact() -> None:
    """FR-016：框重叠但像素边界仍分离 → 以像素为准，不是 0。"""
    frame = _frame(((0, 30, 40, 40), (80, 30, 40, 40)))
    result = measure.measure_window(
        [frame],
        boxes_a=[(-10, 30, 70, 40)],   # 与下面这个框重叠（框间距 0）
        boxes_b=[(30, 30, 70, 40)],
        fps=10,
    )
    assert result["value"] == pytest.approx(40.0)
    assert result["validity"] == "valid"
    assert result["cross_check"]["min_px"] == 0.0
    assert result["cross_check"]["agrees_on_zero"] is False
    assert result["cross_check"]["delta_px"] == pytest.approx(40.0)
    assert "框重叠" in result["reason"]


def test_overlapping_boxes_with_degenerate_scan_is_invalid() -> None:
    """框重叠 + 像素扫描退化 = 无法区分「框重叠 0」与真实接触 → invalid。"""
    blank = _frame()
    result = measure.measure_window(
        [blank],
        boxes_a=[(-10, 30, 70, 40)],
        boxes_b=[(30, 30, 70, 40)],
        fps=10,
    )
    assert result["validity"] == "invalid"
    assert result["reason_code"] == "box_overlap_unverified"
    assert result["value"] is None
    assert result["zero_kind"] is None
    assert result["contact_frames"] == 0
    assert "无法区分" in result["reason"]


def test_degenerate_scan_without_overlap_is_invalid() -> None:
    """框分离 + 扫描退化：0 是「没看清」不是「贴上」，必须是 invalid（不是 valid 的 0）。"""
    result = measure.measure_window(
        [_frame()], boxes_a=[BOX_A], boxes_b=[BOX_B], fps=10,
    )
    assert result["validity"] == "invalid"
    assert result["reason_code"] == "gap_scan_degenerate"
    assert result["value"] is None


def test_real_contact_zero_is_valid() -> None:
    """框相邻 + 内容连成一片：两个独立判据都归零 → 真实接触（仍不是碰撞结论）。"""
    touching_a = (10, 30, 40, 40)
    touching_b = (50, 30, 40, 40)
    frame = _frame((touching_a, touching_b))
    result = measure.measure_window(
        [frame], boxes_a=[touching_a], boxes_b=[touching_b], fps=10,
    )
    assert result["value"] == 0.0
    assert result["validity"] == "valid"
    assert result["zero_kind"] == "contact_boxes_agree"
    assert result["contact_frames"] == 1
    assert result["cross_check"]["min_px"] == 0.0
    assert "真实接触" in result["reason"]


def test_pixel_only_contact_overrides_separated_boxes() -> None:
    """框分离但内容连成一片：像素扫描为准记 0（框是模型粗框）。"""
    result = measure.measure_window(
        [_contact_frame()], boxes_a=[BOX_A], boxes_b=[BOX_B], fps=10,
    )
    assert result["value"] == 0.0
    assert result["validity"] == "valid"
    assert result["zero_kind"] == "contact_pixel_only"
    assert "以像素" in result["reason"]


def _five_frames_with_contact() -> tuple[list[np.ndarray], list, list]:
    frames = [SEPARATED, _contact_frame(), _contact_frame(), _contact_frame(), SEPARATED]
    return frames, [BOX_A] * 5, [BOX_B] * 5


def test_contact_duration_and_count() -> None:
    frames, boxes_a, boxes_b = _five_frames_with_contact()
    contact = measure.measure_window(
        frames, boxes_a=boxes_a, boxes_b=boxes_b, metric="contact",
        span={"t_start": 0.0, "t_end": 0.5}, fps=10,
    )
    assert contact["unit"] == "s"
    assert contact["validity"] == "valid"
    # 0.1s / 0.2s / 0.3s 三帧归零 → 持续 0.2s
    assert contact["value"] == pytest.approx(0.2)
    assert contact["contact_frames"] == 3

    counted = measure.measure_window(
        frames, boxes_a=boxes_a, boxes_b=boxes_b, metric="count",
        span={"t_start": 0.0, "t_end": 0.5}, fps=10,
    )
    assert counted["unit"] == "count"
    assert counted["value"] == 1
    assert "不是目标计数" in counted["reason"]


def test_single_frame_contact_duration_is_not_fabricated() -> None:
    frames = [SEPARATED, _contact_frame(), SEPARATED]
    result = measure.measure_window(
        frames, boxes_a=[BOX_A] * 3, boxes_b=[BOX_B] * 3, metric="contact",
        span={"t_start": 0.0, "t_end": 0.3}, fps=10,
    )
    assert result["validity"] == "invalid"
    assert result["reason_code"] == "contact_duration_single_frame"
    assert result["contact_frames"] == 1


def test_contact_without_timebase_is_invalid() -> None:
    frames, boxes_a, boxes_b = _five_frames_with_contact()
    result = measure.measure_window(
        frames, boxes_a=boxes_a, boxes_b=boxes_b, metric="contact",
    )
    assert result["validity"] == "invalid"
    assert result["reason_code"] == "no_timebase"


def test_unsupported_metric_is_refused_not_faked() -> None:
    """speed / area_ratio 不归 gap_scan 口径：拒绝并给原因，不编数字。"""
    result = measure.measure_window(
        [SEPARATED], boxes_a=[BOX_A], boxes_b=[BOX_B], metric="speed", fps=10,
    )
    assert result["value"] is None
    assert result["validity"] == "invalid"
    assert result["reason_code"] == "metric_not_owned"
    assert "speed" in result["reason"]


def test_bad_inputs_return_invalid_instead_of_raising() -> None:
    no_frames = measure.measure_window([], boxes_a=[], boxes_b=[])
    assert no_frames["reason_code"] == "no_frames"

    mismatch = measure.measure_window(
        [SEPARATED], boxes_a=[BOX_A], boxes_b=[], fps=10,
    )
    assert mismatch["reason_code"] == "frame_count_mismatch"

    no_boxes = measure.measure_window(
        [SEPARATED], boxes_a=[None], boxes_b=[None], fps=10,
    )
    assert no_boxes["reason_code"] == "no_target_boxes"

    # 非法框（宽 0）按「该帧没有目标框」处理，不抛异常
    bad_box = measure.measure_window(
        [SEPARATED], boxes_a=[(10, 30, 0, 40)], boxes_b=[BOX_B], fps=10,
    )
    assert bad_box["reason_code"] in ("no_target_boxes",)


def test_degraded_frames_are_excluded_from_gap() -> None:
    frames = [SEPARATED, _frame(), SEPARATED]
    result = measure.measure_window(
        frames, boxes_a=[BOX_A] * 3, boxes_b=[BOX_B] * 3,
        span={"t_start": 0.0, "t_end": 0.3}, fps=10,
    )
    assert result["value"] == pytest.approx(20.0)
    assert result["validity"] == "valid"
    assert result["degraded_frames"] == 1
    assert result["partial"] is True
    assert "退化" in result["reason"]


# ---------------------------------------------------------------------------
# T039：valid + 密度 ≥2fps 才写 measured
# ---------------------------------------------------------------------------
def test_coverage_partition_rules() -> None:
    # 纯语义映射（用户/T039 的基本契约：valid → measured，invalid → failed）
    assert measure.coverage_partition("valid") == "measured"
    assert measure.coverage_partition("invalid") == "failed"
    # 给了密度就再过 FR-102 的 ≥2fps 门槛
    assert measure.coverage_partition("valid", fps=10) == "measured"
    assert measure.coverage_partition("valid", fps=2.0) == "measured"
    assert measure.coverage_partition("valid", fps=1.0) == "failed"
    assert measure.coverage_partition("valid", fps=None) == "failed"
    assert measure.coverage_partition("invalid", fps=10) == "failed"
    assert measure.coverage_partition("unknown", fps=10) == "failed"


def test_coverage_delta_maps_validity_to_lane() -> None:
    valid = measure.measure_window(
        [SEPARATED], boxes_a=[BOX_A], boxes_b=[BOX_B],
        span={"t_start": 1.0, "t_end": 2.0}, fps=10,
    )
    measured = measure.coverage_delta(valid)
    assert len(measured["measured"]) == 1
    entry = measured["measured"][0]
    assert entry["t_start"] == 1.0 and entry["t_end"] == 2.0
    assert entry["method"] == "gap_scan.v1"
    assert entry["validity"] == "valid"
    assert entry["metric"] == "gap"

    invalid = measure.measure_window(
        [_frame()], boxes_a=[BOX_A], boxes_b=[BOX_B],
        span={"t_start": 1.0, "t_end": 2.0}, fps=10,
    )
    failed = measure.coverage_delta(invalid)
    assert "measured" not in failed
    assert failed["failed"][0]["reason_code"] == "gap_scan_degenerate"

    low_density = measure.coverage_delta(
        measure.measure_window(
            [SEPARATED], boxes_a=[BOX_A], boxes_b=[BOX_B],
            span={"t_start": 0.0, "t_end": 1.0}, fps=1,
        )
    )
    assert low_density["failed"][0]["reason_code"] == "low_density"


def test_low_density_valid_gap_still_fails_the_measured_lane() -> None:
    result = measure.measure_window(
        [SEPARATED], boxes_a=[BOX_A], boxes_b=[BOX_B],
        span={"t_start": 0.0, "t_end": 1.0}, fps=1,
    )
    assert result["validity"] == "valid"          # 数值本身有效
    assert result["fps"] == pytest.approx(1.0)
    assert measure.coverage_partition(result["validity"], fps=result["fps"]) == "failed"


def test_coverage_delta_splits_partial_windows() -> None:
    """半覆盖窗口不得整段升级成 measured：没测到的采样段进 failed。"""
    frames, boxes_a, _ = _five_frames_with_contact()
    boxes_b = [BOX_B, None, BOX_B, BOX_B, BOX_B]
    result = measure.measure_window(
        frames, boxes_a=boxes_a, boxes_b=boxes_b, metric="contact",
        span={"t_start": 0.0, "t_end": 0.4}, fps=10,
    )
    assert result["validity"] == "valid"
    assert result["partial"] is True
    delta = measure.coverage_delta(result)
    assert delta["measured"], delta
    assert delta["failed"], delta
    assert delta["failed"][0]["reason_code"] == "partial_frames"
    total = sum(item["t_end"] - item["t_start"]
                for lane in delta.values() for item in lane)
    assert total == pytest.approx(0.4, abs=1e-6)
