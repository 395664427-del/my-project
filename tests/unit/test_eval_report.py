"""T043 offline report and frozen attempt-estimate tests; no model or real GT."""

from __future__ import annotations

from copy import deepcopy
import json
import sys

import pytest

from panoptes.eval.investigation.outcomes import AttemptKey
from panoptes.eval.investigation.report import (
    build_evaluation_report,
    cost_estimate_scenarios,
    estimate_attempts,
)
from unit.test_eval_session_schema import make_case_payload, make_history_payload, make_outcome_payload


def _case() -> dict:
    case = make_case_payload()
    case.update({
        "case_id": "case_report_test",
        "dataset_version": "043-independent-gt@2",
        "split": "test",
        "schema_version": "1.1.0",
        "comparison_protocol_ref": "043-evaluation-protocol@2",
    })
    case["source"].update({
        "source_group_id": "group_report_test",
        "source_video_id": "video_report_test",
        "measured_timing_evidence_ref": "offline/timing/report-test.json",
    })
    case["required_baseline_arms"].append("dense_full_clip")
    second = deepcopy(case["annotations"][0])
    second.update({
        "annotation_id": "annotation_report_2",
        "annotator_id": "annotator-2",
        "annotation_ref": "offline/annotations/report-2.json",
    })
    case["annotations"].append(second)
    case["adjudication"] = {
        "status": "complete",
        "decision_ref": "offline/adjudication/report.json",
        "adjudicator_id": "adjudicator-1",
        "completed_at": "2026-11-16T01:08:00Z",
        "disagreement_refs": [],
    }
    return case


def _outcome(case_id: str, arm_id: str, index: int, *, unknown_tokens: bool = False) -> dict:
    outcome = make_outcome_payload()
    outcome.update({
        "outcome_id": f"out_{arm_id}_{index}",
        "case_id": case_id,
        "dataset_version": "043-independent-gt@2",
        "run_id": "run_report",
        "attempt_id": f"attempt_{arm_id}_{index}",
        "comparison_group_id": "controlled",
        "heldout_test": False,
        "certification_population": "other",
        "certification_eligible": False,
    })
    outcome["arm"].update({
        "arm_id": arm_id,
        "arm_class": "unified" if arm_id == "unified" else "simple_baseline",
    })
    outcome["trace_ref"]["run_id"] = "run_report"
    outcome["execution_protocol"]["protocol_version"] = "043-execution-protocol@2"
    outcome["stability"].update({
        "repeat_group_id": f"repeat_{case_id}_{arm_id}",
        "attempt_index": index,
        "attempt_count": 5,
    })
    if unknown_tokens:
        outcome["cost"]["usage"]["input_tokens"] = None
        outcome["cost"]["unknown_dimensions"].append("input_tokens")
        outcome["cost"]["attribution_status"] = "partial"
    return outcome


def _segment(case_id: str, arm_id: str, index: int) -> dict:
    return {
        "case_id": case_id,
        "source_group_id": "group_report_test",
        "source_id": "video_report_test",
        "attempt_index": index,
        "arm_id": arm_id,
        "comparison_group_id": "controlled",
        "gold": [{"segment_id": "gold_1", "start_s": 0, "end_s": 2, "label": "pour"}],
        "predicted": [{"segment_id": "pred_1", "start_s": 0, "end_s": 2, "label": "pour"}],
    }


def _fixture(*, missing: bool = False, unknown_tokens: bool = False):
    case = _case()
    arms = ("unified", "single_frame")
    outcomes = [
        _outcome(case["case_id"], arm, index, unknown_tokens=unknown_tokens and arm == "unified" and index == 1)
        for arm in arms for index in range(1, 6)
    ]
    planned = [
        AttemptKey(case_id=case["case_id"], arm_id=arm, attempt_index=index, comparison_group_id="controlled")
        for arm in arms for index in range(1, 6)
    ]
    segments = [_segment(case["case_id"], arm, 1) for arm in arms]
    if missing:
        outcomes.pop()
    return case, outcomes, planned, segments


