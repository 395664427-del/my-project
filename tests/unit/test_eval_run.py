"""T035 offline fingerprint/JSONL/replay/cost tests; no model or media is called."""

from __future__ import annotations

from copy import deepcopy
import json

import pytest

from panoptes.eval.investigation.run import (
    ATTEMPT_RECORD_VERSION,
    aggregate_costs,
    append_attempt_jsonl,
    authorize_cost,
    build_run_fingerprint,
    compare_attempt_records,
    cost_estimate_digest,
    execute_offline_attempt,
    honest_cost,
    read_attempt_jsonl,
    replay_jsonl,
    run_fingerprint,
)


def _configuration() -> dict:
    return {
        "dataset": {"id": "synthetic-v2", "sha256": "01" * 32},
        "protocol": "043-execution-protocol@2/fresh_independent",
        "model_snapshot_id": "offline-fake-model@1",
        "budget": {"policy_ref": "043-eval-budget@1", "limits_hash": "a" * 64},
        "tool_versions": {"observe": "1.0.0"},
        "prompt_version": "offline-prompt@1",
        "threshold_set_id": "thresholds-v2",
        "source_content_sha256": "02" * 32,
        "timebase_version": "decoded-v1",
        "index_version": "none-v1",
        "criteria_version": "criteria-v1",
    }


def _attempt(index: int = 1) -> dict:
    return {
        "run_id": "run_offline",
        "attempt_id": f"attempt_offline_{index}",
        "case_id": "case_offline",
        "arm_id": "single_frame",
        "attempt_index": index,
        "comparison_group_id": "controlled",
        "input": {"synthetic_frame_ids": ["frame_0"]},
    }


def _measured_cost() -> dict:
    return honest_cost(
        {
            "model_calls": 1,
            "input_tokens": 11,
            "output_tokens": 3,
            "cpu_s": 0.25,
            "wall_s": 0.5,
            "decoded_frames": 2,
            "storage_bytes": 128,
        },
        cost_entry_ids=["cost_offline_1"],
        media_decode_s=0.125,
    )


def _approval(configuration: dict) -> tuple[dict, dict]:
    config_hash = run_fingerprint(configuration)
    estimate = {
        "config_hash": config_hash,
        "amount": 0.03,
        "balance": 1.0,
        "currency": "USD",
        "price_input_per_token": 0.000001,
        "price_output_per_token": 0.000002,
        "price_other_calls": 0.0,
    }
    estimate["cost_estimate_hash"] = cost_estimate_digest(estimate)
    approval = {
        "approved": True,
        "cost_approval_ref": "offline-approval-1",
        "config_hash": config_hash,
        "cost_estimate_hash": cost_estimate_digest(estimate),
    }
    return estimate, approval


def test_fingerprint_is_stable_and_covers_every_frozen_input() -> None:
    configuration = _configuration()
    noisy = deepcopy(configuration)
    noisy.update({"run_id": "run_other", "created_at": "2026-11-16T00:00:00Z", "output_dir": "/tmp/other"})
    first = build_run_fingerprint(configuration)
    assert build_run_fingerprint(noisy) == first
    assert first["config_hash"] == run_fingerprint(configuration)

    for key, value in (
        ("model_snapshot_id", "offline-fake-model@2"),
        ("prompt_version", "offline-prompt@2"),
        ("timebase_version", "decoded-v2"),
        ("index_version", "index-v2"),
        ("criteria_version", "criteria-v2"),
        ("threshold_set_id", "thresholds-v1"),
    ):
        changed = deepcopy(configuration)
        changed[key] = value
        assert run_fingerprint(changed) != first["config_hash"], key


def test_each_attempt_is_canonical_jsonl_and_duplicates_fail_closed(tmp_path) -> None:
    path = tmp_path / "attempts.jsonl"
    calls = []

    def fake_executor(attempt):
        calls.append(attempt["attempt_id"])
        return {"output": {"answer": "synthetic"}, "cost": _measured_cost()}

    first = execute_offline_attempt(
        _attempt(1), configuration=_configuration(), executor=fake_executor, jsonl_path=path
    )
    second = execute_offline_attempt(
        _attempt(2), configuration=_configuration(), executor=fake_executor, jsonl_path=path
    )
    assert calls == ["attempt_offline_1", "attempt_offline_2"]
    assert first["schema_version"] == second["schema_version"] == ATTEMPT_RECORD_VERSION
    rows = read_attempt_jsonl(path)
    assert [row["attempt"]["attempt_index"] for row in rows] == [1, 2]
    assert path.read_bytes().endswith(b"\n")
    with pytest.raises(ValueError, match="duplicate attempt"):
        append_attempt_jsonl(path, first)


def test_offline_replay_is_byte_identical_without_reexecuting_anything(tmp_path) -> None:
    source = tmp_path / "source.jsonl"
    destination = tmp_path / "replay.jsonl"
    executions = []

    def fake_executor(attempt):
        executions.append(attempt["attempt_id"])
        return {"output": {"answer": "fixed", "evidence": ["frame_0"]}, "cost": _measured_cost()}

    original = execute_offline_attempt(
        _attempt(), configuration=_configuration(), executor=fake_executor, jsonl_path=source
    )
    report = replay_jsonl(source, destination)
    assert executions == ["attempt_offline_1"]  # no second executor/model invocation
    assert report.zero_diff is True
    assert report.attempt_count == 1
    assert source.read_bytes() == destination.read_bytes()
    replayed = read_attempt_jsonl(destination)[0]
    assert compare_attempt_records([original], [replayed]) == ()

    replayed["result"]["answer"] = "tampered"
    assert compare_attempt_records([original], [replayed])


