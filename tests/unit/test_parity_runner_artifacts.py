"""Synthetic artifact, flow A/B, parity and gateway-attestation tests."""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from scripts.parity_runner.artifacts import (
    DIMENSIONS,
    build_artifact_manifest,
    collect_nine_dimension_record,
    compare_flow_ledgers,
    compare_nine_dimensions,
    required_artifacts,
    validate_artifact_manifest,
)
from scripts.parity_runner.common import RunnerError, canonical_sha256
from scripts.parity_runner.gateway import (
    build_gateway_attestation,
    gateway_fingerprint,
    validate_gateway_attestation,
)

UNITS = [
    "traffic", "flow_stats", "zone", "rail", "superpod_video",
    "superpod_image", "film_build", "unified_dialogue",
]
OWNER = {
    "run_id": "run_synthetic", "unit_id": "traffic", "attempt_id": "attempt_synthetic",
    "tenant_id": "t_synthetic", "user_id": "u_synthetic",
}


def _write_kind(path: Path, kind: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if kind == "json":
        path.write_text(json.dumps({"synthetic": True}), encoding="utf-8")
    elif kind == "jsonl":
        path.write_text('{"synthetic":true}\n', encoding="utf-8")
    elif kind == "jpg":
        path.write_bytes(b"\xff\xd8\xff\xe0synthetic")
    elif kind == "mp4":
        path.write_bytes(b"\x00\x00\x00\x18ftypisom\x00\x00\x00\x00synthetic")
    elif kind == "sqlite":
        path.write_bytes(b"SQLite format 3\x00" + b"\x00" * 32)
    else:
        path.write_text("synthetic text\n", encoding="utf-8")


def _make_unit(tmp_path: Path, unit_id: str):
    attempt = tmp_path / unit_id
    owner = dict(OWNER, unit_id=unit_id, attempt_id=f"{unit_id}-attempt")
    for relative, kind in required_artifacts(unit_id).items():
        _write_kind(attempt / relative, kind)
    (attempt / ".runner/ownership.json").write_text(json.dumps(owner), encoding="utf-8")
    manifest = build_artifact_manifest(
        unit_id, attempt, run_id=owner["run_id"], attempt_id=owner["attempt_id"],
        tenant_id=owner["tenant_id"], user_id=owner["user_id"])
    return attempt, owner, manifest


@pytest.mark.parametrize("unit_id", UNITS)
def test_all_eight_artifact_manifests_validate_synthetic_files(tmp_path: Path, unit_id: str) -> None:
    attempt, _owner, manifest = _make_unit(tmp_path, unit_id)
    assert validate_artifact_manifest(manifest, attempt) == []
    assert manifest["container_validation_only"] is True


def test_artifact_manifest_tamper_delete_sha_and_owner_are_rejected(tmp_path: Path) -> None:
    attempt, _owner, manifest = _make_unit(tmp_path, "traffic")
    tampered = copy.deepcopy(manifest)
    tampered["artifacts"][0]["sha256"] = "0" * 64
    assert "ARTIFACT_MANIFEST_TAMPERED" in validate_artifact_manifest(tampered, attempt)

    deleted = tmp_path / "deleted"
    import shutil
    shutil.copytree(attempt, deleted)
    (deleted / "artifacts/events.json").unlink()
    assert any(item.startswith("ARTIFACT_MISSING") for item in validate_artifact_manifest(manifest, deleted))

    changed = tmp_path / "changed"
    shutil.copytree(attempt, changed)
    (changed / "artifacts/events.json").write_text('{"changed":true}', encoding="utf-8")
    assert "ARTIFACT_SHA:artifacts/events.json" in validate_artifact_manifest(manifest, changed)

    wrong_owner = tmp_path / "wrong-owner"
    shutil.copytree(attempt, wrong_owner)
    owner = dict(OWNER)
    owner["tenant_id"] = "t_other"
    (wrong_owner / ".runner/ownership.json").write_text(json.dumps(owner), encoding="utf-8")
    assert "ARTIFACT_OWNER_MISMATCH" in validate_artifact_manifest(manifest, wrong_owner)


def test_artifact_external_owner_attestation_cannot_be_changed_in_both_files(tmp_path: Path) -> None:
    attempt, owner, _manifest = _make_unit(tmp_path, "traffic")
    attacker = dict(owner, tenant_id="t_attacker")
    (attempt / ".runner/ownership.json").write_text(json.dumps(attacker), encoding="utf-8")
    forged = build_artifact_manifest(
        "traffic", attempt, run_id=attacker["run_id"], attempt_id=attacker["attempt_id"],
        tenant_id=attacker["tenant_id"], user_id=attacker["user_id"])
    assert validate_artifact_manifest(forged, attempt) == []
    assert "ARTIFACT_OWNER_ATTESTATION_MISMATCH" in validate_artifact_manifest(
        forged, attempt, expected_owner=owner)


def test_flow_ab_normalizes_only_volatile_fields_and_detects_content_change(tmp_path: Path) -> None:
    base = {
        "schema_version": "flow-ledger@test",
        "video_sha256": "a" * 64,
        "tracks": [{"track_id": 1, "class": "car", "points": [[1.0, 2.0]]}],
        "summary": {"tracks": 1},
        "attempt_id": "flow-stats-current-a",
        "wall_seconds": 1.0,
        "output_dir": "/a",
    }
    other = copy.deepcopy(base)
    other.update(attempt_id="flow-stats-current-b-deterministic-rerun", wall_seconds=99.0, output_dir="/b")
    a = tmp_path / "a.json"
    b = tmp_path / "b.json"
    a.write_text(json.dumps(base), encoding="utf-8")
    b.write_text(json.dumps(other), encoding="utf-8")
    assert compare_flow_ledgers(a, b)["equal"] is True
    other["tracks"][0]["points"].append([3.0, 4.0])
    b.write_text(json.dumps(other), encoding="utf-8")
    result = compare_flow_ledgers(a, b)
    assert result["equal"] is False
    assert "tracks[0].points" in result["differences"]


def _parity_record() -> dict:
    record = {name: {"synthetic": name} for name in DIMENSIONS}
    record["actual_executed_tool_events"] = [{"name": "scan", "status": "executed"}]
    record["model_calls_input_output_tokens_cpu_decode_storage_with_unknown_null"] = {
        "usage_available": False, "input_tokens": None, "output_tokens": None,
        "cpu_seconds": 1.25, "decode_seconds": None,
    }
    return record


def test_nine_dimension_collection_and_unknown_null_parity(tmp_path: Path) -> None:
    record = _parity_record()
    root = tmp_path / ".parity"
    root.mkdir()
    for name, value in record.items():
        (root / f"{name}.json").write_text(json.dumps(value), encoding="utf-8")
    collected = collect_nine_dimension_record(tmp_path)
    assert collected == record
    result = compare_nine_dimensions(record, collected)
    assert result["valid"] is True
    assert set(result["dimensions"]) == set(DIMENSIONS)


def test_nine_dimension_rejects_planned_missing_and_unknown_zero(tmp_path: Path) -> None:
    planned = _parity_record()
    planned["actual_executed_tool_events"] = [{"name": "scan", "status": "planned"}]
    assert "PLANNED_EVENT_COUNTED_AS_EXECUTED" in compare_nine_dimensions(_parity_record(), planned)["errors"]
    zero = _parity_record()
    zero["model_calls_input_output_tokens_cpu_decode_storage_with_unknown_null"]["input_tokens"] = 0
    result = compare_nine_dimensions(_parity_record(), zero)
    assert result["valid"] is False
    assert any("UNKNOWN_MASQUERADING" in item for item in result["errors"])
    invalid_available = _parity_record()
    invalid_available["model_calls_input_output_tokens_cpu_decode_storage_with_unknown_null"].update(
        usage_available=True, input_tokens=None)
    assert any("AVAILABLE_USAGE_INVALID" in item for item in compare_nine_dimensions(
        _parity_record(), invalid_available)["errors"])
    missing = _parity_record()
    del missing[DIMENSIONS[0]]
    assert "NINE_DIMENSION_SET_MISMATCH" in compare_nine_dimensions(_parity_record(), missing)["errors"]
    with pytest.raises(RunnerError):
        collect_nine_dimension_record(tmp_path)


def _public_profile():
    return {
        "profile_id": "p_synthetic", "tenant_id": "t_synthetic", "user_id": "u_synthetic",
        "enabled": True, "vision": True, "fast_model": "fast-synthetic",
        "strong_model": "strong-synthetic", "source": "synthetic-public",
        "base_url_sha256": "a" * 64, "verify_ssl": True,
    }


def _public_gateway():
    return {
        "base_url_sha256": "a" * 64, "provider": "synthetic-provider",
        "api_style": "openai-compatible", "tls_sha256": "b" * 64,
        "endpoint_class": "controlled-test-double",
    }


def _models():
    return {
        "semantic_fast": ["fast-synthetic"],
        "semantic_strong": ["strong-synthetic"],
        "local_measurement": ["local-synthetic"],
    }


def _attestation(**overrides):
    profile = _public_profile()
    gateway = _public_gateway()
    values = {
        "profile": profile, "gateway": gateway, "model_ids": _models(),
        "nonce": "nonce-synthetic", "issued_at": 100, "expires_at": 200,
    }
    values.update(overrides)
    return build_gateway_attestation(**values)


def _validate(attestation, **overrides):
    values = {
        "attestation": attestation,
        "tenant_id": "t_synthetic", "user_id": "u_synthetic", "profile_id": "p_synthetic",
        "expected_nonce": "nonce-synthetic", "allowed_model_ids": _models(),
        "expected_gateway_fingerprint": gateway_fingerprint(_public_gateway()),
        "current_profile": _public_profile(), "current_gateway": _public_gateway(), "now": 150,
    }
    values.update(overrides)
    return validate_gateway_attestation(**values)


def test_gateway_attestation_validates_current_public_profile_and_gateway() -> None:
    result = _validate(_attestation())
    assert result["attestation_valid"] is True
    assert result["current_gateway_independently_verified"] is True
    assert result["external_gateway_execution_evidence_required"] is False


def test_gateway_attestation_tamper_expiry_nonce_model_and_secret_rejected() -> None:
    tampered = _attestation()
    tampered["model_ids"]["semantic_fast"] = ["not-allowed"]
    with pytest.raises(RunnerError) as exc:
        _validate(tampered)
    assert exc.value.code == "ATTESTATION_HASH_MISMATCH"
    with pytest.raises(RunnerError) as exc:
        _validate(_attestation(expires_at=150))
    assert exc.value.code == "ATTESTATION_EXPIRED_OR_INVALID_TIME"
    with pytest.raises(RunnerError) as exc:
        _validate(_attestation(), expected_nonce="wrong-nonce")
    assert exc.value.code == "ATTESTATION_NONCE_MISMATCH"
    with pytest.raises(RunnerError) as exc:
        _validate(_attestation(model_ids=dict(_models(), semantic_fast=["not-allowed"])))
    assert exc.value.code == "ATTESTATION_MODEL_NOT_ALLOWED"
    secret = _attestation()
    secret["api_key"] = "must-not-be-accepted"
    with pytest.raises(RunnerError) as exc:
        _validate(secret)
    assert exc.value.code == "ATTESTATION_SHAPE_INVALID"


def test_gateway_attestation_current_mismatch_and_external_pending() -> None:
    wrong_profile = _public_profile()
    wrong_profile["enabled"] = False
    with pytest.raises(RunnerError) as exc:
        _validate(_attestation(), current_profile=wrong_profile)
    assert exc.value.code == "PROFILE_FINGERPRINT_MISMATCH"
    wrong_model_profile = _public_profile()
    wrong_model_profile["fast_model"] = "different-fast"
    with pytest.raises(RunnerError) as exc:
        _validate(_attestation(), current_profile=wrong_model_profile)
    assert exc.value.code == "ATTESTATION_PROFILE_MODEL_MISMATCH"
    result = _validate(_attestation(), current_profile=None, current_gateway=None)
    assert result["current_gateway_independently_verified"] is False
    assert result["external_gateway_execution_evidence_required"] is True
    other_owner = _attestation()
    other_owner["profile"]["tenant_id"] = "t_other"
    other_owner["attestation_sha256"] = canonical_sha256(
        {key: value for key, value in other_owner.items() if key != "attestation_sha256"})
    with pytest.raises(RunnerError) as exc:
        _validate(other_owner)
    assert exc.value.code == "ATTESTATION_OWNER_MISMATCH"
