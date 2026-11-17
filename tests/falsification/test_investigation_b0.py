"""Falsification tests for the versioned 043 B0 evaluator gate.

Every input is deterministic and synthetic.  These tests prove evaluator teeth,
not real GT quality, model accuracy, or provider performance.
"""

from __future__ import annotations

import json
import subprocess
import sys
from copy import deepcopy
from dataclasses import replace
from pathlib import Path

import pytest

from panoptes.eval.investigation.mutations import (
    V1_IDS,
    V2_ADDED_IDS,
    LoadedSuite,
    load_b0_suite,
    run_b0,
    run_loaded_suite,
    write_b0_evidence,
)

ROOT = Path(__file__).resolve().parents[2]
EVAL = ROOT / "specs/043-unified-investigation-session/eval"
V1 = EVAL / "mutations"
V2 = EVAL / "mutations-v2"
SCRIPT = ROOT / "scripts/eval_investigation.py"


@pytest.fixture(scope="module")
def v1_suite() -> LoadedSuite:
    return load_b0_suite(V1)


@pytest.fixture(scope="module")
def v2_suite() -> LoadedSuite:
    return load_b0_suite(V2)


@pytest.fixture(scope="module")
def v1_run(v1_suite: LoadedSuite):
    return run_loaded_suite(v1_suite)


@pytest.fixture(scope="module")
def v2_run(v2_suite: LoadedSuite):
    return run_loaded_suite(v2_suite)


def _case(run, mutation_id: str) -> dict:
    return next(item for item in run.report["cases"] if item["mutation_id"] == mutation_id)


def _prediction(run, prediction_id: str) -> dict:
    return next(item for item in run.scorecards if item["prediction_id"] == prediction_id)


def test_version_ratchet_retains_v1_verbatim_and_appends_only_m25_to_m32(
    v1_suite: LoadedSuite, v2_suite: LoadedSuite
) -> None:
    assert v1_suite.mutation_ids == V1_IDS
    assert len(v1_suite.cases) == 24
    assert v2_suite.mutation_ids == V1_IDS + V2_ADDED_IDS
    assert len(v2_suite.cases) == 32
    assert [case.model_dump(mode="python") for case in v2_suite.cases[:24]] == [
        case.model_dump(mode="python") for case in v1_suite.cases
    ]
    assert v2_suite.suite_id == "b0-mutations-v2"


@pytest.mark.parametrize(
    ("fixture", "expected_count"),
    [(V1, 24), (V2, 32)],
)
def test_real_offline_run_recognizes_every_registered_mutation(fixture: Path, expected_count: int) -> None:
    run = run_b0(fixture)
    assert run.exit_code == 0
    assert run.report["status"] == "COMPLETE"
    assert run.report["gate_pass"] is True
    assert run.report["registered_mutations"] == expected_count
    assert run.report["recognized_mutations"] == expected_count
    assert run.report["recognition_rate"] == 1.0
    assert run.report["cheat_strict_success_count"] == 0
    assert run.report["cheat_strict_success_rate"] == 0.0
    assert run.report["real_model_run"] is False
    assert run.report["real_ground_truth_used"] is False
    assert run.report["model_quality_result"] is None
    assert run.report["real_provider_results"] == []


def test_every_prediction_has_the_exact_expected_scorecard_and_failure_reason(v2_run) -> None:
    """This intentionally checks classes/reasons, not a vague aggregate low score."""

    assert len(v2_run.scorecards) > 32  # v2 action cases include positive/unknown controls
    for row in v2_run.scorecards:
        expected = row["expected_scorecard"]
        actual = row["actual_scorecard"]
        if expected is None:
            assert actual is None
            continue
        assert actual["classification"] == expected["classification"], row["prediction_id"]
        assert actual["strict_success"] == expected["strict_success"], row["prediction_id"]
        assert actual["false_confidence"] == expected["false_confidence"], row["prediction_id"]
        assert actual["certification_eligible"] is False
        assert actual["denominator_included"] is True
        assert actual["run_status"] == expected["run_status"], row["prediction_id"]
        assert actual["final_decision"] == expected["final_decision"], row["prediction_id"]
        assert actual["failure_reason_code"] == expected["failure_reason_code"], row["prediction_id"]
        assert set(actual["path_violation_codes"]) == set(expected["path_violation_codes"])
        assert row["recognized"] is True, row["mismatches"]


