"""Registered simple/ablation baselines and fail-closed guards for 043 (T036).

All inputs are synthetic metadata or caller-supplied offline observations.  No
function in this module opens media, reads a platform catalog, or calls a model.
``dense_full_clip`` has two linked artifacts:

* the unchanged ``evaluation-input-manifest.schema.json`` document, containing
  actual first-pass model-input source frames;
* a retry sidecar, containing every additional attempt and its own measured
  source frames/request-response references.

Keeping retries outside the frozen JSON contract avoids both schema drift and
silently treating decoded frames, retried frames, or semantic successes as the
same quantity.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from types import MappingProxyType
from typing import Any, Iterable, Literal, Mapping

from jsonschema import Draft202012Validator

from panoptes.media.source_frames import SourceFrameLocator

from .independence import audit_history_manifest
from .run import sha256_json
from .schema import (
    FRESH_FORBIDDEN_ARTIFACTS,
    ArtifactRef,
    DenseInputAttestation,
    Window,
)

ProtocolMode = Literal["fresh_independent", "longitudinal_memory", "non_independent_regression"]
PayloadProfile = Literal["standard", "narrative"]
BatchMode = Literal["once", "fixed_batch"]

PAYLOAD_LIMITS: dict[str, int] = {"standard": 45, "narrative": 90}
FRESH_BASELINE_IDS = (
    "single_frame",
    "uniform_frames",
    "fixed_window_pipeline",
    "dense_full_clip",
    "no_index",
    "no_verifier",
)
BASELINE_IDS = (*FRESH_BASELINE_IDS[:4], "no_memory", *FRESH_BASELINE_IDS[4:])
MEMORY_STORES = (
    "working_set",
    "entity_timelines",
    "instance_ledgers",
    "hypotheses",
    "evidence_units",
    "summaries",
    "negative_memory",
    "derived_indexes",
    "semantic_cache",
)
_DYNAMIC_TOOLS = {
    "dynamic_focus",
    "adaptive_scan",
    "dense_frames",
    "zoom",
    "roi_focus",
    "refine_window",
    "evidence_driven_focus",
}
_INDEX_TOOLS = {
    "read_index",
    "query_index",
    "index_lookup",
    "read_catalog",
    "catalog_lookup",
    "search_catalog",
    "lookup_evidence_unit",
    "retrieve_indexed_evidence",
}
_CONTENT_VERIFIER_TOOLS = {"verify_content", "content_verifier", "review_content", "content_review"}
_INDEX_ARTIFACTS = {"preexisting_index", "current_attempt_index", "evidence_unit"}
_HISTORY_ARTIFACTS = {
    "answer_like_memory",
    "entity_timeline",
    "instance_ledger",
    "platform_report",
    "task_answer",
    "human_review_witness",
    "preexisting_observation",
    "preexisting_measurement",
    "preexisting_semantic",
}
_CONTRACT_PATH = (
    Path(__file__).resolve().parents[4]
    / "specs/043-unified-investigation-session/contracts/evaluation-input-manifest.schema.json"
)


@dataclass(frozen=True)
class BaselineSpec:
    arm_id: str
    arm_class: Literal["simple_baseline", "ablation"]
    protocols: tuple[ProtocolMode, ...]
    selection_policy: str
    controlled_max: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "arm_id": self.arm_id,
            "arm_class": self.arm_class,
            "protocol_modes": list(self.protocols),
            "selection_policy": self.selection_policy,
            "eligible_for_controlled_uplift": self.controlled_max,
        }


def _spec(
    arm_id: str,
    arm_class: Literal["simple_baseline", "ablation"],
    protocols: tuple[ProtocolMode, ...],
    selection_policy: str,
    controlled: bool,
) -> BaselineSpec:
    return BaselineSpec(arm_id, arm_class, protocols, selection_policy, controlled)


_SPECS = {
    "single_frame": _spec(
        "single_frame", "simple_baseline", ("fresh_independent", "non_independent_regression"),
        "exactly_one_evidence_frame", True,
    ),
    "uniform_frames": _spec(
        "uniform_frames", "simple_baseline", ("fresh_independent", "non_independent_regression"),
        "frozen_uniform_frames_no_dynamic_focus", True,
    ),
    "fixed_window_pipeline": _spec(
        "fixed_window_pipeline", "simple_baseline", ("fresh_independent", "non_independent_regression"),
        "frozen_windows_or_fixed_tool_path", True,
    ),
    "dense_full_clip": _spec(
        "dense_full_clip", "simple_baseline", ("fresh_independent", "non_independent_regression"),
        "frozen_fixed_density_full_scope_once_or_fixed_batches", True,
    ),
    "no_memory": _spec(
        "no_memory", "ablation", ("longitudinal_memory",),
        "longitudinal_only_all_cross_turn_stores_cleared", False,
    ),
    "no_index": _spec(
        "no_index", "ablation", ("fresh_independent", "non_independent_regression"),
        "preexisting_and_current_catalog_index_disabled", True,
    ),
    "no_verifier": _spec(
        "no_verifier", "ablation", ("fresh_independent", "non_independent_regression"),
        "content_review_only_disabled_formal_and_reasoning_retained", True,
    ),
}
BASELINE_REGISTRY: Mapping[str, BaselineSpec] = MappingProxyType(_SPECS)


@dataclass(frozen=True)
class DenseInputAudit:
    valid: bool
    issues: tuple[str, ...] = ()
    totals: dict[str, int] = field(default_factory=dict)
    max_gap_by_call: dict[str, float] = field(default_factory=dict)
    retry_totals_by_call: dict[str, dict[str, int]] = field(default_factory=dict)
    inter_batch_gap_by_call: dict[str, float] = field(default_factory=dict)


@dataclass(frozen=True)
class BaselineAudit:
    arm_id: str
    protocol_mode: str
    valid: bool
    comparison_group: str
    issues: tuple[str, ...] = ()
    details: dict[str, Any] = field(default_factory=dict)

    def require_valid(self) -> None:
        if not self.valid:
            raise BaselineConfigurationError(self.issues)


class BaselineConfigurationError(ValueError):
    def __init__(self, issues: Iterable[str]) -> None:
        self.issues = tuple(issues)
        super().__init__("invalid baseline configuration: " + ", ".join(self.issues))


@lru_cache(maxsize=1)
def _dense_schema_validator() -> Draft202012Validator:
    return Draft202012Validator(json.loads(_CONTRACT_PATH.read_text(encoding="utf-8")))


def registered_baselines() -> tuple[BaselineSpec, ...]:
    return tuple(BASELINE_REGISTRY[arm_id] for arm_id in BASELINE_IDS)


def baseline_config(arm_id: str) -> dict[str, Any]:
    if arm_id not in BASELINE_REGISTRY:
        raise ValueError(f"unknown baseline arm: {arm_id}")
    return BASELINE_REGISTRY[arm_id].to_dict()


def eligible_arm_ids(
    protocol_mode: ProtocolMode,
    *,
    include_unified: bool = False,
    comparison_group: Literal["controlled", "provider", "all"] = "controlled",
) -> tuple[str, ...]:
    """Protocol registry; real Provider is always a separate comparison group."""

    if comparison_group == "provider":
        if protocol_mode != "non_independent_regression":
            return ()
        return ("provider_real",)
    arms = [arm_id for arm_id in BASELINE_IDS if protocol_mode in BASELINE_REGISTRY[arm_id].protocols]
    if comparison_group == "controlled":
        arms = [arm_id for arm_id in arms if arm_id != "no_memory" or protocol_mode == "longitudinal_memory"]
    if include_unified:
        arms.insert(0, "unified")
    return tuple(arms)


def provider_comparison_group() -> dict[str, Any]:
    return {
        "comparison_group_id": "provider_real_separate",
        "arm_ids": ["provider_real"],
        "protocol_mode": "non_independent_regression",
        "eligible_for_controlled_max": False,
        "real_provider_attestation_required": True,
    }


def strongest_controlled_baseline(scores: Mapping[str, float]) -> tuple[str, float]:
    """Select only the six pre-registered fresh baselines; never cherry-pick a missing arm."""

    missing = [arm_id for arm_id in FRESH_BASELINE_IDS if arm_id not in scores]
    if missing:
        raise ValueError(f"controlled comparison is missing required arms: {missing}")
    for arm_id in FRESH_BASELINE_IDS:
        value = scores[arm_id]
        if type(value) not in {int, float} or not math.isfinite(value):
            raise ValueError(f"controlled score for {arm_id} is unknown or invalid")
    arm_id = max(FRESH_BASELINE_IDS, key=lambda item: (scores[item], -FRESH_BASELINE_IDS.index(item)))
    return arm_id, float(scores[arm_id])


def _is_number(value: Any) -> bool:
    return type(value) in {int, float} and math.isfinite(value)


def _nonnegative(value: Any) -> bool:
    return _is_number(value) and value >= 0


def _dynamic_call(call: Mapping[str, Any]) -> bool:
    tool_id = str(call.get("tool_id", call.get("name", call.get("tool", ""))))
    kind = str(call.get("kind", ""))
    return call.get("dynamic_focus") is True or tool_id in _DYNAMIC_TOOLS or kind in {
        "dynamic_focus", "roi_focus", "evidence_driven_focus",
    }


def _index_call(call: Mapping[str, Any]) -> bool:
    tool_id = str(call.get("tool_id", call.get("name", call.get("tool", ""))))
    kind = str(call.get("kind", ""))
    return (
        tool_id in _INDEX_TOOLS
        or tool_id.startswith(("index.", "catalog."))
        or kind in {"index", "catalog", "index_read", "catalog_read", "indexed_evidence"}
    )


def _content_verifier_call(call: Mapping[str, Any]) -> bool:
    tool_id = str(call.get("tool_id", call.get("name", call.get("tool", ""))))
    return tool_id in _CONTENT_VERIFIER_TOOLS or call.get("kind") == "content_verification"


def guard_tool_call(
    arm_id: str,
    call: Mapping[str, Any],
    *,
    protocol_mode: ProtocolMode = "fresh_independent",
) -> tuple[str, ...]:
    """Preflight tool guard; callers must reject the call when issues are returned."""

    if arm_id not in BASELINE_REGISTRY:
        return ("unknown_baseline_arm",)
    issues: list[str] = []
    if protocol_mode not in BASELINE_REGISTRY[arm_id].protocols:
        issues.append("baseline_protocol_ineligible")
    if arm_id in {"uniform_frames", "dense_full_clip"} and _dynamic_call(call):
        issues.append("dynamic_focus_forbidden")
    if arm_id in {"uniform_frames", "dense_full_clip", "no_index"} and _index_call(call):
        issues.append("index_or_catalog_read_forbidden")
    if arm_id == "no_verifier" and _content_verifier_call(call):
        issues.append("content_verifier_must_be_disabled")
    frames = call.get("source_frames", call.get("evidence_frame_ids", []))
    profile = call.get("payload_profile")
    if profile in PAYLOAD_LIMITS and isinstance(frames, (list, tuple)):
        if len(frames) > PAYLOAD_LIMITS[profile]:
            issues.append(f"payload_over_{PAYLOAD_LIMITS[profile]}_frames")
    return tuple(issues)


class ToolBudgetGuard:
    """Pre-call projection guard; unknown limits cannot authorize positive new work."""

    def __init__(self, limits: Mapping[str, Any]) -> None:
        self.limits = dict(limits)

    def check_call(
        self,
        call: Mapping[str, Any],
        *,
        used: Mapping[str, Any] | None = None,
        projected: Mapping[str, Any] | None = None,
    ) -> None:
        issues: list[str] = []
        current = dict(used or {})
        additional = dict(projected or {})
        for dimension, increment in additional.items():
            if not _nonnegative(increment):
                if increment is not None:
                    issues.append(f"projected_{dimension}_unknown")
                continue
            limit = self.limits.get(dimension)
            used_value = current.get(dimension, 0)
            if not _nonnegative(limit) or not _nonnegative(used_value):
                if increment > 0:
                    issues.append(f"budget_{dimension}_unknown")
                continue
            if used_value + increment > limit:
                issues.append(f"budget_{dimension}_exceeded")
        frames = call.get("source_frames", call.get("evidence_frame_ids", []))
        if isinstance(frames, (list, tuple)) and frames:
            limit = self.limits.get("model_input_frames_per_call")
            if not _nonnegative(limit) or len(frames) > limit:
                issues.append("model_input_frames_per_call_exceeded_or_unknown")
        if issues:
            raise BaselineConfigurationError(issues)


def _window_data(value: Mapping[str, Any]) -> dict[str, Any]:
    return Window.model_validate(value).model_dump(mode="json")


def _source_frames(values: Iterable[Any]) -> list[SourceFrameLocator]:
    return [value if isinstance(value, SourceFrameLocator) else SourceFrameLocator.model_validate(value) for value in values]


def _measured_frame(frame: SourceFrameLocator) -> bool:
    return (
        frame.decode_status == "decoded"
        and frame.frame_artifact_ref is not None
        and frame.normalized_t_s is not None
        and frame.clock_source in {"decoded_pts", "packet_pts", "verified_cfr"}
    )


def dense_max_gap(window: Mapping[str, Any], source_frames: Iterable[Any]) -> float:
    """Recompute first/adjacent/last gaps from measured normalized source time."""

    scope = Window.model_validate(window)
    frames = _source_frames(source_frames)
    if not frames:
        raise ValueError("max gap requires actual model-input source frames")
    timestamps = [frame.normalized_t_s for frame in frames]
    if any(value is None for value in timestamps):
        raise ValueError("max gap requires measured normalized timestamps")
    times = [float(value) for value in timestamps if value is not None]
    gaps = [max(0.0, times[0] - scope.t_start), max(0.0, scope.t_end - times[-1])]
    gaps.extend(right - left for left, right in zip(times, times[1:], strict=False))
    return max(gaps, default=0.0)


def _frame_key(frame: Mapping[str, Any] | SourceFrameLocator) -> str:
    data = frame.model_dump(mode="json") if isinstance(frame, SourceFrameLocator) else frame
    return f"{data.get('source_id')}:{data.get('presentation_index')}:{data.get('pts_ticks')}"


def _plan_digest(plan: Mapping[str, Any]) -> str:
    value = dict(plan)
    value.pop("plan_sha256", None)
    return sha256_json(value)


def _density_grid_issues(scope: Mapping[str, Any], density_fps: Any, frames: list[SourceFrameLocator]) -> list[str]:
    """Verify a scope-start anchored fixed grid; nearest measured frames may jitter by half a step."""

    if not _is_number(density_fps) or density_fps <= 0:
        return ["density_fps_must_be_positive"]
    duration = float(scope["t_end"]) - float(scope["t_start"])
    expected_count = max(1, math.ceil(duration * density_fps - 1e-12))
    if len(frames) != expected_count:
        return [f"fixed_density_requires_{expected_count}_frames_got_{len(frames)}"]
    tolerance = 0.5 / density_fps + 1e-6
    issues: list[str] = []
    for index, frame in enumerate(frames):
        target = float(scope["t_start"]) + index / density_fps
        timestamp = frame.normalized_t_s
        if timestamp is None or abs(timestamp - target) > tolerance:
            issues.append(f"fixed_density_frame_{index}_is_not_nearest_to_target_{target:.9f}")
    return issues


def freeze_baseline_plan(
    arm_id: Literal["single_frame", "uniform_frames", "fixed_window_pipeline"],
    *,
    frame_keys: Iterable[str] = (),
    path: Iterable[str] = (),
    windows: Iterable[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    """Freeze simple-baseline inputs/path before evidence can influence execution."""

    if arm_id not in {"single_frame", "uniform_frames", "fixed_window_pipeline"}:
        raise ValueError("simple frozen plans support single/uniform/fixed-window arms")
    frames = list(frame_keys)
    tool_path = list(path)
    if arm_id == "single_frame" and len(frames) != 1:
        raise ValueError("single_frame frozen plan requires exactly one frame key")
    if arm_id == "uniform_frames" and not frames:
        raise ValueError("uniform frozen plan requires explicit frame keys")
    if arm_id == "fixed_window_pipeline" and not tool_path:
        raise ValueError("fixed-window frozen plan requires an explicit tool path")
    plan: dict[str, Any] = {
        "schema_version": "043-simple-baseline-plan@1",
        "arm_id": arm_id,
        "selection_policy": "uniform" if arm_id == "uniform_frames" else arm_id,
        "dynamic_focus": False,
        "frame_keys": frames,
        "path": tool_path,
        "windows": [_window_data(window) for window in windows],
    }
    plan["plan_sha256"] = _plan_digest(plan)
    return plan


def freeze_dense_plan(
    *,
    attempt_id: str,
    model_snapshot_id: str,
    scope: Mapping[str, Any],
    source_frames: Iterable[Any],
    density_fps: float,
    batch_mode: BatchMode,
    payload_profile: PayloadProfile = "standard",
    selection_policy_ref: str | None = None,
) -> dict[str, Any]:
    """Freeze fixed-density inputs and contiguous batches before any semantic result."""

    if not attempt_id or not model_snapshot_id:
        raise ValueError("attempt_id and model_snapshot_id are required")
    if not _is_number(density_fps) or density_fps <= 0:
        raise ValueError("density_fps must be positive")
    window = _window_data(scope)
    frames = _source_frames(source_frames)
    if not frames:
        raise ValueError("dense plan requires measured source frames")
    if len({_frame_key(frame) for frame in frames}) != len(frames):
        raise ValueError("dense plan source frames must be unique")
    if len({frame.source_id for frame in frames}) != 1:
        raise ValueError("dense plan requires exactly one source")
    previous_index = -1
    previous_time = -math.inf
    for frame in frames:
        if not _measured_frame(frame):
            raise ValueError("dense model inputs require decoded measured/verified-CFR frames")
        if frame.presentation_index <= previous_index:
            raise ValueError("dense frames must be in strictly increasing presentation order")
        timestamp = frame.normalized_t_s
        if timestamp is None or not window["t_start"] <= timestamp < window["t_end"] or timestamp <= previous_time:
            raise ValueError("dense frames must have increasing measured timestamps inside full scope")
        if frame.timebase_id != window["timebase_id"] or frame.timebase_version != window["timebase_version"]:
            raise ValueError("dense frame and scope timebases differ")
        previous_index = frame.presentation_index
        previous_time = timestamp
    density_issues = _density_grid_issues(window, density_fps, frames)
    if density_issues:
        raise BaselineConfigurationError(density_issues)
    cap = PAYLOAD_LIMITS[payload_profile]
    if batch_mode == "once" and len(frames) > cap:
        raise BaselineConfigurationError((f"once_payload_over_{cap}_frames_use_fixed_batch",))
    chunks = [frames[index:index + cap] for index in range(0, len(frames), cap)]
    boundaries = [window["t_start"]]
    for left, right in zip(chunks, chunks[1:], strict=False):
        left_t = left[-1].normalized_t_s
        right_t = right[0].normalized_t_s
        if left_t is None or right_t is None or right_t <= left_t:
            raise ValueError("batch boundary requires strictly increasing measured times")
        boundaries.append((left_t + right_t) / 2)
    boundaries.append(window["t_end"])
    templates: list[dict[str, Any]] = []
    for index, chunk in enumerate(chunks, start=1):
        call_window = {
            **window,
            "t_start": boundaries[index - 1],
            "t_end": boundaries[index],
        }
        templates.append({
            "call_id": f"call_dense_{index}",
            "invocation_index": index,
            "window": call_window,
            "source_frames": [frame.model_dump(mode="json", exclude_none=False) for frame in chunk],
        })
    plan: dict[str, Any] = {
        "schema_version": "043-dense-plan@1",
        "arm_id": "dense_full_clip",
        "attempt_id": attempt_id,
        "model_snapshot_id": model_snapshot_id,
        "selection_policy_ref": selection_policy_ref or "dense-fixed-density-v1",
        "scope": window,
        "density_fps": density_fps,
        "selection_grid": "scope_start_anchored_nearest_measured_frame",
        "batch_mode": batch_mode,
        "payload_profile": payload_profile,
        "dynamic_focus": False,
        "call_templates": templates,
    }
    plan["plan_sha256"] = _plan_digest(plan)
    return plan


def build_dense_attempt(
    plan: Mapping[str, Any],
    *,
    l0_coverage: Mapping[str, Any],
    call_results: Iterable[Mapping[str, Any]],
    provider_internal_sampling: Literal["known", "unknown"] = "known",
) -> dict[str, Any]:
    """Materialize measured calls without changing the frozen frame/batch plan."""

    if plan.get("plan_sha256") != _plan_digest(plan):
        raise ValueError("dense plan hash mismatch")
    templates = sorted(plan.get("call_templates") or [], key=lambda item: item["invocation_index"])
    results = list(call_results)
    if len(results) != len(templates):
        raise ValueError("one measured call result is required per frozen batch")
    calls: list[dict[str, Any]] = []
    retries: list[dict[str, Any]] = []
    for template, result in zip(templates, results, strict=True):
        frames = template["source_frames"]
        model_input = len(frames)
        decoded = result.get("decoded_frame_count")
        success = result.get("semantic_success_frame_count")
        if type(decoded) is not int or type(success) is not int:
            raise ValueError("decoded and semantic-success counts must be measured integers")
        if not decoded >= model_input >= success >= 0:
            raise ValueError("required decoded>=model_input>=semantic_success is false")
        status = result.get("semantic_status")
        if status is None:
            status = "succeeded" if success == model_input else ("failed" if success == 0 else "partial")
        call = {
            "call_id": template["call_id"],
            "invocation_index": template["invocation_index"],
            "window": template["window"],
            "batch_mode": plan["batch_mode"],
            "payload_profile": plan["payload_profile"],
            "decoded_frame_count": decoded,
            "model_input_frame_count": model_input,
            "semantic_success_frame_count": success,
            "max_gap_s": dense_max_gap(template["window"], frames),
            "payload_bytes": result.get("payload_bytes"),
            "resolution": result.get("resolution"),
            "source_frames": frames,
            "request_response_ref": result.get("request_response_ref"),
            "semantic_status": status,
        }
        calls.append(call)
        for retry in result.get("retry_records") or []:
            retries.append({"call_id": template["call_id"], **dict(retry)})
    safe_attempt = re.sub(r"[^A-Za-z0-9_-]", "_", str(plan["attempt_id"]))
    manifest = {
        "schema_version": "1.0.0",
        "manifest_id": f"dim_{safe_attempt}",
        "attempt_id": plan["attempt_id"],
        "arm_id": "dense_full_clip",
        "model_snapshot_id": plan["model_snapshot_id"],
        "selection_policy_ref": plan["selection_policy_ref"],
        "scope": plan["scope"],
        "provider_internal_sampling": provider_internal_sampling,
        "dynamic_focus": False,
        "l0_coverage": dict(l0_coverage),
        "calls": calls,
    }
    return {"manifest": manifest, "retry_records": retries, "plan_sha256": plan["plan_sha256"]}


def build_dense_manifest(**kwargs: Any) -> dict[str, Any]:
    return build_dense_attempt(**kwargs)["manifest"]


def _artifact_valid(value: Any) -> bool:
    try:
        ArtifactRef.model_validate(value)
        return True
    except Exception:
        return False


def _retry_issues(
    retry_records: Iterable[Mapping[str, Any]],
    calls: list[Mapping[str, Any]],
) -> tuple[list[str], dict[str, dict[str, int]]]:
    issues: list[str] = []
    by_call = {str(call.get("call_id")): call for call in calls}
    seen: set[tuple[str, int]] = set()
    totals: dict[str, dict[str, int]] = {}
    for position, retry in enumerate(retry_records):
        call_id = str(retry.get("call_id", ""))
        call = by_call.get(call_id)
        if call is None:
            issues.append(f"retry[{position}]: unknown call_id {call_id}")
            continue
        retry_index = retry.get("retry_index")
        if type(retry_index) is not int or retry_index < 1:
            issues.append(f"{call_id}: retry_index must be a positive integer")
            continue
        if (call_id, retry_index) in seen:
            issues.append(f"{call_id}: duplicate retry_index {retry_index}")
        seen.add((call_id, retry_index))
        frames_value = retry.get("source_frames")
        if not isinstance(frames_value, list) or not frames_value:
            issues.append(f"{call_id}: retry actual source_frames are required")
            continue
        try:
            frames = _source_frames(frames_value)
        except Exception:
            issues.append(f"{call_id}: retry source frame locator invalid")
            continue
        count = retry.get("model_input_frame_count")
        success = retry.get("semantic_success_frame_count")
        decoded = retry.get("decoded_frame_count")
        if type(count) is not int or count != len(frames):
            issues.append(f"{call_id}: retry model-input count differs from actual source frames")
            continue
        if [_frame_key(frame) for frame in frames] != [_frame_key(frame) for frame in call.get("source_frames") or []]:
            issues.append(f"{call_id}: retry payload differs from the frozen call payload")
        if type(decoded) is not int or type(success) is not int or not decoded >= count >= success >= 0:
            issues.append(f"{call_id}: retry decoded/model-input/semantic-success counts invalid")
            continue
        if not _artifact_valid(retry.get("request_response_ref")):
            issues.append(f"{call_id}: retry request_response_ref missing or invalid")
        for frame in frames:
            timestamp = frame.normalized_t_s
            if (
                not _measured_frame(frame)
                or timestamp is None
                or not call["window"]["t_start"] <= timestamp < call["window"]["t_end"]
            ):
                issues.append(f"{call_id}: retry contains non-measured or out-of-window source frame")
        bucket = totals.setdefault(call_id, {"retry_count": 0, "retry_model_input_frame_count": 0, "retry_semantic_success_frame_count": 0})
        bucket["retry_count"] += 1
        bucket["retry_model_input_frame_count"] += count
        bucket["retry_semantic_success_frame_count"] += success
    return issues, totals


def audit_dense_input_manifest(
    manifest: Mapping[str, Any],
    *,
    retry_records: Iterable[Mapping[str, Any]] = (),
    attestation: Mapping[str, Any] | None = None,
    validate_schema: bool = True,
) -> DenseInputAudit:
    """Validate schema plus measured time/count/cross-batch facts, not a manifest path."""

    issues: list[str] = []
    raw = dict(manifest)
    if validate_schema:
        issues.extend(
            f"dense schema: {error.message}"
            for error in sorted(_dense_schema_validator().iter_errors(raw), key=lambda item: list(item.absolute_path))
        )
    scope = raw.get("scope") if isinstance(raw.get("scope"), Mapping) else {}
    calls_value = raw.get("calls")
    calls = sorted(calls_value, key=lambda item: item.get("invocation_index", 0)) if isinstance(calls_value, list) else []
    if not calls:
        issues.append("dense calls are required")
        return DenseInputAudit(False, tuple(issues))
    indices = [call.get("invocation_index") for call in calls]
    if indices != list(range(1, len(calls) + 1)):
        issues.append("dense invocation_index values must be contiguous and start at one")
    call_ids = [call.get("call_id") for call in calls]
    if len(set(call_ids)) != len(call_ids):
        issues.append("duplicate dense call_id")
    modes = {call.get("batch_mode") for call in calls}
    if len(modes) != 1:
        issues.append("dense batches cannot mix once and fixed_batch")
    if modes == {"once"} and len(calls) != 1:
        issues.append("once dense mode requires exactly one call")
    if raw.get("dynamic_focus") is not False:
        issues.append("dense dynamic_focus must be false")

    l0 = raw.get("l0_coverage") if isinstance(raw.get("l0_coverage"), Mapping) else {}
    if l0.get("full_duration") is not True or l0.get("semantic_use") != "candidates_only":
        issues.append("dense requires zero-model full-duration L0 candidates-only coverage")
    if not _nonnegative(l0.get("cpu_s")):
        issues.append("dense L0 CPU seconds must be measured, not unknown")
    if not _artifact_valid(l0.get("free_signal_artifact_ref")):
        issues.append("dense L0 free-signal artifact reference is required")
    for key in ("t_start", "t_end", "timebase_id", "timebase_version"):
        if l0.get("scope", {}).get(key) != scope.get(key):
            issues.append(f"dense L0 scope {key} differs from full scope")

    totals = {"call_count": len(calls), "decoded_frame_count": 0, "model_input_frame_count": 0, "semantic_success_frame_count": 0}
    max_gaps: dict[str, float] = {}
    inter_batch_gaps: dict[str, float] = {}
    previous_end: float | None = None
    previous_index = -1
    previous_time = -math.inf
    source_ids: set[str] = set()
    for call in calls:
        call_id = str(call.get("call_id", ""))
        window = call.get("window") if isinstance(call.get("window"), Mapping) else {}
        try:
            parsed_window = Window.model_validate(window)
        except Exception:
            issues.append(f"{call_id}: invalid call window")
            continue
        start, end = parsed_window.t_start, parsed_window.t_end
        if previous_end is not None and not math.isclose(start, previous_end, rel_tol=0.0, abs_tol=1e-9):
            issues.append(f"{call_id}: batches must be contiguous and non-overlapping")
        previous_end = end
        frames_value = call.get("source_frames")
        if not isinstance(frames_value, list) or not frames_value:
            issues.append(f"{call_id}: actual source frames are required")
            continue
        profile = call.get("payload_profile")
        if profile in PAYLOAD_LIMITS and len(frames_value) > PAYLOAD_LIMITS[profile]:
            issues.append(f"{call_id}: {profile} payload exceeds {PAYLOAD_LIMITS[profile]} frames")
        model_input = call.get("model_input_frame_count")
        decoded = call.get("decoded_frame_count")
        success = call.get("semantic_success_frame_count")
        if model_input != len(frames_value):
            issues.append(f"{call_id}: model-input count differs from actual source_frames")
        if not all(type(value) is int for value in (decoded, model_input, success)) or not decoded >= model_input >= success >= 0:
            issues.append(f"{call_id}: required decoded>=model_input>=semantic_success is false")
            continue
        status = call.get("semantic_status")
        if status == "succeeded" and success != model_input:
            issues.append(f"{call_id}: succeeded call requires semantic success for every model input")
        if status == "failed" and success != 0:
            issues.append(f"{call_id}: failed call cannot claim semantic success")
        if status == "partial" and not 0 <= success < model_input:
            issues.append(f"{call_id}: partial semantic status/count mismatch")
        if not _nonnegative(call.get("payload_bytes")) or call.get("payload_bytes") == 0:
            issues.append(f"{call_id}: actual payload_bytes must be positive")
        resolution = call.get("resolution") if isinstance(call.get("resolution"), Mapping) else {}
        if not _nonnegative(resolution.get("width")) or not _nonnegative(resolution.get("height")):
            issues.append(f"{call_id}: actual resolution is required")
        elif resolution["width"] > 640:
            issues.append(f"{call_id}: payload width exceeds 640px")
        if not _artifact_valid(call.get("request_response_ref")):
            issues.append(f"{call_id}: request_response_ref missing or invalid")
        try:
            frames = _source_frames(frames_value)
        except Exception:
            issues.append(f"{call_id}: source frame locator schema invalid")
            continue
        for frame_position, frame in enumerate(frames):
            source_ids.add(frame.source_id)
            timestamp = frame.normalized_t_s
            if frame.presentation_index <= previous_index:
                issues.append(f"{call_id}: presentation_index overlaps or decreases across batches")
            previous_index = frame.presentation_index
            if not _measured_frame(frame):
                issues.append(f"{call_id}: model input is not a decoded measured/verified-CFR frame")
                continue
            if frame.timebase_id != window.get("timebase_id") or frame.timebase_version != window.get("timebase_version"):
                issues.append(f"{call_id}: frame and call-window timebases differ")
            if timestamp is None or not start <= timestamp < end:
                issues.append(f"{call_id}: source frame time is outside call window")
                continue
            if frame_position == 0 and math.isfinite(previous_time):
                inter_batch_gaps[call_id] = timestamp - previous_time
            if timestamp < previous_time:
                issues.append(f"{call_id}: source timestamps decrease across batches")
            previous_time = timestamp
        try:
            actual_gap = dense_max_gap(window, frames)
            max_gaps[call_id] = actual_gap
            declared = call.get("max_gap_s")
            if not _nonnegative(declared) or not math.isclose(declared, actual_gap, rel_tol=0.0, abs_tol=1e-9):
                issues.append(f"{call_id}: declared max_gap_s does not match measured source frames/window")
        except Exception:
            issues.append(f"{call_id}: cannot recompute max_gap_s")
        totals["decoded_frame_count"] += decoded
        totals["model_input_frame_count"] += model_input
        totals["semantic_success_frame_count"] += success
    if calls:
        first_start = calls[0].get("window", {}).get("t_start")
        last_end = calls[-1].get("window", {}).get("t_end")
        if first_start != scope.get("t_start") or last_end != scope.get("t_end"):
            issues.append("dense call windows must cover the exact full question scope")
    if len(source_ids) != 1:
        issues.append("dense attempt must contain exactly one source_id")

    retry_issues, retry_totals = _retry_issues(retry_records, calls)
    issues.extend(retry_issues)
    totals["retry_count"] = sum(value["retry_count"] for value in retry_totals.values())
    totals["retry_model_input_frame_count"] = sum(value["retry_model_input_frame_count"] for value in retry_totals.values())
    totals["retry_semantic_success_frame_count"] = sum(value["retry_semantic_success_frame_count"] for value in retry_totals.values())
    if attestation is not None:
        for key in ("call_count", "decoded_frame_count", "model_input_frame_count", "semantic_success_frame_count"):
            if attestation.get(key) != totals[key]:
                issues.append(f"attestation {key} differs from actual manifest totals")
        if attestation.get("manifest_sha256") != sha256_json(raw):
            issues.append("attestation manifest_sha256 mismatch")
        if attestation.get("validation_status") != "passed" or attestation.get("l0_full_duration_coverage") is not True:
            issues.append("attestation does not certify passed validation and full L0 coverage")
    unique = tuple(dict.fromkeys(issues))
    return DenseInputAudit(
        valid=not unique,
        issues=unique,
        totals=totals,
        max_gap_by_call=max_gaps,
        retry_totals_by_call=retry_totals,
        inter_batch_gap_by_call=inter_batch_gaps,
    )


def build_dense_attestation(
    manifest: Mapping[str, Any],
    *,
    manifest_ref: str,
    retry_records: Iterable[Mapping[str, Any]] = (),
) -> DenseInputAttestation:
    audit = audit_dense_input_manifest(manifest, retry_records=retry_records)
    if not audit.valid:
        raise BaselineConfigurationError(audit.issues)
    return DenseInputAttestation(
        manifest_ref=manifest_ref,
        manifest_sha256=sha256_json(manifest),
        manifest_schema="evaluation-input-manifest@1",
        validation_status="passed",
        call_count=audit.totals["call_count"],
        decoded_frame_count=audit.totals["decoded_frame_count"],
        model_input_frame_count=audit.totals["model_input_frame_count"],
        semantic_success_frame_count=audit.totals["semantic_success_frame_count"],
        l0_full_duration_coverage=True,
    )


def _l0_issues(execution: Mapping[str, Any], l0: Mapping[str, Any]) -> list[str]:
    issues: list[str] = []
    if l0.get("full_duration") is not True or l0.get("semantic_use") != "candidates_only":
        issues.append("zero_model_l0_full_duration_required")
    if not _nonnegative(l0.get("cpu_s")):
        issues.append("zero_model_l0_cpu_measurement_required")
    events = execution.get("events")
    if not isinstance(events, list) or not events:
        return [*issues, "l0_before_model_event_order_required"]
    sequences = [event.get("sequence") for event in events if isinstance(event, Mapping)]
    if len(sequences) != len(events) or any(type(value) is not int for value in sequences) or sequences != sorted(set(sequences)):
        return [*issues, "execution_events_require_unique_increasing_sequence"]
    l0_positions = [index for index, event in enumerate(events) if event.get("type") == "l0_completed"]
    if not l0_positions:
        return [*issues, "l0_completed_event_missing"]
    l0_event = events[l0_positions[0]]
    if not (l0_event.get("zero_model") is True or l0_event.get("model_call_count") == 0):
        issues.append("l0_was_not_zero_model")
    for event in events:
        if event.get("type") in {"model_call", "semantic_model_call"} and events.index(event) < l0_positions[0]:
            issues.append("semantic_model_call_precedes_l0")
            break
    return issues


def _budget_issues(execution: Mapping[str, Any]) -> tuple[list[str], dict[str, Any]]:
    budget = execution.get("budget") if isinstance(execution.get("budget"), Mapping) else {}
    limits = budget.get("limits") if isinstance(budget.get("limits"), Mapping) else {}
    usage = budget.get("usage") if isinstance(budget.get("usage"), Mapping) else {}
    issues: list[str] = []
    unknown_usage: list[str] = []
    for dimension in sorted(set(limits) | set(usage)):
        limit = limits.get(dimension)
        actual = usage.get(dimension)
        if actual is None or (isinstance(actual, str) and actual.lower() == "unknown"):
            unknown_usage.append(dimension)
            continue
        if not _nonnegative(actual):
            issues.append(f"budget_usage_{dimension}_invalid")
            continue
        if not _nonnegative(limit):
            if actual > 0:
                issues.append(f"budget_limit_{dimension}_unknown_with_positive_usage")
            continue
        if actual > limit:
            issues.append(f"budget_{dimension}_exceeded")
    return issues, {"unknown_usage_dimensions": unknown_usage, "cost_complete": not unknown_usage}


def _memory_cleared(value: Any) -> bool:
    return value is None or value is False or value == 0 or value == [] or value == {} or value == ()


def _dense_plan_issues(execution: Mapping[str, Any], manifest: Mapping[str, Any]) -> list[str]:
    plan = execution.get("frozen_plan")
    if not isinstance(plan, Mapping):
        return ["dense_frozen_plan_missing"]
    issues: list[str] = []
    if plan.get("plan_sha256") != _plan_digest(plan):
        issues.append("dense_frozen_plan_hash_mismatch")
    for key in ("arm_id", "attempt_id", "model_snapshot_id", "selection_policy_ref", "scope", "batch_mode", "payload_profile"):
        if key in {"batch_mode", "payload_profile"}:
            actual_values = {call.get(key) for call in manifest.get("calls", [])}
            if actual_values != {plan.get(key)}:
                issues.append(f"dense_plan_{key}_mismatch")
        elif manifest.get(key) != plan.get(key):
            issues.append(f"dense_plan_{key}_mismatch")
    templates = sorted(plan.get("call_templates") or [], key=lambda item: item.get("invocation_index", 0))
    calls = sorted(manifest.get("calls") or [], key=lambda item: item.get("invocation_index", 0))
    if len(templates) != len(calls):
        return [*issues, "dense_actual_batch_count_differs_from_frozen_plan"]
    for template, call in zip(templates, calls, strict=True):
        if template.get("window") != call.get("window"):
            issues.append("dense_actual_window_differs_from_frozen_plan")
        planned_keys = [_frame_key(frame) for frame in template.get("source_frames") or []]
        actual_keys = [_frame_key(frame) for frame in call.get("source_frames") or []]
        if planned_keys != actual_keys:
            issues.append("dense_actual_frames_differ_from_frozen_plan")
    try:
        planned_frames = _source_frames([
            frame
            for template in templates
            for frame in template.get("source_frames") or []
        ])
        if plan.get("selection_grid") != "scope_start_anchored_nearest_measured_frame":
            issues.append("dense_fixed_density_grid_declaration_missing")
        issues.extend(_density_grid_issues(plan["scope"], plan.get("density_fps"), planned_frames))
    except Exception:
        issues.append("dense_fixed_density_frames_invalid")
    return list(dict.fromkeys(issues))


def audit_baseline_arm(
    arm_id: str,
    execution: Mapping[str, Any],
    *,
    paired_context: Mapping[str, Any] | None = None,
) -> BaselineAudit:
    """Audit registered protocol, actual tools/evidence, history and budget facts."""

    if arm_id not in BASELINE_REGISTRY:
        raise ValueError(f"unknown baseline arm: {arm_id}")
    spec = BASELINE_REGISTRY[arm_id]
    raw = dict(execution)
    protocol = str(raw.get("protocol_mode", "fresh_independent"))
    issues: list[str] = []
    details: dict[str, Any] = {}
    if protocol not in spec.protocols:
        issues.append("baseline_protocol_ineligible")
    for field_name in ("model_snapshot_id", "budget_policy_ref", "budget_limits_hash"):
        if not raw.get(field_name):
            issues.append(f"{field_name}_required")
    if isinstance(raw.get("budget_limits_hash"), str) and len(raw["budget_limits_hash"]) < 8:
        issues.append("budget_limits_hash_invalid")
    if paired_context is not None:
        for field_name in ("model_snapshot_id", "budget_policy_ref", "budget_limits_hash"):
            if raw.get(field_name) != paired_context.get(field_name):
                issues.append(f"paired_{field_name}_mismatch")

    history_reads = list(raw.get("history_reads") or [])
    accessed = set(raw.get("accessed_artifact_classes") or [])
    if protocol == "fresh_independent":
        if raw.get("history_manifest") is not None or raw.get("memory_arm_history") is not None or history_reads:
            issues.append("fresh_case_history_forbidden")
        if raw.get("real_history") is True or raw.get("case_history"):
            issues.append("fresh_case_history_forbidden")
        forbidden = accessed.intersection(FRESH_FORBIDDEN_ARTIFACTS)
        if forbidden:
            issues.append(f"fresh_preexisting_case_artifacts:{','.join(sorted(forbidden))}")
    calls = [dict(call) for call in raw.get("tool_calls") or []]
    for call in calls:
        issues.extend(guard_tool_call(arm_id, call, protocol_mode=protocol))
    budget_issues, budget_details = _budget_issues(raw)
    issues.extend(budget_issues)
    details.update(budget_details)

    dense_manifest = raw.get("dense_manifest") if isinstance(raw.get("dense_manifest"), Mapping) else None
    l0 = dense_manifest.get("l0_coverage") if dense_manifest is not None else raw.get("l0_coverage")
    if not isinstance(l0, Mapping):
        issues.append("zero_model_l0_full_duration_required")
        l0 = {}
    issues.extend(_l0_issues(raw, l0))

    if arm_id == "single_frame":
        count = len(raw.get("evidence_frames") or [])
        for call in calls:
            if call.get("kind") in {"l0", "free_signal"}:
                continue
            count += len(call.get("evidence_frame_ids", call.get("source_frames", [])) or [])
        if count != 1:
            issues.append("single_frame_requires_exactly_one_evidence_frame")
        details["evidence_frame_count"] = count

    if arm_id in {"uniform_frames", "fixed_window_pipeline"}:
        plan = raw.get("frozen_plan")
        if not isinstance(plan, Mapping):
            issues.append("frozen_plan_missing")
            plan = {}
        if plan.get("arm_id") != arm_id:
            issues.append("frozen_plan_arm_mismatch")
        if plan.get("plan_sha256") != _plan_digest(plan):
            issues.append("frozen_plan_hash_missing_or_mismatch")
        if arm_id == "uniform_frames":
            if plan.get("selection_policy") != "uniform" or plan.get("dynamic_focus") is not False:
                issues.append("uniform_frozen_selection_policy_required")
            planned = list(plan.get("frame_keys") or [])
            actual = list(raw.get("frame_keys") or [])
            if not planned or planned != actual:
                issues.append("uniform_actual_frames_differ_from_frozen_plan")
            if accessed.intersection(_INDEX_ARTIFACTS):
                issues.append("uniform_hidden_index_forbidden")
            for field_name in ("index_reads", "catalog_reads", "preexisting_catalog_reads", "current_catalog_reads"):
                if raw.get(field_name, 0) != 0:
                    issues.append(f"uniform_hidden_{field_name}_not_zero")
        else:
            planned_path = list(plan.get("path") or [])
            actual_path = list(raw.get("actual_path") or [call.get("tool_id", call.get("name")) for call in calls])
            if not planned_path or planned_path != actual_path:
                issues.append("fixed_path_changed_from_frozen_plan")

    if arm_id == "dense_full_clip":
        if dense_manifest is None:
            issues.append("dense_actual_input_manifest_missing")
            dense_audit = DenseInputAudit(False, ("dense_actual_input_manifest_missing",))
        else:
            dense_audit = audit_dense_input_manifest(
                dense_manifest,
                retry_records=raw.get("retry_records") or [],
                attestation=raw.get("dense_input_attestation"),
            )
            issues.extend(dense_audit.issues)
            issues.extend(_dense_plan_issues(raw, dense_manifest))
            manifest_call_ids = [call.get("call_id") for call in dense_manifest.get("calls") or []]
            model_event_call_ids = [
                event.get("call_id")
                for event in raw.get("events") or []
                if isinstance(event, Mapping) and event.get("type") in {"model_call", "semantic_model_call"}
            ]
            if model_event_call_ids != manifest_call_ids:
                issues.append("dense_model_events_differ_from_actual_input_manifest")
            usage = raw.get("budget", {}).get("usage", {}) if isinstance(raw.get("budget"), Mapping) else {}
            actual_model_calls = usage.get("model_calls") if isinstance(usage, Mapping) else None
            expected_model_calls = len(manifest_call_ids) + dense_audit.totals.get("retry_count", 0)
            if _nonnegative(actual_model_calls) and actual_model_calls != expected_model_calls:
                issues.append("dense_model_call_cost_count_mismatch")
            actual_model_inputs = usage.get("model_input_frames") if isinstance(usage, Mapping) else None
            expected_model_inputs = (
                dense_audit.totals.get("model_input_frame_count", 0)
                + dense_audit.totals.get("retry_model_input_frame_count", 0)
            )
            if _nonnegative(actual_model_inputs) and actual_model_inputs != expected_model_inputs:
                issues.append("dense_model_input_cost_count_mismatch")
            if accessed.intersection(_INDEX_ARTIFACTS):
                issues.append("dense_hidden_index_forbidden")
            for field_name in ("index_reads", "catalog_reads", "preexisting_catalog_reads", "current_catalog_reads"):
                if raw.get(field_name, 0) != 0:
                    issues.append(f"dense_hidden_{field_name}_not_zero")
        details["dense"] = {
            "totals": dense_audit.totals,
            "max_gap_by_call": dense_audit.max_gap_by_call,
            "retry_totals_by_call": dense_audit.retry_totals_by_call,
            "inter_batch_gap_by_call": dense_audit.inter_batch_gap_by_call,
        }

    if arm_id == "no_memory":
        if history_reads or accessed.intersection(_HISTORY_ARTIFACTS):
            issues.append("no_memory_cross_turn_history_read")
        state = raw.get("memory_state")
        if not isinstance(state, Mapping):
            issues.append("no_memory_cleared_state_required")
            state = {}
        for store in MEMORY_STORES:
            if store not in state:
                issues.append(f"no_memory_clear_attestation_missing:{store}")
            elif not _memory_cleared(state[store]):
                issues.append(f"no_memory_store_not_cleared:{store}")
        memory_history = raw.get("memory_arm_history", raw.get("comparison_history_manifest"))
        if not isinstance(memory_history, Mapping):
            issues.append("longitudinal_memory_arm_real_history_required")
        else:
            history_audit = audit_history_manifest(memory_history)
            if not history_audit.valid:
                issues.append("longitudinal_memory_arm_history_provenance_invalid")
            if not memory_history.get("entries"):
                issues.append("longitudinal_memory_arm_history_empty")
        details["cleared_stores"] = list(MEMORY_STORES)

    if arm_id == "no_index":
        if accessed.intersection(_INDEX_ARTIFACTS):
            issues.append("no_index_preexisting_or_current_index_read")
        for field_name in ("index_reads", "catalog_reads", "preexisting_catalog_reads", "current_catalog_reads"):
            if raw.get(field_name, 0) != 0:
                issues.append(f"no_index_{field_name}_not_zero")
        if protocol == "fresh_independent" and raw.get("current_attempt_artifact_policy") != "allow_except_index_and_catalog":
            issues.append("no_index_current_attempt_policy_must_disable_catalog")

    if arm_id == "no_verifier":
        gates = raw.get("verification_gates") if isinstance(raw.get("verification_gates"), Mapping) else {}
        required_true = ("schema", "citation", "permission", "formal", "reasoning")
        for gate in required_true:
            if gates.get(gate) is not True:
                issues.append(f"no_verifier_{gate}_gate_must_remain_enabled")
        if gates.get("content") is not False:
            issues.append("no_verifier_only_content_gate_must_be_disabled")
        details["verification_gates"] = dict(gates)

    comparison_group = "longitudinal_memory" if protocol == "longitudinal_memory" else "controlled"
    unique = tuple(dict.fromkeys(issue for issue in issues if issue))
    return BaselineAudit(arm_id, protocol, not unique, comparison_group, unique, details)


class BaselineGuard:
    def __init__(self, arm_id: str, *, protocol_mode: ProtocolMode = "fresh_independent") -> None:
        if arm_id not in BASELINE_REGISTRY:
            raise ValueError(f"unknown baseline arm: {arm_id}")
        self.arm_id = arm_id
        self.protocol_mode = protocol_mode

    def check_tool_call(self, call: Mapping[str, Any]) -> None:
        issues = guard_tool_call(self.arm_id, call, protocol_mode=self.protocol_mode)
        if issues:
            raise BaselineConfigurationError(issues)

    def audit(self, execution: Mapping[str, Any], *, paired_context: Mapping[str, Any] | None = None) -> BaselineAudit:
        return audit_baseline_arm(self.arm_id, execution, paired_context=paired_context)


# Runner/report-friendly aliases.
validate_dense_manifest = audit_dense_input_manifest
validate_baseline = audit_baseline_arm
dense_attestation = build_dense_attestation
freeze_dense_selection = freeze_dense_plan
materialize_dense_manifest = build_dense_attempt


__all__ = [
    "BASELINE_IDS",
    "BASELINE_REGISTRY",
    "BaselineAudit",
    "BaselineConfigurationError",
    "BaselineGuard",
    "BaselineSpec",
    "DenseInputAudit",
    "FRESH_BASELINE_IDS",
    "MEMORY_STORES",
    "PAYLOAD_LIMITS",
    "ToolBudgetGuard",
    "audit_baseline_arm",
    "audit_dense_input_manifest",
    "baseline_config",
    "build_dense_attestation",
    "build_dense_attempt",
    "build_dense_manifest",
    "dense_attestation",
    "dense_max_gap",
    "eligible_arm_ids",
    "freeze_baseline_plan",
    "freeze_dense_plan",
    "freeze_dense_selection",
    "guard_tool_call",
    "materialize_dense_manifest",
    "provider_comparison_group",
    "registered_baselines",
    "strongest_controlled_baseline",
    "validate_baseline",
    "validate_dense_manifest",
]
