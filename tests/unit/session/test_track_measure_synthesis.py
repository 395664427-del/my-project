"""043 T067 track/measure evidence enters synthesis, not interpreted-text filtering."""
from __future__ import annotations

from panoptes.agent.loop import service
from panoptes.agent.loop.state import InvestigationState


def _obs(observation_id: str, kind: str, fields: dict, *, degraded: bool = False) -> dict:
    return {
        "observation_id": observation_id,
        "kind": kind,
        "span": {"t_start": 1.0, "t_end": 2.0},
        "frames": {"count": 2},
        "payload": {"fields": {"interpreted": False, **fields}},
        "degraded": {"reason_code": "failed"} if degraded else None,
    }


def _state(observations: list[dict]) -> InvestigationState:
    return InvestigationState.new(
        question="目标对如何变化？", lang="zh", video_id="v1", duration_s=3.0,
    ).evolve(observations=observations)


def test_track_and_measurement_are_not_filtered_by_interpreted_false() -> None:
    state = _state([
        _obs("obs_det", "detection", {"detection_count": 3, "unique_track_count": 2}),
        _obs("obs_trk", "tracking", {"tracks": [{"track_id": "trk_1"}], "track_breaks": []}),
        _obs("obs_mea", "measurement", {"gap_px": 1.5, "track_pair": ["trk_1", "trk_2"]}),
        _obs("obs_pixel", "visual", {"summary_zh": "只看到像素"}),
    ])
    assert [item["observation_id"] for item in service._interpreted(state)] == [
        "obs_det", "obs_trk", "obs_mea",
    ]
    digest = service._digest(state)
    assert "obs_pixel" not in digest
    assert "1.0-2.0s" in digest


def test_finish_includes_structured_measurement_instead_of_pixel_only_placeholder() -> None:
    state = _state([
        _obs("obs_mea", "measurement", {
            "gap_px": 1.5,
            "track_pair": ["trk_1", "trk_2"],
            "validity": "valid",
        }),
    ])
    answer = service._finish(state, lang="zh", plan={"planner": "heuristic"})
    assert answer["claims"]
    claim = answer["claims"][0]
    assert claim["kind"] == "measurement"
    assert "结构化测量证据" in claim["statement_zh"]
    assert "未做语义解读" not in claim["statement_zh"]
    assert claim["status"] == "unreviewed"


def test_pixel_without_interpretation_still_cannot_become_semantic_claim() -> None:
    state = _state([_obs("obs_pixel", "visual", {"summary_zh": "只有像素"})])
    assert service._interpreted(state) == []
    answer = service._finish(state, lang="zh", plan={"planner": "heuristic"})
    assert answer["claims"][0]["kind"] == "unobserved_candidate"
    assert "未做语义解读" in answer["claims"][0]["statement_zh"]


def test_degraded_structured_observation_is_not_promoted() -> None:
    state = _state([_obs("obs_bad", "measurement", {"gap_px": 0.0}, degraded=True)])
    assert service._interpreted(state) == []
    answer = service._finish(state, lang="zh", plan={"planner": "heuristic"})
    assert all("结构化测量证据" not in item["statement_zh"] for item in answer["claims"])
