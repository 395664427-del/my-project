"""043 T004 的永久离线冻结门：协议已登记，不代表任何模型成绩已产生。"""

from __future__ import annotations

import copy
import hashlib
import json
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
THRESHOLDS = REPO / "specs/043-unified-investigation-session/eval/thresholds-v1.json"

EXPECTED_BASELINES = [
    "single_frame",
    "uniform_frames",
    "fixed_window_pipeline",
    "no_memory",
    "no_index",
    "no_verifier",
]
EXPECTED_PROTOCOLS = [
    "fresh_independent",
    "longitudinal_memory",
    "non_independent_regression",
]


def _load() -> dict:
    return json.loads(THRESHOLDS.read_text(encoding="utf-8"))


def _canonical_sha256(payload: dict) -> str:
    raw = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _gate(document: dict, gate_id: str) -> dict:
    return next(gate for gate in document["thresholds"] if gate["id"] == gate_id)


def test_freeze_and_budget_use_verifiable_canonical_hashes() -> None:
    document = _load()
    freeze = document["freeze"]
    assert document["status"] == "frozen_protocol_not_run"
    assert freeze["heldout_results_seen"] is False
    assert freeze["canonicalization"] == (
        "UTF-8 JSON, sorted keys, compact separators, excluding freeze.content_sha256"
    )
    assert document["result_status"] == {
        "predictions_created": False,
        "b0": "not_run",
        "independent_gt": "not_frozen",
        "real_model": "not_run",
        "quality_conclusion": None,
    }

    threshold_payload = copy.deepcopy(document)
    frozen_hash = threshold_payload["freeze"].pop("content_sha256")
    assert _canonical_sha256(threshold_payload) == frozen_hash

    budget_payload = copy.deepcopy(
        document["frozen_protocol"]["statistics"]["budget_policy"]
    )
    budget_hash = budget_payload.pop("strategy_sha256")
    assert _canonical_sha256(budget_payload) == budget_hash

    tampered = copy.deepcopy(document)
    tampered["frozen_protocol"]["execution"]["repeats_per_case_per_arm"] = 4
    tampered["freeze"].pop("content_sha256")
    assert _canonical_sha256(tampered) != frozen_hash


def test_b0_n5_six_baselines_and_three_protocols_are_frozen() -> None:
    document = _load()
    protocol = document["frozen_protocol"]

    b0 = _gate(document, "B0-MUTATION-MINIMUM")
    assert b0["scope"] == "b0-mutations-v1"
    assert b0["value"] == 24
    assert b0["registered_in_checklist"] == 24
    assert b0["required_recognition_rate"] == 1.0
    assert "current_24_of_24_required" in b0["ratchet"]

    execution = protocol["execution"]
    assert execution["repeats_per_case_per_arm"] == 5
    assert execution["unified_arms"] == 1
    assert execution["simple_baseline_arms"] == 6
    assert execution["total_comparison_arms"] == 7
    assert execution["primary_metrics"] == ["pass@1", "pass@3", "pass^3"]
    assert execution["diagnostic_metrics"] == ["pass^5"]
    assert execution["aggregation"] == "compute_per_case_then_macro_average"
    assert execution["pass_at_k_may_be_sole_release_gate"] is False

    assert [arm["arm_id"] for arm in document["baselines"]] == EXPECTED_BASELINES
    assert protocol["execution_protocol"]["modes"] == EXPECTED_PROTOCOLS
    fresh = protocol["execution_protocol"]["fresh_independent"]
    assert fresh["preexisting_case_artifact_policy"] == "forbid_all"
    assert fresh["answer_like_or_gold_related_history_access_count"] == 0
    longitudinal = protocol["execution_protocol"]["longitudinal_memory"]
    assert longitudinal["history_required_for_memory_arm"] is True
    assert longitudinal["no_memory_cross_turn_history_count"] == 0
    assert longitudinal["no_index_reads_preexisting_or_current_catalog"] is False
    assert longitudinal["fresh_certification_allowed"] is False


def test_cluster_bootstrap_and_budget_policy_are_frozen() -> None:
    statistics = _load()["frozen_protocol"]["statistics"]
    assert statistics["paired_confidence_interval"] == 0.95
    assert statistics["method"] == "paired_cluster_bootstrap"
    assert statistics["cluster_key"] == "source_video_id"
    assert statistics["seed"] == 20261116
    assert statistics["random_generator"] == "numpy.random.Generator(numpy.random.PCG64)"
    assert statistics["bootstrap_replicates"] == 10000
    assert statistics["interval_algorithm"] == "percentile"
    assert statistics["interval_percentiles"] == [2.5, 97.5]
    assert statistics["paired_keys"] == [
        "case_id",
        "attempt_index",
        "arm_id",
        "comparison_group_id",
    ]
    assert statistics["attempts_are_independent_samples"] is False

    budget = statistics["budget_policy"]
    assert budget["policy_id"] == "043-eval-budget@1"
    assert budget["same_model_snapshot_for_all_arms"] is True
    assert budget["same_case_limits_for_all_arms"] is True
    assert budget["arm_specific_expansion_allowed"] is False
    assert budget["limits_hash_required_before_run"] is True
    assert budget["unknown_limit_or_usage"] == "null_unknown_never_zero"


def test_every_success_criterion_has_a_frozen_machine_gate() -> None:
    document = _load()
    gates = document["thresholds"]
    assert len({gate["id"] for gate in gates}) == len(gates)
    assert {gate["class"] for gate in gates} <= {"hard", "provisional"}
    covered = {
        ref
        for gate in gates
        for ref in gate["spec_refs"]
        if re.fullmatch(r"SC-\d{3}", ref)
    }
    assert covered == {f"SC-{number:03d}" for number in range(1, 23)}
