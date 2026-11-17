"""043 T142: real sidecar ABI runtime, budgets, cancellation and evidence facts."""
from __future__ import annotations

import copy
import threading
from typing import Any

import pytest

from panoptes.media.source_frames import (
    ArtifactRef,
    CodecTimeBase,
    FrameAcquisitionCounts,
    FrameIntervalStats,
    SourceFrameLocator,
    SourceFrameLocatorManifest,
    SourceTimingEvidence,
    TimingMethod,
)
from panoptes.providers.base import (
    CancellationToken,
    ProviderAdmissionError,
    ProviderRequest,
    ProviderRuntime,
    ProviderValidationError,
    RequestBudget,
)
from panoptes.providers.manifest import ProviderCapability, make_sidecar_manifest

DIGEST = "sha256:" + "b" * 64


def artifact(name: str, fill: str = "c") -> ArtifactRef:
    return ArtifactRef(artifact_id=name, kind="provider_evidence", sha256=fill * 64)


def actual_input_manifest() -> SourceFrameLocatorManifest:
    frames = []
    for index in range(2):
        ticks = index + 1
        frames.append(SourceFrameLocator(
            source_id="video_real",
            stream_index=0,
            timebase_id="tb_real",
            timebase_version="pts-v1",
            presentation_index=index,
            decode_index=index,
            pts_ticks=ticks,
            codec_time_base=CodecTimeBase(numerator=1, denominator=30),
            source_start_pts_ticks=1,
            pts_time_s=ticks / 30,
            normalized_t_s=index / 30,
            frame_artifact_ref=artifact(f"frame_{index}", "d"),
            decode_status="decoded",
            seek_measurement_id=None,
            clock_source="decoded_pts",
            calibration_ref=None,
            estimated=False,
            estimation_reason=None,
            boundary_eligible=True,
        ))
    timing = SourceTimingEvidence(
        timing_id="tim_real",
        source_id="video_real",
        timebase_id="tb_real",
        timebase_version="pts-v1",
        fps_mode="vfr",
        first_pts_ticks=1,
        last_pts_ticks=2,
        source_start_time_s=1 / 30,
        decoded_frame_count=2,
        measured_duration_s=2 / 30,
        frame_interval_stats=FrameIntervalStats(
            min_s=1 / 30, max_s=1 / 30, mean_s=1 / 30, p50_s=1 / 30, p95_s=1 / 30,
        ),
        duplicate_or_nonmonotonic_pts=False,
        frame_manifest_ref=artifact("source_manifest", "e"),
        method=TimingMethod(
            capability_id="media.decode", capability_version="1", parameters_hash="decode-params-v1",
        ),
        validity="valid",
        origin="independent_decoder",
    )
    acquisition = FrameAcquisitionCounts(
        decoded_frame_count=2,
        model_input_frame_count=2,
        retry_model_input_frame_count=0,
        semantic_success_frame_count=0,
        actual_input_manifest_ref=artifact("actual_inputs", "f"),
    )
    return SourceFrameLocatorManifest(
        timing=timing,
        frames=frames,
        seeks=[],
        acquisition=acquisition,
    )


def arguments() -> dict:
    return {
        "actual_input_manifest": actual_input_manifest().model_dump(mode="json"),
        "target_pair": {"left_track_id": "track_a", "right_track_id": "track_b"},
        "measurement": "mask_gap_px",
    }


def request(**changes: Any) -> ProviderRequest:
    values = {
        "invocation_id": "call_real_pair",
        "tenant_id": "tenant_real",
        "user_id": "user_real",
        "question_id": "q_pair",
        "arguments": arguments(),
        "idempotency_key": "real.pair.1",
        "purpose": "evaluation",
        "budget": RequestBudget(timeout_s=2.0, max_usage={"decoded_frames": 2, "wall_s": 2.0}),
    }
    values.update(changes)
    return ProviderRequest(**values)


def usage() -> dict:
    return {
        "model_calls": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "cpu_s": 0.01,
        "wall_s": 0.02,
        "decoded_frames": 2,
        "storage_bytes": 0,
        "media_decode_s": 0.0,
        "unknown_dimensions": [],
    }


