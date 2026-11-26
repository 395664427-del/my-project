"""幕聚类单测（040 T023 / FR-008 / SC-009）。

两条不能退让的性质：

1. **幕必须是连续时间段**。2026-11-10 实测：直接对场景特征做 k-means 得到的是
   互相穿插的簇（第 1 幕 0–2709s、第 2 幕 42–2605s），那不是叙事结构。
2. **同输入同输出**。没有随机初始化参与分幕，换台机器结果必须逐点相同。
"""

from __future__ import annotations

import numpy as np
import pytest

from panoptes.film.acts import (
    ActsError,
    assign_acts,
    deterministic_kmeans,
    scene_features,
    segment_contiguous,
)


def scenes_of(spans: list[tuple[float, float]]) -> list[dict]:
    return [{"scene_id": f"s{i}", "t_start": a, "t_end": b, "merge_reasons": [{}]}
            for i, (a, b) in enumerate(spans)]


SPANS = [(0, 30), (30, 60), (60, 200), (200, 260), (260, 300),
         (300, 600), (600, 660), (660, 900), (900, 1000), (1000, 1200)]


def test_features_are_standardized():
    x = scene_features(scenes_of(SPANS))
    assert x.shape == (len(SPANS), 4)
    assert np.allclose(x.mean(axis=0), 0.0, atol=1e-9)


def test_segmentation_is_contiguous_and_complete():
    x = scene_features(scenes_of(SPANS))
    bounds = segment_contiguous(x, 3)
    assert bounds[0][0] == 0 and bounds[-1][1] == len(SPANS)
    for (_a, b), (c, _d) in zip(bounds, bounds[1:], strict=False):
        assert b == c, "分段必须首尾相接"


def test_min_length_is_respected():
    x = scene_features(scenes_of(SPANS))
    bounds = segment_contiguous(x, 4, min_len=2)
    assert all(b - a >= 2 for a, b in bounds)


def test_acts_are_contiguous_in_time_and_cover_everything():
    scenes = scenes_of(SPANS)
    acts, x = assign_acts(scenes, video_id="v1", act_range=(2, 4))
    assert acts, "至少分出一幕"
    covered = sum(len(a.scene_ids) for a in acts)
    assert covered == len(scenes), "每个场景必须归属到某一幕"
    for prev, nxt in zip(acts, acts[1:], strict=False):
        assert prev.t_end <= nxt.t_start, "幕之间不得穿插"
    assert acts[0].t_start == 0.0


def test_deterministic_across_runs():
    scenes = scenes_of(SPANS)
    first, _ = assign_acts(scenes, video_id="v1", act_range=(2, 4))
    second, _ = assign_acts(scenes, video_id="v1", act_range=(2, 4))
    assert [a.scene_ids for a in first] == [a.scene_ids for a in second]


def test_too_few_scenes_is_an_error():
    with pytest.raises(ActsError):
        assign_acts(scenes_of([(0, 10)]), video_id="v1", act_range=(2, 4))


def test_kmeans_is_deterministic_and_labels_every_point():
    x = np.random.default_rng(7).normal(size=(30, 4))
    a, _ = deterministic_kmeans(x, 3)
    b, _ = deterministic_kmeans(x, 3)
    assert np.array_equal(a, b)
    assert set(a.tolist()) <= {0, 1, 2}
    assert len(a) == 30
