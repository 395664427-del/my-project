"""Built-in capability gaps and explicitly evaluation-only offline fakes.

No real referring/open-vocabulary, cross-frame association, object-pair
interaction or visual-quality weights are bundled in this repository.  The
 default registry therefore returns four structured gaps.  ``offline_fake_*``
helpers exist only to exercise the Provider ABI in offline evaluation; they are
not registered as production providers and their outputs are synthetic.
"""
from __future__ import annotations

import copy
import hashlib
from typing import Any

from ..media.source_frames import (
    ArtifactRef,
    CodecTimeBase,
    FrameAcquisitionCounts,
    FrameIntervalStats,
    SourceFrameLocator,
    SourceFrameLocatorManifest,
    SourceFrameReason,
    SourceTimingEvidence,
    TimingMethod,
)
from .base import (
    CancellationToken,
    ProviderRegistry,
    ProviderRuntime,
    capability_gap,
)
from .manifest import (
    ProviderCapability,
    ProviderManifest,
    make_sidecar_manifest,
)


def _artifact(name: str, fill: str) -> ArtifactRef:
    return ArtifactRef(artifact_id=name, kind="offline_fake_artifact", sha256=fill * 64)


def _fake_input_manifest() -> SourceFrameLocatorManifest:
    """Synthetic, explicitly unverified timing for ABI evaluation only."""

    frames = []
    for index in range(2):
        frames.append(SourceFrameLocator(
            source_id="offline_fake_source",
            stream_index=0,
            timebase_id="offline_fake_timebase",
            timebase_version="synthetic-v1",
            presentation_index=index,
            decode_index=index,
            pts_ticks=None,
            codec_time_base=CodecTimeBase(numerator=1, denominator=30),
            source_start_pts_ticks=None,
            pts_time_s=None,
            normalized_t_s=index / 30,
            frame_artifact_ref=_artifact(f"offline_frame_{index}", "2"),
            decode_status="decoded",
            seek_measurement_id=None,
            clock_source="synthesized_unverified",
            calibration_ref=None,
            estimated=True,
            estimation_reason=SourceFrameReason(
                code="offline_fake",
                text={
                    "zh": "离线 ABI fake 的合成时间，不可用于真实边界。",
                    "en": "Synthetic ABI-fake time; not valid for real boundaries.",
                },
            ),
            boundary_eligible=False,
        ))
    timing = SourceTimingEvidence(
        timing_id="tim_offline_fake",
        source_id="offline_fake_source",
        timebase_id="offline_fake_timebase",
        timebase_version="synthetic-v1",
        fps_mode="unknown",
        first_pts_ticks=None,
        last_pts_ticks=None,
        source_start_time_s=None,
        decoded_frame_count=2,
        measured_duration_s=2 / 30,
        frame_interval_stats=FrameIntervalStats(
            min_s=1 / 30, max_s=1 / 30, mean_s=1 / 30, p50_s=1 / 30, p95_s=1 / 30,
        ),
        duplicate_or_nonmonotonic_pts=False,
        frame_manifest_ref=_artifact("offline_source_manifest", "3"),
        method=TimingMethod(
            capability_id="offline.fake", capability_version="1", parameters_hash="offline-fake-v1",
        ),
        validity="unknown",
        origin="current_attempt",
    )
    acquisition = FrameAcquisitionCounts(
        decoded_frame_count=2,
        model_input_frame_count=2,
        retry_model_input_frame_count=0,
        semantic_success_frame_count=2,
        actual_input_manifest_ref=_artifact("offline_actual_inputs", "4"),
    )
    return SourceFrameLocatorManifest(
        timing=timing,
        frames=frames,
        seeks=[],
        acquisition=acquisition,
    )


def offline_fake_arguments(capability: ProviderCapability | str) -> dict[str, Any]:
    """Return fresh synthetic arguments for one typed offline-fake invocation."""

    item = ProviderCapability(capability)
    arguments: dict[str, Any] = {
        "actual_input_manifest": _fake_input_manifest().model_dump(mode="json"),
    }
    if item == ProviderCapability.REFERRING_OPEN_VOCABULARY:
        arguments["query"] = "synthetic referring target"
    elif item == ProviderCapability.CROSS_FRAME_ASSOCIATION:
        arguments["tracklets"] = [
            {"tracklet_id": "offline_tracklet_a", "source_frame_refs": ["offline_frame_0"]},
            {"tracklet_id": "offline_tracklet_b", "source_frame_refs": ["offline_frame_1"]},
        ]
    elif item == ProviderCapability.INTERACTION_MEASUREMENT:
        arguments.update({
            "target_pair": {"left_track_id": "offline_track_a", "right_track_id": "offline_track_b"},
            "measurement": "synthetic_pair_distance",
        })
    return arguments


def _fake_manifest(capability: ProviderCapability) -> ProviderManifest:
    digest = "sha256:" + hashlib.sha256(f"offline-fake:{capability.value}:1".encode()).hexdigest()
    manifest = make_sidecar_manifest(
        capability,
        provider_id=f"prv_offline_fake_{capability.value}",
        version="0.0.0-offline-fake",
        artifact_ref=f"offline-fake://{capability.value}",
        digest=digest,
        status="evaluation_only",
        health_status="ready",
    )
    payload = manifest.to_dict()
    payload["implementation"].update({
        "kind": "builtin",
        "entrypoint": "panoptes.providers.builtin:OfflineFakeTransport",
        "runtime": "python-offline-fake-evaluation-only",
    })
    return ProviderManifest.model_validate(payload)


