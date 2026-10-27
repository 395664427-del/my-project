"""T036：候选打分权重、top-k 截断与固定窗回退。"""

from __future__ import annotations

import pytest

from panoptes.agent.reasoning import locate
from panoptes.agent.reasoning.ports import SegmentHit


def test_score_weights_sum_to_one() -> None:
    assert abs(sum(locate.WEIGHTS.values()) - 1.0) < 1e-9
    assert locate.score_candidate(semantic=1, event_hit=1, motion=1, prior=1) == \
        pytest.approx(1.0)
    assert locate.score_candidate(semantic=1) == pytest.approx(0.45)


def test_candidates_are_ranked_and_deduped() -> None:
    hits = [
        SegmentHit(segment_id="seg_a", t_start=0.0, t_end=10.0, change_score=0.1),
        SegmentHit(segment_id="seg_b", t_start=12.0, t_end=20.0, change_score=0.5),
        SegmentHit(segment_id="seg_c", t_start=12.5, t_end=21.0, change_score=0.9),
        SegmentHit(segment_id="seg_d", t_start=30.0, t_end=40.0, change_score=0.0),
    ]
    ranked = locate.rank_candidates(hits, top_k=2)
    assert len(ranked) == 2
    assert ranked[0].hit.segment_id == "seg_c"
    assert ranked[1].hit.segment_id == "seg_a"


def test_time_hint_only_adds_prior() -> None:
    hint = {"start_s": 30.0, "end_s": 40.0}
    assert locate.prior_for((32.0, 38.0), hint) > 0.0
    assert locate.prior_for((0.0, 5.0), hint) == 0.0
    assert locate.prior_for((0.0, 5.0), None) == 0.0


def test_windows_respect_duration_and_merge() -> None:
    candidates = locate.rank_candidates([
        SegmentHit(segment_id="seg_a", t_start=0.0, t_end=1.0),
    ], top_k=1)
    windows = locate.windows_for(candidates, video_id="v1", duration_s=2.0)
    assert windows == [{"start_s": 0.0, "end_s": 1.0, "mode": "fine"}]
    clipped = locate.windows_for(candidates, video_id="v1", duration_s=0.5)
    assert clipped[0]["end_s"] <= 0.5


def test_fixed_windows_fallback_is_honest() -> None:
    windows = locate.fixed_windows(60.0, top_k=3)
    assert len(windows) == 3
    assert windows[0]["start_s"] == 0.0
    assert windows[-1]["end_s"] == 60.0


class _MissingIndex:
    def index_status(self, *, video_id):
        return {"status": "missing", "version": "none"}


def test_locate_without_index_marks_degraded() -> None:
    result = locate.locate(_MissingIndex(), video_id="v1", duration_s=60.0,
                           question="第一次出现是几秒？")
    assert result.degraded == "index_missing"
    assert result.windows


class _Index:
    def __init__(self) -> None:
        self.segments_rows = [
            {"segment_id": "seg_a", "level": "segment", "time": {"start_s": 0.0, "end_s": 10.0},
             "change_score": 0.2, "attributes": {}},
            {"segment_id": "seg_b", "level": "segment", "time": {"start_s": 10.0, "end_s": 20.0},
             "change_score": 0.4, "attributes": {}},
        ]

    def index_status(self, *, video_id):
        return {"status": "ready", "version": "free_segment_v1", "segments": 2}

    def segments(self, *, video_id, start_s=0.0, end_s=None, level="", limit=200):
        return self.segments_rows

    def search(self, *, video_id, query, top_k=10, time_range=None):
        return [{"segment_id": "seg_a", "content_type": "frame", "score": 0.8,
                 "t_start": 0.0, "t_end": 10.0}]


def test_locate_uses_retrieval_semantic_score() -> None:
    result = locate.locate(_Index(), video_id="v1", duration_s=20.0,
                           question="白色面包车")
    assert result.degraded == ""
    assert result.candidates[0].hit.segment_id == "seg_a"
    assert result.candidates[0].semantic == 0.8
