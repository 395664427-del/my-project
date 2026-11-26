from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from panoptes.eval.benchmark.media_egress import (
    MediaApproval,
    MediaEgressError,
    TemporaryMediaEgress,
)
from panoptes.platform.storage import LocalStorage, S3Storage

DATA = b"synthetic media bytes; not a real video"
MEDIA_HASH = hashlib.sha256(DATA).hexdigest()


class MissingKey(Exception):
    def __init__(self) -> None:
        self.response = {"ResponseMetadata": {"HTTPStatusCode": 404}, "Error": {"Code": "NoSuchKey"}}


class FakeS3(S3Storage):
    def __init__(self, endpoint: str = "https://s3.example.com") -> None:
        super().__init__(endpoint=endpoint, bucket="synthetic-bucket", access_key="", secret_key="", secure=True)
        self.objects: dict[str, bytes] = {}
        self.delete_calls: list[str] = []
        self.put_calls: list[str] = []
        self.fail_delete = 0
        self.fail_head = 0

    @property
    def client(self):
        return self

    def put(self, key: str, data, *, content_type: str = "", scope=None):
        if scope is not None and not key.startswith(f"tasks/{scope[0]}/{scope[1]}/"):
            raise AssertionError("cross-tenant object key")
        body = data if isinstance(data, bytes) else Path(data).read_bytes()
        self.objects[key] = body
        self.put_calls.append(key)
        return {"key": key, "size_bytes": len(body), "sha256": hashlib.sha256(body).hexdigest()}

    def delete(self, key: str, *, scope=None) -> bool:
        self.delete_calls.append(key)
        self.delete_object(Bucket=self.bucket, Key=key)
        return True

    def delete_object(self, *, Bucket: str, Key: str) -> None:
        assert Bucket == self.bucket
        if self.fail_delete:
            self.fail_delete -= 1
            raise RuntimeError("synthetic delete failure")
        self.objects.pop(Key, None)

    def head_object(self, *, Bucket: str, Key: str) -> dict:
        if self.fail_head:
            self.fail_head -= 1
            raise RuntimeError("synthetic head failure")
        if Key not in self.objects:
            raise MissingKey()
        return {"ContentLength": len(self.objects[Key])}

    def list_prefix(self, prefix: str, *, scope=None) -> list[dict]:
        return [{"key": key, "size_bytes": len(value)} for key, value in sorted(self.objects.items()) if key.startswith(prefix)]

    def generate_presigned_url(self, operation: str, *, Params: dict, ExpiresIn: int) -> str:
        assert operation == "get_object"
        assert Params["Bucket"] == self.bucket
        return f"https://s3.example.com/{self.bucket}/{Params['Key']}?X-Amz-Signature=SYNTHETIC&X-Amz-Expires={ExpiresIn}"


def approval(**updates) -> MediaApproval:
    values = dict(
        tenant_id="tenant_a", user_id="user_a", case_id="case_a", attempt_id="attempt_a",
        approval_ref="approval_sha256_synthetic", source_content_sha256=MEDIA_HASH,
    )
    values.update(updates)
    return MediaApproval(**values)


def manager(storage: FakeS3, root: Path, **kwargs) -> TemporaryMediaEgress:
    return TemporaryMediaEgress(
        storage, quarantine_dir=root, endpoint_validator=lambda url, settings: "", **kwargs,
    )


def test_temporary_url_is_hashed_and_finally_deleted(tmp_path: Path) -> None:
    storage = FakeS3()
    egress = manager(storage, tmp_path / "quarantine")
    lease = egress.create(approval(), DATA)
    assert lease.url.startswith("https://")
    assert lease.grant.url_sha256 == hashlib.sha256(lease.url.encode()).hexdigest()
    assert "/external-egress/" in lease.grant.storage_key
    assert lease.grant.status == "active"
    grant = lease.close()
    assert grant.status == "deleted"
    assert grant.deleted_at
    assert storage.objects == {}
    persisted = (tmp_path / "quarantine" / f"{grant.grant_id}.json").read_text()
    assert "X-Amz-Signature" not in persisted
    assert "https://" not in persisted
    assert json.loads(persisted)["status"] == "resolved"
    assert lease.close() == grant


