"""Fail-closed independence and provenance gates for 043 evaluation (T028).

The functions here consume synthetic or persisted *metadata* through arguments;
they never read gold, media, a platform database or a model. Fresh execution
forbids every pre-existing case-level derivative. Longitudinal history is a
separate, fully fingerprinted protocol and can never become fresh certification.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping

from pydantic import BaseModel, ValidationError

from .schema import (
    CURRENT_ATTEMPT_ARTIFACTS,
    FRESH_FORBIDDEN_ARTIFACTS,
    ExecutionProtocol,
    HistoryManifest,
    IndependenceCheck,
    Producer,
)

VALIDATOR_VERSION = "043-independence@1"
_PROTOCOL_CODES = {
    "preexisting_case_artifact",
    "answer_like_memory",
    "undeclared_history",
    "history_provenance_invalid",
    "current_attempt_provenance_invalid",
    "gold_related_history",
    "generic_asset_case_leak",
    "forbidden_index_access",
    "unapproved_memory_access",
    "withdrawn_memory_access",
}
_INDEPENDENCE_CODES = {
    "platform_report",
    "task_answer",
    "human_review_witness",
    "platform_memory",
    "near_duplicate_leak",
    "same_source_split_leak",
    "unapproved_exception",
    "preexisting_case_artifact",
    "answer_like_memory",
    "undeclared_history",
    "history_provenance_invalid",
    "gold_related_history",
    "generic_asset_case_leak",
}
_CHECKED_INPUTS = [
    "platform_reports",
    "task_answers",
    "human_review_witnesses",
    "platform_memory",
    "source_splits",
    "near_duplicates",
    "prior_case_observations",
    "prior_case_measurements",
    "derived_indexes",
    "derived_semantic_artifacts",
    "entity_timelines",
    "instance_ledgers",
    "answer_like_memories",
    "evidence_units",
    "generic_static_assets",
    "current_attempt_artifacts",
]
_ARTIFACT_INDEPENDENCE_CODE = {
    "platform_report": "platform_report",
    "task_answer": "task_answer",
    "human_review_witness": "human_review_witness",
    "answer_like_memory": "answer_like_memory",
}
_INDEX_CLASSES = {"preexisting_index", "current_attempt_index", "evidence_unit"}
_HISTORY_ACCESS_CODES = {
    "undeclared_history",
    "unapproved_memory_access",
    "withdrawn_memory_access",
}


def _dict(value: Any) -> dict[str, Any]:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="python")
    if isinstance(value, Mapping):
        return dict(value)
    return {}


def _unique(values: Iterable[str]) -> list[str]:
    return list(dict.fromkeys(values))


def _case_independence_payload(case: Mapping[str, Any]) -> Mapping[str, Any]:
    value = case.get("independence")
    return value if isinstance(value, Mapping) else {}


def _independence_check(
    *,
    independent: bool,
    codes: Iterable[str],
    witness_leak: bool,
) -> IndependenceCheck:
    allowed = [code for code in _unique(codes) if code in _INDEPENDENCE_CODES]
    return IndependenceCheck(
        case_independent=independent,
        violation_codes=allowed,
        checked_inputs=list(_CHECKED_INPUTS),
        witness_leak_detected=witness_leak,
        validator_version=VALIDATOR_VERSION,
    )


def audit_case_independence(case: Mapping[str, Any]) -> IndependenceCheck:
    """Audit gold origin and platform task/report/witness provenance.

    Platform-produced gold is valid only in the explicitly non-independent
    regression population. A declaration cannot be used to relabel it as dev/test
    independent human raw-media gold.
    """

    data = _dict(case)
    split = data.get("split")
    gold = _case_independence_payload(data)
    codes: list[str] = []
    if gold.get("platform_task_id") is not None:
        codes.append("task_answer")
    if gold.get("platform_report_id") is not None:
        codes.append("platform_report")
    witnesses = gold.get("witness_ids")
    witness_leak = bool(witnesses) or gold.get("system_output_seen") is True
    if witnesses:
        codes.append("human_review_witness")
    if gold.get("system_output_seen") is True:
        codes.extend(["platform_memory", "unapproved_exception"])

    declared_independent = gold.get("independent") is True
    human_gold = gold.get("gold_origin") == "human_raw_media"
    if split in {"dev", "test"}:
        if not declared_independent or not human_gold:
            codes.append("unapproved_exception")
        independent = declared_independent and human_gold and not codes
    elif split == "non_independent_regression":
        # Regression provenance remains visible, but is never independent.
        independent = False
        if declared_independent:
            codes.append("unapproved_exception")
    else:
        independent = False
        codes.append("unapproved_exception")
    if human_gold is False and split in {"dev", "test"}:
        codes.append("unapproved_exception")
    return _independence_check(
        independent=independent and not _unique(codes),
        codes=codes,
        witness_leak=witness_leak,
    )


@dataclass(frozen=True)
class DatasetIndependenceAudit:
    valid: bool
    violation_codes: list[str] = field(default_factory=list)
    case_results: dict[str, IndependenceCheck] = field(default_factory=dict)
    issues: list[str] = field(default_factory=list)


def _sources(case: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    result: list[Mapping[str, Any]] = []
    for key in ("source", "additional_sources"):
        value = case.get(key)
        if isinstance(value, Mapping):
            result.append(value)
        elif isinstance(value, (list, tuple)):
            result.extend(item for item in value if isinstance(item, Mapping))
    return result


def _source_leak(left: Mapping[str, Any], right: Mapping[str, Any]) -> bool:
    for field_name in (
        "source_video_id",
        "source_group_id",
        "scene_id",
        "capture_session_id",
        "independence_group_id",
    ):
        if left.get(field_name) and left.get(field_name) == right.get(field_name):
            return True
    left_hash, right_hash = left.get("sha256"), right.get("sha256")
    return bool(left_hash and right_hash and str(left_hash).lower() == str(right_hash).lower())


def _pair_matches(
    pair: tuple[str, str],
    left_case: Mapping[str, Any],
    right_case: Mapping[str, Any],
) -> bool:
    left_ids = {str(left_case.get("case_id", ""))}
    right_ids = {str(right_case.get("case_id", ""))}
    left_ids.update(str(source.get("source_video_id", "")) for source in _sources(left_case))
    right_ids.update(str(source.get("source_video_id", "")) for source in _sources(right_case))
    return (pair[0] in left_ids and pair[1] in right_ids) or (
        pair[1] in left_ids and pair[0] in right_ids
    )


def audit_dataset_independence(
    cases: Iterable[Mapping[str, Any]],
    *,
    near_duplicate_pairs: Iterable[tuple[str, str]] = (),
) -> DatasetIndependenceAudit:
    """Check dev/test source-group, scene, content-hash and near-duplicate isolation."""

    rows = [_dict(case) for case in cases]
    duplicate_pairs = tuple(
        (str(pair[0]), str(pair[1]))
        for pair in near_duplicate_pairs
        if isinstance(pair, (list, tuple)) and len(pair) == 2
    )
    results: dict[str, IndependenceCheck] = {}
    codes: list[str] = []
    issues: list[str] = []
    for index, case in enumerate(rows):
        case_id = str(case.get("case_id") or f"row_{index}")
        result = audit_case_independence(case)
        results[case_id] = result
        if case.get("split") in {"dev", "test"} and (
            not result.case_independent or result.violation_codes
        ):
            codes.extend(result.violation_codes or ["unapproved_exception"])
            issues.append(f"case_independence:{case_id}")

    dev = [case for case in rows if case.get("split") == "dev"]
    test = [case for case in rows if case.get("split") == "test"]
    for left in dev:
        for right in test:
            if any(_source_leak(one, other) for one in _sources(left) for other in _sources(right)):
                codes.append("same_source_split_leak")
                issues.append(f"same_source_split:{left.get('case_id')}:{right.get('case_id')}")
            if any(
                _pair_matches(pair, left, right)
                for pair in duplicate_pairs
            ):
                codes.append("near_duplicate_leak")
                issues.append(f"near_duplicate:{left.get('case_id')}:{right.get('case_id')}")
    unique_codes = _unique(codes)
    return DatasetIndependenceAudit(
        valid=not unique_codes,
        violation_codes=unique_codes,
        case_results=results,
        issues=_unique(issues),
    )


@dataclass(frozen=True)
class HistoryAudit:
    valid: bool
    violation_codes: list[str] = field(default_factory=list)
    issues: list[str] = field(default_factory=list)
    manifest: HistoryManifest | None = None

    @property
    def provenance_complete(self) -> bool:
        return not {
            "history_provenance_invalid",
            "gold_related_history",
        }.intersection(self.violation_codes)

    @property
    def access_audit_passed(self) -> bool:
        return not _HISTORY_ACCESS_CODES.intersection(self.violation_codes)


def _expected_fingerprint(value: Any) -> dict[str, Any]:
    return _dict(value)


def audit_history_manifest(
    manifest: Mapping[str, Any] | HistoryManifest,
    *,
    expected_source_hashes: Mapping[str, str] | None = None,
    expected_fingerprints: Mapping[str, Mapping[str, Any] | Any] | None = None,
    accessed_history_ids: Iterable[str] = (),
) -> HistoryAudit:
    """Validate every longitudinal entry and every actual history read.

    Fingerprint mismatch (including a stale index generation), unapproved
    negative memory, withdrawn/stale/invalid entries and undeclared reads all
    fail closed. Passing this audit never grants fresh independence.
    """

    raw = _dict(manifest)
    codes: list[str] = []
    issues: list[str] = []
    entries_value = raw.get("entries")
    entries = entries_value if isinstance(entries_value, list) else []
    if not entries:
        codes.append("history_provenance_invalid")
        issues.append("history_entries_empty")

    accessed = tuple(accessed_history_ids)
    known_ids: set[str] = set()
    seed_policy = _dict(raw.get("seed_policy"))
    for index, entry_value in enumerate(entries):
        entry = _dict(entry_value)
        history_id = str(entry.get("history_id") or f"entry_{index}")
        known_ids.add(history_id)
        source_id = str(entry.get("source_video_id", ""))
        if entry.get("gold_witness_access") is not False or seed_policy.get(
            "gold_witness_access", False
        ) is not False:
            codes.append("gold_related_history")
            issues.append(f"gold_witness_access:{history_id}")

        if expected_source_hashes is not None:
            expected_hash = expected_source_hashes.get(source_id)
            actual_hash = entry.get("source_content_sha256")
            if expected_hash is None or str(actual_hash).lower() != str(expected_hash).lower():
                codes.append("history_provenance_invalid")
                issues.append(f"source_hash_mismatch:{history_id}")
        if expected_fingerprints is not None:
            expected = expected_fingerprints.get(source_id)
            if expected is None:
                codes.append("history_provenance_invalid")
                issues.append(f"missing_expected_fingerprint:{history_id}")
            else:
                expected_data = _expected_fingerprint(expected)
                actual_data = _dict(entry.get("fingerprint"))
                fields = (
                    "content_hash",
                    "timebase_version",
                    "index_version",
                    "criteria_version",
                    "model_profile_id",
                    "tool_versions",
                    "prompt_version",
                )
                for field_name in fields:
                    if actual_data.get(field_name) != expected_data.get(field_name):
                        codes.append("history_provenance_invalid")
                        issues.append(f"stale_fingerprint:{field_name}")

        if history_id in accessed:
            if entry.get("withdrawn") is True or entry.get("validity") == "withdrawn":
                codes.append("withdrawn_memory_access")
                issues.append(f"withdrawn_read:{history_id}")
            elif entry.get("validity") != "active" or entry.get("access_policy") != "read_allowed":
                codes.append("history_provenance_invalid")
                issues.append(f"inactive_or_forbidden_read:{history_id}")
            if entry.get("artifact_kind") == "negative_memory" and entry.get("approval_status") != "approved":
                codes.append("unapproved_memory_access")
                issues.append(f"unapproved_negative_memory:{history_id}")
        elif (
            entry.get("artifact_kind") == "negative_memory"
            and entry.get("access_policy") == "read_allowed"
            and entry.get("approval_status") != "approved"
        ):
            # A readable unapproved entry is invalid configuration even if the
            # access log is incomplete; the incomplete log must not whitewash it.
            codes.append("unapproved_memory_access")
            issues.append(f"unapproved_negative_memory:{history_id}")

    for history_id in accessed:
        if history_id not in known_ids:
            codes.append("undeclared_history")
            issues.append(f"undeclared_history_read:{history_id}")

    parsed: HistoryManifest | None = None
    try:
        parsed = HistoryManifest.model_validate(raw)
    except ValidationError:
        codes.append("history_provenance_invalid")
        issues.append("history_schema_invalid")

    if raw.get("protocol_mode") != "longitudinal_memory":
        codes.append("history_provenance_invalid")
        issues.append("history_protocol_mismatch")
    unique_codes = [code for code in _unique(codes) if code in _PROTOCOL_CODES]
    return HistoryAudit(
        valid=not unique_codes,
        violation_codes=unique_codes,
        issues=_unique(issues),
        manifest=parsed,
    )


def _audit_current_attempt(
    manifest: Mapping[str, Any] | None,
    *,
    protocol: Mapping[str, Any],
    run_id: str | None,
    attempt_id: str | None,
    expected_source_hashes: Mapping[str, str] | None,
) -> list[str]:
    if manifest is None:
        return ["current_attempt_manifest_missing"]
    raw = _dict(manifest)
    errors: list[str] = []
    if not run_id or not attempt_id:
        errors.append("current_attempt_identity_required")
    if raw.get("run_id") != run_id:
        errors.append("current_attempt_run_mismatch")
    if raw.get("attempt_id") != attempt_id:
        errors.append("current_attempt_id_mismatch")
    if raw.get("manifest_ref") != protocol.get("current_attempt_manifest_ref"):
        errors.append("current_attempt_manifest_ref_mismatch")
    if raw.get("sha256") != protocol.get("current_attempt_manifest_sha256"):
        errors.append("current_attempt_manifest_hash_mismatch")

    entries = raw.get("entries")
    if not isinstance(entries, list) or not entries:
        return _unique([*errors, "current_attempt_entries_empty"])
    accessed_classes = set(protocol.get("accessed_artifact_classes") or [])
    current_classes = accessed_classes.intersection(CURRENT_ATTEMPT_ARTIFACTS)
    provenanced_classes: set[str] = set()
    artifact_refs: set[str] = set()
    for index, entry_value in enumerate(entries):
        entry = _dict(entry_value)
        artifact_class = entry.get("artifact_class")
        if artifact_class not in CURRENT_ATTEMPT_ARTIFACTS or artifact_class not in current_classes:
            errors.append(f"current_attempt_artifact_not_accessed:{index}")
        else:
            provenanced_classes.add(str(artifact_class))
        artifact_ref = entry.get("artifact_ref")
        if not artifact_ref or artifact_ref in artifact_refs:
            errors.append(f"current_attempt_artifact_ref_invalid:{index}")
        artifact_refs.add(str(artifact_ref))
        if not isinstance(entry.get("artifact_sha256"), str) or len(entry["artifact_sha256"]) != 64:
            errors.append(f"current_attempt_artifact_hash_invalid:{index}")
        source_id = str(entry.get("source_video_id", ""))
        expected_hash = (expected_source_hashes or {}).get(source_id)
        if expected_hash is None or str(entry.get("source_content_sha256", "")).lower() != str(expected_hash).lower():
            errors.append(f"current_attempt_media_hash_mismatch:{index}")
        parents = entry.get("parent_refs")
        if not isinstance(parents, list) or not parents or any(not parent for parent in parents):
            errors.append(f"current_attempt_parent_missing:{index}")
        if entry.get("derived_from_raw_media") is not True:
            errors.append(f"current_attempt_not_raw_derivative:{index}")
        try:
            Producer.model_validate(entry.get("producer"))
        except ValidationError:
            errors.append(f"current_attempt_producer_invalid:{index}")
    for artifact_class in current_classes - provenanced_classes:
        errors.append(f"current_attempt_artifact_provenance_missing:{artifact_class}")
    return _unique(errors)


@dataclass(frozen=True)
class ExecutionIndependenceAudit:
    protocol: ExecutionProtocol
    independence: IndependenceCheck
    protocol_valid: bool
    independent_run: bool
    certification_eligible: bool
    issues: list[str] = field(default_factory=list)
    history: HistoryAudit | None = None


def _protocol_payload(raw: Mapping[str, Any], valid: bool, codes: list[str], forbidden: bool) -> dict[str, Any]:
    mode = raw.get("mode", "fresh_independent")
    return {
        "mode": mode,
        "protocol_version": raw.get("protocol_version", "043-execution-protocol@1"),
        "protocol_valid": valid,
        "preexisting_case_artifact_policy": raw.get(
            "preexisting_case_artifact_policy",
            {
                "fresh_independent": "forbid_all",
                "longitudinal_memory": "allow_declared_history_only",
                "non_independent_regression": "allow_regression_only",
            }.get(str(mode), "forbid_all"),
        ),
        "current_attempt_artifact_policy": raw.get(
            "current_attempt_artifact_policy",
            "regression_unrestricted" if mode == "non_independent_regression" else "allow_provenanced_raw_media_derivatives",
        ),
        "generic_asset_manifest_ref": raw.get("generic_asset_manifest_ref"),
        "generic_asset_manifest_sha256": raw.get("generic_asset_manifest_sha256"),
        "current_attempt_manifest_ref": raw.get("current_attempt_manifest_ref"),
        "current_attempt_manifest_sha256": raw.get("current_attempt_manifest_sha256"),
        "history_manifest": raw.get("history_manifest"),
        "accessed_artifact_classes": list(raw.get("accessed_artifact_classes") or []),
        "forbidden_access_detected": forbidden,
        "violation_codes": [code for code in _unique(codes) if code in _PROTOCOL_CODES],
    }


def _construct_protocol(payload: Mapping[str, Any]) -> ExecutionProtocol:
    try:
        return ExecutionProtocol.model_validate(payload)
    except ValidationError:
        # An audit must be able to represent the invalid input without repairing
        # it. model_construct is intentionally limited to this failure report.
        return ExecutionProtocol.model_construct(**dict(payload))


def audit_execution_protocol(
    protocol: Mapping[str, Any] | ExecutionProtocol,
    *,
    arm: Mapping[str, Any] | Any,
    current_attempt_manifest: Mapping[str, Any] | None = None,
    history_manifest: Mapping[str, Any] | HistoryManifest | None = None,
    expected_source_hashes: Mapping[str, str] | None = None,
    expected_fingerprints: Mapping[str, Mapping[str, Any] | Any] | None = None,
    accessed_history_ids: Iterable[str] = (),
    near_duplicate_asset_ids: Iterable[str] = (),
    run_id: str | None = None,
    attempt_id: str | None = None,
) -> ExecutionIndependenceAudit:
    """Audit actual accesses and provenance, then recompute protocol validity."""

    raw = _dict(protocol)
    arm_data = _dict(arm)
    mode = raw.get("mode", "fresh_independent")
    accessed = set(raw.get("accessed_artifact_classes") or [])
    accessed_history = tuple(accessed_history_ids)
    protocol_codes = [code for code in raw.get("violation_codes") or [] if code in _PROTOCOL_CODES]
    independence_codes: list[str] = []
    issues: list[str] = []

    if raw.get("protocol_valid") is not True:
        issues.append("declared_protocol_invalid")
    if raw.get("forbidden_access_detected") is True:
        issues.append("declared_forbidden_access")
        independence_codes.append("unapproved_exception")

    expected_policy = {
        "fresh_independent": "forbid_all",
        "longitudinal_memory": "allow_declared_history_only",
        "non_independent_regression": "allow_regression_only",
    }.get(str(mode))
    if expected_policy is None or raw.get("preexisting_case_artifact_policy") != expected_policy:
        protocol_codes.append("undeclared_history")
        issues.append("preexisting_policy_mismatch")

    history_policy = _dict(arm_data.get("history_policy"))
    if history_policy.get("protocol_mode") != mode:
        protocol_codes.append("undeclared_history")
        issues.append("arm_protocol_mismatch")

    if mode == "fresh_independent":
        forbidden = accessed.intersection(FRESH_FORBIDDEN_ARTIFACTS)
        if forbidden:
            protocol_codes.append("preexisting_case_artifact")
            issues.extend(f"fresh_forbidden_artifact:{name}" for name in sorted(forbidden))
        for artifact_class in sorted(accessed):
            if artifact_class in _ARTIFACT_INDEPENDENCE_CODE:
                code = _ARTIFACT_INDEPENDENCE_CODE[artifact_class]
                independence_codes.append(code)
                if artifact_class == "answer_like_memory":
                    protocol_codes.append("answer_like_memory")
            elif artifact_class in FRESH_FORBIDDEN_ARTIFACTS:
                independence_codes.append("preexisting_case_artifact")
        if raw.get("history_manifest") is not None or accessed_history:
            protocol_codes.append("undeclared_history")
            independence_codes.append("undeclared_history")
            issues.append("fresh_history_present")
        if history_policy.get("real_history") is not False or history_policy.get("history_ref") is not None:
            protocol_codes.append("undeclared_history")
            issues.append("fresh_arm_history_present")
        if arm_data.get("arm_id") == "no_memory":
            independence_codes.append("unapproved_exception")
            issues.append("invalid_baseline_arm")
        if arm_data.get("arm_id") == "no_index":
            if raw.get("current_attempt_artifact_policy") != "allow_except_index_and_catalog":
                protocol_codes.append("forbidden_index_access")
                issues.append("no_index_policy_mismatch")
            if accessed.intersection(_INDEX_CLASSES):
                protocol_codes.append("forbidden_index_access")
                issues.append("no_index_catalog_read")
    elif mode == "longitudinal_memory":
        protocol_codes.append("undeclared_history") if raw.get("history_manifest") is None else None
        if raw.get("history_manifest") is None:
            issues.append("longitudinal_history_ref_missing")
        if arm_data.get("arm_id") == "unified" and history_policy.get("real_history") is not True:
            protocol_codes.append("history_provenance_invalid")
            issues.append("memory_arm_real_history_missing")
        if arm_data.get("arm_id") == "no_memory":
            if history_policy.get("real_history") is not False or accessed_history:
                protocol_codes.append("undeclared_history")
                issues.append("no_memory_history_present")
            if accessed.intersection(FRESH_FORBIDDEN_ARTIFACTS):
                protocol_codes.append("undeclared_history")
                issues.append("no_memory_cross_turn_artifact")
    elif mode != "non_independent_regression":
        protocol_codes.append("undeclared_history")
        issues.append("unknown_protocol_mode")

    current_classes = accessed.intersection(CURRENT_ATTEMPT_ARTIFACTS)
    if current_classes:
        current_errors = _audit_current_attempt(
            current_attempt_manifest,
            protocol=raw,
            run_id=run_id,
            attempt_id=attempt_id,
            expected_source_hashes=expected_source_hashes,
        )
        if current_errors:
            protocol_codes.append("current_attempt_provenance_invalid")
            issues.extend(current_errors)
    if raw.get("current_attempt_artifact_policy") == "no_derived_artifacts" and current_classes:
        protocol_codes.append("current_attempt_provenance_invalid")
        issues.append("current_derivatives_disabled")

    history_audit: HistoryAudit | None = None
    if history_manifest is not None:
        history_audit = audit_history_manifest(
            history_manifest,
            expected_source_hashes=expected_source_hashes,
            expected_fingerprints=expected_fingerprints,
            accessed_history_ids=accessed_history,
        )
        if mode == "longitudinal_memory":
            protocol_codes.extend(history_audit.violation_codes)
            issues.extend(history_audit.issues)
            if "gold_related_history" in history_audit.violation_codes:
                independence_codes.append("gold_related_history")
            if not history_audit.provenance_complete:
                independence_codes.append("history_provenance_invalid")

        history_ref = _dict(raw.get("history_manifest"))
        history_raw = _dict(history_manifest)
        entries = history_raw.get("entries") if isinstance(history_raw.get("entries"), list) else []
        if mode == "longitudinal_memory" and history_ref:
            answer_like_count = sum(entry.get("answer_like") is True for entry in entries if isinstance(entry, Mapping))
            if (
                history_ref.get("manifest_ref") != history_raw.get("manifest_id")
                and history_ref.get("manifest_ref") != history_raw.get("manifest_ref")
            ):
                # A controlled external ref is allowed when explicitly supplied
                # in the history document; manifest_id alone is not a path.
                if history_raw.get("manifest_ref") is not None:
                    protocol_codes.append("history_provenance_invalid")
                    issues.append("history_manifest_ref_mismatch")
            if history_ref.get("sha256") != history_raw.get("content_hash"):
                protocol_codes.append("history_provenance_invalid")
                issues.append("history_manifest_hash_mismatch")
            if history_policy.get("real_history") is True and (
                history_ref.get("manifest_ref") != history_policy.get("history_ref")
                or history_ref.get("sha256") != history_policy.get("history_manifest_sha256")
            ):
                protocol_codes.append("history_provenance_invalid")
                issues.append("history_arm_binding_mismatch")
            if history_ref.get("gold_witness_access") is not False:
                protocol_codes.append("gold_related_history")
                independence_codes.append("gold_related_history")
                issues.append("history_ref_gold_witness_access")
            if (
                history_ref.get("provenance_complete") is not True
                or history_ref.get("access_audit_passed") is not True
            ):
                protocol_codes.append("history_provenance_invalid")
                issues.append("history_ref_attestation_incomplete")
            if history_ref.get("entries_count") != len(entries) or history_ref.get(
                "answer_like_entries"
            ) != answer_like_count:
                protocol_codes.append("history_provenance_invalid")
                issues.append("history_manifest_counts_mismatch")
            if history_ref.get("origin_mode") not in {"fresh_independent", "longitudinal_memory"}:
                protocol_codes.append("history_provenance_invalid")
                issues.append("history_origin_mode_mismatch")

    if accessed.intersection({"generic_static_asset", "knowledge_pack"}):
        generic_raw = _dict(history_manifest)
        assets = generic_raw.get("generic_assets")
        if not isinstance(assets, list) or not assets:
            protocol_codes.append("generic_asset_case_leak")
            issues.append("generic_asset_manifest_missing")
        else:
            near_duplicates = set(near_duplicate_asset_ids)
            for asset_value in assets:
                asset = _dict(asset_value)
                asset_id = str(asset.get("asset_id", ""))
                if (
                    asset.get("access_policy") != "read_allowed"
                    or asset.get("case_content_review") != "passed"
                    or asset.get("contains_case_content") is not False
                    or asset_id in near_duplicates
                ):
                    protocol_codes.append("generic_asset_case_leak")
                    independence_codes.append("generic_asset_case_leak")
                    issues.append(f"generic_asset_not_clean:{asset_id}")
        if generic_raw.get("content_hash") != raw.get("generic_asset_manifest_sha256"):
            protocol_codes.append("generic_asset_case_leak")
            issues.append("generic_asset_hash_mismatch")

    witness_leak = (
        "human_review_witness" in accessed
        or "human_review_witness" in independence_codes
        or "gold_related_history" in protocol_codes
    )
    if "human_review_witness" in accessed:
        independence_codes.append("human_review_witness")
    if "platform_report" in accessed:
        independence_codes.append("platform_report")
    if "task_answer" in accessed:
        independence_codes.append("task_answer")
    if "answer_like_memory" in accessed:
        independence_codes.append("answer_like_memory")

    valid = not protocol_codes and not independence_codes and not issues
    independent = bool(valid and mode == "fresh_independent")
    normalized = _construct_protocol(
        _protocol_payload(
            raw,
            valid,
            _unique(protocol_codes),
            forbidden=bool(protocol_codes or independence_codes),
        )
    )
    independence = _independence_check(
        independent=independent,
        codes=independence_codes,
        witness_leak=witness_leak,
    )
    return ExecutionIndependenceAudit(
        protocol=normalized,
        independence=independence,
        protocol_valid=valid,
        independent_run=independent,
        certification_eligible=independent,
        issues=_unique(issues),
        history=history_audit,
    )


# Descriptive aliases used by offline dataset/run linters.
check_dataset_independence = audit_dataset_independence
validate_history_manifest = audit_history_manifest
validate_execution_independence = audit_execution_protocol
validate_fresh_independence = audit_execution_protocol


__all__ = [
    "DatasetIndependenceAudit",
    "ExecutionIndependenceAudit",
    "HistoryAudit",
    "VALIDATOR_VERSION",
    "audit_case_independence",
    "audit_dataset_independence",
    "audit_execution_protocol",
    "audit_history_manifest",
    "check_dataset_independence",
    "validate_execution_independence",
    "validate_fresh_independence",
    "validate_history_manifest",
]
