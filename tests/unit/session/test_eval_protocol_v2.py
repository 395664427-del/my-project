"""043 v2 评测协议的永久离线冻结门；不代表 B0、GT 或模型成绩已运行。"""

from __future__ import annotations

import copy
import hashlib
import json
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
CURRENT = REPO / "specs/043-unified-investigation-session/eval/thresholds-v2.json"
PREVIOUS = REPO / "specs/043-unified-investigation-session/eval/thresholds-v1.json"
EXPECTED_V2_HASH = "791ad1447c0f7e08cd995600699853f98d34c0826a771d003f18db6a5c89092c"
EXPECTED_V1_HASH = "d88491397d5cc5f5e5081c2286e2c091388951bd9aec790dc58adf93365c3da3"
EXPECTED_BUDGET_HASH = "6cbf7736eb22665fbdd3371c8afa76fda6100283895bf3445b223b24f337fb94"
EXPECTED_BASELINES = [
    "single_frame",
    "uniform_frames",
    "fixed_window_pipeline",
    "dense_full_clip",
    "no_memory",
    "no_index",
    "no_verifier",
]


def _load(path=CURRENT) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _canonical(payload: dict) -> str:
    return hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def _gate(document: dict, gate_id: str) -> dict:
    return next(gate for gate in document["thresholds"] if gate["id"] == gate_id)


def test_v2_freeze_is_verifiable_and_v1_remains_historical() -> None:
    current = _load()
    previous = _load(PREVIOUS)
    assert current["schema_version"] == "043-eval-thresholds@2"
    assert current["threshold_set_id"] == "thresholds-v2"
    assert current["status"] == "frozen_protocol_not_run"
    assert current["result_status"]["predictions_created"] is False
    assert current["result_status"]["independent_gt"] == "not_frozen"

    current_payload = copy.deepcopy(current)
    assert current_payload["freeze"].pop("content_sha256") == EXPECTED_V2_HASH
    assert _canonical(current_payload) == EXPECTED_V2_HASH

    previous_payload = copy.deepcopy(previous)
    assert previous_payload["freeze"].pop("content_sha256") == EXPECTED_V1_HASH
    assert _canonical(previous_payload) == EXPECTED_V1_HASH
    assert current["freeze"]["previous_threshold_set"]["content_sha256"] == EXPECTED_V1_HASH
    assert current["frozen_protocol"]["cases"]["version_mixing_allowed"] is False

    tampered = copy.deepcopy(current)
    tampered["frozen_protocol"]["execution"]["repeats_per_case_per_arm"] = 4
    tampered["freeze"].pop("content_sha256")
    assert _canonical(tampered) != EXPECTED_V2_HASH


def test_v2_budget_hash_is_unchanged_and_verifiable() -> None:
    budget = copy.deepcopy(_load()["frozen_protocol"]["statistics"]["budget_policy"])
    assert budget.pop("strategy_sha256") == EXPECTED_BUDGET_HASH
    assert _canonical(budget) == EXPECTED_BUDGET_HASH


def test_v2_registered_and_protocol_eligible_arms_are_distinct() -> None:
    document = _load()
    execution = document["frozen_protocol"]["execution"]
    assert [arm["arm_id"] for arm in document["baselines"]] == EXPECTED_BASELINES
    assert execution["simple_baseline_arms"] == 7
    assert execution["total_comparison_arms"] == 8
    assert execution["fresh_simple_baseline_arms"] == 6
    assert execution["fresh_total_arms"] == 7
    assert execution["repeats_per_case_per_arm"] == 5

    eligible = document["frozen_protocol"]["execution_protocol"]["eligible_arm_ids_by_protocol"]
    assert eligible["fresh_independent"] == [
        "unified",
        "single_frame",
        "uniform_frames",
        "fixed_window_pipeline",
        "dense_full_clip",
        "no_index",
        "no_verifier",
    ]
    assert eligible["longitudinal_memory"] == ["unified", "no_memory"]
    assert "no_memory" not in eligible["fresh_independent"]
    assert "provider_real" not in eligible["fresh_independent"]
    assert document["metric_definitions"]["sc008_uplift"]["eligible_simple_baseline_arm_ids"] == [
        "single_frame",
        "uniform_frames",
        "fixed_window_pipeline",
        "dense_full_clip",
        "no_index",
        "no_verifier",
    ]

    dense = next(arm for arm in document["baselines"] if arm["arm_id"] == "dense_full_clip")
    assert dense["fresh_eligible"] is True
    assert "zero-model L0 full-duration coverage" in dense["required_behavior"]
    assert "source-frame/PTS" in dense["required_behavior"]
    no_memory = next(arm for arm in document["baselines"] if arm["arm_id"] == "no_memory")
    assert no_memory["fresh_eligible"] is False
    assert no_memory["eligible_protocol"] == "longitudinal_memory_only"


