"""043 T065: provider outputs become typed, provenance-preserving Observations."""
from __future__ import annotations

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from panoptes.evidence.adapters import (
    adapt_measurement_result,
    asr_observation,
    detection_observation,
    human_observation,
    measurement_observation,
    ocr_observation,
    retrieval_observation,
    tracking_observation,
    visual_observation,
)
from panoptes.evidence.graph import Observation

NOW = datetime(2026, 11, 16, 12, 0, tzinfo=UTC)
METHOD = {
    "capability_id": "fixture.observe",
    "capability_version": "2.3.0",
    "provider_id": "offline-fixture",
    "provider_version": "7",
    "parameters_hash": "fixture-parameters",
}
ARTIFACT = {"artifact_id": "art_raw", "kind": "frame", "sha256": "b" * 64}
ROI = {
    "kind": "bounding_box",
    "coordinate_space": "pixel_xyxy",
    "bbox": [10, 20, 110, 220],
    "polygon": None,
    "frame_width": 640,
    "frame_height": 360,
    "srid": None,
    "target_entity_ids": ["ent_a"],
    "target_tracklet_ids": ["trk_a"],
}


def source_frame() -> dict:
    return {
        "source_id": "video_a",
        "stream_index": 0,
        "timebase_id": "tb_a",
        "timebase_version": "pts-v1",
        "presentation_index": 12,
        "decode_index": 15,
        "pts_ticks": 500,
        "codec_time_base": {"numerator": 1, "denominator": 1000},
        "source_start_pts_ticks": 0,
        "pts_time_s": 0.5,
        "normalized_t_s": 0.5,
        "frame_artifact_ref": ARTIFACT,
        "decode_status": "decoded",
        "seek_measurement_id": "seek_fixture",
        "clock_source": "decoded_pts",
        "calibration_ref": None,
        "estimated": False,
        "estimation_reason": None,
        "boundary_eligible": True,
    }


def context(observation_id: str = "obs_fixture") -> dict:
    return {
        "observation_id": observation_id,
        "investigation_id": "inv_adapter",
        "tenant_id": "tenant_a",
        "user_id": "user_a",
        "tool_invocation_id": "call_adapter",
        "source_id": "video_a",
        "window": {
            "t_start": 0.0,
            "t_end": 1.0,
            "timebase_id": "tb_a",
            "timebase_version": "pts-v1",
        },
        "timestamps": [0.5],
        "source_frames": [source_frame()],
        "roi": ROI,
        "method": METHOD,
        "raw_artifact_refs": [ARTIFACT],
        "created_at": NOW,
    }


@pytest.mark.parametrize(
    ("adapter", "raw", "expected_type", "modality", "payload_key"),
    [
        (visual_observation, {"answer": "two people"}, "visual", "visual", "answer"),
        (detection_observation, {"detections": [{"label": "person"}]}, "detection", "visual", "detections"),
        (tracking_observation, {"tracks": [{"track_id": "trk_a"}]}, "tracking", "visual", "tracks"),
        (measurement_observation, {"value": 0.0, "unit": "px", "validity": "valid"}, "tool_output", "visual", "value"),
        (ocr_observation, {"text": "STOP", "readability": "readable"}, "ocr", "ocr", "text"),
        (asr_observation, {"segments": [{"start": 0.0, "end": 0.5, "text": "hello"}]}, "asr", "audio", "segments"),
        (retrieval_observation, {"hits": [{"id": "hit_1"}]}, "retrieval", "metadata", "hits"),
        (human_observation, {"text": "reviewed"}, "human", "metadata", "text"),
    ],
)
def test_all_input_kinds_preserve_typed_provenance(adapter, raw, expected_type, modality, payload_key) -> None:
    observation = adapter(raw, **context())

    assert isinstance(observation, Observation)
    assert observation.observation_type == expected_type
    assert observation.modality == modality
    assert observation.method.capability_version == "2.3.0"
    assert observation.method.provider_version == "7"
    assert observation.raw_artifact_refs[0].artifact_id == "art_raw"
    assert observation.roi.bbox == [10, 20, 110, 220]
    assert observation.validity.state == "valid"
    assert observation.payload.fields[payload_key] == raw[payload_key]
    locator = observation.timestamps[0].source_frame
    assert locator is not None
    assert locator.presentation_index == 12
    assert locator.decode_index == 15
    assert locator.pts_ticks == 500
    assert locator.seek_measurement_id == "seek_fixture"
    assert locator.frame_artifact_ref == observation.raw_artifact_refs[0]


def test_failed_provider_is_not_adapted_as_successful_empty_observation() -> None:
    observation = ocr_observation(
        {"available": False, "text": "", "reason_code": "backend_unavailable"},
        **context("obs_unavailable"),
    )
    assert observation.validity.state == "invalid"
    assert observation.validity.reason_code == "backend_unavailable"
    assert observation.semantic_status == "failed"
    assert observation.payload.fields["text"] == ""


def test_measurement_adapter_returns_bound_observation_and_measurement() -> None:
    bundle = adapt_measurement_result(
        {"metric": "gap", "value": 0.0, "unit": "px", "validity": "valid"},
        **context("obs_measurement"),
        measurement_id="mea_gap",
        question_id="q_gap",
        targets=[
            {"entity_id": "ent_a", "tracklet_id": "trk_a", "role": "subject"},
            {"entity_id": "ent_b", "tracklet_id": "trk_b", "role": "object"},
        ],
    )
    assert bundle.observation.observation_type == "tool_output"
    assert bundle.observation.payload.fields["output_kind"] == "measurement"
    assert bundle.measurement.observation_id == "obs_measurement"
    assert bundle.measurement.values[0].value == 0.0
    assert bundle.measurement.evidence_ids == ["obs_measurement"]
    assert {target.role for target in bundle.measurement.targets} == {"subject", "object"}

    with pytest.raises(ValidationError, match="subject and one object"):
        adapt_measurement_result(
            {"metric": "gap", "value": 1.0, "unit": "px", "validity": "valid"},
            **context("obs_unbound"),
            measurement_id="mea_unbound",
            question_id="q_gap",
            targets=[{"entity_id": "ent_a", "tracklet_id": "trk_a", "role": "subject"}],
        )


def test_provider_embedded_provenance_is_preserved_without_explicit_overrides() -> None:
    kwargs = context("obs_embedded")
    for key in ("roi", "raw_artifact_refs", "tool_invocation_id", "created_at"):
        kwargs.pop(key)
    raw = {
        "detections": [],
        "roi": ROI,
        "raw_artifact_refs": [ARTIFACT],
        "tool_invocation_id": "call_embedded",
        "created_at": NOW.isoformat(),
    }
    observation = detection_observation(raw, **kwargs)
    assert observation.roi.bbox == ROI["bbox"]
    assert observation.raw_artifact_refs[0].artifact_id == "art_raw"
    assert observation.tool_invocation_id == "call_embedded"
    assert observation.created_at == NOW


def test_actual_time_is_required_instead_of_fabricating_frame_time() -> None:
    kwargs = context("obs_no_time")
    kwargs["timestamps"] = []
    kwargs["source_frames"] = []
    with pytest.raises(ValueError, match="timestamps_required"):
        visual_observation({"answer": "unknown"}, **kwargs)