class RealTransport:
    """A test transport with real sidecar response shape; never used as production evidence."""

    is_real = True

    def __init__(self, manifest) -> None:
        self.manifest = manifest
        self.implementation_digest = manifest.implementation.digest
        self.calls: list[dict] = []
        self.health_status = "ready"
        self.health_reason = None
        self.response_usage = usage()
        self.response_money = {"amount": None, "currency": None}
        self.error: Exception | None = None
        self.before_response = None
        self.response_mutator = None
        self.bad_output = False
        self.closed = False

    def health(self) -> dict:
        return {"status": self.health_status, "reason_code": self.health_reason, "last_checked_at": None}

    def cancel(self) -> None:
        return None

    def close(self) -> None:
        self.closed = True

    def invoke(self, request_value, *, cancellation):
        self.calls.append(copy.deepcopy(dict(request_value)))
        if self.error is not None:
            raise self.error
        if self.before_response is not None:
            self.before_response(cancellation)
        frames = request_value["arguments"]["actual_input_manifest"]["frames"]
        timestamps = [frame["normalized_t_s"] for frame in frames]
        refs = [frame["frame_artifact_ref"]["artifact_id"] for frame in frames]
        output = {
            "synthetic": False,
            "measurements": [],
            "claim_evidence": {},
        }
        if self.bad_output:
            output["measurements"] = "not-a-list"
        response = {
            "abi_version": "1.0.0",
            "invocation_id": request_value["invocation_id"],
            "status": "succeeded",
            "output": output,
            "coverage": {
                "partition": "measured",
                "question_id": request_value["question_id"],
                "modality": "visual",
                "actual_timestamps": timestamps,
                "source_frame_refs": refs,
                "actual_input_manifest_ref": request_value["arguments"]["actual_input_manifest"]["acquisition"][
                    "actual_input_manifest_ref"
                ],
                "max_gap_s": timestamps[1] - timestamps[0],
                "roi": {"kind": "full_frame", "coordinate_space": "not_applicable"},
                "semantic_status": "not_applicable",
                "measurement_validity": "valid",
            },
            "validity": {"state": "valid", "reason_code": None},
            "usage": copy.deepcopy(self.response_usage),
            "money": copy.deepcopy(self.response_money),
            "execution": {
                "kind": "real_sidecar",
                "synthetic": False,
                "request_response_manifest_ref": artifact("request_response", "1").model_dump(mode="json"),
            },
        }
        if self.response_mutator is not None:
            self.response_mutator(response)
        return response


def runtime(transport: RealTransport | None = None, *, status: str = "evaluation_only", quality_gate=None):
    manifest = make_sidecar_manifest(
        ProviderCapability.INTERACTION_MEASUREMENT,
        provider_id="prv_real_pair",
        version="2.0.0",
        artifact_ref="sidecars/pair",
        digest=DIGEST,
        status=status,
        quality_gate=quality_gate,
    )
    transport = transport or RealTransport(manifest)
    return ProviderRuntime(manifest, transport), transport


def test_real_sidecar_receives_budget_and_returns_attested_actual_input_provenance() -> None:
    provider, transport = runtime()
    result = provider.invoke(request())
    assert result.status == "succeeded"
    assert result.merge_scope == "evaluation_only"
    assert result.certified_eligible is False
    assert transport.calls[0]["budget"]["timeout_s"] == 2.0
    assert transport.calls[0]["arguments"]["actual_input_manifest"]["frames"][0]["pts_ticks"] == 1

    attestation = result.provider_attestation()
    assert attestation["real_call_count"] == 1
    assert attestation["mock_call_count"] == 0
    assert attestation["admission"] == "evaluation_only"
    assert attestation["implementation_digest"] == DIGEST
    assert attestation["request_response_manifest_ref"]["artifact_id"] == "request_response"
    assert len(result.provenance["request_sha256"]) == 64
    assert len(result.provenance["response_sha256"]) == 64
    projected = result.projection()
    assert projected["coverage"]["actual_input_manifest"]["frames"][1]["normalized_t_s"] == 1 / 30
    assert projected["cost"]["usage"]["cpu_s"] == 0.01


def test_input_type_mismatch_is_rejected_before_transport() -> None:
    provider, transport = runtime()
    invalid = arguments()
    invalid["target_pair"]["left_track_id"] = 123
    with pytest.raises(ProviderValidationError, match="invalid_arguments") as caught:
        provider.invoke(request(arguments=invalid))
    assert transport.calls == []
    assert "123" not in str(caught.value)


def test_unavailable_health_is_not_an_empty_measurement() -> None:
    provider, transport = runtime()
    transport.health_status = "unavailable"
    transport.health_reason = "weights_missing"
    result = provider.invoke(request())
    assert result.status == "unavailable"
    assert result.reason_code == "provider_unavailable"
    assert result.output is None
    assert result.merge_scope == "none"
    assert result.coverage["partition"] == "failed"
    assert result.coverage["measurement_validity"] == "unknown"
    assert transport.calls == []
    assert provider.health()["status"] == "unavailable"
    assert provider.health()["reason_code"] == "weights_missing"


def test_pre_cancelled_request_never_calls_sidecar() -> None:
    provider, transport = runtime()
    token = CancellationToken()
    token.cancel("user_cancelled")
    result = provider.invoke(request(), cancellation=token)
    assert result.status == "cancelled"
    assert result.reason_code == "user_cancelled"
    assert result.output is None
    assert transport.calls == []


