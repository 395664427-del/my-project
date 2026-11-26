"""镜头切分的**判定逻辑**单测（040 T016 的逻辑部分；视频夹具在 T005）。

这一组不碰 ffmpeg：把"全片逐帧场景分"当成输入数组，验证阈值怎么定、
切点怎么挑、闪白怎么并、渐变怎么认。理由很直接——固定阈值在真实片源上
已被证伪（小城之春 92 分钟只切 75 刀，最长 23 分钟），所以真正的风险
不在 ffmpeg 调用，而在**判定规则**；规则错了，换多少台机器都还是错的。

参数**故意不用场景包默认值**：测试要能独立于"包里的数"验证规则本身。
"""

from __future__ import annotations

import pytest

from panoptes.film.shot_split import ShotSplitError, adaptive_threshold, cut_points

FLOOR, CEILING = 0.06, 0.45
GRADUAL_FRAMES, GRADUAL_RATIO, MIN_GAP = 3, 0.6, 0.4


def scores_from(values: list[float], fps: float = 25.0) -> list[tuple[float, float]]:
    return [(i / fps, float(v)) for i, v in enumerate(values)]


def cuts(values: list[float], threshold: float, min_gap_s: float = MIN_GAP):
    return cut_points(
        scores_from(values), threshold,
        min_gap_s=min_gap_s,
        gradual_min_frames=GRADUAL_FRAMES,
        gradual_floor_ratio=GRADUAL_RATIO,
    )


def guess(values: list[float], k: float = 3.0) -> float:
    return adaptive_threshold(scores_from(values), k, floor=FLOOR, ceiling=CEILING)


def test_threshold_follows_the_median_not_a_constant():
    """同一套 k，安静的片和热闹的片应当得到不同阈值。"""
    quiet = [0.01] * 100 + [0.05] * 100
    loud = [0.20] * 100 + [0.30] * 100
    assert guess(quiet) < guess(loud)


def test_threshold_is_clamped_both_ways():
    assert guess([0.0] * 50) == FLOOR
    assert guess([0.9] * 50) == CEILING


def test_single_spike_is_a_hard_cut():
    result = cuts([0.01] * 20 + [0.40] + [0.01] * 20, 0.10)
    assert len(result) == 1
    assert result[0][2] == "hard"


def test_plateau_below_threshold_is_not_a_cut():
    """一段持续略高的分数（轻微动作/慢摇）不该被切成两半。"""
    assert cuts([0.01] * 20 + [0.05] * 20 + [0.01] * 20, 0.10) == []


def test_flash_produces_one_cut_not_many():
    """闪白会连出几帧高分；最小间隔内只留峰值那一刀。"""
    result = cuts([0.01] * 20 + [0.40, 0.55, 0.48] + [0.01] * 20, 0.10)
    assert len(result) == 1
    assert result[0][1] == pytest.approx(0.55)


def test_two_peaks_far_apart_both_survive():
    result = cuts([0.01] * 20 + [0.40] + [0.01] * 40 + [0.35] + [0.01] * 20, 0.10)
    assert len(result) == 2


def test_gradual_transition_is_recognised_separately():
    """连续多帧中高分、无单帧越阈 = 渐变（淡入淡出/叠化），标 gradual。"""
    ramp = [0.06, 0.08, 0.09, 0.08, 0.06]
    result = cuts([0.01] * 20 + ramp + [0.01] * 20, 0.12)
    assert len(result) == 1
    assert result[0][2] == "gradual"


def test_no_false_gradual_on_short_blip():
    """只有两帧站上低位阈值不算渐变（避免把噪点当转场）。"""
    assert cuts([0.01] * 20 + [0.06, 0.06] + [0.01] * 20, 0.12) == []


def test_peak_must_be_the_maximum_of_its_run():
    """一段持续高分只出一刀，且落在峰值帧上。"""
    result = cuts([0.01] * 10 + [0.30, 0.31, 0.32, 0.31, 0.30] + [0.01] * 10, 0.20)
    assert len(result) == 1
    assert result[0][1] == pytest.approx(0.32)


def test_empty_input_yields_no_cuts_and_threshold_error():
    assert cuts([], 0.10) == []
    with pytest.raises(ShotSplitError):
        adaptive_threshold([], 3.0, floor=FLOOR, ceiling=CEILING)
