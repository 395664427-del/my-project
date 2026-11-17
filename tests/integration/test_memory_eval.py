"""T102 longitudinal-memory mechanism tests; no model, media or gold is read."""

from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
from typing import Any

import pytest

from panoptes.eval.investigation.memory import (
    empty_memory_state,
    replay_longitudinal_memory,
    run_longitudinal_memory,
)
from panoptes.eval.investigation.run import cost_estimate_digest, read_attempt_jsonl

MEDIA_SHA256 = "01" * 32
ARTIFACT_SHA256 = "02" * 32
HISTORY_SHA256 = "03" * 32
FINGERPRINT = {
    "content_hash": MEDIA_SHA256,
    "timebase_version": "decoded-frames-v1",
    "index_version": "catalog-v7",
    "criteria_version": "criteria-v3",
    "model_profile_id": "offline-model-v1",
    "tool_versions": {"observe": "1.0.0"},
    "prompt_version": "prompt-v4",
}


def history_manifest() -> dict[str, Any]:
    return {
        "schema_version": "1.0.0",
        "manifest_id": "hist_followup_1",
        "dataset_id": "offline-followup-fixture",
        "dataset_version": "1.0.0",
        "protocol_mode": "longitudinal_memory",
        "seed_policy": {
            "mode": "prior_turns",
            "frozen_before_comparison": True,
            "gold_witness_access": False,
            "seed_task_contract_hash": None,
        },
        "generic_assets": [],
        "entries": [{
            "history_id": "he_prior_observation",
            "source_video_id": "video_followup_1",
            "source_content_sha256": MEDIA_SHA256,
            "origin_mode": "longitudinal_memory",
            "origin_run_id": "run_prior_real_history",
            "origin_attempt_id": "attempt_prior_real_history",
            "origin_task_contract_hash": "prior-task-contract-hash",
            "artifact_kind": "observation",
            "artifact_ref": "offline/history/observation.json",
            "artifact_sha256": ARTIFACT_SHA256,
            "producer": {
                "capability_id": "video.observe",
                "capability_version": "1.0.0",
                "model_profile_id": "offline-model-v1",
                "prompt_version": "prompt-v4",
                "tool_versions": {"observe": "1.0.0"},
                "parameters_hash": "producer-parameters-hash",
            },
            "fingerprint": deepcopy(FINGERPRINT),
            "parent_refs": ["raw_media:video_followup_1"],
            "answer_like": False,
            "gold_witness_access": False,
            "approval_status": "not_required",
            "withdrawn": False,
            "validity": "active",
            "access_policy": "read_allowed",
            "created_at": "2026-11-16T01:00:00Z",
        }],
        "created_at": "2026-11-16T01:05:00Z",
        "content_hash": HISTORY_SHA256,
    }


def attempts() -> list[dict[str, Any]]:
    rows = []
    for round_index in (1, 2, 3):
        for arm_id in ("unified", "no_memory"):
            rows.append({
                "run_id": "run_memory_fixture",
                "attempt_id": f"attempt_case_1_{arm_id}_r{round_index}",
                "case_id": "case_followup_1",
                "arm_id": arm_id,
                "attempt_index": round_index,
                "round_index": round_index,
                "comparison_group_id": "longitudinal_followup_fixture",
                "source_group_id": "source_group_1",
                "protocol_mode": "longitudinal_memory",
            })
    return rows


