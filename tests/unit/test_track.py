"""T065（部分）：模板匹配质心跟踪与冲击型转折检出的确定性单测。

全部用**合成帧序列**（固定 seed 的纹理背景 + 固定纹理的方块目标），不依赖真实视频：
真实视频的回归留给集成测试（research.md 决策 3 的验证方式）。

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

from panoptes.signals.track import TrackResult, detect_impact, track_template

pytestmark = pytest.mark.unit

_BLOCK = 30
_FRAME = 200
_STEP = 6.0
_FPS = 10.0
_ORIGIN = (40, 80)


def _scene(positions: list[tuple[int, int]], *, occluded: tuple[int, ...] = ()) -> np.ndarray:
    """深色纹理背景 + 固定纹理方块；(x,y) 为方块左上角；occluded 中的帧不画方块。"""
    rng = np.random.default_rng(7)
    bg = rng.integers(20, 60, (_FRAME, _FRAME)).astype(np.uint8)
    block = rng.integers(150, 255, (_BLOCK, _BLOCK)).astype(np.uint8)
    frames = []
    for i, (px, py) in enumerate(positions):
        frame = bg.copy()
        if i not in occluded:
            frame[py : py + _BLOCK, px : px + _BLOCK] = block
        frames.append(frame)
    return np.stack(frames)


def _uniform_positions(n: int, *, step: float = _STEP) -> list[tuple[int, int]]:
    return [(int(_ORIGIN[0] + step * i), _ORIGIN[1]) for i in range(n)]


def _stop_positions(moving: int, still: int) -> list[tuple[int, int]]:
    """先匀速移动 moving 帧，再原地不动 still 帧（位置序列停在最后一格）。"""
    positions = _uniform_positions(moving)
    return positions + [positions[-1]] * still


def test_uniform_motion_gives_constant_dx_and_no_impact():
    frames = _scene(_uniform_positions(12))
    result = track_template(frames, (*_ORIGIN, _BLOCK, _BLOCK), fps=_FPS)

    assert isinstance(result, TrackResult)
    assert result.success is True
    assert result.lost_frames == 0
    assert len(result.t_series) == 12
    assert len(result.cx) == 12 and len(result.cy) == 12
    assert len(result.dx_series) == 11 and len(result.speed_series) == 11

    # 位移近似常数（合成数据是整像素平移，容差只留给匹配量化误差）
    assert max(abs(d - _STEP) for d in result.dx_series) <= 0.05
    # 速度 = 位移 × fps
    assert max(abs(s - _STEP * _FPS) for s in result.speed_series) <= 0.5
    # 质心沿 x 单调前进、y 恒定
    assert all(b > a for a, b in zip(result.cx, result.cx[1:]))  # noqa: B905 - adjacent pairs
    assert max(abs(c - (_ORIGIN[1] + _BLOCK / 2)) for c in result.cy) <= 0.5
    # 时间轴 = 帧号 / fps
    assert result.t_series[0] == 0.0
    assert abs(result.t_series[-1] - 11 / _FPS) <= 1e-9

    assert detect_impact(result.dx_series) is False


def test_sudden_stop_is_detected_as_impact():
    frames = _scene(_stop_positions(moving=9, still=7))
    result = track_template(frames, (*_ORIGIN, _BLOCK, _BLOCK), fps=_FPS)

    assert result.success is True
    assert result.lost_frames == 0
    # 前 8 步匀速 6px，其后停住
    assert all(abs(d - _STEP) <= 0.05 for d in result.dx_series[:8])
    assert all(d <= 0.05 for d in result.dx_series[8:])
    assert detect_impact(result.dx_series) is True
    # 停住后质心不再变化（不外推、不抖动）
    assert result.cx[-1] == pytest.approx(result.cx[8], abs=1e-9)


def test_lost_frame_freezes_position_without_extrapolation():
    # 步长取 2px：丢失一帧后目标只前进 4px，仍在搜索窗（±30% 目标尺寸 = ±9px）内，
    # 复现时能立刻回正——这正是"不外推"要保住的性质（外推反而会引入假位移）
    step = 2.0
    positions = _uniform_positions(10, step=step)
    frames = _scene(positions, occluded=(5,))  # 第 5 帧方块被完全遮挡
    result = track_template(frames, (*_ORIGIN, _BLOCK, _BLOCK), fps=_FPS)

    assert result.lost_frames == 1
    assert result.success is True
    # 丢帧处沿用上一位置：进入该帧的位移为 0，且质心与上一帧完全相同
    assert result.dx_series[4] == pytest.approx(0.0, abs=1e-9)
    assert result.cx[5] == pytest.approx(result.cx[4], abs=1e-9)
    # 目标复现后位置立刻回正（差值 = 冻结期间累积的两步真实位移，既无外推也无跳变）
    assert result.dx_series[5] == pytest.approx(2 * step, abs=0.05)
    # 单帧锯齿不构成冲击型转折（"停住"必须维持，见 detect_impact 的注释）
    assert detect_impact(result.dx_series) is False


def test_success_false_when_mostly_lost():
    positions = _uniform_positions(12)
    frames = _scene(positions, occluded=tuple(range(3, 12)))  # 12 帧里丢 9 帧
    result = track_template(frames, (*_ORIGIN, _BLOCK, _BLOCK), fps=_FPS)

    assert result.lost_frames == 9
    assert result.success is False


def test_update_template_keeps_integer_tracking():
    frames = _scene(_uniform_positions(10))
    fixed = track_template(
        frames, (*_ORIGIN, _BLOCK, _BLOCK), fps=_FPS, update_template=False
    )
    adaptive = track_template(
        frames, (*_ORIGIN, _BLOCK, _BLOCK), fps=_FPS, update_template=True
    )
    # 刚性平移下两种模板策略都应给出同一条匀速曲线
    for a, b in zip(fixed.dx_series, adaptive.dx_series, strict=True):
        assert abs(a - b) <= 0.05
    assert fixed.lost_frames == 0 and adaptive.lost_frames == 0


@pytest.mark.parametrize(
    "series, expected",
    [
        ([6.0] * 15, False),  # 匀速：无转折
        ([0.0] * 10, False),  # 静止：位移恒为 0
        ([6.0] * 9 + [0.0] * 6, True),  # 匀速后停住
        ([10.0, 10.0, 10.0, 10.0, 1.0, 1.0, 1.0], True),  # 急减速到低速滑行
        ([0.0, 0.0, 6.0, 6.0, 6.0], False),  # 起步加速不是冲击（只认减速方向）
        (
            [6.0, 5.5, 5.0, 4.5, 4.0, 3.5, 3.0, 2.5, 2.0, 1.5, 1.0, 0.5, 0.0],
            False,
        ),  # 平缓刹停：没有"急剧"转折
        ([6.0, 6.0, 6.0, 6.0, 6.0, 0.0, 6.0, 6.0, 6.0], False),  # 单帧锯齿（遮挡）
        ([6.0, 5.8, 6.2, 5.9, 6.1, 6.0, 5.7, 6.3], False),  # 匀速加噪声
        ([], False),  # 空序列
        ([5.0], False),
        ([5.0, 5.0], False),  # 样本太少，构不成"由平稳段突变"
    ],
)
def test_detect_impact_boundaries(series, expected):
    assert detect_impact(series) is expected
    assert detect_impact(series) is expected  # 确定性：同一输入同一输出


def test_detect_impact_respects_min_delta():
    # 减速幅度 0.5px/帧：低于 min_delta，不算冲击；降低门槛后同一序列被判为冲击
    series = [1.0] * 8 + [0.5] * 8
    assert detect_impact(series, min_delta=1.0) is False
    assert detect_impact(series, min_delta=0.3) is True


def test_track_is_deterministic():
    frames = _scene(_stop_positions(moving=8, still=6))
    a = track_template(frames, (*_ORIGIN, _BLOCK, _BLOCK), fps=_FPS)
    b = track_template(frames, (*_ORIGIN, _BLOCK, _BLOCK), fps=_FPS)
    assert a == b  # dataclass 逐字段相等


def test_track_accepts_gray_and_bgr_alike():
    gray = _scene(_uniform_positions(8))
    bgr = np.stack([gray, gray, gray], axis=-1)  # 三通道等值 → 灰度化后同一场景
    from_gray = track_template(gray, (*_ORIGIN, _BLOCK, _BLOCK), fps=_FPS)
    from_bgr = track_template(bgr, (*_ORIGIN, _BLOCK, _BLOCK), fps=_FPS)
    assert from_gray.dx_series == pytest.approx(from_bgr.dx_series, abs=1e-6)


def test_track_rejects_bad_inputs():
    frames = _scene(_uniform_positions(4))
    with pytest.raises(ValueError):
        track_template(frames, (*_ORIGIN, _BLOCK, _BLOCK), fps=0)
    with pytest.raises(ValueError):
        track_template(frames, (*_ORIGIN, _BLOCK, _BLOCK), fps=_FPS, search_scale=0.5)
    with pytest.raises(ValueError):
        track_template(frames, (10, 10, 0, 30), fps=_FPS)  # 宽为 0
    with pytest.raises(ValueError):
        track_template(frames, (_FRAME + 50, _FRAME + 50, 10, 10), fps=_FPS)  # 全在画面外
    with pytest.raises(ValueError):
        track_template(np.zeros((4, 10, 10, 5), np.uint8), (0, 0, 4, 4), fps=_FPS)