def test_offline_fake_reexecution_also_has_zero_diff_and_detects_nondeterminism(tmp_path) -> None:
    source = tmp_path / "source.jsonl"
    calls = []

    def deterministic(attempt):
        calls.append(attempt["attempt_id"])
        return {"output": {"answer": "same"}, "cost": _measured_cost()}

    execute_offline_attempt(_attempt(), configuration=_configuration(), executor=deterministic, jsonl_path=source)
    report = replay_jsonl(source, tmp_path / "fake-replay.jsonl", executor=deterministic)
    assert report.zero_diff is True
    assert calls == ["attempt_offline_1", "attempt_offline_1"]

    def changing(attempt):
        return {"output": {"answer": "different"}, "cost": _measured_cost()}

    changed = replay_jsonl(source, tmp_path / "changed-replay.jsonl", executor=changing)
    assert changed.zero_diff is False
    assert changed.differences


def test_replay_rejects_a_tampered_result_self_hash(tmp_path) -> None:
    source = tmp_path / "source.jsonl"
    execute_offline_attempt(
        _attempt(), configuration=_configuration(), executor=lambda _: {"output": "original"}, jsonl_path=source
    )
    row = json.loads(source.read_text(encoding="utf-8"))
    row["result"] = "tampered"
    source.write_text(json.dumps(row) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="self-hash mismatch"):
        replay_jsonl(source, tmp_path / "replay.jsonl")


def test_replay_rejects_a_tampered_configuration_hash(tmp_path) -> None:
    source = tmp_path / "source.jsonl"
    # Write through the public executor once, then alter only the serialized configuration.
    execute_offline_attempt(_attempt(), configuration=_configuration(), executor=lambda _: {"output": "x"}, jsonl_path=source)
    row = json.loads(source.read_text(encoding="utf-8"))
    row["run_fingerprint"]["configuration"]["prompt_version"] = "changed"
    source.write_text(json.dumps(row) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="configuration/hash mismatch"):
        replay_jsonl(source, tmp_path / "replay.jsonl")


def test_missing_actual_usage_is_null_and_unknown_never_zero() -> None:
    cost = honest_cost({"model_calls": 1, "input_tokens": "unknown", "cpu_s": 0.2}, media_decode_s=None)
    assert cost["usage"]["model_calls"] == 1
    assert cost["usage"]["input_tokens"] is None
    assert cost["usage"]["output_tokens"] is None
    assert cost["usage"]["wall_s"] is None
    assert cost["media_decode_s"] is None
    assert {"input_tokens", "output_tokens", "wall_s", "media_decode_s"} <= set(cost["unknown_dimensions"])
    assert cost["attribution_status"] == "partial"

    aggregate = aggregate_costs([cost, _measured_cost()])
    assert aggregate["usage"]["model_calls"] == 2
    assert aggregate["usage"]["input_tokens"] is None  # 11 + unknown is unknown, not 11
    assert "input_tokens" in aggregate["unknown_dimensions"]


@pytest.mark.parametrize("mutation", ["missing_hash", "wrong_hash", "unknown_price", "unknown_currency", "unknown_balance", "unapproved"])
def test_unapproved_or_unknown_spend_never_calls_executor(tmp_path, mutation: str) -> None:
    configuration = _configuration()
    estimate, approval = _approval(configuration)
    if mutation == "missing_hash":
        approval.pop("config_hash")
    elif mutation == "wrong_hash":
        approval["config_hash"] = "f" * 64
    elif mutation == "unknown_price":
        estimate["price_input_per_token"] = "unknown"
    elif mutation == "unknown_currency":
        estimate["currency"] = "unknown"
    elif mutation == "unknown_balance":
        estimate["balance"] = None
    elif mutation == "unapproved":
        approval["approved"] = False
    approval["cost_estimate_hash"] = cost_estimate_digest(estimate)
    authorization = authorize_cost(
        config_hash=run_fingerprint(configuration), cost_estimate=estimate, cost_approval=approval
    )
    assert authorization.allowed is False

    called = []
    record = execute_offline_attempt(
        _attempt(),
        configuration=configuration,
        executor=lambda attempt: called.append(attempt),
        jsonl_path=tmp_path / f"{mutation}.jsonl",
        spend_required=True,
        cost_estimate=estimate,
        cost_approval=approval,
    )
    assert called == []
    assert record["run_status"] == "blocked"
    assert record["score"] is None
    assert record["cost"]["usage"]["model_calls"] is None


def test_matching_hash_and_known_estimate_allows_only_offline_fake_executor(tmp_path) -> None:
    configuration = _configuration()
    estimate, approval = _approval(configuration)
    called = []

    def fake_executor(attempt):
        called.append(attempt["attempt_id"])
        return {"output": "offline-approved", "cost": _measured_cost()}

    record = execute_offline_attempt(
        _attempt(), configuration=configuration, executor=fake_executor,
        jsonl_path=tmp_path / "approved.jsonl", spend_required=True,
        cost_estimate=estimate, cost_approval=approval,
    )
    assert called == ["attempt_offline_1"]
    assert record["run_status"] == "completed"
    assert record["cost_authorization"]["allowed"] is True
    assert record["cost"]["usage"]["input_tokens"] == 11
    # A spending-marked attempt can never use replay as another provider call.
    paid_source = tmp_path / "paid-source.jsonl"
    paid_attempt = _attempt()
    paid_attempt["spend_required"] = True
    execute_offline_attempt(
        paid_attempt, configuration=configuration, executor=fake_executor,
        jsonl_path=paid_source, spend_required=True,
        cost_estimate=estimate, cost_approval=approval,
    )
    with pytest.raises(ValueError, match="cannot be re-executed"):
        replay_jsonl(paid_source, tmp_path / "paid-replay.jsonl", executor=fake_executor)
