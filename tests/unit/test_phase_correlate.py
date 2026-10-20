"""T065（部分）：相位相关相对位移与去抖动的确定性单测。

合成场景全部写死 seed（宪法「质量门」禁止随机性带来的不确定结果）：
纹理图 + `cv2.warpAffine` 已知平移 → 断言恢复误差 ≤ 0.5px（亚像素口径）。

导入方式：把仓库根的 `src/` 加入 sys.path（本仓库不装 editable，`.venv` 内无 pip）。
"""

from __future__ import annotations

import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
_SRC = str(_REPO_ROOT / "src")
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

import cv2
import numpy as np
import pytest

from panoptes.signals.phase_correlate import (
    displacement_series,
    phase_shift,
    relative_displacement_series,
    shrink_series,
)

pytestmark = pytest.mark.unit

_TOL_PX = 0.5


def _texture(h: int, w: int, *, seed: int, blur: float = 1.5) -> np.ndarray:
    """固定 seed 的带限噪声纹理：既有高频细节（相位相关需要），又不是棋盘那种周期图。"""
    rng = np.random.default_rng(seed)
    noise = rng.integers(0, 256, (h, w)).astype(np.float32)
    return cv2.GaussianBlur(noise, (0, 0), blur)


def _shift(img: np.ndarray, dx: float, dy: float) -> np.ndarray:
    """整图平移 (dx, dy)：内容跟着动，边界反射填充（模拟真实取景边缘）。"""
    h, w = img.shape[:2]
    mat = np.float32([[1, 0, dx], [0, 1, dy]])
    return cv2.warpAffine(img, mat, (w, h), borderMode=cv2.BORDER_REFLECT)


# ---------------------------------------------------------------------------
# phase_shift
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "dx, dy",
    [(7.0, 3.0), (12.5, -4.25), (-9.0, 2.0), (3.0, -3.0), (0.0, 0.0)],
)
def test_phase_shift_recovers_known_translation(dx, dy):
    img = _texture(120, 160, seed=1234)
    got_x, got_y = phase_shift(img, _shift(img, dx, dy))
    assert abs(got_x - dx) <= _TOL_PX
    assert abs(got_y - dy) <= _TOL_PX


def test_phase_shift_sign_convention():
    """约定：返回值 = 内容从 a 到 b 的平移量（b 相对 a）。"""
    a = _texture(96, 128, seed=77)
    b = _shift(a, 6.0, -2.0)
    dx_ab, dy_ab = phase_shift(a, b)
    dx_ba, dy_ba = phase_shift(b, a)
    assert dx_ab > 0 and dy_ab < 0
    assert dx_ba == pytest.approx(-dx_ab, abs=0.2)
    assert dy_ba == pytest.approx(-dy_ab, abs=0.2)


def test_phase_shift_size_mismatch_raises():
    with pytest.raises(ValueError):
        phase_shift(np.zeros((40, 40), np.float32), np.zeros((40, 41), np.float32))


@pytest.mark.parametrize("value", [0, 128, 255])
def test_phase_shift_degenerate_returns_zero(value):
    """常数/全零窗口：OpenCV 会返回 (w/2, h/2) 的伪值，必须被识别成退化并归零。"""
    img = np.full((64, 64), value, np.float32)
    assert phase_shift(img, img) == (0.0, 0.0)


def test_phase_shift_accepts_bgr_and_gray_alike():
    gray = _texture(80, 96, seed=9)
    bgr = np.stack([gray, gray, gray], axis=-1).astype(np.uint8)
    dy = 4.0
    assert phase_shift(gray, _shift(gray, 0.0, dy))[1] == pytest.approx(
        phase_shift(bgr, _shift(bgr, 0.0, dy))[1], abs=0.1
    )


# ---------------------------------------------------------------------------
# displacement_series
# ---------------------------------------------------------------------------


def _pan_frames(n: int, step: float, *, h: int = 160, w: int = 220, seed: int = 21):
    img = _texture(h, w, seed=seed)
    return np.stack([_shift(img, step * i, 0.0) for i in range(n)])


