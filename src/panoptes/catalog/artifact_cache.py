"""Strict derived-artifact reuse and restart-safe Provider checkpoints (043 T100).

The cache is a *projection*, never a second evidence ledger.  Authoritative payloads
remain in the existing catalog artifact layout; ``frame_cache`` stores only a small
reference and the seven-item fingerprint.  A hit is usable only after the referenced
bytes, owner, kind, SHA-256, approval and withdrawal state have all been revalidated.

Provider calls receive a stable idempotency key at the side-effect boundary.  The job
manifest and result checkpoint live in that same ArtifactStore, so a restarted runner
replays completed work without invoking the Provider again.  Recovery of an interrupted
call repeats the *same* key: local event deduplication alone is not claimed to make an
external non-idempotent Provider exactly-once.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import tempfile
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from panoptes.agent.loop import fingerprint as fp
from panoptes.media import frame_cache

from .artifacts import ARTIFACT_SCHEMA, ArtifactCorruptError, ArtifactError
from .artifacts import ArtifactStore as CatalogArtifactStore


def _canonical(value: Any) -> dict[str, Any]:
    raw = json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
        allow_nan=False, default=str,
    )
    return json.loads(raw)


def _digest(value: Any) -> str:
    raw = json.dumps(
        _canonical(value), ensure_ascii=False, sort_keys=True,
        separators=(",", ":"), allow_nan=False,
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _scope_component(value: str, label: str) -> str:
    text = str(value or "").strip()
    if not text or text in {".", ".."} or "/" in text or "\\" in text or "\x00" in text:
        raise ValueError(f"{label} must be one safe path component")
    return text


class ArtifactIntegrityError(ArtifactError):
    code = "artifact_integrity_error"

    def __init__(self, code: str = "") -> None:
        self.code = code or self.code
        self.message = {
            "zh": "产物引用与真实内容不匹配。",
            "en": "The artifact reference does not match the real content.",
        }
        super().__init__(self.code)


class ArtifactHashMismatch(ArtifactIntegrityError):
    code = "artifact_hash_mismatch"


class ArtifactKindMismatch(ArtifactIntegrityError):
    code = "artifact_kind_mismatch"


class ArtifactNotFound(FileNotFoundError):
    code = "not_found"
    status_code = 404
    http_status = 404

    def __init__(self) -> None:
        self.message = {"zh": "资源不存在", "en": "Resource not found"}
        super().__init__(self.code)


class ProviderIdempotencyConflict(ValueError):
    code = "idempotency_conflict"
    status_code = 409

    def __init__(self) -> None:
        self.message = {
            "zh": "同一 Provider 幂等键不能用于不同作业或请求。",
            "en": "The same Provider idempotency key cannot identify a different job or request.",
        }
        super().__init__(self.code)


class ArtifactStore(CatalogArtifactStore):
    """Owner-scoped catalog artifacts with references bound to actual file bytes."""

    def __init__(self, root: str | Path, *, tenant_id: str, user_id: str) -> None:
        super().__init__(root)
        self.tenant_id = _scope_component(tenant_id, "tenant_id")
        self.user_id = _scope_component(user_id, "user_id")
        # Preserve the 033 JSON envelope while making the owner boundary physical as
        # well as logical.  No second metadata/index file is introduced.
        self.dir = self.root / "artifacts" / self.tenant_id / self.user_id

    @staticmethod
    def _atomic_write(path: Path, data: Mapping[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=f".{path.stem}.", suffix=".json", dir=str(path.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(data, handle, ensure_ascii=False, allow_nan=False, default=str)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp, path)
        finally:
            try:
                os.unlink(tmp)
            except FileNotFoundError:
                pass

    def write(  # type: ignore[override]
        self,
        name: str,
        payload: dict[str, Any],
        *,
        kind: str = "artifact",
        fingerprint: Any = None,
        status: str = "match",
        approval_status: str | None = "approved",
        withdrawn: bool = False,
        provenance: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise TypeError("artifact payload must be a dict")
        path = self.path(name)
        envelope = {
            "schema": ARTIFACT_SCHEMA,
            "name": name,
            "updated_at": datetime.now(UTC).isoformat(),
            "payload": _canonical(payload),
            "artifact_id": name,
            "kind": str(kind),
            "tenant_id": self.tenant_id,
            "user_id": self.user_id,
            "status": str(status),
            "approval_status": approval_status,
            "withdrawn": bool(withdrawn),
            "provenance": _canonical(dict(provenance or {})),
        }
        if fingerprint is not None:
            envelope["fingerprint"] = fp.canonical(fingerprint)
        self._atomic_write(path, envelope)
        result = self.read(name)
        assert result is not None
        return result

    def read(self, name: str) -> dict[str, Any] | None:  # type: ignore[override]
        path = self.path(name)
        if not path.is_file():
            return None
        try:
            raw = path.read_bytes()
            data = json.loads(raw.decode("utf-8"))
        except (OSError, UnicodeDecodeError, ValueError) as exc:
            raise ArtifactCorruptError(f"产物 {name} 无法解析：{exc}") from exc
        if not isinstance(data, dict) or data.get("schema") != ARTIFACT_SCHEMA:
            raise ArtifactCorruptError(f"产物 {name} schema 不匹配")
        if data.get("name") != name or not isinstance(data.get("payload"), dict):
            raise ArtifactCorruptError(f"产物 {name} 包装字段无效")
        if data.get("tenant_id") != self.tenant_id or data.get("user_id") != self.user_id:
            return None
        if data.get("artifact_id") != name:
            return None
        # The parsed payload and digest always describe these exact same bytes.
        return {
            **data,
            "sha256": hashlib.sha256(raw).hexdigest(),
            "size_bytes": len(raw),
        }

    def reference(self, name: str) -> dict[str, Any]:
        data = self.read(name)
        if data is None:
            raise ArtifactNotFound()
        return {
            "artifact_id": name,
            "kind": str(data["kind"]),
            "sha256": str(data["sha256"]),
            "size_bytes": int(data["size_bytes"]),
        }

    def resolve(self, reference: Mapping[str, Any]) -> dict[str, Any] | None:
        """Restore a reference; denied/missing share ``None``, wrong hashes fail closed."""
        try:
            artifact_id = str(reference.get("artifact_id") or "")
            data = self.read(artifact_id)
        except (ValueError, OSError):
            return None
        if data is None:
            return None
        expected_hash = str(reference.get("sha256") or "").lower()
        if expected_hash and expected_hash != str(data["sha256"]).lower():
            raise ArtifactHashMismatch()
        expected_kind = str(reference.get("kind") or "")
        if expected_kind and expected_kind != str(data["kind"]):
            raise ArtifactKindMismatch()
        expected_size = reference.get("size_bytes")
        if expected_size is not None and int(expected_size) != int(data["size_bytes"]):
            raise ArtifactHashMismatch("artifact_size_mismatch")
        return data

    restore = resolve

    @staticmethod
    def _guard(data: Mapping[str, Any], current: Any) -> frame_cache.CacheLookup:
        provenance = data.get("provenance") if isinstance(data.get("provenance"), Mapping) else {}
        withdrawn = bool(data.get("withdrawn") or provenance.get("withdrawn"))
        if withdrawn:
            return frame_cache.CacheLookup("stale", "cache_withdrawn")
        if str(data.get("status") or "") != "match":
            return frame_cache.CacheLookup("stale", "evidence_unit_stale")
        if data.get("approval_status") != "approved":
            return frame_cache.CacheLookup("stale", "memory_not_approved")
        comparison = fp.compare(data.get("fingerprint") or {}, current)
        if not comparison["reusable"]:
            changed = tuple(dict.fromkeys([
                *comparison.get("changed_items", []),
                *comparison.get("unknown_items", []),
            ]))
            return frame_cache.CacheLookup(
                str(comparison["status"]), str(comparison["reason_code"]),
                changed_items=changed,
            )
        return frame_cache.CacheLookup("match", "fingerprint_match")

    def get_or_compute(
        self,
        name: str,
        *,
        video: str | Path,
        kind: str,
        params: Mapping[str, Any],
        fingerprint: Any,
        producer: Callable[[], dict[str, Any]],
        provenance: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Reuse an authoritative artifact only through the strict T091 cache key."""
        current = fp.canonical(fingerprint)
        actual_hash = str(frame_cache.file_fingerprint(video).get("content_hash") or "")
        if actual_hash:
            # Match make_key(): actual media bytes are authoritative, not a stale
            # caller-supplied content id.  Store exactly the fingerprint bound by key.
            current["content_hash"] = actual_hash
        key = frame_cache.make_key(
            video, kind=kind, params=dict(params), fingerprint=current,
        )
        existing = self.read(name)
        previous = (
            self._guard(existing, current) if existing is not None
            else frame_cache.CacheLookup("miss", "artifact_missing")
        )
        decision = previous if not previous.reusable else frame_cache.lookup(key, fingerprint=current)

        if decision.reusable:
            cached = decision.payload or {}
            reference = cached.get("reference") if isinstance(cached, Mapping) else None
            if isinstance(reference, Mapping):
                if str(reference.get("artifact_id") or "") != name:
                    decision = frame_cache.CacheLookup("stale", "artifact_reference_mismatch")
                    reference = None
                try:
                    restored = self.resolve(reference) if reference is not None else None
                except ArtifactIntegrityError as exc:
                    decision = frame_cache.CacheLookup("stale", exc.code)
                else:
                    if restored is not None and self._guard(restored, current).reusable:
                        return {
                            "artifact": restored,
                            "cache": decision.to_dict(),
                            "previous": previous.to_dict(),
                        }
                    if decision.reusable:
                        decision = frame_cache.CacheLookup("stale", "artifact_reference_stale")
            elif existing is not None and previous.reusable:
                reference = self.reference(name)
                frame_cache.store(
                    key, {"reference": reference}, fingerprint=current,
                    kind=kind, params=params,
                )
                recovered = frame_cache.CacheLookup("match", "artifact_reference_recovered")
                return {
                    "artifact": existing,
                    "cache": recovered.to_dict(),
                    "previous": previous.to_dict(),
                }

        if (
            existing is not None and previous.reusable
            and decision.reason_code in {"cache_miss", "cache_disabled"}
        ):
            # Cache files may be evicted independently.  Recover from the real
            # artifact only after the same complete fingerprint/guard checks.  A hash
            # or reference mismatch above never takes this recovery path.
            reference = self.reference(name)
            frame_cache.store(
                key, {"reference": reference}, fingerprint=current,
                kind=kind, params=params,
            )
            recovered = frame_cache.CacheLookup("match", "artifact_reference_recovered")
            return {
                "artifact": existing,
                "cache": recovered.to_dict(),
                "previous": previous.to_dict(),
            }

        payload = producer()
        artifact = self.write(
            name,
            payload,
            kind=kind,
            fingerprint=current,
            status="match",
            approval_status="approved",
            withdrawn=False,
            provenance=provenance,
        )
        if not fp.unknown_items(current):
            frame_cache.store(
                key,
                {"reference": self.reference(name)},
                fingerprint=current,
                kind=kind,
                params=params,
            )
        return {
            "artifact": artifact,
            "cache": decision.to_dict(),
            "previous": previous.to_dict(),
        }