def result_for(attempt: dict[str, Any]) -> dict[str, Any]:
    arm = attempt["arm_id"]
    round_index = attempt["round_index"]
    memory = arm == "unified"
    media_repeats = ({1: 10, 2: 0, 3: 2}[round_index]) if memory else 10
    model_repeats = ({1: 3, 2: 0, 3: 1}[round_index]) if memory else 3
    return {
        "run_status": "completed",
        "output": {
            "strict_success": True,
            "media_recompute_count": media_repeats,
            "model_recompute_count": model_repeats,
            "history_reads": ["he_prior_observation"] if memory else [],
            "accessed_artifact_classes": ["preexisting_observation"] if memory else [],
            "memory_state": None if memory else empty_memory_state(),
        },
        "cost": {
            "usage": {
                "model_calls": model_repeats,
                "input_tokens": 100 + model_repeats,
                "output_tokens": 20,
                "cpu_s": 1.0 + media_repeats,
                "wall_s": 2.0 + media_repeats,
                "decoded_frames": media_repeats * 12,
                "storage_bytes": 1000,
            },
            "unknown_dimensions": [],
            "cost_entry_ids": [f"cost_{attempt['attempt_id']}"],
            "media_decode_s": float(media_repeats),
        },
    }


def run_fixture(tmp_path: Path, **overrides: Any) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    rows = deepcopy(overrides.pop("attempts", attempts()))
    results = {row["attempt_id"]: result_for(row) for row in rows}
    calls: list[dict[str, Any]] = []

    def executor(attempt: dict[str, Any]) -> dict[str, Any]:
        calls.append(deepcopy(attempt))
        return deepcopy(results[attempt["attempt_id"]])

    kwargs: dict[str, Any] = {
        "attempts": rows,
        "history_manifest": history_manifest(),
        "expected_source_hashes": {"video_followup_1": MEDIA_SHA256},
        "expected_fingerprints": {"video_followup_1": FINGERPRINT},
        "configuration": {
            "dataset_id": "offline-followup-fixture",
            "dataset_version": "1.0.0",
            "model_snapshot_id": "offline-model-v1",
            "budget_policy_ref": "043-eval-budget@1",
        },
        "executor": executor,
        "output_dir": tmp_path / "memory-run",
        "bootstrap_replicates": 32,
    }
    kwargs.update(overrides)
    report = run_longitudinal_memory(**kwargs)
    return report, calls


def test_three_round_paired_report_and_replay_exclude_round_one(tmp_path: Path) -> None:
    report, calls = run_fixture(tmp_path)

    assert report["status"] == "COMPLETE", report["incomplete_reasons"]
    assert len(calls) == 6
    assert report["rounds"] == [1, 2, 3]
    assert report["comparison_rounds"] == [2, 3]
    assert report["paired_comparison"]["sample_size"]["attempts_per_arm"] == 2
    assert report["repeat_compute"]["media_reduction"] == pytest.approx(0.9)
    assert report["repeat_compute"]["model_reduction"] == pytest.approx(5 / 6)
    assert report["strict_success"]["drop"] == pytest.approx(0.0)
    assert report["strict_success"]["by_round"][2]["unified"] == 1.0
    assert report["fresh_certification"] == {
        "eligible": False,
        "sc008_eligible_attempts": 0,
        "sc009_eligible_attempts": 0,
        "result": None,
    }
    assert report["quality_conclusion"] is None
    assert report["real_model_run"] is False

    run_dir = tmp_path / "memory-run"
    assert len(read_attempt_jsonl(run_dir / "attempts.jsonl")) == 6
    replay = replay_longitudinal_memory(run_dir, tmp_path / "memory-replay")
    assert replay["zero_diff"] is True
    assert replay["attempts_zero_diff"] is True
    assert replay["report_zero_diff"] is True
    assert (run_dir / "report.json").read_bytes() == (
        tmp_path / "memory-replay" / "report.json"
    ).read_bytes()


def test_missing_real_history_is_incomplete_not_zero_and_never_executes(tmp_path: Path) -> None:
    report, calls = run_fixture(tmp_path, history_manifest=None)

    assert report["status"] == "INCOMPLETE"
    assert "real_history_manifest_required" in report["incomplete_reasons"]
    assert report["repeat_compute"]["media_reduction"] is None
    assert report["strict_success"]["drop"] is None
    assert report["strict_success"]["by_round"][1]["unified"] is None
    assert calls == []
    assert read_attempt_jsonl(tmp_path / "memory-run" / "attempts.jsonl") == []
    replay = replay_longitudinal_memory(
        tmp_path / "memory-run", tmp_path / "memory-incomplete-replay"
    )
    assert replay["zero_diff"] is True


