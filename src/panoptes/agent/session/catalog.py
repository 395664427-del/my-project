"""043 Session catalog facade: honest preprocessing states, never silent direct.

033 ``ready_for``/``CatalogStore``/``ArtifactStore`` remain authoritative for stage
and artifact readiness.  This facade adds the Session lifecycle: a missing catalog is
either genuinely queued with :class:`SessionBuild`, already building, ready, or
blocked with a concrete reason.  It never converts a catalog gap into ``mode=direct``.
"""
from __future__ import annotations

import copy
import hashlib
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from ...catalog.artifacts import ArtifactStore
from ...catalog.ready import ready_for
from ...catalog.store import CatalogError, CatalogStore
from .build import SessionBuild

_QUEUED = "queued"
_BUILDING = "building"
_READY = "ready"
_BLOCKED = "blocked"


def catalog_generation(
    store: CatalogStore,
    *,
    generation_provider: Any = None,
) -> str | None:
    """Return a stable, real generation, never ``ready``/``missing`` labels.

    A 004 ``index_generations.id`` can be supplied through ``generation_provider``.
    Otherwise the 033 generation is the hash of ready stage keys.  Its document
    ``catalog_version`` is only a save revision and deliberately is *not* used:
    checkpoint writes must not invalidate their own evidence on every save.
    """
    if generation_provider is not None:
        supplied = generation_provider() if callable(generation_provider) else generation_provider
        if isinstance(supplied, Mapping):
            supplied = supplied.get("id") or supplied.get("generation_id")
        text = str(supplied or "").strip()
        if text and text.lower() not in {"ready", "missing", "unknown", "none"}:
            return text
    try:
        doc = store.load()
    except CatalogError:
        return None
    ready = {
        name: {"key": record.key, "version": record.version}
        for name, record in sorted(doc.stages.items())
        if name != "session.build" and record.status.value == "ready" and record.key
    }
    if not ready:
        return "none"
    payload = json.dumps(ready, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return "catalog:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]


def _preprocessing(status: str, reason_code: str, **extra: Any) -> dict[str, Any]:
    text = {
        "queued": (
            "所需目录已排队 BUILD；未回退到直接抽样。",
            "The required catalog is queued for BUILD; no direct-sampling fallback was selected.",
        ),
        "building": (
            "所需目录正在分阶段 BUILD；未回退到直接抽样。",
            "The required catalog is building in stages; no direct-sampling fallback was selected.",
        ),
        "ready": (
            "所需目录与产物已就绪，可进行索引级查询。",
            "The required catalog and artifacts are ready for index-level query.",
        ),
        "blocked": (
            "所需目录暂不可用；保持明确阻塞状态，未静默回退到 direct。",
            "The required catalog is unavailable; it remains explicitly blocked without a silent direct fallback.",
        ),
    }[status]
    return {
        "status": status,
        "reason_code": reason_code,
        "reason_zh": text[0],
        "reason_en": text[1],
        **extra,
    }


class SessionCatalog:
    """Owner-independent library facade; tenancy is enforced by its injected stores."""

    def __init__(
        self,
        root: str | Path | None = None,
        *,
        video_id: str = "",
        store: CatalogStore | None = None,
        artifacts: ArtifactStore | None = None,
        builder: SessionBuild | None = None,
        generation_provider: Any = None,
    ) -> None:
        if store is None:
            if root is None:
                raise ValueError("root or store is required")
            store = CatalogStore(root, video_id=video_id)
        self.store = store
        self.artifacts = artifacts or ArtifactStore(store.root)
        self.builder = builder
        self.generation_provider = generation_provider
        self.video_id = store.video_id

    @property
    def generation(self) -> str | None:
        return catalog_generation(self.store, generation_provider=self.generation_provider)

    def fingerprint(self, base: Mapping[str, Any]) -> dict[str, Any]:
        """Inject the actual current index generation into a seven-item fingerprint."""
        result = copy.deepcopy(dict(base))
        result["source_id"] = self.video_id
        result["index_version"] = self.generation or "none"
        return result

    def _base(self, goal: str) -> dict[str, Any]:
        try:
            # Load first so corrupt JSON cannot be mistaken for generation zero.
            self.store.load()
            readiness = ready_for(goal, self.store, artifacts=self.artifacts)
            error = None
        except (CatalogError, ValueError) as exc:
            if isinstance(exc, ValueError) and not isinstance(exc, CatalogError):
                raise
            readiness = None
            error = exc
        if error is not None:
            return {
                "goal": goal,
                "ready": False,
                "status": _BLOCKED,
                "mode": "preprocessing",
                "direct": False,
                "generation": None,
                "reason_code": "catalog_corrupt",
                "required": [],
                "ready_stages": [],
                "missing": [],
                "preprocessing": _preprocessing(_BLOCKED, "catalog_corrupt"),
            }
        generation = self.generation
        base = {
            "goal": readiness["goal"],
            "ready": bool(readiness["ready"]),
            "generation": generation,
            "required": readiness["required"],
            "ready_stages": readiness["ready_stages"],
            "missing": readiness["missing"],
            "alternative": {
                **readiness["alternative"],
                "selected": False,
                "reason_code": "not_selected_catalog_required",
            },
        }
        if readiness["ready"]:
            base.update({
                "status": _READY,
                "mode": "catalog",
                "direct": False,
                "reason_code": "catalog_ready",
                "preprocessing": _preprocessing(_READY, "catalog_ready", generation=generation),
            })
            return base

        states = {str(item["status"]) for item in readiness["missing"]}
        if "building" in states:
            status = _BUILDING
            reason = "catalog_building"
        elif states & {"failed", "unknown"}:
            status = _BLOCKED
            reason = "catalog_stage_failed" if "failed" in states else "catalog_corrupt"
        else:
            status = _BLOCKED
            reason = "catalog_build_required"
        base.update({
            "status": status,
            "mode": "preprocessing",
            "direct": False,
            "reason_code": reason,
            "preprocessing": _preprocessing(status, reason, generation=generation),
        })
        return base

    def status(self, goal: str) -> dict[str, Any]:
        result = self._base(goal)
        if result["ready"] or result["status"] == _BUILDING or self.builder is not None:
            return result
        result["status"] = _BLOCKED
        result["reason_code"] = "catalog_builder_unavailable"
        result["preprocessing"] = _preprocessing(
            _BLOCKED,
            "catalog_builder_unavailable",
            generation=result["generation"],
        )
        return result

    readiness = status

    def preprocess(
        self,
        goal: str,
        *,
        investigation_id: str,
        fingerprint: Mapping[str, Any],
        scope: Mapping[str, Any] | None = None,
        build_id: str | None = None,
        auto_start: bool = True,
    ) -> dict[str, Any]:
        """Ensure the goal's catalog, creating a durable queued BUILD when needed."""
        current = self._base(goal)
        if current["ready"] or current["reason_code"] == "catalog_corrupt":
            return current
        if self.builder is None:
            return self.status(goal)
        if current["status"] == _BUILDING:
            return current
        if any(str(item["status"]) in {"failed", "unknown"} for item in current["missing"]):
            return current

        stages = tuple(current["required"])
        generation = self.generation or "none"
        request_fingerprint = self.fingerprint(fingerprint)
        request_fingerprint["index_version"] = generation
        request_scope = {"goal": goal, **_json_scope(scope)}
        if build_id is None:
            identity = json.dumps(
                {
                    "investigation_id": investigation_id,
                    "video_id": self.video_id,
                    "goal": goal,
                    "fingerprint": request_fingerprint,
                    "scope": request_scope,
                },
                ensure_ascii=False,
                sort_keys=True,
            )
            build_id = "build_" + hashlib.sha256(identity.encode("utf-8")).hexdigest()[:20]
        build = self.builder.enqueue(
            investigation_id=investigation_id,
            source_id=self.video_id,
            fingerprint=request_fingerprint,
            stages=stages,
            scope=request_scope,
            build_id=build_id,
            auto_start=auto_start,
        )
        # auto_start may already have reached a terminal state.  Read the durable
        # projection rather than claiming queued forever.
        try:
            build = self.builder.status(build["build_id"])
        except Exception:  # noqa: BLE001 - the enqueue result is still honest evidence
            pass
        status = {
            "queued": _QUEUED,
            "building": _BUILDING,
            "cancelling": _BUILDING,
            "ready": _READY,
            "failed": _BLOCKED,
            "cancelled": _BLOCKED,
        }.get(build["status"], _BLOCKED)
        reason = str(build.get("reason_code") or "catalog_build_required")
        result = copy.deepcopy(current)
        result.update({
            "ready": False,
            "status": status,
            "mode": "preprocessing",
            "direct": False,
            "reason_code": reason,
            "build": build,
            "preprocessing": _preprocessing(
                status,
                reason,
                generation=self.generation,
                build_id=build["build_id"],
                build_revision=build["revision"],
            ),
        })
        if build["status"] == "ready":
            # Artifact checks still apply; a stage READY label alone is not readiness.
            checked = self._base(goal)
            if checked["ready"]:
                return checked
            result["status"] = _BLOCKED
            result["reason_code"] = checked["reason_code"]
            result["preprocessing"] = _preprocessing(
                _BLOCKED,
                checked["reason_code"],
                generation=self.generation,
                build_id=build["build_id"],
                build_revision=build["revision"],
            )
        return result

    def quality(self, stage: str = "") -> dict[str, Any]:
        return self.store.quality_report(stage)

    def coverage(self, required: list[str] | tuple[str, ...] | None = None) -> dict[str, Any]:
        return self.store.coverage(required)


def _json_scope(scope: Mapping[str, Any] | None) -> dict[str, Any]:
    if scope is None:
        return {}
    return json.loads(json.dumps(scope, ensure_ascii=False, allow_nan=False))


__all__ = ["SessionCatalog", "catalog_generation"]
