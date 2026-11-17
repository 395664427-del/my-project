"""045 T001: Contract tests for Wing A Open Visual Perception Primitives schema."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator, ValidationError

pytestmark = pytest.mark.contract

REPO_ROOT = Path(__file__).resolve().parents[2]
SCHEMA_PATH = REPO_ROOT / "specs" / "045-dynamic-visual-harness" / "contracts" / "wing-a-primitives.schema.json"


def _validator(def_name: str) -> Draft202012Validator:
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    sub = {
        "$schema": schema["$schema"],
        "$defs": schema["$defs"],
        "$ref": f"#/$defs/{def_name}",
    }
    return Draft202012Validator(sub)


def test_referring_target_result_valid_and_capability_gap() -> None:
    v = _validator("ReferringTargetResult")
    matched = {
        "capability_id": "refer_window",
        "query_mode": "text_phrase",
        "text_query": "深蓝色帆布双肩包",
        "reference_crop": None,
        "provider_identity": {
            "provider_id": "panoptes.open_referring",
            "model_name": "grounding-dino-base",
            "weight_version": "1.0.0",
            "artifact_sha256": "a" * 64,
            "open_vocabulary": True,
        },
        "status": "matched",
        "open_referring_resolved": True,
        "capability_gap": None,
        "candidates": [
            {
                "candidate_id": "refc_001",
                "t_s": 1.5,
                "source_frame_ref": {"source_id": "v_1", "presentation_index": 15},
                "bbox_pixel_xywh": [120.0, 200.0, 64.0, 80.0],
                "bbox_norm_xyxy": [0.1, 0.2, 0.2, 0.4],
                "confidence": 0.78,
                "calibrated": False,
                "matched_phrase": "深蓝色帆布双肩包",
            }
        ],
    }
    v.validate(matched)

    gap = {
        "capability_id": "refer_window",
        "query_mode": "text_phrase",
        "text_query": "黄色安全帽",
        "reference_crop": None,
        "provider_identity": None,
        "status": "capability_gap",
        "open_referring_resolved": False,
        "capability_gap": {
            "code": "referring_expression_unavailable",
            "zh": "开放词汇指称模型未启用或权重缺失。",
            "en": "Open-vocabulary referring model is disabled or weights are missing.",
        },
        "candidates": [],
    }
    v.validate(gap)

    # Counterexample: closed-vocabulary provider_identity (open_vocabulary=False) is rejected
    bad = dict(matched, provider_identity={**matched["provider_identity"], "open_vocabulary": False})
    with pytest.raises(ValidationError):
        v.validate(bad)


def test_appearance_reid_result_forbids_confirmed_and_identity_claim() -> None:
    v = _validator("AppearanceReIDResult")
    valid = {
        "capability_id": "reid_compare",
        "candidate_only": True,
        "identity_claim": False,
        "feature_space": {"model_id": "omni_v1", "feature_space_version": "1.0", "embedding_dim": 768},
        "min_similarity_threshold": 0.6,
        "disambiguation_margin": 0.05,
        "status": "ok",
        "capability_gap": None,
        "pairs": [
            {
                "pair_id": "reidp_01",
                "probe": {"source_id": "v_1", "tracklet_id": "trk_1", "t_s": 2.0},
                "gallery": {"source_id": "v_1", "tracklet_id": "trk_5", "t_s": 18.0},
                "cosine_similarity": 0.81,
                "temporal_reachability": {"verdict": "possible"},
                "candidate_state": "candidate",
                "competing_pair_ids": ["reidp_02"],
            }
        ],
        "skipped_items": [],
    }
    v.validate(valid)

    # Counterexample 1: candidate_state="confirmed" MUST fail schema validation
    bad_confirmed = dict(
        valid,
        pairs=[{**valid["pairs"][0], "candidate_state": "confirmed"}],
    )
    with pytest.raises(ValidationError):
        v.validate(bad_confirmed)

    # Counterexample 2: identity_claim=True MUST fail schema validation
    bad_identity = dict(valid, identity_claim=True)
    with pytest.raises(ValidationError):
        v.validate(bad_identity)


def test_interaction_attribution_enforces_empty_actors_on_direction_only() -> None:
    v = _validator("InteractionAttributionResult")
    valid_direction_only = {
        "capability_id": "interact_attribute",
        "object_ref": {"target_kind": "tracklet", "target_id": "trk_bag"},
        "candidate_actor_ids": ["trk_p1", "trk_p2"],
        "status": "direction_only_no_actor",
        "capability_gap": None,
        "candidates": [
            {
                "interaction_id": "intc_01",
                "relation_state": "picking_up",
                "direction": "acquired",
                "actor_candidate_ids": [],
                "competing_actor_ids": ["trk_p1", "trk_p2"],
                "window": {
                    "t_start": 4.0,
                    "t_end": 6.0,
                    "timebase_id": "tb_1",
                    "timebase_version": "v1",
                },
                "support_frames": [],
                "confidence": {"score": 0.45, "calibrated": False, "reason_code": "heavy_occlusion"},
            }
        ],
    }
    v.validate(valid_direction_only)

    # Counterexample: status=="direction_only_no_actor" with non-empty actor_candidate_ids MUST fail
    bad_forced_actor = dict(
        valid_direction_only,
        candidates=[
            {
                **valid_direction_only["candidates"][0],
                "actor_candidate_ids": ["trk_p1"],
            }
        ],
    )
    with pytest.raises(ValidationError):
        v.validate(bad_forced_actor)


def test_instance_mask_result_requires_bilingual_limitations() -> None:
    v = _validator("InstanceMaskResult")
    valid_mask = {
        "capability_id": "segment_mask",
        "backend": "grabcut.v1",
        "frames": [
            {
                "t_s": 1.0,
                "source_frame_ref": {"source_id": "v_1", "presentation_index": 10},
                "target_id": "trk_1",
                "prompt": {"kind": "bbox_xywh", "value": [10, 10, 50, 50]},
                "mask_artifact_ref": {
                    "artifact_id": "art_mask_01",
                    "kind": "mask_png",
                    "sha256": "b" * 64,
                },
                "polygon_norm": [[[0.1, 0.1], [0.2, 0.1], [0.2, 0.2]]],
                "area_ratio": 0.08,
                "degenerate": False,
            }
        ],
        "degenerate_ratio": 0.0,
        "validity": "valid",
        "invalid_reason_code": None,
        "limitations": [
            {
                "zh": "2D 像素掩码仅反映投影轮廓，不等价于三维物理接触。",
                "en": "A 2D pixel mask reflects projected contour only and does not prove 3D physical contact.",
            }
        ],
    }
    v.validate(valid_mask)

    # Counterexample: empty limitations list MUST fail
    with pytest.raises(ValidationError):
        v.validate({**valid_mask, "limitations": []})
