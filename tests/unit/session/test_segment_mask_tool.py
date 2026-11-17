"""045 T021: Unit tests for `segment_mask` promptable pixel segmentation and contour distance."""
from __future__ import annotations

import json
from pathlib import Path

from jsonschema import Draft202012Validator

from panoptes.agent.tools.mask import project_mask_evidence, segment_mask
from panoptes.providers.open_mask import OpenMaskProvider

REPO_ROOT = Path(__file__).resolve().parents[3]
SCHEMA_PATH = REPO_ROOT / "specs" / "045-dynamic-visual-harness" / "contracts" / "wing-a-primitives.schema.json"


def _validate(payload: dict) -> None:
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    sub = {
        "$schema": schema["$schema"],
        "$defs": schema["$defs"],
        "$ref": "#/$defs/InstanceMaskResult",
    }
    core_keys = set(schema["$defs"]["InstanceMaskResult"]["properties"].keys())
    Draft202012Validator(sub).validate({k: v for k, v in payload.items() if k in core_keys})


def test_segment_mask_computes_contour_gap_and_projects_measurement() -> None:
    """FR-003 / SC-002: Prompted segmentation returns contour masks and min_contour_gap_px."""
    provider = OpenMaskProvider(enabled=True)
    res = segment_mask(
        "frame_data",
        timestamp_s=6.5,
        prompts=[
            {"prompt_id": "p_car_a", "track_id": "trk_car_a", "value": [100.0, 200.0, 80.0, 50.0]},
            {"prompt_id": "p_car_b", "track_id": "trk_car_b", "value": [200.0, 200.0, 80.0, 50.0]},
        ],
        provider=provider,
    )
    _validate(res)
    assert res["available"] is True
    assert res["validity"] == "valid"
    assert res["min_contour_gap_px"] == 20.0
    obs, mea = project_mask_evidence(
        res,
        investigation_id="inv_mask_1",
        tenant_id="tenant_a",
        user_id="user_a",
        source_id="v_1",
        subject_track_id="trk_car_a",
        object_track_id="trk_car_b",
    )
    assert obs.validity.state == "valid"
    assert mea.validity == "valid"
    assert mea.values[0].value == 20.0


def test_segment_mask_unavailable_provider_emits_explicit_capability_gap() -> None:
    """FR-005 / SC-002: Unavailable OpenMaskProvider emits mask_provider_unavailable."""
    provider = OpenMaskProvider(enabled=False)
    res = segment_mask(
        "frame_data",
        timestamp_s=6.5,
        prompts=[{"prompt_id": "p1", "track_id": "trk_1"}],
        provider=provider,
    )
    _validate(res)
    assert res["available"] is False
    assert res["status"] == "unavailable"
    assert res["error"] == "mask_provider_unavailable"
    assert res["capability_gap"]["code"] == "mask_provider_unavailable"
