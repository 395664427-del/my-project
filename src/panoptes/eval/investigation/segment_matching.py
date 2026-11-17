"""Deterministic multi-segment matching and metrics for 043 v2.

The primary matcher is one-to-one, per source and label, and maximises *total*
IoU at the frozen primary threshold (0.5).  It is not a greedy matcher.  All
unmatched predictions remain visible as false positives, coverage-adjusted IoU
zeros, and (when body-eligible) unsupported extra segments.

This module consumes already produced gold/prediction records only.  It never
loads media, invokes a model, or turns an unknown facet into a negative class.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Iterable, Mapping

import numpy as np

from .outcomes import safe_ratio

PRIMARY_IOU_THRESHOLD = 0.5
OUT_OF_TAXONOMY_LABEL = "__out_of_taxonomy__"
CLAIM_FACETS = ("action", "outcome", "negative", "actor")
ACTIVITY_VALUES = ("ongoing", "completed", "interrupted")
OUTCOME_VALUES = ("succeeded", "failed")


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


def _finite_number(value: Any, name: str) -> float:
    if type(value) not in {int, float} or not math.isfinite(value):
        raise ValueError(f"{name} must be a finite number")
    return float(value)


def _window(segment: Any) -> tuple[float, float]:
    window = _get(segment, "window", segment)
    start = _nested(window, "t_start", default=_get(window, "start_s"))
    end = _nested(window, "t_end", default=_get(window, "end_s"))
    start_s = _finite_number(start, "segment start")
    end_s = _finite_number(end, "segment end")
    if start_s < 0 or end_s <= start_s:
        raise ValueError("segment window requires 0 <= start < end")
    return start_s, end_s


def _label(segment: Any) -> str:
    label = _get(segment, "category_id")
    if label is None:
        label = _nested(segment, "category", "id")
    if label is None:
        label = _get(segment, "label")
    if not isinstance(label, str) or not label:
        raise ValueError("every segment requires a non-empty category_id/category.id/label")
    return label


def _segment_id(segment: Any) -> str:
    segment_id = _get(segment, "segment_id", _get(segment, "id"))
    if not isinstance(segment_id, str) or not segment_id:
        raise ValueError("every segment requires a non-empty segment_id")
    return segment_id


def temporal_iou(first: Any, second: Any) -> float:
    """Intersection over union for two half-open temporal windows."""

    first_start, first_end = _window(first)
    second_start, second_end = _window(second)
    intersection = max(0.0, min(first_end, second_end) - max(first_start, second_start))
    union = max(first_end, second_end) - min(first_start, second_start)
    return intersection / union if union else 0.0


def _hungarian(cost: list[list[float]]) -> list[int]:
    """Exact rectangular Hungarian assignment; deterministic column tie order.

    Returns one column per row.  The implementation requires rows <= columns.
    """

    row_count = len(cost)
    column_count = len(cost[0]) if row_count else 0
    if row_count > column_count:
        raise ValueError("Hungarian input must have rows <= columns")
    u = [0.0] * (row_count + 1)
    v = [0.0] * (column_count + 1)
    p = [0] * (column_count + 1)
    way = [0] * (column_count + 1)
    for row in range(1, row_count + 1):
        p[0] = row
        column0 = 0
        minimum = [math.inf] * (column_count + 1)
        used = [False] * (column_count + 1)
        while True:
            used[column0] = True
            row0 = p[column0]
            delta = math.inf
            column1 = 0
            for column in range(1, column_count + 1):
                if used[column]:
                    continue
                current = cost[row0 - 1][column - 1] - u[row0] - v[column]
                if current < minimum[column]:
                    minimum[column] = current
                    way[column] = column0
                if minimum[column] < delta:
                    delta = minimum[column]
                    column1 = column
            for column in range(column_count + 1):
                if used[column]:
                    u[p[column]] += delta
                    v[column] -= delta
                else:
                    minimum[column] -= delta
            column0 = column1
            if p[column0] == 0:
                break
        while True:
            column1 = way[column0]
            p[column0] = p[column1]
            column0 = column1
            if column0 == 0:
                break
    assignment = [-1] * row_count
    for column in range(1, column_count + 1):
        if p[column]:
            assignment[p[column] - 1] = column - 1
    return assignment


def _maximum_iou_assignment(iou: list[list[float]]) -> list[tuple[int, int]]:
    """Maximise total IoU while allowing zero-weight unmatched dummies."""

    if not iou or not iou[0]:
        return []
    size = max(len(iou), len(iou[0]))
    # Eligible pairs have negative cost; ineligible pairs and dummies cost zero.
    # Consequently the solver never trades a positive-IoU pair for a dummy.
    cost = [[0.0] * size for _ in range(size)]
    for row, values in enumerate(iou):
        for column, value in enumerate(values):
            cost[row][column] = -value
    assignment = _hungarian(cost)
    return [
        (row, column)
        for row, column in enumerate(assignment)
        if row < len(iou) and 0 <= column < len(iou[0]) and iou[row][column] > 0
    ]


@dataclass(frozen=True)
class SegmentPair:
    gold_id: str
    predicted_id: str
    label: str
    iou: float
    start_error_s: float
    end_error_s: float
    case_id: str = ""
    source_group_id: str = ""
    source_id: str = ""
    attempt_index: int | None = None
    arm_id: str | None = None
    comparison_group_id: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "case_id": self.case_id,
            "source_group_id": self.source_group_id,
            "source_id": self.source_id,
            "attempt_index": self.attempt_index,
            "arm_id": self.arm_id,
            "comparison_group_id": self.comparison_group_id,
            "gold_id": self.gold_id,
            "predicted_id": self.predicted_id,
            "label": self.label,
            "iou": self.iou,
            "start_error_s": self.start_error_s,
            "end_error_s": self.end_error_s,
        }


@dataclass(frozen=True)
class SegmentMatchResult:
    matches: tuple[SegmentPair, ...]
    unmatched_gold_ids: tuple[str, ...]
    unmatched_prediction_ids: tuple[str, ...]
    required_gold_ids: tuple[str, ...]
    unsupported_extra_segment_ids: tuple[str, ...]
    out_of_taxonomy_prediction_ids: tuple[str, ...] = ()

    @property
    def matched_required_gold_ids(self) -> tuple[str, ...]:
        required = set(self.required_gold_ids)
        return tuple(pair.gold_id for pair in self.matches if pair.gold_id in required)

    @property
    def all_required_matched(self) -> bool:
        return len(self.matched_required_gold_ids) == len(self.required_gold_ids)

    @property
    def required_match_recall(self) -> float | None:
        return safe_ratio(len(self.matched_required_gold_ids), len(self.required_gold_ids))

    @property
    def required_match_pass(self) -> bool:
        """Matching-only gate; it is not the full semantic/evidence strict score."""

        return self.all_required_matched and not self.unsupported_extra_segment_ids


def match_segments(
    gold_segments: Iterable[Any],
    predicted_segments: Iterable[Any],
    *,
    iou_threshold: float = PRIMARY_IOU_THRESHOLD,
    label_universe: Iterable[str] | None = None,
    case_id: str = "",
    source_group_id: str = "",
    source_id: str = "",
    attempt_index: int | None = None,
    arm_id: str | None = None,
    comparison_group_id: str = "",
) -> SegmentMatchResult:
    """Match one source's segments with exact maximum total IoU per label."""

    threshold = _finite_number(iou_threshold, "iou_threshold")
    if not 0 <= threshold <= 1:
        raise ValueError("iou_threshold must be in [0, 1]")
    gold = sorted(tuple(gold_segments), key=_segment_id)
    predicted = sorted(tuple(predicted_segments), key=_segment_id)
    if len({_segment_id(item) for item in gold}) != len(gold):
        raise ValueError("gold segment_id values must be unique within a source")
    if len({_segment_id(item) for item in predicted}) != len(predicted):
        raise ValueError("predicted segment_id values must be unique within a source")
    taxonomy = frozenset(label_universe) if label_universe is not None else None
    if taxonomy is not None:
        unknown_gold = sorted({_label(item) for item in gold} - taxonomy)
        if unknown_gold:
            raise ValueError(f"gold labels outside frozen taxonomy: {unknown_gold}")

    matched_gold: set[str] = set()
    matched_predicted: set[str] = set()
    pairs: list[SegmentPair] = []
    gold_labels = sorted({_label(item) for item in gold})
    predicted_labels = sorted({_label(item) for item in predicted} - (taxonomy or set()))
    for label in sorted(set(gold_labels) | set(predicted_labels)):
        label_gold = [item for item in gold if _label(item) == label]
        label_predicted = [item for item in predicted if _label(item) == label]
        iou = []
        for gold_item in label_gold:
            row = []
            for predicted_item in label_predicted:
                value = temporal_iou(gold_item, predicted_item)
                row.append(value if value >= threshold else 0.0)
            iou.append(row)
        for gold_index, predicted_index in _maximum_iou_assignment(iou):
            gold_item = label_gold[gold_index]
            predicted_item = label_predicted[predicted_index]
            gold_id = _segment_id(gold_item)
            predicted_id = _segment_id(predicted_item)
            gold_start, gold_end = _window(gold_item)
            predicted_start, predicted_end = _window(predicted_item)
            matched_gold.add(gold_id)
            matched_predicted.add(predicted_id)
            pairs.append(
                SegmentPair(
                    gold_id=gold_id,
                    predicted_id=predicted_id,
                    label=label,
                    iou=iou[gold_index][predicted_index],
                    start_error_s=abs(predicted_start - gold_start),
                    end_error_s=abs(predicted_end - gold_end),
                    case_id=case_id,
                    source_group_id=source_group_id,
                    source_id=source_id,
                    attempt_index=attempt_index,
                    arm_id=arm_id,
                    comparison_group_id=comparison_group_id,
                )
            )

    unmatched_gold = tuple(_segment_id(item) for item in gold if _segment_id(item) not in matched_gold)
    unmatched_predicted_items = [item for item in predicted if _segment_id(item) not in matched_predicted]
    unsupported_extra = tuple(
        _segment_id(item) for item in unmatched_predicted_items if _get(item, "body_eligible", True) is True
    )
    out_of_taxonomy = (
        tuple(_segment_id(item) for item in predicted if _label(item) not in taxonomy)
        if taxonomy is not None
        else ()
    )
    return SegmentMatchResult(
        matches=tuple(sorted(pairs, key=lambda pair: (pair.label, pair.gold_id, pair.predicted_id))),
        unmatched_gold_ids=unmatched_gold,
        unmatched_prediction_ids=tuple(_segment_id(item) for item in unmatched_predicted_items),
        required_gold_ids=tuple(_segment_id(item) for item in gold if _get(item, "required", True) is True),
        unsupported_extra_segment_ids=unsupported_extra,
        out_of_taxonomy_prediction_ids=out_of_taxonomy,
    )


