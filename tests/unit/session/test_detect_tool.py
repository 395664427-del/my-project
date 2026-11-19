"""043 T073/T075: detection counts, closed-set targets and bound measurements."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest
from jsonschema import Draft202012Validator

from panoptes.agent import agent_runtime
from panoptes.agent.tools import detect as detect_tool
from panoptes.agent.tools.track import create_tracker, resolve_track_pair
from panoptes.smallmodel.types import Detection


def _frames(count: int = 3) -> list[np.ndarray]:
    return [np.zeros((32, 48), dtype=np.uint8) for _ in range(count)]


def _det(label: str = "car", bbox=(4.0, 4.0, 12.0, 12.0)) -> dict:
    return {"label": label, "confidence": 0.9, "bbox": bbox}


def _three_frame_result(target: str | None = None):
    return detect_tool.detect_window(
        _frames(),
        detections=[[_det("car"), _det("person", (24.0, 4.0, 8.0, 16.0))]
                    for _ in range(3)],
        tracker=create_tracker(gmc=False),
        finish=False,
        fps=10.0,
        target=target,
    )


def test_repeated_detections_are_not_tracklets_or_unique_entities() -> None:
    result = detect_tool.detect_window(
        _frames(),
        detections=[[_det()] for _ in range(3)],
        tracker=create_tracker(gmc=False),
        finish=False,
        fps=10.0,
    )

    assert result["available"] is True
    assert result["detection_count"] == 3
    assert result["unique_track_count"] == 1
    assert result["candidate_entity_count"] == 1
    assert result["entity_count"] is None
    assert result["unique_entity_count"] is None
    assert result["counts"] == {"car": 3}
    assert result["types"]["car"] == {
        "detection_count": 3,
        "unique_track_count": 1,
        "candidate_entity_count": 1,
        "unique_entity_count": None,
    }
    assert result["count_semantics"]["detections_are_not_entities"] is True
    assert all(row["track_id"] == result["tracks"][0]["track_id"]
               for row in result["detections"])


def test_target_only_filters_a_closed_class_and_never_resolves_open_reference() -> None:
    filtered = _three_frame_result("person")
    assert filtered["detection_count"] == 3
    assert filtered["types"]["person"]["unique_track_count"] == 1
    assert "car" not in filtered["types"]
    assert filtered["target"]["status"] == "closed_class_filter"
    assert filtered["target"]["open_referring_resolved"] is False

    bag_result = detect_tool.detect_window(
        _frames(),
        detections=[[_det("backpack"), _det("person", (24.0, 4.0, 8.0, 16.0))] for _ in range(3)],
        tracker=create_tracker(gmc=False),
        finish=False,
        fps=10.0,
        target="backpack",
    )
    assert bag_result["available"] is True
    assert bag_result["target"]["status"] == "closed_class_filter"
    assert bag_result["detection_count"] == 3
    assert "backpack" in bag_result["closed_set_classes"]

    unresolved = _three_frame_result("the person on the left")
    assert unresolved["target"]["status"] == "unresolved"
    assert unresolved["target"]["open_referring_resolved"] is False
    assert unresolved["capability_gap"]["code"] == "referring_expression_unavailable"
    assert unresolved["detection_count"] is None
    assert unresolved["unique_track_count"] is None
    assert unresolved["candidate_entity_count"] is None
    assert unresolved["unfiltered_detection_count"] == 6
    assert unresolved["candidate_labels"] == ["car", "person"]


def test_unconfigured_detector_is_unavailable_not_a_zero_count() -> None:
    result = detect_tool.detect_window(_frames(), target="car")
    assert result["available"] is False
    assert result["error"] == "detector_unavailable"
    assert result["reason_code"] == "detector_unavailable"
    assert result["detection_count"] is None
    assert result["unique_track_count"] is None
    assert result["candidate_entity_count"] is None


def test_measurement_pair_must_name_two_real_distinct_tracks() -> None:
    result = _three_frame_result()
    tracks = result["tracks"]

    assert resolve_track_pair(tracks)["reason_code"] == "target_pair_required"
    first = tracks[0]["track_id"]
    assert resolve_track_pair(tracks, track_pair=[first, first])[
        "reason_code"] == "target_pair_not_distinct"
    assert resolve_track_pair(tracks, track_pair=[first, 999])[
        "reason_code"] == "target_pair_not_found"
    resolved = resolve_track_pair(tracks, track_pair=[tracks[0]["track_id"], tracks[1]["track_id"]])
    assert resolved["valid"] is True
    assert [target["role"] for target in resolved["targets"]] == ["subject", "object"]
    assert all(target["tracklet_id"] for target in resolved["targets"])
    assert all(target["entity_id"].startswith("ent_candidate_")
               for target in resolved["targets"])


def test_measure_observation_is_typed_and_enters_session_outcome() -> None:
    scope = object.__new__(agent_runtime._Scope)
    scope.cost_entries = []
    payload = {
        "gap_px": 4.0,
        "validity": "valid",
        "track_pair": [1, 2],
        "session_observations": [{
            "evidence": {"kind": "observation", "id": "obs_measure_pair"},
            "observation_type": "tool_output",
            "source_id": "v_demo",
            "content_hash": "sha256:" + "a" * 64,
            "validity": "valid",
            "semantic_status": "not_applicable",
            "typed_payload": {
                "output_kind": "measurement",
                "measurement_id": "mea_measure_pair",
                "targets": [
                    {"entity_id": "ent_candidate_1", "tracklet_id": "1", "role": "subject"},
                    {"entity_id": "ent_candidate_2", "tracklet_id": "2", "role": "object"},
                ],
                "gap_px": 4.0,
            },
            "artifact_refs": [],
        }],
    }

    outcome, code = agent_runtime._session_outcome(
        scope, "measure_gap_window", payload, cpu_started=0.0, wall_started=0.0,
    )
    assert code == ""
    assert len(outcome.observations) == 1
    observation = outcome.observations[0]
    assert observation["observation_type"] == "tool_output"
    assert observation["typed_payload"]["output_kind"] == "measurement"
    assert observation["typed_payload"]["targets"][0]["tracklet_id"] == "1"
    assert "session_observations" not in outcome.result


def test_runtime_detect_then_measure_uses_the_same_pair_and_typed_session_evidence(
    tmp_path, monkeypatch,
) -> None:
    pytest.importorskip("openjiuwen.core.foundation.tool.tool")
    from panoptes.agent import scene_guard
    from panoptes.smallmodel import detector as detector_module

    class FakeDetector:
        available = True

        def __init__(self, *_args, **_kwargs):
            pass

        def detect(self, _frame, *, t_s, frame_index):
            return [
                Detection(t_s, frame_index, "car", 0.95, (0.0, 0.0, 10.0, 10.0)),
                Detection(t_s, frame_index, "person", 0.94, (20.0, 0.0, 10.0, 10.0)),
            ]

    class FakeCapture:
        def __init__(self, _path):
            frame = np.full((40, 60, 3), 230, dtype=np.uint8)
            frame[0:10, 0:10] = 20
            frame[0:10, 20:30] = 20
            self.frame = frame

        def isOpened(self):
            return True

        def set(self, *_args):
            return True

        def read(self):
            return True, self.frame.copy()

        def release(self):
            pass

    media = tmp_path / "fake.mp4"
    media.write_bytes(b"fake")
    monkeypatch.setattr(cv2, "VideoCapture", FakeCapture)
    monkeypatch.setattr(detector_module, "resolve_model_path", lambda _path: media)
    monkeypatch.setattr(detector_module, "YoloXDetector", FakeDetector)
    monkeypatch.setattr(
        agent_runtime.repo, "get_video",
        lambda *_args, **_kwargs: {"id": "v_pair", "rel_path": media.name, "duration_s": 2.0},
    )
    monkeypatch.setattr(scene_guard, "cached", lambda *_args, **_kwargs: None)
    settings = SimpleNamespace(var_dir=str(tmp_path), agent_timeout_s=40)
    scope = agent_runtime._Scope(
        db=object(), settings=settings, tenant_id="tenant", user_id="user", lang="zh",
        context={"video_id": "v_pair", "video_ids": ["v_pair"]}, conversation_id="conv",
    )
    tools = agent_runtime._make_tools(scope, "run_pair", resolved=None)

    detected = json.loads(asyncio.run(tools["detect_window"].invoke({
        "start_s": 0.0, "end_s": 2.0,
    })))
    assert detected["detection_count"] == 12
    assert detected["unique_track_count"] == 2
    assert detected["candidate_entity_count"] == 2
    assert detected["entity_count"] is None
    det_outcome, det_code = agent_runtime._session_outcome(
        scope, "detect_window", detected, cpu_started=0.0, wall_started=0.0,
    )
    assert det_code == ""
    assert det_outcome.coverage_delta, "detect_window must emit typed coverage_delta"
    assert det_outcome.observations[0]["typed_payload"]["timestamps"][0]["source_frame"] is not None
    assert det_outcome.cost_entries[0]["usage"]["unknown_dimensions"] == []
    assert det_outcome.cost_entries[0]["usage"]["decoded_frames"] == detected["frames"]
    pair = [track["track_id"] for track in detected["tracks"]]

    wrong = json.loads(asyncio.run(tools["measure_gap_window"].invoke({
        "start_s": 0.0, "end_s": 2.0, "track_pair": [pair[0], 999],
    })))
    assert wrong["error"] == "no_pairs"
    assert wrong["reason_code"] == "target_pair_not_found"
    assert "gap_px" not in wrong

    measured = json.loads(asyncio.run(tools["measure_gap_window"].invoke({
        "start_s": 0.0, "end_s": 2.0, "track_pair": pair,
    })))
    assert measured["gap_px"] == 10.0
    assert measured["track_pair"] == pair
    assert measured["measurement"]["targets"] == measured["targets"]
    assert measured["working_set"]["coverage_cube"]["records"]
    outcome, code = agent_runtime._session_outcome(
        scope, "measure_gap_window", measured, cpu_started=0.0, wall_started=0.0,
    )
    assert code == ""
    assert outcome.observations[0]["observation_type"] == "tool_output"
    typed = outcome.observations[0]["typed_payload"]
    assert typed["output_kind"] == "measurement"
    assert typed["measurement"]["quantity"] == "gap"
    assert [target["tracklet_id"] for target in typed["targets"]] == [str(pair[0]), str(pair[1])]
    trace_schema = json.loads((
        Path(__file__).resolve().parents[3]
        / "specs/041-run-trace-single-source/contracts/trace-event.schema.json"
    ).read_text(encoding="utf-8"))
    observation_schema = {
        "$ref": "#/$defs/ObservationFact",
        "$defs": trace_schema["$defs"],
    }
    assert not list(Draft202012Validator(observation_schema).iter_errors(
        outcome.observations[0],
    ))


def test_analyze_track_pairs_filters_ego_hood_and_extracts_converging_contact_roi() -> None:
    tracks = [
        {
            "track_id": 6,
            "class_name": "car",
            "boxes": [
                {"t": 9.0, "frame_index": 0, "x1": 20, "y1": 570, "x2": 1240, "y2": 715},
                {"t": 10.5, "frame_index": 1, "x1": 24, "y1": 572, "x2": 1245, "y2": 716},
                {"t": 12.0, "frame_index": 2, "x1": 22, "y1": 570, "x2": 1242, "y2": 718},
            ],
        },
        {
            "track_id": 1,
            "class_name": "car",
            "boxes": [
                {"t": 9.0, "frame_index": 0, "x1": 20, "y1": 380, "x2": 180, "y2": 520},
                {"t": 10.5, "frame_index": 1, "x1": 160, "y1": 370, "x2": 360, "y2": 620},
                {"t": 12.0, "frame_index": 2, "x1": 162, "y1": 370, "x2": 365, "y2": 620},
            ],
        },
        {
            "track_id": 2,
            "class_name": "car",
            "boxes": [
                {"t": 9.0, "frame_index": 0, "x1": 680, "y1": 350, "x2": 1150, "y2": 570},
                {"t": 10.5, "frame_index": 1, "x1": 340, "y1": 360, "x2": 790, "y2": 595},
                {"t": 12.0, "frame_index": 2, "x1": 338, "y1": 360, "x2": 788, "y2": 595},
            ],
        },
    ]
    res = detect_tool.analyze_track_pairs(tracks, frame_size=(1280, 720), span=(9.0, 15.0))
    assert res["ego_hood_track_ids"] == [6]
    assert len(res["pair_events"]) == 1
    ev = res["pair_events"][0]
    assert ev["track_pair"] == [1, 2]
    assert ev["post_touch_stationary"] is True
    assert ev["recommended_window"][0] <= 10.5 < ev["recommended_window"][1]
    x1, y1, x2, y2 = ev["contact_roi_xyxy"]
    assert 0 <= x1 < x2 <= 1280 and 0 <= y1 < y2 <= 720
    assert x2 <= 900 and (x2 - x1) <= 460
    assert "pixel_xyxy" in res["pair_summary_zh"]

    parallel_only = detect_tool.analyze_track_pairs([
        {
            "track_id": 10,
            "class_name": "car",
            "boxes": [
                {"t": 1.0, "frame_index": 0, "x1": 100, "y1": 300, "x2": 220, "y2": 420},
                {"t": 2.0, "frame_index": 1, "x1": 110, "y1": 300, "x2": 230, "y2": 420},
            ],
        },
        {
            "track_id": 11,
            "class_name": "car",
            "boxes": [
                {"t": 1.0, "frame_index": 0, "x1": 600, "y1": 300, "x2": 720, "y2": 420},
                {"t": 2.0, "frame_index": 1, "x1": 610, "y1": 300, "x2": 730, "y2": 420},
            ],
        },
    ], frame_size=(1280, 720), span=(1.0, 3.0))
    assert parallel_only["pair_events"] == []

    # Cross-depth non-stationary passing pairs (height_ratio > 2.2 or min_gap > 0 without
    # post-close standstill) must not trigger false contact candidates.
    cross_depth_passing = detect_tool.analyze_track_pairs([
        {
            "track_id": 20,
            "class_name": "car",
            "boxes": [
                {"t": 6.0, "frame_index": 0, "x1": 200, "y1": 340, "x2": 260, "y2": 400},
                {"t": 7.0, "frame_index": 1, "x1": 250, "y1": 340, "x2": 310, "y2": 400},
                {"t": 8.0, "frame_index": 2, "x1": 320, "y1": 340, "x2": 380, "y2": 400},
            ],
        },
        {
            "track_id": 21,
            "class_name": "car",
            "boxes": [
                {"t": 6.0, "frame_index": 0, "x1": 500, "y1": 300, "x2": 680, "y2": 438},
                {"t": 7.0, "frame_index": 1, "x1": 280, "y1": 300, "x2": 460, "y2": 438},
                {"t": 8.0, "frame_index": 2, "x1": 20, "y1": 300, "x2": 200, "y2": 438},
            ],
        },
    ], frame_size=(1280, 720), span=(6.0, 9.0))
    assert cross_depth_passing["pair_events"] == []

    near_miss_no_stop = detect_tool.analyze_track_pairs([
        {
            "track_id": 30,
            "class_name": "car",
            "boxes": [
                {"t": 6.0, "frame_index": 0, "x1": 100, "y1": 320, "x2": 220, "y2": 440},
                {"t": 7.0, "frame_index": 1, "x1": 250, "y1": 320, "x2": 370, "y2": 440},
                {"t": 8.0, "frame_index": 2, "x1": 430, "y1": 320, "x2": 550, "y2": 440},
            ],
        },
        {
            "track_id": 31,
            "class_name": "car",
            "boxes": [
                {"t": 6.0, "frame_index": 0, "x1": 450, "y1": 320, "x2": 570, "y2": 440},
                {"t": 7.0, "frame_index": 1, "x1": 376, "y1": 320, "x2": 496, "y2": 440},
                {"t": 8.0, "frame_index": 2, "x1": 210, "y1": 320, "x2": 330, "y2": 440},
            ],
        },
    ], frame_size=(1280, 720), span=(6.0, 9.0))
    assert near_miss_no_stop["pair_events"] == []
