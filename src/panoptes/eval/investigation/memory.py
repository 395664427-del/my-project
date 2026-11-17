"""Offline three-round longitudinal-memory evaluation for 043 (T102).

The executor is injected by the caller and must be offline.  This module never
opens media, reads gold, or creates a model client.  A real, persisted history
manifest is validated before execution; an empty/missing manifest is therefore
``INCOMPLETE`` evidence, not a measured zero-quality arm.

Round one is retained for provenance and cost only.  Only rounds two and three
enter the paired quality and repeated-compute comparison.  Every attempt is a
canonical :mod:`run` record, so replay can reproduce both JSONL and report bytes
without invoking the executor again.
"""

from __future__ import annotations

from copy import deepcopy
import json
import math
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping

from .baselines import MEMORY_STORES, eligible_arm_ids
from .independence import audit_history_manifest
from .outcomes import safe_ratio
from .run import (
    COST_USAGE_DIMENSIONS,
    aggregate_costs,
    authorize_cost,
    build_run_fingerprint,
    canonical_json,
    execute_offline_attempt,
    read_attempt_jsonl,
    replay_jsonl,
    seal_attempt_record,
    write_attempt_jsonl,
)
from .schema import FRESH_FORBIDDEN_ARTIFACTS
from .statistics import DEFAULT_REPLICATES, DEFAULT_SEED, paired_cluster_bootstrap

MEMORY_REPORT_VERSION = "043-longitudinal-memory-report@1"
MEMORY_PLAN_VERSION = "043-longitudinal-memory-plan@1"
MEMORY_PROTOCOL_VERSION = "043-execution-protocol@2"
MEMORY_COMPARISON_GROUP = "longitudinal_memory"
ROUNDS = (1, 2, 3)
COMPARISON_ROUNDS = (2, 3)
ARMS = ("unified", "no_memory")
FOLLOWUP_TASK_TYPE = "longitudinal_followup"
REPEAT_MEDIA_METRIC = "media_recompute_count"
REPEAT_MODEL_METRIC = "model_recompute_count"


def empty_memory_state() -> dict[str, list[Any]]:
    """Return the explicit per-round no-memory clear attestation shape.

    An executor must return this attestation as an observed fact.  The evaluator
    never inserts it on behalf of a no-memory attempt.
    """

    return {store: [] for store in MEMORY_STORES}


def _history_audit_dict(audit: Any) -> dict[str, Any]:
    return {
        "valid": audit.valid,
        "violation_codes": list(audit.violation_codes),
        "issues": list(audit.issues),
        "provenance_complete": audit.provenance_complete,
        "access_audit_passed": audit.access_audit_passed,
    }


def _missing_history_audit() -> dict[str, Any]:
    return {
        "valid": False,
        "violation_codes": ["history_provenance_invalid"],
        "issues": ["history_entries_empty"],
        "provenance_complete": False,
        "access_audit_passed": False,
    }


def _known_nonnegative(value: Any) -> bool:
    return type(value) in {int, float} and math.isfinite(value) and value >= 0


def _is_cleared(value: Any) -> bool:
    return value is None or value is False or value == 0 or value == [] or value == {} or value == ()


def _attempt_identity(attempt: Mapping[str, Any]) -> dict[str, Any]:
    data = deepcopy(dict(attempt))
    data.update({
        "run_id": attempt.get("run_id"),
        "attempt_id": attempt.get("attempt_id"),
        "case_id": attempt.get("case_id"),
        "arm_id": attempt.get("arm_id"),
        "attempt_index": attempt.get("attempt_index"),
        "round_index": attempt.get("round_index"),
        "comparison_group_id": attempt.get("comparison_group_id", MEMORY_COMPARISON_GROUP),
        "source_group_id": attempt.get("source_group_id"),
        "protocol_mode": attempt.get("protocol_mode", MEMORY_COMPARISON_GROUP),
    })
    return data


