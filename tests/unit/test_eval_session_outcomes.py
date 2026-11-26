"""Denominator conservation tests with synthetic offline outcomes only."""

from __future__ import annotations

import pytest

from panoptes.eval.investigation.outcomes import (
    AttemptKey,
    DenominatorReport,
    reconcile_attempts,
    safe_ratio,
)
from panoptes.eval.investigation.schema import EvaluationOutcome
from unit.test_eval_session_schema import make_outcome_payload


def make_key(index: int, *, case_id: str = "case_fresh_1", arm_id: str = "unified") -> AttemptKey:
    return AttemptKey(
        case_id=case_id,
        arm_id=arm_id,
        attempt_index=index,
        comparison_group_id="comparison_fresh_1",
    )


def make_record(key: AttemptKey, outcome_id: str) -> EvaluationOutcome:
    payload = make_outcome_payload()
    payload.update({
        "outcome_id": outcome_id,
        "case_id": key.case_id,
        "run_id": f"run_{outcome_id}",
        "attempt_id": f"attempt_{outcome_id}",
        "comparison_group_id": key.comparison_group_id,
    })
    payload["arm"]["arm_id"] = key.arm_id
    payload["trace_ref"]["run_id"] = payload["run_id"]
    payload["stability"].update({
        "repeat_group_id": f"repeat_{key.case_id}_{key.arm_id}",
        "attempt_index": key.attempt_index,
        "attempt_count": 5,
    })
    return EvaluationOutcome.model_validate(payload)


def make_failure(key: AttemptKey, outcome_id: str, run_status: str) -> EvaluationOutcome:
    payload = make_record(key, outcome_id).model_dump(mode="python")
    codes = {
        "failed": "crash",
        "timed_out": "timeout",
        "cancelled": "cancelled",
        "invalid_output": "invalid_output",
        "missing_artifact": "missing_artifact",
        "routing_error": "routing_error",
    }
    payload.update({
        "run_status": run_status,
        "answer_correctness": "incorrect",
        "final_decision": "cancelled" if run_status == "cancelled" else "failed",
        "semantic_correct": False,
        "evidence_accessible": None,
        "evidence_supports_claim": None,
        "trace_valid": None,
        "reasoning_valid": None,
        "required_subgoals_closed": False,
        "delivery_complete": False,
        "classification": "failed",
        "strict_success": False,
        "certification_eligible": False,
        "failure_reason": {
            "code": codes[run_status],
            "retryable": run_status == "timed_out",
            "detail": {"zh": "合成运行失败", "en": "Synthetic execution failure"},
        },
    })
    payload["stability"]["passed"] = False
    return EvaluationOutcome.model_validate(payload)


def test_complete_reconciliation_retains_timeout_crash_and_cancel_in_denominator() -> None:
    keys = [make_key(1), make_key(2), make_key(3), make_key(4)]
    records = [
        make_record(keys[0], "out_success"),
        make_failure(keys[1], "out_timeout", "timed_out"),
        make_failure(keys[2], "out_crash", "failed"),
        make_failure(keys[3], "out_cancel", "cancelled"),
    ]
    report = reconcile_attempts(keys, records)

    assert report.status == "COMPLETE"
    assert report.publishable is True
    assert report.planned_attempts == report.recorded_attempts == report.denominator_attempts == 4
    assert len(report.retained_failure_keys) == 3
    assert report.classification_counts["failed"] == 3
    assert report.rates["strict_success_rate"] == pytest.approx(1 / 4)
    assert report.rates["failed_rate"] == pytest.approx(3 / 4)
    assert report.rates["complete_correct_rate"] == pytest.approx(1 / 4)
    assert report.denominator_retention_rate == 1.0


def test_missing_prediction_keeps_planned_denominator_and_blocks_quality_ratios() -> None:
    keys = [make_key(1), make_key(2)]
    report = reconcile_attempts(keys, [make_record(keys[0], "out_only_returned")])

    assert report.status == "INCOMPLETE"
    assert report.planned_attempts == 2
    assert report.recorded_attempts == 1
    assert report.denominator_attempts == 2
    assert report.missing == (keys[1],)
    assert report.publishable is False
    assert report.denominator_retention_rate == 0.5
    assert report.rates["strict_success_rate"] is None
    assert report.rates["failed_rate"] is None


def test_duplicate_predictions_are_preserved_not_deduplicated() -> None:
    key = make_key(1)
    first = make_record(key, "out_duplicate_a")
    second = make_record(key, "out_duplicate_b")
    report = reconcile_attempts([key], [first, second])

    assert report.status == "INCOMPLETE"
    assert report.planned_attempts == 1
    assert report.recorded_attempts == 2
    assert report.unique_recorded_attempts == 1
    assert report.duplicates == (key,)
    assert report.recorded_outcome_ids == ("out_duplicate_a", "out_duplicate_b")
    assert report.publishable is False
    assert report.rates["strict_success_rate"] is None


def test_unexpected_records_are_also_retained_and_marked_incomplete() -> None:
    planned = make_key(1)
    unexpected = make_key(2)
    report = reconcile_attempts(
        [planned],
        [make_record(planned, "out_planned"), make_record(unexpected, "out_unexpected")],
    )
    assert report.status == "INCOMPLETE"
    assert report.unexpected == (unexpected,)
    assert report.recorded_attempts == 2
    assert set(report.recorded_outcome_ids) == {"out_planned", "out_unexpected"}
    assert report.rates["complete_correct_rate"] is None


def test_duplicate_plan_is_invalid_preflight_configuration() -> None:
    key = make_key(1)
    with pytest.raises(ValueError, match="planned attempt keys must be unique"):
        reconcile_attempts([key, key], [])


def test_blocked_preflight_is_not_a_zero_score() -> None:
    report = DenominatorReport.blocked("no_model_before_any_case_starts")
    assert report.status == "BLOCKED"
    assert report.blocked_reason == "no_model_before_any_case_starts"
    assert report.publishable is False
    assert report.rates["strict_success_rate"] is None
    assert report.rates["failed_rate"] is None
    assert report.denominator_retention_rate is None
    assert report.to_dict()["rates"]["complete_correct_rate"] is None


def test_undefined_ratios_are_null_and_real_zero_remains_zero() -> None:
    assert safe_ratio(0, 0) is None
    assert safe_ratio(1, 0) is None
    assert safe_ratio(0, 4) == 0.0
    assert safe_ratio(1, 4) == 0.25
    with pytest.raises(ValueError):
        safe_ratio(2, 1)


def test_empty_complete_reconciliation_has_null_not_zero_rates() -> None:
    report = reconcile_attempts([], [])
    assert report.status == "COMPLETE"
    assert report.publishable is False
    assert report.rates["strict_success_rate"] is None
    assert report.denominator_retention_rate is None