def test_no_memory_runtime_history_read_is_incomplete_not_a_quality_zero(tmp_path: Path) -> None:
    rows = attempts()
    results = {row["attempt_id"]: result_for(row) for row in rows}
    leaked = results["attempt_case_1_no_memory_r2"]
    leaked["output"]["history_reads"] = ["he_prior_observation"]
    leaked["output"]["accessed_artifact_classes"] = ["preexisting_observation"]

    def executor(attempt: dict[str, Any]) -> dict[str, Any]:
        return deepcopy(results[attempt["attempt_id"]])

    report = run_longitudinal_memory(
        attempts=rows,
        history_manifest=history_manifest(),
        expected_source_hashes={"video_followup_1": MEDIA_SHA256},
        expected_fingerprints={"video_followup_1": FINGERPRINT},
        configuration={"model_snapshot_id": "offline-model-v1"},
        executor=executor,
        output_dir=tmp_path / "memory-run",
        bootstrap_replicates=16,
    )

    assert report["status"] == "INCOMPLETE"
    assert "no_memory_cross_turn_history_read" in report["incomplete_reasons"]
    assert report["strict_success"]["drop"] is None
    assert report["fresh_certification"]["sc008_eligible_attempts"] == 0
    assert report["fresh_certification"]["sc009_eligible_attempts"] == 0
    replay = replay_longitudinal_memory(
        tmp_path / "memory-run", tmp_path / "memory-leak-replay"
    )
    assert replay["zero_diff"] is True


def test_missing_round_breaks_pairing_instead_of_comparing_round_one(tmp_path: Path) -> None:
    rows = [row for row in attempts() if row["attempt_id"] != "attempt_case_1_no_memory_r3"]
    report, calls = run_fixture(tmp_path, attempts=rows)

    assert report["status"] == "INCOMPLETE"
    assert "three_round_pairing_invalid" in report["incomplete_reasons"]
    assert report["paired_comparison"] is None
    assert calls == []


@pytest.mark.parametrize("leak_field", ["entry", "seed"])
def test_gold_or_witness_history_leak_fails_closed(tmp_path: Path, leak_field: str) -> None:
    history = history_manifest()
    if leak_field == "entry":
        history["entries"][0]["gold_witness_access"] = True
    else:
        history["seed_policy"]["gold_witness_access"] = True
    report, calls = run_fixture(tmp_path, history_manifest=history)

    assert report["status"] == "INCOMPLETE"
    assert "gold_related_history" in report["history_audit"]["violation_codes"]
    assert report["fresh_certification"]["sc008_eligible_attempts"] == 0
    assert calls == []


def test_unknown_usage_is_null_not_zero(tmp_path: Path) -> None:
    rows = attempts()
    results = {row["attempt_id"]: result_for(row) for row in rows}
    target = results["attempt_case_1_unified_r2"]
    del target["cost"]["usage"]["input_tokens"]

    def executor(attempt: dict[str, Any]) -> dict[str, Any]:
        return deepcopy(results[attempt["attempt_id"]])

    report = run_longitudinal_memory(
        attempts=rows,
        history_manifest=history_manifest(),
        expected_source_hashes={"video_followup_1": MEDIA_SHA256},
        expected_fingerprints={"video_followup_1": FINGERPRINT},
        configuration={"model_snapshot_id": "offline-model-v1"},
        executor=executor,
        output_dir=tmp_path / "memory-run",
        bootstrap_replicates=16,
    )

    assert report["status"] == "COMPLETE"
    unified = report["cost"]["by_arm"]["unified"]
    assert unified["usage"]["input_tokens"] is None
    assert "input_tokens" in unified["unknown_dimensions"]
    assert unified["usage"]["model_calls"] == 4
    assert report["cost"]["unknown_is_null_not_zero"] is True