def _validate_plan(attempts: Iterable[Mapping[str, Any]]) -> tuple[list[dict[str, Any]], list[str], list[str]]:
    rows = [_attempt_identity(row) for row in attempts]
    incomplete: list[str] = []
    blocked: list[str] = []
    if not rows:
        return rows, ["three_round_pairing_invalid"], blocked

    required_strings = ("run_id", "attempt_id", "case_id", "arm_id", "source_group_id")
    keys: set[tuple[str, str, int, str]] = set()
    attempt_ids: set[str] = set()
    expected_pairs: dict[tuple[str, str], set[tuple[int, str]]] = {}
    for row in rows:
        if any(not isinstance(row.get(name), str) or not row.get(name) for name in required_strings):
            incomplete.append("attempt_identity_or_source_group_required")
            continue
        arm = row["arm_id"]
        round_index = row["round_index"]
        if arm not in ARMS or type(round_index) is not int or round_index not in ROUNDS:
            incomplete.append("longitudinal_arm_or_round_invalid")
        if row["attempt_index"] != round_index:
            incomplete.append("round_attempt_index_mismatch")
        if row["protocol_mode"] == "fresh_independent" and arm == "no_memory":
            blocked.append("no_memory_fresh_ineligible")
        elif row["protocol_mode"] != MEMORY_COMPARISON_GROUP:
            blocked.append("longitudinal_protocol_required")
        key = (row["case_id"], arm, row["attempt_index"], row["comparison_group_id"])
        if key in keys or row["attempt_id"] in attempt_ids:
            incomplete.append("duplicate_longitudinal_attempt")
        keys.add(key)
        attempt_ids.add(row["attempt_id"])
        expected_pairs.setdefault((row["case_id"], row["comparison_group_id"]), set()).add(
            (round_index, arm)
        )

    required = {(round_index, arm) for round_index in ROUNDS for arm in ARMS}
    if any(pair != required for pair in expected_pairs.values()):
        incomplete.append("three_round_pairing_invalid")
    if "no_memory" not in eligible_arm_ids("longitudinal_memory"):
        blocked.append("no_memory_fresh_ineligible")
    return rows, list(dict.fromkeys(incomplete)), list(dict.fromkeys(blocked))


def _frozen_configuration(
    configuration: Mapping[str, Any] | None,
    attempts: list[dict[str, Any]],
    history_manifest: Mapping[str, Any] | None,
    expected_source_hashes: Mapping[str, str] | None,
    expected_fingerprints: Mapping[str, Mapping[str, Any]] | None,
) -> dict[str, Any]:
    return {
        **deepcopy(dict(configuration or {})),
        "schema_version": MEMORY_PLAN_VERSION,
        "protocol_mode": MEMORY_COMPARISON_GROUP,
        "protocol_version": MEMORY_PROTOCOL_VERSION,
        "arms": list(ARMS),
        "rounds": list(ROUNDS),
        "comparison_rounds": list(COMPARISON_ROUNDS),
        "planned_attempts": attempts,
        "history_manifest": deepcopy(dict(history_manifest)) if history_manifest is not None else None,
        "expected_source_hashes": deepcopy(dict(expected_source_hashes or {})),
        "expected_fingerprints": deepcopy(dict(expected_fingerprints or {})),
    }


def _preflight_history(
    history_manifest: Mapping[str, Any] | None,
    expected_source_hashes: Mapping[str, str] | None,
    expected_fingerprints: Mapping[str, Mapping[str, Any]] | None,
) -> tuple[dict[str, Any], list[str]]:
    if history_manifest is None:
        return _missing_history_audit(), ["real_history_manifest_required"]
    issues: list[str] = []
    if not expected_source_hashes:
        issues.append("expected_source_hashes_required")
    if not expected_fingerprints:
        issues.append("expected_fingerprints_required")
    entries = history_manifest.get("entries")
    accessed = [
        str(entry.get("history_id"))
        for entry in entries or []
        if isinstance(entry, Mapping) and entry.get("history_id")
    ]
    audit = audit_history_manifest(
        history_manifest,
        expected_source_hashes=expected_source_hashes,
        expected_fingerprints=expected_fingerprints,
        # Every declared entry must be usable.  A withdrawn/unapproved entry
        # cannot be hidden by omitting it from the actual-access log.
        accessed_history_ids=accessed,
    )
    return _history_audit_dict(audit), issues


