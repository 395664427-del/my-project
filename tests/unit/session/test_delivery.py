"""043 T055: real, owner-scoped DeliveryState artifact validation.

These are offline mechanism tests.  They use real temporary files and bytes, not
text descriptions of files, and never claim real-gateway/media quality validation.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import zipfile

import pytest

from panoptes.agent.session.contracts import LocalizedText, Reason
from panoptes.agent.session.delivery import (
    ArtifactRecord,
    ClaimRecord,
    DeliveryIncompleteError,
    DeliveryNotFound,
    DeliveryValidator,
    LocalArtifactResolver,
    assert_answerable,
    declare_missing,
    is_answerable,
    supersede_withdrawn_deliveries,
)
from panoptes.agent.session.state import (
    ArtifactRef,
    DeliveryAlternative,
    DeliveryItem,
    DeliveryState,
    DeliveryValidation,
)

pytestmark = pytest.mark.unit

NOW = datetime(2026, 11, 16, 12, 0, tzinfo=UTC)
CHECKED_AT = NOW + timedelta(minutes=1)
LATER = NOW + timedelta(minutes=2)
TENANT = "tenant_test"
USER = "user_test"
KINDS = ("screenshot", "clip", "list", "report", "annotation", "dossier")


def _text(zh: str = "交付", en: str = "Delivery") -> LocalizedText:
    return LocalizedText(zh=zh, en=en)


def _reason(code: str = "artifact_unavailable") -> Reason:
    return Reason(code=code, text=_text("真实产物不可用", "The real artifact is unavailable"))


def _alternative(capability_id: str = "delivery.regenerate") -> DeliveryAlternative:
    return DeliveryAlternative(
        capability_id=capability_id,
        description=_text("重新生成并校验真实文件", "Regenerate and validate the real file"),
    )


def _payload(kind: str) -> tuple[str, bytes, str]:
    if kind == "screenshot":
        return (
            "image/png",
            b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + b"\x00" * 32,
            "frame.png",
        )
    if kind == "clip":
        return (
            "video/mp4",
            b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isomiso2" + b"\x00" * 24,
            "clip.mp4",
        )
    if kind == "list":
        return "application/json", json.dumps([{"id": "row_1"}]).encode(), "rows.json"
    if kind == "report":
        return (
            "application/json",
            json.dumps({"title": {"zh": "报告", "en": "Report"}}).encode(),
            "report.json",
        )
    if kind == "annotation":
        return "application/json", json.dumps({"annotations": [{"frame": 1}]}).encode(), "annotation.json"
    if kind == "dossier":
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("manifest.json", json.dumps({"schema_version": "1"}))
            archive.writestr("report.json", json.dumps({"zh": "卷宗", "en": "Dossier"}))
        return "application/zip", buffer.getvalue(), "dossier.zip"
    raise AssertionError(kind)


def _write_artifact(
    root: Path,
    kind: str,
    *,
    artifact_id: str | None = None,
    tenant_id: str = TENANT,
    user_id: str = USER,
    content_type: str | None = None,
    object_key: str | None = None,
    claim_revisions: dict[str, int] | None = None,
    claim_as_of: dict[str, datetime] | None = None,
) -> ArtifactRecord:
    declared_type, content, name = _payload(kind)
    key = object_key or f"tasks/{tenant_id}/{user_id}/inv_test/{name}"
    path = root / key
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    timestamp = NOW.timestamp()
    os.utime(path, (timestamp, timestamp))
    return ArtifactRecord(
        artifact_id=artifact_id or f"art_{kind}",
        tenant_id=tenant_id,
        user_id=user_id,
        kind=kind,
        object_key=key,
        sha256=sha256(content).hexdigest(),
        content_type=content_type or declared_type,
        size_bytes=len(content),
        download_ref=f"/api/agent/artifacts/{artifact_id or f'art_{kind}'}/content",
        created_at=NOW,
        updated_at=NOW,
        claim_revisions=claim_revisions or {},
        claim_as_of=claim_as_of or {},
    )


def _ref(record: ArtifactRecord) -> ArtifactRef:
    return ArtifactRef(
        artifact_id=record.artifact_id,
        kind=record.kind,
        sha256=record.sha256,
        content_type=record.content_type,
        size_bytes=record.size_bytes,
        download_ref=record.download_ref,
    )


def _validation(valid: bool = True) -> DeliveryValidation:
    return DeliveryValidation(
        exists=valid,
        schema_valid=valid,
        content_valid=valid,
        references_valid=valid,
        bilingual_valid=valid,
        checked_at=NOW if valid else None,
        error_codes=() if valid else ("not_checked",),
    )


def _item(
    kind: str,
    refs: tuple[ArtifactRef, ...],
    *,
    status: str = "validating",
    requirement: str = "required",
    requested_claim_ids: tuple[str, ...] = (),
    validation: DeliveryValidation | None = None,
) -> DeliveryItem:
    missing = status in {"missing", "failed"}
    return DeliveryItem(
        delivery_id=f"del_{kind}",
        kind=kind,
        requirement=requirement,
        title=_text(kind, kind),
        status=status,
        requested_claim_ids=requested_claim_ids,
        artifact_refs=refs,
        validation=validation or _validation(status in {"validating", "delivered"}),
        missing_reason=_reason() if missing else None,
        alternatives=(_alternative(),) if missing else (),
        created_at=NOW,
        updated_at=NOW,
    )


def _state(*items: DeliveryItem, status: str = "partial") -> DeliveryState:
    return DeliveryState(
        delivery_state_id="ds_test_r1",
        investigation_id="inv_test",
        revision=1,
        contract_revision=1,
        items=items,
        as_of=max(NOW, *(item.updated_at for item in items)),
        status=status,
    )


def _validator(root: Path, records: list[ArtifactRecord], claims: list[ClaimRecord] | None = None) -> DeliveryValidator:
    return DeliveryValidator(
        root=root,
        resolver=LocalArtifactResolver(records, claims=claims or []),
        claim_resolver=LocalArtifactResolver(records, claims=claims or []),
    )


@pytest.mark.parametrize("kind", KINDS)
def test_six_delivery_kinds_validate_real_files_and_authorized_download(tmp_path: Path, kind: str) -> None:
    record = _write_artifact(tmp_path, kind)
    validator = _validator(tmp_path, [record])

    state = validator.validate_state(
        _state(_item(kind, (_ref(record),))),
        tenant_id=TENANT,
        user_id=USER,
        checked_at=CHECKED_AT,
    )

    item = state.items[0]
    assert item.status == "delivered"
    assert state.status == "complete"
    assert state.revision == 2
    assert item.validation.checked_at == CHECKED_AT
    assert item.validation.error_codes == ()
    assert all((
        item.validation.exists,
        item.validation.schema_valid,
        item.validation.content_valid,
        item.validation.references_valid,
        item.validation.bilingual_valid,
    ))
    assert is_answerable(state)
    assert_answerable(state)
    assert validator.authorized_download_ref(
        state,
        delivery_id=item.delivery_id,
        artifact_id=record.artifact_id,
        tenant_id=TENANT,
        user_id=USER,
        checked_at=LATER,
    ) == record.download_ref


@pytest.mark.parametrize("flag", ("exists", "schema_valid", "content_valid", "references_valid", "bilingual_valid"))
def test_delivered_requires_every_applicable_validation_true(tmp_path: Path, flag: str) -> None:
    record = _write_artifact(tmp_path, "report")
    validation = _validation().model_copy(update={flag: False})
    item = _item("report", (_ref(record),), validation=validation)

    validated = _validator(tmp_path, [record]).validate_item(
        item,
        tenant_id=TENANT,
        user_id=USER,
        checked_at=CHECKED_AT,
    )

    assert validated.status == "failed"
    assert f"validation_{flag}_false" in validated.validation.error_codes
    assert not is_answerable(_state(validated))


@pytest.mark.parametrize("status", ("pending", "queued", "building", "missing", "failed", "cancelled"))
def test_required_non_delivered_status_and_text_cannot_answer(status: str) -> None:
    item = _item("report", (), status=status)
    state = _state(item)
    assert not is_answerable(state)
    with pytest.raises(DeliveryIncompleteError) as caught:
        assert_answerable(state)
    envelope = caught.value.to_envelope(lang="en", request_id="req_delivery")
    assert envelope["error"]["code"] == "delivery_incomplete"
    assert envelope["error"]["detail_zh"] and envelope["error"]["detail_en"]


def test_explicit_missing_has_bilingual_reason_and_executable_alternative() -> None:
    item = declare_missing(
        _item("report", ()),
        code="provider_unavailable",
        zh="报告生成 Provider 不可用，尚未生成文件。",
        en="The report provider is unavailable; no file was generated.",
        alternative=_alternative("report.generate"),
        checked_at=CHECKED_AT,
    )
    assert item.status == "missing"
    assert item.missing_reason is not None
    assert item.missing_reason.code == "provider_unavailable"
    assert item.missing_reason.text.zh.startswith("报告生成")
    assert item.missing_reason.text.en.startswith("The report")
    assert item.alternatives[0].capability_id == "report.generate"
    assert item.alternatives[0].description.zh and item.alternatives[0].description.en

    optional = declare_missing(
        _item("report", (), requirement="optional"),
        code="provider_unavailable",
        zh="Provider 不可用。",
        en="The provider is unavailable.",
        alternative=_alternative(),
        checked_at=CHECKED_AT,
    )
    assert is_answerable(_state(optional, status="complete"))


def test_same_size_tampering_and_size_tampering_fail_closed(tmp_path: Path) -> None:
    record = _write_artifact(tmp_path, "report")
    validator = _validator(tmp_path, [record])
    item = _item("report", (_ref(record),), status="delivered")
    path = tmp_path / record.object_key
    original = path.read_bytes()
    path.write_bytes(b"X" + original[1:])
    os.utime(path, (NOW.timestamp(), NOW.timestamp()))

    tampered_hash = validator.validate_item(item, tenant_id=TENANT, user_id=USER, checked_at=CHECKED_AT)
    assert tampered_hash.status == "failed"
    assert "artifact_hash_mismatch" in tampered_hash.validation.error_codes

    path.write_bytes(original + b" ")
    size_tampered = validator.validate_item(item, tenant_id=TENANT, user_id=USER, checked_at=CHECKED_AT)
    assert size_tampered.status == "failed"
    assert "artifact_size_mismatch" in size_tampered.validation.error_codes
    assert not is_answerable(_state(size_tampered))


def test_real_file_type_is_checked_not_only_declared_content_type(tmp_path: Path) -> None:
    record = _write_artifact(tmp_path, "screenshot", content_type="image/jpeg")
    item = _item("screenshot", (_ref(record),))

    validated = _validator(tmp_path, [record]).validate_item(
        item,
        tenant_id=TENANT,
        user_id=USER,
        checked_at=CHECKED_AT,
    )

    assert validated.status == "failed"
    assert "artifact_type_mismatch" in validated.validation.error_codes
    assert validated.validation.content_valid is False


def test_file_and_artifact_timestamps_must_not_postdate_validation(tmp_path: Path) -> None:
    record = _write_artifact(tmp_path, "report")
    future_mtime = (CHECKED_AT + timedelta(hours=1)).timestamp()
    os.utime(tmp_path / record.object_key, (future_mtime, future_mtime))

    validated = _validator(tmp_path, [record]).validate_item(
        _item("report", (_ref(record),)),
        tenant_id=TENANT,
        user_id=USER,
        checked_at=CHECKED_AT,
    )

    assert validated.status == "failed"
    assert "artifact_modified_after_validation" in validated.validation.error_codes


def test_path_traversal_fails_closed_and_download_is_same_404(tmp_path: Path) -> None:
    outside = tmp_path.parent / "outside-delivery.json"
    outside.write_text('{"secret": false}', encoding="utf-8")
    record = _write_artifact(
        tmp_path,
        "report",
        object_key=f"tasks/{TENANT}/{USER}/inv_test/../../../../outside-delivery.json",
    )
    validator = _validator(tmp_path, [record])
    state = _state(_item("report", (_ref(record),), status="delivered"), status="complete")

    validated = validator.validate_state(state, tenant_id=TENANT, user_id=USER, checked_at=CHECKED_AT)
    assert validated.items[0].status == "failed"
    assert "unsafe_artifact_path" in validated.items[0].validation.error_codes

    with pytest.raises(DeliveryNotFound) as traversal:
        validator.authorized_download_ref(
            _state(validated.items[0]),
            delivery_id="del_report",
            artifact_id=record.artifact_id,
            tenant_id=TENANT,
            user_id=USER,
            checked_at=CHECKED_AT,
        )
    with pytest.raises(DeliveryNotFound) as missing:
        validator.authorized_download_ref(
            _state(validated.items[0]),
            delivery_id="del_report",
            artifact_id="art_does_not_exist",
            tenant_id=TENANT,
            user_id=USER,
            checked_at=CHECKED_AT,
        )
    assert traversal.value.to_envelope(request_id="req_same") == missing.value.to_envelope(request_id="req_same")


def test_symlink_is_rejected_even_when_target_hash_matches(tmp_path: Path) -> None:
    record = _write_artifact(tmp_path, "report")
    path = tmp_path / record.object_key
    target = path.with_name("real-report.json")
    path.rename(target)
    path.symlink_to(target.name)

    validator = _validator(tmp_path, [record])
    validated = validator.validate_item(
        _item("report", (_ref(record),), status="delivered"),
        tenant_id=TENANT,
        user_id=USER,
        checked_at=CHECKED_AT,
    )

    assert validated.status == "failed"
    assert "unsafe_artifact_path" in validated.validation.error_codes


def test_cross_tenant_cross_user_and_nonexistent_are_same_shape_404(tmp_path: Path) -> None:
    own = _write_artifact(tmp_path, "report")
    other_tenant = _write_artifact(tmp_path, "report", artifact_id="art_other_tenant", tenant_id="tenant_other")
    other_user = _write_artifact(tmp_path, "report", artifact_id="art_other_user", user_id="user_other")
    validator = _validator(tmp_path, [own, other_tenant, other_user])
    envelopes = []
    for artifact_id, tenant_id, user_id in (
        ("art_missing", TENANT, USER),
        (other_tenant.artifact_id, TENANT, USER),
        (other_user.artifact_id, TENANT, USER),
    ):
        with pytest.raises(DeliveryNotFound) as caught:
            validator.authorize_artifact_download(
                artifact_id=artifact_id,
                tenant_id=tenant_id,
                user_id=user_id,
                checked_at=CHECKED_AT,
            )
        envelopes.append(caught.value.to_envelope(request_id="req_404"))
    assert envelopes[0] == envelopes[1] == envelopes[2]
    assert envelopes[0]["error"]["code"] == "not_found"
    assert envelopes[0]["error"]["detail_zh"] and envelopes[0]["error"]["detail_en"]


def test_wrong_hash_download_fails_closed_without_returning_file_or_path(tmp_path: Path) -> None:
    record = _write_artifact(tmp_path, "report")
    validator = _validator(tmp_path, [record])
    path = tmp_path / record.object_key
    path.write_bytes(path.read_bytes() + b"tampered")

    with pytest.raises(DeliveryIncompleteError) as caught:
        validator.authorize_artifact_download(
            artifact_id=record.artifact_id,
            tenant_id=TENANT,
            user_id=USER,
            expected=_ref(record),
            checked_at=CHECKED_AT,
        )
    assert caught.value.status == 422
    assert record.object_key not in str(caught.value.to_envelope())


def test_claim_revision_change_makes_old_delivery_superseded_and_stale(tmp_path: Path) -> None:
    claim = ClaimRecord(
        claim_id="clm_1",
        tenant_id=TENANT,
        user_id=USER,
        revision=1,
        as_of=NOW,
        lifecycle_state="active",
    )
    record = _write_artifact(
        tmp_path,
        "report",
        claim_revisions={"clm_1": 1},
        claim_as_of={"clm_1": NOW},
    )
    resolver = LocalArtifactResolver([record], claims=[claim])
    validator = DeliveryValidator(root=tmp_path, resolver=resolver, claim_resolver=resolver)
    item = _item("report", (_ref(record),), requested_claim_ids=("clm_1",), status="delivered")

    claim.revision = 2
    claim.as_of = CHECKED_AT
    validated = validator.validate_item(item, tenant_id=TENANT, user_id=USER, checked_at=LATER)

    assert validated.status == "superseded"
    assert "stale" in validated.validation.error_codes
    assert "stale_claim_reference" in validated.validation.error_codes
    assert validated.missing_reason is not None
    assert validated.alternatives


def test_withdrawal_preserves_old_revision_and_stales_dependent_delivery(tmp_path: Path) -> None:
    record = _write_artifact(tmp_path, "report")
    validator = _validator(tmp_path, [record])
    delivered = validator.validate_item(
        _item("report", (_ref(record),), status="delivered"),
        tenant_id=TENANT,
        user_id=USER,
        checked_at=CHECKED_AT,
    )
    # No claim resolver is needed for the explicit withdrawal propagation helper.
    delivered = delivered.model_copy(update={"requested_claim_ids": ("clm_1",)})
    original = _state(delivered, status="complete")

    withdrawn = supersede_withdrawn_deliveries(
        original,
        withdrawn_ids=("clm_1",),
        checked_at=LATER,
        alternative=_alternative("report.regenerate"),
    )

    assert original.items[0].status == "delivered", "the old immutable revision is retained"
    stale = withdrawn.items[0]
    assert withdrawn.revision == original.revision + 1
    assert withdrawn.status == "partial"
    assert stale.status == "superseded"
    assert "stale" in stale.validation.error_codes
    assert "evidence_withdrawn" in stale.validation.error_codes
    assert stale.missing_reason is not None
    assert stale.missing_reason.text.zh and stale.missing_reason.text.en
    assert stale.alternatives[0].capability_id == "report.regenerate"
    assert not is_answerable(withdrawn)
    with pytest.raises(DeliveryNotFound):
        validator.authorized_download_ref(
            withdrawn,
            delivery_id=stale.delivery_id,
            artifact_id=record.artifact_id,
            tenant_id=TENANT,
            user_id=USER,
            checked_at=LATER,
        )


def test_validation_time_cannot_move_delivery_state_as_of_backwards(tmp_path: Path) -> None:
    record = _write_artifact(tmp_path, "report")
    state = _state(_item("report", (_ref(record),)))
    state = state.model_copy(update={"as_of": LATER})

    with pytest.raises(ValueError, match="as_of.*regress|as_of.*倒退"):
        _validator(tmp_path, [record]).validate_state(
            state,
            tenant_id=TENANT,
            user_id=USER,
            checked_at=NOW,
        )


def test_download_ref_cannot_be_an_absolute_filesystem_path(tmp_path: Path) -> None:
    original = _write_artifact(tmp_path, "report")
    record = ArtifactRecord(
        artifact_id=original.artifact_id,
        tenant_id=original.tenant_id,
        user_id=original.user_id,
        kind=original.kind,
        object_key=original.object_key,
        sha256=original.sha256,
        content_type=original.content_type,
        size_bytes=original.size_bytes,
        download_ref="/etc/passwd",
        created_at=original.created_at,
        updated_at=original.updated_at,
    )

    validated = _validator(tmp_path, [record]).validate_item(
        _item("report", (_ref(record),)),
        tenant_id=TENANT,
        user_id=USER,
        checked_at=CHECKED_AT,
    )

    assert validated.status == "failed"
    assert "invalid_download_ref" in validated.validation.error_codes
    with pytest.raises(DeliveryNotFound):
        _validator(tmp_path, [record]).authorize_artifact_download(
            artifact_id=record.artifact_id,
            tenant_id=TENANT,
            user_id=USER,
            checked_at=CHECKED_AT,
        )
