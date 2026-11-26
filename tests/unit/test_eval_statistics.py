"""Deterministic cluster-bootstrap/selective-risk fixtures; no GT or model calls."""

from __future__ import annotations

import pytest

from panoptes.eval.investigation.statistics import (
    paired_cluster_bootstrap,
    sc008_bootstrap,
    segmentation_cluster_bootstrap,
    selective_risk_coverage,
)
from unit.test_eval_session_outcomes import make_key, make_record

ARMS = ("unified", "single_frame", "uniform_frames")
TYPES = ("temporal_state", "object_relation", "repeat_attribution")


def attempt(
    cluster: str,
    task_type: str,
    arm: str,
    attempt_index: int,
    success: bool,
    *,
    score: float | None = None,
    source_group_id: str | None = None,
) -> dict:
    case_id = f"case_{cluster}_{task_type}"
    return {
        "attempt_id": f"attempt_{case_id}_{arm}_{attempt_index}",
        "case_id": case_id,
        "source_group_id": source_group_id or f"group_{cluster}",
        "task_type": task_type,
        "arm_id": arm,
        "attempt_index": attempt_index,
        "comparison_group_id": "comparison_v2",
        "strict_success": success,
        "selection_score": score,
    }


def fixture_outcomes() -> list[dict]:
    rows = []
    for cluster in ("a", "b"):
        for task_type in TYPES:
            for arm in ARMS:
                for attempt_index in (1, 2):
                    if arm == "unified":
                        success = attempt_index == 1
                    elif arm == "single_frame":
                        success = cluster == "b"
                    else:
                        success = cluster == "a"
                    rows.append(
                        attempt(
                            cluster,
                            task_type,
                            arm,
                            attempt_index,
                            success,
                            score=0.9 if attempt_index == 1 else 0.8,
                        )
                    )
    return rows


def fixture_segments(outcomes: list[dict]) -> list[dict]:
    records = []
    for row in outcomes:
        exact = row["strict_success"]
        if row["arm_id"] == "unified":
            predicted = [
                {
                    "segment_id": "pred",
                    "start_s": 0,
                    "end_s": 10 if row["attempt_index"] == 1 else 5,
                    "label": "pour",
                }
            ]
        else:
            predicted = [{"segment_id": "pred", "start_s": 0, "end_s": 10, "label": "pour"}] if exact else []
        records.append(
            {
                "case_id": row["case_id"],
                "source_group_id": row["source_group_id"],
                "source_id": f"video_{row['source_group_id']}",
                "attempt_index": row["attempt_index"],
                "arm_id": row["arm_id"],
                "comparison_group_id": row["comparison_group_id"],
                "gold": [{"segment_id": "gold", "start_s": 0, "end_s": 10, "label": "pour"}],
                "predicted": predicted,
            }
        )
    return records


def test_selective_risk_exact_points_auc_and_missing_score_priority() -> None:
    attempts = [
        {"attempt_id": "s1", "strict_success": True, "selection_score": 0.95},
        {"attempt_id": "s2", "strict_success": False, "selection_score": 0.90},
        {"attempt_id": "s3", "strict_success": True, "selection_score": 0.80},
        {"attempt_id": "s4", "strict_success": False, "selection_score": 0.70},
        {"attempt_id": "s5", "strict_success": True, "selection_score": None},
    ]
    report = selective_risk_coverage(attempts)

    assert report["risk@50%"] == pytest.approx(1 / 3)  # ceil(.5*5)=3: s1,s2,s3
    assert report["risk@80%"] == pytest.approx(2 / 4)  # s4 precedes missing-score s5
    assert report["risk@100%"] == pytest.approx(2 / 5)  # failures never disappear at full coverage
    assert report["missing_selection_scores"] == 1
    assert [point["risk"] for point in report["coverage_curve"]] == pytest.approx([0, 0.5, 1 / 3, 0.5, 0.4])
    # Trapezoids from (0,0), width .2: 0 + .05 + 1/12 + 1/12 + .09 = 23/75.
    assert report["AURC"] == pytest.approx(23 / 75)
    assert report["selected_counts"] == {"100%": 5, "80%": 4, "50%": 3}


def test_selective_risk_empty_is_null_and_tuple_input_is_supported() -> None:
    empty = selective_risk_coverage([])
    assert empty["risk@100%"] is None
    assert empty["risk@80%"] is None
    assert empty["risk@50%"] is None
    assert empty["AURC"] is None
    assert empty["coverage_curve"] == []
    tuples = selective_risk_coverage([(True, 0.9), (False, 0.8)])
    assert tuples["risk@100%"] == 0.5
    assert tuples["risk@50%"] == 0.0


