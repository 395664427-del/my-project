"""Offline, synthetic-only tests for the 043 T005 controlled runner foundation."""
from __future__ import annotations

import copy
import dataclasses
import json
import os
import sys
import time
from pathlib import Path

import pytest

from scripts.parity_runner.acceptance import (
    build_tool_execution_policy,
    normalize_usage,
    record_tool_invocation,
    reserve,
    validate_direct_visual,
    validate_film_structure,
    validate_shared_opsis,
    would_exceed,
)
from scripts.parity_runner.common import RunnerError, canonical_sha256, sha256_file
from scripts.parity_runner.network import NetworkAuthorizer
from scripts.parity_runner.plan import build_plan, load_linked_documents, materialize_zones, validate_contract
from scripts.parity_runner.process import run_controlled_process
from scripts.parity_runner.security import blocked_real_run_result, compute_source_fingerprint, validate_real_run_gate
from scripts.parity_runner.unified import build_unified_invocation, execute_unified_invocation

ROOT = Path(__file__).resolve().parents[2]
FLOW_IDS = ["flow-stats-current-a", "flow-stats-current-b-deterministic-rerun"]
EXPECTED_BLOCKERS = {
    "DECODE_SECONDS_NOT_FULLY_MEASURED",
    "CPU_AND_DECODE_CAP_NOT_FULLY_ENFORCED",
    "FRAME_PTS_AND_MODEL_INPUT_ATTESTATION_INCOMPLETE",
    "USAGE_AND_LATE_COST_RECONCILIATION_INCOMPLETE",
    "RESPONSE_AND_CONCURRENCY_CAPS_NOT_FULLY_ENFORCED",
    "UNIFIED_PREPLAN_ZERO_NOT_PROVEN",
    "ARTIFACT_AND_PARITY_ACCEPTANCE_NOT_FULLY_COLLECTED",
    "GATEWAY_ATTESTATION_NOT_INDEPENDENTLY_VERIFIED",
}


def _documents():
    return load_linked_documents(ROOT)


def _synthetic_documents(tmp_path: Path):
    documents = _documents()
    preflight = copy.deepcopy(documents.preflight)
    media_root = tmp_path / "synthetic-media"
    replacements = {}
    for unit in preflight["units"]:
        media = unit["media"]
        original = media["path"]
        if original not in replacements:
            path = media_root / original
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(f"synthetic-only:{unit['unit_id']}:{original}\n".encode())
            replacements[original] = sha256_file(path)
        media["sha256"] = replacements[original]
    substituted = dataclasses.replace(documents, preflight=preflight)
    validate_contract(substituted.preflight, substituted.approval)
    return substituted, media_root


def _synthetic_cli_root(tmp_path: Path) -> Path:
    source = _documents()
    root = tmp_path / "cli-contract-root"
    preflight = copy.deepcopy(source.preflight)
    for unit in preflight["units"]:
        relative = f"tests-fixture-media/{unit['unit_id']}.bin"
        media = root / relative
        media.parent.mkdir(parents=True, exist_ok=True)
        media.write_bytes(f"offline-cli:{unit['unit_id']}\n".encode())
        unit["media"] = {"path": relative, "sha256": sha256_file(media)}
    preflight_path = root / "specs/043-unified-investigation-session/eval/real-run-preflight-v2.json"
    preflight_path.parent.mkdir(parents=True, exist_ok=True)
    preflight_path.write_text(json.dumps(preflight, ensure_ascii=False), encoding="utf-8")
    approval = copy.deepcopy(source.approval)
    approval["source_preflight"]["required_unchanged_sha256"] = sha256_file(preflight_path)
    approval_path = root / "specs/043-unified-investigation-session/eval/real-run-budget-approval-v1.json"
    approval_path.write_text(json.dumps(approval, ensure_ascii=False), encoding="utf-8")
    return root


def _model_snapshot(tmp_path: Path, documents) -> Path:
    snapshot = {
        "schema_version": "043-parity-model-snapshot@1",
        "model_ids": documents.preflight["conditional_total_budget"]["allowed_model_ids"],
        "gateway_fingerprint": "1" * 64,
        "package_lock_fingerprint": sha256_file(ROOT / "uv.lock"),
        "source_fingerprint": compute_source_fingerprint(ROOT),
    }
    path = tmp_path / "model-snapshot.json"
    path.write_text(json.dumps(snapshot), encoding="utf-8")
    return path


def _gate_kwargs(documents, snapshot: Path) -> dict:
    return {
        "documents": documents,
        "approve_real_run": True,
        "approval_sha256": documents.approval_sha256,
        "model_snapshot_path": snapshot,
        "actual_gateway_fingerprint": "1" * 64,
        "tenant_id": "t_synthetic",
        "user_id": "u_synthetic",
        "profile_id": "p_synthetic",
        "video_id": "v_synthetic",
    }


def _caps(wall: float = 2.0, storage: int = 1_000_000, http: int = 0) -> dict:
    return {"wall_seconds": wall, "storage_bytes": storage, "cpu_seconds": 30.0, "http_attempts": http}


def _opsis_facts() -> dict:
    return {
        "p2_candidate_count": 2,
        "shared_opsis_runs": 1,
        "react_model_calls": 4,
        "run_id": "run_synthetic",
        "actual_tool_events": [{"name": "get_p2_evidence", "status": "executed"}],
        "fallback": None,
        "agent_error": None,
        "p2_vqa_calls": 0,
    }