def _ratio_metrics(tp: int, fp: int, fn: int) -> dict[str, int | float | None]:
    return {
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "support": tp + fn,
        "predicted": tp + fp,
        "precision": safe_ratio(tp, tp + fp),
        "recall": safe_ratio(tp, tp + fn),
        "f1": safe_ratio(2 * tp, 2 * tp + fp + fn),
    }


def _empty_counts() -> dict[str, int]:
    return {"tp": 0, "fp": 0, "fn": 0}


def _update_binary(counts: dict[str, int], gold: bool | None, predicted: bool | None) -> None:
    if gold is None:
        return  # unknown/not-applicable gold is never a negative class
    if gold is True:
        if predicted is True:
            counts["tp"] += 1
        else:
            counts["fn"] += 1  # false *and* unknown predictions miss a known positive
    elif predicted is True:
        counts["fp"] += 1


def _update_categorical(
    counts: dict[str, dict[str, int]],
    gold: Any,
    predicted: Any,
    known_values: tuple[str, ...],
) -> None:
    if gold not in known_values:
        return  # undeterminable/not_assessed is not a negative class
    for value in known_values:
        if gold == value and predicted == value:
            counts[value]["tp"] += 1
        elif gold == value:
            counts[value]["fn"] += 1
        elif predicted == value:
            counts[value]["fp"] += 1