def test_displacement_series_first_reference_recovers_camera_pan():
    step, n = 3.0, 8
    frames = _pan_frames(n, step).astype(np.uint8)
    roi = (30, 20, 120, 100)
    series = displacement_series(frames, roi, reference="first")

    assert len(series) == n
    assert series[0] == (0.0, 0.0)
    for i, (dx, dy) in enumerate(series):
        assert abs(dx - step * i) <= _TOL_PX
        assert abs(dy) <= _TOL_PX


def test_displacement_series_prev_reference_accumulates_increments():
    step, n = 3.0, 8
    frames = _pan_frames(n, step).astype(np.uint8)
    roi = (30, 20, 120, 100)
    first = displacement_series(frames, roi, reference="first")
    prev = displacement_series(frames, roi, reference="prev")

    assert prev[0] == (0.0, 0.0)
    for (fx, _), (px, _) in zip(first, prev, strict=True):
        assert abs(px - fx) <= 1.0  # 两种参考口径在匀速平移下应一致（容许累积误差）


def test_displacement_series_validates_reference_and_roi():
    frames = _pan_frames(4, 2.0).astype(np.uint8)
    with pytest.raises(ValueError):
        displacement_series(frames, (10, 10, 50, 50), reference="middle")
    with pytest.raises(ValueError):
        displacement_series(frames, (200, 10, 50, 50))  # 越界不静默裁剪
    with pytest.raises(ValueError):
        displacement_series(frames, (10, 10, 1, 50))  # 窗口过小


# ---------------------------------------------------------------------------
# 去抖动（bg_roi）：设计文档 §4 P4"以背景区块为基准去抖动"
# ---------------------------------------------------------------------------

_H, _W = 260, 340
_BG_BOX = 90
_OBJ_BASE = (110, 80)
_FG_ROI = (_OBJ_BASE[0] - 25, _OBJ_BASE[1] - 25, 140, 140)
_BG_ROI = (10, 10, 120, 120)
_OBJECT_STEP = 2.0
# 写死的整机抖动序列（含 x/y 双轴）：不做基准修正时它就是前景位移里的误差
_JITTER = [
    (0.0, 0.0),
    (2.0, -1.0),
    (-1.0, 2.0),
    (3.0, -2.0),
    (1.0, 1.0),
    (-2.0, -1.0),
    (2.5, -0.5),
    (-1.5, 1.5),
]


def _jittered_scene(relative_steps: list[float]):
    """背景纹理 + 一个高对比纹理目标；整体按 _JITTER 抖动，目标另有相对位移。

    返回 (frames, 目标相对背景的真实位移 x 序列)。
    """
    rng = np.random.default_rng(11)
    bg = cv2.GaussianBlur(rng.integers(40, 120, (_H, _W)).astype(np.float32), (0, 0), 1.5)
    rng_obj = np.random.default_rng(29)
    obj = cv2.GaussianBlur(
        rng_obj.integers(120, 255, (_BG_BOX, _BG_BOX)).astype(np.float32), (0, 0), 1.2
    )
    frames = []
    for (jx, jy), rel in zip(_JITTER, relative_steps, strict=True):
        canvas = bg.copy()
        ox = int(round(_OBJ_BASE[0] + rel))
        oy = _OBJ_BASE[1]
        canvas[oy : oy + _BG_BOX, ox : ox + _BG_BOX] = obj
        frames.append(_shift(canvas, jx, jy))
    return np.stack(frames).astype(np.uint8)


def test_bg_roi_removes_global_jitter():
    truth = [_OBJECT_STEP * i for i in range(len(_JITTER))]
    frames = _jittered_scene(truth)

    raw = displacement_series(frames, _FG_ROI, reference="first", bg_roi=None)
    dejittered = displacement_series(frames, _FG_ROI, reference="first", bg_roi=_BG_ROI)

    raw_err = max(abs(dx - t) for (dx, _), t in zip(raw, truth, strict=True))
    fixed_err = max(abs(dx - t) for (dx, _), t in zip(dejittered, truth, strict=True))

    # 不做基准修正时抖动原样混进"前景位移"
    assert raw_err >= 1.5
    # 以背景区块为基准后，前景位移逼近真实相对位移
    assert fixed_err <= 0.8
    assert fixed_err < raw_err
    # y 方向同理：去掉抖动后应基本为 0
    assert abs(dejittered[-1][1]) <= 0.8


