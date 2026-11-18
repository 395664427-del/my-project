"""046 T001: Contract tests for DossierView, Reducer/TargetHandles, and ClaimProposal JSON Schemas."""
from __future__ import annotations

import json
from pathlib import Path

import jsonschema
import pytest

pytestmark = pytest.mark.contract

CONTRACTS_DIR = Path(__file__).resolve().parents[2] / "specs" / "046-dossier-reducer-closure" / "contracts"


def _load(name: str) -> dict:
    return json.loads((CONTRACTS_DIR / name).read_text(encoding="utf-8"))


def test_046_schemas_are_valid_draft_2020_12() -> None:
    for name in ("dossier-view.schema.json", "reducer-and-handles.schema.json", "claim-proposal.schema.json"):
        schema = _load(name)
        jsonschema.Draft202012Validator.check_schema(schema)


def test_dossier_view_valid_and_rejects_extra_fields() -> None:
    schema = _load("dossier-view.schema.json")
    valid = {
        "working_set_revision": 2,
        "active_source_ids": ["vid_1"],
        "open_required_questions": [{
            "question_id": "q_turn_1",
            "parent_id": None,
            "status": "investigating",
            "text_zh": "包在哪里消失？",
            "text_en": "Where did the bag disappear?",
            "claim_types": ["temporal_localization"],
        }],
        "active_hypotheses": [],
        "falsified_hypothesis_ids": [],
        "entity_summary": {
            "detection_count": 3,
            "unique_tracklet_count": 2,
            "candidate_entity_count": 1,
            "unique_entity_count": 0,
            "handles": [{
                "handle_id": "trk_1",
                "kind": "tracklet",
                "source_id": "vid_1",
                "label": "backpack",
                "t_last": 4.5,
                "bbox_xyxy": [10.0, 20.0, 60.0, 80.0],
            }],
        },
        "rejected_claims": [],
        "proposed_claim_ids": [],
        "coverage_gaps": [{"source_id": "vid_1", "window": [4.5, 10.0], "gap_kind": "unseen"}],
        "budget": {"calls_used": 1, "calls_limit": 12},
    }
    jsonschema.validate(valid, schema)

    invalid = dict(valid, unexpected_blob="should_fail")
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(invalid, schema)


def test_reducer_handles_and_claim_proposal_contracts() -> None:
    red_schema = _load("reducer-and-handles.schema.json")
    valid_red = {
        "entity_graph_revision": 2,
        "count_semantics": {
            "detection_count": 4,
            "unique_tracklet_count": 2,
            "candidate_entity_count": 2,
            "unique_entity_count": 0,
            "dedupe_policy": "single_tracklet_unmerged",
            "fragmentation_policy": "preserve_broken_tracks",
        },
        "added_tracklet_ids": ["trk_1"],
        "added_entity_ids": ["ent_1"],
        "handles": [{
            "handle_id": "trk_1",
            "handle_kind": "tracklet",
            "source_id": "vid_1",
            "t_s": 3.0,
            "bbox_xyxy": [12.0, 18.0, 64.0, 96.0],
            "coordinate_space": "pixel_xyxy",
            "label": "person",
            "observation_id": "obs_abc123",
        }],
    }
    jsonschema.validate(valid_red, red_schema)

    claim_schema = _load("claim-proposal.schema.json")
    valid_claim = {
        "proposal_id": "clmp_abcdef012345",
        "question_id": "q_turn_1",
        "claim_type": "holding_handover",
        "polarity": "affirmative",
        "statement": {"zh": "人员靠近包具区域。", "en": "A person approaches the bag area."},
        "evidence_ids": ["obs_abc123"],
        "target_handles": ["trk_1"],
        "model_quote": "Person approaches at 3.0s.",
        "status": "suspected",
        "body_eligible": False,
    }
    jsonschema.validate(valid_claim, claim_schema)

    bad_claim = dict(valid_claim, body_eligible=True)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(bad_claim, claim_schema)
