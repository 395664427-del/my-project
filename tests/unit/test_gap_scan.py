"""T065（部分）：像素边界扫描与间隙曲线的确定性单测。

合成场景：亮背景上的暗方块（polarity="dark"）与暗背景上的亮方块（polarity="light"）
按已知像素间距摆位——间隙是**可数**的，因此断言的是精确值而不是"大约"。

导入方式：把仓库根的 `src/` 加入 sys.path（本仓库不装 editable，`.venv` 内无 pip）。
"""

from __future__ import annotations

import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
_SRC = str(_REPO_ROOT / "src")
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

import numpy as np
import pytest

from panoptes.signals.gap_scan import (
    NOTE_BAND_EMPTY,
    NOTE_LOW_CONTRAST,
    NOTE_NO_CONTENT,
    gap_between_boxes,
    gap_series_from_boxes,
    gap_series_from_frames,
    scan_gap,
)

pytestmark = pytest.mark.unit

_H = _W = 220
_BOX = 30
_BG_VALUE = 210
_OBJ_VALUE = 40
_ORIGIN = (60, 85)


def _dark_squares(gap: int, *, origin: tuple[int, int] = _ORIGIN) -> tuple[np.ndarray, tuple, tuple]:
    """亮背景上的两个暗方块，水平间隙 = `gap` 像素（逐像素可数）。"""
    img = np.full((_H, _W), _BG_VALUE, np.uint8)
    xa, ya = origin
    xb = xa + _BOX + gap
    img[ya : ya + _BOX, xa : xa + _BOX] = _OBJ_VALUE
    img[ya : ya + _BOX, xb : xb + _BOX] = _OBJ_VALUE
    return img, (xa, ya, _BOX, _BOX), (xb, ya, _BOX, _BOX)


def _light_squares(gap: int) -> tuple[np.ndarray, tuple, tuple]:
    img = np.full((_H, _W), _OBJ_VALUE, np.uint8)
    xa, ya = _ORIGIN
    xb = xa + _BOX + gap
    img[ya : ya + _BOX, xa : xa + _BOX] = _BG_VALUE
    img[ya : ya + _BOX, xb : xb + _BOX] = _BG_VALUE
    return img, (xa, ya, _BOX, _BOX), (xb, ya, _BOX, _BOX)


def _stacked_squares(gap: int) -> tuple[np.ndarray, tuple, tuple]:
    """上下分列的两个暗方块（axis="y"），垂直间隙 = `gap` 像素。"""
    img = np.full((_H, _W), _BG_VALUE, np.uint8)
    xa, ya = 95, 40
    yb = ya + _BOX + gap
    img[ya : ya + _BOX, xa : xa + _BOX] = _OBJ_VALUE
    img[yb : yb + _BOX, xa : xa + _BOX] = _OBJ_VALUE
    return img, (xa, ya, _BOX, _BOX), (xa, yb, _BOX, _BOX)


# ---------------------------------------------------------------------------
# gap_between_boxes：框间距（粗估口径）
# ---------------------------------------------------------------------------


def test_gap_between_boxes_geometry():
    assert gap_between_boxes((0, 0, 10, 10), (30, 0, 10, 10)) == pytest.approx(20.0)
    assert gap_between_boxes((0, 0, 10, 10), (0, 20, 10, 10)) == pytest.approx(10.0)
    # 两轴都分离 → 最近角点的欧氏距离（dx=3, dy=4 → 5）
    assert gap_between_boxes((0, 0, 10, 10), (13, 14, 10, 10)) == pytest.approx(5.0)
    assert gap_between_boxes((0, 0, 10, 10), (10, 0, 10, 10)) == pytest.approx(0.0)  # 相邻
    assert gap_between_boxes((0, 0, 20, 20), (5, 5, 5, 5)) == pytest.approx(0.0)  # 重叠/嵌套
    assert gap_between_boxes((0, 0, 10, 10), (30, 10, 10, 10)) == pytest.approx(20.0)  # y 相接


def test_gap_between_boxes_rejects_bad_boxes():
    with pytest.raises(ValueError):
        gap_between_boxes((0, 0, 0, 10), (10, 0, 10, 10))
    with pytest.raises(ValueError):
        gap_between_boxes((0, 0, 10), (10, 0, 10, 10))


