"""Offline mechanism tests for the 043 T055 delivery-builder adapter.

Artifact metadata and API-shaped requests are fixtures, but every successful
validation reads a real temporary file through session.delivery.DeliveryValidator.
No model, gateway, media quality, or real-service claim is made here.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from hashlib import sha256
import json
import os
from pathlib import Path

import pytest
from pydantic import ValidationError

from panoptes.agent.loop.deliverables import (
    DeliveryBuilder,
    build_delivery_state,
    build_request,
)
from panoptes.agent.session.delivery import (
    ArtifactRecord,
    DeliveryNotFound,
    LocalArtifactResolver,
)

pytestmark = pytest.mark.unit

NOW = datetime(2026, 11, 16, 12, 0, tzinfo=UTC)
CHECKED_AT = NOW + timedelta(minutes=1)
LATER = NOW + timedelta(minutes=2)
TENANT = "tenant_fixture"
USER = "user_fixture"
INVESTIGATION = "inv_delivery_builder"


def _payload(kind: str) -> tuple[str, bytes, str]:
    if kind == "report":
        return "application/json", json.dumps({"title": {"zh": "报告", "en": "Report"}}).encode(), "report.json"
    if kind == "screenshot":
        return "image/png", b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + b"\x00" * 24, "frame.png"
    if kind == "clip":
        return "video/mp4", b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isomiso2" + b"\x00" * 16, "clip.mp4"
    if kind == "annotation":
        return "application/json", json.dumps({"annotations": [{"tracklet_id": "trk_1"}]}).encode(), "annotation.json"
    if kind == "list":
        rows = [{"instance_id": "ins_1", "crop_artifact_id": "art_crop_001", "source_frame": 21}]
        return "application/json", json.dumps(rows).encode(), "instances.json"
    raise AssertionError(kind)


def _record(root: Path, kind: str, *, artifact_id: str | None = None) -> ArtifactRecord:
    content_type, content, name = _payload(kind)
    artifact_id = artifact_id or f"art_{kind}"
    key = f"artifacts/{TENANT}/{USER}/{INVESTIGATION}/{artifact_id}/{name}"
    path = root / key
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    os.utime(path, (NOW.timestamp(), NOW.timestamp()))
    return ArtifactRecord(
        artifact_id=artifact_id,
        tenant_id=TENANT,
        user_id=USER,
        kind=kind,
        object_key=key,
        sha256=sha256(content).hexdigest(),
        content_type=content_type,
        size_bytes=len(content),
        download_ref=f"/api/agent/artifacts/{artifact_id}/content",
        created_at=NOW,
        updated_at=NOW,
    )


def _builder(root: Path, records: list[ArtifactRecord], *, user_id: str = USER) -> DeliveryBuilder:
    resolver = LocalArtifactResolver(records)
    return DeliveryBuilder(root=root, resolver=resolver, tenant_id=TENANT, user_id=user_id)


def _request(record: ArtifactRecord, **changes):
    payload = {
        "investigation_id": INVESTIGATION,
        "delivery_id": f"del_{record.kind}",
        "kind": record.kind,
        "title": {"zh": "离线交付", "en": "Offline delivery"},
        "artifacts": [record],
        # Deliberately claim success: the builder must still revalidate bytes.
        "status": "delivered",
        "created_at": NOW,
        "updated_at": NOW,
    }
    payload.update(changes)
    return payload


@pytest.mark.parametrize("kind", ("report", "screenshot", "clip", "annotation", "list"))
def test_five_build_kinds_reuse_real_validation_and_authorized_download(tmp_path: Path, kind: str) -> None:
    record = _record(tmp_path, kind)
    builder = _builder(tmp_path, [record])

    state = builder.build_state(_request(record), checked_at=CHECKED_AT)

    assert state.status == "complete"
    assert state.items[0].status == "delivered"
    assert state.items[0].validation.error_codes == ()
    assert state.items[0].validation.checked_at == CHECKED_AT
    assert builder.download_ref(
        state,
        delivery_id=f"del_{kind}",
        artifact_id=record.artifact_id,
        checked_at=LATER,
    ) == f"/api/agent/artifacts/{record.artifact_id}/content"


def test_planned_artifact_is_not_executed_or_downloadable(tmp_path: Path) -> None:
    record = _record(tmp_path, "clip")
    builder = _builder(tmp_path, [record])

    state = builder.build_state(_request(record, status="planned"), checked_at=CHECKED_AT)

    assert state.status == "pending"
    assert state.items[0].status == "pending"
    assert state.items[0].validation.checked_at is None
    assert state.items[0].validation.error_codes == ("not_checked",)
    with pytest.raises(DeliveryNotFound):
        builder.download_ref(
            state,
            delivery_id="del_clip",
            artifact_id=record.artifact_id,
            checked_at=LATER,
        )


def test_text_summary_and_delivered_flag_cannot_replace_real_artifact(tmp_path: Path) -> None:
    builder = _builder(tmp_path, [])
    state = builder.build_state({
        "investigation_id": INVESTIGATION,
        "kind": "report",
        "title": {"zh": "报告", "en": "Report"},
        "status": "delivered",
        "answer_text": "这段中文摘要不是文件 / this summary is not a file",
    }, checked_at=CHECKED_AT)

    assert state.status == "partial"
    assert state.items[0].status == "failed"
    assert "artifact_refs_required" in state.items[0].validation.error_codes
    assert state.items[0].missing_reason is not None
    assert state.items[0].missing_reason.text.zh
    assert state.items[0].missing_reason.text.en


def test_same_size_tampering_fails_even_when_request_says_delivered(tmp_path: Path) -> None:
    record = _record(tmp_path, "report")
    path = tmp_path / record.object_key
    original = path.read_bytes()
    path.write_bytes(b"X" + original[1:])
    os.utime(path, (NOW.timestamp(), NOW.timestamp()))
    builder = _builder(tmp_path, [record])

    state = builder.build_state(_request(record), checked_at=CHECKED_AT)

    assert state.items[0].status == "failed"
    assert "artifact_hash_mismatch" in state.items[0].validation.error_codes
    with pytest.raises(DeliveryNotFound):
        builder.download_ref(
            state,
            delivery_id="del_report",
            artifact_id=record.artifact_id,
            checked_at=LATER,
        )


def test_partial_collection_keeps_delivered_and_planned_separate(tmp_path: Path) -> None:
    report = _record(tmp_path, "report")
    clip = _record(tmp_path, "clip")
    builder = _builder(tmp_path, [report, clip])

    state = builder.build_state([
        _request(report),
        _request(clip, status="planned"),
    ], checked_at=CHECKED_AT)

    assert state.status == "partial"
    assert [item.status for item in state.items] == ["delivered", "pending"]
    assert builder.download_ref(
        state,
        delivery_id="del_report",
        artifact_id=report.artifact_id,
        checked_at=LATER,
    ).endswith("/content")


def test_crop_instance_manifest_and_crop_image_are_independent_real_deliveries(tmp_path: Path) -> None:
    crop = _record(tmp_path, "screenshot", artifact_id="art_crop_001")
    manifest = _record(tmp_path, "list", artifact_id="art_instances")
    builder = _builder(tmp_path, [crop, manifest])

    state = builder.build_state([
        _request(crop, delivery_id="del_crop_001", kind="screenshots"),
        _request(manifest, delivery_id="del_crop_instances", kind="cropped_instance_manifest"),
    ], checked_at=CHECKED_AT)

    assert state.status == "complete"
    assert {item.kind for item in state.items} == {"screenshot", "list"}
    assert {item.status for item in state.items} == {"delivered"}
    assert json.loads((tmp_path / manifest.object_key).read_text())[0]["crop_artifact_id"] == crop.artifact_id


def test_explicit_missing_has_bilingual_reason_and_recovery_without_fake_file(tmp_path: Path) -> None:
    builder = _builder(tmp_path, [])
    state = builder.build_state({
        "investigation_id": INVESTIGATION,
        "delivery_id": "del_annotation_missing",
        "kind": "bbox_overlay",
        "status": "failed",
        "missing_reason": {
            "code": "provider_unavailable",
            "text": {"zh": "标注 Provider 不可用。", "en": "The annotation provider is unavailable."},
        },
        "alternatives": [{
            "capability_id": "bbox_overlay",
            "description": {"zh": "配置 Provider 后重试。", "en": "Configure a provider and retry."},
        }],
    }, checked_at=CHECKED_AT)

    item = state.items[0]
    assert item.status == "failed"
    assert item.alternatives[0].capability_id == "bbox_overlay"
    assert item.validation.exists is False
    assert not item.artifact_refs


def test_functional_build_and_owner_scoped_download(tmp_path: Path) -> None:
    record = _record(tmp_path, "report")
    resolver = LocalArtifactResolver([record])
    state = build_delivery_state(
        _request(record),
        root=tmp_path,
        resolver=resolver,
        tenant_id=TENANT,
        user_id=USER,
        checked_at=CHECKED_AT,
    )
    other_user = DeliveryBuilder(root=tmp_path, resolver=resolver, tenant_id=TENANT, user_id="user_other")
    with pytest.raises(DeliveryNotFound):
        other_user.download_ref(
            state,
            delivery_id="del_report",
            artifact_id=record.artifact_id,
            checked_at=LATER,
        )


def test_build_request_requires_real_bilingual_title_and_known_status() -> None:
    with pytest.raises(ValidationError):
        build_request({
            "investigation_id": INVESTIGATION,
            "kind": "report",
            "title": {"zh": "只有中文"},
        })
    with pytest.raises(ValueError, match="unsupported delivery build status"):
        build_request({"investigation_id": INVESTIGATION, "kind": "report", "status": "unknown"})
    with pytest.raises(ValueError, match="unsupported delivery build kind"):
        build_request({"investigation_id": INVESTIGATION, "kind": "invented_file_type"})


def test_request_aliases_do_not_change_validation_semantics(tmp_path: Path) -> None:
    clip = _record(tmp_path, "clip")
    request = build_request(_request(clip, kind="crop_window", status="executed"))
    assert request.kind == "clip"
    assert request.status == "executed"
    state = _builder(tmp_path, [clip]).build_state(request, checked_at=CHECKED_AT)
    assert state.items[0].status == "delivered"