def test_relative_displacement_series_tracks_closing_targets():
    """两目标相对靠近 2px/帧：相对位移标量应线性增长，且对整机抖动不敏感。"""
    rng = np.random.default_rng(5)
    bg = cv2.GaussianBlur(rng.integers(40, 120, (300, 420)).astype(np.float32), (0, 0), 1.5)
    obj_a = _texture(80, 80, seed=17, blur=1.2)
    obj_b = _texture(80, 80, seed=31, blur=1.2)
    base_a = (60, 60)
    base_b = (300, 180)
    steps = [0, -2, -4, -6, -8, -10, -12, -14]  # B 相对背景向 A 靠近
    frames = []
    for (jx, jy), rel in zip(_JITTER, steps, strict=True):
        canvas = bg.copy()
        canvas[base_a[1] : base_a[1] + 80, base_a[0] : base_a[0] + 80] = obj_a
        bx = base_b[0] + rel
        canvas[base_b[1] : base_b[1] + 80, bx : bx + 80] = obj_b
        frames.append(_shift(canvas, jx, jy))
    frames = np.stack(frames).astype(np.uint8)

    roi_a = (base_a[0] - 20, base_a[1] - 20, 120, 120)
    roi_b = (base_b[0] - 27, base_b[1] - 20, 120, 120)
    bg_roi = (10, 210, 140, 80)

    series = relative_displacement_series(frames, roi_a, roi_b, bg_roi=bg_roi)
    truth = [abs(s) for s in steps]
    assert len(series) == len(truth)
    assert series[0] == 0.0
    assert max(abs(v - t) for v, t in zip(series, truth, strict=True)) <= 0.5
    # 单调不减：两目标始终在相对靠近
    assert all(b >= a - 0.1 for a, b in zip(series, series[1:]))  # noqa: B905 - adjacent pairs

    # 相对位移的构造本身对整机抖动免疫（背景分量在相减时抵消）
    no_bg = relative_displacement_series(frames, roi_a, roi_b, bg_roi=None)
    assert max(abs(v - t) for v, t in zip(no_bg, truth, strict=True)) <= 0.5
    # 但单个目标的位移会被抖动污染——这正是 bg_roi 存在的理由
    solo = displacement_series(frames, roi_b, reference="first", bg_roi=None)
    solo_fixed = displacement_series(frames, roi_b, reference="first", bg_roi=bg_roi)
    assert max(abs(dx - t) for (dx, _), t in zip(solo, truth, strict=True)) > max(
        abs(dx - t) for (dx, _), t in zip(solo_fixed, truth, strict=True)
    )


def test_phase_measurements_are_deterministic():
    frames = _jittered_scene([_OBJECT_STEP * i for i in range(len(_JITTER))])
    a = displacement_series(frames, _FG_ROI, reference="first", bg_roi=_BG_ROI)
    b = displacement_series(frames, _FG_ROI, reference="first", bg_roi=_BG_ROI)
    assert a == b


# ---------------------------------------------------------------------------
# shrink_series
# ---------------------------------------------------------------------------


def test_shrink_series_total_and_tail_rate():
    total, rate = shrink_series([40, 30, 20, 10, 0])
    assert total == pytest.approx(40.0)
    # 最后 10%（至少 2 点）= [10, 0] → 平均逐帧增量 -10
    assert rate == pytest.approx(-10.0)

    total, rate = shrink_series([40, 38, 36, 34, 32, 30])
    assert total == pytest.approx(10.0)
    assert rate == pytest.approx(-2.0)  # 尾段 [32, 30]


def test_shrink_series_reports_growth_as_negative_rate():
    total, rate = shrink_series([10, 20, 30])
    assert total == pytest.approx(20.0)  # 总变化量取绝对值，方向由判据方比较首末值
    assert rate == pytest.approx(10.0)


@pytest.mark.parametrize("series", [[], [5.0], [5.0, 5.0], [np.nan, 1.0]])
def test_shrink_series_degenerate_returns_zeros(series):
    assert shrink_series(series) == (0.0, 0.0)


def test_shrink_series_is_flat_for_constant_series():
    assert shrink_series([7.0] * 12) == (0.0, 0.0)