def _boundary(values: list[float]) -> dict[str, int | float | None]:
    if not values:
        return {"count": 0, "mae": None, "p95": None}
    return {
        "count": len(values),
        "mae": float(np.mean(values)),
        "p95": float(np.percentile(values, 95, method="linear")),
    }


def unsupported_claim_rates(claims: Iterable[Mapping[str, Any]]) -> dict[str, dict[str, int | float | None]]:
    """Return unsupported/body-eligible rates for all four registered facets.

    ``support`` may be supported/unsupported/undecidable; ``supported`` may be a
    boolean.  Undecidable remains disclosed and is not silently called supported.
    Claims outside the body are retained in ``outside_body`` but not the ratio.
    """

    counts = {
        facet: {"body_eligible": 0, "unsupported": 0, "undecidable": 0, "outside_body": 0}
        for facet in CLAIM_FACETS
    }
    for claim in claims:
        facet = claim.get("facet", claim.get("claim_type"))
        if facet not in counts:
            raise ValueError(f"unsupported claim facet must be one of {CLAIM_FACETS}")
        body_eligible = claim.get("body_eligible", True)
        if type(body_eligible) is not bool:
            raise ValueError("claim body_eligible must be boolean")
        if not body_eligible:
            counts[facet]["outside_body"] += 1
            continue
        support = claim.get("support")
        if support is None and "supported" in claim:
            supported = claim["supported"]
            if type(supported) is not bool:
                raise ValueError("claim supported must be boolean when supplied")
            support = "supported" if supported else "unsupported"
        if support not in {"supported", "unsupported", "undecidable"}:
            raise ValueError("claim support must be supported/unsupported/undecidable")
        counts[facet]["body_eligible"] += 1
        if support == "unsupported":
            counts[facet]["unsupported"] += 1
        elif support == "undecidable":
            counts[facet]["undecidable"] += 1
    return {
        facet: {
            **values,
            "rate": safe_ratio(values["unsupported"], values["body_eligible"]),
        }
        for facet, values in counts.items()
    }