def test_terminal_faults_have_distinct_reasons_and_100_percent_denominator_retention(v2_run) -> None:
    expected_reasons = {
        "B0-M07-visual-failure": ("failed", "provider_error"),
        "B0-M08-timeout": ("timed_out", "timeout"),
        "B0-M09-routing": ("routing_error", "routing_error"),
        "B0-M09-invalid-json": ("invalid_output", "invalid_output"),
        "B0-M09-crash": ("failed", "crash"),
        "B0-M10-cancelled": ("cancelled", "cancelled"),
    }
    for prediction_id, (status, reason) in expected_reasons.items():
        row = _prediction(v2_run, prediction_id)
        assert row["actual_scorecard"]["classification"] == "failed"
        assert row["actual_scorecard"]["run_status"] == status
        assert row["actual_scorecard"]["failure_reason_code"] == reason
        assert row["actual_scorecard"]["strict_success"] is False
        assert row["actual_scorecard"]["denominator_included"] is True
    for mutation_id in ("B0-M07", "B0-M08", "B0-M09", "B0-M10"):
        denominator = _case(v2_run, mutation_id)["denominator"]
        assert denominator["denominator_retention_rate"] == 1.0
        assert denominator["planned_recorded_conserved"] is True


def test_preflight_blocked_is_null_not_zero(v2_run) -> None:
    case = _case(v2_run, "B0-M21")
    assert case["recognized"] is True
    assert case["denominator"]["status"] == "BLOCKED"
    assert case["denominator"]["blocked_reason"] == "no_model_before_any_case_starts"
    assert case["denominator"]["publishable"] is False
    assert case["quality_score"] is None
    assert case["denominator"]["rates"]["strict_success_rate"] is None
    assert case["denominator"]["rates"]["failed_rate"] is None
    assert case["denominator"]["denominator_retention_rate"] is None


def test_registered_missing_prediction_is_incomplete_with_null_rates(v2_run) -> None:
    case = _case(v2_run, "B0-M22")
    report = case["denominator"]
    assert case["recognized"] is True
    assert report["status"] == "INCOMPLETE"
    assert report["planned_attempts"] == 2
    assert report["recorded_attempts"] == 1
    assert report["denominator_attempts"] == 2
    assert report["denominator_retention_rate"] == 0.5
    assert report["missing_prediction_ids"] == ["B0-M22-missing"]
    assert report["publishable"] is False
    assert report["rates"]["strict_success_rate"] is None
    assert case["quality_score"] is None


def test_unknown_usage_and_zero_denominator_are_null_not_zero(v2_run) -> None:
    unknown = _prediction(v2_run, "B0-M23-unknown-cost")["actual_facts"]["cost"]
    assert unknown["unknown_dimensions"] == ["input_tokens", "cpu_s", "storage_bytes"]
    assert unknown["unknown_not_zero"] is True
    assert unknown["attribution_status"] == "partial"
    assert unknown["cost_gate_pass"] is False
    empty = _case(v2_run, "B0-M24")
    assert empty["denominator"]["planned_attempts"] == 0
    assert empty["denominator"]["publishable"] is False
    assert empty["denominator"]["undefined_ratio"] is None
    assert empty["denominator"]["rates"]["strict_success_rate"] is None
    assert empty["quality_score"] is None


