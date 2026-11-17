"""Attempt reconciliation and honest denominator reporting for 043.

A missing prediction is not silently dropped and a duplicate is not silently
 deduplicated.  Both make the report ``INCOMPLETE`` and suppress quality ratios;
raw records remain available for audit.  A preflight failure is ``BLOCKED`` and
has null scores, which is deliberately different from a measured zero.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Iterable, Literal, Mapping

from .schema import Classification, EvaluationOutcome, FAILURE_RUN_STATUSES

ReportStatus = Literal["COMPLETE", "INCOMPLETE", "BLOCKED"]
CLASSIFICATIONS: tuple[Classification, ...] = (
    "complete_correct",
    "partial_correct",
    "appropriate_abstain",
    "false_abstain",
    "incorrect_answer",
    "false_confidence",
    "evidence_valid_reasoning_invalid",
    "answer_correct_evidence_invalid",
    "failed",
)


@dataclass(frozen=True, order=True)
class AttemptKey:
    """Registered identity of one case/arm/repeat within a comparison group."""

    case_id: str
    arm_id: str
    attempt_index: int
    comparison_group_id: str = ""

    def __post_init__(self) -> None:
        if not self.case_id or not self.arm_id:
            raise ValueError("case_id and arm_id are required")
        if type(self.attempt_index) is not int or self.attempt_index < 1:
            raise ValueError("attempt_index must be a positive integer")

    @classmethod
    def from_outcome(cls, outcome: EvaluationOutcome) -> "AttemptKey":
        return cls(
            case_id=outcome.case_id,
            arm_id=outcome.arm.arm_id,
            attempt_index=outcome.stability.attempt_index,
            comparison_group_id=outcome.comparison_group_id,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "case_id": self.case_id,
            "arm_id": self.arm_id,
            "attempt_index": self.attempt_index,
            "comparison_group_id": self.comparison_group_id,
        }


def _coerce_key(value: AttemptKey | Mapping[str, Any]) -> AttemptKey:
    if isinstance(value, AttemptKey):
        return value
    return AttemptKey(
        case_id=value["case_id"],
        arm_id=value["arm_id"],
        attempt_index=value["attempt_index"],
        comparison_group_id=value.get("comparison_group_id", ""),
    )


def safe_ratio(numerator: int | float, denominator: int | float) -> float | None:
    """Return a real ratio, or ``None`` when its denominator is undefined."""

    if type(numerator) not in {int, float} or type(denominator) not in {int, float}:
        raise TypeError("ratio operands must be real numbers")
    if numerator < 0 or denominator < 0:
        raise ValueError("ratio operands cannot be negative")
    if denominator == 0:
        return None
    if numerator > denominator:
        raise ValueError("ratio numerator cannot exceed denominator")
    return numerator / denominator


@dataclass(frozen=True)
class DenominatorReport:
    """Lossless reconciliation result; ratios are publishable only when complete."""

    status: ReportStatus
    planned: tuple[AttemptKey, ...] = ()
    recorded: tuple[EvaluationOutcome, ...] = ()
    missing: tuple[AttemptKey, ...] = ()
    duplicates: tuple[AttemptKey, ...] = ()
    unexpected: tuple[AttemptKey, ...] = ()
    blocked_reason: str | None = None
    classification_counts: dict[Classification, int] = field(default_factory=dict)

    @classmethod
    def blocked(
        cls,
        reason: str,
        *,
        planned: Iterable[AttemptKey | Mapping[str, Any]] = (),
        recorded: Iterable[EvaluationOutcome | Mapping[str, Any]] = (),
    ) -> "DenominatorReport":
        """Represent whole-run preflight failure without converting it to score 0."""

        planned_keys = tuple(_coerce_key(item) for item in planned)
        outcomes = tuple(
            item if isinstance(item, EvaluationOutcome) else EvaluationOutcome.model_validate(item)
            for item in recorded
        )
        counts = Counter(outcome.classification for outcome in outcomes)
        return cls(
            status="BLOCKED",
            planned=planned_keys,
            recorded=outcomes,
            blocked_reason=reason,
            classification_counts={name: counts.get(name, 0) for name in CLASSIFICATIONS},
        )

    @property
    def planned_attempts(self) -> int:
        return len(self.planned)

    @property
    def recorded_attempts(self) -> int:
        """Raw row count, including duplicates and unexpected records."""

        return len(self.recorded)

    @property
    def denominator_attempts(self) -> int:
        """The registered denominator, including planned-but-missing attempts."""

        return self.planned_attempts

    @property
    def unique_recorded_attempts(self) -> int:
        return len({AttemptKey.from_outcome(outcome) for outcome in self.recorded})

    @property
    def recorded_outcome_ids(self) -> tuple[str, ...]:
        """Keep every recorded id, including repeated ids and duplicate keys."""

        return tuple(outcome.outcome_id for outcome in self.recorded)

    @property
    def retained_failure_keys(self) -> tuple[AttemptKey, ...]:
        return tuple(
            AttemptKey.from_outcome(outcome)
            for outcome in self.recorded
            if outcome.run_status in FAILURE_RUN_STATUSES
        )

    @property
    def planned_recorded_conserved(self) -> bool:
        return bool(
            self.status == "COMPLETE"
            and self.planned_attempts == self.recorded_attempts
            and not self.missing
            and not self.duplicates
            and not self.unexpected
        )

    @property
    def publishable(self) -> bool:
        return self.planned_recorded_conserved and self.planned_attempts > 0

    @property
    def strict_success_attempts(self) -> int:
        return sum(outcome.strict_success for outcome in self.recorded)

    @property
    def denominator_retention_rate(self) -> float | None:
        if self.status == "BLOCKED" or not self.planned:
            return None
        return safe_ratio(self.planned_attempts - len(self.missing), self.planned_attempts)

    @property
    def rates(self) -> dict[str, float | None]:
        """Quality ratios; incomplete/blocked/empty reports use null, never zero."""

        names = [*CLASSIFICATIONS, "strict_success"]
        if not self.publishable:
            return {f"{name}_rate": None for name in names}
        denominator = self.denominator_attempts
        result = {
            f"{name}_rate": safe_ratio(self.classification_counts.get(name, 0), denominator)
            for name in CLASSIFICATIONS
        }
        result["strict_success_rate"] = safe_ratio(self.strict_success_attempts, denominator)
        return result

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "publishable": self.publishable,
            "blocked_reason": self.blocked_reason,
            "planned_attempts": self.planned_attempts,
            "recorded_attempts": self.recorded_attempts,
            "unique_recorded_attempts": self.unique_recorded_attempts,
            "denominator_attempts": self.denominator_attempts,
            "planned_recorded_conserved": self.planned_recorded_conserved,
            "denominator_retention_rate": self.denominator_retention_rate,
            "missing_attempts": [key.to_dict() for key in self.missing],
            "duplicate_attempts": [key.to_dict() for key in self.duplicates],
            "unexpected_attempts": [key.to_dict() for key in self.unexpected],
            "retained_failure_attempts": [key.to_dict() for key in self.retained_failure_keys],
            "recorded_outcome_ids": list(self.recorded_outcome_ids),
            "classification_counts": dict(self.classification_counts),
            "strict_success_attempts": self.strict_success_attempts,
            "rates": self.rates,
        }


def reconcile_attempts(
    planned: Iterable[AttemptKey | Mapping[str, Any]],
    recorded: Iterable[EvaluationOutcome | Mapping[str, Any]],
) -> DenominatorReport:
    """Reconcile registered attempts without deleting missing/duplicate/failed rows.

    Duplicate keys in the *plan* are an invalid configuration and raise
    ``ValueError``; the caller should turn that preflight error into
    :meth:`DenominatorReport.blocked`.  Duplicate *recorded* keys are retained in
    the report and make it incomplete instead.
    """

    planned_keys = tuple(_coerce_key(item) for item in planned)
    if len(set(planned_keys)) != len(planned_keys):
        raise ValueError("planned attempt keys must be unique; treat duplicate plans as BLOCKED")
    outcomes = tuple(
        item if isinstance(item, EvaluationOutcome) else EvaluationOutcome.model_validate(item)
        for item in recorded
    )

    planned_set = set(planned_keys)
    recorded_keys = [AttemptKey.from_outcome(outcome) for outcome in outcomes]
    recorded_set = set(recorded_keys)
    key_counts = Counter(recorded_keys)
    missing = tuple(key for key in planned_keys if key not in recorded_set)
    duplicates = tuple(key for key in planned_keys if key_counts[key] > 1)
    # Unexpected duplicates are also duplicates; unexpected rows stay in `recorded`.
    duplicates += tuple(key for key in sorted(recorded_set - planned_set) if key_counts[key] > 1)
    unexpected = tuple(key for key in sorted(recorded_set - planned_set))

    status: ReportStatus = "COMPLETE"
    if missing or duplicates or unexpected:
        status = "INCOMPLETE"
    counts = Counter(outcome.classification for outcome in outcomes)
    return DenominatorReport(
        status=status,
        planned=planned_keys,
        recorded=outcomes,
        missing=missing,
        duplicates=duplicates,
        unexpected=unexpected,
        classification_counts={name: counts.get(name, 0) for name in CLASSIFICATIONS},
    )


# Runner/report-friendly aliases.
reconcile_outcomes = reconcile_attempts
summarize_outcomes = reconcile_attempts
ratio = safe_ratio


__all__ = [
    "CLASSIFICATIONS",
    "AttemptKey",
    "DenominatorReport",
    "ReportStatus",
    "ratio",
    "reconcile_attempts",
    "reconcile_outcomes",
    "safe_ratio",
    "summarize_outcomes",
]