def test_gap_series_from_boxes_requires_matching_lengths():
    with pytest.raises(ValueError):
        gap_series_from_boxes([(0, 0, 10, 10)], [(30, 0, 10, 10), (40, 0, 10, 10)])


# ---------------------------------------------------------------------------
# scan_gap：像素边界扫描（判"归零"的口径）
# ---------------------------------------------------------------------------


def test_scan_gap_recovers_pixel_gap_across_closing_sequence():
    truth = [40, 20, 10, 5, 2, 1, 0]
    measured = []
    for gap in truth:
        img, box_a, box_b = _dark_squares(gap)
        notes: list[str] = []
        measured.append(scan_gap(img, box_a, box_b, notes=notes))
        assert notes == []  # 正常测量不得夹带退化标记

    for got, want in zip(measured, truth, strict=True):
        assert got == pytest.approx(float(want))
    # 单调不增，末端归零
    assert all(b <= a for a, b in zip(measured, measured[1:]))  # noqa: B905 - adjacent pairs
    assert measured[-1] == pytest.approx(0.0)


def test_scan_gap_beats_loose_boxes():
    """画面重叠 ≠ 接触：模型粗框已经贴上（框间距 0），像素扫描仍看得出真实间隙。"""
    img, box_a, box_b = _dark_squares(20)
    loose_a = (box_a[0] - 10, box_a[1], _BOX + 20, _BOX)
    loose_b = (box_b[0] - 10, box_b[1], _BOX + 20, _BOX)
    assert gap_between_boxes(loose_a, loose_b) == pytest.approx(0.0)  # 粗框口径：已"接触"
    assert scan_gap(img, loose_a, loose_b) == pytest.approx(20.0)  # 像素口径：仍隔 20px


def test_scan_gap_argument_order_does_not_matter():
    img, box_a, box_b = _dark_squares(20)
    assert scan_gap(img, box_a, box_b) == pytest.approx(scan_gap(img, box_b, box_a))


def test_scan_gap_light_polarity():
    img, box_a, box_b = _light_squares(20)
    assert scan_gap(img, box_a, box_b, polarity="light") == pytest.approx(20.0)
    # 极性选反时亮目标被当成背景：不得静默给出"0 间隙"这个最危险的结论
    assert scan_gap(img, box_a, box_b, polarity="dark") != pytest.approx(0.0)


def test_scan_gap_axis_y_and_touching_case():
    img, box_a, box_b = _stacked_squares(42)
    assert scan_gap(img, box_a, box_b, axis="y") == pytest.approx(42.0)
    img0, box_a0, box_b0 = _stacked_squares(0)
    assert scan_gap(img0, box_a0, box_b0, axis="y") == pytest.approx(0.0)


def test_scan_gap_fixed_threshold_matches_otsu_result():
    img, box_a, box_b = _dark_squares(20)
    assert scan_gap(img, box_a, box_b, thresh=125) == pytest.approx(20.0)


def test_scan_gap_with_partially_overlapping_cross_ranges():
    """两框在交叉轴上部分错开：重叠区内的采样线仍同时穿过两个目标 → 正常测量。"""
    img = np.full((_H, _W), _BG_VALUE, np.uint8)
    img[40:70, 60:90] = _OBJ_VALUE
    img[60:90, 110:140] = _OBJ_VALUE
    box_a = (60, 40, _BOX, _BOX)
    box_b = (110, 60, _BOX, _BOX)
    notes: list[str] = []
    assert scan_gap(img, box_a, box_b, notes=notes) == pytest.approx(20.0)
    assert notes == []


def test_scan_gap_disjoint_cross_ranges_degrades_with_note():
    """两框在交叉轴上完全错开（斜对角布局）：任何一条水平线都不同时穿过两个目标，
    一维扫描无法定界 → 必须显式退化，而不是猜一个值或静默报 0。"""
    img = np.full((_H, _W), _BG_VALUE, np.uint8)
    img[40:70, 60:90] = _OBJ_VALUE
    img[150:180, 110:140] = _OBJ_VALUE
    notes: list[str] = []
    assert scan_gap(img, (60, 40, _BOX, _BOX), (110, 150, _BOX, _BOX), notes=notes) == 0.0
    assert notes  # 退化必须留痕


