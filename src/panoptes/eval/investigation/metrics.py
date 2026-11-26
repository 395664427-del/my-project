"""Per-case pass@k / pass^k and macro averages for 043 (FR-010).

The unit of the macro average is a *case within one arm/comparison group*, not a
pool of attempts.  ``pass@k`` estimates at least one strict success in k draws;
``pass^k`` estimates all k draws succeeding.  Failed, timed-out and cancelled
attempts remain ordinary false strict-success observations.
"""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass
from typing import Any, Iterable, Mapping

from .schema import EvaluationOutcome


def _count(name: str, value: int, *, minimum: int = 0) -> int:
    if type(value) is not int or value < minimum:
        raise ValueError(f"{name} must be an integer >= {minimum}")
    return value


def _validate(n: int, c: int, k: int) -> None:
    _count("n", n, minimum=1)
    _count("c", c, minimum=0)
    _count("k", k, minimum=1)
    if c > n:
        raise ValueError("c cannot exceed n")
    if k > n:
        raise ValueError("k cannot exceed n")


def pass_at_k(n: int, c: int, k: int) -> float:
    """``1 - C(n-c,k)/C(n,k)``: at least one success in k attempts."""

    _validate(n, c, k)
    if n - c < k:
        return 1.0
    return 1.0 - math.comb(n - c, k) / math.comb(n, k)


def pass_caret_k(n: int, c: int, k: int) -> float:
    """``C(c,k)/C(n,k)``: all k attempts are strict successes."""

    _validate(n, c, k)
    if c < k:
        return 0.0
    return math.comb(c, k) / math.comb(n, k)


def pass_hat_k(n: int, c: int, k: int) -> float:
    """Compatibility spelling for the repository's older pass^k helper."""

    return pass_caret_k(n, c, k)


def pass_at_1(n: int, c: int) -> float:
    return pass_at_k(n, c, 1)


def macro_average(values: Iterable[float]) -> float | None:
    """Unweighted macro average; empty input is undefined (null)."""

    items = tuple(values)
    if not items:
        return None
    if any(type(value) not in {int, float} or not math.isfinite(value) for value in items):
        raise ValueError("macro average requires finite numeric values")
    return sum(items) / len(items)


@dataclass(frozen=True)
class CasePassMetrics:
    case_id: str
    n: int
    c: int
    values: dict[str, float]
    arm_id: str | None = None
    comparison_group_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "case_id": self.case_id,
            "arm_id": self.arm_id,
            "comparison_group_id": self.comparison_group_id,
            "n": self.n,
            "c": self.c,
            **self.values,
        }


@dataclass(frozen=True)
class PassMetricReport:
    per_case: tuple[CasePassMetrics, ...]
    macro: dict[str, float | None]

    def to_dict(self) -> dict[str, Any]:
        return {
            "per_case": [case.to_dict() for case in self.per_case],
            "macro": dict(self.macro),
            "aggregation": "compute_per_case_then_macro_average",
        }


def _success(value: bool | EvaluationOutcome | Mapping[str, Any]) -> bool:
    if isinstance(value, EvaluationOutcome):
        return value.strict_success
    if isinstance(value, bool):
        return value
    if isinstance(value, Mapping):
        if "outcome_id" in value:
            return EvaluationOutcome.model_validate(value).strict_success
        if type(value.get("strict_success")) is bool:
            return value["strict_success"]
    raise TypeError("attempts must be booleans or EvaluationOutcome records")


def _attempt_index(value: bool | EvaluationOutcome | Mapping[str, Any]) -> int | None:
    if isinstance(value, EvaluationOutcome):
        return value.stability.attempt_index
    if isinstance(value, Mapping) and "outcome_id" in value:
        return EvaluationOutcome.model_validate(value).stability.attempt_index
    return None