def test_run_with_egress_deletes_on_success_and_exception(tmp_path: Path) -> None:
    storage = FakeS3()
    egress = manager(storage, tmp_path / "q")
    value, grant = egress.run_with_egress(approval(), DATA, lambda url: len(url))
    assert value > 20
    assert grant.status == "deleted"
    assert storage.objects == {}

    with pytest.raises(RuntimeError, match="operation failed"):
        egress.run_with_egress(approval(), DATA, lambda url: (_ for _ in ()).throw(RuntimeError("operation failed")))
    assert storage.objects == {}


def test_delete_failure_persists_quarantine_and_blocks_new_egress(tmp_path: Path) -> None:
    storage = FakeS3()
    egress = manager(storage, tmp_path / "q")
    lease = egress.create(approval(), DATA)
    storage.fail_delete = 100
    with pytest.raises(MediaEgressError, match="cleanup_unresolved"):
        lease.close()
    assert lease.grant.status == "delete_failed"
    assert lease.grant.deletion_error
    puts = len(storage.put_calls)
    with pytest.raises(MediaEgressError, match="quarantine_active"):
        egress.create(approval(attempt_id="attempt_b"), DATA)
    assert len(storage.put_calls) == puts
    record = json.loads(Path(lease.grant.quarantine_ref).read_text())
    assert record["status"] == "unresolved"
    assert "X-Amz-Signature" not in json.dumps(record)

    storage.fail_delete = 0
    report = egress.janitor()
    assert report.ok
    assert storage.objects == {}
    replacement = egress.create(approval(attempt_id="attempt_b"), DATA)
    replacement.close()


def test_new_process_retries_crashed_active_copy_before_new_egress(tmp_path: Path) -> None:
    storage = FakeS3()
    first = manager(storage, tmp_path / "q")
    orphan = first.create(approval(), DATA)
    orphan_key = orphan.grant.storage_key
    assert orphan_key in storage.objects

    # Simulate process loss: no close(), then construct an independent manager.
    recovered = manager(storage, tmp_path / "q")
    assert recovered.last_janitor_report.ok
    assert orphan_key not in storage.objects
    record = json.loads((tmp_path / "q" / f"{orphan.grant.grant_id}.json").read_text())
    assert record["status"] == "resolved"
    lease = recovered.create(approval(attempt_id="attempt_recovered"), DATA)
    lease.close()


def test_unrecorded_orphan_is_scanned_and_removed(tmp_path: Path) -> None:
    storage = FakeS3()
    key = "tasks/tenant_a/user_a/old_task/external-egress/crashed.media"
    storage.objects[key] = DATA
    egress = manager(storage, tmp_path / "q")
    assert egress.last_janitor_report.ok
    assert key not in storage.objects
    records = list((tmp_path / "q").glob("orphan_*.json"))
    assert len(records) == 1
    assert json.loads(records[0].read_text())["status"] == "resolved"


def test_unresolved_orphan_blocks_a_different_process(tmp_path: Path) -> None:
    storage = FakeS3()
    first = manager(storage, tmp_path / "q")
    lease = first.create(approval(), DATA)
    storage.fail_delete = 100
    with pytest.raises(MediaEgressError):
        lease.close()
    second = manager(storage, tmp_path / "q")
    assert not second.last_janitor_report.ok
    with pytest.raises(MediaEgressError, match="quarantine_active"):
        second.create(approval(attempt_id="attempt_b"), DATA)
    assert len(storage.put_calls) == 1


