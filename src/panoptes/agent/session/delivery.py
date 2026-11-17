"""043 T055: fail-closed validation for real session delivery artifacts.

``state.py`` owns the public DeliveryState contract.  This module adds the I/O
that an immutable contract cannot perform: scoped artifact resolution, safe local
file reads, MIME/SHA-256/size/timestamp checks and Claim-reference freshness.
Every successful transition returns a new DeliveryState revision; inputs are not
mutated.

The local resolver is deliberately small and offline-testable.  Production
adapters may implement the same resolver protocols for object storage, but they
must scope *both* tenant and user before returning a record.  Missing and denied
artifacts are intentionally indistinguishable.  ``download_ref`` is an opaque,
already-authorized endpoint reference: this module never returns a local path,
public media URL, embedded bytes or credentials.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
import errno
from hashlib import sha256
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
from typing import Any, Literal, Protocol
from urllib.parse import parse_qsl, urlsplit
import zipfile

from .contracts import LocalizedText, Reason
from .errors import SessionError, SessionNotFound
from .state import (
    ArtifactRef,
    DeliveryAlternative,
    DeliveryItem,
    DeliveryState,
    DeliveryValidation,
)

_CHUNK_BYTES = 64 * 1024
_STRUCTURED_CONTENT_LIMIT = 16 * 1024 * 1024
_DELIVERY_ID_SUFFIX = re.compile(r"_r\d+$")
_ACTIVE_VALIDATION_STATUSES = frozenset({"validating", "delivered"})
_DECLARED_OPTIONAL_STATUSES = frozenset({"missing", "failed", "cancelled", "superseded"})
_NOT_FOUND_CODES = frozenset({
    "artifact_not_found",
    "unsafe_artifact_path",
    "artifact_missing",
    "artifact_not_regular_file",
    "artifact_read_failed",
    "artifact_changed_during_validation",
    "invalid_download_ref",
})
_SECRET_QUERY_KEYS = frozenset({
    "access_token",
    "api_key",
    "apikey",
    "auth",
    "credential",
    "key",
    "signature",
    "sig",
    "token",
    "x-amz-credential",
    "x-amz-signature",
})


class DeliveryNotFound(SessionNotFound):
    """Missing, denied, unsafe and stale downloads share the existing 404 shape."""


class DeliveryIncompleteError(SessionError):
    """A real artifact exists but failed integrity or delivery completion gates."""

    def __init__(self, *, alternatives: Iterable[DeliveryAlternative | Mapping[str, Any]] = ()) -> None:
        safe_alternatives = [
            item.model_dump(mode="json") if isinstance(item, DeliveryAlternative) else dict(item)
            for item in alternatives
        ]
        details = {"alternatives": safe_alternatives} if safe_alternatives else {}
        super().__init__("delivery_incomplete", status=422, details=details)


@dataclass(frozen=True)
class ArtifactRecord:
    """Trusted storage metadata plus a root-relative local object key.

    ``claim_revisions`` and ``claim_as_of`` pin the exact Claim revisions read by
    a generated artifact.  They are mandatory whenever a DeliveryItem names
    ``requested_claim_ids``; merely naming a current Claim is not provenance.
    """

    artifact_id: str
    tenant_id: str
    user_id: str
    kind: str
    object_key: str
    sha256: str
    content_type: str
    size_bytes: int
    download_ref: str
    created_at: datetime
    updated_at: datetime
    claim_revisions: dict[str, int] = field(default_factory=dict)
    claim_as_of: dict[str, datetime] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for name in (
            "artifact_id",
            "tenant_id",
            "user_id",
            "kind",
            "object_key",
            "sha256",
            "content_type",
            "download_ref",
        ):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be a non-empty string")
        if isinstance(self.size_bytes, bool) or not isinstance(self.size_bytes, int) or self.size_bytes < 0:
            raise ValueError("size_bytes must be a non-negative integer")
        created = _aware(self.created_at)
        updated = _aware(self.updated_at)
        if updated < created:
            raise ValueError("artifact updated_at must not precede created_at")
        for claim_id, revision in self.claim_revisions.items():
            if not claim_id or isinstance(revision, bool) or not isinstance(revision, int) or revision < 1:
                raise ValueError("claim_revisions must contain positive integer revisions")


@dataclass
class ClaimRecord:
    """Minimum authorized Claim projection needed for delivery freshness checks."""

    claim_id: str
    tenant_id: str
    user_id: str
    revision: int
    as_of: datetime
    lifecycle_state: Literal["active", "withdrawn"] = "active"

    def __post_init__(self) -> None:
        if not self.claim_id or not self.tenant_id or not self.user_id:
            raise ValueError("claim_id, tenant_id and user_id are required")
        if isinstance(self.revision, bool) or not isinstance(self.revision, int) or self.revision < 1:
            raise ValueError("Claim revision must be a positive integer")
        _aware(self.as_of)


class ArtifactResolver(Protocol):
    def resolve_artifact(
        self,
        *,
        tenant_id: str,
        user_id: str,
        artifact_id: str,
    ) -> ArtifactRecord | Mapping[str, Any] | None: ...


class ClaimResolver(Protocol):
    def resolve_claim(
        self,
        *,
        tenant_id: str,
        user_id: str,
        claim_id: str,
    ) -> ClaimRecord | Mapping[str, Any] | None: ...


def _coerce_artifact(value: ArtifactRecord | Mapping[str, Any]) -> ArtifactRecord:
    if isinstance(value, ArtifactRecord):
        return value
    if not isinstance(value, Mapping):
        raise ValueError("invalid artifact record")
    payload = dict(value)
    if not payload.get("object_key"):
        payload["object_key"] = payload.pop("path", None) or payload.pop("key", None)
    return ArtifactRecord(**payload)


def _coerce_claim(value: ClaimRecord | Mapping[str, Any]) -> ClaimRecord:
    if isinstance(value, ClaimRecord):
        return value
    if not isinstance(value, Mapping):
        raise ValueError("invalid Claim record")
    return ClaimRecord(**dict(value))


class LocalArtifactResolver:
    """In-memory metadata resolver with composite tenant+user+id lookup keys."""

    def __init__(
        self,
        artifacts: Iterable[ArtifactRecord | Mapping[str, Any]] = (),
        *,
        claims: Iterable[ClaimRecord | Mapping[str, Any]] = (),
    ) -> None:
        self._artifacts: dict[tuple[str, str, str], ArtifactRecord] = {}
        self._claims: dict[tuple[str, str, str], ClaimRecord] = {}
        for value in artifacts:
            record = _coerce_artifact(value)
            key = (record.tenant_id, record.user_id, record.artifact_id)
            if key in self._artifacts:
                raise ValueError("duplicate artifact identity in owner scope")
            self._artifacts[key] = record
        for value in claims:
            claim = _coerce_claim(value)
            key = (claim.tenant_id, claim.user_id, claim.claim_id)
            if key in self._claims:
                raise ValueError("duplicate Claim identity in owner scope")
            self._claims[key] = claim

    def resolve_artifact(
        self,
        *,
        tenant_id: str,
        user_id: str,
        artifact_id: str,
    ) -> ArtifactRecord | None:
        return self._artifacts.get((tenant_id, user_id, artifact_id))

    def resolve_claim(
        self,
        *,
        tenant_id: str,
        user_id: str,
        claim_id: str,
    ) -> ClaimRecord | None:
        return self._claims.get((tenant_id, user_id, claim_id))


@dataclass
class _Check:
    exists: bool = True
    schema_valid: bool = True
    content_valid: bool = True
    references_valid: bool = True
    stale: bool = False
    errors: set[str] = field(default_factory=set)

    def fail(
        self,
        code: str,
        *,
        exists: bool | None = None,
        schema: bool | None = None,
        content: bool | None = None,
        references: bool | None = None,
        stale: bool = False,
    ) -> None:
        self.errors.add(code)
        if exists is not None:
            self.exists = self.exists and exists
        if schema is not None:
            self.schema_valid = self.schema_valid and schema
        if content is not None:
            self.content_valid = self.content_valid and content
        if references is not None:
            self.references_valid = self.references_valid and references
        self.stale = self.stale or stale


@dataclass(frozen=True)
class _FileRead:
    content: bytes | None
    prefix: bytes
    digest: str
    size_bytes: int
    modified_at: datetime


def _aware(value: datetime) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("an aware datetime is required")
    return value.astimezone(UTC)


def _normalize_content_type(value: str) -> str:
    return value.split(";", 1)[0].strip().lower()


def _safe_object_key(value: str) -> bool:
    if not value or value.startswith(("/", "\\")) or "\\" in value or "\x00" in value:
        return False
    parts = PurePosixPath(value).parts
    return bool(parts) and all(part not in {"", ".", ".."} for part in parts)


def _key_in_owner_scope(key: str, tenant_id: str, user_id: str) -> bool:
    if not tenant_id or not user_id or "/" in tenant_id or "/" in user_id or "\\" in tenant_id or "\\" in user_id:
        return False
    scoped_prefixes = (
        f"tasks/{tenant_id}/{user_id}/",
        f"videos/{tenant_id}/{user_id}/",
        f"images/{tenant_id}/{user_id}/",
        f"artifacts/{tenant_id}/{user_id}/",
        f"deliveries/{tenant_id}/{user_id}/",
        f"{tenant_id}/{user_id}/",
    )
    return key.startswith(scoped_prefixes)


def _safe_download_ref(value: str) -> bool:
    if not value or value != value.strip() or "\\" in value or "\x00" in value:
        return False
    try:
        parsed = urlsplit(value)
        path_parts = PurePosixPath(parsed.path).parts
        if parsed.scheme or parsed.netloc or any(part in {"", ".", ".."} for part in path_parts):
            return False
        if parsed.path.startswith("/") and not parsed.path.startswith("/api/"):
            return False
        for key, _ in parse_qsl(parsed.query, keep_blank_values=True):
            normalized = key.lower()
            if normalized in _SECRET_QUERY_KEYS or normalized.endswith(("_token", "_signature", "_key")):
                return False
    except (TypeError, ValueError):
        return False
    return True


def _canonical_kind(value: str) -> str | None:
    normalized = value.strip().lower().replace("-", "_")
    aliases = {
        "screenshot": "screenshot",
        "frame": "screenshot",
        "image": "screenshot",
        "keyframe": "screenshot",
        "clip": "clip",
        "video": "clip",
        "video_clip": "clip",
        "list": "list",
        "ledger": "list",
        "rows": "list",
        "report": "report",
        "annotation": "annotation",
        "annotations": "annotation",
        "annotated_video": "annotation",
        "dossier": "dossier",
        "bundle": "dossier",
        "evidence_bundle": "dossier",
    }
    return aliases.get(normalized)


def _read_regular_file(root: Path, object_key: str) -> _FileRead:
    """Reject lexical traversal and every symlink component before streaming.

    O_NOFOLLOW plus inode/stat comparisons closes the usual final-component race.
    A path replacement during the read invalidates the result instead of allowing
    a hash computed from one inode to authorize another inode.
    """

    candidate = root.joinpath(*PurePosixPath(object_key).parts)
    current = root
    parts = PurePosixPath(object_key).parts
    for index, part in enumerate(parts):
        current = current / part
        if current.is_symlink():
            raise PermissionError("symlink component")
        if index < len(parts) - 1 and not current.is_dir():
            raise FileNotFoundError(object_key)
    resolved = candidate.resolve(strict=True)
    try:
        resolved.relative_to(root)
    except ValueError as exc:
        raise PermissionError("resolved path escapes artifact root") from exc

    flags = os.O_RDONLY
    if hasattr(os, "O_BINARY"):
        flags |= os.O_BINARY
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    try:
        descriptor = os.open(candidate, flags)
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            raise PermissionError("final symlink") from exc
        raise
    try:
        first = os.fstat(descriptor)
        if not stat.S_ISREG(first.st_mode):
            raise IsADirectoryError(object_key)
        path_stat = os.stat(candidate, follow_symlinks=False)
        if (path_stat.st_dev, path_stat.st_ino) != (first.st_dev, first.st_ino):
            raise RuntimeError("artifact replaced before read")

        digest = sha256()
        prefix = bytearray()
        content = bytearray() if first.st_size <= _STRUCTURED_CONTENT_LIMIT else None
        while True:
            chunk = os.read(descriptor, _CHUNK_BYTES)
            if not chunk:
                break
            digest.update(chunk)
            if len(prefix) < _CHUNK_BYTES:
                prefix.extend(chunk[: _CHUNK_BYTES - len(prefix)])
            if content is not None:
                content.extend(chunk)
        last = os.fstat(descriptor)
        final_path_stat = os.stat(candidate, follow_symlinks=False)
        if (
            (last.st_dev, last.st_ino, last.st_size, last.st_mtime_ns)
            != (first.st_dev, first.st_ino, first.st_size, first.st_mtime_ns)
            or (final_path_stat.st_dev, final_path_stat.st_ino) != (first.st_dev, first.st_ino)
            or candidate.is_symlink()
        ):
            raise RuntimeError("artifact changed during read")
        modified_at = datetime.fromtimestamp(last.st_mtime_ns / 1_000_000_000, tz=UTC)
        return _FileRead(
            content=None if content is None else bytes(content),
            prefix=bytes(prefix),
            digest=digest.hexdigest(),
            size_bytes=last.st_size,
            modified_at=modified_at,
        )
    finally:
        os.close(descriptor)


def _json_content(content: bytes | None) -> Any:
    if content is None:
        raise ValueError("structured artifact is too large to validate in memory")
    return json.loads(content.decode("utf-8"))


def _content_matches(kind: str, declared_type: str, read: _FileRead) -> tuple[bool, bool]:
    """Return (content_type_ok, structured_schema_ok) from actual bytes."""

    prefix = read.prefix
    content_type = _normalize_content_type(declared_type)
    schema_ok = True
    if kind == "screenshot":
        signatures = {
            "image/png": prefix.startswith(b"\x89PNG\r\n\x1a\n"),
            "image/jpeg": prefix.startswith(b"\xff\xd8\xff"),
            "image/webp": prefix.startswith(b"RIFF") and prefix[8:12] == b"WEBP",
            "image/gif": prefix.startswith((b"GIF87a", b"GIF89a")),
        }
        return signatures.get(content_type, False), schema_ok
    if kind in {"clip", "annotation"} and content_type.startswith("video/"):
        signatures = {
            "video/mp4": len(prefix) >= 12 and prefix[4:8] == b"ftyp",
            "video/quicktime": len(prefix) >= 12 and prefix[4:8] == b"ftyp",
            "video/webm": prefix.startswith(b"\x1a\x45\xdf\xa3"),
        }
        return signatures.get(content_type, False), schema_ok
    if kind == "annotation" and content_type.startswith("image/"):
        return _content_matches("screenshot", content_type, read)
    if content_type == "application/pdf" and kind in {"report", "dossier"}:
        return prefix.startswith(b"%PDF-"), schema_ok
    if content_type == "application/zip" and kind == "dossier":
        valid = prefix.startswith((b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08"))
        if valid and read.content is not None:
            try:
                with zipfile.ZipFile(io.BytesIO(read.content)) as archive:
                    valid = bool(archive.namelist()) and archive.testzip() is None
            except (OSError, zipfile.BadZipFile):
                valid = False
        elif valid:
            schema_ok = False
        return valid, schema_ok
    if content_type in {"application/gzip", "application/x-gzip"} and kind == "dossier":
        return prefix.startswith(b"\x1f\x8b"), schema_ok
    if content_type == "application/json" and kind in {"list", "report", "annotation", "dossier"}:
        try:
            parsed = _json_content(read.content)
            if kind == "list":
                schema_ok = isinstance(parsed, list)
            elif kind in {"report", "dossier"}:
                schema_ok = isinstance(parsed, dict)
            else:
                schema_ok = isinstance(parsed, (dict, list))
        except (UnicodeDecodeError, ValueError, TypeError, json.JSONDecodeError):
            schema_ok = False
        return schema_ok, schema_ok
    if content_type in {"application/x-ndjson", "application/ndjson"} and kind in {"list", "annotation"}:
        try:
            if read.content is None:
                return False, False
            lines = read.content.decode("utf-8").splitlines()
            schema_ok = bool(lines) and all(line.strip() for line in lines)
            if schema_ok:
                for line in lines:
                    json.loads(line)
        except (UnicodeDecodeError, ValueError, TypeError, json.JSONDecodeError):
            schema_ok = False
        return schema_ok, schema_ok
    if content_type in {"text/csv", "text/plain", "text/markdown", "text/html"} and kind in {
        "list",
        "report",
        "annotation",
    }:
        try:
            if read.content is None:
                return False, False
            schema_ok = bool(read.content.decode("utf-8").strip())
        except UnicodeDecodeError:
            schema_ok = False
        return schema_ok, schema_ok
    return False, schema_ok


def _failure_text(code: str) -> tuple[str, str]:
    texts = {
        "artifact_not_found": (
            "真实产物不存在或当前主体不可访问；不能用文字摘要替代。",
            "The real artifact is missing or inaccessible to this principal; a text summary is not a substitute.",
        ),
        "artifact_hash_mismatch": (
            "真实文件 SHA-256 与登记值不符，交付完整性校验失败。",
            "The real file SHA-256 differs from its registered value; delivery integrity validation failed.",
        ),
        "artifact_size_mismatch": (
            "真实文件大小与登记值不符，交付完整性校验失败。",
            "The real file size differs from its registered value; delivery integrity validation failed.",
        ),
        "artifact_type_mismatch": (
            "真实文件类型与交付类型或 content_type 不符。",
            "The real file type does not match the delivery kind or declared content_type.",
        ),
        "unsafe_artifact_path": (
            "产物路径越界或包含符号链接，已失败关闭。",
            "The artifact path escapes its scope or contains a symlink; validation failed closed.",
        ),
        "artifact_modified_after_validation": (
            "文件在校验时间之后发生变化，旧校验已失效。",
            "The file changed after the validation timestamp; the old validation is stale.",
        ),
        "stale_claim_reference": (
            "交付引用的 Claim revision/as_of 已变化，旧交付必须重新生成。",
            "A referenced Claim revision/as_of changed; the old delivery must be regenerated.",
        ),
        "evidence_withdrawn": (
            "交付依赖的证据或 Claim 已撤回，旧交付已 superseded 并标 stale。",
            "Evidence or a Claim used by the delivery was withdrawn; the old delivery is superseded and stale.",
        ),
        "artifact_refs_required": (
            "承诺的文件交付没有真实 artifact 引用，文字回答不能替代文件。",
            "The promised file delivery has no real artifact reference; a text answer is not a substitute.",
        ),
    }
    return texts.get(code, (
        "真实产物未通过存在性、类型、归属、引用或完整性校验。",
        "The real artifact failed existence, type, ownership, reference or integrity validation.",
    ))


def _failure_reason(errors: Iterable[str], evidence_ids: Iterable[str] = ()) -> Reason:
    priority = (
        "evidence_withdrawn",
        "stale_claim_reference",
        "unsafe_artifact_path",
        "artifact_hash_mismatch",
        "artifact_size_mismatch",
        "artifact_type_mismatch",
        "artifact_modified_after_validation",
        "artifact_refs_required",
        "artifact_not_found",
    )
    present = set(errors)
    code = next((value for value in priority if value in present), sorted(present)[0] if present else "validation_failed")
    zh, en = _failure_text(code)
    return Reason(code=code, text=LocalizedText(zh=zh, en=en), evidence_ids=tuple(sorted(set(evidence_ids))))


def _default_alternative(code: str = "artifact_unavailable") -> DeliveryAlternative:
    capability = "report.regenerate" if code in {"evidence_withdrawn", "stale_claim_reference"} else "delivery.regenerate"
    return DeliveryAlternative(
        capability_id=capability,
        description=LocalizedText(
            zh="重新生成真实文件并再次执行完整性与引用校验；不要以文字摘要替代。",
            en="Regenerate the real file and repeat integrity/reference validation; do not substitute a text summary.",
        ),
    )


def _item_validation_passes(item: DeliveryItem) -> bool:
    validation = item.validation
    return bool(
        item.artifact_refs
        and validation.exists
        and validation.schema_valid
        and validation.content_valid
        and validation.references_valid
        and validation.bilingual_valid
        and validation.checked_at is not None
        and not validation.error_codes
        and item.created_at <= item.updated_at <= validation.checked_at
    )


def _reason_and_alternative_declared(item: DeliveryItem) -> bool:
    reason = item.missing_reason
    return bool(
        reason is not None
        and reason.text.zh.strip()
        and reason.text.en.strip()
        and item.alternatives
        and all(
            alternative.capability_id.strip()
            and alternative.description.zh.strip()
            and alternative.description.en.strip()
            for alternative in item.alternatives
        )
    )


def is_answerable(state: DeliveryState) -> bool:
    """Delivery-only complete-answer gate for a *freshly validated* state.

    It never promotes missing/failed/cancelled/building/superseded required items.
    Use ``DeliveryValidator.can_answer`` when filesystem revalidation is needed.
    """

    if state.status != "complete":
        return False
    for item in state.items:
        if item.validation.checked_at is not None and not item.updated_at <= item.validation.checked_at <= state.as_of:
            return False
        if item.status == "delivered":
            if not _item_validation_passes(item):
                return False
            continue
        if item.requirement == "required":
            return False
        if item.status not in _DECLARED_OPTIONAL_STATUSES or not _reason_and_alternative_declared(item):
            return False
    return True


def assert_answerable(state: DeliveryState) -> None:
    if not is_answerable(state):
        alternatives = tuple(
            alternative
            for item in state.items
            if item.status != "delivered"
            for alternative in item.alternatives
        )
        raise DeliveryIncompleteError(alternatives=alternatives)


def declare_missing(
    item: DeliveryItem,
    *,
    code: str,
    zh: str,
    en: str,
    alternative: DeliveryAlternative | None = None,
    checked_at: datetime,
    status: Literal["missing", "failed"] = "missing",
) -> DeliveryItem:
    """Declare an honest missing/failed file with bilingual, actionable recovery."""

    at = _aware(checked_at)
    payload = item.model_dump(mode="python")
    payload.update({
        "status": status,
        "validation": DeliveryValidation(
            exists=False,
            schema_valid=False,
            content_valid=False,
            references_valid=False,
            bilingual_valid=True,
            checked_at=at,
            error_codes=(code,),
        ),
        "missing_reason": Reason(code=code, text=LocalizedText(zh=zh, en=en)),
        "alternatives": (alternative or _default_alternative(code),),
        "updated_at": at,
    })
    return DeliveryItem.model_validate(payload)


def _next_state(
    state: DeliveryState,
    items: Iterable[DeliveryItem],
    *,
    checked_at: datetime,
) -> DeliveryState:
    at = _aware(checked_at)
    if at < state.as_of:
        raise ValueError("DeliveryState.as_of must not regress / as_of 不得倒退")
    values = tuple(items)
    if values == state.items and at == state.as_of:
        return state
    if not values or all(item.status == "pending" for item in values):
        collection_status = "pending"
    elif all(item.status == "cancelled" for item in values):
        collection_status = "cancelled"
    elif all(
        item.status == "delivered"
        if item.requirement == "required"
        else item.status in {"delivered", *_DECLARED_OPTIONAL_STATUSES}
        for item in values
    ):
        collection_status = "complete"
    else:
        collection_status = "partial"
    payload = state.model_dump(mode="python")
    revision = state.revision + 1
    payload.update({
        "delivery_state_id": _DELIVERY_ID_SUFFIX.sub("", state.delivery_state_id) + f"_r{revision}",
        "revision": revision,
        "as_of": at,
        "items": values,
        "status": collection_status,
    })
    return DeliveryState.model_validate(payload)


def _supersede_item(
    item: DeliveryItem,
    *,
    code: str,
    checked_at: datetime,
    alternative: DeliveryAlternative | None = None,
) -> DeliveryItem:
    at = _aware(checked_at)
    errors = tuple(sorted({*item.validation.error_codes, "stale", code}))
    validation = item.validation.model_copy(update={
        "references_valid": False,
        "checked_at": at,
        "error_codes": errors,
    })
    alternatives = item.alternatives or ((alternative or _default_alternative(code)),)
    if alternative is not None and alternative not in alternatives:
        alternatives = (*alternatives, alternative)
    payload = item.model_dump(mode="python")
    payload.update({
        "status": "superseded",
        "validation": validation,
        "missing_reason": _failure_reason((code,), (item.delivery_id,)),
        "alternatives": alternatives,
        "updated_at": at,
    })
    return DeliveryItem.model_validate(payload)


def supersede_withdrawn_deliveries(
    state: DeliveryState,
    *,
    withdrawn_ids: Iterable[str],
    checked_at: datetime,
    alternative: DeliveryAlternative | None = None,
) -> DeliveryState:
    """Append a stale/superseded revision for every directly dependent delivery.

    The old state and old artifacts remain untouched for audit.  ``stale`` is an
    error-code marker because the frozen DeliveryItem status enum deliberately
    uses ``superseded`` rather than adding a contract-breaking status value.
    """

    withdrawn = {value for value in withdrawn_ids if value}
    if not withdrawn:
        return state
    changed = False
    items: list[DeliveryItem] = []
    for item in state.items:
        references = {item.delivery_id, *item.requested_claim_ids, *(ref.artifact_id for ref in item.artifact_refs)}
        if references & withdrawn:
            if item.status == "superseded" and "stale" in item.validation.error_codes:
                items.append(item)
            else:
                items.append(_supersede_item(
                    item,
                    code="evidence_withdrawn",
                    checked_at=checked_at,
                    alternative=alternative,
                ))
                changed = True
        else:
            items.append(item)
    if not changed:
        return state
    return _next_state(state, items, checked_at=checked_at)


class DeliveryValidator:
    """Real-file DeliveryState validator and authorized-download facade."""

    def __init__(
        self,
        *,
        root: str | Path,
        resolver: ArtifactResolver,
        claim_resolver: ClaimResolver | None = None,
    ) -> None:
        self.root = Path(root).resolve()
        self.resolver = resolver
        self.claim_resolver = claim_resolver or (
            resolver if callable(getattr(resolver, "resolve_claim", None)) else None
        )

    def _artifact(
        self,
        *,
        tenant_id: str,
        user_id: str,
        artifact_id: str,
    ) -> tuple[ArtifactRecord | None, str | None]:
        try:
            raw = self.resolver.resolve_artifact(
                tenant_id=tenant_id,
                user_id=user_id,
                artifact_id=artifact_id,
            )
        except Exception:
            return None, "artifact_not_found"
        if raw is None:
            return None, "artifact_not_found"
        try:
            record = _coerce_artifact(raw)
        except (TypeError, ValueError):
            return None, "artifact_record_invalid"
        if record.artifact_id != artifact_id or (record.tenant_id, record.user_id) != (tenant_id, user_id):
            return None, "artifact_not_found"
        return record, None

    def _claim(
        self,
        *,
        tenant_id: str,
        user_id: str,
        claim_id: str,
    ) -> ClaimRecord | None:
        if self.claim_resolver is None:
            return None
        try:
            raw = self.claim_resolver.resolve_claim(
                tenant_id=tenant_id,
                user_id=user_id,
                claim_id=claim_id,
            )
            if raw is None:
                return None
            claim = _coerce_claim(raw)
        except Exception:
            return None
        if (claim.claim_id, claim.tenant_id, claim.user_id) != (claim_id, tenant_id, user_id):
            return None
        return claim

    def _check_claims(
        self,
        item: DeliveryItem,
        record: ArtifactRecord,
        check: _Check,
        *,
        tenant_id: str,
        user_id: str,
        checked_at: datetime,
    ) -> None:
        for claim_id in item.requested_claim_ids:
            revision = record.claim_revisions.get(claim_id)
            pinned_as_of = record.claim_as_of.get(claim_id)
            if revision is None or pinned_as_of is None:
                check.fail("claim_revision_required", references=False)
                continue
            claim = self._claim(tenant_id=tenant_id, user_id=user_id, claim_id=claim_id)
            if claim is None:
                check.fail("claim_reference_unavailable", references=False)
                continue
            if claim.lifecycle_state == "withdrawn":
                check.fail("evidence_withdrawn", references=False, stale=True)
                check.fail("stale", references=False, stale=True)
                continue
            if claim.revision != revision or _aware(claim.as_of) != _aware(pinned_as_of):
                check.fail("stale_claim_reference", references=False, stale=True)
                check.fail("stale", references=False, stale=True)
            elif _aware(claim.as_of) > checked_at:
                check.fail("claim_reference_not_visible", references=False)

    def _check_artifact(
        self,
        item: DeliveryItem,
        expected: ArtifactRef,
        *,
        tenant_id: str,
        user_id: str,
        checked_at: datetime,
    ) -> _Check:
        check = _Check()
        record, resolution_error = self._artifact(
            tenant_id=tenant_id,
            user_id=user_id,
            artifact_id=expected.artifact_id,
        )
        if record is None:
            check.fail(resolution_error or "artifact_not_found", exists=False, content=False, references=False)
            return check

        expected_kind = _canonical_kind(item.kind)
        expected_ref_kind = _canonical_kind(expected.kind)
        actual_record_kind = _canonical_kind(record.kind)
        if expected_kind is None or expected_ref_kind != expected_kind or actual_record_kind != expected_kind:
            check.fail("artifact_kind_mismatch", content=False, references=False)
        if _normalize_content_type(expected.content_type) != _normalize_content_type(record.content_type):
            check.fail("artifact_content_type_mismatch", content=False, references=False)
        if expected.sha256.lower() != record.sha256.lower():
            check.fail("artifact_hash_mismatch", content=False)
        if expected.size_bytes != record.size_bytes:
            check.fail("artifact_size_mismatch", content=False)
        if expected.download_ref != record.download_ref:
            check.fail("download_ref_mismatch", references=False)
        if not _safe_download_ref(record.download_ref):
            check.fail("invalid_download_ref", references=False)
        try:
            created = _aware(record.created_at)
            updated = _aware(record.updated_at)
            if created > checked_at or updated > checked_at:
                check.fail("artifact_timestamp_invalid", content=False)
        except ValueError:
            check.fail("artifact_timestamp_invalid", content=False)

        if not _safe_object_key(record.object_key) or not _key_in_owner_scope(
            record.object_key,
            tenant_id,
            user_id,
        ):
            check.fail("unsafe_artifact_path", exists=False, content=False, references=False)
            return check
        try:
            read = _read_regular_file(self.root, record.object_key)
        except PermissionError:
            check.fail("unsafe_artifact_path", exists=False, content=False, references=False)
            return check
        except (FileNotFoundError, IsADirectoryError):
            check.fail("artifact_missing", exists=False, content=False, references=False)
            return check
        except RuntimeError:
            check.fail("artifact_changed_during_validation", exists=False, content=False, references=False)
            return check
        except OSError:
            check.fail("artifact_read_failed", exists=False, content=False, references=False)
            return check

        if read.size_bytes != record.size_bytes or read.size_bytes != expected.size_bytes:
            check.fail("artifact_size_mismatch", content=False)
        if read.digest.lower() != record.sha256.lower() or read.digest.lower() != expected.sha256.lower():
            check.fail("artifact_hash_mismatch", content=False)
        if read.modified_at > checked_at:
            check.fail("artifact_modified_after_validation", content=False)
        content_type_ok, schema_ok = _content_matches(expected_kind or item.kind, record.content_type, read)
        if not content_type_ok:
            check.fail("artifact_type_mismatch", content=False)
        if not schema_ok:
            check.fail("artifact_schema_invalid", schema=False)
        self._check_claims(
            item,
            record,
            check,
            tenant_id=tenant_id,
            user_id=user_id,
            checked_at=checked_at,
        )
        return check

    def validate_item(
        self,
        item: DeliveryItem,
        *,
        tenant_id: str,
        user_id: str,
        checked_at: datetime,
    ) -> DeliveryItem:
        at = _aware(checked_at)
        if item.status not in _ACTIVE_VALIDATION_STATUSES:
            return item
        if not tenant_id or not user_id:
            raise ValueError("tenant_id and user_id are required")

        aggregate = _Check()
        if not item.artifact_refs:
            aggregate.fail("artifact_refs_required", exists=False, content=False, references=False)
        if item.created_at > item.updated_at or item.updated_at > at:
            aggregate.fail("delivery_timestamp_invalid", content=False)
        for reference in item.artifact_refs:
            current = self._check_artifact(
                item,
                reference,
                tenant_id=tenant_id,
                user_id=user_id,
                checked_at=at,
            )
            aggregate.exists = aggregate.exists and current.exists
            aggregate.schema_valid = aggregate.schema_valid and current.schema_valid
            aggregate.content_valid = aggregate.content_valid and current.content_valid
            aggregate.references_valid = aggregate.references_valid and current.references_valid
            aggregate.stale = aggregate.stale or current.stale
            aggregate.errors.update(current.errors)

        errors = set(aggregate.errors) | set(item.validation.error_codes)
        previous_checks = {
            "exists": item.validation.exists,
            "schema_valid": item.validation.schema_valid,
            "content_valid": item.validation.content_valid,
            "references_valid": item.validation.references_valid,
            "bilingual_valid": item.validation.bilingual_valid,
        }
        for name, valid in previous_checks.items():
            if not valid:
                errors.add(f"validation_{name}_false")
        if not item.title.zh.strip() or not item.title.en.strip():
            errors.add("validation_bilingual_valid_false")

        if aggregate.stale:
            code = "evidence_withdrawn" if "evidence_withdrawn" in errors else "stale_claim_reference"
            return _supersede_item(item, code=code, checked_at=at)

        passed = not errors and all(previous_checks.values())
        validation = DeliveryValidation(
            exists=aggregate.exists and item.validation.exists,
            schema_valid=aggregate.schema_valid and item.validation.schema_valid,
            content_valid=aggregate.content_valid and item.validation.content_valid,
            references_valid=aggregate.references_valid and item.validation.references_valid,
            bilingual_valid=item.validation.bilingual_valid and "validation_bilingual_valid_false" not in errors,
            checked_at=at,
            error_codes=tuple(sorted(errors)),
        )
        payload = item.model_dump(mode="python")
        if passed:
            payload.update({
                "status": "delivered",
                "validation": validation,
                "missing_reason": None,
                "alternatives": (),
                "updated_at": at,
            })
        else:
            reason = _failure_reason(errors, (ref.artifact_id for ref in item.artifact_refs))
            payload.update({
                "status": "failed",
                "validation": validation,
                "missing_reason": reason,
                "alternatives": item.alternatives or (_default_alternative(reason.code),),
                "updated_at": at,
            })
        return DeliveryItem.model_validate(payload)

    def validate_state(
        self,
        state: DeliveryState,
        *,
        tenant_id: str,
        user_id: str,
        checked_at: datetime,
    ) -> DeliveryState:
        items = tuple(
            self.validate_item(
                item,
                tenant_id=tenant_id,
                user_id=user_id,
                checked_at=checked_at,
            )
            for item in state.items
        )
        return _next_state(state, items, checked_at=checked_at)

    def can_answer(
        self,
        state: DeliveryState,
        *,
        tenant_id: str,
        user_id: str,
        checked_at: datetime,
    ) -> bool:
        return is_answerable(self.validate_state(
            state,
            tenant_id=tenant_id,
            user_id=user_id,
            checked_at=checked_at,
        ))

    def authorize_artifact_download(
        self,
        *,
        artifact_id: str,
        tenant_id: str,
        user_id: str,
        expected: ArtifactRef | None = None,
        checked_at: datetime | None = None,
    ) -> str:
        """Revalidate and return only the authorized opaque ``download_ref``."""

        if not tenant_id or not user_id:
            raise DeliveryNotFound()
        at = _aware(checked_at or datetime.now(UTC))
        record, resolution_error = self._artifact(
            tenant_id=tenant_id,
            user_id=user_id,
            artifact_id=artifact_id,
        )
        if record is None:
            if resolution_error == "artifact_record_invalid":
                raise DeliveryIncompleteError()
            raise DeliveryNotFound()
        reference = expected or ArtifactRef(
            artifact_id=record.artifact_id,
            kind=record.kind,
            sha256=record.sha256,
            content_type=record.content_type,
            size_bytes=record.size_bytes,
            download_ref=record.download_ref,
        )
        if reference.artifact_id != artifact_id:
            raise DeliveryNotFound()
        kind = _canonical_kind(reference.kind) or "report"
        probe = DeliveryItem(
            delivery_id="del_download",
            kind=kind,
            requirement="required",
            title=LocalizedText(zh="下载", en="Download"),
            status="validating",
            requested_claim_ids=(),
            artifact_refs=(reference,),
            validation=DeliveryValidation(
                exists=True,
                schema_valid=True,
                content_valid=True,
                references_valid=True,
                bilingual_valid=True,
                checked_at=at,
                error_codes=(),
            ),
            missing_reason=None,
            alternatives=(),
            created_at=record.created_at,
            updated_at=record.updated_at,
        )
        check = self._check_artifact(
            probe,
            reference,
            tenant_id=tenant_id,
            user_id=user_id,
            checked_at=at,
        )
        if check.errors:
            if check.errors & _NOT_FOUND_CODES:
                raise DeliveryNotFound()
            raise DeliveryIncompleteError()
        return record.download_ref

    def authorized_download_ref(
        self,
        state: DeliveryState,
        *,
        delivery_id: str,
        artifact_id: str,
        tenant_id: str,
        user_id: str,
        checked_at: datetime | None = None,
    ) -> str:
        """Authorize a currently delivered item; stale/missing/denied share 404."""

        item = next((candidate for candidate in state.items if candidate.delivery_id == delivery_id), None)
        reference = next(
            (candidate for candidate in (item.artifact_refs if item else ()) if candidate.artifact_id == artifact_id),
            None,
        )
        if item is None or reference is None or item.status != "delivered" or not _item_validation_passes(item):
            raise DeliveryNotFound()
        if item.validation.checked_at is None or item.validation.checked_at > state.as_of:
            raise DeliveryNotFound()
        return self.authorize_artifact_download(
            artifact_id=artifact_id,
            tenant_id=tenant_id,
            user_id=user_id,
            expected=reference,
            checked_at=checked_at,
        )

    download_ref = authorized_download_ref


def validate_delivery_state(
    state: DeliveryState,
    *,
    root: str | Path,
    resolver: ArtifactResolver,
    tenant_id: str,
    user_id: str,
    checked_at: datetime,
    claim_resolver: ClaimResolver | None = None,
) -> DeliveryState:
    return DeliveryValidator(root=root, resolver=resolver, claim_resolver=claim_resolver).validate_state(
        state,
        tenant_id=tenant_id,
        user_id=user_id,
        checked_at=checked_at,
    )


validate_delivery = validate_delivery_state
withdraw_deliveries = supersede_withdrawn_deliveries


__all__ = [
    "ArtifactRecord",
    "ArtifactResolver",
    "ClaimRecord",
    "ClaimResolver",
    "DeliveryIncompleteError",
    "DeliveryNotFound",
    "DeliveryValidator",
    "LocalArtifactResolver",
    "assert_answerable",
    "declare_missing",
    "is_answerable",
    "supersede_withdrawn_deliveries",
    "validate_delivery",
    "validate_delivery_state",
    "withdraw_deliveries",
]
