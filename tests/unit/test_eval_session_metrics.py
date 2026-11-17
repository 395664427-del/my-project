"""Exact pass@k/pass^k mathematics; synthetic attempts are not quality results."""

from __future__ import annotations

import math

import pytest

from panoptes.eval.investigation.metrics import (
    macro_average,
    macro_pass_metrics,
    outcome_pass_report,
    pass_at_1,
    pass_at_k,
    pass_caret_k,
    pass_hat_k,
    pass_metric_report,
    per_case_pass_metrics,
)
from unit.test_eval_session_outcomes import make_key, make_record


def test_pass_at_k_exact_formula_and_standard_one_branch() -> None:
    assert pass_at_k(5, 0, 3) == 0.0
    assert pass_at_k(5, 1, 3) == pytest.approx(1 - math.comb(4, 3) / math.comb(5, 3))
    assert pass_at_k(5, 1, 3) == pytest.approx(0.6)
    assert pass_at_k(5, 2, 3) == pytest.approx(0.9)
    assert pass_at_k(5, 3, 3) == 1.0  # n-c < k
    assert pass_at_k(5, 5, 3) == 1.0


def test_pass_caret_k_exact_formula_and_zero_branch() -> None:
    assert pass_caret_k(5, 0, 3) == 0.0
    assert pass_caret_k(5, 2, 3) == 0.0  # c < k
    assert pass_caret_k(5, 3, 3) == pytest.approx(1 / 10)
    assert pass_caret_k(5, 4, 3) == pytest.approx(4 / 10)
    assert pass_caret_k(5, 5, 3) == 1.0
    assert pass_caret_k(10, 3, 2) == pytest.approx(3 / 45)
    assert pass_hat_k(10, 3, 2) == pass_caret_k(10, 3, 2)


def test_pass_at_1_is_strict_success_fraction() -> None:
    assert pass_at_1(5, 0) == 0.0
    assert pass_at_1(5, 2) == pytest.approx(0.4)
    assert pass_at_k(5, 2, 1) == pass_at_1(5, 2)
    assert pass_caret_k(5, 2, 1) == pass_at_1(5, 2)


@pytest.mark.parametrize("function", [pass_at_k, pass_caret_k])
@pytest.mark.parametrize(
    "args",
    [
        (0, 0, 1),
        (-1, 0, 1),
        (5, -1, 1),
        (5, 6, 1),
        (5, 1, 0),
        (5, 1, -1),
        (5, 1, 6),
        (5.0, 1, 1),
        (5, 1.0, 1),
        (5, 1, 1.0),
        (True, 1, 1),
        (5, True, 1),
        (5, 1, True),
        ("5", 1, 1),
    ],
)
def test_illegal_n_c_k_are_rejected_not_clamped(function, args) -> None:
    with pytest.raises(ValueError):
        function(*args)


def test_per_case_then_macro_average_is_not_attempt_pooling() -> None:
    attempts = {
        "case_sparse_success": [True, False, False, False, False],
        "case_stable_success": [True, True, True, True, True],
    }
    per_case = per_case_pass_metrics(attempts)
    assert [case.c for case in per_case] == [1, 5]
    assert per_case[0].values["pass@1"] == pytest.approx(0.2)
    assert per_case[0].values["pass@3"] == pytest.approx(0.6)
    assert per_case[0].values["pass^3"] == 0.0
    assert per_case[0].values["pass^5"] == 0.0
    assert per_case[1].values["pass^5"] == 1.0

    macro = macro_pass_metrics(per_case)
    assert macro["pass@1"] == pytest.approx(0.6)
    assert macro["pass@3"] == pytest.approx(0.8)
    assert macro["pass^3"] == pytest.approx(0.5)
    assert macro["pass^5"] == pytest.approx(0.5)

    # Pooling would give different, forbidden answers for pass@3/pass^3/pass^5.
    pooled_pass_at_3 = pass_at_k(10, 6, 3)
    pooled_pass_caret_3 = pass_caret_k(10, 6, 3)
    assert macro["pass@3"] != pooled_pass_at_3
    assert macro["pass^3"] != pooled_pass_caret_3


def test_failed_timeout_and_cancel_attempts_are_false_not_removed() -> None:
    # False stands for already scored failed/timed_out/cancelled outcomes.
    report = pass_metric_report({"case_failures": [True, False, False, False, False]})
    case = report.per_case[0]
    assert case.n == 5
    assert case.c == 1
    assert case.values["pass@1"] == pytest.approx(0.2)
    assert case.values["pass^5"] == 0.0
    assert report.macro["pass@3"] == pytest.approx(0.6)


def test_k_greater_than_a_cases_n_is_an_explicit_error() -> None:
    with pytest.raises(ValueError, match="k cannot exceed n"):
        per_case_pass_metrics({"case_only_one": [True]}, ks=(3,))
    with pytest.raises(ValueError, match="k cannot exceed n"):
        macro_pass_metrics({"case_only_one": [True]}, ks=(3,))


def test_empty_macro_average_and_empty_case_collection_are_null() -> None:
    assert macro_average([]) is None
    macro = macro_pass_metrics({})
    assert macro["pass@1"] is None
    assert macro["pass@3"] is None
    assert macro["pass^3"] is None
    assert macro["pass^5"] is None
    with pytest.raises(ValueError, match="no recorded attempts"):
        per_case_pass_metrics({"case_empty": []})


def test_outcome_report_rejects_cross_arm_pooling_and_duplicate_attempt_indices() -> None:
    first = make_record(make_key(1), "out_metric_1")
    second = make_record(make_key(2), "out_metric_2")
    other_arm = make_record(make_key(1, arm_id="single_frame"), "out_metric_other_arm")
    report = outcome_pass_report([first, second], ks=(1,))

    assert len(report.per_case) == 1
    unified = report.per_case[0]
    assert unified.arm_id == "unified"
    assert unified.n == 2
    assert unified.c == 2
    assert report.macro["pass@1"] == 1.0

    with pytest.raises(ValueError, match="exactly one arm and comparison group"):
        outcome_pass_report([first, second, other_arm], ks=(1,))
    with pytest.raises(ValueError, match="duplicate attempt_index"):
        outcome_pass_report([first, first.model_copy(update={"outcome_id": "out_duplicate"})], ks=(1,))
