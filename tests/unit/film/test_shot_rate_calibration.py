"""040 镜头切分：目标密度校准（2026-11-10，修"绝对阈值不跨片源"）。

背景：`shot_score_floor=0.06` 是为《小城之春》低对比设的；《刘三姐》上中位数×k
（0.0085）仍低于地板，阈值完全由地板决定，切出 2587 个镜头、49% 压在下限。
本批新增"按目标镜头密度取分位点"的校准（`FILM.shot_target_s_per_shot=6.0`），
规则是 **max(中位数×k, 第 K 高峰分数) 再夹到 [floor, ceiling]**——
只会**减少**切割，不会把安静的片子切碎。

这里用合成分数分布验证：
1. 校准能把切点数拉到目标附近；
2. `threshold_source` 三态（median_k / rate_calibrated / clamped）都能出现；
3. `shots_at_min_gap` 计算正确；
4. floor/ceiling 夹逼生效。
"""

from __future__ import annotations

import pytest

from panoptes.film.shot_split import (
    ShotSplitError,
    calibrated_threshold,
    cut_points,
    min_gap_stats,
)
from panoptes.film.probe import Shot

DURATION = 600.0        # 10 分钟合成片
FPS = 25
TARGET = 6.0            # 目标 6s/镜头 → 100 个镜头


def _scores(peaks: list[float], *, base: float = 0.001) -> list[tuple[float, float]]:
    """每秒 25 帧的低噪底 + 指定峰（峰之间至少 1s，保证是局部极大）。"""
    frames = int(DURATION * FPS)
    values = [base] * frames
    for index, height in enumerate(peaks):
        position = int((index + 1) * FPS * 2)  # 每 2s 一个峰
        if position < frames:
            values[position] = height
    return [(i / FPS, value) for i, value in enumerate(values)]


def _cut_count(scores, threshold: float, min_gap_s: float = 0.4) -> int:
    return len(cut_points(
        scores, threshold, min_gap_s=min_gap_s, gradual_min_frames=3,
        gradual_floor_ratio=0.6))


# ---------------------------------------------------------------------------
# 1. 校准能把切点数拉近目标
# ---------------------------------------------------------------------------
def test_rate_calibration_lands_near_target():
    # 300 个峰，从高到低；目标 100 个镜头 → 阈值应取第 100 高的峰
    peaks = [0.9 - 0.0025 * i for i in range(300)]
    scores = _scores(peaks)

    threshold, source, detail = calibrated_threshold(
        scores, 3.0, target_s_per_shot=TARGET, duration_s=DURATION,
        floor=0.01, ceiling=0.95)

    assert source == "rate_calibrated"
    assert detail["target_shots"] == 100
    cuts = _cut_count(scores, threshold)
    assert 80 <= cuts <= 120, f"切点 {cuts} 应接近目标 100"
    assert abs(cuts - 100) <= 20


def test_larger_target_yields_fewer_cuts():
    peaks = [0.9 - 0.002 * i for i in range(280)]
    scores = _scores(peaks)
    sparse, source_sparse, _ = calibrated_threshold(
        scores, 3.0, target_s_per_shot=12.0, duration_s=DURATION,
        floor=0.01, ceiling=0.95)
    dense, source_dense, _ = calibrated_threshold(
        scores, 3.0, target_s_per_shot=4.0, duration_s=DURATION,
        floor=0.01, ceiling=0.95)

    assert source_sparse == source_dense == "rate_calibrated"
    assert sparse > dense, "目标密度越小（镜头越长），阈值应越高"
    assert _cut_count(scores, sparse) < _cut_count(scores, dense)


# ---------------------------------------------------------------------------
# 2. 三态来源
# ---------------------------------------------------------------------------
def test_source_median_k_when_median_dominates():
    # 中位数很高（0.04×3=0.12），而峰分数都低于它 → median_k 决定性
    frames = int(DURATION * FPS)
    flat = [(i / FPS, 0.04 if i % 50 else 0.05) for i in range(frames)]
    threshold, source, detail = calibrated_threshold(
        flat, 3.0, target_s_per_shot=TARGET, duration_s=DURATION,
        floor=0.01, ceiling=0.95)

    assert source == "median_k"
    assert threshold == pytest.approx(detail["median_threshold"])
    assert threshold > detail["rate_threshold"]


def test_source_clamped_at_floor_and_ceiling():
    quiet = _scores([0.002] * 200, base=0.0005)   # 峰也很低
    threshold, source, detail = calibrated_threshold(
        quiet, 3.0, target_s_per_shot=TARGET, duration_s=DURATION,
        floor=0.06, ceiling=0.45)
    assert (source, detail["clamped_at"]) == ("clamped", "floor")
    assert threshold == 0.06 == pytest.approx(threshold)

    loud = _scores([0.99] * 200, base=0.5)
    threshold2, source2, detail2 = calibrated_threshold(
        loud, 3.0, target_s_per_shot=TARGET, duration_s=DURATION,
        floor=0.06, ceiling=0.45)
    assert (source2, detail2["clamped_at"]) == ("clamped", "ceiling")
    assert threshold2 == 0.45


def test_empty_scores_fail_loudly():
    with pytest.raises(ShotSplitError):
        calibrated_threshold([], 3.0, target_s_per_shot=TARGET,
                             duration_s=DURATION, floor=0.06, ceiling=0.45)


# ---------------------------------------------------------------------------
# 3. 过切指标
# ---------------------------------------------------------------------------
def test_shots_at_min_gap_metric():
    shots = [
        Shot(index=0, t_start=0.0, t_end=0.4),
        Shot(index=1, t_start=0.4, t_end=0.8),
        Shot(index=2, t_start=0.8, t_end=2.8),
    ]
    stats = min_gap_stats(shots, 0.4)

    assert stats["shots_total"] == 3
    assert stats["shots_at_min_gap"] == 2
    assert stats["shots_at_min_gap_ratio"] == 0.6667
    assert stats["mean_shot_s"] == 0.93  # (0.4+0.4+2.0)/3 = 0.933 → 0.93


def test_min_gap_metric_is_zero_on_long_shots():
    shots = [Shot(index=0, t_start=0.0, t_end=10.0),
             Shot(index=1, t_start=10.0, t_end=25.0)]
    stats = min_gap_stats(shots, 0.4)
    assert stats["shots_at_min_gap"] == 0
    assert stats["shots_at_min_gap_ratio"] == 0.0
