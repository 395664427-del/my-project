from panoptes.agent.reasoning import locate
from panoptes.agent.reasoning.ports import SegmentHit


def test_long_candidate_window_contains_original_anchor() -> None:
    candidate = locate.Candidate(SegmentHit(
        segment_id="seg_long", t_start=90.0, t_end=100.0,
        attributes={"anchor_start_s": 95.0, "anchor_end_s": 96.0},
    ))
    window = locate.candidate_window(candidate, video_id="v1", duration_s=120.0)
    assert window["start_s"] <= 95.0
    assert window["end_s"] >= 96.0
    assert window["anchor_start_s"] == 95.0
    assert window["anchor_end_s"] == 96.0


def test_candidate_window_is_clipped_and_auditable() -> None:
    candidate = locate.Candidate(SegmentHit(
        segment_id="seg_edge", t_start=0.0, t_end=2.0, video_id="v1",
    ))
    window = locate.candidate_window(candidate, video_id="v1", duration_s=2.0)
    assert window["video_id"] == "v1"
    assert window["source"] == "index"
    assert window["dedup_key"]
    assert window["index_version"] == "none"
