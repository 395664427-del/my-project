from panoptes.agent.reasoning.coverage_v2 import build_coverage_v2


def test_effective_fps_and_max_gap_come_from_actual_frames() -> None:
    report = build_coverage_v2(
        video_id="v1", duration_s=10.0,
        frame_times=[1.0, 3.0, 5.0], index_ranges=[], index_version="v1",
    )
    fine = next(row for row in report["ranges"] if row["mode"] == "fine")
    assert fine["unique_frame_count"] == 3
    assert fine["effective_fps"] == 0.5
    assert fine["max_gap_s"] == 2.0
    assert report["negation_eligible"] is False
    assert report["gaps"]


def test_index_only_does_not_enable_negation() -> None:
    report = build_coverage_v2(
        video_id="v1", duration_s=10.0, frame_times=[],
        index_ranges=[{"start_s": 0.0, "end_s": 10.0}], index_version="v1",
    )
    assert report["ranges"][0]["mode"] == "index_only"
    assert report["negation_eligible"] is False
    assert report["negation_reason"] == "insufficient_fine_coverage"
