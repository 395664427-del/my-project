#!/usr/bin/env python3
"""Deterministic cross-document checks for 043 v2 evaluation manifests.

JSON Schema validates shape; this module validates facts that Schema cannot express:
unique cases, source-group membership, split/hash isolation, real annotation quotas,
and per-call dense-input count relations. No models, media or credentials are read.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

from panoptes.eval.investigation.baselines import audit_dense_input_manifest

REPO = Path(__file__).resolve().parents[1]
FEATURE = REPO / "specs/043-unified-investigation-session"
DATASET_SCHEMA = FEATURE / "eval/manifest.schema.json"
CASE_SCHEMA = FEATURE / "contracts/evaluation-case.schema.json"
DENSE_SCHEMA = FEATURE / "contracts/evaluation-input-manifest.schema.json"
TASK_TYPES = ("temporal_state", "object_relation", "repeat_attribution", "adversarial")
ACTION_TAGS = (
    "appearance_not_process",
    "residual_trace_not_outcome",
    "presence_or_contact_not_action",
    "afterstate_not_ongoing",
    "action_not_success",
)
FRESH_BASELINES = (
    "single_frame",
    "uniform_frames",
    "fixed_window_pipeline",
    "dense_full_clip",
    "no_index",
    "no_verifier",
)


def _load(path: Path) -> Any:
    """Load JSON or the YAML used by the frozen GT manifest, never media."""

    text = path.read_text(encoding="utf-8")
    if path.suffix.lower() in {".yaml", ".yml"}:
        import yaml

        return yaml.safe_load(text)
    return json.loads(text)


def load_dataset_documents(manifest_path: Path) -> tuple[dict, list[dict]]:
    """Shared CLI/API fixture loader for the same cross-document validator."""

    manifest = _load(manifest_path)
    if not isinstance(manifest, dict):
        raise ValueError("dataset manifest must be an object")
    return manifest, _resolve_case_documents(manifest_path)


def _schema_errors(document: Any, schema_path: Path) -> list[str]:
    validator = Draft202012Validator(_load(schema_path))
    return [
        f"{list(error.absolute_path)}: {error.message}"
        for error in sorted(validator.iter_errors(document), key=lambda item: list(item.absolute_path))
    ]


def _duplicate_values(values: list[str]) -> list[str]:
    counts = Counter(values)
    return sorted(value for value, count in counts.items() if count > 1)


def _is_multi_segment(case: dict) -> bool:
    return (
        case.get("task_type") == "temporal_state"
        and len(case.get("state_transitions", [])) >= 2
        and len(case.get("segmentation_gold", [])) >= 3
    )


def _has_double_annotation(case: dict) -> bool:
    annotators = {
        annotation.get("annotator_id")
        for annotation in case.get("annotations", [])
        if annotation.get("role") == "annotator" and annotation.get("annotator_id")
    }
    adjudication = case.get("adjudication", {})
    return (
        len(annotators) >= 2
        and adjudication.get("status") == "complete"
        and bool(adjudication.get("adjudicator_id"))
        and adjudication.get("adjudicator_id") not in annotators
        and bool(adjudication.get("decision_ref"))
        and bool(adjudication.get("completed_at"))
    )


def _review_complete(case: dict) -> bool:
    review = case.get("review", {})
    annotators = {
        annotation.get("annotator_id")
        for annotation in case.get("annotations", [])
        if annotation.get("role") == "annotator"
    }
    return (
        review.get("status") == "complete"
        and bool(review.get("reviewer_id"))
        and review.get("reviewer_id") not in annotators
        and bool(review.get("review_ref"))
        and bool(review.get("reviewed_at"))
        and bool(review.get("independence_declaration_ref"))
    )


def dataset_manifest_issues(manifest: dict, cases: list[dict]) -> list[str]:
    issues = [f"manifest schema: {message}" for message in _schema_errors(manifest, DATASET_SCHEMA)]
    for index, case in enumerate(cases):
        issues.extend(f"case[{index}] schema: {message}" for message in _schema_errors(case, CASE_SCHEMA))

    refs = manifest.get("case_refs", [])
    groups = manifest.get("source_groups", [])
    case_by_id = {case.get("case_id"): case for case in cases}
    ref_by_id = {ref.get("case_id"): ref for ref in refs}
    group_by_id = {group.get("source_group_id"): group for group in groups}

    for case_id in _duplicate_values([ref.get("case_id", "") for ref in refs]):
        issues.append(f"duplicate case_id: {case_id}")
    for path in _duplicate_values([ref.get("path", "") for ref in refs]):
        issues.append(f"duplicate case path: {path}")
    for group_id in _duplicate_values([group.get("source_group_id", "") for group in groups]):
        issues.append(f"duplicate source_group_id: {group_id}")
    for case_id in _duplicate_values([case.get("case_id", "") for case in cases]):
        issues.append(f"duplicate case document id: {case_id}")
    if len(refs) != 80 or len(cases) != 80:
        issues.append(f"expected 80 cases, got refs={len(refs)} documents={len(cases)}")
    if set(ref_by_id) != set(case_by_id):
        issues.append("case_refs and case documents have different case_id sets")

    for case_id, ref in ref_by_id.items():
        case = case_by_id.get(case_id)
        if case is None:
            continue
        group_id = ref.get("source_group_id")
        group = group_by_id.get(group_id)
        if group is None:
            issues.append(f"{case_id}: missing source_group {group_id}")
            continue
        if ref.get("split") != group.get("split") or case.get("split") != group.get("split"):
            issues.append(f"{case_id}: case/ref/group split mismatch")
        if case.get("source", {}).get("source_group_id") != group_id:
            issues.append(f"{case_id}: source_group_id differs from case_ref")
        if ref.get("content_sha256") != case.get("source", {}).get("sha256"):
            issues.append(f"{case_id}: case_ref hash differs from source hash")
        if case.get("source", {}).get("sha256") not in group.get("content_hashes", []):
            issues.append(f"{case_id}: source hash absent from source_group content_hashes")
        if case_id not in group.get("case_ids", []):
            issues.append(f"{case_id}: absent from source_group case_ids")

    for group_id, group in group_by_id.items():
        expected = {
            case_id for case_id, ref in ref_by_id.items() if ref.get("source_group_id") == group_id
        }
        if set(group.get("case_ids", [])) != expected:
            issues.append(f"{group_id}: source_group case_ids do not match case_refs")
        if len(group.get("case_ids", [])) != len(set(group.get("case_ids", []))):
            issues.append(f"{group_id}: duplicate case_ids inside source_group")

    hash_groups: dict[str, list[str]] = {}
    for group in groups:
        for content_hash in group.get("content_hashes", []):
            hash_groups.setdefault(content_hash, []).append(group.get("source_group_id", ""))
    for content_hash, owners in hash_groups.items():
        if len(set(owners)) > 1:
            issues.append(f"content hash assigned to multiple source groups: {content_hash} -> {sorted(set(owners))}")

    split_hashes = {"dev": set(), "test": set()}
    for group in groups:
        split = group.get("split")
        if split in split_hashes:
            split_hashes[split].update(group.get("content_hashes", []))
    overlap = split_hashes["dev"] & split_hashes["test"]
    if overlap:
        issues.append(f"dev/test content hash overlap: {sorted(overlap)}")

    for split in ("dev", "test"):
        split_cases = [case for case in cases if case.get("split") == split]
        if len(split_cases) != 40:
            issues.append(f"{split}: expected 40 cases, got {len(split_cases)}")
        for task_type in TASK_TYPES:
            count = sum(case.get("task_type") == task_type for case in split_cases)
            if count != 10:
                issues.append(f"{split}/{task_type}: expected 10, got {count}")
        multi_count = sum(_is_multi_segment(case) for case in split_cases)
        if multi_count < 4:
            issues.append(f"{split}: expected at least 4 multi-segment cases, got {multi_count}")
        action_cases = [
            case for case in split_cases
            if case.get("task_type") == "adversarial" and any(tag in case.get("adversarial_tags", []) for tag in ACTION_TAGS)
        ]
        if len(action_cases) < 5:
            issues.append(f"{split}: expected at least 5 action/outcome adversarial cases, got {len(action_cases)}")
        for tag in ACTION_TAGS:
            count = sum(tag in case.get("adversarial_tags", []) for case in action_cases)
            if count < 1:
                issues.append(f"{split}/{tag}: missing required adversarial example")

    multi_total = sum(_is_multi_segment(case) for case in cases)
    if multi_total < 8:
        issues.append(f"expected at least 8 multi-segment cases, got {multi_total}")
    action_total = sum(
        case.get("task_type") == "adversarial" and any(tag in case.get("adversarial_tags", []) for tag in ACTION_TAGS)
        for case in cases
    )
    if action_total < 10:
        issues.append(f"expected at least 10 action/outcome adversarial cases, got {action_total}")

    double_required = [
        case for case in cases
        if case.get("split") == "test" or case.get("task_family") == "adversarial"
    ]
    acceptance = manifest.get("annotation_acceptance", {})
    additional_ids = acceptance.get("additional_dev_multi_segment_case_ids", [])
    if len(additional_ids) != 4 or len(set(additional_ids)) != 4:
        issues.append("exactly four registered dev multi-segment case ids are required")
    for case_id in additional_ids:
        case = case_by_id.get(case_id)
        if case is None or case.get("split") != "dev" or not _is_multi_segment(case):
            issues.append(f"{case_id}: registered additional dev multi-segment case is invalid")
        elif case not in double_required:
            double_required.append(case)
    if acceptance.get("additional_dev_multi_segment_cases") != len(additional_ids):
        issues.append("additional_dev_multi_segment_cases does not match registered id count")
    if len(double_required) != 54:
        issues.append(f"expected 54 double-annotation cases, got {len(double_required)}")
    for case in double_required:
        if not _has_double_annotation(case):
            issues.append(f"{case.get('case_id')}: missing independent double annotation/adjudication")
    for case in cases:
        if not _review_complete(case):
            issues.append(f"{case.get('case_id')}: missing independent reviewer")

    arms = manifest.get("arms", [])
    for arm_id in _duplicate_values([arm.get("arm_id", "") for arm in arms]):
        issues.append(f"duplicate arm_id: {arm_id}")
    arm_by_id = {arm.get("arm_id"): arm for arm in arms}
    required_arms = {"unified", *FRESH_BASELINES, "no_memory"}
    if not required_arms <= set(arm_by_id):
        issues.append(f"missing registered arms: {sorted(required_arms - set(arm_by_id))}")
    controlled = [arm_by_id[arm_id] for arm_id in FRESH_BASELINES if arm_id in arm_by_id]
    for arm in controlled:
        if arm.get("eligible_for_controlled_uplift") is not True:
            issues.append(f"{arm.get('arm_id')}: fresh baseline is not eligible for controlled comparison")
        if "fresh_independent" not in arm.get("protocol_modes", []):
            issues.append(f"{arm.get('arm_id')}: fresh baseline missing fresh_independent mode")
    if arm_by_id.get("no_memory", {}).get("protocol_modes") != ["longitudinal_memory"]:
        issues.append("no_memory must be longitudinal_memory only")
    if arm_by_id.get("no_memory", {}).get("eligible_for_controlled_uplift") is not False:
        issues.append("no_memory must not enter controlled max")
    if "provider_real" in arm_by_id and arm_by_id["provider_real"].get("eligible_for_controlled_uplift") is not False:
        issues.append("provider_real must not enter controlled max")
    snapshots = {
        arm.get("model_snapshot_id")
        for arm in [arm_by_id.get("unified", {}), *controlled]
    }
    budgets = {
        arm.get("budget_policy_ref")
        for arm in [arm_by_id.get("unified", {}), *controlled]
    }
    if len(snapshots) > 1:
        issues.append("controlled baselines use different model snapshots")
    if len(budgets) > 1:
        issues.append("controlled baselines use different budget policies")
    return issues


def dataset_actuals(manifest: dict, cases: list[dict]) -> dict[str, Any]:
    """Measured composition used by gt lint/freeze; declarations alone are insufficient."""

    double_required = [
        case for case in cases
        if case.get("split") == "test" or case.get("task_family") == "adversarial"
    ]
    additional = set(manifest.get("annotation_acceptance", {}).get("additional_dev_multi_segment_case_ids", []))
    double_ids = {case.get("case_id") for case in double_required} | additional
    return {
        "cases": len(cases),
        "unique_case_ids": len({case.get("case_id") for case in cases}),
        "by_split": {
            split: sum(case.get("split") == split for case in cases)
            for split in ("dev", "test")
        },
        "by_split_and_task_type": {
            f"{split}/{task_type}": sum(
                case.get("split") == split and case.get("task_type") == task_type for case in cases
            )
            for split in ("dev", "test") for task_type in TASK_TYPES
        },
        "multi_segment_temporal_state": {
            split: sum(case.get("split") == split and _is_multi_segment(case) for case in cases)
            for split in ("dev", "test")
        } | {"total": sum(_is_multi_segment(case) for case in cases)},
        "action_outcome_adversarial": {
            split: sum(
                case.get("split") == split
                and case.get("task_type") == "adversarial"
                and any(tag in case.get("adversarial_tags", []) for tag in ACTION_TAGS)
                for case in cases
            )
            for split in ("dev", "test")
        } | {
            "total": sum(
                case.get("task_type") == "adversarial"
                and any(tag in case.get("adversarial_tags", []) for tag in ACTION_TAGS)
                for case in cases
            )
        },
        "double_annotation_required_unique_cases": len(double_ids),
        "double_annotation_complete_unique_cases": sum(
            case.get("case_id") in double_ids and _has_double_annotation(case) for case in cases
        ),
        "independent_reviews_complete": sum(_review_complete(case) for case in cases),
        "source_groups": len(manifest.get("source_groups", [])),
        "manifest_sha256": canonical_manifest_hash(manifest),
    }


def _dense_time_gap_issues(manifest: dict) -> list[str]:
    issues: list[str] = []
    scope = manifest.get("scope", {})
    outer_start = scope.get("t_start")
    outer_end = scope.get("t_end")
    if not isinstance(outer_start, (int, float)) or not isinstance(outer_end, (int, float)) or outer_end <= outer_start:
        return ["dense scope must have finite t_start<t_end"]
    previous_frame: dict | None = None
    previous_call_end: float | None = None
    source_ids: set[str] = set()
    previous_index = -1
    calls = sorted(manifest.get("calls", []), key=lambda item: item.get("invocation_index", 0))
    if calls:
        first_start = calls[0].get("window", {}).get("t_start")
        last_end = calls[-1].get("window", {}).get("t_end")
        if not isinstance(first_start, (int, float)) or abs(first_start - outer_start) > 1e-9:
            issues.append("first dense call must start exactly at scope.t_start")
        if not isinstance(last_end, (int, float)) or abs(last_end - outer_end) > 1e-9:
            issues.append("last dense call must end exactly at scope.t_end")
    for call in calls:
        call_scope = call.get("window", {})
        start = call_scope.get("t_start")
        end = call_scope.get("t_end")
        if not isinstance(start, (int, float)) or not isinstance(end, (int, float)) or end <= start:
            issues.append(f"{call.get('call_id')}: invalid call window")
            continue
        if start < outer_start or end > outer_end:
            issues.append(f"{call.get('call_id')}: call window escapes dense scope")
        if previous_call_end is not None and abs(start - previous_call_end) > 1e-9:
            issues.append(f"{call.get('call_id')}: fixed batches must have contiguous non-overlapping windows")
        previous_call_end = end
        frames = call.get("source_frames", [])
        presentation_indices = [frame.get("presentation_index") for frame in frames]
        if presentation_indices != sorted(presentation_indices):
            issues.append(f"{call.get('call_id')}: source_frames are not in presentation order")
        for frame in frames:
            source_ids.add(frame.get("source_id", ""))
            index = frame.get("presentation_index")
            if not isinstance(index, int) or index <= previous_index:
                issues.append(f"{call.get('call_id')}: overlapping or non-increasing presentation_index across batches")
            previous_index = index if isinstance(index, int) else previous_index
            if frame.get("decode_status") != "decoded":
                issues.append(f"{call.get('call_id')}: non-decoded frame cannot be model input")
            if frame.get("timebase_id") != call_scope.get("timebase_id") or frame.get("timebase_version") != call_scope.get("timebase_version"):
                issues.append(f"{call.get('call_id')}: frame timebase differs from call window")
            timestamp = frame.get("normalized_t_s")
            if not isinstance(timestamp, (int, float)) or not start <= timestamp < end:
                issues.append(f"{call.get('call_id')}: frame normalized_t_s is missing or outside call window")
                continue
            if previous_frame is not None and isinstance(previous_frame.get("normalized_t_s"), (int, float)) and timestamp < previous_frame["normalized_t_s"]:
                issues.append(f"{call.get('call_id')}: frame timestamps are not increasing across batches")
            previous_frame = frame
        if frames:
            first = frames[0].get("normalized_t_s")
            last = frames[-1].get("normalized_t_s")
            if isinstance(first, (int, float)) and isinstance(last, (int, float)):
                gaps = [max(0.0, first - start), max(0.0, end - last)]
                timestamps = [frame.get("normalized_t_s") for frame in frames]
                gaps.extend(
                    current - previous
                    for previous, current in zip(timestamps, timestamps[1:], strict=False)
                    if isinstance(previous, (int, float)) and isinstance(current, (int, float))
                )
                actual_max_gap = max(gaps, default=0.0)
                declared = call.get("max_gap_s")
                if not isinstance(declared, (int, float)) or abs(declared - actual_max_gap) > 1e-9:
                    issues.append(
                        f"{call.get('call_id')}: declared max_gap_s={declared} does not match measured {actual_max_gap}"
                    )
    if len(source_ids) != 1:
        issues.append(f"dense attempt must contain exactly one source_id, got {sorted(source_ids)}")
    return issues


def dense_manifest_issues(manifest: dict, attestation: dict | None = None) -> list[str]:
    issues = [f"dense schema: {message}" for message in _schema_errors(manifest, DENSE_SCHEMA)]
    issues.extend(_dense_time_gap_issues(manifest))
    calls = manifest.get("calls", [])
    for call_id in _duplicate_values([call.get("call_id", "") for call in calls]):
        issues.append(f"duplicate call_id: {call_id}")
    for index in _duplicate_values([str(call.get("invocation_index", "")) for call in calls]):
        issues.append(f"duplicate invocation_index: {index}")

    totals = {"decoded": 0, "input": 0, "success": 0}
    for call in calls:
        decoded = call.get("decoded_frame_count", 0)
        model_input = call.get("model_input_frame_count", 0)
        success = call.get("semantic_success_frame_count", 0)
        frames = call.get("source_frames", [])
        if model_input != len(frames):
            issues.append(f"{call.get('call_id')}: model_input_frame_count != actual source_frames length")
        if not decoded >= model_input >= success:
            issues.append(f"{call.get('call_id')}: required decoded>=model_input>=semantic_success is false")
        if call.get("semantic_status") == "succeeded" and success != model_input:
            issues.append(f"{call.get('call_id')}: succeeded call must have semantic_success=model_input")
        totals["decoded"] += decoded
        totals["input"] += model_input
        totals["success"] += success
    if manifest.get("dynamic_focus") is not False:
        issues.append("dense_full_clip dynamic_focus must be false")
    if manifest.get("l0_coverage", {}).get("full_duration") is not True:
        issues.append("dense_full_clip requires zero-model L0 full-duration coverage")
    l0_scope = manifest.get("l0_coverage", {}).get("scope", {})
    for key in ("t_start", "t_end", "timebase_id", "timebase_version"):
        if l0_scope.get(key) != manifest.get("scope", {}).get(key):
            issues.append(f"L0 scope {key} differs from dense scope")

    if attestation is not None:
        expected = {
            "call_count": len(calls),
            "decoded_frame_count": totals["decoded"],
            "model_input_frame_count": totals["input"],
            "semantic_success_frame_count": totals["success"],
        }
        for key, actual in expected.items():
            if attestation.get(key) != actual:
                issues.append(f"attestation {key}={attestation.get(key)} does not match manifest {actual}")
        if attestation.get("validation_status") != "passed":
            issues.append("attestation validation_status is not passed")
        if attestation.get("l0_full_duration_coverage") is not True:
            issues.append("attestation lacks L0 full-duration coverage")
        if attestation.get("manifest_sha256") is not None and attestation["manifest_sha256"] != canonical_manifest_hash(manifest):
            issues.append("attestation manifest_sha256 does not match dense manifest")

    # Reuse the production baseline's stricter measured-frame/L0/payload audit.
    # Attestation remains checked above because the historical contract permits
    # an omitted hash but rejects a present, mismatched one.
    strict = audit_dense_input_manifest(manifest, validate_schema=False)
    issues.extend(f"dense execution: {issue}" for issue in strict.issues)
    return list(dict.fromkeys(issues))


def canonical_manifest_hash(manifest: dict) -> str:
    payload = json.loads(json.dumps(manifest))
    freeze = payload.get("freeze", {})
    # Freeze metadata records *when/how* the same dataset was frozen; it is not
    # dataset content.  Excluding the whole mutable block makes freeze replay
    # byte-stable while every case ref/group/quota remains hash-bound.
    for key in ("manifest_sha256", "status", "frozen_by", "frozen_at", "change_log_ref"):
        freeze.pop(key, None)
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _resolve_case_documents(manifest_path: Path) -> list[dict]:
    manifest = _load(manifest_path)
    documents = []
    for ref in manifest.get("case_refs", []):
        relative = Path(ref["path"])
        candidates = [manifest_path.parent / relative, REPO / relative]
        path = next((candidate for candidate in candidates if candidate.is_file()), None)
        if path is None:
            raise ValueError(f"case document not found: {ref['path']}")
        documents.append(_load(path))
    return documents


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    dataset = subparsers.add_parser("dataset")
    dataset.add_argument("--manifest", type=Path, required=True)
    dense = subparsers.add_parser("dense")
    dense.add_argument("--manifest", type=Path, required=True)
    dense.add_argument("--attestation", type=Path)
    args = parser.parse_args()

    if args.command == "dataset":
        issues = dataset_manifest_issues(_load(args.manifest), _resolve_case_documents(args.manifest))
    else:
        attestation = _load(args.attestation) if args.attestation else None
        issues = dense_manifest_issues(_load(args.manifest), attestation)
    print(json.dumps({"valid": not issues, "issues": issues}, ensure_ascii=False, indent=2))
    return 0 if not issues else 1


if __name__ == "__main__":
    raise SystemExit(main())
