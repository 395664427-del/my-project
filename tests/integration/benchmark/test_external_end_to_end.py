from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from panoptes.eval.benchmark.contracts import (
    AnswerArtifact,
    ComparisonCost,
    ExternalCallManifest,
    PairedAttempt,
)
from panoptes.eval.benchmark.costs import external_cost, our_cost
from panoptes.eval.benchmark.external_config import ExternalConfig
from panoptes.eval.benchmark.l0_guard import L0BlockedError, require_l0
from panoptes.eval.benchmark.media_egress import MediaApproval, TemporaryMediaEgress
from panoptes.eval.benchmark.redaction import secret_findings
from panoptes.eval.benchmark.report import write_bilingual_report, write_json
from panoptes.eval.benchmark.similarity import compare_answers
from panoptes.eval.benchmark.vlx_vr import FakeStream, FakeVLXTransport, VLXClient
from panoptes.platform.storage import S3Storage

FIXTURES = Path(__file__).parents[2] / "fixtures" / "benchmark"
CASES = json.loads((FIXTURES / "vlx_sse_streams.json").read_text(encoding="utf-8"))["cases"]
L0 = json.loads((FIXTURES / "l0_attestations.json").read_text(encoding="utf-8"))
MEDIA = b"synthetic offline media"
MEDIA_HASH = hashlib.sha256(MEDIA).hexdigest()
NOW = datetime(2026, 1, 1, tzinfo=timezone.utc).isoformat().replace("+00:00", "Z")


class MissingKey(Exception):
    response = {"ResponseMetadata": {"HTTPStatusCode": 404}, "Error": {"Code": "NoSuchKey"}}


class MemoryS3(S3Storage):
    def __init__(self) -> None:
        super().__init__(endpoint="https://s3.example.com", bucket="offline", access_key="", secret_key="", secure=True)
        self.objects: dict[str, bytes] = {}
        self.put_count = 0

    @property
    def client(self):
        return self

    def put(self, key, data, *, content_type="", scope=None):
        self.put_count += 1
        self.objects[key] = data if isinstance(data, bytes) else Path(data).read_bytes()
        return {"key": key}

    def delete(self, key, *, scope=None):
        self.objects.pop(key, None)
        return True

    def head_object(self, *, Bucket, Key):
        if Key not in self.objects:
            raise MissingKey()
        return {"ContentLength": len(self.objects[Key])}

    def list_prefix(self, prefix, *, scope=None):
        return [{"key": key} for key in self.objects if key.startswith(prefix)]

    def generate_presigned_url(self, operation, *, Params, ExpiresIn):
        return f"https://s3.example.com/offline/{Params['Key']}?X-Amz-Signature=FAKE&X-Amz-Expires={ExpiresIn}"


def egress(storage: MemoryS3, root: Path) -> TemporaryMediaEgress:
    return TemporaryMediaEgress(storage, quarantine_dir=root, endpoint_validator=lambda url, settings: "")


def approval(attempt: str = "external_attempt") -> MediaApproval:
    return MediaApproval(
        tenant_id="tenant", user_id="user", case_id="case", attempt_id=attempt,
        approval_ref="synthetic_approval_ref", source_content_sha256=MEDIA_HASH,
    )


def fake_client(case: str, *, stop_outcomes=None) -> tuple[VLXClient, FakeVLXTransport]:
    transport = FakeVLXTransport(
        [FakeStream([chunk.encode() for chunk in CASES[case]["chunks"]])],
        stop_outcomes=stop_outcomes,
    )
    config = ExternalConfig(endpoint="https://api.example.com", api_key="synthetic-no-real-credential")
    return VLXClient(config, transport=transport), transport


def cost_model(value: dict) -> ComparisonCost:
    payload = dict(value)
    payload.pop("cost_entry_ids", None)
    payload.setdefault("not_comparable_dimensions", [])
    return ComparisonCost.model_validate(payload)


def artifact(artifact_id: str, attempt_id: str, side: str, text: str, config_hash: str) -> AnswerArtifact:
    return AnswerArtifact(
        artifact_id=artifact_id, attempt_id=attempt_id, side=side, kind="answer", text=text,
        content_sha256=hashlib.sha256(text.encode()).hexdigest(),
        structured_facets={
            "conclusion": "synthetic_observation", "entities": [],
            "detection_count": None, "unique_tracklet_count": None, "candidate_entity_count": None,
            "state": "unknown", "action_outcome": "unknown",
        },
        source_refs=[f"public-request:{artifact_id}"] if side == "external" else [],
        provenance={"producer": side, "version": "synthetic-v1", "config_sha256": config_hash, "created_at": NOW},
        sanitization={"credentials_removed": True, "signed_urls_removed": True, "reasoning_text_removed": True},
        supersedes=[],
    )


