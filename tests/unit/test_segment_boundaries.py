"""T035：免费信号分段——突变、渐变、静止、抖动、最短/最长段。"""

from __future__ import annotations

import pytest

from panoptes.retrieval import segments


def test_static_video_is_one_segment() -> None:
    found = segments.segment_scores([0.0] * 120, fps=2.0, duration_s=60.0)
    assert len(found) == 1
    assert (found[0].t_start, found[0].t_end) == (0.0, 60.0)


def test_abrupt_change_creates_boundary() -> None:
    scores = [0.01] * 40 + [0.9] + [0.01] * 40
    found = segments.segment_scores(scores, fps=2.0, duration_s=40.5)
    assert len(found) >= 2
    assert any(abs(segment.t_start - 20.0) < 1.5 for segment in found[1:])


def test_gradual_change_below_threshold_does_not_split() -> None:
    scores = [0.01 * (index % 5) for index in range(100)]
    found = segments.segment_scores(scores, fps=2.0, duration_s=50.0)
    assert len(found) == 1


def test_jitter_does_not_explode_segment_count() -> None:
    scores = [0.04 if index % 2 else 0.02 for index in range(200)]
    found = segments.segment_scores(scores, fps=2.0, duration_s=100.0)
    assert len(found) <= 3


def test_min_gap_keeps_larger_peak() -> None:
    scores = [0.0] * 20
    scores[10] = 0.7
    scores[11] = 0.2
    scores[12] = 0.0
    found = segments.detect_boundaries(scores, fps=2.0, min_s=2.0)
    assert found == [10]


def test_long_segment_is_split_under_max_length() -> None:
    found = segments.segment_scores([0.0] * 600, fps=2.0, duration_s=300.0, max_s=120.0)
    assert all(segment.t_end - segment.t_start <= 120.0 + 1e-6 for segment in found)
    assert len(found) == 3


def test_segments_cover_the_whole_video_without_gaps() -> None:
    scores = [0.0] * 30 + [0.5] + [0.0] * 30 + [0.4] + [0.0] * 30
    found = segments.segment_scores(scores, fps=2.0, duration_s=45.5)
    assert found[0].t_start == 0.0
    assert found[-1].t_end == pytest.approx(45.5)
    for left, right in zip(found, found[1:], strict=False):
        assert left.t_end == pytest.approx(right.t_start)


def test_segment_ids_are_contract_safe() -> None:
    import re

    found = segments.segment_scores([0.0] * 20, fps=2.0, duration_s=10.0)
    segment_id = found[0].as_dict(index=0, video_id="v_test0001")["segment_id"]
    assert re.match(r"^seg_[A-Za-z0-9]+$", segment_id)


def test_segment_ids_are_scoped_per_video() -> None:
    """同一库里两段视频的段 id 必须不同（temporal_segments.segment_id 是全局主键）。"""
    import re

    left = segments.segment_scores([0.0] * 20, fps=2.0, duration_s=10.0)[0]
    a = left.as_dict(index=0, video_id="v_c4d1eb8301dec7ae")["segment_id"]
    b = left.as_dict(index=0, video_id="v_e1e5e5eb40c13eca")["segment_id"]
    assert a != b
    for value in (a, b):
        assert re.match(r"^seg_[A-Za-z0-9]+$", value)
    # 没有视频 id 时也不能凭空撞上真实视频（令牌为 unknown）
    assert left.as_dict(index=0)["segment_id"].startswith("seg_unknown")