def _case_metrics(
    case_id: str,
    attempts: Iterable[bool | EvaluationOutcome | Mapping[str, Any]],
    ks: tuple[int, ...],
    *,
    arm_id: str | None = None,
    comparison_group_id: str | None = None,
) -> CasePassMetrics:
    rows = tuple(attempts)
    if not rows:
        raise ValueError(f"case {case_id!r} has no recorded attempts")
    indices = [index for row in rows if (index := _attempt_index(row)) is not None]
    if len(indices) != len(set(indices)):
        raise ValueError(f"case {case_id!r} contains duplicate attempt_index values")
    n = len(rows)
    successes = [_success(row) for row in rows]
    c = sum(successes)
    values: dict[str, float] = {}
    for k in ks:
        values[f"pass@{k}"] = pass_at_k(n, c, k)
        values[f"pass^{k}"] = pass_caret_k(n, c, k)
    return CasePassMetrics(
        case_id=case_id,
        arm_id=arm_id,
        comparison_group_id=comparison_group_id,
        n=n,
        c=c,
        values=values,
    )


def per_case_pass_metrics(
    attempts_by_case: Mapping[str, Iterable[bool | EvaluationOutcome | Mapping[str, Any]]],
    *,
    ks: Iterable[int] = (1, 3, 5),
) -> tuple[CasePassMetrics, ...]:
    """Compute each case independently; never pool attempts across cases."""

    metric_ks = tuple(ks)
    if not metric_ks:
        raise ValueError("at least one k is required")
    # Validate k early; per-case validation below also enforces k <= that case's n.
    for k in metric_ks:
        _count("k", k, minimum=1)
    return tuple(
        _case_metrics(case_id, attempts_by_case[case_id], metric_ks)
        for case_id in sorted(attempts_by_case)
    )


def macro_pass_metrics(
    cases: Mapping[str, Iterable[bool | EvaluationOutcome | Mapping[str, Any]]]
    | Iterable[CasePassMetrics],
    *,
    ks: Iterable[int] = (1, 3, 5),
) -> dict[str, float | None]:
    """Macro-average per-case values; empty case collections yield nulls."""

    metric_ks = tuple(ks)
    per_case = (
        per_case_pass_metrics(cases, ks=metric_ks)
        if isinstance(cases, Mapping)
        else tuple(cases)
    )
    result: dict[str, float | None] = {}
    for k in metric_ks:
        for prefix in ("pass@", "pass^"):
            name = f"{prefix}{k}"
            result[name] = macro_average(case.values[name] for case in per_case)
    return result


def outcome_pass_report(
    outcomes: Iterable[EvaluationOutcome | Mapping[str, Any]],
    *,
    ks: Iterable[int] = (1, 3, 5),
) -> PassMetricReport:
    """Compute one arm/comparison group; reject cross-arm macro pooling."""

    groups: dict[tuple[str, str, str], list[EvaluationOutcome]] = defaultdict(list)
    for value in outcomes:
        outcome = value if isinstance(value, EvaluationOutcome) else EvaluationOutcome.model_validate(value)
        groups[(outcome.case_id, outcome.arm.arm_id, outcome.comparison_group_id)].append(outcome)
    contexts = {(arm_id, comparison_group_id) for _, arm_id, comparison_group_id in groups}
    if len(contexts) > 1:
        raise ValueError("one pass report requires exactly one arm and comparison group")
    metric_ks = tuple(ks)
    per_case = tuple(
        _case_metrics(
            case_id,
            rows,
            metric_ks,
            arm_id=arm_id,
            comparison_group_id=comparison_group_id,
        )
        for (case_id, arm_id, comparison_group_id), rows in sorted(groups.items())
    )
    return PassMetricReport(per_case=per_case, macro=macro_pass_metrics(per_case, ks=metric_ks))


def pass_metric_report(
    attempts_by_case: Mapping[str, Iterable[bool | EvaluationOutcome | Mapping[str, Any]]],
    *,
    ks: Iterable[int] = (1, 3, 5),
) -> PassMetricReport:
    metric_ks = tuple(ks)
    per_case = per_case_pass_metrics(attempts_by_case, ks=metric_ks)
    return PassMetricReport(per_case=per_case, macro=macro_pass_metrics(per_case, ks=metric_ks))


per_case_metrics = per_case_pass_metrics
macro_metrics = macro_pass_metrics


__all__ = [
    "CasePassMetrics",
    "PassMetricReport",
    "macro_average",
    "macro_metrics",
    "macro_pass_metrics",
    "outcome_pass_report",
    "pass_at_1",
    "pass_at_k",
    "pass_caret_k",
    "pass_hat_k",
    "pass_metric_report",
    "per_case_metrics",
    "per_case_pass_metrics",
]
