"""043 T143 real object-pair measurement example and positive/negative fixtures."""
from __future__ import annotations

import pytest

from panoptes.capabilities.providers.examples import (
    DeterministicInteractionTransport,
    example_manifest,
)
from panoptes.providers.base import ProviderRequest, ProviderRuntime
from panoptes.providers.builtin import offline_fake_arguments
from panoptes.providers.manifest import ClaimSupportError, ProviderCapability, validate_claim_evidence


def _arguments(tracks: list[dict]) -> dict:
    args = offline_fake_arguments(ProviderCapability.INTERACTION_MEASUREMENT)
    for index, frame in enumerate(args["actual_input_manifest"]["frames"]):
        frame.update({
            "pts_ticks": index,
            "source_start_pts_ticks": 0,
            "pts_time_s": index / 30,
            "clock_source": "decoded_pts",
            "estimated": False,
            "estimation_reason": None,
            "boundary_eligible": True,
        })
    args["actual_input_manifest"]["timing"].update({
        "fps_mode": "cfr",
        "first_pts_ticks": 0,
        "last_pts_ticks": len(args["actual_input_manifest"]["frames"]) - 1,
        "source_start_time_s": 0.0,
        "validity": "valid",
    })
    args["tracks"] = tracks
    return args


def _request(args: dict, key: str) -> ProviderRequest:
    return ProviderRequest(
        invocation_id=f"call_{key}",
        tenant_id="tenant_test",
        user_id="user_test",
        question_id="q_pair",
        arguments=args,
        idempotency_key=key,
        purpose="evaluation",
    )


def _runtime():
    manifest = example_manifest()
    return manifest, ProviderRuntime(manifest, DeterministicInteractionTransport(manifest))


def test_real_pair_measurement_has_actual_values_and_provenance() -> None:
    args = _arguments([
        {"track_id": "offline_track_a", "source_frame_ref": "offline_frame_0", "bbox": [0, 0, 10, 10]},
        {"track_id": "offline_track_b", "source_frame_ref": "offline_frame_0", "bbox": [20, 0, 30, 10]},
        {"track_id": "offline_track_a", "source_frame_ref": "offline_frame_1", "bbox": [0, 0, 10, 10]},
        {"track_id": "offline_track_b", "source_frame_ref": "offline_frame_1", "bbox": [5, 0, 15, 10]},
    ])
    manifest, runtime = _runtime()
    result = runtime.invoke(_request(args, "pair-real-positive"))
    assert result.status == "succeeded"
    samples = result.output["measurements"][0]["samples"]
    assert samples[0]["value"] == 10.0
    assert samples[1]["value"] == 0.0
    assert samples[0]["unit"] == "px"
    assert result.coverage["measurement_validity"] == "valid"
    assert result.provenance["synthetic"] is False
    assert result.provenance["real_call_count"] == 1
    assert result.provenance["request_sha256"]
    assert result.provenance["response_sha256"]
    assert result.provider_attestation()["real_call_count"] == 1
    assert result.certified_eligible is False, "evaluation_only is not production certification"
    with pytest.raises(ClaimSupportError):
        validate_claim_evidence(manifest, "continuous_process", {"measurement_refs": ["mea_1"]})


def test_missing_pair_member_cannot_be_replaced_or_marked_valid() -> None:
    args = _arguments([
        {"track_id": "offline_track_a", "source_frame_ref": "offline_frame_0", "bbox": [0, 0, 10, 10]},
        {"track_id": "offline_track_a", "source_frame_ref": "offline_frame_1", "bbox": [0, 0, 10, 10]},
    ])
    _, runtime = _runtime()
    result = runtime.invoke(_request(args, "pair-real-negative"))
    assert result.status == "succeeded"
    assert all(sample["value"] is None for sample in result.output["measurements"][0]["samples"])
    assert result.coverage["measurement_validity"] == "unknown"
    assert result.validity["state"] == "unknown"


def test_same_pair_and_unverified_source_frames_are_rejected() -> None:
    args = _arguments([])
    args["target_pair"]["right_track_id"] = args["target_pair"]["left_track_id"]
    _, runtime = _runtime()
    with pytest.raises(ValueError, match="target_pair_must_be_distinct"):
        runtime.invoke(_request(args, "pair-same-track"))

    args = _arguments([])
    for frame in args["actual_input_manifest"]["frames"]:
        frame["clock_source"] = "synthesized_unverified"
        frame["estimated"] = True
        frame["estimation_reason"] = {
            "code": "offline_fake",
            "text": {"zh": "离线合成时间", "en": "Synthetic offline time"},
        }
        frame["boundary_eligible"] = False
    with pytest.raises(ValueError, match="real_provider_requires_measured_decoded_source_frames"):
        runtime.invoke(_request(args, "pair-unverified-time"))