def test_no_memory_cannot_enter_fresh_sc008_or_sc009(tmp_path: Path) -> None:
    rows = attempts()
    for row in rows:
        row["protocol_mode"] = "fresh_independent"
    report, calls = run_fixture(tmp_path, attempts=rows)

    assert report["status"] == "BLOCKED"
    assert "no_memory_fresh_ineligible" in report["incomplete_reasons"]
    assert report["fresh_certification"]["sc008_eligible_attempts"] == 0
    assert report["fresh_certification"]["sc009_eligible_attempts"] == 0
    assert calls == []


@pytest.mark.parametrize("mutation", ["withdrawn", "unapproved_negative", "stale_index"])
def test_withdrawn_unapproved_and_stale_history_are_not_usable(
    tmp_path: Path, mutation: str
) -> None:
    history = history_manifest()
    expected = deepcopy(FINGERPRINT)
    if mutation == "withdrawn":
        history["entries"][0].update(
            withdrawn=True, validity="withdrawn", access_policy="review_only"
        )
    elif mutation == "unapproved_negative":
        history["entries"][0].update(
            artifact_kind="negative_memory", answer_like=True, approval_status="pending_review"
        )
    else:
        expected["index_version"] = "catalog-v8"
    report, calls = run_fixture(
        tmp_path, history_manifest=history, expected_fingerprints={"video_followup_1": expected}
    )

    assert report["status"] == "INCOMPLETE"
    assert calls == []


def test_cost_approval_binds_exact_configuration_and_estimate_hash(tmp_path: Path) -> None:
    first, _ = run_fixture(tmp_path)
    config_hash = first["run_fingerprint"]["config_hash"]
    estimate = {
        "config_hash": config_hash,
        "amount": 1.0,
        "balance": 2.0,
        "currency": "USD",
        "price_input_per_token": 0.001,
        "price_output_per_token": 0.002,
    }
    approval = {
        "approved": True,
        "config_hash": config_hash,
        "cost_estimate_hash": cost_estimate_digest(estimate),
        "cost_approval_ref": "approval-offline-fixture",
    }

    bad, calls = run_fixture(
        tmp_path / "bad",
        spend_required=True,
        cost_estimate=estimate,
        cost_approval={**approval, "config_hash": "ff" * 32},
    )
    assert bad["status"] == "BLOCKED"
    assert calls == []

    good, calls = run_fixture(
        tmp_path / "good",
        spend_required=True,
        cost_estimate=estimate,
        cost_approval=approval,
    )
    assert good["status"] == "COMPLETE", good["incomplete_reasons"]
    assert good["cost_authorization"]["allowed"] is True
    assert len(calls) == 6


def test_cli_preserves_b0_gt_and_supports_memory_replay(tmp_path: Path) -> None:
    import importlib.util
    import sys

    script = Path(__file__).resolve().parents[2] / "scripts/eval_investigation.py"
    spec = importlib.util.spec_from_file_location("eval_investigation_memory_test", script)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(script.parent))
    try:
        spec.loader.exec_module(module)
    finally:
        sys.path.pop(0)
    main = module.main

    input_path = tmp_path / "memory-input.json"
    rows = attempts()
    input_path.write_text(json.dumps({
        "attempts": rows,
        "results": {row["attempt_id"]: result_for(row) for row in rows},
        "history_manifest": history_manifest(),
        "expected_source_hashes": {"video_followup_1": MEDIA_SHA256},
        "expected_fingerprints": {"video_followup_1": FINGERPRINT},
        "configuration": {"model_snapshot_id": "offline-model-v1"},
        "bootstrap_replicates": 8,
    }), encoding="utf-8")

    assert main(["memory-ablation", "--input", str(input_path), "--out", str(tmp_path / "run")]) == 0
    assert main(["memory-replay", "--run", str(tmp_path / "run"), "--out", str(tmp_path / "replay")]) == 0
    assert (tmp_path / "run" / "report.json").read_bytes() == (
        tmp_path / "replay" / "report.json"
    ).read_bytes()
