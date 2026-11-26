"""045 T020: Unit tests for `interact_attribute` fine-grained interaction and 2D overlap guard."""
from __future__ import annotations

import json
from pathlib import Path

from jsonschema import Draft202012Validator

from panoptes.agent.tools.interaction import interact_attribute

REPO_ROOT = Path(__file__).resolve().parents[3]
SCHEMA_PATH = REPO_ROOT / "specs" / "045-dynamic-visual-harness" / "contracts" / "wing-a-primitives.schema.json"


def _validate(payload: dict) -> None:
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    sub = {
        "$schema": schema["$schema"],
        "$defs": schema["$defs"],
        "$ref": "#/$defs/InteractionAttributionResult",
    }
    core_keys = set(schema["$defs"]["InteractionAttributionResult"]["properties"].keys())
    Draft202012Validator(sub).validate({k: v for k, v in payload.items() if k in core_keys})


def test_interact_attribute_2d_bbox_overlap_never_confirms_physical_contact() -> None:
    """FR-004 / SC-002: Overlapping 2D bounding boxes (bbox_iou > 0, gap_px == 0)
    MUST emit physical_contact_confirmed=False unless both mask_gap_px <= 0 and directional_impulse_present=True.
    """
    tracks = [
        {"track_id": "trk_person_1", "boxes": [{"t": 4.0, "bbox_xywh": [100.0, 100.0, 50.0, 100.0]}]},
        {"track_id": "trk_bag_2", "boxes": [{"t": 4.0, "bbox_xywh": [120.0, 120.0, 40.0, 60.0]}]},
    ]
    res_overlap = interact_attribute(
        tracks,
        subject_track_id="trk_person_1",
        object_track_id="trk_bag_2",
        predicate="contact",
        window={"t_start": 3.5, "t_end": 4.5},
    )
    _validate(res_overlap)
    assert res_overlap["available"] is True
    assert res_overlap["bbox_iou"] > 0.0
    assert res_overlap["gap_px"] == 0.0
    assert res_overlap["physical_contact_confirmed"] is False

    res_occluded = interact_attribute(
        tracks,
        subject_track_id="trk_person_1",
        object_track_id="trk_bag_2",
        predicate="contact",
        window={"t_start": 3.5, "t_end": 4.5},
        mask_gap_px=8.5,
        directional_impulse_present=True,
    )
    _validate(res_occluded)
    assert res_occluded["physical_contact_confirmed"] is False

    res_confirmed = interact_attribute(
        tracks,
        subject_track_id="trk_person_1",
        object_track_id="trk_bag_2",
        predicate="contact",
        window={"t_start": 3.5, "t_end": 4.5},
        mask_gap_px=0.0,
        directional_impulse_present=True,
    )
    _validate(res_confirmed)
    assert res_confirmed["physical_contact_confirmed"] is True


def test_interact_attribute_direction_only_no_actor_and_missing_pair_guard() -> None:
    """FR-004 / SC-002: Competing occluded actors produce status='direction_only_no_actor' with empty actor_candidate_ids;
    missing/identical pair returns target_pair_required.
    """
    tracks = [
        {"track_id": "trk_p1", "boxes": [{"t": 4.0, "bbox_xywh": [100.0, 100.0, 50.0, 100.0]}]},
        {"track_id": "trk_bag", "boxes": [{"t": 4.0, "bbox_xywh": [120.0, 120.0, 40.0, 60.0]}]},
    ]
    res_dir_only = interact_attribute(
        tracks,
        subject_track_id="trk_p1",
        object_track_id="trk_bag",
        predicate="handover",
        competing_actor_ids=["trk_p1", "trk_p2"],
    )
    _validate(res_dir_only)
    assert res_dir_only["status"] == "direction_only_no_actor"
    assert res_dir_only["candidates"][0]["actor_candidate_ids"] == []
    assert res_dir_only["candidates"][0]["competing_actor_ids"] == ["trk_p1", "trk_p2"]

    res_invalid = interact_attribute(
        [],
        subject_track_id="trk_same",
        object_track_id="trk_same",
        predicate="holding",
    )
    _validate(res_invalid)
    assert res_invalid["available"] is False
    assert res_invalid["validity"] == "invalid"
    assert res_invalid["reason_code"] == "target_pair_required"
    assert res_invalid["physical_contact_confirmed"] is False
