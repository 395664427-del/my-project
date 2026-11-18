"""Temporary, approved S3 media egress with persistent cleanup quarantine.

Signed URLs exist only in memory on an active lease. Persisted grants and
quarantine records contain their SHA-256 reference, never the URL itself.
"""
from __future__ import annotations

import hashlib
import ipaddress
import json
import os
import re
import threading
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Iterator
from urllib.parse import parse_qs, urlsplit

import fcntl

from panoptes.platform.modelconfig import validate_endpoint
from panoptes.platform.storage import LocalStorage, S3Storage

from .contracts import EgressGrant, LocalizedReason


_SAFE_SEGMENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_MARKER = "external-egress"


class MediaEgressError(RuntimeError):
    def __init__(self, code: str, detail_zh: str, detail_en: str) -> None:
        self.code = code
        self.reason = LocalizedReason(reason_code=code, detail_zh=detail_zh, detail_en=detail_en)
        super().__init__(f"{code}: {detail_en}")


@dataclass(frozen=True)
class MediaApproval:
    tenant_id: str
    user_id: str
    case_id: str
    attempt_id: str
    approval_ref: str
    source_content_sha256: str
    task_id: str | None = None


@dataclass
class ActiveMediaEgress:
    grant: EgressGrant
    url: str = field(repr=False)
    _manager: "TemporaryMediaEgress" = field(repr=False)
    _closed: bool = field(default=False, repr=False)

    @property
    def expired(self) -> bool:
        return self._manager._now() >= self._manager._parse_time(self.grant.expires_at)

    def close(self) -> EgressGrant:
        if self._closed:
            if self.grant.status == "delete_failed":
                raise MediaEgressError(
                    "cleanup_unresolved", "临时外发副本仍未确认删除。",
                    "The temporary egress copy has not been confirmed deleted.",
                )
            return self.grant
        self._closed = True
        self.grant = self._manager._delete_lease(self)
        if self.grant.status != "deleted":
            raise MediaEgressError(
                "cleanup_unresolved", "临时外发副本删除失败，持久隔离已生效。",
                "Temporary egress deletion failed; persistent quarantine is active.",
            )
        return self.grant

    def __enter__(self) -> "ActiveMediaEgress":
        if self.expired:
            raise MediaEgressError("egress_expired", "外发地址已过期。", "The egress URL has expired.")
        return self

    def __exit__(self, exc_type: Any, exc: Any, traceback: Any) -> None:
        self.close()


@dataclass(frozen=True)
class JanitorReport:
    ok: bool
    resolved_keys: tuple[str, ...]
    unresolved_keys: tuple[str, ...]
    error_codes: tuple[str, ...]