def test_selective_risk_equal_scores_use_stable_attempt_identity() -> None:
    rows = [
        {"attempt_id": "b", "strict_success": True, "selection_score": 0.5},
        {"attempt_id": "a", "strict_success": False, "selection_score": 0.5},
    ]
    first = selective_risk_coverage(rows)
    second = selective_risk_coverage(list(reversed(rows)))
    assert first["risk@50%"] == 1.0  # attempt a sorts before b
    assert second["risk@50%"] == first["risk@50%"]
    assert second["AURC"] == first["AURC"]


def test_cluster_bootstrap_reselects_baseline_and_recomputes_all_segment_metrics() -> None:
    outcomes = fixture_outcomes()
    segments = fixture_segments(outcomes)
    report = paired_cluster_bootstrap(
        outcomes,
        segmentation_records=segments,
        baseline_arm_ids=("single_frame", "uniform_frames"),
        seed=7,
        replicates=80,
        label_universe=["pour"],
    )
    repeated = paired_cluster_bootstrap(
        outcomes,
        segmentation_records=segments,
        baseline_arm_ids=("single_frame", "uniform_frames"),
        seed=7,
        replicates=80,
        label_universe=["pour"],
    )
    assert report == repeated  # same PCG64 seed and stable ordering

    assert report["valid_replicates"] == 80
    assert report["invalid_replicates"] == 0
    assert report["sample_size"] == {
        "independent_unit": "source_group_id",
        "source_groups": 2,
        "cases": 6,
        "attempts_per_arm": 12,
        "per_type_cases": {task_type: 2 for task_type in TYPES},
        "attempts_are_independent_samples": False,
        "resampling_rule": "whole source_group_id clusters with every case, attempt and arm",
    }
    point = report["point"]
    assert point["unified"]["macro"] == pytest.approx(0.5)
    assert point["baselines"]["single_frame"]["macro"] == pytest.approx(0.5)
    assert point["baselines"]["uniform_frames"]["macro"] == pytest.approx(0.5)
    assert point["strongest_baseline_arm_id"] == "single_frame"  # preregistered tie order
    assert point["delta"] == pytest.approx(0.0)

    # AA selects uniform=1; BB selects single=1; mixed draws tie at .5.  A fixed
    # original-single comparison would produce +.5 for AA, which must not occur.
    deltas = {row["delta"] for row in report["replicates"]}
    assert deltas == {-0.5, 0.0}
    assert report["delta_confidence_interval"]["low"] == pytest.approx(-0.5)
    assert report["delta_confidence_interval"]["high"] == pytest.approx(0.0)
    assert report["baseline_selection_counts"]["single_frame"] > 0
    assert report["baseline_selection_counts"]["uniform_frames"] > 0
    assert sum(report["baseline_selection_frequencies"].values()) == pytest.approx(1.0)

    segmentation = report["segmentation"]
    assert segmentation["matching_recomputed_per_replicate"] is True
    assert segmentation["matching_recomputations"] == 80 * len(ARMS)
    unified = segmentation["point"]["unified"]
    assert unified["label_macro_f1"] == 1.0
    assert unified["matched_only_iou"] == pytest.approx(0.75)  # six 1.0 + six .5 IoU matches
    assert unified["boundary"]["end"]["mae"] == pytest.approx(2.5)
    assert unified["boundary"]["end"]["p95"] == pytest.approx(5.0)  # six 0 + six 5, NumPy linear
    assert segmentation["point"]["single_frame"]["label_macro_f1"] == pytest.approx(2 / 3)  # TP=6, FN=6
    for arm in ARMS:
        intervals = segmentation["confidence_intervals"][arm]
        assert "label_macro_f1" in intervals
        assert "coverage_adjusted_iou" in intervals
        assert "boundary_pooled_p95" in intervals
    assert report["selective_risk"]["point"]["unified"]["risk@100%"] == 0.5
    assert report["selective_risk"]["confidence_intervals"]["unified"]["AURC"]["valid_replicates"] == 80
    assert report["quality_conclusion"] is None


def test_paired_bootstrap_rejects_missing_attempt_duplicate_and_cross_arm_cluster_move() -> None:
    outcomes = fixture_outcomes()
    with pytest.raises(ValueError, match="not paired"):
        paired_cluster_bootstrap(
            outcomes[:-1],
            baseline_arm_ids=("single_frame", "uniform_frames"),
            replicates=2,
        )
    with pytest.raises(ValueError, match="duplicate paired attempt key"):
        paired_cluster_bootstrap(
            [*outcomes, outcomes[0]],
            baseline_arm_ids=("single_frame", "uniform_frames"),
            replicates=2,
        )

    moved = [dict(row) for row in outcomes]
    target = next(
        row
        for row in moved
        if row["case_id"] == "case_a_temporal_state" and row["arm_id"] == "uniform_frames"
    )
    target["source_group_id"] = "group_other"
    with pytest.raises(ValueError, match="inconsistent source_group_id/task_type"):
        paired_cluster_bootstrap(
            moved,
            baseline_arm_ids=("single_frame", "uniform_frames"),
            replicates=2,
        )


