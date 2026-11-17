"""Real deterministic object-pair measurement example for 043 T143.

This example computes pixel-box gaps from the caller's actual per-frame pair
locations.  It is intentionally evaluation-only: it does not claim open-vocabulary
perception, continuous action, outcome achievement or production certification.
"""
from __future__ import annotations

import copy
import hashlib
import math
import time
from typing import Any

from ....providers.base import CancellationToken
from ....providers.manifest import ProviderCapability, capability_schemas, make_sidecar_manifest


def example_manifest():
    input_schema, output_schema = capability_schemas(ProviderCapability.INTERACTION_MEASUREMENT)
    input_schema = copy.deepcopy(input_schema)
    input_schema["required"] = [*input_schema["required"], "tracks"]
    input_schema["properties"]["tracks"] = {
        "type": "array",
        "items": {
            "type": "object",
            "additionalProperties": False,
            "required": ["track_id", "source_frame_ref", "bbox"],
            "properties": {
                "track_id": {"type": "string", "minLength": 1},
                "source_frame_ref": {"type": "string", "minLength": 1},
                "bbox": {
                    "type": "array", "minItems": 4, "maxItems": 4,
                    "items": {"type": "number"},
                },
            },
        },
    }
    return make_sidecar_manifest(
        ProviderCapability.INTERACTION_MEASUREMENT,
        provider_id="prv_example_object_pair_gap",
        version="1.0.0-evaluation",
        artifact_ref="providers/examples/object_pair_gap.py",
        digest="sha256:" + hashlib.sha256(b"object-pair-gap-example-v1").hexdigest(),
        status="evaluation_only",
        input_schema=input_schema,
        output_schema=output_schema,
        health_status="ready",
    )


def _gap(left: list[float], right: list[float]) -> float:
    lx0, ly0, lx1, ly1 = left
    rx0, ry0, rx1, ry1 = right
    dx = max(0.0, lx0 - rx1, rx0 - lx1)
    dy = max(0.0, ly0 - ry1, ry0 - ly1)
    value = math.hypot(dx, dy)
    if not math.isfinite(value):
        raise ValueError("invalid_measurement")
    return value


class DeterministicInteractionTransport:
    """A real deterministic algorithm over measured input; not a model/provider claim."""

    is_real = True

    def __init__(self, manifest) -> None:
        self.manifest = manifest
        self.implementation_digest = manifest.implementation.digest

    def health(self) -> dict[str, Any]:
        return {"status": "ready", "reason_code": None, "last_checked_at": None}

    def cancel(self) -> None:
        return None

    def invoke(self, request, *, cancellation: CancellationToken):
        cpu_started = time.process_time()
        wall_started = time.monotonic()
        if cancellation.cancelled:
            raise TimeoutError("cancelled")
        frames = request["arguments"]["actual_input_manifest"]["frames"]
        target = request["arguments"]["target_pair"]
        wanted = {target["left_track_id"], target["right_track_id"]}
        samples = []
        valid_count = 0
        for frame in frames:
            ref = frame["frame_artifact_ref"]["artifact_id"]
            boxes = {
                item["track_id"]: item["bbox"]
                for item in request["arguments"]["tracks"]
                if item["source_frame_ref"] == ref and item["track_id"] in wanted
            }
            if set(boxes) == wanted:
                value = _gap(boxes[target["left_track_id"]], boxes[target["right_track_id"]])
                validity = "valid"
                valid_count += 1
            else:
                value = None
                validity = "unknown"
            samples.append({
                "source_frame_ref": ref,
                "t": frame["normalized_t_s"],
                "value": value,
                "unit": "px",
                "validity": validity,
            })
        times = [frame["normalized_t_s"] for frame in frames]
        refs = [frame["frame_artifact_ref"]["artifact_id"] for frame in frames]
        valid = valid_count > 0
        return {
            "abi_version": "1.0.0",
            "invocation_id": request["invocation_id"],
            "status": "succeeded",
            "output": {
                "synthetic": False,
                "measurements": [{
                    "target_pair": copy.deepcopy(target),
                    "samples": samples,
                    "validity": "valid" if valid else "unknown",
                }],
                "claim_evidence": {},
            },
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
                "roi": {"kind": "full_frame", "coordinate_space": "normalized_xyxy"},
                "semantic_status": "not_applicable",
                "measurement_validity": "valid" if valid else "unknown",
            },
            "validity": {"state": "valid" if valid else "unknown", "reason_code": None},
            "usage": {
                "model_calls": 0,
                "input_tokens": 0,
                "output_tokens": 0,
                "cpu_s": max(0.0, time.process_time() - cpu_started),
                "wall_s": max(0.0, time.monotonic() - wall_started),
                "decoded_frames": len(frames),
                "storage_bytes": 0,
                "media_decode_s": 0.0,
                "unknown_dimensions": [],
            },
            "money": {"amount": None, "currency": None},
            "execution": {
                "kind": "real_sidecar",
                "synthetic": False,
                "request_response_manifest_ref": {
                    "artifact_id": f"request_response_{request['invocation_id']}",
                    "kind": "provider_request_response",
                    "sha256": hashlib.sha256(request["invocation_id"].encode("utf-8")).hexdigest(),
                },
            },
        }


__all__ = ["DeterministicInteractionTransport", "example_manifest"]
