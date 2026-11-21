"""051 T022/L1.1: full measurement payload store (Constitution I).

The 041 trace carries only bounded summaries of oversized measurement payloads
(see ``agent/session/measurement_summary.py``).  The **complete** original
envelope/result must remain durable and auditable: this module materializes it
through the same mechanism as 051 L2.1 inline deliveries
(``platform/session_delivery.py``):

1. ``storage.put`` atomic write to the content-addressed scoped key
   ``tasks/{tenant}/{user}/{investigation_id}/measurements/{sha256}.json``
   (content hash in the key ⇒ every persist is an immutable object; re-persisting
   identical content is idempotent and old refs stay valid);
2. ``repo.upsert_storage_object`` durable registration
   (``kind="measurement_payload"``, ``task_id=investigation_id``) so read-back
   authorization can re-resolve across processes; ``artifact_id`` is the
   ``storage_objects`` row id.

Read-back (``read``) re-resolves by ``artifact_id + tenant_id + user_id`` (cross
user/tenant and missing share the same ``None`` shape), verifies the registered
sha256 against the ref **and** the actual bytes, then returns the exact original
JSON payload.  No local path is exposed to the model/frontend; no credentials are
touched.  Persistence failures return ``None`` so the summary boundary stays
fail-closed (the writer keeps rejecting instead of dropping the full payload).
"""
from __future__ import annotations

import hashlib
import json
import logging
from typing import Any

from . import repo
from .db import Database

_LOG = logging.getLogger(__name__)

REF_SCHEMA_VERSION = "panoptes.measurement_payload_ref@1"
_KIND = "measurement_payload"


def _object_key(tenant_id: str, user_id: str, investigation_id: str, digest: str) -> str:
    return (
        f"tasks/{tenant_id}/{user_id}/{investigation_id}"
        f"/measurements/{digest}.json"
    )


class MeasurementPayloadStore:
    """Content-addressed full measurement payloads, tenant+user scoped."""

    def __init__(
        self,
        db: Database,
        storage,
        *,
        tenant_id: str,
        user_id: str,
        investigation_id: str,
    ) -> None:
        if not tenant_id or not user_id or not investigation_id:
            raise ValueError("tenant_id, user_id and investigation_id are required")
        self.db = db
        self.storage = storage
        self.tenant_id = tenant_id
        self.user_id = user_id
        self.investigation_id = investigation_id

    def persist(self, payload: dict[str, Any], *, kind: str, owner_id: str = "") -> dict[str, Any] | None:
        """Persist the full payload **before** summarization; None on any failure.

        The returned ref is deterministic for identical content (content-addressed
        key + stable row id), so idempotent trace replays produce identical
        summary events and request hashes.
        """
        try:
            data = json.dumps(
                payload, ensure_ascii=False, sort_keys=True,
                separators=(",", ":"), allow_nan=False,
            ).encode("utf-8")
        except (TypeError, ValueError) as exc:
            _LOG.warning(
                "051 L1.1 full measurement payload not canonicalizable (kind=%s): %s",
                kind, type(exc).__name__,
            )
            return None
        digest = hashlib.sha256(data).hexdigest()
        object_key = _object_key(self.tenant_id, self.user_id, self.investigation_id, digest)
        scope = (self.tenant_id, self.user_id)
        try:
            if self.storage.head(object_key, scope=scope) is None:
                self.storage.put(object_key, data, content_type="application/json", scope=scope)
            row = repo.upsert_storage_object(
                self.db,
                tenant_id=self.tenant_id,
                user_id=self.user_id,
                kind=_KIND,
                object_key=object_key,
                size_bytes=len(data),
                sha256=digest,
                content_type="application/json",
                task_id=self.investigation_id,
            )
        except Exception as exc:  # noqa: BLE001 - 接线/存储失败显式降级，绝不静默丢全量
            _LOG.warning(
                "051 L1.1 full measurement payload persistence unavailable (kind=%s): %s: %s",
                kind, type(exc).__name__, exc,
            )
            return None
        return {
            "schema_version": REF_SCHEMA_VERSION,
            "content_hash": f"sha256:{digest}",
            "artifact_id": str(row["id"]),
            "object_key": object_key,
            "size_bytes": len(data),
            "payload_kind": str(kind),
            "owner_id": str(owner_id or ""),
        }

    def read(self, ref: dict[str, Any]) -> dict[str, Any] | None:
        """Read back the exact full payload; hash-verified, owner-scoped.

        Missing, cross-user/cross-tenant, deleted, key-mismatched or
        hash-mismatched refs all return the same ``None`` (no existence leak).
        """
        if not isinstance(ref, dict):
            return None
        artifact_id = str(ref.get("artifact_id") or "")
        object_key = str(ref.get("object_key") or "")
        content_hash = str(ref.get("content_hash") or "")
        expected = content_hash.removeprefix("sha256:")
        if not artifact_id or not object_key or len(expected) != 64:
            return None
        row = self.db.one(
            "SELECT * FROM storage_objects WHERE id = ? AND tenant_id = ? AND user_id = ?"
            " AND deleted_at IS NULL",
            (artifact_id, self.tenant_id, self.user_id),
        )
        if row is None:
            return None
        row = dict(row)
        if str(row.get("object_key") or "") != object_key:
            return None
        if str(row.get("sha256") or "") != expected:
            return None
        try:
            data = b"".join(self.storage.open_range(object_key, scope=(self.tenant_id, self.user_id)))
        except Exception as exc:  # noqa: BLE001 - 回读失败如实返回 None，不伪造内容
            _LOG.warning(
                "051 L1.1 full measurement payload read failed (artifact=%s): %s: %s",
                artifact_id, type(exc).__name__, exc,
            )
            return None
        if hashlib.sha256(data).hexdigest() != expected:
            _LOG.warning(
                "051 L1.1 full measurement payload hash mismatch (artifact=%s)", artifact_id,
            )
            return None
        try:
            payload = json.loads(data.decode("utf-8"))
        except (TypeError, ValueError):
            return None
        return payload if isinstance(payload, dict) else None


__all__ = ["MeasurementPayloadStore", "REF_SCHEMA_VERSION"]
