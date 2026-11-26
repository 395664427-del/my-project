"""Offline evaluation aggregation and pre-run attempt/cost estimates for 043.

This module combines the already validated schema, scorer, denominator, pass
metrics, segmentation metrics and source-cluster statistics.  It does not load
media, call a model, or turn a blocked/incomplete run into a numeric zero.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from copy import deepcopy
from typing import Any, Iterable, Mapping

from .metrics import macro_average, pass_at_k, pass_caret_k
from .outcomes import CLASSIFICATIONS, AttemptKey, DenominatorReport, reconcile_attempts, safe_ratio
from .run import aggregate_costs
from .schema import FAILURE_RUN_STATUSES, EvaluationCase, EvaluationOutcome
from .segment_matching import evaluate_segmentation
from .statistics import (
    CERTIFICATION_TASK_TYPES,
    DEFAULT_BASELINE_ARMS,
    DEFAULT_REPLICATES,
    DEFAULT_SEED,
    paired_cluster_bootstrap,
)

REPORT_SCHEMA_VERSION = "043-evaluation-report@1"
FRESH_ARM_COUNT = 7
REGISTERED_ARM_COUNT = 8
FORMAL_REPEATS = 5
COST_SCENARIO_DEFINITIONS = (
    ("early_dev_12", 12, 3, "cost_and_error_analysis_only"),
    ("certification_test_general_30", 30, FORMAL_REPEATS, "certification_plus_separate_longitudinal_planning"),
    ("full_held_out_test_40", 40, FORMAL_REPEATS, "fresh_test_plus_separate_longitudinal_planning"),
    ("all_80", 80, FORMAL_REPEATS, "full_run_not_a_single_certification_denominator"),
    ("general_60", 60, FORMAL_REPEATS, "secondary_non_certification"),
    ("test_adversarial_10", 10, FORMAL_REPEATS, "separate_adversarial_report"),
    ("all_80_unified_only", 80, FORMAL_REPEATS, "single_arm_planning_only"),
)


def estimate_attempts(
    case_count: int,
    repeats: int,
    *,
    fresh_arms: int = FRESH_ARM_COUNT,
    registered_arms: int = REGISTERED_ARM_COUNT,
    provider_arms: int = 0,
) -> dict[str, Any]:
    """Return planning attempts, never actual usage or independent sample size.

    Fresh runs have seven total arms (unified plus six eligible baselines).
    ``no_memory`` is only the separate longitudinal eighth arm.  Every real
    Provider is estimated independently as N×5×1 and excluded from controlled max.
    """

    for name, value in (("case_count", case_count), ("repeats", repeats), ("fresh_arms", fresh_arms),
                        ("registered_arms", registered_arms), ("provider_arms", provider_arms)):
        if type(value) is not int or value < 0:
            raise ValueError(f"{name} must be a non-negative integer")
    if not case_count or not repeats or not fresh_arms or registered_arms < fresh_arms:
        raise ValueError("cases, repeats and a valid fresh/registered arm relation are required")
    fresh = case_count * repeats * fresh_arms
    registered = case_count * repeats * registered_arms
    return {
        "N": case_count,
        "R": repeats,
        "fresh_arm_count": fresh_arms,
        "registered_arm_count": registered_arms,
        "fresh_attempts": fresh,
        "registered_upper_bound_attempts": registered,
        "attempts": registered,
        "longitudinal_additional_attempts": registered - fresh,
        "real_provider": {
            "provider_arms": provider_arms,
            "attempts_per_provider": case_count * FORMAL_REPEATS,
            "attempts": case_count * FORMAL_REPEATS * provider_arms,
            "formula": "N×5×1 per real Provider",
            "included_in_registered_upper_bound": False,
            "eligible_for_controlled_max": False,
        },
        "planning_only": True,
        "actual_usage": None,
        "attempts_are_independent_samples": False,
    }


def cost_estimate_scenarios() -> list[dict[str, Any]]:
    """Frozen v2 scenarios, including 252/288, 1050/1200, 1400/1600 and 2800/3200."""

    rows = []
    for name, cases, repeats, role in COST_SCENARIO_DEFINITIONS:
        fresh_arms = 1 if name == "all_80_unified_only" else FRESH_ARM_COUNT
        registered_arms = 1 if name == "all_80_unified_only" else REGISTERED_ARM_COUNT
        rows.append({
            "name": name,
            "role": role,
            **estimate_attempts(cases, repeats, fresh_arms=fresh_arms, registered_arms=registered_arms),
        })
    return deepcopy(rows)


def _outcomes(values: Iterable[EvaluationOutcome | Mapping[str, Any]]) -> tuple[EvaluationOutcome, ...]:
    return tuple(value if isinstance(value, EvaluationOutcome) else EvaluationOutcome.model_validate(value) for value in values)


def _case_map(values: Iterable[EvaluationCase | Mapping[str, Any]]) -> dict[str, EvaluationCase]:
    result: dict[str, EvaluationCase] = {}
    for value in values:
        case = value if isinstance(value, EvaluationCase) else EvaluationCase.model_validate(value)
        if case.case_id in result:
            raise ValueError(f"duplicate case metadata: {case.case_id}")
        result[case.case_id] = case
    return result


def _planned_values(
    planned: Iterable[AttemptKey | Mapping[str, Any]] | None,
    outcomes: tuple[EvaluationOutcome, ...],
) -> tuple[list[AttemptKey | Mapping[str, Any]], bool]:
    if planned is not None:
        return list(planned), False
    # Convenience for offline aggregation only.  The report explicitly discloses
    # that the plan was inferred, so a caller cannot mistake it for a frozen run plan.
    return [AttemptKey.from_outcome(outcome) for outcome in outcomes], True


def _pass_metrics(outcomes: tuple[EvaluationOutcome, ...]) -> dict[str, Any]:
    groups: dict[tuple[str, str, str], list[EvaluationOutcome]] = defaultdict(list)
    for outcome in outcomes:
        groups[(outcome.arm.arm_id, outcome.comparison_group_id, outcome.case_id)].append(outcome)
    per_case = []
    for (arm_id, comparison_id, case_id), rows in sorted(groups.items()):
        rows = sorted(rows, key=lambda item: item.stability.attempt_index)
        n = len(rows)
        c = sum(row.strict_success for row in rows)
        values: dict[str, float | None] = {}
        for k in (1, 3, 5):
            values[f"pass@{k}"] = pass_at_k(n, c, k) if k <= n else None
            values[f"pass^{k}"] = pass_caret_k(n, c, k) if k <= n else None
        per_case.append({
            "case_id": case_id,
            "arm_id": arm_id,
            "comparison_group_id": comparison_id,
            "n": n,
            "c": c,
            **values,
        })
    macro: dict[str, float | None] = {}
    by_arm: dict[str, dict[str, float | None]] = {}
    arms = sorted({(row["arm_id"], row["comparison_group_id"]) for row in per_case})
    for k in (1, 3, 5):
        for prefix in ("pass@", "pass^"):
            name = f"{prefix}{k}"
            macro[name] = macro_average(row[name] for row in per_case if row[name] is not None) if per_case and all(
                row[name] is not None for row in per_case
            ) else None
    for arm_id, comparison_id in arms:
        selected = [row for row in per_case if (row["arm_id"], row["comparison_group_id"]) == (arm_id, comparison_id)]
        key = f"{arm_id}/{comparison_id}"
        by_arm[key] = {}
        for k in (1, 3, 5):
            for prefix in ("pass@", "pass^"):
                name = f"{prefix}{k}"
                by_arm[key][name] = macro_average(row[name] for row in selected if row[name] is not None) if all(
                    row[name] is not None for row in selected
                ) else None
    return {
        "per_case": per_case,
        "macro": macro,
        "by_arm": by_arm,
        "aggregation": "compute_per_case_then_macro_average; k>n is null",
        "primary": ["pass@1", "pass@3", "pass^3"],
        "diagnostic": ["pass^5"],
    }


def _per_case_rows(
    planned: tuple[AttemptKey, ...],
    outcomes: tuple[EvaluationOutcome, ...],
    pass_report: Mapping[str, Any],
) -> list[dict[str, Any]]:
    planned_counts = Counter((key.case_id, key.arm_id, key.comparison_group_id) for key in planned)
    by_case: dict[tuple[str, str, str], list[EvaluationOutcome]] = defaultdict(list)
    for outcome in outcomes:
        by_case[(outcome.case_id, outcome.arm.arm_id, outcome.comparison_group_id)].append(outcome)
    pass_by_key = {
        (row["case_id"], row["arm_id"], row["comparison_group_id"]): row
        for row in pass_report["per_case"]
    }
    rows = []
    for key in sorted(set(planned_counts) | set(by_case)):
        case_id, arm_id, comparison_id = key
        records = by_case.get(key, [])
        classifications = Counter(record.classification for record in records)
        expected = planned_counts.get(key, 0)
        complete = bool(expected and len(records) == expected and len({
            AttemptKey.from_outcome(record) for record in records
        }) == expected)
        cross_table = Counter(
            (record.answer_correctness, str(record.evidence_supports_claim)) for record in records
        )
        rows.append({
            "case_id": case_id,
            "arm_id": arm_id,
            "comparison_group_id": comparison_id,
            "planned_attempts": expected,
            "recorded_attempts": len(records),
            "complete": complete,
            "classification_counts": {name: classifications.get(name, 0) for name in CLASSIFICATIONS},
            "strict_success_attempts": sum(record.strict_success for record in records),
            "strict_success_rate": safe_ratio(sum(record.strict_success for record in records), expected) if complete else None,
            "answer_evidence_cross_table": [
                {"answer_correctness": answer, "evidence_supports_claim": support, "attempts": count}
                for (answer, support), count in sorted(cross_table.items())
            ],
            "pass": pass_by_key.get(key),
            "outcome_ids": [record.outcome_id for record in records],
        })
    return rows


def _support(
    planned: tuple[AttemptKey, ...],
    outcomes: tuple[EvaluationOutcome, ...],
    cases: Mapping[str, EvaluationCase],
    segmentation: Mapping[str, Any] | None,
) -> dict[str, Any]:
    planned_cases = {key.case_id for key in planned}
    split_support = {}
    for split in ("dev", "test", "non_independent_regression", "unknown"):
        ids = {
            case_id for case_id in planned_cases
            if (cases[case_id].split if case_id in cases else "unknown") == split
        }
        split_support[split] = {
            "cases": len(ids),
            "attempts": sum(outcome.case_id in ids for outcome in outcomes),
            "source_groups": len({
                cases[case_id].source.source_group_id for case_id in ids if case_id in cases
            }),
        }
    arms = {}
    for arm_id in sorted({outcome.arm.arm_id for outcome in outcomes} | {key.arm_id for key in planned}):
        case_ids = {key.case_id for key in planned if key.arm_id == arm_id}
        arms[arm_id] = {
            "planned_cases": len(case_ids),
            "planned_attempts": sum(key.arm_id == arm_id for key in planned),
            "recorded_attempts": sum(outcome.arm.arm_id == arm_id for outcome in outcomes),
        }
    labels = {}
    if segmentation:
        for arm_id, metric in segmentation.items():
            labels[arm_id] = {
                label: {
                    "gold": values["gold"],
                    "predicted": values["predicted"],
                    "support": values["support"],
                    "f1": values["f1"],
                    "source_group_support": values["source_group_support"],
                }
                for label, values in metric["per_label"].items()
            }
    return {"by_split": split_support, "by_arm": arms, "by_label": labels}


def _cost_per_success(cost: Mapping[str, Any], successes: int) -> dict[str, Any]:
    usage = cost["usage"]
    return {
        name: (value / successes if value is not None and successes else None)
        for name, value in usage.items()
    } | {"media_decode_s": cost["media_decode_s"] / successes if cost["media_decode_s"] is not None and successes else None}


def _cost_of(outcome: EvaluationOutcome) -> Mapping[str, Any]:
    """Pydantic nested models must be dumped before run.py's mapping normalizer."""

    return outcome.cost.model_dump(mode="python")