class ProviderJobRunner:
    """Durable Provider idempotency over the same owner-scoped ArtifactStore."""

    def __init__(self, artifacts: ArtifactStore) -> None:
        self.artifacts = artifacts

    @staticmethod
    def _job_name(job_id: str) -> str:
        if not str(job_id or "").strip():
            raise ValueError("job_id is required")
        return "provider-job-" + hashlib.sha256(str(job_id).encode("utf-8")).hexdigest()[:24]

    @staticmethod
    def _result_name(job_id: str, request_hash: str) -> str:
        return "provider-result-" + hashlib.sha256(
            f"{job_id}:{request_hash}".encode("utf-8"),
        ).hexdigest()[:24]

    @staticmethod
    def _request_hash(
        request: Mapping[str, Any], video: str | Path, kind: str,
        params: Mapping[str, Any], fingerprint: Any,
    ) -> str:
        current = fp.canonical(fingerprint)
        actual_hash = str(frame_cache.file_fingerprint(video).get("content_hash") or "")
        if actual_hash:
            current["content_hash"] = actual_hash
        return _digest({
            "request": request,
            # size/mtime/path are diagnostics, never Provider content identity.
            "source": {
                "source_id": current.get("source_id") or str(video),
                "content_hash": current.get("content_hash") or "unknown",
            },
            "kind": kind,
            "params": params,
            "fingerprint": current,
        })

    def _check_idempotency(self, key: str, request_hash: str, job_id: str) -> None:
        prefix = "provider-job-"
        for name in self.artifacts.names():
            if not name.startswith(prefix):
                continue
            record = self.artifacts.read(name)
            if record is None:
                continue
            payload = record["payload"]
            if payload.get("idempotency_key") != key:
                continue
            if payload.get("request_hash") != request_hash or payload.get("job_id") != job_id:
                raise ProviderIdempotencyConflict()

    def _job(self, job_id: str) -> dict[str, Any] | None:
        record = self.artifacts.read(self._job_name(job_id))
        return None if record is None else record["payload"]

    def _save_job(self, job_id: str, payload: Mapping[str, Any]) -> dict[str, Any]:
        return self.artifacts.write(
            self._job_name(job_id), dict(payload), kind="provider_job",
            provenance={"record_kind": "provider_checkpoint"},
        )

    def _write_result(self, job: Mapping[str, Any]) -> dict[str, Any]:
        result = job["result"]
        return self.artifacts.write(
            self._result_name(str(job["job_id"]), str(job["request_hash"])),
            dict(result["payload"]),
            kind=str(job["kind"]),
            fingerprint=job["fingerprint"],
            provenance={
                "provider_job_id": job["job_id"],
                "idempotency_key_hash": hashlib.sha256(
                    str(job["idempotency_key"]).encode("utf-8"),
                ).hexdigest(),
            },
        )

    def _response(self, job: Mapping[str, Any], artifact: dict[str, Any], *, replayed: bool) -> dict[str, Any]:
        return {
            "status": str(job["status"]),
            "replayed": replayed,
            "job": copy.deepcopy(dict(job)),
            "artifact": artifact,
        }

    def execute(
        self,
        *,
        job_id: str,
        idempotency_key: str,
        request: Mapping[str, Any],
        video: str | Path,
        kind: str,
        params: Mapping[str, Any],
        fingerprint: Any,
        provider: Callable[..., Mapping[str, Any]] | Any,
    ) -> dict[str, Any]:
        key = str(idempotency_key or "").strip()
        if len(key) < 8:
            raise ValueError("Provider idempotency_key requires at least 8 characters")
        fingerprint = fp.canonical(fingerprint)
        actual_hash = str(frame_cache.file_fingerprint(video).get("content_hash") or "")
        if actual_hash:
            fingerprint["content_hash"] = actual_hash
        request_hash = self._request_hash(request, video, kind, params, fingerprint)
        self._check_idempotency(key, request_hash, job_id)
        existing = self._job(job_id)
        if existing is not None and (
            existing.get("idempotency_key") != key or existing.get("request_hash") != request_hash
        ):
            raise ProviderIdempotencyConflict()

        if existing is not None and existing.get("status") == "succeeded":
            try:
                restored = self.artifacts.resolve(existing["artifact_ref"])
            except ArtifactIntegrityError:
                restored = None
            if restored is not None:
                return self._response(existing, restored, replayed=True)
            # The durable result checkpoint can rebuild a missing/tampered local file;
            # it must not trigger another external side effect.
            artifact = self._write_result(existing)
            recovered = {
                **existing,
                "artifact_ref": self.artifacts.reference(artifact["artifact_id"]),
            }
            self._save_job(job_id, recovered)
            return self._response(recovered, artifact, replayed=True)

        job = dict(existing or {
            "record_kind": "provider_job",
            "job_id": job_id,
            "idempotency_key": key,
            "request_hash": request_hash,
            "request": _canonical(dict(request)),
            "video": str(video),
            "kind": str(kind),
            "params": _canonical(dict(params)),
            "fingerprint": fp.canonical(fingerprint),
            "status": "running",
            "attempts": 0,
            "artifact_ref": None,
            "result": None,
            "usage": {},
            "error": None,
        })
        job["status"] = "running"
        job["error"] = None
        self._save_job(job_id, job)
        invoke = getattr(provider, "invoke", None)
        call = invoke if callable(invoke) else provider
        try:
            raw = call(request=copy.deepcopy(job["request"]), idempotency_key=key)
            if not isinstance(raw, Mapping):
                raise TypeError("Provider result must be a mapping")
            result_payload = raw.get("payload")
            if result_payload is None:
                result_payload = {k: v for k, v in raw.items() if k != "usage"}
            if not isinstance(result_payload, Mapping):
                raise TypeError("Provider payload must be a mapping")
            usage = raw.get("usage") if isinstance(raw.get("usage"), Mapping) else {}
            job["result"] = {
                "payload": _canonical(dict(result_payload)),
                "usage": _canonical(dict(usage)),
            }
            # Unknown dimensions stay null/missing; no arithmetic or zero-filling here.
            job["usage"] = copy.deepcopy(job["result"]["usage"])
            artifact = self._write_result(job)
            job["artifact_ref"] = self.artifacts.reference(artifact["artifact_id"])
            job["status"] = "succeeded"
            job["attempts"] = int(job.get("attempts") or 0) + 1
            self._save_job(job_id, job)
            return self._response(job, artifact, replayed=False)
        except BaseException as exc:
            job["status"] = "failed"
            job["attempts"] = int(job.get("attempts") or 0) + 1
            job["error"] = {"code": type(exc).__name__}
            job["usage"] = copy.deepcopy(job.get("usage") or {})
            self._save_job(job_id, job)
            raise

    def resume(self, job_id: str, *, provider: Callable[..., Mapping[str, Any]] | Any) -> dict[str, Any]:
        job = self._job(job_id)
        if job is None:
            raise ArtifactNotFound()
        return self.execute(
            job_id=job_id,
            idempotency_key=str(job["idempotency_key"]),
            request=dict(job["request"]),
            video=str(job["video"]),
            kind=str(job["kind"]),
            params=dict(job["params"]),
            fingerprint=dict(job["fingerprint"]),
            provider=provider,
        )


ProviderExecutor = ProviderJobRunner


__all__ = [
    "ArtifactHashMismatch",
    "ArtifactIntegrityError",
    "ArtifactKindMismatch",
    "ArtifactNotFound",
    "ArtifactStore",
    "ProviderExecutor",
    "ProviderIdempotencyConflict",
    "ProviderJobRunner",
]