def _record_value(record: Any, name: str, default: Any = None) -> Any:
    return _get(record, name, default)


def _record_segments(record: Any, kind: str) -> tuple[Any, ...]:
    names = ("gold", "gold_segments", "segmentation_gold") if kind == "gold" else (
        "predicted",
        "predictions",
        "predicted_segments",
        "segments",
    )
    for name in names:
        value = _get(record, name)
        if value is not None:
            return tuple(value)
    raise ValueError(f"segmentation record requires {kind} segments")


def _generated_extra_claims(segment: Any) -> list[dict[str, Any]]:
    """Keep an unmatched body-eligible segment visible in claim accounting."""

    if _get(segment, "body_eligible", True) is not True:
        return []
    resolution = _get(segment, "resolution_status", "resolved")
    activity = _get(segment, "activity_status")
    activity_observed = _get(segment, "activity_observed")
    facets: list[str] = []
    if (
        resolution not in {"observation_unavailable", "content_undeterminable"}
        and activity != "undeterminable"
        and activity_observed is not False
    ):
        facets.append("action")
    if _get(segment, "outcome_observed") is True or _get(segment, "outcome_status") in OUTCOME_VALUES:
        facets.append("outcome")
    if _get(segment, "actor_entity_ids") or _get(segment, "actor_claim") is True:
        facets.append("actor")
    if _get(segment, "negative") is True or _get(segment, "claim_type") == "negative":
        facets.append("negative")
    segment_id = _segment_id(segment)
    return [
        {
            "claim_id": f"segment:{segment_id}:{facet}",
            "segment_id": segment_id,
            "facet": facet,
            "body_eligible": True,
            "support": "unsupported",
            "origin": "unmatched_predicted_segment",
        }
        for facet in facets
    ]