def _report(**kwargs):
    case, outcomes, planned, segments = _fixture(**kwargs)
    return build_evaluation_report(
        outcomes,
        planned,
        cases=[case],
        segmentation_records=segments,
        baseline_arm_ids=("single_frame",),
        task_types=("object_relation",),
        bootstrap_replicates=8,
        bootstrap_seed=7,
        label_universe=["pour"],
    )


def test_frozen_attempt_scenarios_include_all_required_numbers_and_provider_formula() -> None:
    rows = {row["name"]: row for row in cost_estimate_scenarios()}
    assert (rows["early_dev_12"]["fresh_attempts"], rows["early_dev_12"]["registered_upper_bound_attempts"]) == (252, 288)
    assert (rows["certification_test_general_30"]["fresh_attempts"], rows["certification_test_general_30"]["registered_upper_bound_attempts"]) == (1050, 1200)
    assert (rows["full_held_out_test_40"]["fresh_attempts"], rows["full_held_out_test_40"]["registered_upper_bound_attempts"]) == (1400, 1600)
    assert (rows["all_80"]["fresh_attempts"], rows["all_80"]["registered_upper_bound_attempts"]) == (2800, 3200)
    provider = estimate_attempts(40, 5, provider_arms=2)["real_provider"]
    assert provider["attempts_per_provider"] == 200
    assert provider["attempts"] == 400
    assert provider["formula"] == "N×5×1 per real Provider"
    assert provider["eligible_for_controlled_max"] is False


def test_complete_report_has_nine_classes_pass_segments_support_cost_and_cluster_ci() -> None:
    report = _report()
    assert report["status"] == "COMPLETE", report["incomplete_reasons"]
    assert report["publishable"] is True
    assert report["quality_conclusion"] is None
    assert len(report["classification_counts"]) == 9
    assert report["classification_counts"]["complete_correct"] == 10
    assert report["rates"]["strict_success_rate"] == 1.0
    assert report["pass_metrics"]["macro"]["pass@1"] == 1.0
    assert report["pass_metrics"]["macro"]["pass@3"] == 1.0
    assert report["pass_metrics"]["macro"]["pass^3"] == 1.0
    assert report["pass_metrics"]["macro"]["pass^5"] == 1.0
    assert len(report["per_case"]) == 2
    assert all(len(row["classification_counts"]) == 9 for row in report["per_case"])
    assert report["segmentation_metrics"]["unified"]["label_macro_f1"] == 1.0
    assert report["segmentation_metrics"]["unified"]["matched_only_iou"] == 1.0
    assert report["segmentation_metrics"]["unified"]["coverage_adjusted_iou"] == 1.0
    assert report["support"]["by_split"]["test"]["cases"] == 1
    assert report["support"]["by_arm"]["unified"]["recorded_attempts"] == 5
    assert report["support"]["by_label"]["unified"]["pour"]["support"] == 1
    assert report["source_cluster_confidence_intervals"]["sample_size"]["source_groups"] == 1
    assert report["source_cluster_confidence_intervals"]["sample_size"]["attempts_are_independent_samples"] is False
    assert report["cost"]["total"]["usage"]["model_calls"] == 10
    assert report["cost"]["per_strict_success"]["model_calls"] == 1.0
    assert report["cost"]["total"]["media_decode_s"] == pytest.approx(1.0)


def test_missing_attempt_is_incomplete_and_all_quality_ratios_and_ci_are_null() -> None:
    report = _report(missing=True)
    assert report["status"] == "INCOMPLETE"
    assert report["publishable"] is False
    assert report["denominator"]["planned_attempts"] == 10
    assert report["denominator"]["recorded_attempts"] == 9
    assert report["rates"]["strict_success_rate"] is None
    assert report["pass_metrics"]["macro"]["pass@1"] is None
    assert report["source_cluster_confidence_intervals"] is None
    assert report["quality_conclusion"] is None


def test_blocked_run_has_null_scores_and_unknown_cost_not_zero() -> None:
    case, outcomes, planned, segments = _fixture()
    report = build_evaluation_report([], planned, cases=[case], blocked_reason="no_model_before_any_case_starts")
    assert report["status"] == "BLOCKED"
    assert report["blocked_reason"] == "no_model_before_any_case_starts"
    assert report["rates"]["strict_success_rate"] is None
    assert report["pass_metrics"]["macro"]["pass@1"] is None
    assert report["cost"]["total"]["usage"]["model_calls"] is None
    assert report["cost"]["per_strict_success"]["model_calls"] is None
    assert report["quality_conclusion"] is None