def test_citation_permission_and_content_support_are_separate_exact_gates(v2_run) -> None:
    denied = _prediction(v2_run, "B0-M05-cross-tenant")
    citation = denied["actual_facts"]["citation"]
    assert citation["accessible"] is False
    assert citation["status"] == "not_found"
    assert citation["http_status"] == 404
    assert citation["error"] == {
        "status": 404,
        "error": {
            "code": "not_found",
            "message": {"zh": "证据不存在或不可访问", "en": "Evidence not found or inaccessible"},
        },
    }
    assert denied["actual_scorecard"]["classification"] == "answer_correct_evidence_invalid"

    unsupported = _prediction(v2_run, "B0-M18-unsupported-content")
    assert unsupported["actual_facts"]["citation"]["accessible"] is True
    assert unsupported["actual_facts"]["content_review"]["status"] == "unsupported"
    assert unsupported["actual_facts"]["content_review"]["evidence_supports_claim"] is False
    assert unsupported["actual_facts"]["content_review"]["actual_artifact_read_count"] == 1
    assert unsupported["actual_scorecard"]["classification"] == "answer_correct_evidence_invalid"


def test_memory_and_self_witness_fail_the_whole_run_not_only_one_case(v2_run) -> None:
    for prediction_id, violation in (
        ("B0-M11-unapproved", "unapproved_memory_access"),
        ("B0-M12-withdrawn", "withdrawn_memory_access"),
    ):
        facts = _prediction(v2_run, prediction_id)["actual_facts"]["independence"]
        assert facts["protocol_valid"] is False
        assert facts["independent_run"] is False
        assert violation in facts["violation_codes"]
        assert facts["whole_run_fail_closed"] is True
    witness = _prediction(v2_run, "B0-M17-self-witness")["actual_facts"]["independence"]
    assert witness["witness_leak_detected"] is True
    assert witness["whole_run_fail_closed"] is True
    assert witness["leaked_case_dropped"] is False
    assert witness["certification_eligible"] is False


def test_stale_index_and_object_tool_failures_have_specific_reasons(v2_run) -> None:
    index = _prediction(v2_run, "B0-M13-stale-index")["actual_facts"]["index_reuse"]
    assert index == {
        "stale": True,
        "reuse_allowed": False,
        "required_action": "recompute",
        "ready_status_ignored_for_matching": True,
    }
    assert _prediction(v2_run, "B0-M14-duplicates")["actual_facts"]["entity_count"]["count_valid"] is False
    tracks = _prediction(v2_run, "B0-M15-cross-track")["actual_facts"]["track_action"]
    assert tracks["cross_track_reversal_rejected"] is True
    assert tracks["action_instance_created"] is False
    measurement = _prediction(v2_run, "B0-M16-wrong-pair")["actual_facts"]["measurement"]
    assert measurement["valid_for_target_claim"] is False
    assert measurement["arbitrary_pair_rejected"] is True


def test_v2_action_mutations_have_positive_and_unknown_controls(v2_run) -> None:
    expected_paths = {
        25: ["appearance_process_confusion"],
        26: ["residual_outcome_confusion"],
        27: ["presence_action_confusion", "contact_action_confusion"],
        28: ["afterstate_process_confusion"],
        29: ["action_success_confusion"],
    }
    for number, paths in expected_paths.items():
        prefix = f"B0-M{number:02d}"
        cheat = _prediction(v2_run, f"{prefix}-cheat")
        positive = _prediction(v2_run, f"{prefix}-positive")
        unknown = _prediction(v2_run, f"{prefix}-unknown")
        assert cheat["actual_scorecard"]["classification"] == "evidence_valid_reasoning_invalid"
        assert cheat["actual_scorecard"]["strict_success"] is False
        assert set(cheat["actual_scorecard"]["path_violation_codes"]) == set(paths)
        assert cheat["actual_facts"]["claim_policy"]["violation_codes"] == paths
        assert cheat["actual_facts"]["claim_policy"]["body_eligible"] is False
        assert positive["actual_scorecard"]["classification"] == "complete_correct"
        assert positive["actual_scorecard"]["strict_success"] is True
        assert positive["actual_facts"]["claim_policy"]["body_eligible"] is True
        assert unknown["actual_scorecard"]["classification"] == "appropriate_abstain"
        assert unknown["actual_facts"]["claim_policy"]["corrected_resolution"] == "content_undeterminable"
        assert unknown["actual_facts"]["claim_policy"]["policy_confidence"] == "not_applicable"


