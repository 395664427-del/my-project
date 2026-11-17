"""Exact offline fixtures for 043 v2 multi-segment metrics (not model results)."""

from __future__ import annotations

import pytest

from panoptes.eval.investigation.segment_matching import (
    OUT_OF_TAXONOMY_LABEL,
    compute_segment_metrics,
    evaluate_segmentation,
    match_segments,
    temporal_iou,
    unsupported_claim_rates,
)


def segment(segment_id: str, start: float, end: float, label: str = "pour", **fields):
    return {"segment_id": segment_id, "start_s": start, "end_s": end, "label": label, **fields}


def test_temporal_iou_and_required_threshold_are_exact() -> None:
    gold = segment("g", 0, 10)
    assert temporal_iou(gold, segment("p", 0, 5)) == pytest.approx(0.5)
    at_threshold = match_segments([gold], [segment("p", 0, 5)])
    assert at_threshold.matches[0].iou == pytest.approx(0.5)
    assert at_threshold.required_match_recall == 1.0
    assert at_threshold.all_required_matched is True
    assert at_threshold.required_match_pass is True
    assert at_threshold.matches[0].end_error_s == 5.0

    below = match_segments([gold], [segment("p", 0, 4.999)])
    assert below.matches == ()
    assert below.unmatched_gold_ids == ("g",)
    assert below.unmatched_prediction_ids == ("p",)
    assert below.required_match_recall == 0.0
    assert below.required_match_pass is False


def test_matching_maximises_total_iou_not_greedy_highest_pair() -> None:
    # Eligible matrix:
    #       p1[10,100]  p2[0,80]
    # g1[0,100]    .9         .8
    # g2[32.5,100] .75        .475 (below tau)
    # Greedy takes g1-p1=.9 and then has no second match.  Exact maximum total
    # IoU takes g1-p2 + g2-p1 = .8 + .75 = 1.55.
    gold = [segment("g1", 0, 100), segment("g2", 32.5, 100)]
    predicted = [segment("p1", 10, 100), segment("p2", 0, 80)]
    result = match_segments(gold, predicted)

    assert {(pair.gold_id, pair.predicted_id) for pair in result.matches} == {("g1", "p2"), ("g2", "p1")}
    assert sum(pair.iou for pair in result.matches) == pytest.approx(1.55)
    assert result.unmatched_gold_ids == ()
    assert result.unmatched_prediction_ids == ()


def test_macro_f1_iou_boundary_and_extra_unsupported_segments_exact() -> None:
    gold = [
        segment("g1", 0, 10, "pour"),
        segment("g2", 20, 30, "pour"),
        segment("g3", 0, 4, "rest"),
    ]
    predicted = [
        segment("p1", 0, 6, "pour"),  # one .6 match, start=0/end=4 errors
        segment("p2", 40, 50, "pour", outcome_observed=True, outcome_status="succeeded"),
        segment("p3", 0, 4, "outside_taxonomy", actor_entity_ids=["entity_a"]),
    ]
    claims = [
        {"claim_id": "negative_supported", "facet": "negative", "body_eligible": True, "supported": True},
        {"claim_id": "negative_outside", "facet": "negative", "body_eligible": False, "supported": False},
    ]
    report = compute_segment_metrics(gold, predicted, label_universe=["pour", "rest"], claims=claims)

    assert report["per_label"]["pour"] == {
        "tp": 1,
        "fp": 1,
        "fn": 1,
        "support": 2,
        "predicted": 2,
        "precision": 0.5,
        "recall": 0.5,
        "f1": 0.5,
        "gold": 2,
        "source_group_support": 1,
    }
    assert report["per_label"]["rest"]["f1"] == 0.0
    assert report["per_label"][OUT_OF_TAXONOMY_LABEL]["fp"] == 1
    assert report["per_label"][OUT_OF_TAXONOMY_LABEL]["source_group_support"] == 1
    assert report["label_macro_f1"] == pytest.approx((0.5 + 0.0 + 0.0) / 3)
    assert report["micro_f1"] == pytest.approx(1 / 3)
    assert report["match_recall"] == pytest.approx(1 / 3)
    assert report["match_precision"] == pytest.approx(1 / 3)
    assert report["matched_only_iou"] == pytest.approx(0.6)
    assert report["coverage_adjusted_iou"] == pytest.approx(0.2)
    assert report["required_match_recall"] == pytest.approx(1 / 3)
    assert report["required_match_pass"] is False
    assert report["unsupported_extra_segments"] == 2
    assert report["out_of_taxonomy_predictions"] == 1

    assert report["boundary"]["start"] == {"count": 1, "mae": 0.0, "p95": 0.0}
    assert report["boundary"]["end"] == {"count": 1, "mae": 4.0, "p95": 4.0}
    assert report["boundary"]["pooled"]["mae"] == pytest.approx(2.0)
    assert report["boundary"]["pooled"]["p95"] == pytest.approx(3.8)  # NumPy linear: 0 + .95*(4-0)
    assert report["boundary"]["percentile_method"] == "numpy.linear"

    # Both extra predictions survive matching, FP/coverage accounting and claims.
    assert {row["segment_id"] for row in report["unmatched_predicted"]} == {"p2", "p3"}
    assert report["unsupported_claims"]["action"]["body_eligible"] == 2
    assert report["unsupported_claims"]["action"]["unsupported"] == 2
    assert report["unsupported_claims"]["action"]["rate"] == 1.0
    assert report["unsupported_claims"]["outcome"]["rate"] == 1.0
    assert report["unsupported_claims"]["actor"]["rate"] == 1.0
    assert report["unsupported_claims"]["negative"]["rate"] == 0.0
    assert report["unsupported_claims"]["negative"]["outside_body"] == 1