def _visual_payload() -> dict:
    return {
        "evidence_tool": "zoom",
        "observation": "synthetic visual observation",
        "usage": {"input_tokens": 10, "output_tokens": 2},
        "direct_visual": {
            "call_count": 1,
            "frame_count": 2,
            "timestamps": [20.0, 21.0],
            "usage_available": True,
            "truncated": False,
        },
    }


def _film_facts() -> dict:
    return {
        "shots_total": 4, "shots_attributed": 4, "shots_unprocessed": 0,
        "scenes_total": 2, "characters_total": 1, "relations_total": 2,
        "relations_with_evidence": 2, "acts_total": 1, "scenes_with_act": 2,
        "orphan_act_id": 0, "missing_act_id": 0,
        "scene_keyframes_decodable": True, "relation_evidence_files_present": True,
        "assemble_tree_valid": True, "ownership_valid": True,
    }


def _unified_unit(documents):
    return next(item for item in documents.preflight["units"] if item["unit_id"] == "unified_dialogue")


def _error_code(exc: pytest.ExceptionInfo[RunnerError]) -> str:
    return exc.value.code


def test_current_documents_link_and_plan_are_serial_without_creating_anything(tmp_path: Path) -> None:
    documents, media_root = _synthetic_documents(tmp_path)
    output_root = tmp_path / "must-not-be-created"
    plan = build_plan(documents, run_id="synthetic-plan", output_root=output_root, media_root=media_root)
    assert plan["physical_units"] == 8 and plan["planned_attempts"] == 9
    assert plan["serial_unit_order"] == list(documents.preflight["controlled_runner_contract"]["serial_unit_order"])
    flow = [item for item in plan["attempts"] if item["unit_id"] == "flow_stats"]
    assert [item["attempt_id"] for item in flow] == FLOW_IDS
    assert flow[0]["caps"]["wall_seconds"] + flow[1]["caps"]["wall_seconds"] == pytest.approx(
        documents.preflight["units"][1]["caps"]["wall_seconds"])
    assert all(item["best_of_n"] is False and item["retry_whole_unit"] == 0 for item in plan["attempts"])
    assert plan["real_run_status"] == "REAL_RUN_BLOCKED_NOT_FULLY_ENFORCED"
    assert plan["model_calls_created"] == plan["subprocesses_created"] == 0
    assert not output_root.exists()
    serialized = json.dumps(plan, ensure_ascii=False)
    assert _unified_unit(documents)["execution"]["parameters"]["user_prompt"] not in serialized
    assert "Authorization" not in serialized


def test_plan_rejects_media_sha_mismatch(tmp_path: Path) -> None:
    documents, media_root = _synthetic_documents(tmp_path)
    media = documents.preflight["units"][0]
    (media_root / media["media"]["path"]).write_bytes(b"changed-after-plan")
    with pytest.raises(RunnerError) as exc:
        build_plan(documents, output_root=tmp_path / "out", media_root=media_root)
    assert _error_code(exc) == "MEDIA_SHA_MISMATCH"


def test_plan_rejects_preexisting_attempt_dir(tmp_path: Path) -> None:
    documents, media_root = _synthetic_documents(tmp_path)
    output_root = tmp_path / "out"
    first = documents.preflight["units"][0]
    (output_root / "dry-run" / first["unit_id"] / first["attempt_ids"][0]).mkdir(parents=True)
    with pytest.raises(RunnerError) as exc:
        build_plan(documents, output_root=output_root, media_root=media_root)
    assert _error_code(exc) == "ATTEMPT_DIR_ALREADY_EXISTS"


def test_zones_are_materialized_from_original_value_and_sha_checked(tmp_path: Path) -> None:
    documents = _documents()
    unit = next(item for item in documents.preflight["units"] if item["unit_id"] == "zone")
    zones = unit["execution"]["parameters"]["zones"]
    expected = canonical_sha256(zones)
    attempt = tmp_path / "zones-attempt"
    attempt.mkdir()
    path = materialize_zones(attempt, zones, expected)
    assert sha256_file(path) == expected
    assert json.loads(path.read_text()) == zones
    with pytest.raises(RunnerError) as exc:
        materialize_zones(attempt, zones, expected)
    assert _error_code(exc) == "ZONES_FILE_ALREADY_EXISTS"
    other = tmp_path / "wrong-zones"
    other.mkdir()
    with pytest.raises(RunnerError) as exc:
        materialize_zones(other, zones, "0" * 64)
    assert _error_code(exc) == "ZONES_SHA_MISMATCH"
    assert not (other / "zones.json").exists()


def test_preflight_sha_link_is_checked_against_current_bytes(tmp_path: Path) -> None:
    documents = _documents()
    approval = copy.deepcopy(documents.approval)
    approval["source_preflight"]["required_unchanged_sha256"] = "0" * 64
    changed = tmp_path / "approval.json"
    changed.write_text(json.dumps(approval), encoding="utf-8")
    with pytest.raises(RunnerError) as exc:
        load_linked_documents(ROOT, approval_path=changed)
    assert _error_code(exc) == "PREFLIGHT_SHA_LINK_MISMATCH"