def build_evaluation_report(
    outcomes: Iterable[EvaluationOutcome | Mapping[str, Any]] = (),
    planned_attempts: Iterable[AttemptKey | Mapping[str, Any]] | None = None,
    *,
    cases: Iterable[EvaluationCase | Mapping[str, Any]] = (),
    segmentation_records: Iterable[Mapping[str, Any]] | None = None,
    blocked_reason: str | None = None,
    configuration: Mapping[str, Any] | None = None,
    unified_arm_id: str = "unified",
    baseline_arm_ids: Iterable[str] = DEFAULT_BASELINE_ARMS,
    task_types: Iterable[str] = CERTIFICATION_TASK_TYPES,
    certification_only: bool = False,
    bootstrap_replicates: int = DEFAULT_REPLICATES,
    bootstrap_seed: int = DEFAULT_SEED,
    label_universe: Iterable[str] | None = None,
) -> dict[str, Any]:
    """Build a fail-closed report; missing required sections stay null/INCOMPLETE."""

    records = _outcomes(outcomes)
    case_by_id = _case_map(cases)
    planned_values, inferred = _planned_values(planned_attempts, records)
    issues: list[str] = []
    if inferred and records:
        issues.append("planned_attempts_inferred_from_records_not_frozen_plan")
    if blocked_reason:
        denominator = DenominatorReport.blocked(blocked_reason, planned=planned_values, recorded=records)
    else:
        try:
            denominator = reconcile_attempts(planned_values, records)
        except ValueError as error:
            denominator = DenominatorReport.blocked("invalid_planned_attempts", recorded=records)
            issues.append(str(error))

    pass_report = _pass_metrics(records)
    per_case = _per_case_rows(denominator.planned, records, pass_report)
    support = _support(denominator.planned, records, case_by_id, None)
    segmentation = None
    if denominator.publishable and segmentation_records is not None:
        try:
            segmentation = {
                arm_id: evaluate_segmentation(
                    [row for row in segmentation_records if row.get("arm_id") == arm_id],
                    label_universe=label_universe,
                )
                for arm_id in sorted({record.arm.arm_id for record in records})
            }
            support = _support(denominator.planned, records, case_by_id, segmentation)
        except (TypeError, ValueError) as error:
            issues.append(f"segmentation_metrics_unavailable:{type(error).__name__}")
    elif denominator.publishable:
        issues.append("segmentation_records_missing")

    cluster_ci = None
    if denominator.publishable:
        try:
            cluster_ci = paired_cluster_bootstrap(
                records,
                list(case_by_id.values()),
                segmentation_records=segmentation_records,
                unified_arm_id=unified_arm_id,
                baseline_arm_ids=tuple(baseline_arm_ids),
                task_types=tuple(task_types),
                seed=bootstrap_seed,
                replicates=bootstrap_replicates,
                certification_only=certification_only,
                label_universe=label_universe,
            )
        except (TypeError, ValueError) as error:
            issues.append(f"source_cluster_ci_unavailable:{type(error).__name__}")

    total_cost = aggregate_costs(_cost_of(record) for record in records)
    arm_costs = {
        arm_id: aggregate_costs(_cost_of(record) for record in records if record.arm.arm_id == arm_id)
        for arm_id in sorted({record.arm.arm_id for record in records})
    }
    failed_cost = aggregate_costs(_cost_of(record) for record in records if record.run_status in FAILURE_RUN_STATUSES)
    successes = sum(record.strict_success for record in records)
    if not denominator.publishable:
        issues.append("denominator_or_required_report_not_publishable")
    status = "BLOCKED" if blocked_reason else ("COMPLETE" if denominator.publishable and not issues else "INCOMPLETE")
    publishable = status == "COMPLETE" and cluster_ci is not None and segmentation is not None
    if status == "COMPLETE" and not publishable:
        status = "INCOMPLETE"
    return {
        "schema_version": REPORT_SCHEMA_VERSION,
        "status": status,
        "publishable": publishable,
        "quality_conclusion": None,
        "blocked_reason": blocked_reason,
        "incomplete_reasons": list(dict.fromkeys(issues)),
        "configuration": deepcopy(dict(configuration or {})),
        "denominator": denominator.to_dict(),
        "classification_counts": {
            name: sum(record.classification == name for record in records) for name in CLASSIFICATIONS
        },
        "rates": denominator.rates,
        "per_case": per_case,
        "answer_evidence_cross_table": [
            {
                "case_id": row["case_id"],
                "arm_id": row["arm_id"],
                "answer_evidence_cross_table": row["answer_evidence_cross_table"],
            }
            for row in per_case
        ],
        "pass_metrics": pass_report if denominator.publishable else {
            "per_case": pass_report["per_case"], "macro": {name: None for name in pass_report["macro"]},
            "by_arm": pass_report["by_arm"], "aggregation": pass_report["aggregation"],
            "primary": pass_report["primary"], "diagnostic": pass_report["diagnostic"],
        },
        "segmentation_metrics": segmentation,
        "source_cluster_confidence_intervals": cluster_ci,
        "support": support,
        "cost": {
            "total": total_cost,
            "by_arm": arm_costs,
            "failed_attempts": failed_cost,
            "per_strict_success": _cost_per_success(total_cost, successes),
            "strict_success_attempts": successes,
            "unknown_is_null_not_zero": True,
        },
        "cost_estimates": cost_estimate_scenarios(),
        "certification": {
            "certification_only": certification_only,
            "eligible_attempts": sum(record.certification_eligible for record in records),
            "population": "test_general_30" if certification_only else None,
            "real_provider_in_controlled_max": False,
            "result": None,
        },
    }


# Public descriptive aliases used by offline runners and tests.
build_report = build_evaluation_report
generate_evaluation_report = build_evaluation_report
estimate_cost_scenarios = cost_estimate_scenarios


__all__ = [
    "COST_SCENARIO_DEFINITIONS",
    "FORMAL_REPEATS",
    "FRESH_ARM_COUNT",
    "REGISTERED_ARM_COUNT",
    "REPORT_SCHEMA_VERSION",
    "build_evaluation_report",
    "build_report",
    "cost_estimate_scenarios",
    "estimate_attempts",
    "estimate_cost_scenarios",
    "generate_evaluation_report",
]