def test_fake_stream_to_pair_manifest_cleanup_and_bilingual_report(tmp_path: Path) -> None:
    attestation = dict(L0["valid"])
    attestation["source_content_sha256"] = MEDIA_HASH
    attestation["duration_s"] = 12.0
    require_l0(attestation, source_content_sha256=MEDIA_HASH, duration_s=12.0)

    storage = MemoryS3()
    media = egress(storage, tmp_path / "quarantine")
    client, transport = fake_client("normal")

    def operation(url: str):
        return client.run(
            external_attempt_id="external_attempt", question="Synthetic question?", video_url=url,
        )

    result, grant = media.run_with_egress(approval(), MEDIA, operation)
    assert result.status == "completed"
    assert result.answer == "A synthetic answer."
    assert grant.status == "deleted"
    assert storage.objects == {}
    assert len(transport.stream_calls) == 1

    config_hash = client.config.endpoint_fingerprint
    external_answer = artifact("external_answer", "external_attempt", "external", result.answer, config_hash)
    our_answer = artifact("our_answer", "our_attempt", "our", "A synthetic answer.", config_hash)
    pair = PairedAttempt(
        pair_id="pair_1", case_id="case", attempt_index=1,
        source_content_sha256=MEDIA_HASH, question_hash=hashlib.sha256(b"Synthetic question?").hexdigest(),
        our_attempt_id="our_attempt", external_attempt_id="external_attempt",
        our_answer=our_answer, external_answer=external_answer,
        our_status="completed", external_status="completed",
        our_denominator_included=True, external_denominator_included=True,
        our_cost=cost_model(our_cost({
            "model_calls": 0, "input_tokens": 0, "output_tokens": 0,
            "cpu_s": 0.25, "wall_s": 0.4, "decoded_frames": 24, "storage_bytes": len(MEDIA),
        })),
        external_cost=cost_model(external_cost(result.usage, wall_s=0.1)),
        our_failure=None, external_failure=None,
    )
    similarity = compare_answers(pair)
    assert similarity.disclaimer == {"zh": "相似不代表正确", "en": "Similarity is not correctness"}
    manifest = ExternalCallManifest(
        schema_version="044-external-call-manifest@1", external_attempt_id="external_attempt",
        public_request_id=result.public_request_id, endpoint_fingerprint=client.config.endpoint_fingerprint,
        model="vlx-vr", parameters_hash=client.config.parameters_hash, egress_grant=grant,
        status="completed", answer_artifact_ref=external_answer.artifact_id,
        sse_stats=result.stats, stop_status=result.stop_status, stop_error=None,
        late_result_status=result.late_result_status, usage=result.usage,
        created_at=NOW, ended_at=NOW,
    )
    public_manifest = manifest.model_dump(mode="json")
    assert secret_findings(public_manifest) == []
    serialized = json.dumps(public_manifest)
    assert "X-Amz-Signature" not in serialized
    assert "synthetic hidden scratch" not in serialized

    write_json(tmp_path / "external-call.json", public_manifest)
    write_bilingual_report(
        tmp_path, title_zh="外部模拟对照", title_en="External Simulated Comparison",
        sections_zh=[f"外部回答：{result.answer}；临时副本已删除。相似不代表正确。"],
        sections_en=[f"External answer: {result.answer}; the temporary copy was deleted. Similarity is not correctness."],
    )
    assert (tmp_path / "report.zh.md").is_file()
    assert (tmp_path / "report.en.md").is_file()
    for report in (tmp_path / "report.zh.md", tmp_path / "report.en.md"):
        text = report.read_text(encoding="utf-8")
        assert "synthetic hidden scratch" not in text
        assert "X-Amz-Signature" not in text


def test_cancel_stop_late_isolation_still_deletes_temporary_copy(tmp_path: Path) -> None:
    storage = MemoryS3()
    media = egress(storage, tmp_path / "q")
    client, transport = fake_client("cancel_and_late", stop_outcomes=[RuntimeError("synthetic stop failure")])

    def operation(url: str):
        def cancel(_: str) -> None:
            client.cancel("external_cancel")
        return client.run(
            external_attempt_id="external_cancel", question="q", video_url=url,
            on_public_request_id=cancel,
        )

    result, grant = media.run_with_egress(approval("external_cancel"), MEDIA, operation)
    assert result.status == "cancelled"
    assert result.answer is None
    assert result.stop_status == "failed"
    assert result.stop_error["reason_code"] == "stop_failed"
    assert result.late_result_status == "rejected_cancelled"
    assert transport.stop_calls == ["req_cancel"]
    assert grant.status == "deleted"
    assert storage.objects == {}


def test_l0_failure_blocks_before_media_or_paid_side_effect(tmp_path: Path) -> None:
    storage = MemoryS3()
    media = egress(storage, tmp_path / "q")
    client, transport = fake_client("normal")
    with pytest.raises(L0BlockedError):
        require_l0(L0["coverage_gap"], source_content_sha256=MEDIA_HASH, duration_s=12.0)
        media.run_with_egress(
            approval(), MEDIA,
            lambda url: client.run(external_attempt_id="never", question="q", video_url=url),
        )
    assert storage.put_count == 0
    assert transport.stream_calls == []


def test_crash_recovery_quarantine_unblocks_only_after_confirmed_cleanup(tmp_path: Path) -> None:
    storage = MemoryS3()
    first = egress(storage, tmp_path / "q")
    orphan = first.create(approval("crashed"), MEDIA)
    assert storage.objects
    second = egress(storage, tmp_path / "q")
    assert second.last_janitor_report.ok
    assert storage.objects == {}
    record = json.loads((tmp_path / "q" / f"{orphan.grant.grant_id}.json").read_text())
    assert record["status"] == "resolved"
    client, transport = fake_client("normal")
    result, grant = second.run_with_egress(
        approval("recovered"), MEDIA,
        lambda url: client.run(external_attempt_id="recovered", question="q", video_url=url),
    )
    assert result.ok
    assert grant.status == "deleted"
    assert len(transport.stream_calls) == 1


pytestmark = pytest.mark.integration
