from __future__ import annotations

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from panoptes.eval.benchmark.runner import BenchmarkPreflightError, _MemoryS3, run_vlx
from panoptes.eval.benchmark.external_config import ExternalConfig
from panoptes.eval.investigation.run import cost_estimate_digest, run_fingerprint
from scripts.eval_benchmark import main

ROOT = Path(__file__).resolve().parents[3]
STREAMS = ROOT / "tests/fixtures/benchmark/vlx_sse_streams.json"
L0 = json.loads((ROOT / "tests/fixtures/benchmark/l0_attestations.json").read_text())


def test_fake_vlx_cli_writes_sanitized_answer_manifest_and_reports(tmp_path: Path) -> None:
    assert main(["vlx-run", "--input", str(STREAMS), "--out", str(tmp_path)]) == 0
    manifest = json.loads((tmp_path / "external-call.json").read_text())
    assert manifest["status"] == "completed"
    assert manifest["egress_grant"]["status"] == "deleted"
    assert manifest["sse_stats"]["done_seen"] is True
    assert manifest["sse_stats"]["reasoning_chars_discarded"] > 0
    assert manifest["answer_artifact_ref"]
    serialized = json.dumps(manifest)
    assert "X-Amz-Signature" not in serialized
    assert "synthetic-no-real-credential" not in serialized
    assert "synthetic hidden scratch" not in serialized
    answer = json.loads((tmp_path / "answer.json").read_text())
    assert answer["text"] == "A synthetic answer."
    assert "synthetic hidden scratch" not in answer["text"]
    assert (tmp_path / "report.zh.md").is_file()
    assert (tmp_path / "report.en.md").is_file()


def test_real_mode_without_endpoint_is_blocked_before_any_request(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("OM_API_ENDPOINT", raising=False)
    monkeypatch.delenv("OM_API_KEY", raising=False)
    code = main(["vlx-run", "--real", "--input", str(STREAMS), "--out", str(tmp_path)])
    assert code == 2
    assert not (tmp_path / "external-call.json").exists()


def real_input(tmp_path: Path, *, with_l0: bool = True) -> Path:
    media_root = tmp_path / "media"
    media_root.mkdir()
    media = b"real input synthetic media"
    source = media_root / "case.mp4"
    source.write_bytes(media)
    source_hash = hashlib.sha256(media).hexdigest()
    attestation = dict(L0["valid"]) if with_l0 else None
    if attestation is not None:
        attestation["source_content_sha256"] = source_hash
        attestation["duration_s"] = 12.0
    document = {
        "cases": [{
            "external_attempt_id": "vlx_case_1",
            "case_id": "case_1",
            "tenant_id": "tenant",
            "user_id": "user",
            "task_id": "task_1",
            "question": "What happens?",
            "source_path": str(source),
            "source_content_sha256": source_hash,
            "duration_s": 12.0,
            "media_approval_ref": "synthetic_approval_ref",
            "l0_attestation": attestation,
        }],
    }
    path = tmp_path / "real-input.json"
    path.write_text(json.dumps(document, ensure_ascii=False))
    return path


def real_env(tmp_path: Path) -> dict[str, str]:
    return {
        "OM_API_ENDPOINT": "https://api.example.com",
        "OM_API_KEY": "synthetic-no-real-credential",
        "PANOPTES_S3_ENDPOINT": "https://s3.example.com",
        "PANOPTES_S3_BUCKET": "offline",
        "PANOPTES_S3_ACCESS_KEY": "synthetic-access",
        "PANOPTES_S3_SECRET_KEY": "synthetic-secret",
        "PANOPTES_BENCHMARK_MEDIA_ROOT": str(tmp_path / "media"),
    }


def settings() -> SimpleNamespace:
    return SimpleNamespace(
        model_url_allowed_hosts="api.example.com,s3.example.com",
        allow_insecure_model_urls=False,
        allow_local_model_urls=False,
    )


def test_missing_cost_approval_is_a_typed_preflight_block(tmp_path: Path) -> None:
    with pytest.raises(BenchmarkPreflightError, match="cost_approval_missing"):
        run_vlx(
            real_input(tmp_path), tmp_path / "out", real=True,
            environ=real_env(tmp_path), settings=settings(),
        )


def test_missing_l0_is_blocked_before_cost_or_media_side_effects(tmp_path: Path) -> None:
    with pytest.raises(BenchmarkPreflightError, match="l0"):
        run_vlx(
            real_input(tmp_path, with_l0=False), tmp_path / "out", real=True,
            environ=real_env(tmp_path), settings=settings(),
        )


def write_valid_approval(tmp_path: Path) -> Path:
    config_hash = run_fingerprint({
        "schema_version": "044-real-benchmark@1",
        "endpoint_fingerprint": ExternalConfig(
            endpoint="https://api.example.com", api_key="synthetic-no-real-credential",
        ).endpoint_fingerprint,
        "case_ids": ["case_1"],
    })
    estimate = {
        "config_hash": config_hash,
        "amount": 1.0,
        "balance": 10.0,
        "price_input_per_token": 0.001,
        "price_output_per_token": 0.001,
        "currency": "CRD",
    }
    approval = {
        "config_hash": config_hash,
        "approved": True,
        "cost_approval_ref": "synthetic_cost_approval",
        "cost_estimate_hash": cost_estimate_digest(estimate),
    }
    path = tmp_path / "approval.json"
    path.write_text(json.dumps({"cost_estimate": estimate, "cost_approval": approval}))
    return path


def test_missing_media_root_is_blocked_before_external_side_effects(tmp_path: Path) -> None:
    env = real_env(tmp_path)
    env.pop("PANOPTES_BENCHMARK_MEDIA_ROOT")
    with pytest.raises(BenchmarkPreflightError, match="media_root_missing"):
        run_vlx(
            real_input(tmp_path), tmp_path / "out", real=True,
            cost_approval=write_valid_approval(tmp_path), environ=env, settings=settings(),
        )


def test_missing_s3_credentials_are_a_preflight_block(tmp_path: Path) -> None:
    env = real_env(tmp_path)
    env.pop("PANOPTES_S3_SECRET_KEY")
    with pytest.raises(BenchmarkPreflightError, match="storage_config_missing"):
        run_vlx(
            real_input(tmp_path), tmp_path / "out", real=True,
            cost_approval=write_valid_approval(tmp_path), environ=env, settings=settings(),
        )


def test_unresolved_quarantine_is_a_preflight_block(tmp_path: Path, monkeypatch) -> None:
    class UndeletableS3(_MemoryS3):
        def delete(self, key, *, scope=None):
            raise RuntimeError("synthetic undeletable object")

    storage = UndeletableS3()
    storage.objects["tasks/tenant/user/task/external-egress/orphan.media"] = b"orphan"
    monkeypatch.setattr("panoptes.eval.benchmark.runner._real_storage", lambda env: storage)
    env = real_env(tmp_path)
    with pytest.raises(BenchmarkPreflightError, match="quarantine_active"):
        run_vlx(
            real_input(tmp_path), tmp_path / "out", real=True,
            cost_approval=write_valid_approval(tmp_path), environ=env, settings=settings(),
        )


pytestmark = pytest.mark.integration
