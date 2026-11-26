"""059 T021: Content-addressable keyframe archival into ``storage_objects``.

Only keyframes referenced by ``VisualBookmark``, ``PinnedVisualCard``, or
``Claim`` citations are eligible for archival; transient decode frames are never
dumped to object storage. Enforces ``(tenant_id, user_id, sha256)``
deduplication, ``056`` per-user ``storage_quota_bytes`` pre-checks, and TTL
soft-deletion without introducing new DB migrations (reuses ``storage_objects``).
"""
from __future__ import annotations

import base64
import hashlib
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from ...platform import repo
from ...platform.db import Database, now_iso

ALLOWED_ANCHOR_KINDS = frozenset({"bookmark", "pinned_visual_card", "claim"})
DEFAULT_ARCHIVE_TTL_DAYS = 30


def _decode_image_bytes(*, image_bytes: bytes | None = None, frame_b64: str = "") -> bytes:
    if image_bytes is not None:
        return bytes(image_bytes)
    raw = str(frame_b64 or "").strip()
    if not raw:
        return b""
    if "," in raw and raw.startswith("data:"):
        raw = raw.split(",", 1)[1]
    return base64.b64decode(raw)


def _user_storage_quota_bytes(db: Database, *, tenant_id: str, user_id: str) -> int:
    row = db.one(
        "SELECT storage_quota_bytes FROM users WHERE id = ? AND tenant_id = ?",
        (user_id, tenant_id),
    )
    if not row:
        return 0
    return max(0, int((dict(row) if hasattr(row, "keys") else {"storage_quota_bytes": row[0]}).get("storage_quota_bytes") or 0))


def archive_evidence_keyframe(
    db: Database,
    *,
    var_dir: Path | str,
    tenant_id: str,
    user_id: str,
    anchor_kind: str,
    anchor_id: str,
    video_id: str = "",
    task_id: str = "",
    image_bytes: bytes | None = None,
    frame_b64: str = "",
    content_type: str = "image/jpeg",
    ttl_days: int = DEFAULT_ARCHIVE_TTL_DAYS,
    quota_bytes_override: int | None = None,
) -> dict[str, Any]:
    """Archive a single anchored evidence frame into ``storage_objects``.

    Rejects unanchored frames, deduplicates by ``(tenant_id, user_id, sha256)``,
    and fails closed with ``storage_quota_exceeded`` before touching disk if
    adding a new object would breach the user's quota.
    """
    kind_norm = str(anchor_kind or "").strip().lower()
    if kind_norm not in ALLOWED_ANCHOR_KINDS or not str(anchor_id or "").strip():
        return {
            "archived": False,
            "error": "unanchored_frame_rejected",
            "reason_code": "unanchored_frame_rejected",
            "allowed_anchors": sorted(ALLOWED_ANCHOR_KINDS),
        }
    if not tenant_id or not user_id:
        return {
            "archived": False,
            "error": "owner_scope_required",
            "reason_code": "owner_scope_required",
        }
    raw = _decode_image_bytes(image_bytes=image_bytes, frame_b64=frame_b64)
    if not raw:
        return {
            "archived": False,
            "error": "empty_image_payload",
            "reason_code": "empty_image_payload",
        }

    digest = hashlib.sha256(raw).hexdigest()
    existing = db.one(
        "SELECT * FROM storage_objects"
        " WHERE tenant_id = ? AND user_id = ? AND sha256 = ? AND deleted_at IS NULL LIMIT 1",
        (tenant_id, user_id, digest),
    )
    if existing:
        row = dict(existing)
        return {
            "archived": True,
            "deduplicated": True,
            "storage_object_id": row["id"],
            "object_key": row["object_key"],
            "sha256": digest,
            "size_bytes": int(row.get("size_bytes") or len(raw)),
            "anchor_kind": kind_norm,
            "anchor_id": str(anchor_id),
            "ttl_days": max(1, int(ttl_days or DEFAULT_ARCHIVE_TTL_DAYS)),
        }

    quota = (
        max(0, int(quota_bytes_override))
        if quota_bytes_override is not None
        else _user_storage_quota_bytes(db, tenant_id=tenant_id, user_id=user_id)
    )
    incoming_size = len(raw)
    if quota > 0:
        used = repo.storage_usage_bytes(db, user_id=user_id)
        if used + incoming_size > quota:
            return {
                "archived": False,
                "error": "storage_quota_exceeded",
                "reason_code": "storage_quota_exceeded",
                "used_bytes": used,
                "incoming_bytes": incoming_size,
                "quota_bytes": quota,
            }

    ext = "png" if "png" in str(content_type).lower() else "jpg"
    object_key = f"archives/{tenant_id}/{user_id}/{digest[:2]}/{digest}.{ext}"
    root = Path(var_dir)
    dest = root / object_key
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(f".{ext}.tmp")
    tmp.write_bytes(raw)
    tmp.replace(dest)

    obj = repo.upsert_storage_object(
        db,
        tenant_id=tenant_id,
        user_id=user_id,
        kind=f"evidence_{kind_norm}",
        object_key=object_key,
        size_bytes=incoming_size,
        sha256=digest,
        content_type=content_type,
        task_id=task_id,
        video_id=video_id,
    )
    return {
        "archived": True,
        "deduplicated": False,
        "storage_object_id": obj["id"],
        "object_key": obj["object_key"],
        "sha256": digest,
        "size_bytes": int(obj.get("size_bytes") or incoming_size),
        "anchor_kind": kind_norm,
        "anchor_id": str(anchor_id),
        "ttl_days": max(1, int(ttl_days or DEFAULT_ARCHIVE_TTL_DAYS)),
        "created_at": obj.get("created_at"),
    }


def load_archived_keyframe(
    db: Database,
    *,
    var_dir: Path | str,
    tenant_id: str,
    user_id: str,
    object_key: str,
) -> bytes | None:
    """Read back an archived frame strictly narrowed by ``(tenant_id, user_id, object_key)``."""
    row = repo.get_storage_object(db, object_key, tenant_id=tenant_id, user_id=user_id)
    if row is None:
        return None
    target = (Path(var_dir) / row["object_key"]).resolve()
    root = Path(var_dir).resolve()
    try:
        target.relative_to(root)
    except ValueError:
        return None
    if not target.is_file():
        return None
    return target.read_bytes()


def purge_expired_archives(
    db: Database,
    *,
    ttl_days: int = DEFAULT_ARCHIVE_TTL_DAYS,
    now: datetime | None = None,
) -> int:
    """Soft-delete archived evidence keyframes older than ``ttl_days``."""
    cutoff_dt = (now or datetime.now(UTC)) - timedelta(days=max(1, int(ttl_days or DEFAULT_ARCHIVE_TTL_DAYS)))
    cutoff_iso = cutoff_dt.isoformat()
    now_str = now_iso()
    with db.tx() as cur:
        cur.execute(
            "UPDATE storage_objects SET deleted_at = ?"
            " WHERE deleted_at IS NULL AND kind LIKE 'evidence_%' AND created_at < ?",
            (now_str, cutoff_iso),
        )
        return int(cur.rowcount or 0)


__all__ = [
    "ALLOWED_ANCHOR_KINDS",
    "DEFAULT_ARCHIVE_TTL_DAYS",
    "archive_evidence_keyframe",
    "load_archived_keyframe",
    "purge_expired_archives",
]
