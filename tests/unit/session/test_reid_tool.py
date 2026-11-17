"""045 T015: Unit tests for `reid_extract` and `reid_compare` with cross-window/camera appearance candidate boundary."""
from __future__ import annotations

import json
from pathlib import Path

from jsonschema import Draft202012Validator

from panoptes.agent.tools.reid import project_reid_evidence, reid_compare, reid_extract
from panoptes.providers.open_reid import OpenReIDProvider

REPO_ROOT = Path(__file__).resolve().parents[3]
SCHEMA_PATH = REPO_ROOT / "specs" / "045-dynamic-visual-harness" / "contracts" / "wing-a-primitives.schema.json"


def _validate(payload: dict) -> None:
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    sub = {
        "$schema": schema["$schema"],
        "$defs": schema["$defs"],
        "$ref": "#/$defs/AppearanceReIDResult",
    }
    core_keys = set(schema["$defs"]["AppearanceReIDResult"]["properties"].keys())
    Draft202012Validator(sub).validate({k: v for k, v in payload.items() if k in core_keys})


def test_reid_compare_high_cosine_still_enforces_appearance_candidate_and_prohibits_identity() -> None:
    """FR-002 / SC-003: Even when cosine_similarity >= 0.95, relation_type is strictly
    'appearance_candidate' and identity_claim is False.
    """
    provider = OpenReIDProvider(
        embed_fn=lambda _item: [0.6, 0.8, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
    )
    ext_a = reid_extract(["crop_a"], track_id="trk_cam1_01", source_id="v_cam1", provider=provider)
    ext_b = reid_extract(["crop_b"], track_id="trk_cam2_09", source_id="v_cam2", provider=provider)
    assert ext_a["available"] is True
    assert ext_a["identity_claim"] is False

    cmp_res = reid_compare(
        ext_a["embedding"],
        ext_b["embedding"],
        subject_track_id="trk_cam1_01",
        object_track_id="trk_cam2_09",
        subject_source_id="v_cam1",
        object_source_id="v_cam2",
        subject_window={"t_start": 0.0, "t_end": 10.0},
        object_window={"t_start": 12.0, "t_end": 20.0},
        provider=provider,
    )
    _validate(cmp_res)
    assert cmp_res["cosine_similarity"] == 1.0
    assert cmp_res["candidate_only"] is True
    assert cmp_res["identity_claim"] is False
    assert cmp_res["relation_type"] == "appearance_candidate"
    assert cmp_res["identity_claim_prohibited"] is True
    assert cmp_res["pairs"][0]["candidate_state"] == "candidate"

    obs, rel = project_reid_evidence(
        cmp_res,
        investigation_id="inv_reid_test",
        tenant_id="tenant_a",
        user_id="user_a",
        source_id="v_cam1",
    )
    assert obs.validity.state == "valid"
    assert rel is not None
    assert rel.relation_type == "appearance_candidate"


def test_reid_compare_unavailable_provider_emits_explicit_capability_gap() -> None:
    """FR-005 / SC-003: Unavailable OpenReIDProvider returns reid_provider_unavailable."""
    provider = OpenReIDProvider(embed_fn=None)
    res = reid_compare(
        None,
        None,
        subject_track_id="trk_1",
        object_track_id="trk_2",
        subject_source_id="v_1",
        object_source_id="v_1",
        provider=provider,
    )
    _validate(res)
    assert res["available"] is False
    assert res["status"] == "capability_gap"
    assert res["error"] == "reid_provider_unavailable"
    assert res["capability_gap"]["code"] == "reid_provider_unavailable"
    assert res["identity_claim"] is False


def test_reid_optional_local_siglip2_embeds_real_crops_and_rejects_placeholders() -> None:
    import numpy as np

    model_dir = REPO_ROOT / "var" / "models" / "siglip2-base-patch16-224"
    provider = OpenReIDProvider(enable_local_siglip2=True, model_dir=model_dir)
    if not (model_dir / "onnx" / "vision_model_int8.onnx").is_file():
        assert provider.available is False
        return
    assert provider.available is True
    assert provider.feature_space is not None
    assert provider.feature_space.calibrated is False
    # Placeholder strings fail closed even when SigLIP2 weights are loaded
    assert reid_extract(["not_an_image"], track_id="t0", source_id="v0", provider=provider)["available"] is False

    rng = np.random.default_rng(19)
    crop_a = np.full((64, 48, 3), (40, 200, 40), dtype=np.uint8)
    crop_a += rng.integers(0, 15, size=crop_a.shape, dtype=np.uint8)
    crop_b = np.full((64, 48, 3), (45, 195, 45), dtype=np.uint8)
    crop_b += rng.integers(0, 15, size=crop_b.shape, dtype=np.uint8)
    ext_a = reid_extract([crop_a], track_id="trk_a", source_id="v_1", provider=provider)
    ext_b = reid_extract([crop_b], track_id="trk_b", source_id="v_2", provider=provider)
    assert ext_a["available"] is True and len(ext_a["embedding"]) == 768
    cmp_res = reid_compare(
        ext_a["embedding"],
        ext_b["embedding"],
        subject_track_id="trk_a",
        object_track_id="trk_b",
        subject_source_id="v_1",
        object_source_id="v_2",
        provider=provider,
    )
    _validate(cmp_res)
    assert cmp_res["available"] is True
    assert cmp_res["identity_claim"] is False
    assert cmp_res["candidate_only"] is True
    assert cmp_res["relation_type"] == "appearance_candidate"