def test_unverified_delete_is_not_success(tmp_path: Path) -> None:
    storage = FakeS3()
    egress = manager(storage, tmp_path / "q")
    lease = egress.create(approval(), DATA)
    storage.fail_head = 1
    with pytest.raises(MediaEgressError, match="cleanup_unresolved"):
        lease.close()
    assert lease.grant.status == "delete_failed"
    assert lease.grant.deletion_error.reason_code == "delete_unverified"
    storage.fail_head = 0
    egress.janitor()
    # The earlier delete removed the object; head now proves it is absent.
    assert storage.objects == {}


def test_expiration_still_requires_delete(tmp_path: Path) -> None:
    now = [datetime(2026, 1, 1, tzinfo=timezone.utc)]
    storage = FakeS3()
    egress = manager(storage, tmp_path / "q", clock=lambda: now[0], url_ttl_s=1)

    def expire(_url: str) -> None:
        now[0] += timedelta(seconds=2)

    with pytest.raises(MediaEgressError, match="egress_expired"):
        egress.run_with_egress(approval(), DATA, expire)
    assert storage.objects == {}


def test_local_private_and_http_storage_are_blocked(tmp_path: Path) -> None:
    with pytest.raises(MediaEgressError, match="storage_not_s3"):
        TemporaryMediaEgress(LocalStorage(tmp_path / "objects"), quarantine_dir=tmp_path / "q")
    with pytest.raises(MediaEgressError, match="storage_url_blocked"):
        manager(FakeS3("https://127.0.0.1"), tmp_path / "q1")
    with pytest.raises(MediaEgressError, match="storage_url_blocked"):
        manager(FakeS3("https://10.0.0.8"), tmp_path / "q2")
    with pytest.raises(MediaEgressError, match="storage_url_blocked"):
        manager(FakeS3("http://s3.example.com"), tmp_path / "q3")


def test_scope_hash_and_approval_are_checked_before_upload(tmp_path: Path) -> None:
    storage = FakeS3()
    egress = manager(storage, tmp_path / "q")
    with pytest.raises(MediaEgressError, match="invalid_egress_scope"):
        egress.create(approval(tenant_id="../other"), DATA)
    with pytest.raises(MediaEgressError, match="media_hash_mismatch"):
        egress.create(approval(source_content_sha256="0" * 64), DATA)
    with pytest.raises(MediaEgressError, match="media_approval_invalid"):
        egress.create(approval(approval_ref="short"), DATA)
    assert storage.put_calls == []


def test_unsigned_or_overlong_url_is_rejected_and_copy_is_cleaned(tmp_path: Path) -> None:
    class UnsignedS3(FakeS3):
        def generate_presigned_url(self, operation: str, *, Params: dict, ExpiresIn: int) -> str:
            return f"https://s3.example.com/{self.bucket}/{Params['Key']}?part=1"

    storage = UnsignedS3()
    egress = manager(storage, tmp_path / "q")
    with pytest.raises(MediaEgressError, match="presign_invalid"):
        egress.create(approval(), DATA)
    assert storage.objects == {}
    assert all(json.loads(path.read_text())["status"] == "resolved" for path in (tmp_path / "q").glob("*.json"))

    class LongS3(FakeS3):
        def generate_presigned_url(self, operation: str, *, Params: dict, ExpiresIn: int) -> str:
            return super().generate_presigned_url(operation, Params=Params, ExpiresIn=ExpiresIn + 1)

    long_storage = LongS3()
    long_egress = manager(long_storage, tmp_path / "q2")
    with pytest.raises(MediaEgressError, match="presign_invalid"):
        long_egress.create(approval(), DATA)
    assert long_storage.objects == {}


def test_path_source_hash_and_signed_url_never_enter_grant(tmp_path: Path) -> None:
    source = tmp_path / "synthetic.bin"
    source.write_bytes(DATA)
    storage = FakeS3()
    egress = manager(storage, tmp_path / "q")
    lease = egress.create(approval(), source)
    public = json.dumps(lease.grant.model_dump(mode="json"))
    assert "url_sha256" in public
    assert "X-Amz" not in public
    assert "https://" not in public
    lease.close()


pytestmark = pytest.mark.unit