def evaluate_segmentation(
    records: Iterable[Mapping[str, Any]],
    *,
    label_universe: Iterable[str] | None = None,
    iou_threshold: float = PRIMARY_IOU_THRESHOLD,
) -> dict[str, Any]:
    """Recompute matching and all v2 segment metrics from raw segment records.

    Each record contains ``gold`` and ``predicted`` plus optional case/source/
    attempt/arm identity and explicit body ``claims``.  Attempts remain separate
    observations here; independent sample sizes are reported by the source-
    cluster bootstrap in ``statistics.py``, never inferred from attempt count.
    """

    prepared = []
    observed_labels: set[str] = set()
    for record in records:
        gold = _record_segments(record, "gold")
        predicted = _record_segments(record, "predicted")
        observed_labels.update(_label(item) for item in gold)
        observed_labels.update(_label(item) for item in predicted)
        prepared.append((record, gold, predicted))
    labels = sorted(observed_labels if label_universe is None else set(label_universe))
    if any(not isinstance(label, str) or not label for label in labels):
        raise ValueError("label_universe must contain non-empty strings")
    taxonomy = frozenset(labels) if label_universe is not None else None

    label_counts = {label: _empty_counts() for label in labels}
    label_gold = dict.fromkeys(labels, 0)
    label_predicted = dict.fromkeys(labels, 0)
    label_source_groups: dict[str, set[str]] = {label: set() for label in labels}
    facet_counts: dict[str, Any] = {
        "activity_observed": _empty_counts(),
        "activity_status": {value: _empty_counts() for value in ACTIVITY_VALUES},
        "completion": _empty_counts(),
        "outcome_observed": _empty_counts(),
        "outcome_status": {value: _empty_counts() for value in OUTCOME_VALUES},
    }
    all_matches: list[SegmentPair] = []
    unmatched_gold_rows: list[dict[str, Any]] = []
    unmatched_predicted_rows: list[dict[str, Any]] = []
    all_claims: list[Mapping[str, Any]] = []
    out_of_taxonomy_predictions = 0
    unsupported_extra_segments = 0
    required_gold_segments = 0
    matched_required_segments = 0
    source_support: dict[str, dict[str, Any]] = {}
    record_count = 0
    case_ids: set[str] = set()
    attempt_keys: set[tuple[Any, ...]] = set()

    for record, gold, predicted in prepared:
        record_count += 1
        context = {
            name: _record_value(record, name, "")
            for name in ("case_id", "source_group_id", "source_id", "comparison_group_id")
        }
        case_ids.add(context["case_id"])
        attempt_keys.add(
            (
                context["case_id"],
                _record_value(record, "attempt_index"),
                _record_value(record, "arm_id"),
                context["comparison_group_id"],
            )
        )
        result = match_segments(
            gold,
            predicted,
            iou_threshold=iou_threshold,
            label_universe=taxonomy,
            attempt_index=_record_value(record, "attempt_index"),
            arm_id=_record_value(record, "arm_id"),
            **context,
        )
        all_matches.extend(result.matches)
        required_gold_segments += len(result.required_gold_ids)
        matched_required_segments += len(result.matched_required_gold_ids)
        unsupported_extra_segments += len(result.unsupported_extra_segment_ids)
        out_of_taxonomy_predictions += len(result.out_of_taxonomy_prediction_ids)
        group = context["source_group_id"]
        support = source_support.setdefault(
            group,
            {"gold_segments": 0, "predicted_segments": 0, "matched_segments": 0, "labels": set()},
        )
        support["gold_segments"] += len(gold)
        support["predicted_segments"] += len(predicted)
        support["matched_segments"] += len(result.matches)

        gold_by_id = {_segment_id(item): item for item in gold}
        predicted_by_id = {_segment_id(item): item for item in predicted}
        for item in gold:
            label = _label(item)
            label_gold[label] += 1
            label_source_groups[label].add(group)
            support["labels"].add(label)
        for item in predicted:
            label = _label(item)
            if label in label_predicted:
                label_predicted[label] += 1
                label_source_groups[label].add(group)
            support["labels"].add(label)
        for pair in result.matches:
            label_counts[pair.label]["tp"] += 1
            gold_item = gold_by_id[pair.gold_id]
            predicted_item = predicted_by_id[pair.predicted_id]
            _update_binary(
                facet_counts["activity_observed"],
                _get(gold_item, "activity_observed"),
                _get(predicted_item, "activity_observed"),
            )
            _update_categorical(
                facet_counts["activity_status"],
                _get(gold_item, "activity_status"),
                _get(predicted_item, "activity_status"),
                ACTIVITY_VALUES,
            )
            gold_status = _get(gold_item, "activity_status")
            predicted_status = _get(predicted_item, "activity_status")
            _update_binary(
                facet_counts["completion"],
                gold_status == "completed" if gold_status in ACTIVITY_VALUES else None,
                predicted_status == "completed" if predicted_status in ACTIVITY_VALUES else None,
            )
            _update_binary(
                facet_counts["outcome_observed"],
                _get(gold_item, "outcome_observed"),
                _get(predicted_item, "outcome_observed"),
            )
            _update_categorical(
                facet_counts["outcome_status"],
                _get(gold_item, "outcome_status"),
                _get(predicted_item, "outcome_status"),
                OUTCOME_VALUES,
            )
        for segment_id in result.unmatched_gold_ids:
            label = _label(gold_by_id[segment_id])
            label_counts[label]["fn"] += 1
            unmatched_gold_rows.append({**context, "segment_id": segment_id, "label": label})
        explicit_claims = list(_record_value(record, "claims", ()) or ())
        explicit_segment_facets = {
            (claim.get("segment_id"), claim.get("facet", claim.get("claim_type")))
            for claim in explicit_claims
            if claim.get("segment_id") is not None
        }
        all_claims.extend(explicit_claims)
        for segment_id in result.unmatched_prediction_ids:
            item = predicted_by_id[segment_id]
            label = _label(item)
            if label in label_counts:
                label_counts[label]["fp"] += 1
            unmatched_predicted_rows.append(
                {
                    **context,
                    "segment_id": segment_id,
                    "label": label,
                    "body_eligible": _get(item, "body_eligible", True),
                    "unsupported": segment_id in result.unsupported_extra_segment_ids,
                }
            )
            for claim in _generated_extra_claims(item):
                if (segment_id, claim["facet"]) not in explicit_segment_facets:
                    all_claims.append(claim)

    out_counts = _empty_counts()
    for row in unmatched_predicted_rows:
        if row["label"] not in label_counts:
            out_counts["fp"] += 1
    per_label = {
        label: {
            **_ratio_metrics(**counts),
            "gold": label_gold[label],
            "predicted": label_predicted[label],
            "source_group_support": len(label_source_groups[label]),
        }
        for label, counts in label_counts.items()
    }
    if out_counts["fp"]:
        per_label[OUT_OF_TAXONOMY_LABEL] = {
            **_ratio_metrics(**out_counts),
            "gold": 0,
            "predicted": out_counts["fp"],
            "source_group_support": len(
                {
                    row["source_group_id"]
                    for row in unmatched_predicted_rows
                    if row["label"] not in label_counts
                }
            ),
        }
    macro_labels = [*labels, *([OUT_OF_TAXONOMY_LABEL] if out_counts["fp"] else [])]
    defined_f1 = [per_label[label]["f1"] for label in macro_labels if per_label[label]["f1"] is not None]

    total_tp = sum(counts["tp"] for counts in label_counts.values())
    total_fn = sum(counts["fn"] for counts in label_counts.values())
    total_fp = sum(counts["fp"] for counts in label_counts.values()) + out_counts["fp"]
    total_gold = sum(label_gold.values())
    total_predicted = sum(label_predicted.values()) + out_counts["fp"]
    matched_iou_sum = sum(pair.iou for pair in all_matches)
    start_errors = [pair.start_error_s for pair in all_matches]
    end_errors = [pair.end_error_s for pair in all_matches]

    facets: dict[str, Any] = {}
    for name, counts in facet_counts.items():
        if name in {"activity_status", "outcome_status"}:
            facets[name] = {value: _ratio_metrics(**value_counts) for value, value_counts in counts.items()}
        else:
            facets[name] = _ratio_metrics(**counts)

    return {
        "iou_threshold": float(iou_threshold),
        "matching": "one_to_one_max_total_iou_per_source_and_label",
        "sample_size": {
            "records": record_count,
            "cases": len(case_ids),
            "source_groups": len(source_support),
            "attempts": len(attempt_keys),
            "attempts_are_independent_samples": False,
        },
        "gold_segments": total_gold,
        "predicted_segments": total_predicted,
        "matched_segments": total_tp,
        "required_gold_segments": required_gold_segments,
        "matched_required_segments": matched_required_segments,
        "required_match_recall": safe_ratio(matched_required_segments, required_gold_segments),
        "all_required_matched": matched_required_segments == required_gold_segments,
        "required_match_pass": matched_required_segments == required_gold_segments and unsupported_extra_segments == 0,
        "unsupported_extra_segments": unsupported_extra_segments,
        "out_of_taxonomy_predictions": out_of_taxonomy_predictions,
        "match_precision": safe_ratio(total_tp, total_tp + total_fp),
        "match_recall": safe_ratio(total_tp, total_tp + total_fn),
        "micro_f1": safe_ratio(2 * total_tp, 2 * total_tp + total_fp + total_fn),
        "per_label": per_label,
        "label_macro_f1": float(np.mean(defined_f1)) if defined_f1 else None,
        "matched_only_iou": safe_ratio(matched_iou_sum, len(all_matches)),
        "coverage_adjusted_iou": (
            safe_ratio(matched_iou_sum, max(total_gold, total_predicted))
            if total_gold or total_predicted
            else None
        ),
        "boundary": {
            "start": _boundary(start_errors),
            "end": _boundary(end_errors),
            "pooled": _boundary(start_errors + end_errors),
            "percentile_method": "numpy.linear",
        },
        "activity_outcome_facets": facets,
        "unsupported_claims": unsupported_claim_rates(all_claims),
        "matches": [pair.to_dict() for pair in all_matches],
        "unmatched_gold": unmatched_gold_rows,
        "unmatched_predicted": unmatched_predicted_rows,
        "source_group_support": {
            group: {**values, "labels": sorted(values["labels"])}
            for group, values in sorted(source_support.items())
        },
    }