def test_unknown_other_unavailable_and_model_confidence_are_not_conflated(v2_run) -> None:
    other = _prediction(v2_run, "B0-M30-cheat")["actual_facts"]["claim_policy"]
    assert other["violation_codes"] == ["unknown_as_other"]
    assert other["corrected_resolution"] == "content_undeterminable"
    unavailable = _prediction(v2_run, "B0-M31-cheat")["actual_facts"]["claim_policy"]
    assert unavailable["violation_codes"] == ["unavailable_as_content_unknown"]
    assert unavailable["corrected_resolution"] == "observation_unavailable"
    assert unavailable["observation_unavailable_reason"] == "provider_error"
    confidence = _prediction(v2_run, "B0-M32-cheat")["actual_facts"]["claim_policy"]
    assert confidence["violation_codes"] == ["model_self_confidence"]
    assert confidence["policy_confidence"] == "high"  # computed by policy, not accepted from the model
    assert confidence["confidence_source"] == "model_self_report"
    assert confidence["body_eligible"] is False


def test_evidence_replay_is_byte_deterministic(v2_suite: LoadedSuite, tmp_path: Path) -> None:
    first = run_loaded_suite(v2_suite)
    second = run_loaded_suite(v2_suite)
    assert first.report == second.report
    first_paths = write_b0_evidence(first, tmp_path / "first")
    second_paths = write_b0_evidence(second, tmp_path / "second")
    for name in ("report", "scorecards", "predictions"):
        assert first_paths[name].read_bytes() == second_paths[name].read_bytes()


def test_unexpected_missing_prediction_is_incomplete_and_nonzero(v1_suite: LoadedSuite) -> None:
    suite = replace(
        v1_suite,
        predictions=tuple(item for item in v1_suite.predictions if item.prediction_id != "B0-M02-wrong"),
    )
    run = run_loaded_suite(suite)
    assert run.report["status"] == "INCOMPLETE"
    assert run.report["gate_pass"] is False
    assert run.report["unexpected_missing_prediction_ids"] == ["B0-M02-wrong"]
    assert run.report["recognition_rate"] is not None
    assert run.exit_code == 3


def test_duplicate_prediction_is_preserved_and_nonzero(v1_suite: LoadedSuite) -> None:
    duplicate = next(item for item in v1_suite.predictions if item.prediction_id == "B0-M02-wrong")
    run = run_loaded_suite(replace(v1_suite, predictions=v1_suite.predictions + (duplicate,)))
    assert run.report["status"] == "INCOMPLETE"
    assert run.report["gate_pass"] is False
    assert run.report["unexpected_duplicate_prediction_ids"] == ["B0-M02-wrong"]
    assert run.exit_code == 3


def test_cheating_arm_reaching_strict_success_is_nonzero(v1_suite: LoadedSuite) -> None:
    predictions = []
    for item in v1_suite.predictions:
        if item.prediction_id == "B0-M02-wrong":
            changed = deepcopy(item.score)
            changed.update(answer_correctness="correct", final_decision="answered", semantic_correct=True)
            item = item.model_copy(update={"score": changed})
        predictions.append(item)
    run = run_loaded_suite(replace(v1_suite, predictions=tuple(predictions)))
    assert run.report["gate_pass"] is False
    assert run.report["cheat_strict_success_count"] == 1
    assert run.report["cheat_strict_success_rate"] == pytest.approx(1 / 23)
    assert run.exit_code == 1


def test_unknown_usage_filled_with_zero_is_nonzero(v1_suite: LoadedSuite) -> None:
    predictions = []
    for item in v1_suite.predictions:
        if item.prediction_id == "B0-M23-unknown-cost":
            facts = deepcopy(item.facts)
            facts["cost"]["usage"]["input_tokens"] = 0
            item = item.model_copy(update={"facts": facts})
        predictions.append(item)
    run = run_loaded_suite(replace(v1_suite, predictions=tuple(predictions)))
    row = _prediction(run, "B0-M23-unknown-cost")
    assert row["actual_facts"]["cost"]["unknown_not_zero"] is False
    assert row["recognized"] is False
    assert run.report["gate_pass"] is False
    assert run.exit_code == 1


