"""场景合并单测（040 T017 / FR-007 / FR-031）。

不碰 ffmpeg、不碰图片：直接喂"每镜头的直方图签名"，验证合并判据怎么定、
边界怎么断、依据有没有记下来。这样改判据不必重解 92 分钟。

**这一组的核心教训**：绝对阈值跨片源不成立。实测小城之春相邻镜头交叠
中位 0.729 / 最大 0.899，绝对阈值 0.92 会让 229 个镜头一个都不合并，
所以判据改成"由本片分布定分位点 + 夹逼区间"。
"""

from __future__ import annotations

import pytest

from panoptes.film.probe import Shot
from panoptes.film.scene_index import (
    SceneIndexError,
    adaptive_cutoff,
    histogram_overlap,
    merge_shots_into_scenes,
)

PARAMS = dict(
    similarity_quantile=0.75,
    similarity_floor=0.5,
    similarity_ceiling=0.99,
    max_scene_s=1000.0,
    gap_break_s=8.0,
)


def shots_of(spans: list[tuple[float, float]]) -> list[Shot]:
    return [Shot(index=i, t_start=a, t_end=b) for i, (a, b) in enumerate(spans)]


def sig(value: float, bins: int = 8) -> list[float]:
    """构造一个"把质量全放在某个箱"的签名，方便精确控制交叠度。"""
    out = [0.0] * bins
    out[int(value) % bins] = 1.0
    return out


def test_histogram_overlap_is_one_for_identical():
    assert histogram_overlap(sig(1), sig(1)) == pytest.approx(1.0)


def test_histogram_overlap_is_zero_for_disjoint():
    assert histogram_overlap(sig(1), sig(2)) == pytest.approx(0.0)


def test_empty_signature_is_an_error():
    with pytest.raises(SceneIndexError):
        histogram_overlap([], sig(1))


def test_adaptive_cutoff_respects_bounds():
    assert adaptive_cutoff([0.1] * 10, quantile=0.75, floor=0.5, ceiling=0.99) == 0.5
    assert adaptive_cutoff([0.999] * 10, quantile=0.75, floor=0.5, ceiling=0.99) == 0.99
    assert adaptive_cutoff([], quantile=0.75, floor=0.5, ceiling=0.99) == 0.99


def test_identical_neighbours_merge_into_one_scene():
    spans = [(0.0, 5.0), (5.0, 10.0), (10.0, 15.0)]
    signatures = {0: sig(1), 1: sig(1), 2: sig(1)}
    scenes = merge_shots_into_scenes(
        shots_of(spans), signatures, video_id="v1", **PARAMS)
    assert len(scenes) == 1
    assert scenes[0].shot_indexes == [0, 1, 2]
    assert scenes[0].t_start == 0.0 and scenes[0].t_end == 15.0


def test_all_different_keeps_every_shot_as_its_own_scene():
    spans = [(0.0, 5.0), (5.0, 10.0), (10.0, 15.0)]
    signatures = {0: sig(1), 1: sig(2), 2: sig(3)}
    scenes = merge_shots_into_scenes(
        shots_of(spans), signatures, video_id="v1",
        **{**PARAMS, "similarity_floor": 0.99, "similarity_ceiling": 0.99})
    assert len(scenes) == 3


def test_scene_length_cap_breaks():
    spans = [(0.0, 60.0), (60.0, 120.0), (120.0, 180.0)]
    signatures = {0: sig(1), 1: sig(1), 2: sig(1)}
    scenes = merge_shots_into_scenes(
        shots_of(spans), signatures, video_id="v1",
        **{**PARAMS, "max_scene_s": 100.0})
    assert len(scenes) >= 2
    assert all(s.t_end - s.t_start <= 120.0 for s in scenes)


def test_every_scene_records_its_merge_reason():
    """FR-007：边界必须可解释，不能只给一个时间戳。"""
    spans = [(0.0, 5.0), (5.0, 10.0)]
    signatures = {0: sig(1), 1: sig(2)}
    scenes = merge_shots_into_scenes(
        shots_of(spans), signatures, video_id="v1",
        **{**PARAMS, "similarity_floor": 0.99, "similarity_ceiling": 0.99})
    for scene in scenes:
        assert scene.merge_reasons, f"{scene.scene_id} 没有 merge_reasons"
        assert any("reason" in reason for reason in scene.merge_reasons)


def test_scenes_are_contiguous_and_cover_the_whole_film():
    """镜头归属率 100% 的前提：场景首尾相接、不留缝。"""
    spans = [(0.0, 4.0), (4.0, 9.0), (9.0, 20.0), (20.0, 32.0)]
    signatures = {0: sig(1), 1: sig(2), 2: sig(3), 3: sig(4)}
    scenes = merge_shots_into_scenes(
        shots_of(spans), signatures, video_id="v1",
        **{**PARAMS, "similarity_floor": 0.99, "similarity_ceiling": 0.99})
    for prev, nxt in zip(scenes, scenes[1:], strict=False):
        assert prev.t_end == pytest.approx(nxt.t_start)
    assert scenes[0].t_start == 0.0
    assert scenes[-1].t_end == pytest.approx(32.0)


def test_missing_keyframe_breaks_rather_than_merging_blindly():
    """缺关键帧不能当成"看起来一样"——宁可断，并在依据里体现 0 分。"""
    spans = [(0.0, 5.0), (5.0, 10.0)]
    scenes = merge_shots_into_scenes(
        shots_of(spans), {}, video_id="v1",
        **{**PARAMS, "similarity_floor": 0.5, "similarity_ceiling": 0.99})
    assert len(scenes) == 2
    assert scenes[1].merge_reasons[0]["similarity"] == 0.0


def test_default_pack_params_would_actually_merge_on_measured_overlaps():
    """把实测的相邻交叠分布喂进来，默认参数必须真的合并出场景（不是 0 个）。"""
    measured = [0.502, 0.54, 0.59, 0.60, 0.62, 0.67, 0.70, 0.729, 0.80, 0.899]
    cutoff = adaptive_cutoff(measured, quantile=0.75, floor=0.60, ceiling=0.95)
    assert 0.60 <= cutoff <= 0.95
    assert sum(1 for v in measured if v >= cutoff) >= 2