class TemporaryMediaEgress:
    """Single-writer S3 egress manager with a shared on-disk recovery journal.

    A different manager instance treats an unresolved/active journal from an
    earlier owner as an orphan and removes it before allowing new egress. This
    fail-closed single-writer policy avoids deleting another live process's copy.
    """

    def __init__(self, storage: S3Storage, *, quarantine_dir: str | Path,
                 url_ttl_s: int = 300,
                 clock: Callable[[], datetime] | None = None,
                 endpoint_validator: Callable[[str, Any], str] = validate_endpoint,
                 settings: Any = None) -> None:
        if isinstance(storage, LocalStorage) or not isinstance(storage, S3Storage):
            raise MediaEgressError(
                "storage_not_s3", "真实外发只允许 S3 兼容存储。",
                "Real media egress requires S3-compatible object storage.",
            )
        if not 1 <= url_ttl_s <= 900:
            raise ValueError("url_ttl_s must be between 1 and 900 seconds")
        self.storage = storage
        self.quarantine_dir = Path(quarantine_dir)
        self.quarantine_dir.mkdir(parents=True, exist_ok=True)
        self.url_ttl_s = url_ttl_s
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._endpoint_validator = endpoint_validator
        self._settings = settings
        self._owner = f"{os.getpid()}-{uuid.uuid4().hex}"
        self._leases: dict[str, ActiveMediaEgress] = {}
        self._lock = threading.RLock()
        self._validate_public_https(storage.endpoint)
        self.last_janitor_report = self.janitor()

    @staticmethod
    def _now_static(clock: Callable[[], datetime]) -> datetime:
        value = clock()
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

    def _now(self) -> datetime:
        return self._now_static(self._clock)

    @staticmethod
    def _parse_time(value: str) -> datetime:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)

    @staticmethod
    def _iso(value: datetime) -> str:
        return value.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")

    @staticmethod
    def _valid_key(key: str) -> bool:
        parts = key.split("/")
        return (
            len(parts) == 6 and parts[0] == "tasks" and parts[4] == _MARKER
            and all(_SAFE_SEGMENT.fullmatch(segment) for segment in parts[1:4])
            and bool(parts[5]) and parts[5] not in {".", ".."}
            and all(character.isalnum() or character in "_.-" for character in parts[5])
        )

    def _validate_public_https(self, url: str) -> None:
        try:
            parsed = urlsplit(url)
        except ValueError as exc:
            raise MediaEgressError("storage_url_blocked", "存储地址无效。", "The storage URL was invalid.") from exc
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
            raise MediaEgressError(
                "storage_url_blocked", "外发存储必须是公网 HTTPS 且不得内嵌凭证。",
                "Egress storage must use public HTTPS without embedded credentials.",
            )
        try:
            address = ipaddress.ip_address(parsed.hostname.split("%", 1)[0])
        except ValueError:
            address = None
        if address is not None and not address.is_global:
            raise MediaEgressError(
                "storage_url_blocked", "外发存储不得指向私网或环回地址。",
                "Egress storage must not point to a private or loopback address.",
            )
        blocked = self._endpoint_validator(url, self._settings)
        if blocked:
            raise MediaEgressError(
                "storage_url_blocked", "外发存储地址未通过网络安全策略。",
                "The egress storage URL was rejected by network policy.",
            )

    def _validate_presigned_url(self, url: str) -> None:
        self._validate_public_https(url)
        query = parse_qs(urlsplit(url).query, keep_blank_values=True)
        lowered = {key.lower(): values for key, values in query.items()}
        signature_keys = {"x-amz-signature", "signature", "x-oss-signature", "q-signature"}
        expiry_keys = {"x-amz-expires", "expires", "x-oss-expires"}
        if not signature_keys.intersection(lowered) or not expiry_keys.intersection(lowered):
            raise MediaEgressError(
                "presign_invalid", "外发地址不是限时签名地址。", "The egress URL was not a signed temporary URL.",
            )
        if "x-amz-expires" in lowered:
            try:
                expires_s = int(lowered["x-amz-expires"][0])
            except (ValueError, IndexError) as exc:
                raise MediaEgressError(
                    "presign_invalid", "外发地址有效期无效。", "The egress URL expiry was invalid.",
                ) from exc
            if not 0 < expires_s <= self.url_ttl_s:
                raise MediaEgressError(
                    "presign_invalid", "外发地址有效期超过批准上限。", "The egress URL expiry exceeded its approved TTL.",
                )

    @contextmanager
    def _file_lock(self) -> Iterator[None]:
        lock_path = self.quarantine_dir / ".egress.lock"
        with self._lock, lock_path.open("a+", encoding="utf-8") as handle:
            try:
                os.chmod(lock_path, 0o600)
            except OSError:
                pass
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)

    def _record_path(self, record_id: str) -> Path:
        return self.quarantine_dir / f"{record_id}.json"

    def _write_record(self, record_id: str, record: dict[str, Any]) -> str:
        path = self._record_path(record_id)
        temporary = path.with_name(f".{path.name}.{self._owner}.tmp")
        temporary.write_text(json.dumps(record, ensure_ascii=False, sort_keys=True), encoding="utf-8")
        try:
            os.chmod(temporary, 0o600)
        except OSError:
            pass
        os.replace(temporary, path)
        return str(path)

    def _resolve_record(self, record_id: str, record: dict[str, Any]) -> None:
        resolved = {
            **record, "status": "resolved", "resolved_at": self._iso(self._now()),
            "owner": self._owner, "deletion_error": None,
        }
        self._write_record(record_id, resolved)

    def _unresolved_record(self, record_id: str, record: dict[str, Any], code: str) -> None:
        reason = LocalizedReason(
            reason_code=code,
            detail_zh="临时外发副本删除尚未确认；所有新外发已阻塞。",
            detail_en="Temporary egress deletion is unconfirmed; all new egress is blocked.",
        )
        self._write_record(record_id, {
            **record, "status": "unresolved", "owner": self._owner,
            "deletion_error": reason.model_dump(mode="json"),
        })

    @staticmethod
    def _is_missing_head_error(exc: Exception) -> bool:
        response = getattr(exc, "response", None)
        if isinstance(response, dict):
            status = response.get("ResponseMetadata", {}).get("HTTPStatusCode")
            code = response.get("Error", {}).get("Code")
            return status == 404 or str(code) in {"404", "NoSuchKey", "NotFound"}
        return isinstance(exc, FileNotFoundError)

    def _delete_and_verify(self, key: str) -> None:
        self.storage.delete(key)
        # S3Storage.head deliberately collapses all backend errors to None. Use
        # the underlying head_object here so a permission/network error cannot
        # be misreported as confirmed deletion.
        try:
            self.storage.client.head_object(Bucket=self.storage.bucket, Key=key)
        except Exception as exc:
            if self._is_missing_head_error(exc):
                return
            raise MediaEgressError(
                "delete_unverified", "删除后的对象状态无法确认。",
                "Object state after deletion could not be verified.",
            ) from exc
        raise MediaEgressError(
            "delete_unverified", "删除调用后对象仍存在。", "The object still existed after the delete call.",
        )

    def janitor(self) -> JanitorReport:
        """Retry journal cleanup and scan for marker-scoped orphan objects."""
        resolved: list[str] = []
        unresolved: list[str] = []
        errors: list[str] = []
        with self._file_lock():
            records: dict[str, dict[str, Any]] = {}
            for path in sorted(self.quarantine_dir.glob("*.json")):
                try:
                    record = json.loads(path.read_text(encoding="utf-8"))
                    key = record["storage_key"]
                    if not isinstance(key, str) or not self._valid_key(key):
                        raise ValueError("invalid quarantine key")
                except Exception:
                    unresolved.append(f"corrupt:{path.name}")
                    errors.append("quarantine_corrupt")
                    continue
                records[path.stem] = record
            try:
                objects = self.storage.list_prefix("tasks/")
                keys = [str(item["key"]) for item in objects if self._valid_key(str(item.get("key", "")))]
            except Exception:
                keys = []
                unresolved.append("<storage-scan>")
                errors.append("orphan_scan_failed")
            for key in keys:
                if key not in {record.get("storage_key") for record in records.values()}:
                    record_id = "orphan_" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:24]
                    records[record_id] = {
                        "storage_key": key, "status": "orphan", "created_at": self._iso(self._now()),
                    }
            active_keys = {
                lease.grant.storage_key for lease in self._leases.values()
                if not lease._closed and lease.grant.status in {"created", "active"}
            }
            for record_id, record in records.items():
                key = str(record["storage_key"])
                if record.get("status") == "resolved":
                    continue
                if key in active_keys and record.get("owner") == self._owner:
                    continue
                try:
                    self._delete_and_verify(key)
                except Exception as exc:
                    code = exc.code if isinstance(exc, MediaEgressError) else "delete_failed"
                    self._unresolved_record(record_id, record, code)
                    if key not in unresolved:
                        unresolved.append(key)
                    errors.append(code)
                else:
                    self._resolve_record(record_id, record)
                    resolved.append(key)
        report = JanitorReport(bool(not unresolved), tuple(resolved), tuple(unresolved), tuple(sorted(set(errors))))
        self.last_janitor_report = report
        return report

    def preflight(self) -> None:
        report = self.janitor()
        if not report.ok:
            raise MediaEgressError(
                "quarantine_active", "存在未解决外发副本或隔离记录，禁止新外发。",
                "Unresolved egress copies or quarantine records block new egress.",
            )

    def create(self, approval: MediaApproval, data: bytes | Path, *,
               content_type: str = "application/octet-stream") -> ActiveMediaEgress:
        task_id = approval.task_id or approval.attempt_id
        for value in (approval.tenant_id, approval.user_id, approval.case_id,
                      approval.attempt_id, task_id):
            if not _SAFE_SEGMENT.fullmatch(value):
                raise MediaEgressError(
                    "invalid_egress_scope", "外发租户、用户、案例或尝试标识无效。",
                    "The egress tenant, user, case, task, or attempt identifier was invalid.",
                )
        if len(approval.approval_ref) < 8 or not _SHA256.fullmatch(approval.source_content_sha256):
            raise MediaEgressError(
                "media_approval_invalid", "素材批准或内容哈希无效。", "Media approval or its content hash was invalid.",
            )
        actual_hash = self._content_hash(data)
        if actual_hash != approval.source_content_sha256:
            raise MediaEgressError(
                "media_hash_mismatch", "素材内容与批准哈希不一致。", "The media content did not match its approved hash.",
            )
        self.preflight()
        grant_id = "egress_" + uuid.uuid4().hex
        key = f"tasks/{approval.tenant_id}/{approval.user_id}/{task_id}/{_MARKER}/{grant_id}.media"
        record_id = grant_id
        created_at = self._now()
        record: dict[str, Any] = {
            "grant_id": grant_id, "storage_key": key, "status": "pending",
            "tenant_id": approval.tenant_id, "user_id": approval.user_id,
            "case_id": approval.case_id, "attempt_id": approval.attempt_id,
            "approval_ref": approval.approval_ref, "source_content_sha256": actual_hash,
            "created_at": self._iso(created_at), "owner": self._owner,
        }
        with self._file_lock():
            quarantine_ref = self._write_record(record_id, record)
            try:
                uploaded = self.storage.put(key, data, content_type=content_type,
                                            scope=(approval.tenant_id, approval.user_id))
                uploaded_hash = str(uploaded.get("sha256") or "")
                if uploaded_hash and uploaded_hash != actual_hash:
                    raise MediaEgressError(
                        "media_hash_mismatch", "上传副本与批准内容哈希不一致。",
                        "The uploaded copy did not match the approved content hash.",
                    )
                self._write_record(record_id, {**record, "status": "active"})
                url = self.storage.client.generate_presigned_url(
                    "get_object", Params={"Bucket": self.storage.bucket, "Key": key},
                    ExpiresIn=self.url_ttl_s,
                )
                self._validate_presigned_url(url)
            except Exception as exc:
                try:
                    self._delete_and_verify(key)
                except Exception:
                    self._unresolved_record(record_id, record, "delete_failed")
                else:
                    self._resolve_record(record_id, record)
                if isinstance(exc, MediaEgressError):
                    raise
                raise MediaEgressError(
                    "egress_create_failed", "临时外发副本创建失败。", "Temporary egress creation failed.",
                ) from exc
            grant = EgressGrant(
                grant_id=grant_id, tenant_id=approval.tenant_id, user_id=approval.user_id,
                case_id=approval.case_id, attempt_id=approval.attempt_id,
                approval_ref=approval.approval_ref, storage_key=key,
                url_sha256=hashlib.sha256(url.encode("utf-8")).hexdigest(),
                expires_at=self._iso(created_at + timedelta(seconds=self.url_ttl_s)),
                status="active", quarantine_ref=quarantine_ref, deleted_at=None,
                deletion_error=None,
            )
            lease = ActiveMediaEgress(grant=grant, url=url, _manager=self)
            self._leases[grant_id] = lease
            return lease

    @staticmethod
    def _content_hash(data: bytes | Path) -> str:
        digest = hashlib.sha256()
        if isinstance(data, Path):
            with data.open("rb") as handle:
                while chunk := handle.read(1024 * 1024):
                    digest.update(chunk)
        elif isinstance(data, bytes):
            digest.update(data)
        else:
            raise TypeError("egress data must be bytes or a Path")
        return digest.hexdigest()

    def _delete_lease(self, lease: ActiveMediaEgress) -> EgressGrant:
        grant = lease.grant
        record_id = grant.grant_id
        with self._file_lock():
            try:
                record = json.loads(Path(grant.quarantine_ref or "").read_text(encoding="utf-8"))
            except Exception:
                record = {"grant_id": grant.grant_id, "storage_key": grant.storage_key, "owner": self._owner}
            try:
                self._delete_and_verify(grant.storage_key)
            except Exception as exc:
                code = exc.code if isinstance(exc, MediaEgressError) else "delete_failed"
                reason = LocalizedReason(
                    reason_code=code,
                    detail_zh="临时副本删除失败或未确认；隔离记录将阻塞后续外发。",
                    detail_en="Temporary-copy deletion failed or was unverified; quarantine blocks later egress.",
                )
                self._unresolved_record(record_id, record, code)
                return grant.model_copy(update={"status": "delete_failed", "deletion_error": reason})
            deleted_at = self._iso(self._now())
            self._resolve_record(record_id, record)
            self._leases.pop(grant.grant_id, None)
            return grant.model_copy(update={
                "status": "deleted", "deleted_at": deleted_at, "deletion_error": None,
            })

    def run_with_egress(self, approval: MediaApproval, data: bytes | Path,
                        operation: Callable[[str], Any], *,
                        content_type: str = "application/octet-stream") -> tuple[Any, EgressGrant]:
        """Run an operation and delete the copy in ``finally`` on every path."""
        lease = self.create(approval, data, content_type=content_type)
        try:
            result = operation(lease.url)
            if lease.expired:
                raise MediaEgressError("egress_expired", "外发地址已过期。", "The egress URL expired during the operation.")
        finally:
            # If deletion fails, close raises and the persistent record remains
            # unresolved. A success is never fabricated from a failed cleanup.
            grant = lease.close()
        return result, grant


__all__ = [
    "ActiveMediaEgress", "JanitorReport", "MediaApproval", "MediaEgressError",
    "TemporaryMediaEgress",
]