def _cost_delta(memory: Mapping[str, Any], control: Mapping[str, Any]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for dimension in COST_USAGE_DIMENSIONS:
        left = memory["usage"][dimension]
        right = control["usage"][dimension]
        result[dimension] = left - right if left is not None and right is not None else None
    left_decode = memory["media_decode_s"]
    right_decode = control["media_decode_s"]
    result["media_decode_s"] = (
        left_decode - right_decode if left_decode is not None and right_decode is not None else None
    )
    return result


def _reduction(memory: float | int, control: float | int) -> float | None:
    if control == 0:
        return None
    return 1.0 - (memory / control)


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(canonical_json(value) + "\n", encoding="utf-8")


def _empty_strict_by_round() -> dict[int, dict[str, float | None]]:
    return {round_index: {arm: None for arm in ARMS} for round_index in ROUNDS}


def _base_report(
    *,
    fingerprint: Mapping[str, Any],
    history_audit: Mapping[str, Any],
    cost_authorization: Mapping[str, Any],
    status: str,
    incomplete_reasons: list[str],
    blocked_reason: str | None,
) -> dict[str, Any]:
    return {
        "schema_version": MEMORY_REPORT_VERSION,
        "status": status,
        "publishable": status == "COMPLETE",
        "quality_conclusion": None,
        "real_model_run": False,
        "protocol_mode": MEMORY_COMPARISON_GROUP,
        "independent_run": False,
        "certification_eligible": False,
        "rounds": list(ROUNDS),
        "comparison_rounds": list(COMPARISON_ROUNDS),
        "round_one_role": "provenance_and_cost_only",
        "blocked_reason": blocked_reason,
        "incomplete_reasons": incomplete_reasons,
        "run_fingerprint": deepcopy(dict(fingerprint)),
        "history_audit": deepcopy(dict(history_audit)),
        "cost_authorization": deepcopy(dict(cost_authorization)),
        "strict_success": {
            "by_round": _empty_strict_by_round(),
            "memory": None,
            "no_memory": None,
            "drop": None,
            "drop_confidence_interval": None,
        },
        "repeat_compute": {
            "media_metric": REPEAT_MEDIA_METRIC,
            "model_metric": REPEAT_MODEL_METRIC,
            "by_round": {},
            "comparison_totals": {},
            "media_reduction": None,
            "model_reduction": None,
        },
        "paired_comparison": None,
        "cost": {
            "by_arm": {},
            "by_round": {},
            "maintenance_delta_memory_minus_no_memory": None,
            "unknown_is_null_not_zero": True,
        },
        "sc011": {
            "real_history_control_valid": False,
            "repeat_media_compute_reduction": None,
            "strict_success_rate_drop": None,
            "thresholds": {
                "minimum_repeat_media_compute_reduction": 0.5,
                "maximum_strict_success_rate_drop": 0.02,
            },
            "criteria_met": None,
            "quality_conclusion": None,
        },
        "fresh_certification": {
            "eligible": False,
            "sc008_eligible_attempts": 0,
            "sc009_eligible_attempts": 0,
            "result": None,
        },
    }


def _record_audit(
    record: Mapping[str, Any],
    attempt: Mapping[str, Any],
    history_manifest: Mapping[str, Any],
    expected_source_hashes: Mapping[str, str],
    expected_fingerprints: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    output = record.get("result") if isinstance(record.get("result"), Mapping) else {}
    arm = attempt["arm_id"]
    issues: list[str] = []
    if record.get("run_status") != "completed":
        issues.append("round_not_completed")
    strict_success = output.get("strict_success") if isinstance(output, Mapping) else None
    if type(strict_success) is not bool:
        issues.append("strict_success_boolean_required")
    for metric in (REPEAT_MEDIA_METRIC, REPEAT_MODEL_METRIC):
        if not _known_nonnegative(output.get(metric) if isinstance(output, Mapping) else None):
            issues.append(f"{metric}_known_nonnegative_required")
    reads = output.get("history_reads") if isinstance(output, Mapping) else None
    if not isinstance(reads, list) or any(not isinstance(item, str) or not item for item in reads):
        issues.append("history_reads_actual_log_required")
        reads = []
    accessed = output.get("accessed_artifact_classes") if isinstance(output, Mapping) else []
    if not isinstance(accessed, list):
        issues.append("accessed_artifact_classes_invalid")
        accessed = []

    history = None
    if arm == "unified":
        if not reads:
            issues.append("memory_arm_actual_history_read_required")
        history = audit_history_manifest(
            history_manifest,
            expected_source_hashes=expected_source_hashes,
            expected_fingerprints=expected_fingerprints,
            accessed_history_ids=reads,
        )
        if not history.valid:
            issues.extend(history.issues)
    else:
        if reads:
            issues.append("no_memory_cross_turn_history_read")
        if set(accessed).intersection(FRESH_FORBIDDEN_ARTIFACTS):
            issues.append("no_memory_cross_turn_artifact")
        state = output.get("memory_state") if isinstance(output, Mapping) else None
        if not isinstance(state, Mapping):
            issues.append("no_memory_cleared_state_required")
            state = {}
        for store in MEMORY_STORES:
            if store not in state:
                issues.append(f"no_memory_clear_attestation_missing:{store}")
            elif not _is_cleared(state[store]):
                issues.append(f"no_memory_store_not_cleared:{store}")

    return {
        "valid": not issues,
        "issues": list(dict.fromkeys(issues)),
        "round_index": attempt["round_index"],
        "arm_id": arm,
        "history_reads": list(reads),
        "history_audit": _history_audit_dict(history) if history is not None else None,
        "independent_run": False,
        "certification_eligible": False,
        "strict_success": strict_success if type(strict_success) is bool else None,
        REPEAT_MEDIA_METRIC: output.get(REPEAT_MEDIA_METRIC) if isinstance(output, Mapping) else None,
        REPEAT_MODEL_METRIC: output.get(REPEAT_MODEL_METRIC) if isinstance(output, Mapping) else None,
    }


def _build_report(
    records: list[dict[str, Any]],
    *,
    plan: Mapping[str, Any],
    preflight_issues: list[str],
    blocked_issues: list[str],
    history_audit: Mapping[str, Any],
    cost_authorization: Mapping[str, Any],
) -> dict[str, Any]:
    configuration = plan["configuration"]
    fingerprint = build_run_fingerprint(configuration)
    reasons = list(dict.fromkeys(preflight_issues))
    for record in records:
        audit = record.get("metadata", {}).get("longitudinal_memory", {})
        if audit.get("valid") is not True:
            attempt_id = record.get("attempt", {}).get("attempt_id", "unknown")
            reasons.append(f"attempt_invalid:{attempt_id}")
            reasons.extend(audit.get("issues") or ["attempt_audit_missing"])

    blocked_reason = ";".join(blocked_issues) if blocked_issues else None
    status = "BLOCKED" if blocked_issues else ("INCOMPLETE" if reasons else "COMPLETE")
    report = _base_report(
        fingerprint=fingerprint,
        history_audit=history_audit,
        cost_authorization=cost_authorization,
        status=status,
        incomplete_reasons=list(dict.fromkeys(reasons + blocked_issues)),
        blocked_reason=blocked_reason,
    )
    attempts = {row["attempt_id"]: row for row in configuration["planned_attempts"]}
    ordered = sorted(
        records,
        key=lambda record: (
            record["attempt"]["case_id"],
            record["attempt"].get("round_index", record["attempt"]["attempt_index"]),
            record["attempt"]["arm_id"],
            record["attempt"]["attempt_id"],
        ),
    )
    for round_index in ROUNDS:
        report["cost"]["by_round"][round_index] = {
            arm: aggregate_costs(
                record["cost"]
                for record in ordered
                if record["attempt"]["arm_id"] == arm
                and record["attempt"].get("round_index", record["attempt"]["attempt_index"]) == round_index
            )
            for arm in ARMS
        }
    report["cost"]["by_arm"] = {
        arm: aggregate_costs(record["cost"] for record in ordered if record["attempt"]["arm_id"] == arm)
        for arm in ARMS
    }
    if all(report["cost"]["by_arm"].get(arm) for arm in ARMS):
        report["cost"]["maintenance_delta_memory_minus_no_memory"] = _cost_delta(
            report["cost"]["by_arm"]["unified"], report["cost"]["by_arm"]["no_memory"]
        )

    if status != "COMPLETE":
        return report

    # Strict success is a per-round measured ratio.  Round one remains visible
    # but is never supplied to the paired comparison below.
    for round_index in ROUNDS:
        for arm in ARMS:
            selected = [
                record for record in ordered
                if record["attempt"]["arm_id"] == arm
                and record["attempt"].get("round_index", record["attempt"]["attempt_index"]) == round_index
            ]
            successes = sum(
                record["metadata"]["longitudinal_memory"]["strict_success"] is True
                for record in selected
            )
            report["strict_success"]["by_round"][round_index][arm] = safe_ratio(successes, len(selected))
            report["repeat_compute"]["by_round"].setdefault(round_index, {})[arm] = {
                "media": sum(
                    record["metadata"]["longitudinal_memory"][REPEAT_MEDIA_METRIC]
                    for record in selected
                ),
                "model": sum(
                    record["metadata"]["longitudinal_memory"][REPEAT_MODEL_METRIC]
                    for record in selected
                ),
            }

    comparison = [
        record for record in ordered
        if record["attempt"].get("round_index", record["attempt"]["attempt_index"]) in COMPARISON_ROUNDS
    ]
    for arm in ARMS:
        selected = [record for record in comparison if record["attempt"]["arm_id"] == arm]
        report["repeat_compute"]["comparison_totals"][arm] = {
            "media": sum(record["metadata"]["longitudinal_memory"][REPEAT_MEDIA_METRIC] for record in selected),
            "model": sum(record["metadata"]["longitudinal_memory"][REPEAT_MODEL_METRIC] for record in selected),
        }
    media_memory = report["repeat_compute"]["comparison_totals"]["unified"]["media"]
    media_control = report["repeat_compute"]["comparison_totals"]["no_memory"]["media"]
    model_memory = report["repeat_compute"]["comparison_totals"]["unified"]["model"]
    model_control = report["repeat_compute"]["comparison_totals"]["no_memory"]["model"]
    media_reduction = _reduction(media_memory, media_control)
    model_reduction = _reduction(model_memory, model_control)
    report["repeat_compute"]["media_reduction"] = media_reduction
    report["repeat_compute"]["model_reduction"] = model_reduction

    paired_rows = []
    for record in comparison:
        attempt = attempts[record["attempt"]["attempt_id"]]
        paired_rows.append({
            "case_id": attempt["case_id"],
            "arm_id": attempt["arm_id"],
            "attempt_index": attempt["round_index"],
            "comparison_group_id": attempt["comparison_group_id"],
            "source_group_id": attempt["source_group_id"],
            "task_type": FOLLOWUP_TASK_TYPE,
            "strict_success": record["metadata"]["longitudinal_memory"]["strict_success"],
            "outcome_id": attempt["attempt_id"],
            "denominator_included": True,
        })
    try:
        paired = paired_cluster_bootstrap(
            paired_rows,
            unified_arm_id="unified",
            baseline_arm_ids=("no_memory",),
            task_types=(FOLLOWUP_TASK_TYPE,),
            seed=plan.get("bootstrap_seed", DEFAULT_SEED),
            replicates=plan.get("bootstrap_replicates", DEFAULT_REPLICATES),
            certification_only=False,
        )
    except (TypeError, ValueError) as error:
        report["status"] = "INCOMPLETE"
        report["publishable"] = False
        report["incomplete_reasons"].append(f"paired_comparison_unavailable:{type(error).__name__}")
        report["strict_success"]["by_round"] = _empty_strict_by_round()
        report["repeat_compute"]["media_reduction"] = None
        report["repeat_compute"]["model_reduction"] = None
        return report

    memory_rate = paired["point"]["unified"]["macro"]
    control_rate = paired["point"]["baselines"]["no_memory"]["macro"]
    drop = control_rate - memory_rate
    interval = paired["delta_confidence_interval"]
    report["paired_comparison"] = paired
    report["strict_success"].update({
        "memory": memory_rate,
        "no_memory": control_rate,
        "drop": drop,
        "drop_confidence_interval": {
            "low": -interval["high"] if interval["high"] is not None else None,
            "high": -interval["low"] if interval["low"] is not None else None,
            "valid_replicates": interval["valid_replicates"],
            "null_replicates": interval["null_replicates"],
            "method": interval.get("method"),
        },
    })
    criteria_met = (
        media_reduction is not None
        and drop is not None
        and media_reduction >= 0.5
        and drop <= 0.02
    )
    report["sc011"].update({
        "real_history_control_valid": True,
        "repeat_media_compute_reduction": media_reduction,
        "strict_success_rate_drop": drop,
        "criteria_met": criteria_met,
    })
    return report


def _persist(
    output_dir: Path,
    *,
    plan: Mapping[str, Any],
    records: list[dict[str, Any]],
    report: Mapping[str, Any],
) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    write_attempt_jsonl(output_dir / "attempts.jsonl", records, allow_overwrite=True)
    _write_json(output_dir / "plan.json", plan)
    history = plan["configuration"].get("history_manifest")
    if history is not None:
        _write_json(output_dir / "history-manifest.json", history)
    _write_json(output_dir / "report.json", report)


def run_longitudinal_memory(
    attempts: Iterable[Mapping[str, Any]],
    *,
    history_manifest: Mapping[str, Any] | None,
    expected_source_hashes: Mapping[str, str] | None,
    expected_fingerprints: Mapping[str, Mapping[str, Any]] | None,
    configuration: Mapping[str, Any] | None,
    executor: Callable[[Mapping[str, Any]], Mapping[str, Any] | Any],
    output_dir: str | Path,
    spend_required: bool = False,
    cost_estimate: Mapping[str, Any] | None = None,
    cost_approval: Mapping[str, Any] | None = None,
    bootstrap_replicates: int = DEFAULT_REPLICATES,
    bootstrap_seed: int = DEFAULT_SEED,
) -> dict[str, Any]:
    """Run the injected offline executor for exactly three paired rounds.

    ``attempt_index`` must equal ``round_index`` (1, 2 or 3).  There is one
    unified and one no-memory attempt per case/comparison group and round.
    Required output fields are ``strict_success``, ``media_recompute_count``,
    ``model_recompute_count``, ``history_reads`` and ``accessed_artifact_classes``;
    no-memory output additionally carries the observed ``memory_state`` clear
    attestation.  Missing/unknown usage remains null through :func:`run.honest_cost`.
    """

    planned, pairing_issues, blocked_issues = _validate_plan(attempts)
    frozen = _frozen_configuration(
        configuration,
        planned,
        history_manifest,
        expected_source_hashes,
        expected_fingerprints,
    )
    history_audit, history_issues = _preflight_history(
        history_manifest, expected_source_hashes, expected_fingerprints
    )
    preflight_issues = [*pairing_issues, *history_issues]
    if not history_audit["valid"]:
        preflight_issues.append("real_history_provenance_invalid")
    fingerprint = build_run_fingerprint(frozen)
    needs_approval = spend_required or any(row.get("spend_required") is True for row in planned)
    authorization = authorize_cost(
        config_hash=str(fingerprint["config_hash"]),
        cost_estimate=cost_estimate,
        cost_approval=cost_approval,
    ) if needs_approval else None
    if authorization is not None and not authorization.allowed:
        blocked_issues = [*blocked_issues, *authorization.issues]
    authorization_dict = {
        "required": needs_approval,
        "allowed": authorization.allowed if authorization is not None else True,
        "issues": list(authorization.issues) if authorization is not None else [],
        "estimate_hash": authorization.estimate_hash if authorization is not None else None,
        "approval_ref": authorization.approval_ref if authorization is not None else None,
    }
    plan = {
        "schema_version": MEMORY_PLAN_VERSION,
        "configuration": frozen,
        "bootstrap_replicates": bootstrap_replicates,
        "bootstrap_seed": bootstrap_seed,
        "preflight_issues": list(preflight_issues),
        "blocked_issues": list(blocked_issues),
        "history_audit": deepcopy(history_audit),
        "cost_authorization": authorization_dict,
    }
    records: list[dict[str, Any]] = []
    if not preflight_issues and not blocked_issues:
        assert history_manifest is not None  # Narrowed by the valid preflight above.
        for attempt in planned:
            record = execute_offline_attempt(
                attempt,
                configuration=frozen,
                executor=executor,
                spend_required=needs_approval,
                cost_estimate=cost_estimate,
                cost_approval=cost_approval,
            )
            audit = _record_audit(
                record,
                attempt,
                history_manifest,
                expected_source_hashes or {},
                expected_fingerprints or {},
            )
            metadata = deepcopy(record.get("metadata") or {})
            metadata["longitudinal_memory"] = audit
            record["metadata"] = metadata
            records.append(seal_attempt_record(record))
    report = _build_report(
        records,
        plan=plan,
        preflight_issues=preflight_issues,
        blocked_issues=blocked_issues,
        history_audit=history_audit,
        cost_authorization=authorization_dict,
    )
    _persist(Path(output_dir), plan=plan, records=records, report=report)
    return report


def replay_longitudinal_memory(
    run_dir: str | Path,
    output_dir: str | Path,
) -> dict[str, Any]:
    """Replay persisted records and require byte-identical attempts and report."""

    source = Path(run_dir)
    destination = Path(output_dir)
    plan = json.loads((source / "plan.json").read_text(encoding="utf-8"))
    records = read_attempt_jsonl(source / "attempts.jsonl")
    history = plan["configuration"].get("history_manifest")
    # Preflight decisions are frozen beside the attempts; replay never infers
    # them from a flattened human-readable reason list.
    report = _build_report(
        deepcopy(records),
        plan=plan,
        preflight_issues=list(plan["preflight_issues"]),
        blocked_issues=list(plan["blocked_issues"]),
        history_audit=plan["history_audit"],
        cost_authorization=plan["cost_authorization"],
    )
    destination.mkdir(parents=True, exist_ok=True)
    attempt_replay = replay_jsonl(source / "attempts.jsonl", destination / "attempts.jsonl")
    _write_json(destination / "plan.json", plan)
    if history is not None:
        _write_json(destination / "history-manifest.json", history)
    _write_json(destination / "report.json", report)
    report_zero = (source / "report.json").read_bytes() == (destination / "report.json").read_bytes()
    differences = list(attempt_replay.differences)
    if not report_zero:
        differences.append("report.json: bytes differ")
    return {
        "status": report["status"],
        "zero_diff": attempt_replay.zero_diff and report_zero,
        "attempts_zero_diff": attempt_replay.zero_diff,
        "report_zero_diff": report_zero,
        "attempt_count": attempt_replay.attempt_count,
        "differences": differences,
        "output_sha256": attempt_replay.output_sha256,
        "quality_conclusion": None,
        "real_model_run": False,
    }


# CLI/report-friendly descriptive aliases.
run_memory_ablation = run_longitudinal_memory
build_memory_report = run_longitudinal_memory
replay_memory_ablation = replay_longitudinal_memory


__all__ = [
    "ARMS",
    "COMPARISON_ROUNDS",
    "MEMORY_PLAN_VERSION",
    "MEMORY_PROTOCOL_VERSION",
    "MEMORY_REPORT_VERSION",
    "REPEAT_MEDIA_METRIC",
    "REPEAT_MODEL_METRIC",
    "ROUNDS",
    "build_memory_report",
    "empty_memory_state",
    "replay_longitudinal_memory",
    "replay_memory_ablation",
    "run_longitudinal_memory",
    "run_memory_ablation",
]