def test_v2_b0_quotas_and_source_group_are_frozen() -> None:
    document = _load()
    b0 = document["frozen_protocol"]["b0"]
    assert b0["v1_cases"] == 24
    assert b0["v2_cases"] == 32
    assert b0["added_case_ids"] == [f"B0-M{number}" for number in range(25, 33)]
    gate = _gate(document, "B0-MUTATION-MINIMUM")
    assert gate["value"] == 32
    assert gate["registered_in_checklist"] == 32

    cases = document["frozen_protocol"]["cases"]
    assert cases["dataset_version"] == "043-independent-gt@2"
    assert cases["annotation_protocol"] == "043-annotation-protocol@2"
    assert cases["comparison_protocol"] == "043-evaluation-protocol@2"
    assert cases["multi_segment_temporal_state"] == {
        "minimum_total": 8,
        "minimum_dev": 4,
        "minimum_test": 4,
        "definition": "at least two transitions and three temporal segments",
        "additional_dev_multi_segment_double_annotations": 4,
    }
    adversarial = cases["action_outcome_adversarial"]
    assert adversarial["minimum_total"] == 10
    assert adversarial["minimum_dev"] == 5
    assert adversarial["minimum_test"] == 5
    assert adversarial["minimum_each_tag_per_split"] == 1
    assert len(adversarial["tags"]) == 5
    annotation = document["frozen_protocol"]["annotation"]
    assert annotation["double_annotation_unique_cases"] == 54
    assert annotation["base_double_annotation_unique_cases"] == 50
    assert annotation["additional_dev_multi_segment_cases"] == 4

    statistics = document["frozen_protocol"]["statistics"]
    assert statistics["cluster_key"] == "source_group_id"
    assert statistics["seed"] == 20261116
    assert statistics["random_generator"] == "numpy.random.Generator(numpy.random.PCG64)"
    assert statistics["bootstrap_replicates"] == 10000
    assert statistics["interval_algorithm"] == "percentile"
    assert "Recompute one-to-one segment matching" in statistics["metric_recomputation_per_replicate"]


def test_v2_metric_definitions_prevent_easy_segment_and_baseline_gaming() -> None:
    metrics = _load()["metric_definitions"]
    temporal = metrics["temporal_strict_success"]
    assert temporal["primary_match_iou"] == 0.5
    assert temporal["diagnostic_match_iou"] == [0.1, 0.3, 0.5, 0.7]
    assert temporal["partial_match_is_strict_success"] is False
    assert temporal["unknown_outcome_may_be_forced_achieved_or_failed"] is False
    assert metrics["segment_iou"]["must_report_together"] is True
    assert metrics["boundary_errors"]["must_report_with_match_recall_and_f1"] is True
    assert metrics["selective_risk"]["missing_selection_score"] == "lowest selection priority"
    assert metrics["dense_input_accounting"]["standard_call_max_frames"] == 45
    assert metrics["dense_input_accounting"]["narrative_call_max_frames"] == 90
    assert "provider_real" in metrics["sc008_uplift"]["excluded_from_controlled_max"]
    assert "no_memory" in metrics["sc008_uplift"]["excluded_from_controlled_max"]
    assert "reselects max within that replicate" in metrics["sc008_uplift"]["baseline_selection_algorithm"]


def test_v2_cost_upper_bounds_include_separate_fresh_amounts() -> None:
    scenarios = _load()["cost_estimation"]["attempt_scenarios"]
    by_name = {scenario["name"]: scenario for scenario in scenarios}
    expected = {
        "early_dev_registered_mixed_protocol_upper_bound": (288, 252),
        "test_general_30_v2_registered_upper_bound": (1200, 1050),
        "full_held_out_test_40_v2_registered_upper_bound": (1600, 1400),
        "all_80_v2_registered_upper_bound": (3200, 2800),
        "general_60_v2_registered_upper_bound": (2400, 2100),
        "test_adversarial_10_v2_registered_upper_bound": (400, 350),
    }
    for name, (attempts, fresh_attempts) in expected.items():
        scenario = by_name[name]
        assert scenario["attempts"] == attempts
        assert scenario["fresh_attempts"] == fresh_attempts
        assert scenario["attempts"] == scenario["N"] * scenario["A"] * scenario["R"]
    assert by_name["all_80_unified_arm_only_n5"]["attempts"] == 400


def test_every_success_criterion_through_sc027_has_a_machine_gate() -> None:
    gates = _load()["thresholds"]
    assert len({gate["id"] for gate in gates}) == len(gates)
    covered = {
        ref
        for gate in gates
        for ref in gate["spec_refs"]
        if re.fullmatch(r"SC-\d{3}", ref)
    }
    assert covered == {f"SC-{number:03d}" for number in range(1, 28)}
    assert _gate(_load(), "BASELINES-SEVEN-REGISTERED")["value"] == 7
    assert _gate(_load(), "SC026-MULTI-SEGMENT-GT-AND-METRICS")["value"]["double_annotation_unique_cases"] == 54