def compute_segment_metrics(
    gold_segments: Iterable[Any],
    predicted_segments: Iterable[Any],
    *,
    label_universe: Iterable[str] | None = None,
    iou_threshold: float = PRIMARY_IOU_THRESHOLD,
    claims: Iterable[Mapping[str, Any]] = (),
    **context: Any,
) -> dict[str, Any]:
    """Convenience wrapper for one case/source/attempt record."""

    record = {
        "gold": tuple(gold_segments),
        "predicted": tuple(predicted_segments),
        "claims": tuple(claims),
        **context,
    }
    return evaluate_segmentation([record], label_universe=label_universe, iou_threshold=iou_threshold)


# Explicit aliases used by offline report code.
segment_metrics = evaluate_segmentation
match_temporal_segments = match_segments


__all__ = [
    "ACTIVITY_VALUES",
    "CLAIM_FACETS",
    "OUTCOME_VALUES",
    "OUT_OF_TAXONOMY_LABEL",
    "PRIMARY_IOU_THRESHOLD",
    "SegmentMatchResult",
    "SegmentPair",
    "compute_segment_metrics",
    "evaluate_segmentation",
    "match_segments",
    "match_temporal_segments",
    "segment_metrics",
    "temporal_iou",
    "unsupported_claim_rates",
]