def test_scan_gap_degenerate_no_content_returns_zero_with_note():
    uniform = np.full((_H, _W), _BG_VALUE, np.uint8)
    notes: list[str] = []
    assert scan_gap(uniform, (60, 85, _BOX, _BOX), (140, 85, _BOX, _BOX), notes=notes) == 0.0
    assert notes == [NOTE_LOW_CONTRAST]

    # 平滑渐变：任何阈值都能把它切成两半，但没有真实边界 → 必须退化而不是硬报一个间隙
    gradient = np.tile(np.linspace(80, 180, _W).astype(np.uint8), (_H, 1))
    notes = []
    assert scan_gap(gradient, (60, 85, _BOX, _BOX), (140, 85, _BOX, _BOX), notes=notes) == 0.0
    assert notes and notes[0] in {NOTE_NO_CONTENT, NOTE_LOW_CONTRAST}


def test_scan_gap_band_empty_returns_zero_with_note():
    """画布窄到装不下扫描带（含背景边距）时走退化分支并留痕。"""
    tiny = np.full((10, 2), _BG_VALUE, np.uint8)
    notes: list[str] = []
    assert scan_gap(tiny, (0, 0, 1, 10), (1, 0, 1, 10), notes=notes) == 0.0
    assert notes == [NOTE_BAND_EMPTY]


def test_scan_gap_rejects_bad_axis_and_polarity():
    img, box_a, box_b = _dark_squares(20)
    with pytest.raises(ValueError):
        scan_gap(img, box_a, box_b, axis="z")
    with pytest.raises(ValueError):
        scan_gap(img, box_a, box_b, polarity="auto")


# ---------------------------------------------------------------------------
# 序列接口
# ---------------------------------------------------------------------------


def test_gap_series_from_boxes_is_monotone_to_zero():
    truth = [40, 30, 20, 10, 0]
    boxes_a = [(0, 0, 10, 10)] * len(truth)
    boxes_b = [(10 + g, 0, 10, 10) for g in truth]
    series = gap_series_from_boxes(boxes_a, boxes_b)
    assert series == pytest.approx([float(g) for g in truth])
    assert all(b <= a for a, b in zip(series, series[1:]))  # noqa: B905 - adjacent pairs
    assert series[-1] == 0.0


def test_gap_series_from_frames_matches_per_frame_scan():
    gaps = [40, 20, 10, 0]
    images, box_as, box_bs = [], [], []
    for gap in gaps:
        img, box_a, box_b = _dark_squares(gap)
        images.append(img)
        box_as.append(box_a)
        box_bs.append(box_b)
    frames = np.stack([np.stack([im, im, im], axis=-1) for im in images])  # BGR 三通道

    notes: list[str] = []
    series = gap_series_from_frames(frames, box_as, box_bs, notes=notes)
    assert series == pytest.approx([float(g) for g in gaps])
    assert notes == []

    # 退化帧逐帧留痕（带帧号前缀，便于报告"已知局限"逐帧引用）
    frames[2] = np.full((_H, _W, 3), _BG_VALUE, np.uint8)
    notes = []
    series = gap_series_from_frames(frames, box_as, box_bs, notes=notes)
    assert series[3] == pytest.approx(0.0)  # 退化帧照契约返回 0
    assert notes == [f"frame2:{NOTE_LOW_CONTRAST}"]


def test_gap_series_from_frames_validates_lengths():
    img, box_a, box_b = _dark_squares(20)
    frames = np.stack([img, img])
    with pytest.raises(ValueError):
        gap_series_from_frames(frames, [box_a], [box_b, box_b])
    with pytest.raises(ValueError):
        gap_series_from_frames(np.zeros((2, 4, 4, 5), np.uint8), [box_a, box_a], [box_b, box_b])


def test_gap_scan_is_deterministic():
    img, box_a, box_b = _dark_squares(13)
    assert scan_gap(img, box_a, box_b) == scan_gap(img, box_a, box_b)
    frames = np.stack([img, img, img])
    a = gap_series_from_frames(frames, [box_a] * 3, [box_b] * 3)
    b = gap_series_from_frames(frames, [box_a] * 3, [box_b] * 3)
    assert a == b