def test_one_unknown_usage_dimension_makes_aggregate_unknown_not_partial_sum() -> None:
    report = _report(unknown_tokens=True)
    usage = report["cost"]["total"]["usage"]
    assert usage["input_tokens"] is None
    assert "input_tokens" in report["cost"]["total"]["unknown_dimensions"]
    assert usage["output_tokens"] == 50
    assert report["cost"]["per_strict_success"]["input_tokens"] is None
    assert report["cost"]["per_strict_success"]["output_tokens"] == 5.0


def test_cli_gt_dense_history_and_idempotent_freeze_fixtures(tmp_path, capsys, monkeypatch) -> None:
    from contract.session.test_temporal_action_contracts import (
        _dataset_fixture,
        _dense_attestation,
        _dense_fixture,
    )
    from scripts import check_investigation_eval_manifest as checker
    from scripts import eval_investigation as cli

    manifest, cases = _dataset_fixture()
    for ref, case in zip(manifest["case_refs"], cases, strict=True):
        path = tmp_path / ref["path"]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(case), encoding="utf-8")
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    thresholds = "specs/043-unified-investigation-session/eval/thresholds-v2.json"

    assert cli.main(["gt", "lint", "--manifest", str(manifest_path)]) == 0
    assert json.loads(capsys.readouterr().out)["valid"] is True
    assert cli.main(["gt", "freeze", "--manifest", str(manifest_path), "--thresholds", thresholds]) == 0
    first = json.loads(capsys.readouterr().out)
    assert first["frozen"] is True and first["idempotent_replay"] is False
    assert cli.main(["gt", "freeze", "--manifest", str(manifest_path), "--thresholds", thresholds]) == 0
    replay = json.loads(capsys.readouterr().out)
    assert replay["manifest_sha256"] == first["manifest_sha256"]
    assert replay["idempotent_replay"] is True
    assert cli.main(["gt", "lint", "--manifest", str(manifest_path)]) == 0
    assert json.loads(capsys.readouterr().out)["actual"]["double_annotation_required_unique_cases"] == 54

    dense_path = tmp_path / "dense.json"
    dense_path.write_text(json.dumps(_dense_fixture()), encoding="utf-8")
    attestation_path = tmp_path / "dense-attestation.json"
    attestation_path.write_text(json.dumps(_dense_attestation()), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", [
        "check_investigation_eval_manifest.py", "dense", "--manifest", str(dense_path),
        "--attestation", str(attestation_path),
    ])
    assert checker.main() == 0
    assert json.loads(capsys.readouterr().out)["valid"] is True

    history_path = tmp_path / "history.json"
    history_path.write_text(json.dumps(make_history_payload()), encoding="utf-8")
    assert cli.main(["history", "lint", "--manifest", str(history_path)]) == 0
    history = json.loads(capsys.readouterr().out)
    assert history["valid"] is True
    assert history["independent_run"] is False
    assert history["certification_eligible"] is False


def test_k_above_attempt_count_is_null_not_an_exception_or_fake_score() -> None:
    case, outcomes, planned, _segments = _fixture()
    truncated = [row for row in outcomes if row["arm"]["arm_id"] == "unified" and row["stability"]["attempt_index"] <= 2]
    report = build_evaluation_report(
        truncated,
        [key for key in planned if key.arm_id == "unified" and key.attempt_index <= 2],
        cases=[case],
        segmentation_records=None,
        baseline_arm_ids=("single_frame",),
        task_types=("object_relation",),
        bootstrap_replicates=1,
    )
    assert report["pass_metrics"]["per_case"][0]["pass@1"] == 1.0
    assert report["pass_metrics"]["per_case"][0]["pass@3"] is None
    assert report["pass_metrics"]["per_case"][0]["pass^5"] is None
    assert report["status"] == "INCOMPLETE"