def test_activity_outcome_unknown_is_not_a_negative_class() -> None:
    gold = [
        segment("g1", 0, 1, activity_observed=None, outcome_observed=None, outcome_status="not_assessed"),
        segment(
            "g2",
            2,
            3,
            activity_observed=False,
            activity_status="ongoing",
            outcome_observed=False,
            outcome_status="failed",
        ),
        segment(
            "g3",
            4,
            5,
            activity_observed=True,
            activity_status="completed",
            outcome_observed=True,
            outcome_status="succeeded",
        ),
        segment(
            "g4",
            6,
            7,
            activity_observed=None,
            activity_status="undeterminable",
            outcome_observed=None,
            outcome_status="not_assessed",
        ),
    ]
    predicted = [
        segment("p1", 0, 1, activity_observed=True, outcome_observed=True, outcome_status="succeeded"),
        segment(
            "p2",
            2,
            3,
            activity_observed=True,
            activity_status="completed",
            outcome_observed=True,
            outcome_status="succeeded",
        ),
        segment(
            "p3",
            4,
            5,
            activity_observed=None,
            activity_status="undeterminable",
            outcome_observed=None,
            outcome_status="undeterminable",
        ),
        segment(
            "p4",
            6,
            7,
            activity_observed=True,
            activity_status="ongoing",
            outcome_observed=True,
            outcome_status="succeeded",
        ),
    ]
    facets = compute_segment_metrics(gold, predicted)["activity_outcome_facets"]

    # g1/g4 unknown gold creates no FP.  g2 creates an observed FP; g3's
    # unknown prediction is an FN for known observed=True.
    for name in ("activity_observed", "outcome_observed"):
        assert facets[name]["tp"] == 0
        assert facets[name]["fp"] == 1
        assert facets[name]["fn"] == 1
        assert facets[name]["precision"] == 0.0
        assert facets[name]["recall"] == 0.0
    assert facets["activity_status"]["ongoing"]["fn"] == 1
    assert facets["activity_status"]["completed"]["fp"] == 1
    assert facets["activity_status"]["completed"]["fn"] == 1
    assert facets["completion"]["fn"] == 1
    assert facets["outcome_status"]["succeeded"]["fp"] == 1
    assert facets["outcome_status"]["succeeded"]["fn"] == 1
    assert facets["outcome_status"]["failed"]["fn"] == 1


def test_empty_and_zero_denominator_metrics_are_null_not_zero() -> None:
    report = compute_segment_metrics([], [])
    assert report["label_macro_f1"] is None
    assert report["matched_only_iou"] is None
    assert report["coverage_adjusted_iou"] is None
    assert report["match_precision"] is None
    assert report["match_recall"] is None
    assert report["required_match_recall"] is None
    assert report["boundary"]["pooled"] == {"count": 0, "mae": None, "p95": None}
    assert report["activity_outcome_facets"]["activity_observed"]["precision"] is None
    assert report["unsupported_claims"]["action"]["rate"] is None

    prediction_only = compute_segment_metrics([], [segment("extra", 0, 1)])
    assert prediction_only["matched_only_iou"] is None
    assert prediction_only["coverage_adjusted_iou"] == 0.0  # a defined, measured zero
    assert prediction_only["match_recall"] is None
    assert prediction_only["match_precision"] == 0.0
    assert prediction_only["unsupported_extra_segments"] == 1


def test_claim_rates_preserve_undecidable_and_outside_body_separately() -> None:
    rates = unsupported_claim_rates(
        [
            {"facet": "action", "support": "unsupported", "body_eligible": True},
            {"facet": "action", "support": "undecidable", "body_eligible": True},
            {"facet": "action", "support": "supported", "body_eligible": True},
            {"facet": "action", "support": "unsupported", "body_eligible": False},
        ]
    )["action"]
    assert rates["body_eligible"] == 3
    assert rates["unsupported"] == 1
    assert rates["undecidable"] == 1
    assert rates["outside_body"] == 1
    assert rates["rate"] == pytest.approx(1 / 3)
    assert unsupported_claim_rates([])["outcome"]["rate"] is None


def test_duplicate_ids_and_mismatched_gold_taxonomy_fail_closed() -> None:
    with pytest.raises(ValueError, match="unique"):
        match_segments([segment("g", 0, 1), segment("g", 2, 3)], [])
    with pytest.raises(ValueError, match="outside frozen taxonomy"):
        match_segments([segment("g", 0, 1, "unknown_gold")], [], label_universe=["pour"])


def test_evaluate_records_matches_per_source_and_reports_cluster_support() -> None:
    records = [
        {
            "case_id": "case_a",
            "source_group_id": "group_a",
            "source_id": "video_a",
            "attempt_index": 1,
            "arm_id": "unified",
            "gold": [segment("same_id", 0, 2)],
            "predicted": [segment("pred_a", 0, 2)],
        },
        {
            "case_id": "case_b",
            "source_group_id": "group_b",
            "source_id": "video_b",
            "attempt_index": 1,
            "arm_id": "unified",
            "gold": [segment("same_id", 10, 12)],
            "predicted": [segment("pred_b", 10, 12)],
        },
    ]
    report = evaluate_segmentation(records, label_universe=["pour"])
    assert report["matched_segments"] == 2
    assert report["sample_size"]["source_groups"] == 2
    assert report["sample_size"]["attempts"] == 2
    assert report["sample_size"]["attempts_are_independent_samples"] is False
    assert set(report["source_group_support"]) == {"group_a", "group_b"}