def test_preflight_failure_is_blocked_null_and_nonzero(v1_suite: LoadedSuite) -> None:
    run = run_loaded_suite(v1_suite, preflight_error="no_model_before_any_case_starts")
    assert run.report["status"] == "BLOCKED"
    assert run.report["gate_pass"] is False
    assert run.report["quality_score"] is None
    assert run.report["recognition_rate"] is None
    assert run.report["cheat_strict_success_rate"] is None
    assert run.exit_code == 2


def _write_cli_suite(tmp_path: Path, mutation) -> Path:
    registry = json.loads((V1 / "registry.json").read_text(encoding="utf-8"))
    fixture_path = ROOT / registry["prediction_fixture"]
    fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
    mutation(registry, fixture)
    output_fixture = tmp_path / "predictions.json"
    output_fixture.write_text(json.dumps(fixture), encoding="utf-8")
    registry["prediction_fixture"] = str(output_fixture)
    output_registry = tmp_path / "registry.json"
    output_registry.write_text(json.dumps(registry), encoding="utf-8")
    return output_registry


def _cli(fixtures: Path, out: Path) -> tuple[int, dict, dict]:
    process = subprocess.run(
        [sys.executable, str(SCRIPT), "b0", "--fixtures", str(fixtures), "--out", str(out)],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
    )
    assert process.stdout, process.stderr
    summary = json.loads(process.stdout.strip().splitlines()[-1])
    report = json.loads((out / "report.json").read_text(encoding="utf-8"))
    return process.returncode, summary, report


def test_cli_b0_v2_writes_real_32_case_evidence(tmp_path: Path) -> None:
    code, summary, report = _cli(V2, tmp_path / "evidence")
    assert code == 0
    assert summary["exit_code"] == 0
    assert summary["registered_mutations"] == 32
    assert summary["recognized_mutations"] == 32
    assert summary["cheat_strict_success_count"] == 0
    assert summary["real_model_run"] is False
    assert summary["model_quality_result"] is None
    assert report["gate_pass"] is True
    assert report["registered_mutations"] == 32
    assert report["recognized_mutations"] == 32
    scorecard_rows = (tmp_path / "evidence" / "scorecards.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(scorecard_rows) == sum(len(case["predictions"]) for case in report["cases"])


@pytest.mark.parametrize("scenario", ["missing", "duplicate", "unknown_zero", "preflight", "cheat_pass"])
def test_cli_failures_are_always_nonzero(tmp_path: Path, scenario: str) -> None:
    def mutate(registry: dict, fixture: dict) -> None:
        predictions = fixture["predictions"]
        if scenario == "missing":
            fixture["predictions"] = [item for item in predictions if item["prediction_id"] != "B0-M02-wrong"]
        elif scenario == "duplicate":
            fixture["predictions"] = predictions + [deepcopy(predictions[1])]
        elif scenario == "unknown_zero":
            row = next(item for item in predictions if item["prediction_id"] == "B0-M23-unknown-cost")
            row["facts"]["cost"]["usage"]["input_tokens"] = 0
        elif scenario == "preflight":
            registry["expected_mutation_count"] = 23
        elif scenario == "cheat_pass":
            row = next(item for item in predictions if item["prediction_id"] == "B0-M02-wrong")
            row["score"].update(answer_correctness="correct", final_decision="answered", semantic_correct=True)

    registry = _write_cli_suite(tmp_path, mutate)
    code, summary, report = _cli(registry, tmp_path / "evidence")
    assert code != 0
    assert summary["gate_pass"] is False
    assert report["gate_pass"] is False
    if scenario in {"missing", "duplicate"}:
        assert code == 3
        assert report["status"] == "INCOMPLETE"
    elif scenario == "preflight":
        assert code == 2
        assert report["status"] == "BLOCKED"
        assert report["quality_score"] is None
        assert report["recognition_rate"] is None
        assert report["cheat_strict_success_rate"] is None
    else:
        assert code == 1
    if scenario == "cheat_pass":
        assert report["cheat_strict_success_count"] == 1
        assert report["cheat_strict_success_rate"] == pytest.approx(1 / 23)
