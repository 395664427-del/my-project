"""045 T021: Unit tests for `segment_mask` promptable pixel segmentation and contour distance."""
from __future__ import annotations

import json
from pathlib import Path

from jsonschema import Draft202012Validator
import numpy as np

from panoptes.agent.tools.mask import project_mask_evidence, segment_mask
from panoptes.providers.open_mask import OpenMaskProvider

REPO_ROOT = Path(__file__).resolve().parents[3]
SCHEMA_PATH = REPO_ROOT / "specs" / "045-dynamic-visual-harness" / "contracts" / "wing-a-primitives.schema.json"


def _make_textured_scene_with_two_ellipses() -> np.ndarray:
    import cv2

    rng = np.random.default_rng(7)
    frame = rng.integers(30, 55, size=(360, 640, 3), dtype=np.uint8)
    # Draw two distinct bright textured elliptical objects inside separate bboxes
    cv2.ellipse(frame, (140, 225), (25, 16), 0, 0, 360, (220, 190, 60), -1)
    cv2.circle(frame, (140, 225), 6, (255, 240, 180), -1)
    cv2.ellipse(frame, (240, 225), (25, 16), 0, 0, 360, (50, 90, 235), -1)
    cv2.circle(frame, (240, 225), 6, (180, 210, 255), -1)
    return frame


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
    """FR-003 / SC-002: Prompted pixel GrabCut extracts true contours (not bbox rects) and min_contour_gap_px."""
    provider = OpenMaskProvider(enabled=True)
    frame = _make_textured_scene_with_two_ellipses()
    res = segment_mask(
        frame,
        timestamp_s=6.5,
        prompts=[
            {"prompt_id": "p_car_a", "track_id": "trk_car_a", "value": [100.0, 200.0, 80.0, 50.0]},
            {"prompt_id": "p_car_b", "track_id": "trk_car_b", "value": [200.0, 200.0, 80.0, 50.0]},
        ],
        provider=provider,
    )
    _validate(res)
    assert res["backend"] == "grabcut.v1"
    assert res["is_bbox_proxy"] is False
    assert res["available"] is True
    assert res["validity"] == "valid"
    # Prompt bboxes have a 20px gap ([100..180] vs [200..280]); actual ellipses are ~50px apart
    assert res["min_contour_gap_px"] is not None
    assert res["min_contour_gap_px"] > 20.0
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
    assert mea.values[0].value == res["min_contour_gap_px"]


def test_segment_mask_non_image_or_uniform_input_fails_as_bbox_proxy_never_grabcut_valid() -> None:
    """Honesty gate: Non-image strings or uniform frames must never masquerade as valid grabcut.v1."""
    provider = OpenMaskProvider(enabled=True)
    for bad_frame in ("frame_data", np.zeros((360, 640, 3), dtype=np.uint8)):
        res = segment_mask(
            bad_frame,
            timestamp_s=6.5,
            prompts=[
                {"prompt_id": "p_a", "track_id": "trk_a", "value": [100.0, 200.0, 80.0, 50.0]},
                {"prompt_id": "p_b", "track_id": "trk_b", "value": [200.0, 200.0, 80.0, 50.0]},
            ],
            provider=provider,
        )
        _validate(res)
        assert res["available"] is False
        assert res["validity"] == "invalid"
        assert res["backend"] == "bbox_proxy.v1"
        assert res["is_bbox_proxy"] is True
        assert res["invalid_reason_code"] == "bbox_proxy_not_pixel_mask"
        assert res["min_contour_gap_px"] is None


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