class OfflineFakeTransport:
    """Deterministic synthetic transport; never a real Provider attestation."""

    is_real = False

    def __init__(self, manifest: ProviderManifest):
        self.manifest = manifest
        self.implementation_digest = manifest.implementation.digest

    def health(self) -> dict[str, Any]:
        return {"status": "ready", "reason_code": None, "last_checked_at": None}

    def cancel(self) -> None:
        return None

    def invoke(self, request, *, cancellation: CancellationToken):
        capability = next(item for item in ProviderCapability if item.capability_id == request["capability_id"])
        frames = request["arguments"]["actual_input_manifest"]["frames"]
        times = [frame["normalized_t_s"] for frame in frames]
        refs = [frame["frame_artifact_ref"]["artifact_id"] for frame in frames]
        output: dict[str, Any] = {"synthetic": True, "claim_evidence": {}}
        if capability == ProviderCapability.REFERRING_OPEN_VOCABULARY:
            output["instances"] = [{
                "entity_id": "offline_synthetic_entity",
                "query": request["arguments"]["query"],
                "source_frame_refs": [refs[0]],
                "localization": {"bbox": [0, 0, 10, 10], "coordinate_space": "synthetic"},
            }]
        elif capability == ProviderCapability.CROSS_FRAME_ASSOCIATION:
            output["tracklets"] = [{
                "association_id": "offline_synthetic_association",
                "source_tracklet_ids": [item["tracklet_id"] for item in request["arguments"]["tracklets"]],
                "source_frame_refs": refs,
                "association_kind": "candidate",
                "real_world_identity": None,
            }]
        elif capability == ProviderCapability.INTERACTION_MEASUREMENT:
            output["measurements"] = [{
                "target_pair": copy.deepcopy(request["arguments"]["target_pair"]),
                "samples": [
                    {
                        "source_frame_ref": ref, "t": t, "value": None,
                        "unit": "synthetic_unit", "validity": "unknown",
                    }
                    for ref, t in zip(refs, times, strict=True)
                ],
                "validity": "unknown",
            }]
        else:
            output["quality"] = [
                {
                    "source_frame_ref": ref, "visibility": "unknown",
                    "occlusion_ratio": None, "blur_score": None, "validity": "unknown",
                }
                for ref in refs
            ]
        return {
            "abi_version": "1.0.0",
            "invocation_id": request["invocation_id"],
            "status": "succeeded",
            "output": output,
            "coverage": {
                "partition": self.manifest.coverage_semantics.partition,
                "question_id": request["question_id"],
                "modality": "visual",
                "actual_timestamps": times,
                "source_frame_refs": refs,
                "actual_input_manifest_ref": request["arguments"]["actual_input_manifest"]["acquisition"][
                    "actual_input_manifest_ref"
                ],
                "max_gap_s": max((right - left for left, right in zip(times, times[1:], strict=False)), default=0.0),
                "roi": (
                    {"kind": "full_frame", "coordinate_space": "synthetic"}
                    if self.manifest.coverage_semantics.roi_policy == "required" else None
                ),
                "semantic_status": "not_applicable",
                "measurement_validity": "unknown",
            },
            "validity": {"state": "unknown", "reason_code": "offline_fake"},
            "usage": {
                "model_calls": 0,
                "input_tokens": 0,
                "output_tokens": 0,
                "cpu_s": 0.001,
                "wall_s": 0.001,
                "decoded_frames": len(frames),
                "storage_bytes": 0,
                "media_decode_s": 0.0,
                "unknown_dimensions": [],
            },
            "money": {"amount": None, "currency": None},
            "execution": {
                "kind": "offline_fake",
                "synthetic": True,
                "request_response_manifest_ref": _artifact("offline_request_response", "5").model_dump(mode="json"),
            },
        }


class OfflineFakeProvider(ProviderRuntime):
    def __init__(self, capability: ProviderCapability | str):
        manifest = _fake_manifest(ProviderCapability(capability))
        super().__init__(manifest, OfflineFakeTransport(manifest))


def offline_fake_provider(capability: ProviderCapability | str) -> OfflineFakeProvider:
    return OfflineFakeProvider(capability)


def builtin_registry(*, include_evaluation_fakes: bool = False) -> ProviderRegistry:
    """Return real deployments or explicit gaps; never silently promote a fake."""

    registry = ProviderRegistry()
    gaps = [capability_gap(capability) for capability in ProviderCapability]
    for gap in gaps:
        registry.register_gap(gap)
    if include_evaluation_fakes:
        for capability in ProviderCapability:
            provider = offline_fake_provider(capability)
            registry.register(provider.manifest, provider)
        # Keep gaps for production projection: an evaluation fake is not active.
        for gap in gaps:
            registry.register_gap(gap)
    return registry


__all__ = [
    "OfflineFakeProvider",
    "OfflineFakeTransport",
    "builtin_registry",
    "offline_fake_arguments",
    "offline_fake_provider",
]