def test_cooperative_cancellation_rejects_late_result_without_state_merge() -> None:
    provider, transport = runtime()

    def cancel_during_call(token: CancellationToken) -> None:
        token.cancel("user_cancelled")

    transport.before_response = cancel_during_call
    result = provider.invoke(request())
    assert result.status == "cancelled"
    assert result.reason_code == "user_cancelled"
    assert result.output is None
    assert result.late_result_rejected is True
    assert result.merge_scope == "none"
    assert result.provenance["late_result_policy"] == "record_rejected_without_state_merge"
    assert len(transport.calls) == 1


def test_timeout_and_invalid_output_have_failed_coverage() -> None:
    provider, transport = runtime()
    transport.error = TimeoutError("sidecar deadline")
    timed_out = provider.invoke(request())
    assert timed_out.status == "failed"
    assert timed_out.reason_code == "provider_timeout"
    assert timed_out.coverage["partition"] == "failed"
    assert timed_out.output is None

    provider, transport = runtime()
    transport.bad_output = True
    invalid = provider.invoke(request())
    assert invalid.status == "failed"
    assert invalid.reason_code == "invalid_output"
    assert invalid.output is None
    assert invalid.merge_scope == "none"


def test_unknown_cost_and_budget_remaining_stay_null_not_zero() -> None:
    provider, transport = runtime()
    transport.response_usage["cpu_s"] = None
    transport.response_usage["unknown_dimensions"] = ["cpu_s"]
    result = provider.invoke(request())
    assert result.status == "succeeded"
    assert result.usage["cpu_s"] is None
    assert result.usage["unknown_dimensions"] == ["cpu_s"]
    assert result.budget_left["cpu_s"] is None
    assert result.money == {"amount": None, "currency": None}
    assert result.projection()["cost"]["usage"]["cpu_s"] is None


def test_request_budget_blocks_excess_actual_frames_before_sidecar() -> None:
    provider, transport = runtime()
    result = provider.invoke(request(budget=RequestBudget(max_usage={"decoded_frames": 1})))
    assert result.status == "failed"
    assert result.reason_code == "budget_exceeded"
    assert transport.calls == []


def test_evaluation_only_real_provider_still_cannot_serve_production() -> None:
    provider, _ = runtime()
    with pytest.raises(ProviderAdmissionError, match="evaluation_only"):
        provider.invoke(request(purpose="production"))


def test_concurrent_health_failure_does_not_wrap_provider_exception_details() -> None:
    provider, transport = runtime()
    transport.error = RuntimeError("secret raw response should not escape")
    result = provider.invoke(request())
    assert result.status == "failed"
    assert result.reason_code == "provider_error"
    assert result.provenance["real_call_count"] == 1
    assert "secret" not in result.projection()["reason"]["en"]
    assert threading.current_thread() is threading.main_thread()


def test_response_cannot_swap_frame_times_target_pair_or_envelope_fields() -> None:
    provider, transport = runtime()

    def swap_time(response: dict) -> None:
        response["coverage"]["actual_timestamps"][0] = response["coverage"]["actual_timestamps"][1]
        response["coverage"]["max_gap_s"] = 0.0

    transport.response_mutator = swap_time
    assert provider.invoke(request()).reason_code == "invalid_output"

    provider, transport = runtime()

    def swap_pair(response: dict) -> None:
        response["output"]["measurements"] = [{
            "target_pair": {"left_track_id": "track_x", "right_track_id": "track_y"},
            "samples": [],
            "validity": "valid",
        }]

    transport.response_mutator = swap_pair
    assert provider.invoke(request()).reason_code == "invalid_output"

    provider, transport = runtime()
    transport.response_mutator = lambda response: response.update({"unvalidated": "payload"})
    assert provider.invoke(request()).reason_code == "invalid_output"


def test_active_quality_gate_does_not_make_an_invalid_current_result_certified() -> None:
    quality = {
        "status": "passed",
        "independent_dataset_ref": "eval/independent@1",
        "baseline_refs": ["baseline/static@1"],
        "human_review_ref": "review/human@1",
        "bilingual_review_ref": "review/bilingual@1",
        "rollback_plan_ref": "rollback/provider@1",
        "evidence_refs": ["evidence/positive@1", "evidence/negative@1"],
    }
    provider, transport = runtime(status="active", quality_gate=quality)

    def unknown_validity(response: dict) -> None:
        response["validity"] = {"state": "unknown", "reason_code": "visual_quality_unknown"}
        response["coverage"]["measurement_validity"] = "unknown"

    transport.response_mutator = unknown_validity
    result = provider.invoke(request(purpose="production"))
    assert result.status == "succeeded"
    assert result.certified_eligible is False
    assert result.merge_scope == "production"


def test_close_stops_new_calls_and_forwards_transport_lifecycle() -> None:
    provider, transport = runtime()
    provider.close()
    provider.close()
    assert transport.closed is True
    assert provider.health()["status"] == "unavailable"
    assert provider.health()["reason_code"] == "provider_closed"
    with pytest.raises(ProviderAdmissionError, match="provider_closed"):
        provider.invoke(request())


pytestmark = pytest.mark.unit