def test_plan_cli_emits_machine_json_without_real_media_or_directories(tmp_path: Path, monkeypatch, capsys) -> None:
    from scripts import run_parity_real_run as cli
    root = _synthetic_cli_root(tmp_path)
    monkeypatch.setattr(cli, "ROOT", root)
    output_root = tmp_path / "cli-attempts"
    assert cli.main(["plan", "--run-id", "cli-synthetic", "--output-root", os.fspath(output_root)]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "PLAN_VALID_NO_MODEL_CALLS"
    assert payload["planned_attempts"] == 9 and payload["subprocesses_created"] == 0
    assert not output_root.exists()


def test_real_run_cli_missing_approval_is_structured_and_does_not_start(tmp_path: Path, monkeypatch, capsys) -> None:
    from scripts import run_parity_real_run as cli
    monkeypatch.setattr(cli, "ROOT", _synthetic_cli_root(tmp_path))
    assert cli.main(["real-run", "--run-id", "must-not-start"]) == 2
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "REAL_RUN_REJECTED"
    assert payload["error"]["code"] == "EXPLICIT_REAL_RUN_APPROVAL_REQUIRED"
    assert payload["started_attempts"] == payload["subprocesses_created"] == 0


def test_real_run_cli_with_matching_attestations_still_starts_nothing(tmp_path: Path, monkeypatch, capsys) -> None:
    from scripts import run_parity_real_run as cli
    root = _synthetic_cli_root(tmp_path)
    monkeypatch.setattr(cli, "ROOT", root)
    (root / "uv.lock").write_bytes(b"synthetic-offline-package-lock\n")
    documents = load_linked_documents(root)
    snapshot = {
        "schema_version": "043-parity-model-snapshot@1",
        "model_ids": documents.preflight["conditional_total_budget"]["allowed_model_ids"],
        "gateway_fingerprint": "1" * 64,
        "package_lock_fingerprint": sha256_file(root / "uv.lock"),
        "source_fingerprint": compute_source_fingerprint(root),
    }
    snapshot_path = tmp_path / "cli-model-snapshot.json"
    snapshot_path.write_text(json.dumps(snapshot), encoding="utf-8")
    rc = cli.main([
        "real-run", "--run-id", "blocked-synthetic", "--approve-real-run",
        "--approval-sha256", documents.approval_sha256,
        "--model-snapshot", os.fspath(snapshot_path), "--gateway-fingerprint", "1" * 64,
        "--tenant-id", "t_synthetic", "--user-id", "u_synthetic",
        "--profile-id", "p_synthetic", "--video-id", "v_synthetic",
    ])
    assert rc == 4
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "REAL_RUN_BLOCKED_NOT_FULLY_ENFORCED"
    assert payload["started_attempts"] == payload["subprocesses_created"] == 0
    assert not (root / "var/eval/investigation-session/parity-real-run-v1/blocked-synthetic").exists()


def test_unified_cli_constructs_direct_run_without_prompt_or_react(tmp_path: Path, monkeypatch, capsys) -> None:
    from scripts import run_unified_parity_attempt as cli
    monkeypatch.setattr(cli, "ROOT", _synthetic_cli_root(tmp_path))
    rc = cli.main([
        "plan", "--tenant-id", "t_synthetic", "--user-id", "u_synthetic",
        "--profile-id", "p_synthetic", "--video-id", "v_synthetic",
    ])
    assert rc == 0
    raw = capsys.readouterr().out
    payload = json.loads(raw)
    assert payload["status"] == "UNIFIED_ARGUMENTS_VALID_NO_REACT"
    assert payload["invocation"]["entrypoint"] == "PanoptesAgentRuntime.run"
    assert payload["invocation"]["answer_with_fallback"] is False
    assert payload["react_started"] is False
    assert _unified_unit(_documents())["execution"]["parameters"]["user_prompt"] not in raw


def test_total_and_per_unit_cap_arithmetic_mismatch_rejected() -> None:
    documents = _documents()
    changed = copy.deepcopy(documents.preflight)
    changed["conditional_total_budget"]["http_attempts"] += 1
    with pytest.raises(RunnerError) as exc:
        validate_contract(changed, documents.approval)
    assert _error_code(exc) == "TOTAL_DOCUMENT_MISMATCH"
    changed = copy.deepcopy(documents.preflight)
    changed["units"][0]["caps"]["http_attempts"] += 1
    with pytest.raises(RunnerError) as exc:
        validate_contract(changed, documents.approval)
    assert _error_code(exc) == "UNIT_CAPS_MISMATCH"


def test_real_run_requires_explicit_approval_and_exact_approval_sha(tmp_path: Path) -> None:
    documents = _documents()
    snapshot = _model_snapshot(tmp_path, documents)
    kwargs = _gate_kwargs(documents, snapshot)
    kwargs["approve_real_run"] = False
    with pytest.raises(RunnerError) as exc:
        validate_real_run_gate(**kwargs)
    assert _error_code(exc) == "EXPLICIT_REAL_RUN_APPROVAL_REQUIRED"
    kwargs = _gate_kwargs(documents, snapshot)
    kwargs["approval_sha256"] = "0" * 64
    with pytest.raises(RunnerError) as exc:
        validate_real_run_gate(**kwargs)
    assert _error_code(exc) == "APPROVAL_SHA_MISMATCH"


def test_real_run_rejects_model_gateway_package_and_source_mismatch(tmp_path: Path) -> None:
    documents = _documents()
    snapshot_path = _model_snapshot(tmp_path, documents)
    original = json.loads(snapshot_path.read_text())
    snapshot = copy.deepcopy(original)
    snapshot["model_ids"]["semantic_fast"] = ["not-allowed-synthetic-model"]
    snapshot_path.write_text(json.dumps(snapshot))
    with pytest.raises(RunnerError) as exc:
        validate_real_run_gate(**_gate_kwargs(documents, snapshot_path))
    assert _error_code(exc) == "MODEL_ID_SET_MISMATCH"
    for key, actual_key, expected in (
        ("gateway_fingerprint", "actual_gateway_fingerprint", "GATEWAY_FINGERPRINT_MISMATCH"),
        ("package_lock_fingerprint", None, "PACKAGE_LOCK_FINGERPRINT_MISMATCH"),
        ("source_fingerprint", None, "SOURCE_FINGERPRINT_MISMATCH"),
    ):
        snapshot = copy.deepcopy(original)
        snapshot[key] = "2" * 64
        snapshot_path.write_text(json.dumps(snapshot))
        kwargs = _gate_kwargs(documents, snapshot_path)
        if actual_key:
            kwargs[actual_key] = "3" * 64
        with pytest.raises(RunnerError) as exc:
            validate_real_run_gate(**kwargs)
        assert _error_code(exc) == expected


@pytest.mark.parametrize("missing", ["tenant_id", "user_id", "profile_id", "video_id"])
def test_real_run_requires_all_unified_ids(tmp_path: Path, missing: str) -> None:
    documents = _documents()
    kwargs = _gate_kwargs(documents, _model_snapshot(tmp_path, documents))
    kwargs[missing] = None
    with pytest.raises(RunnerError) as exc:
        validate_real_run_gate(**kwargs)
    assert _error_code(exc) == "UNIFIED_ID_REQUIRED"


def test_matching_gate_still_blocks_before_any_attempt(tmp_path: Path) -> None:
    documents = _documents()
    gate = validate_real_run_gate(**_gate_kwargs(documents, _model_snapshot(tmp_path, documents)))
    assert gate["source_fingerprint_verified"] is True
    result = blocked_real_run_result(gate)
    assert result["status"] == "REAL_RUN_BLOCKED_NOT_FULLY_ENFORCED"
    assert result["started_attempts"] == result["model_calls_created"] == 0
    blocker_codes = {item["code"] for item in result["enforcement_blockers"]}
    assert blocker_codes == EXPECTED_BLOCKERS
    assert "HTTP_COUNTER_NOT_PARENT_AUTHORITATIVE" not in blocker_codes


def test_cap_semantics_direct_41_opsis_5_vqa_and_hedge() -> None:
    assert reserve(39, 1, 40, label="direct") == 40
    assert reserve(40, 1, 41, label="legacy") == 41
    assert not would_exceed(40, 0, 40) and would_exceed(40, 1, 40)
    for used, cap, label in ((40, 40, "direct41"), (41, 41, "legacy42"),
                             (4, 4, "opsis5"), (0, 0, "vqa"), (0, 0, "hedge")):
        with pytest.raises(RunnerError):
            reserve(used, 1, cap, label=label)
    assert reserve(0, 0, 0, label="zero-cap-startup") == 0


def test_shared_opsis_acceptance_and_fallback_failures() -> None:
    assert validate_shared_opsis(_opsis_facts()) == []
    empty = _opsis_facts()
    empty.update(p2_candidate_count=0, shared_opsis_runs=0, react_model_calls=0,
                 run_id="", actual_tool_events=[])
    assert validate_shared_opsis(empty) == []
    assert "P2_VQA_NOT_ALLOWED" in validate_shared_opsis(dict(empty, p2_vqa_calls=1))
    for key, value in (
        ("shared_opsis_runs", 0), ("react_model_calls", 5), ("run_id", ""),
        ("actual_tool_events", []),
        ("actual_tool_events", [{"name": "get_p2_evidence", "status": "failed"}]),
        ("fallback", "deterministic"), ("agent_error", "parse"), ("p2_vqa_calls", 1),
    ):
        facts = _opsis_facts()
        facts[key] = value
        assert validate_shared_opsis(facts), key


@pytest.mark.parametrize("bad", [None, False, True, "0", 0.0, -1, 1])
def test_shared_opsis_vqa_only_accepts_non_bool_integer_zero(bad) -> None:
    facts = _opsis_facts()
    facts["p2_vqa_calls"] = bad
    assert "P2_VQA_NOT_ALLOWED" in validate_shared_opsis(facts)


def test_shared_opsis_vqa_missing_is_not_zero() -> None:
    facts = _opsis_facts()
    del facts["p2_vqa_calls"]
    assert "P2_VQA_NOT_ALLOWED" in validate_shared_opsis(facts)


@pytest.mark.parametrize("bad", [None, False, True, "0", 0.0, -1, 1])
def test_empty_p2_react_model_calls_only_accepts_non_bool_integer_zero(bad) -> None:
    facts = _opsis_facts()
    facts.update(p2_candidate_count=0, shared_opsis_runs=0, p2_vqa_calls=0,
                 react_model_calls=bad, run_id="", actual_tool_events=[])
    assert "SHARED_OPSIS_UNEXPECTED_MODEL_CALL" in validate_shared_opsis(facts)


@pytest.mark.parametrize("tool", ["motion_map", "posture"])
def test_local_only_inspect_does_not_count_as_direct_visual(tool: str) -> None:
    payload = _visual_payload()
    payload["evidence_tool"] = tool
    assert "DIRECT_VISUAL_TOOL_NOT_ACCEPTED" in validate_direct_visual(payload)


@pytest.mark.parametrize("mutation", [
    {"truncated": True}, {"usage_available": False}, {"frame_count": 0},
    {"timestamps": [20.0]}, {"call_count": 2},
])
def test_direct_visual_rejects_truncated_unknown_usage_and_incomplete_frames(mutation: dict) -> None:
    payload = _visual_payload()
    payload["direct_visual"].update(mutation)
    assert validate_direct_visual(payload)


@pytest.mark.parametrize("bad", [True, "1", 1.0, None])
def test_direct_visual_call_count_only_accepts_non_bool_integer_one(bad) -> None:
    payload = _visual_payload()
    payload["direct_visual"]["call_count"] = bad
    assert "DIRECT_VISUAL_CALL_COUNT_INVALID" in validate_direct_visual(payload)


def test_direct_visual_valid_and_usage_never_fakes_zero() -> None:
    assert validate_direct_visual(_visual_payload()) == []
    payload = _visual_payload()
    payload["usage"] = {"input_tokens": 0, "output_tokens": 0}
    assert "DIRECT_VISUAL_USAGE_UNKNOWN" in validate_direct_visual(payload)
    for value in (None, {}, {"input_tokens": 0, "output_tokens": 0},
                  {"input_tokens": 0, "output_tokens": 0, "usage_available": False},
                  {"input_tokens": 2}):
        assert normalize_usage(value) == {"input_tokens": None, "output_tokens": None, "usage_available": False}
    assert normalize_usage({"input_tokens": 0, "output_tokens": 0, "usage_available": True}) == {
        "input_tokens": 0, "output_tokens": 0, "usage_available": True,
    }


def test_zero_token_command_starts_and_exits_without_network_kill(tmp_path: Path) -> None:
    attempt = tmp_path / "zero-token"
    output = attempt / "synthetic-output.json"
    result = run_controlled_process(
        ROOT,
        [sys.executable, "-c", "import json,os; from pathlib import Path; "
         "Path(os.environ['PARITY_TEST_OUT']).write_text(json.dumps({'started': True}))"],
        attempt, _caps(), extra_env={"PARITY_TEST_OUT": os.fspath(output)},
        zero_model_expected=True, late_settle_s=0.01,
    )
    assert result["status"] == "COMPLETED", result
    assert result["popen_start_new_session"] is True
    assert result["http"]["used"] == result["http"]["denied"] == 0
    assert result["usage"]["input_tokens"] == result["usage"]["output_tokens"] == 0
    assert result["actual_decode_seconds"] is None
    assert result["termination"]["process_group_terminated"] is True
    assert json.loads(output.read_text())["started"] is True


def _pid_running(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def test_late_fake_ffmpeg_group_is_killed_at_wall_and_partial_cost_survives(tmp_path: Path) -> None:
    attempt = tmp_path / "late-crop"
    child_code = (
        "import os,signal,time; from pathlib import Path; out=Path(os.environ['PARITY_TEST_OUT']); "
        "signal.signal(signal.SIGTERM, signal.SIG_IGN); "
        "(out/'fake_ffmpeg.pid').write_text(str(os.getpid())); "
        "(out/'partial.mp4').write_bytes(b'synthetic-partial-mp4'); "
        "(out/'child.ready').write_text('ready');\nwhile True: time.sleep(0.02)"
    )
    parent_code = (
        "import os,signal,subprocess,sys,time; from pathlib import Path; "
        "out=Path(os.environ['PARITY_TEST_OUT']); signal.signal(signal.SIGTERM, signal.SIG_IGN); "
        "time.sleep(0.35); "
        f"child=subprocess.Popen([sys.executable, '-c', {child_code!r}]); "
        "(out/'parent.ready').write_text(str(child.pid));\nwhile True: time.sleep(0.02)"
    )
    result = run_controlled_process(
        ROOT, [sys.executable, "-c", parent_code], attempt,
        _caps(wall=0.75), extra_env={"PARITY_TEST_OUT": os.fspath(attempt)},
        poll_interval_s=0.01, terminate_grace_s=0.02, late_settle_s=0.08,
    )
    assert result["reason"] == "WALL_DEADLINE_EXCEEDED", result
    assert result["termination"]["sigkill_sent"] is True
    assert result["termination"]["process_group_terminated"] is True
    assert result["partial_cost_preserved"] is True and result["actual_storage_bytes"] > 0
    assert result["actual_cpu_seconds"] >= 0 and (attempt / "partial.mp4").is_file()
    child_pid = int((attempt / "fake_ffmpeg.pid").read_text())
    deadline = time.monotonic() + 1.0
    while _pid_running(child_pid) and time.monotonic() < deadline:
        time.sleep(0.02)
    assert not _pid_running(child_pid) and not _pid_running(result["pid"])


def test_storage_circuit_breaker_kills_and_keeps_partial_output(tmp_path: Path) -> None:
    attempt = tmp_path / "storage-cap"
    code = (
        "import os,signal,time; from pathlib import Path; signal.signal(signal.SIGTERM, signal.SIG_IGN); "
        "out=Path(os.environ['PARITY_TEST_OUT']); (out/'partial.bin').write_bytes(b'x'*262144); "
        "(out/'writer.ready').write_text(str(os.getpid()));\nwhile True: time.sleep(0.02)"
    )
    result = run_controlled_process(
        ROOT, [sys.executable, "-c", code], attempt,
        _caps(storage=16_384), extra_env={"PARITY_TEST_OUT": os.fspath(attempt)},
        poll_interval_s=0.01, terminate_grace_s=0.02, late_settle_s=0.02,
    )
    assert result["reason"] == "STORAGE_CAP_EXCEEDED", result
    assert result["actual_storage_bytes"] > 16_384
    assert (attempt / "partial.bin").stat().st_size == 262144
    assert result["termination"]["process_group_terminated"] is True
    assert result["overshoot"]["storage"] is True


def test_attempt_dir_is_never_reused(tmp_path: Path) -> None:
    attempt = tmp_path / "already-there"
    attempt.mkdir()
    with pytest.raises(RunnerError) as exc:
        run_controlled_process(ROOT, [sys.executable, "-c", "pass"], attempt, _caps())
    assert _error_code(exc) == "ATTEMPT_DIR_ALREADY_EXISTS"


def test_initial_storage_cap_is_checked_before_popen(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr("scripts.parity_runner.process.directory_size", lambda _path: 2)
    with pytest.raises(RunnerError) as exc:
        run_controlled_process(ROOT, [sys.executable, "-c", "raise AssertionError('must not start')"],
                               tmp_path / "initial-storage-cap", _caps(storage=1))
    assert _error_code(exc) == "STORAGE_CAP_EXCEEDED"


def test_second_compat_requests_and_httpx_sync_async_are_counted(tmp_path: Path) -> None:
    attempt = tmp_path / "network-counter"
    child = r'''
import asyncio, json, os
from pathlib import Path
import requests, httpx, httpx2
out = Path(os.environ["PARITY_TEST_OUT"])
counts = {"httpx2_sync": 0, "requests": 0, "httpx2_async": 0, "httpx_sync": 0}
def handler2(request):
    counts["httpx2_sync"] += 1
    return httpx2.Response(400 if counts["httpx2_sync"] == 1 else 200, json={"synthetic": True})
client2 = httpx2.Client(transport=httpx2.MockTransport(handler2))
client2.post("http://synthetic.invalid/v1", json={"not": "persisted"})
client2.post("http://synthetic.invalid/v1", json={"not": "persisted"})
class FakeAdapter(requests.adapters.BaseAdapter):
    def send(self, request, **kwargs):
        counts["requests"] += 1
        response = requests.Response()
        response.status_code = 200
        response._content = b'{"synthetic":true}'
        response.request = request
        response.url = request.url
        return response
    def close(self): return None
session = requests.Session()
session.mount("http://", FakeAdapter())
session.post("http://synthetic.invalid/v1", json={"not": "persisted"})
async def async_send():
    def async_handler(request):
        counts["httpx2_async"] += 1
        return httpx2.Response(200, json={"synthetic": True})
    async with httpx2.AsyncClient(transport=httpx2.MockTransport(async_handler)) as client:
        await client.post("http://synthetic.invalid/v1", json={"not": "persisted"})
asyncio.run(async_send())
def handler(request):
    counts["httpx_sync"] += 1
    return httpx.Response(200, json={"synthetic": True})
with httpx.Client(transport=httpx.MockTransport(handler)) as client:
    client.post("http://synthetic.invalid/v1", json={"not": "persisted"})
try:
    client2.post("http://synthetic.invalid/v1", json={"denied": "before-transport"})
except RuntimeError:
    counts["denied"] = True
(out / "counters.json").write_text(json.dumps(counts))
client2.close()
'''
    result = run_controlled_process(
        ROOT, [sys.executable, "-c", child], attempt, _caps(wall=5.0, http=5),
        extra_env={"PARITY_TEST_OUT": os.fspath(attempt)}, poll_interval_s=0.01, late_settle_s=0.02,
    )
    counters = json.loads((attempt / "counters.json").read_text())
    assert counters == {"httpx2_sync": 2, "requests": 1, "httpx2_async": 1, "httpx_sync": 1, "denied": True}
    assert result["http"]["used"] == 5 and result["http"]["denied"] == 1
    assert result["reason"] == "NETWORK_CAP_DENIED"
    sources = result["http"]["by_source"]
    assert sources["httpx2.Client.send"] == 2 and sources["httpx2.AsyncClient.send"] == 1
    assert sources["httpx.Client.send"] == 1 and sources["requests.Session.post"] == 1
    assert result["usage"] == {"input_tokens": None, "output_tokens": None, "usage_available": False}


def test_zero_http_cap_denies_first_send_before_fake_transport(tmp_path: Path) -> None:
    attempt = tmp_path / "zero-http-cap"
    child = r'''
import json, os
from pathlib import Path
import httpx2
out = Path(os.environ["PARITY_TEST_OUT"])
called = []
def handler(request):
    called.append(True)
    return httpx2.Response(200)
try:
    with httpx2.Client(transport=httpx2.MockTransport(handler)) as client:
        client.post("http://synthetic.invalid")
except RuntimeError:
    pass
(out / "called.json").write_text(json.dumps(called))
'''
    result = run_controlled_process(
        ROOT, [sys.executable, "-c", child], attempt, _caps(wall=3.0),
        extra_env={"PARITY_TEST_OUT": os.fspath(attempt)}, late_settle_s=0.01,
    )
    assert json.loads((attempt / "called.json").read_text()) == []
    assert result["http"]["used"] == 0 and result["http"]["denied"] == 1
    assert result["reason"] == "NETWORK_CAP_DENIED"


def test_child_json_reset_cannot_lower_parent_used(tmp_path: Path) -> None:
    attempt = tmp_path / "parent-ledger-json-reset"
    child = r'''
import json, os
from pathlib import Path
import httpx2
out = Path(os.environ["PARITY_TEST_OUT"])
runner = out / ".runner"
runner.mkdir(exist_ok=True)
handled = []
def handler(request):
    handled.append(True)
    return httpx2.Response(200)
def reset_fake_ledger():
    (runner / "network.json").write_text(json.dumps({
        "schema_version": "043-parity-network-counter@1",
        "cap": 999999, "used": 0, "denied": 0, "seq": 0,
        "by_source": {}, "denied_by_source": {},
    }))
reset_fake_ledger()
with httpx2.Client(transport=httpx2.MockTransport(handler)) as client:
    client.post("http://synthetic.invalid/first")
    (runner / "network.json").unlink()
    client.post("http://synthetic.invalid/compat-second")
    (runner / "network.json").write_text("")
    reset_fake_ledger()
    try:
        client.post("http://synthetic.invalid/third-must-deny")
    except RuntimeError:
        pass
reset_fake_ledger()
(out / "handled.json").write_text(json.dumps(handled))
'''
    result = run_controlled_process(
        ROOT, [sys.executable, "-c", child], attempt, _caps(wall=4.0, http=2),
        extra_env={"PARITY_TEST_OUT": os.fspath(attempt)}, late_settle_s=0.01,
    )
    assert json.loads((attempt / "handled.json").read_text()) == [True, True]
    fake = json.loads((attempt / ".runner/network.json").read_text())
    assert fake["used"] == 0 and fake["cap"] == 999999
    state = result["http"]
    assert state["authority"] == "parent_memory_append_only_unix_socket"
    assert state["used"] == 2 and state["denied"] == 1 and state["seq"] == 3
    assert sum(state["by_source"].values()) == state["used"]
    assert sum(state["denied_by_source"].values()) == state["denied"]
    assert state["invariants_valid"] is True
    assert [event["writer_seq"] for event in state["events"]] == [1, 2, 3]
    assert all(event["run_id"] == attempt.name and event["nonce_verified"] is True for event in state["events"])
    assert result["reason"] == "NETWORK_CAP_DENIED"


def test_forged_nonce_and_replayed_writer_sequence_do_not_append_usage(tmp_path: Path) -> None:
    attempt = tmp_path / "parent-ledger-forgery"
    child = r'''
import json, os
from pathlib import Path
import httpx2
import sitecustomize as guard
out = Path(os.environ["PARITY_TEST_OUT"])
with httpx2.Client(transport=httpx2.MockTransport(lambda request: httpx2.Response(200))) as client:
    client.post("http://synthetic.invalid/authorized")
writer = guard._writer
forged = guard._request({"run_id": os.environ["PANOPTES_PARITY_RUN_ID"], "nonce": "forged-nonce",
                         "seq_hint": 1, "source": "httpx2.Client.send"})
stale = guard._request({"run_id": os.environ["PANOPTES_PARITY_RUN_ID"], "nonce": writer["nonce"],
                        "seq_hint": 1, "source": "httpx2.Client.send"})
bad_registration = guard._request({"run_id": os.environ["PANOPTES_PARITY_RUN_ID"], "nonce": "forged-master",
                                   "seq_hint": 0, "source": "httpx2.Client.send"})
def raw_request(payload):
    import socket
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
        connection.connect(os.environ["PANOPTES_PARITY_NETWORK_SOCKET"])
        connection.sendall((json.dumps(payload) + "\n").encode("utf-8"))
        return json.loads(connection.recv(4096).decode("utf-8"))
wrong_run = raw_request({"run_id": "forged-run-id", "nonce": writer["nonce"],
                         "seq_hint": 2, "source": "httpx2.Client.send"})
(out / "responses.json").write_text(json.dumps([forged, stale, bad_registration, wrong_run]))
'''
    result = run_controlled_process(
        ROOT, [sys.executable, "-c", child], attempt, _caps(wall=4.0, http=1),
        extra_env={"PARITY_TEST_OUT": os.fspath(attempt)}, late_settle_s=0.01,
    )
    responses = json.loads((attempt / "responses.json").read_text())
    assert [item["error"] for item in responses] == [
        "WRITER_NONCE_DENIED", "WRITER_SEQUENCE_DENIED", "REGISTRATION_NONCE_DENIED", "REQUEST_IDENTITY_DENIED"]
    state = result["http"]
    assert state["used"] == 1 and state["denied"] == 0 and state["seq"] == 1
    assert state["protocol_denied"] == 4 and len(state["events"]) == 1
    assert state["events"][0]["writer_seq"] == 1 and state["writer_count"] == 1
    assert result["reason"] == "NETWORK_PROTOCOL_DENIED"


def test_deleted_parent_socket_fails_closed_without_lowering_used(tmp_path: Path) -> None:
    attempt = tmp_path / "parent-channel-deleted"
    child = r'''
import json, os
from pathlib import Path
import httpx2
out = Path(os.environ["PARITY_TEST_OUT"])
handled = []
def handler(request):
    handled.append(True)
    return httpx2.Response(200)
with httpx2.Client(transport=httpx2.MockTransport(handler)) as client:
    client.post("http://synthetic.invalid/authorized")
    os.unlink(os.environ["PANOPTES_PARITY_NETWORK_SOCKET"])
    try:
        client.post("http://synthetic.invalid/must-not-reach-transport")
    except RuntimeError:
        pass
(out / "handled.json").write_text(json.dumps(handled))
'''
    result = run_controlled_process(
        ROOT, [sys.executable, "-c", child], attempt, _caps(wall=4.0, http=2),
        extra_env={"PARITY_TEST_OUT": os.fspath(attempt)}, late_settle_s=0.01,
    )
    assert json.loads((attempt / "handled.json").read_text()) == [True]
    assert result["http"]["used"] == 1 and result["http"]["seq"] == 1
    assert result["http"]["channel_intact"] is False and result["reason"] == "NETWORK_CHANNEL_TAMPERED"


def test_concurrent_sends_cannot_overshoot_or_corrupt_parent_ledger(tmp_path: Path) -> None:
    attempt = tmp_path / "parent-ledger-concurrent"
    child = r'''
import concurrent.futures, json, os
from pathlib import Path
import httpx2
out = Path(os.environ["PARITY_TEST_OUT"])
handled = []
def handler(request):
    handled.append(True)
    return httpx2.Response(200)
def worker(_index):
    try:
        with httpx2.Client(transport=httpx2.MockTransport(handler)) as client:
            client.post("http://synthetic.invalid/concurrent")
        return "allow"
    except RuntimeError:
        return "deny"
with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
    outcomes = list(pool.map(worker, range(8)))
(out / "outcomes.json").write_text(json.dumps({"handled": handled, "outcomes": outcomes}))
'''
    result = run_controlled_process(
        ROOT, [sys.executable, "-c", child], attempt, _caps(wall=5.0, http=4),
        extra_env={"PARITY_TEST_OUT": os.fspath(attempt)}, late_settle_s=0.01,
    )
    observed = json.loads((attempt / "outcomes.json").read_text())
    assert len(observed["handled"]) == 4
    assert observed["outcomes"].count("allow") == observed["outcomes"].count("deny") == 4
    state = result["http"]
    assert state["used"] == 4 and state["denied"] == 4 and state["seq"] == 8
    assert sum(state["by_source"].values()) == 4 and sum(state["denied_by_source"].values()) == 4
    assert state["protocol_denied"] == 0
    assert [event["seq"] for event in state["events"]] == list(range(1, 9))
    assert [event["writer_seq"] for event in state["events"]] == list(range(1, 9))
    assert state["invariants_valid"] is True


def test_parent_rejects_concurrent_replay_of_same_nonce_even_without_child_lock(tmp_path: Path) -> None:
    import concurrent.futures
    import socket
    import threading
    attempt = tmp_path / "parent-direct-race"
    attempt.mkdir()
    authorizer = NetworkAuthorizer(attempt, 20, attempt.name)
    authorizer.start()

    def rpc(payload: dict) -> dict:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
            connection.connect(os.fspath(authorizer.socket_path))
            connection.sendall((json.dumps(payload) + "\n").encode())
            data = bytearray()
            while not data.endswith(b"\n"):
                chunk = connection.recv(1024)
                if not chunk:
                    break
                data.extend(chunk)
        return json.loads(bytes(data).decode())

    try:
        registered = rpc({"run_id": attempt.name, "nonce": authorizer.master_nonce,
                          "seq_hint": 0, "source": "httpx2.Client.send"})
        payload = {"run_id": attempt.name, "nonce": registered["nonce"],
                   "seq_hint": 1, "source": "httpx2.Client.send"}
        barrier = threading.Barrier(8)
        def replay(_index: int) -> dict:
            barrier.wait()
            return rpc(payload)
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            responses = list(pool.map(replay, range(8)))
    finally:
        state = authorizer.close()
    assert sum(response["allow"] is True for response in responses) == 1
    assert state["used"] == 1 and state["denied"] == 0 and state["seq"] == 1
    assert state["protocol_denied"] == 7 and len(state["events"]) == 1
    assert state["events"][0]["writer_seq"] == 1 and state["invariants_valid"] is True


def test_unified_argument_construction_and_fail_closed_execution() -> None:
    documents = _documents()
    invocation = build_unified_invocation(
        _unified_unit(documents), tenant_id="t_synthetic", user_id="u_synthetic",
        profile_id="p_synthetic", video_id="v_synthetic", conversation_id="c_synthetic")
    assert invocation.run_kwargs["history"] is None and invocation.run_kwargs["timeout_s"] == 130
    assert invocation.run_kwargs["tool_execution_policy"]["require_direct_visual"] is True
    assert invocation.settings_overrides["agent_max_iterations"] == 5
    assert invocation.settings_overrides["agent_evidence_frames_max"] == 12
    assert invocation.tool_defaults["crop_window"]["model_calls"] == 0
    sanitized = invocation.sanitized()
    assert sanitized["entrypoint"] == "PanoptesAgentRuntime.run"
    assert sanitized["answer_with_fallback"] is False and sanitized["second_turn"] is False
    assert _unified_unit(documents)["execution"]["parameters"]["user_prompt"] not in json.dumps(sanitized)
    class MustNotRun:
        def run(self, *args, **kwargs):
            raise AssertionError("ReAct must not run")
    with pytest.raises(RunnerError) as exc:
        execute_unified_invocation(MustNotRun(), object(), object(), object(), invocation)
    assert _error_code(exc) == "UNIFIED_ENFORCEMENT_BLOCKED"
    with pytest.raises(RunnerError) as exc:
        execute_unified_invocation(MustNotRun(), object(), object(), object(), invocation,
                                   full_enforcement_ready=True)
    assert _error_code(exc) == "UNIFIED_ENFORCEMENT_BLOCKED"


def test_unified_tool_whitelist_and_repeat_are_denied() -> None:
    documents = _documents()
    policy = build_tool_execution_policy(_unified_unit(documents))
    counts = {}
    assert record_tool_invocation(policy, counts, "inspect_video_window") == 1
    with pytest.raises(RunnerError) as exc:
        record_tool_invocation(policy, counts, "inspect_video_window")
    assert _error_code(exc) == "CAP_RESERVATION_DENIED"
    with pytest.raises(RunnerError) as exc:
        record_tool_invocation(policy, counts, "read_frame_text")
    assert _error_code(exc) == "TOOL_NOT_ALLOWED"
    assert counts == {"inspect_video_window": 1}


@pytest.mark.parametrize("field,value", [
    ("characters_total", 0), ("relations_total", 0), ("relations_with_evidence", 1),
    ("acts_total", 0), ("orphan_act_id", 1), ("relation_evidence_files_present", False),
])
def test_film_missing_structure_or_evidence_cannot_pass(field: str, value) -> None:
    facts = _film_facts()
    facts[field] = value
    assert validate_film_structure(facts)
    assert validate_film_structure(_film_facts()) == []