def test_case_metadata_supplies_source_cluster_and_type() -> None:
    outcomes = []
    cases = []
    for row in fixture_outcomes():
        row = dict(row)
        cases.append(
            {
                "case_id": row["case_id"],
                "source": {"source_group_id": row.pop("source_group_id")},
                "task_type": row.pop("task_type"),
            }
        )
        outcomes.append(row)
    unique_cases = list({case["case_id"]: case for case in cases}.values())
    report = paired_cluster_bootstrap(
        outcomes,
        unique_cases,
        baseline_arm_ids=("single_frame", "uniform_frames"),
        replicates=2,
    )
    assert report["sample_size"]["source_groups"] == 2
    assert report["sample_size"]["cases"] == 6


def test_missing_task_type_in_a_replicate_is_counted_invalid_not_cherry_picked() -> None:
    outcomes = fixture_outcomes()
    # Put each task type in its own cluster, so some draws omit a required type.
    for row in outcomes:
        row["source_group_id"] = f"group_{row['task_type']}"
    report = paired_cluster_bootstrap(
        outcomes,
        baseline_arm_ids=("single_frame", "uniform_frames"),
        seed=3,
        replicates=20,
    )
    assert report["invalid_replicates"] > 0
    assert report["valid_replicates"] + report["invalid_replicates"] == 20
    assert len(report["invalid_replicate_indices"]) == report["invalid_replicates"]
    assert report["valid_replicates"] == len(report["replicates"])


def test_standalone_segment_bootstrap_is_deterministic_and_counts_clusters_not_attempts() -> None:
    records = [
        {
            "case_id": "case_a",
            "source_group_id": "group_a",
            "attempt_index": index,
            "arm_id": "unified",
            "comparison_group_id": "comparison",
            "gold": [{"segment_id": "g", "start_s": 0, "end_s": 4, "label": "pour"}],
            "predicted": [{"segment_id": "p", "start_s": 0, "end_s": 4, "label": "pour"}],
        }
        for index in (1, 2)
    ] + [
        {
            "case_id": "case_b",
            "source_group_id": "group_b",
            "attempt_index": index,
            "arm_id": "unified",
            "comparison_group_id": "comparison",
            "gold": [{"segment_id": "g", "start_s": 0, "end_s": 4, "label": "pour"}],
            "predicted": [{"segment_id": "p", "start_s": 0, "end_s": 2, "label": "pour"}],
        }
        for index in (1, 2)
    ]
    first = segmentation_cluster_bootstrap(records, seed=11, replicates=16, label_universe=["pour"])
    second = segmentation_cluster_bootstrap(records, seed=11, replicates=16, label_universe=["pour"])
    assert first == second
    assert first["sample_size"]["source_groups"] == 2
    assert first["sample_size"]["attempts"] == 4
    assert first["sample_size"]["attempts_are_independent_samples"] is False
    assert first["matching_recomputations"] == 17
    assert first["point"]["matched_only_iou"] == pytest.approx(0.75)
    assert first["point"]["boundary"]["end"]["p95"] == pytest.approx(2.0)  # errors [0,0,2,2]


def test_typed_evaluation_outcomes_and_serialized_mappings_share_the_same_api() -> None:
    records = []
    for arm in ("unified", "single_frame"):
        for index in (1, 2):
            key = make_key(index, arm_id=arm)
            records.append(make_record(key, f"out_typed_{arm}_{index}"))
    cases = [{"case_id": "case_fresh_1", "source_group_id": "group_typed", "task_type": "temporal_state"}]
    kwargs = {
        "cases": cases,
        "baseline_arm_ids": ("single_frame",),
        "task_types": ("temporal_state",),
        "replicates": 3,
    }
    typed = paired_cluster_bootstrap(records, **kwargs)
    serialized = paired_cluster_bootstrap([record.model_dump(mode="python") for record in records], **kwargs)
    assert typed == serialized
    assert typed["point"]["delta"] == 0.0
    assert typed["sample_size"]["attempts_per_arm"] == 2
    assert typed["sample_size"]["source_groups"] == 1


def test_certification_wrapper_rejects_non_fresh_or_mixed_profile_inputs() -> None:
    with pytest.raises(ValueError, match="six fresh baselines"):
        sc008_bootstrap(
            fixture_outcomes(),
            baseline_arm_ids=("single_frame", "uniform_frames"),
            replicates=1,
        )
    with pytest.raises(ValueError, match="certification_only"):
        sc008_bootstrap(fixture_outcomes(), replicates=1)
