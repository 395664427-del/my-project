"""Source-cluster paired bootstrap and selective risk for 043 (T034/T169).

A replicate samples ``source_group_id`` clusters with replacement and retains
all cases, attempts and arms in each selected cluster.  Attempts are paired by
``case_id/attempt_index/arm_id/comparison_group_id``; they are never reported as
independent samples.  Every valid replicate recomputes every eligible baseline,
reselects the strongest one, and (when supplied) recomputes raw segment matching
and metrics rather than resampling scalar TP/FP/error values.

All inputs are offline outcome/segment records.  No model, media or GT loader is
called by this module.
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from typing import Any, Iterable, Mapping, Sequence

import numpy as np

from .metrics import macro_average, pass_at_1
from .outcomes import safe_ratio
from .schema import EvaluationOutcome
from .segment_matching import evaluate_segmentation

DEFAULT_SEED = 20261116
DEFAULT_REPLICATES = 10000
INTERVAL_PERCENTILES = (2.5, 97.5)
CERTIFICATION_TASK_TYPES = ("temporal_state", "object_relation", "repeat_attribution")
DEFAULT_BASELINE_ARMS = (
    "single_frame",
    "uniform_frames",
    "fixed_window_pipeline",
    "dense_full_clip",
    "no_index",
    "no_verifier",
)
RISK_COVERAGES = (1.0, 0.8, 0.5)
RISK_METRICS = ("risk@100%", "risk@80%", "risk@50%", "AURC")
SEGMENT_CI_PATHS = {
    "label_macro_f1": ("label_macro_f1",),
    "matched_only_iou": ("matched_only_iou",),
    "coverage_adjusted_iou": ("coverage_adjusted_iou",),
    "match_precision": ("match_precision",),
    "match_recall": ("match_recall",),
    "micro_f1": ("micro_f1",),
    "required_match_recall": ("required_match_recall",),
    "boundary_start_mae": ("boundary", "start", "mae"),
    "boundary_start_p95": ("boundary", "start", "p95"),
    "boundary_end_mae": ("boundary", "end", "mae"),
    "boundary_end_p95": ("boundary", "end", "p95"),
    "boundary_pooled_mae": ("boundary", "pooled", "mae"),
    "boundary_pooled_p95": ("boundary", "pooled", "p95"),
}


def _get(value: Any, name: str, default: Any = None) -> Any:
    if isinstance(value, Mapping):
        return value.get(name, default)
    return getattr(value, name, default)


def _nested(value: Any, *names: str, default: Any = None) -> Any:
    current = value
    for name in names:
        if current is None:
            return default
        current = _get(current, name)
    return current if current is not None else default


def _positive_index(value: Any) -> int:
    if type(value) is not int or value < 1:
        raise ValueError("attempt_index must be a positive integer")
    return value


def _case_metadata(cases: Any) -> dict[str, Any]:
    if cases is None:
        return {}
    if isinstance(cases, Mapping) and "case_id" not in cases:
        return dict(cases)
    if isinstance(cases, Mapping) or not isinstance(cases, Iterable):
        cases = [cases]
    metadata = {}
    for case in cases:
        case_id = _get(case, "case_id")
        if not isinstance(case_id, str) or not case_id:
            raise ValueError("every case requires case_id")
        if case_id in metadata:
            raise ValueError(f"duplicate case metadata: {case_id}")
        metadata[case_id] = case
    return metadata


def _metadata_value(case: Any, outcome: Any, name: str) -> Any:
    outcome_value = _get(outcome, name)
    if name == "source_group_id":
        case_value = _get(case, "source_group_id", _nested(case, "source", "source_group_id"))
    else:
        case_value = _get(case, name)
    if outcome_value is not None and case_value is not None and outcome_value != case_value:
        raise ValueError(f"conflicting {name} between outcome and case metadata")
    value = outcome_value if outcome_value is not None else case_value
    if not isinstance(value, str) or not value:
        raise ValueError(f"every outcome requires {name} directly or through case metadata")
    return value


def _is_full_outcome_mapping(value: Any) -> bool:
    return isinstance(value, Mapping) and "outcome_id" in value and "schema_version" in value and "stability" in value


def _outcome_row(outcome: Any, case: Any, *, certification_only: bool) -> dict[str, Any]:
    if _is_full_outcome_mapping(outcome):
        outcome = EvaluationOutcome.model_validate(outcome)
    success = _get(outcome, "strict_success")
    if type(success) is not bool:
        raise TypeError("every attempt requires a boolean strict_success")
    if _get(outcome, "denominator_included", True) is not True:
        raise ValueError("all started attempts must remain in the denominator")
    case_id = _get(outcome, "case_id")
    arm_id = _nested(outcome, "arm", "arm_id", default=_get(outcome, "arm_id"))
    comparison_group_id = _get(outcome, "comparison_group_id", "")
    if not isinstance(case_id, str) or not case_id or not isinstance(arm_id, str) or not arm_id:
        raise ValueError("case_id and arm_id are required")
    if not isinstance(comparison_group_id, str):
        raise ValueError("comparison_group_id must be a string")
    attempt_index = _positive_index(_nested(outcome, "stability", "attempt_index", default=_get(outcome, "attempt_index")))
    score = _get(outcome, "selection_score")
    if score is not None and (type(score) not in {int, float} or not math.isfinite(score) or not 0 <= score <= 1):
        raise ValueError("selection_score must be null or a finite number in [0, 1]")
    if certification_only:
        protocol = _get(outcome, "execution_protocol")
        if not (
            _get(outcome, "independent_run") is True
            and _get(outcome, "heldout_test") is True
            and _get(outcome, "certification_population") == "test_general_30"
            and _get(outcome, "dataset_version") == "043-independent-gt@2"
            and _get(outcome, "certification_profile") == "043-certification@2"
            and _get(outcome, "threshold_set_id") == "thresholds-v2"
            and _get(protocol, "mode") == "fresh_independent"
            and _get(protocol, "protocol_valid") is True
        ):
            raise ValueError("certification_only accepts only valid fresh test_general_30@2 outcomes")
    return {
        "case_id": case_id,
        "arm_id": arm_id,
        "attempt_index": attempt_index,
        "comparison_group_id": comparison_group_id,
        "strict_success": success,
        "selection_score": score,
        "source_group_id": _metadata_value(case, outcome, "source_group_id"),
        "task_type": _metadata_value(case, outcome, "task_type"),
        "outcome_id": _get(outcome, "outcome_id", _get(outcome, "attempt_id", "")),
        "raw": outcome,
    }


def _prepare_paired(
    outcomes: Iterable[Any],
    cases: Any,
    *,
    unified_arm_id: str,
    baseline_arm_ids: Sequence[str],
    certification_only: bool,
) -> tuple[dict[str, list[dict[str, Any]]], dict[str, Any], tuple[str, ...]]:
    metadata = _case_metadata(cases)
    arms = (unified_arm_id, *baseline_arm_ids)
    if len(set(arms)) != len(arms) or not all(isinstance(arm, str) and arm for arm in arms):
        raise ValueError("unified and baseline arm IDs must be non-empty and unique")
    allowed = set(arms)
    rows_by_arm: dict[str, list[dict[str, Any]]] = {arm: [] for arm in arms}
    comparison_groups: set[str] = set()
    case_signatures: dict[str, tuple[str, str]] = {}
    seen: set[tuple[str, int, str, str]] = set()
    for outcome in outcomes:
        arm_hint = _nested(outcome, "arm", "arm_id", default=_get(outcome, "arm_id"))
        if arm_hint not in allowed:
            if certification_only:
                raise ValueError(f"arm {arm_hint!r} is outside the controlled certification comparison")
            continue  # provider_real/no_memory/other arms never enter the controlled max
        case_id = _get(outcome, "case_id")
        row = _outcome_row(outcome, metadata.get(case_id), certification_only=certification_only)
        key = (row["case_id"], row["attempt_index"], row["arm_id"], row["comparison_group_id"])
        if key in seen:
            raise ValueError(f"duplicate paired attempt key: {key}")
        seen.add(key)
        signature = (row["source_group_id"], row["task_type"])
        if row["case_id"] in case_signatures and case_signatures[row["case_id"]] != signature:
            raise ValueError(f"case {row['case_id']!r} has inconsistent source_group_id/task_type across arms")
        case_signatures[row["case_id"]] = signature
        comparison_groups.add(row["comparison_group_id"])
        rows_by_arm[row["arm_id"]].append(row)
    if not seen:
        raise ValueError("no controlled outcomes were supplied")
    if len(comparison_groups) != 1:
        raise ValueError("one paired bootstrap requires exactly one comparison_group_id")

    def pair_keys(rows: Iterable[dict[str, Any]]) -> set[tuple[str, int, str]]:
        return {(row["case_id"], row["attempt_index"], row["comparison_group_id"]) for row in rows}

    reference = pair_keys(rows_by_arm[unified_arm_id])
    if not reference:
        raise ValueError("unified arm has no outcomes")
    for arm in arms:
        keys = pair_keys(rows_by_arm[arm])
        if keys != reference:
            missing = sorted(reference - keys)
            unexpected = sorted(keys - reference)
            raise ValueError(f"arm {arm!r} is not paired; missing={missing[:3]}, unexpected={unexpected[:3]}")
        rows_by_arm[arm].sort(key=lambda row: (row["case_id"], row["attempt_index"], row["comparison_group_id"]))
    return rows_by_arm, metadata, arms


def _arm_macro(selected: list[tuple[int, dict[str, Any]]], task_types: tuple[str, ...]) -> dict[str, Any]:
    """Per-case pass@1, then per-type and three-type unweighted macro averages."""

    attempts: dict[tuple[int, str], list[dict[str, Any]]] = defaultdict(list)
    for slot, row in selected:
        attempts[(slot, row["case_id"])].append(row)
    case_types = {row["case_id"]: row["task_type"] for _, row in selected}
    per_type_values: dict[str, list[float]] = {task_type: [] for task_type in task_types}
    per_case: list[dict[str, Any]] = []
    for (slot, case_id), rows in sorted(attempts.items()):
        successes = sum(row["strict_success"] for row in rows)
        value = pass_at_1(len(rows), successes)
        task_type = rows[0]["task_type"]
        if task_type not in per_type_values:
            raise ValueError(f"unexpected task_type {task_type!r}; registered types are {task_types}")
        if case_types[case_id] != task_type:
            raise ValueError(f"case {case_id!r} has inconsistent task_type values")
        per_type_values[task_type].append(value)
        per_case.append(
            {
                "bootstrap_slot": slot,
                "case_id": case_id,
                "source_group_id": rows[0]["source_group_id"],
                "task_type": task_type,
                "n": len(rows),
                "c": successes,
                "pass@1": value,
            }
        )
    per_type = {task_type: macro_average(values) for task_type, values in per_type_values.items()}
    macro = None if any(value is None for value in per_type.values()) else macro_average(per_type.values())
    return {
        "macro": macro,
        "per_type": per_type,
        "per_type_sample_sizes": {task_type: len(values) for task_type, values in per_type_values.items()},
        "case_count": len(per_case),
        "attempt_count": len(selected),
        "per_case": per_case,
    }


def _point_snapshot(rows: list[dict[str, Any]], task_types: tuple[str, ...]) -> dict[str, Any]:
    return _arm_macro([(0, row) for row in rows], task_types)


def _strongest(metrics: dict[str, dict[str, Any]], baseline_arm_ids: Sequence[str]) -> tuple[str, float] | None:
    best: tuple[str, float] | None = None
    for arm in baseline_arm_ids:  # frozen order is also the deterministic tie break
        value = metrics[arm]["macro"]
        if value is None:
            return None
        if best is None or value > best[1]:
            best = (arm, value)
    return best


def _percentile_interval(values: Iterable[float | None]) -> dict[str, Any]:
    numeric = [float(value) for value in values if value is not None]
    null_count = sum(value is None for value in values)
    if not numeric:
        return {"low": None, "high": None, "valid_replicates": 0, "null_replicates": null_count}
    low, high = np.percentile(numeric, INTERVAL_PERCENTILES, method="linear")
    return {
        "low": float(low),
        "high": float(high),
        "valid_replicates": len(numeric),
        "null_replicates": null_count,
        "method": "numpy.percentile.linear",
    }


def _path(value: Mapping[str, Any], path: Sequence[str]) -> Any:
    current: Any = value
    for name in path:
        current = current[name]
    return current


def _risk_success(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if _is_full_outcome_mapping(value):
        value = EvaluationOutcome.model_validate(value)
    if isinstance(value, (tuple, list)) and len(value) == 2:
        value = value[0]
    if isinstance(value, bool):
        return value
    success = _get(value, "strict_success")
    if type(success) is not bool:
        raise TypeError("selective risk attempts require boolean strict_success")
    return success


def _risk_score(value: Any) -> float | None:
    if isinstance(value, (tuple, list)) and len(value) == 2:
        value = value[1]
    else:
        value = _get(value, "selection_score")
    if value is None:
        return None
    if type(value) not in {int, float} or not math.isfinite(value) or not 0 <= value <= 1:
        raise ValueError("selection_score must be null or a finite number in [0, 1]")
    return float(value)


def _coverage_label(coverage: float) -> str:
    return f"risk@{coverage * 100:g}%"


def selective_risk_coverage(
    attempts: Iterable[Any],
    *,
    coverages: Iterable[float] = RISK_COVERAGES,
) -> dict[str, Any]:
    """Compute risk@coverage and trapezoidal AURC without dropping failures.

    Higher selection scores are selected first; missing scores have the lowest
    priority.  Equal scores use stable attempt identity, never best-of-n order.
    A target of c selects ``ceil(c*N)`` attempts.  AURC integrates the linear
    risk-coverage curve from (0,0) through every top-k point and normalises by
    the full coverage interval [0,1].  Empty input makes every ratio null.
    """

    requested = tuple(coverages)
    if not requested:
        raise ValueError("at least one coverage is required")
    if any(type(value) not in {int, float} or not 0 < value <= 1 for value in requested):
        raise ValueError("coverages must be in (0, 1]")
    rows = []
    for index, attempt in enumerate(attempts):
        success = _risk_success(attempt)
        score = _risk_score(attempt)
        identity = _get(attempt, "outcome_id", _get(attempt, "attempt_id"))
        if identity is None:
            case_id = _get(attempt, "case_id", "")
            arm_id = _nested(attempt, "arm", "arm_id", default=_get(attempt, "arm_id", ""))
            attempt_index = _nested(attempt, "stability", "attempt_index", default=_get(attempt, "attempt_index", index + 1))
            identity = f"{case_id}/{arm_id}/{attempt_index}/{index:08d}"
        rows.append({"success": success, "score": score, "identity": str(identity)})
    rows.sort(key=lambda row: (row["score"] is None, -(row["score"] or 0.0), row["identity"]))
    count = len(rows)
    curve: list[dict[str, Any]] = []
    errors = 0
    area = 0.0
    previous_coverage = 0.0
    previous_risk = 0.0
    for selected, row in enumerate(rows, start=1):
        errors += not row["success"]
        coverage = selected / count
        risk = errors / selected
        area += (previous_risk + risk) * 0.5 * (coverage - previous_coverage)
        previous_coverage, previous_risk = coverage, risk
        curve.append({"coverage": coverage, "selected": selected, "errors": errors, "risk": risk})

    result: dict[str, Any] = {
        "attempts": count,
        "missing_selection_scores": sum(row["score"] is None for row in rows),
        "coverage_curve": curve,
        "AURC": area if count else None,
        "aurc_definition": "trapezoidal integral from (0,0) over top-k risk-coverage points",
        "empty_denominator": count == 0,
        "selected_counts": {},
    }
    for coverage in requested:
        selected = max(1, math.ceil(coverage * count)) if count else 0
        errors = sum(not row["success"] for row in rows[:selected])
        label = _coverage_label(float(coverage))
        result[label] = safe_ratio(errors, selected)
        result["selected_counts"][label.removeprefix("risk@")] = selected
    # The frozen report always has these keys, including for custom coverage use.
    for coverage in RISK_COVERAGES:
        result.setdefault(_coverage_label(coverage), None)
    return result


def _segment_records(
    records: Iterable[Mapping[str, Any]] | None,
    rows_by_arm: dict[str, list[dict[str, Any]]],
    metadata: dict[str, Any],
) -> dict[tuple[str, int, str, str], dict[str, Any]]:
    if records is None:
        return {}
    paired = {
        (row["case_id"], row["attempt_index"], row["arm_id"], row["comparison_group_id"]): row
        for rows in rows_by_arm.values()
        for row in rows
    }
    result = {}
    for original in records:
        record = dict(original)
        key = (
            record.get("case_id"),
            _positive_index(record.get("attempt_index")),
            record.get("arm_id"),
            record.get("comparison_group_id", ""),
        )
        if key not in paired:
            raise ValueError(f"segmentation record is not aligned to a controlled outcome: {key}")
        if key in result:
            raise ValueError(f"duplicate segmentation record for attempt: {key}")
        row = paired[key]
        record.setdefault("source_group_id", row["source_group_id"])
        record.setdefault("comparison_group_id", row["comparison_group_id"])
        if record["source_group_id"] != row["source_group_id"]:
            raise ValueError("segmentation record source_group_id conflicts with outcome/case metadata")
        # Metadata is deliberately checked even when the matcher does not use it.
        _metadata_value(metadata.get(record["case_id"]), record, "source_group_id")
        result[key] = record
    return result


def _selected_segment_records(
    selected: list[tuple[int, dict[str, Any]]],
    segment_records: dict[tuple[str, int, str, str], dict[str, Any]],
) -> list[dict[str, Any]]:
    selected_records = []
    for _, row in selected:
        key = (row["case_id"], row["attempt_index"], row["arm_id"], row["comparison_group_id"])
        if key in segment_records:
            selected_records.append(segment_records[key])
    return selected_records


def _sample_sizes(rows_by_arm: dict[str, list[dict[str, Any]]], task_types: tuple[str, ...]) -> dict[str, Any]:
    unified = next(iter(rows_by_arm.values()))
    cases = {row["case_id"]: row for row in unified}
    return {
        "independent_unit": "source_group_id",
        "source_groups": len({row["source_group_id"] for row in unified}),
        "cases": len(cases),
        "attempts_per_arm": len(unified),
        "per_type_cases": {task_type: sum(row["task_type"] == task_type for row in cases.values()) for task_type in task_types},
        "attempts_are_independent_samples": False,
        "resampling_rule": "whole source_group_id clusters with every case, attempt and arm",
    }


def paired_cluster_bootstrap(
    outcomes: Iterable[Any],
    cases: Any = None,
    *,
    segmentation_records: Iterable[Mapping[str, Any]] | None = None,
    unified_arm_id: str = "unified",
    baseline_arm_ids: Iterable[str] = DEFAULT_BASELINE_ARMS,
    task_types: Iterable[str] = CERTIFICATION_TASK_TYPES,
    seed: int = DEFAULT_SEED,
    replicates: int = DEFAULT_REPLICATES,
    certification_only: bool = False,
    label_universe: Iterable[str] | None = None,
    iou_threshold: float = 0.5,
) -> dict[str, Any]:
    """Selection-aware paired source-cluster bootstrap for SC-008 and v2 reports."""

    if type(seed) is not int or seed < 0:
        raise ValueError("seed must be a non-negative integer")
    if type(replicates) is not int or replicates < 1:
        raise ValueError("replicates must be a positive integer")
    baselines = tuple(baseline_arm_ids)
    types = tuple(task_types)
    if not baselines or not types or len(set(types)) != len(types):
        raise ValueError("at least one baseline and unique task_types are required")
    if certification_only and (
        unified_arm_id != "unified"
        or len(baselines) != len(DEFAULT_BASELINE_ARMS)
        or set(baselines) != set(DEFAULT_BASELINE_ARMS)
        or set(types) != set(CERTIFICATION_TASK_TYPES)
        or len(types) != len(CERTIFICATION_TASK_TYPES)
    ):
        raise ValueError("certification_only requires unified, all six fresh baselines and all three task types")
    rows_by_arm, metadata, arms = _prepare_paired(
        outcomes,
        cases,
        unified_arm_id=unified_arm_id,
        baseline_arm_ids=baselines,
        certification_only=certification_only,
    )
    segments = _segment_records(segmentation_records, rows_by_arm, metadata)
    clusters = sorted({row["source_group_id"] for rows in rows_by_arm.values() for row in rows})
    by_cluster_arm = {
        cluster: {
            arm: [row for row in rows_by_arm[arm] if row["source_group_id"] == cluster]
            for arm in arms
        }
        for cluster in clusters
    }

    point_metrics = {arm: _point_snapshot(rows_by_arm[arm], types) for arm in arms}
    point_best = _strongest(point_metrics, baselines)
    if point_best is None or point_metrics[unified_arm_id]["macro"] is None:
        raise ValueError("point estimate requires every registered task type and arm")
    point_delta = point_metrics[unified_arm_id]["macro"] - point_best[1]
    point_risk = {arm: selective_risk_coverage(rows_by_arm[arm]) for arm in arms}
    point_segments = (
        {
            arm: evaluate_segmentation(
                [segment for segment in segments.values() if segment["arm_id"] == arm],
                label_universe=label_universe,
                iou_threshold=iou_threshold,
            )
            for arm in arms
        }
        if segmentation_records is not None
        else None
    )

    rng = np.random.Generator(np.random.PCG64(seed))
    delta_values: list[float] = []
    replicate_rows: list[dict[str, Any]] = []
    invalid_indices: list[int] = []
    selected_baseline_counts: Counter[str] = Counter()
    risk_values: dict[str, dict[str, list[float | None]]] = {
        arm: {metric: [] for metric in RISK_METRICS} for arm in arms
    }
    segment_values: dict[str, dict[str, list[float | None]]] = {
        arm: {metric: [] for metric in SEGMENT_CI_PATHS} for arm in arms
    }
    segmentation_recomputations = 0

    for replicate_index in range(replicates):
        draw = rng.integers(0, len(clusters), size=len(clusters))
        selected: dict[str, list[tuple[int, dict[str, Any]]]] = {arm: [] for arm in arms}
        for slot, cluster_index in enumerate(draw):
            cluster = clusters[int(cluster_index)]
            for arm in arms:
                selected[arm].extend((slot, row) for row in by_cluster_arm[cluster][arm])
        metrics = {arm: _arm_macro(selected[arm], types) for arm in arms}
        best = _strongest(metrics, baselines)
        if best is None or metrics[unified_arm_id]["macro"] is None:
            # Missing a required type/arm invalidates the whole replicate; it is
            # never repaired by deleting a type or fixing a favourable baseline.
            invalid_indices.append(replicate_index)
            continue
        delta = metrics[unified_arm_id]["macro"] - best[1]
        delta_values.append(delta)
        selected_baseline_counts[best[0]] += 1
        replicate_rows.append(
            {
                "replicate_index": replicate_index,
                "selected_baseline_arm_id": best[0],
                "strongest_baseline_macro": best[1],
                "unified_macro": metrics[unified_arm_id]["macro"],
                "delta": delta,
            }
        )
        for arm in arms:
            risk = selective_risk_coverage(row for _, row in selected[arm])
            for metric in RISK_METRICS:
                risk_values[arm][metric].append(risk[metric])
            if segmentation_records is not None:
                raw_records = _selected_segment_records(selected[arm], segments)
                segment_metric = evaluate_segmentation(
                    raw_records,
                    label_universe=label_universe,
                    iou_threshold=iou_threshold,
                )
                segmentation_recomputations += 1
                for metric, path in SEGMENT_CI_PATHS.items():
                    segment_values[arm][metric].append(_path(segment_metric, path))

    valid = len(delta_values)
    return {
        "method": "paired_cluster_bootstrap",
        "selection_aware": True,
        "seed": seed,
        "random_generator": "numpy.random.Generator(numpy.random.PCG64)",
        "requested_replicates": replicates,
        "valid_replicates": valid,
        "invalid_replicates": len(invalid_indices),
        "invalid_replicate_indices": invalid_indices,
        "interval_algorithm": "percentile",
        "interval_percentiles": list(INTERVAL_PERCENTILES),
        "cluster_key": "source_group_id",
        "paired_keys": ["case_id", "attempt_index", "arm_id", "comparison_group_id"],
        "sample_size": _sample_sizes(rows_by_arm, types),
        "point": {
            "unified_arm_id": unified_arm_id,
            "unified": point_metrics[unified_arm_id],
            "baselines": {arm: point_metrics[arm] for arm in baselines},
            "strongest_baseline_arm_id": point_best[0],
            "strongest_baseline_macro": point_best[1],
            "delta": point_delta,
        },
        "delta_confidence_interval": _percentile_interval(delta_values),
        "replicates": replicate_rows,
        "replicate_baseline_ids": [row["selected_baseline_arm_id"] for row in replicate_rows],
        "baseline_selection_counts": {arm: selected_baseline_counts.get(arm, 0) for arm in baselines},
        "baseline_selection_frequencies": {
            arm: safe_ratio(selected_baseline_counts.get(arm, 0), valid) for arm in baselines
        },
        "selective_risk": {
            "point": point_risk,
            "confidence_intervals": {
                arm: {metric: _percentile_interval(values) for metric, values in metrics_.items()}
                for arm, metrics_ in risk_values.items()
            },
        },
        "segmentation": (
            {
                "point": point_segments,
                "confidence_intervals": {
                    arm: {metric: _percentile_interval(values) for metric, values in metrics_.items()}
                    for arm, metrics_ in segment_values.items()
                },
                "matching_recomputed_per_replicate": True,
                "matching_recomputations": segmentation_recomputations,
            }
            if segmentation_records is not None
            else None
        ),
        "certification_only": certification_only,
        "quality_conclusion": None,
    }


def segmentation_cluster_bootstrap(
    records: Iterable[Mapping[str, Any]],
    *,
    seed: int = DEFAULT_SEED,
    replicates: int = DEFAULT_REPLICATES,
    label_universe: Iterable[str] | None = None,
    iou_threshold: float = 0.5,
) -> dict[str, Any]:
    """Standalone raw-segment cluster bootstrap for one arm/comparison group."""

    if type(seed) is not int or seed < 0 or type(replicates) is not int or replicates < 1:
        raise ValueError("seed must be non-negative and replicates positive")
    rows = [dict(record) for record in records]
    if not rows:
        raise ValueError("segmentation bootstrap requires records")
    contexts = {(row.get("arm_id"), row.get("comparison_group_id", "")) for row in rows}
    if len(contexts) != 1:
        raise ValueError("standalone segmentation bootstrap requires one arm/comparison group")
    if any(not isinstance(row.get("source_group_id"), str) or not row["source_group_id"] for row in rows):
        raise ValueError("every segmentation record requires source_group_id")
    clusters = sorted({row["source_group_id"] for row in rows})
    point = evaluate_segmentation(rows, label_universe=label_universe, iou_threshold=iou_threshold)
    values = {metric: [] for metric in SEGMENT_CI_PATHS}
    rng = np.random.Generator(np.random.PCG64(seed))
    for _ in range(replicates):
        draw = rng.integers(0, len(clusters), size=len(clusters))
        selected = [row for cluster_index in draw for row in rows if row["source_group_id"] == clusters[int(cluster_index)]]
        metric = evaluate_segmentation(selected, label_universe=label_universe, iou_threshold=iou_threshold)
        for name, path in SEGMENT_CI_PATHS.items():
            values[name].append(_path(metric, path))
    return {
        "method": "paired_cluster_bootstrap",
        "seed": seed,
        "random_generator": "numpy.random.Generator(numpy.random.PCG64)",
        "requested_replicates": replicates,
        "valid_replicates": replicates,
        "interval_algorithm": "percentile",
        "interval_percentiles": list(INTERVAL_PERCENTILES),
        "sample_size": {
            "independent_unit": "source_group_id",
            "source_groups": len(clusters),
            "cases": len({row.get("case_id") for row in rows}),
            "attempts": len(rows),
            "attempts_are_independent_samples": False,
        },
        "point": point,
        "confidence_intervals": {name: _percentile_interval(items) for name, items in values.items()},
        "matching_recomputed_per_replicate": True,
        "matching_recomputations": replicates + 1,
        "quality_conclusion": None,
    }


def clopper_pearson_one_sided_upper_bound(
    errors: int,
    n_trials: int,
    *,
    confidence: float = 0.95,
) -> float | None:
    """Exact one-sided Clopper-Pearson upper confidence bound for binomial rate."""
    if type(errors) is not int or type(n_trials) is not int:
        raise ValueError("errors and n_trials must be integers")
    if not (0.0 < float(confidence) < 1.0):
        raise ValueError("confidence must lie strictly in (0, 1)")
    if n_trials <= 0:
        return None
    if errors < 0 or errors > n_trials:
        raise ValueError("errors must be within [0, n_trials]")
    if errors == n_trials:
        return 1.0
    alpha = 1.0 - float(confidence)
    if errors == 0:
        return 1.0 - (alpha ** (1.0 / float(n_trials)))

    def _binom_cdf(p: float) -> float:
        log_n_fact = math.lgamma(n_trials + 1)
        log_p = math.log(p)
        log_q = math.log(1.0 - p)
        total = 0.0
        for k in range(errors + 1):
            log_pmf = (
                log_n_fact
                - math.lgamma(k + 1)
                - math.lgamma(n_trials - k + 1)
                + k * log_p
                + (n_trials - k) * log_q
            )
            total += math.exp(log_pmf)
        return total

    lo, hi = 0.0, 1.0
    for _ in range(80):
        mid = 0.5 * (lo + hi)
        if _binom_cdf(mid) > alpha:
            lo = mid
        else:
            hi = mid
    return hi


def evaluate_sc009_false_confirmation_bound(
    *,
    false_confirmations: int,
    n_independent_groups: int,
    max_rate: float = 0.05,
    confidence: float = 0.95,
) -> dict[str, Any]:
    """043 T177: Judge SC-009 via exact one-sided Clopper-Pearson upper bound.

    Never lowers ``max_rate`` to fit smaller samples: at ``max_rate=0.05`` and
    ``confidence=0.95``, even 0 false confirmations yields upper bound ~9.50% at
    n=30 (``provisional_unachievable_at_sample_size``) and requires n>=60 (~4.87%).
    """
    if not (0.0 < float(max_rate) < 1.0):
        raise ValueError("max_rate must lie strictly in (0, 1)")
    alpha = 1.0 - float(confidence)
    min_groups_zero_err = math.ceil(math.log(alpha) / math.log(1.0 - float(max_rate)))
    upper = clopper_pearson_one_sided_upper_bound(
        false_confirmations, n_independent_groups, confidence=confidence
    )
    if upper is None:
        return {
            "method": "clopper_pearson_one_sided_upper",
            "confidence": float(confidence),
            "max_rate": float(max_rate),
            "false_confirmations": int(false_confirmations),
            "n_independent_groups": int(n_independent_groups),
            "observed_rate": None,
            "upper_bound": None,
            "statistically_achievable": False,
            "meets_threshold": False,
            "min_independent_groups_at_zero_errors": min_groups_zero_err,
            "certification_status": "unmeasured",
        }
    best_possible = clopper_pearson_one_sided_upper_bound(0, n_independent_groups, confidence=confidence)
    achievable = best_possible is not None and best_possible <= float(max_rate)
    meets = achievable and (upper <= float(max_rate))
    if not achievable:
        status = "provisional_unachievable_at_sample_size"
    elif meets:
        status = "certified"
    else:
        status = "failed"
    return {
        "method": "clopper_pearson_one_sided_upper",
        "confidence": float(confidence),
        "max_rate": float(max_rate),
        "false_confirmations": int(false_confirmations),
        "n_independent_groups": int(n_independent_groups),
        "observed_rate": safe_ratio(false_confirmations, n_independent_groups),
        "upper_bound": upper,
        "statistically_achievable": achievable,
        "meets_threshold": meets,
        "min_independent_groups_at_zero_errors": min_groups_zero_err,
        "certification_status": status,
    }


def sc008_bootstrap(outcomes: Iterable[Any], cases: Any = None, **kwargs: Any) -> dict[str, Any]:
    """Fail-closed fresh test_general_30@2 wrapper; no quality verdict is inferred."""

    kwargs["certification_only"] = True
    return paired_cluster_bootstrap(outcomes, cases, **kwargs)


# Report-friendly aliases.
paired_bootstrap = paired_cluster_bootstrap
risk_coverage = selective_risk_coverage
cluster_bootstrap_segmentation = segmentation_cluster_bootstrap


__all__ = [
    "CERTIFICATION_TASK_TYPES",
    "DEFAULT_BASELINE_ARMS",
    "DEFAULT_REPLICATES",
    "DEFAULT_SEED",
    "INTERVAL_PERCENTILES",
    "RISK_COVERAGES",
    "RISK_METRICS",
    "SEGMENT_CI_PATHS",
    "clopper_pearson_one_sided_upper_bound",
    "cluster_bootstrap_segmentation",
    "evaluate_sc009_false_confirmation_bound",
    "paired_bootstrap",
    "paired_cluster_bootstrap",
    "risk_coverage",
    "sc008_bootstrap",
    "segmentation_cluster_bootstrap",
    "selective_risk_coverage",
]
