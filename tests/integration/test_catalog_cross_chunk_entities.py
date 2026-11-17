"""043 T097 cross-chunk stitching mechanism tests.

All media and trajectories here are synthetic.  These tests exercise bookkeeping and
fail-closed association rules only; they are not real-video/ReID quality evidence.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
from jsonschema import Draft202012Validator

from panoptes.catalog import artifacts as artifacts_mod
from panoptes.catalog import detect_stage, stitch_stage
from panoptes.catalog.store import CatalogStore
from panoptes.media.source_frames import (
    ArtifactRef,
    CodecTimeBase,
    SourceFrameLocator,
)
from panoptes.smallmodel.types import Detection

CONTENT_HASH = "ab" * 32
FRAME_SHA = "02" * 32
SOURCE_ID = "v_cross_chunk"
TIMEBASE_ID = "tb_cross_chunk"
TIMEBASE_VERSION = "decoded-pts@1"


def _frame(t: float, *, source_id: str = SOURCE_ID) -> dict:
    ticks = int(round(float(t) * 90_000))
    base = CodecTimeBase(numerator=1, denominator=90_000)
    presentation = int(round(float(t) * 2))
    return SourceFrameLocator(
        source_id=source_id,
        stream_index=0,
        timebase_id=TIMEBASE_ID,
        timebase_version=TIMEBASE_VERSION,
        presentation_index=presentation,
        decode_index=presentation,
        pts_ticks=ticks,
        codec_time_base=base,
        source_start_pts_ticks=0,
        pts_time_s=base.seconds(ticks),
        normalized_t_s=base.seconds(ticks),
        frame_artifact_ref=ArtifactRef(
            artifact_id=f"frame_{source_id}_{presentation}",
            kind="source_frame",
            sha256=FRAME_SHA,
        ),
        decode_status="decoded",
        seek_measurement_id=None,
        clock_source="decoded_pts",
        calibration_ref=None,
        estimated=False,
        estimation_reason=None,
        boundary_eligible=True,
    ).model_dump(mode="json")


def _track(
    track_id: str,
    points: list[tuple[float, float]],
    *,
    cls: str = "person",
    source_id: str = SOURCE_ID,
    content_hash: str = CONTENT_HASH,
    entity_id: str | None = None,
    id_switch: bool = False,
    break_reason: str | None = None,
) -> dict:
    boxes = []
    for t, x in points:
        boxes.append({
            "t": float(t),
            "frame_index": int(round(t * 2)),
            "x1": float(x),
            "y1": 100.0,
            "x2": float(x) + 20.0,
            "y2": 140.0,
            "score": 0.9,
            "source_frame": _frame(t, source_id=source_id),
        })
    breaks = []
    if break_reason:
        breaks.append({
            "at_s": boxes[-1]["t"],
            "from_s": boxes[-1]["t"],
            "to_s": boxes[-1]["t"] + 1.0,
            "reason": break_reason,
            "scope": "track",
        })
    return {
        "track_id": track_id,
        "class_name": cls,
        "t_start": boxes[0]["t"],
        "t_end": boxes[-1]["t"],
        "boxes": boxes,
        "breaks": breaks,
        "support": 1.0,
        "state": "confirmed",
        "source_id": source_id,
        "content_hash": content_hash,
        "entity_id": entity_id,
        "id_switch": id_switch,
    }


def _payload(chunks: list[dict], *, content_hash: str = CONTENT_HASH) -> dict:
    rows = []
    for index, tracks in enumerate(chunks):
        all_boxes = [box for track in tracks for box in track["boxes"]]
        start = min((box["t"] for box in all_boxes), default=float(index * 2))
        end = max((box["t"] for box in all_boxes), default=start + 2.0)
        breaks = []
        if index < len(chunks) - 1:
            breaks.append({
                "at_s": end,
                "reason": "chunk_boundary",
                "scope": "chunk",
            })
        rows.append({
            "index": index,
            "t_start": start,
            "t_end": end + 0.5,
            "tracks": tracks,
            "breaks": breaks,
        })
    return {
        "method": "detect_track.v1",
        "content_hash": content_hash,
        "source_id": SOURCE_ID,
        "timebase_id": TIMEBASE_ID,
        "timebase_version": TIMEBASE_VERSION,
        "chunks": rows,
    }


def _links(artifact: dict, *, status: str | None = None) -> list[dict]:
    return [
        item for item in artifact["continuity_candidates"]
        if status is None or item["status"] == status
    ]


def test_detect_propagates_measured_source_frame_timebase() -> None:
    class Detector:
        available = True
        model_id = "synthetic"

        def detect(self, frame, *, t_s: float, frame_index: int):
            return [Detection(
                t_s=t_s,
                frame_index=frame_index,
                label="person",
                confidence=0.9,
                bbox=(float(t_s) * 10.0, 100.0, 20.0, 40.0),
                source="synthetic",
            )]

    def frames_fn(chunk):
        count = int(chunk["expected_frames"])
        times = [chunk["t_start"] + index / chunk["fps"] for index in range(count)]
        frames = [np.zeros((180, 320, 3), dtype=np.uint8) for _ in times]
        locators = [_frame(t) for t in times]
        return frames, times, locators

    artifact = detect_stage.build_artifact(
        path="/tmp/synthetic.mp4",
        duration_s=4.0,
        detector=Detector(),
        fps=2.0,
        chunk_s=2.0,
        frames_fn=frames_fn,
        content_hash=CONTENT_HASH,
    )
    boxes = [
        box
        for chunk in artifact["chunks"]
        for track in chunk["tracks"]
        for box in track["boxes"]
    ]
    assert len(boxes) == 8
    assert all(box["source_frame"]["clock_source"] == "decoded_pts" for box in boxes)
    assert all(box["source_frame"]["normalized_t_s"] == box["t"] for box in boxes)
    assert [box["frame_index"] for box in boxes] == list(range(8))
    assert all(not box["frame_index_estimated"] for box in boxes)
    assert artifact["source_timing"] == {
        "source_id": SOURCE_ID,
        "timebase_id": TIMEBASE_ID,
        "timebase_version": TIMEBASE_VERSION,
        "located_frames": 8,
        "verified_frames": 8,
        "status": "verified",
    }


@pytest.mark.parametrize("reason,expected_state", [
    ("occlusion_gap", "occluded"),
    ("offscreen", "offscreen"),
])
def test_cross_chunk_recovery_is_inferred_and_versioned(
    reason: str,
    expected_state: str,
) -> None:
    left = _track("c0:1", [(0.0, 0.0), (0.5, 10.0), (1.0, 20.0)], break_reason=reason)
    right = _track("c1:1", [(2.0, 40.0), (2.5, 50.0)])
    artifact = stitch_stage.build_artifact(_payload([[left], [right]]), max_gap_s=2.0)

    accepted = _links(artifact, status="accepted")
    assert len(accepted) == 1
    link = accepted[0]
    assert link["left_tracklet_id"] == "c0:1"
    assert link["right_tracklet_id"] == "c1:1"
    assert link["basis"]["source_frames"][0]["clock_source"] == "decoded_pts"
    assert link["basis"]["motion"]["velocity_px_s"] == pytest.approx([20.0, 0.0])
    assert link["identity_assertion"] is False

    assert len(artifact["entities"]) == 1
    entity = artifact["entities"][0]
    assert entity["tracklet_ids"] == ["c0:1", "c1:1"]
    assert entity["continuity"] == "candidate"
    assert entity["identity_claim_prohibited"] is True

    timeline = artifact["timelines"][0]
    recovery = [row for row in timeline["transitions"] if row["state"] == expected_state]
    assert recovery and recovery[0]["source"] == "inferred"
    reappeared = [row for row in timeline["transitions"] if row["state"] == "reappeared"]
    assert reappeared and all(row["source"] == "inferred" for row in reappeared)
    assert timeline["merges"][0]["before"]["left"]
    assert timeline["merges"][0]["before"]["right"]
    assert timeline["merges"][0]["after"]

    assert artifact["entity_registry"]["counts"]["unique_tracklet_count"] == 2
    assert artifact["entity_registry"]["counts"]["candidate_entity_count"] == 2
    assert artifact["entity_registry"]["counts"]["unique_entity_count"] is None
    assert artifact["versions"][0]["label"] == "before"
    assert artifact["versions"][-1]["label"] == "after"
    assert artifact["versions"][-1]["revision"] > artifact["versions"][0]["revision"]


def test_long_gap_remains_an_explicit_break() -> None:
    left = _track("c0:1", [(0.0, 0.0), (0.5, 0.0)])
    right = _track("c1:1", [(8.0, 0.0), (8.5, 0.0)])
    artifact = stitch_stage.build_artifact(_payload([[left], [right]]), max_gap_s=2.0)

    assert not _links(artifact, status="accepted")
    rejected = _links(artifact, status="rejected")
    assert any(item["reason_code"] == "gap_too_long" for item in rejected)
    assert any(item["reason_code"] == "gap_too_long" for item in artifact["breaks"])
    assert len(artifact["entities"]) == 2


@pytest.mark.parametrize("mutation,reason_code", [
    ({"id_switch": True}, "id_switch"),
    ({"entity_id": "ent_known_other"}, "identity_conflict"),
])
def test_id_switch_and_wrong_identity_never_merge(mutation: dict, reason_code: str) -> None:
    left = _track("c0:1", [(0.0, 0.0), (0.5, 10.0)], entity_id="ent_known_left")
    right = _track("c1:1", [(1.0, 20.0), (1.5, 30.0)], **mutation)
    artifact = stitch_stage.build_artifact(_payload([[left], [right]]))

    assert not _links(artifact, status="accepted")
    assert any(item["reason_code"] == reason_code for item in artifact["breaks"])
    assert len(artifact["entities"]) == 2


@pytest.mark.parametrize("cut_s", [0.75, 1.0])
def test_scene_cut_never_merges_even_with_perfect_geometry(cut_s: float) -> None:
    left = _track("c0:1", [(0.0, 0.0), (0.5, 10.0)])
    right = _track("c1:1", [(1.0, 20.0), (1.5, 30.0)])
    payload = _payload([[left], [right]])
    payload["chunks"][0]["breaks"].append({
        "at_s": cut_s,
        "reason": "scene_cut",
        "scope": "window",
    })
    artifact = stitch_stage.build_artifact(payload)

    assert not _links(artifact, status="accepted")
    assert any(item["reason_code"] == "scene_cut" for item in artifact["breaks"])
    assert all(not merge for timeline in artifact["timelines"] for merge in timeline["merges"])


def test_appearance_and_reid_are_not_independent_merge_evidence() -> None:
    left = _track("c0:1", [(0.0, 0.0), (0.5, 10.0)])
    right = _track("c1:1", [(1.0, 500.0), (1.5, 510.0)])
    artifact = stitch_stage.build_artifact(
        _payload([[left], [right]]),
        appearance_candidates=[{
            "left_tracklet_id": "c0:1",
            "right_tracklet_id": "c1:1",
            "method": "reid",
            "score": 0.999,
            "evidence_ids": ["obs_same_embedding_twice"],
        }],
    )

    assert not _links(artifact, status="accepted")
    appearance = next(
        item for item in artifact["continuity_candidates"]
        if item["left_tracklet_id"] == "c0:1" and item["right_tracklet_id"] == "c1:1"
    )
    assert appearance["basis"]["appearance"]["score"] == pytest.approx(0.999)
    assert appearance["basis"]["appearance"]["independent"] is False
    assert appearance["independent_evidence_count"] == 0
    assert appearance["reason_code"] in {"geometry_rejected", "appearance_not_independent"}
    assert len(artifact["entities"]) == 2


def test_duplicate_content_is_not_independent_and_cannot_stitch() -> None:
    left = _track("copy_a:1", [(0.0, 0.0), (0.5, 10.0)], source_id="v_copy_a")
    right = _track("copy_b:1", [(1.0, 20.0), (1.5, 30.0)], source_id="v_copy_b")
    artifact = stitch_stage.build_artifact(_payload([[left], [right]]))

    assert not _links(artifact, status="accepted")
    duplicate = next(item for item in artifact["breaks"] if item["reason_code"] == "duplicate_content")
    assert duplicate["independent"] is False
    assert duplicate["independent_evidence_count"] == 0
    assert artifact["source_independence"] == {
        "source_count": 2,
        "independent_source_count": 1,
        "duplicate_source_count": 1,
        "content_hashes": [CONTENT_HASH],
    }


def test_unverified_frame_time_is_a_break_not_a_precise_stitch() -> None:
    left = _track("c0:1", [(0.0, 0.0), (0.5, 10.0)])
    right = _track("c1:1", [(1.0, 20.0), (1.5, 30.0)])
    for track in (left, right):
        for box in track["boxes"]:
            box["source_frame"] = None
            box["frame_index_estimated"] = True
    artifact = stitch_stage.build_artifact(_payload([[left], [right]]))

    assert not _links(artifact, status="accepted")
    assert any(item["reason_code"] == "source_frame_unverified" for item in artifact["breaks"])
    assert artifact["source_timing"]["status"] == "unverified"


def test_run_stitch_is_idempotent_and_retains_previous_version(tmp_path) -> None:
    root = tmp_path / "catalog"
    store = CatalogStore(root, video_id=SOURCE_ID)
    artifacts = artifacts_mod.ArtifactStore(root)
    payload = _payload([[
        _track("c0:1", [(0.0, 0.0), (0.5, 10.0)]),
    ], [
        _track("c1:1", [(1.0, 20.0), (1.5, 30.0)]),
    ]])
    artifacts.write(detect_stage.ARTIFACT, payload)
    store.mark("detect", status="ready", key="detect-key", version="1")

    first = stitch_stage.run_stitch(store, artifacts, content_hash=CONTENT_HASH)
    assert first.ok, first.error
    assert first.value["revision"] == 1
    second = stitch_stage.run_stitch(store, artifacts, content_hash=CONTENT_HASH)
    assert second.skipped

    revised = stitch_stage.run_stitch(
        store,
        artifacts,
        content_hash=CONTENT_HASH,
        max_gap_s=1.5,
    )
    assert revised.ok, revised.error
    assert revised.value["revision"] == 2
    assert revised.value["supersedes"] == [1]
    assert revised.value["versions"][0]["revision"] == 0
    assert any(version["revision"] == 1 for version in revised.value["versions"])
    assert revised.value["versions"][-1]["revision"] == 2


def test_entity_graph_projection_matches_existing_schema() -> None:
    left = _track("c0:1", [(0.0, 0.0), (0.5, 10.0)], break_reason="occlusion_gap")
    right = _track("c1:1", [(1.0, 20.0), (1.5, 30.0)])
    artifact = stitch_stage.build_artifact(_payload([[left], [right]]))
    contract = (
        Path(__file__).parents[2]
        / "specs/043-unified-investigation-session/contracts/investigation-session.schema.json"
    )
    with contract.open(encoding="utf-8") as handle:
        document = json.load(handle)
    schema = {"$defs": document["$defs"], **document["$defs"]["EntityGraph"]}
    errors = list(Draft202012Validator(schema).iter_errors(artifact["entity_graph"]))
    assert not errors, [error.message for error in errors]
