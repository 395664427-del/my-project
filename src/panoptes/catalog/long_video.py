"""Resumable long-video BUILD and scoped QUERY orchestration (043 T116-T118).

The parent catalog checkpoints chunk lifecycle; each chunk delegates stage execution
and CAS fencing to the existing T087-T091 :class:`SessionBuild`.  Chunk coverage is
accepted into the parent CoverageCube only after the parent revision checkpoint
commits.  A late/cancelled worker therefore cannot contaminate a newer generation.

No decoder or model provider is built in.  Tests and production both inject the same
stage handlers; simulated long timelines never become real-media performance proof.
"""
from __future__ import annotations

import hashlib
import json
import threading
from collections.abc import Callable, Iterable, Mapping
from datetime import UTC, datetime
from typing import Any

from ..agent.session.build import BUILD_STAGES, SessionBuild
from ..agent.session.reuse import canonical_fingerprint, unknown_cost
from ..evidence.coverage import CoverageCube, CoverageObservation
from ..evidence.graph import ROI
from ..media.long_video import (
    DEFAULT_CHUNK_S,
    LongVideoError,
    LongVideoSource,
    MediaChunk,
    chunk_source,
)
from .incremental import (
    INCREMENTAL_VERSION,
    CatalogIncremental,
    IncrementalRequest,
    normalize_gap,
)
from .stages import StageStatus
from .store import CatalogStore

LONG_VIDEO_CONTROL_STAGE = "long_video.build"
LONG_VIDEO_COVERAGE_STAGE = "long_video.coverage"
LONG_VIDEO_QUERY_STAGE = "long_video.query"
LONG_VIDEO_API_STAGE = "long_video.api"
LONG_VIDEO_VERSION = "long-video-catalog@1"
_ACTIVE = frozenset({"queued", "building", "cancelling"})
_MODEL_STAGES = frozenset({"semantic", "ocr", "asr", "embed"})
_FULL_ROI = ROI(kind="full_frame", coordinate_space="not_applicable")


def _now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def _json_copy(value: Any) -> Any:
    if hasattr(value, "model_dump"):
        value = value.model_dump(mode="json")
    return json.loads(json.dumps(value, ensure_ascii=False, allow_nan=False))


def _digest(value: Any, length: int = 24) -> str:
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:length]


def _scope_key(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


class _QueryBuild:
    """SessionBuild facade that checkpoints accepted QUERY coverage after each run."""

    def __init__(self, owner: LongVideoCatalog, delegate: SessionBuild):
        self.owner = owner
        self.delegate = delegate
        self.store = delegate.store

    def enqueue(self, **kwargs):
        return self.delegate.enqueue(**kwargs)

    def status(self, build_id: str | None = None):
        return self.delegate.status(build_id)

    def run(self, build_id: str):
        result = self.delegate.run(build_id)
        self.owner._persist_query_coverage(result)
        return result

    def resume(self, build_id: str):
        result = self.delegate.resume(build_id)
        self.owner._persist_query_coverage(result)
        return result


class LongVideoCatalog:
    """One durable long-video catalog per source and investigation."""

    def __init__(
        self,
        store: CatalogStore,
        *,
        investigation_id: str,
        source: LongVideoSource | Mapping[str, Any] | None = None,
        handlers: Mapping[str, Callable] | None = None,
        tenant_id: str = "local",
        user_id: str = "local",
        coverage_cube: CoverageCube | None = None,
        session_store: Any = None,
        builder_factory: Callable[..., SessionBuild] | None = None,
        clock: Callable[[], str] | None = None,
    ) -> None:
        if not investigation_id.startswith("inv_"):
            raise LongVideoError("investigation_id_invalid")
        if not tenant_id or not user_id:
            raise LongVideoError("owner_required")
        self.store = store
        self.investigation_id = investigation_id
        self.tenant_id = tenant_id
        self.user_id = user_id
        self.handlers = dict(handlers or {})
        self.session_store = session_store
        self.builder_factory = builder_factory
        self.clock = clock or _now
        self._lock = threading.RLock()
        self._cancel_events: dict[str, threading.Event] = {}
        self._active_builders: dict[str, SessionBuild] = {}
        self._active_chunks: dict[str, str] = {}
        self._threads: dict[str, threading.Thread] = {}
        self._running: set[str] = set()
        self.coverage_cube = coverage_cube or CoverageCube(
            coverage_cube_id=f"cc_{investigation_id}_long_video",
            investigation_id=investigation_id,
        )
        if self.coverage_cube.investigation_id != investigation_id:
            raise LongVideoError("coverage_investigation_mismatch")
        self._coverage_ids = {item.coverage_id for item in self.coverage_cube.records}
        self._source: LongVideoSource | None = None
        self._fingerprint: dict[str, Any] | None = None

        supplied = source if isinstance(source, LongVideoSource) else (
            LongVideoSource.from_dict(source) if source is not None else None
        )
        record = self.store.stage(LONG_VIDEO_CONTROL_STAGE)
        if record is not None:
            state = self._state_from_record(record)
            persisted = LongVideoSource.from_dict(state["source"])
            if supplied is not None:
                self._check_same_source(persisted, supplied)
            self._source = persisted
            self._fingerprint = canonical_fingerprint(state["fingerprint"])
            for chunk in state.get("chunks", ()):
                for raw in chunk.get("coverage", ()):
                    self._restore_coverage(raw)
        elif supplied is not None:
            self._source = supplied
        query_record = self.store.stage(LONG_VIDEO_QUERY_STAGE)
        if query_record is not None:
            if self._source is not None:
                persisted_source = query_record.meta.get("source")
                if persisted_source:
                    self._check_same_source(
                        self._source,
                        LongVideoSource.from_dict(persisted_source),
                    )
            for raw in query_record.meta.get("records", ()):
                self._restore_coverage(raw)

    # --------------------------------------------------------------- persistence
    @staticmethod
    def _state_from_record(record) -> dict[str, Any]:
        value = record.meta.get("long_video")
        if not isinstance(value, Mapping):
            raise LongVideoError("long_video_checkpoint_invalid")
        return _json_copy(value)

    @staticmethod
    def _check_same_source(previous: LongVideoSource, current: LongVideoSource) -> None:
        if previous.content_hash != current.content_hash:
            raise LongVideoError("source_hash_mismatch")
        if previous.to_dict() != current.to_dict():
            raise LongVideoError("source_mismatch")

    def _restore_coverage(self, raw: Mapping[str, Any]) -> None:
        coverage = raw if isinstance(raw, CoverageObservation) else CoverageObservation.model_validate(raw)
        if (
            coverage.investigation_id != self.investigation_id
            or coverage.tenant_id != self.tenant_id
            or coverage.user_id != self.user_id
            or (self._source is not None and coverage.source_id != self._source.source_id)
        ):
            raise LongVideoError("coverage_scope_mismatch")
        if coverage.coverage_id in self._coverage_ids:
            return
        self.coverage_cube.append(coverage)
        self._coverage_ids.add(coverage.coverage_id)

    def _load(self, build_id: str | None = None) -> dict[str, Any]:
        record = self.store.stage(LONG_VIDEO_CONTROL_STAGE)
        if record is None:
            raise LongVideoError("build_not_found")
        state = self._state_from_record(record)
        if build_id is not None and state["build_id"] != build_id:
            raise LongVideoError("build_not_found")
        return state

    @staticmethod
    def _assert_revision(state: Mapping[str, Any], expected_revision: int | None) -> None:
        if expected_revision is not None and int(state["revision"]) != int(expected_revision):
            raise LongVideoError("revision_conflict")

    @staticmethod
    def _request_key(state: Mapping[str, Any]) -> str:
        return "long-video:" + _digest({
            "source": state["source"],
            "fingerprint": state["fingerprint"],
            "stages": state["stages"],
            "chunk_s": state["chunk_s"],
            "question_id": state["question_id"],
            "chunks": [chunk["chunk_id"] for chunk in state["chunks"]],
        })

    def _save(
        self,
        value: Mapping[str, Any],
        *,
        expected_revision: int | None = None,
        initial: bool = False,
    ) -> dict[str, Any]:
        with self._lock:
            record = self.store.stage(LONG_VIDEO_CONTROL_STAGE)
            current = self._state_from_record(record) if record is not None else None
            candidate = _json_copy(value)
            if current is None:
                if not initial:
                    raise LongVideoError("build_not_found")
                candidate["revision"] = 1
                candidate.setdefault("created_at", self.clock())
            else:
                if initial or current["build_id"] != candidate["build_id"]:
                    raise LongVideoError("build_superseded")
                expected = int(current["revision"]) if expected_revision is None else int(expected_revision)
                if int(current["revision"]) != expected:
                    raise LongVideoError("revision_conflict")
                candidate["revision"] = int(current["revision"]) + 1
                candidate["created_at"] = current["created_at"]
            candidate["updated_at"] = self.clock()
            status = StageStatus.BUILDING
            error = ""
            if candidate["status"] == "ready":
                status = StageStatus.READY
            elif candidate["status"] in {"failed", "partial", "cancelled"}:
                status = StageStatus.FAILED
                error = str(candidate.get("reason_code") or candidate["status"])
            self.store.mark(
                LONG_VIDEO_CONTROL_STAGE,
                status=status,
                key=self._request_key(candidate),
                version=LONG_VIDEO_VERSION,
                error=error,
                meta={"long_video": candidate},
            )
            return candidate

    def _public(self, value: Mapping[str, Any]) -> dict[str, Any]:
        state = _json_copy(value)
        source = LongVideoSource.from_dict(state["source"])
        chunks = []
        for raw in sorted(state.get("chunks", ()), key=lambda item: item["index"]):
            chunk = _json_copy(raw)
            chunk.pop("coverage", None)
            chunk["coverage_ids"] = sorted({
                coverage_id
                for record in raw.get("coverage", ())
                for coverage_id in [record.get("coverage_id")]
                if coverage_id
            })
            chunks.append(chunk)
        state["chunks"] = chunks
        state["completed_chunks"] = [
            chunk["chunk_id"] for chunk in chunks if chunk.get("status") == "ready"
        ]
        state["progress"] = {
            "ready": len(state["completed_chunks"]),
            "total": len(chunks),
            "ratio": (
                round(len(state["completed_chunks"]) / len(chunks), 6) if chunks else 0.0
            ),
        }
        state["resumable"] = state["status"] in {"queued", "building", "failed", "partial", "cancelled"}
        state["real_long_video_gate"] = source.validation_gate
        return state

    def status(self, build_id: str | None = None) -> dict[str, Any]:
        with self._lock:
            return self._public(self._load(build_id))

    # -------------------------------------------------------- API idempotency
    def api_replay(
        self,
        key: str,
        operation: str,
        request: Mapping[str, Any],
    ) -> dict[str, Any] | None:
        """Return a durable exact-write replay, or reject key reuse with new input."""
        with self._lock:
            record = self.store.stage(LONG_VIDEO_API_STAGE)
            requests = record.meta.get("requests", {}) if record is not None else {}
            entry = requests.get(key)
            if entry is None:
                return None
            fingerprint = _digest({"operation": operation, "request": request})
            if entry.get("operation") != operation or entry.get("request_hash") != fingerprint:
                raise LongVideoError("idempotency_conflict")
            return _json_copy(entry["response"])

    def api_checkpoint(
        self,
        key: str,
        operation: str,
        request: Mapping[str, Any],
        response: Mapping[str, Any],
    ) -> dict[str, Any]:
        """Persist the first accepted response after its idempotent side effect."""
        with self._lock:
            replay = self.api_replay(key, operation, request)
            if replay is not None:
                return replay
            record = self.store.stage(LONG_VIDEO_API_STAGE)
            requests = _json_copy(record.meta.get("requests", {})) if record is not None else {}
            requests[key] = {
                "operation": operation,
                "request_hash": _digest({"operation": operation, "request": request}),
                "response": _json_copy(response),
            }
            self.store.mark(
                LONG_VIDEO_API_STAGE,
                status=StageStatus.READY,
                key="long-video-api:" + _digest({
                    key: value["request_hash"] for key, value in sorted(requests.items())
                }),
                version=LONG_VIDEO_VERSION,
                meta={"requests": requests},
            )
            return _json_copy(response)

    # ------------------------------------------------------------------- enqueue
    def _gap(
        self,
        chunk: MediaChunk,
        *,
        source: LongVideoSource,
        question_id: str,
        stages: Iterable[str],
    ) -> dict[str, Any]:
        return normalize_gap({
            "investigation_id": self.investigation_id,
            "source_id": source.source_id,
            "question_id": question_id,
            "window": chunk.window.model_dump(mode="json"),
            "roi": _FULL_ROI.model_dump(mode="json"),
            "modality": "visual",
            "entity_ids": [],
            "tracklet_ids": [],
            "stages": list(stages),
            "reason_code": "long_video_chunk_missing",
        })

    @staticmethod
    def _chunk_scope(gap: Mapping[str, Any]) -> dict[str, Any]:
        return {
            "incremental": True,
            "incremental_version": INCREMENTAL_VERSION,
            "investigation_id": gap["investigation_id"],
            "source_id": gap["source_id"],
            "question_id": gap["question_id"],
            "gaps": [_json_copy(gap)],
            "reused": [],
            "full_build": False,
        }

    def enqueue(
        self,
        *,
        source: LongVideoSource | Mapping[str, Any] | None = None,
        fingerprint: Mapping[str, Any],
        stages: Iterable[str] = BUILD_STAGES,
        chunk_s: float = DEFAULT_CHUNK_S,
        question_id: str = "q_root",
        build_id: str | None = None,
        auto_start: bool = False,
    ) -> dict[str, Any]:
        selected = source if isinstance(source, LongVideoSource) else (
            LongVideoSource.from_dict(source) if source is not None else self._source
        )
        if selected is None:
            raise LongVideoError("source_required")
        if selected.source_id != self.store.video_id:
            raise LongVideoError("source_mismatch")
        if not question_id.startswith("q_"):
            raise LongVideoError("question_id_invalid")
        wanted = tuple(stage for stage in BUILD_STAGES if stage in set(stages))
        if not wanted:
            raise LongVideoError("stages_required")
        try:
            current_fp = canonical_fingerprint({**dict(fingerprint), "source_id": selected.source_id})
        except (TypeError, ValueError) as exc:
            raise LongVideoError("fingerprint_invalid") from exc
        planned = chunk_source(selected, chunk_s=chunk_s)
        identity = {
            "investigation_id": self.investigation_id,
            "source": selected.to_dict(),
            "fingerprint": current_fp,
            "stages": list(wanted),
            "chunk_s": float(chunk_s),
            "question_id": question_id,
            "chunks": [chunk.chunk_id for chunk in planned],
        }
        selected_build_id = build_id or "build_long_" + _digest(identity, 20)
        with self._lock:
            record = self.store.stage(LONG_VIDEO_CONTROL_STAGE)
            if record is not None:
                current = self._state_from_record(record)
                persisted_source = LongVideoSource.from_dict(current["source"])
                self._check_same_source(persisted_source, selected)
                if current["build_id"] != selected_build_id:
                    raise LongVideoError("build_superseded")
                request = {
                    "fingerprint": current_fp,
                    "stages": list(wanted),
                    "chunk_s": float(chunk_s),
                    "question_id": question_id,
                    "chunk_ids": [chunk.chunk_id for chunk in planned],
                }
                previous = {
                    "fingerprint": current["fingerprint"],
                    "stages": current["stages"],
                    "chunk_s": current["chunk_s"],
                    "question_id": current["question_id"],
                    "chunk_ids": [chunk["chunk_id"] for chunk in current["chunks"]],
                }
                if request != previous:
                    raise LongVideoError("build_idempotency_conflict")
                result = self._public(current)
            else:
                timestamp = self.clock()
                chunks = []
                for chunk in planned:
                    child_id = "build_chunk_" + _digest({
                        "parent": selected_build_id,
                        "chunk_id": chunk.chunk_id,
                        "fingerprint": current_fp,
                    }, 20)
                    gap = self._gap(
                        chunk,
                        source=selected,
                        question_id=question_id,
                        stages=wanted,
                    )
                    chunks.append({
                        **chunk.to_dict(),
                        "build_id": child_id,
                        "question_id": question_id,
                        "gap": gap,
                        "status": "missing",
                        "reason_code": "chunk_queued",
                        "stage_status": {stage: "missing" for stage in wanted},
                        "completed_stages": [],
                        "reused_stages": [],
                        "computed_units": [],
                        "reused_units": [],
                        "failed_units": [],
                        "late_rejections": [],
                        "coverage": [],
                        "attempts": 0,
                    })
                state = {
                    "schema": "panoptes.long-video/v1",
                    "build_id": selected_build_id,
                    "investigation_id": self.investigation_id,
                    "tenant_id": self.tenant_id,
                    "user_id": self.user_id,
                    "source": selected.to_dict(),
                    "fingerprint": current_fp,
                    "stages": list(wanted),
                    "chunk_s": float(chunk_s),
                    "question_id": question_id,
                    "chunks": chunks,
                    "status": "queued",
                    "reason_code": "long_video_build_queued",
                    "current_chunk_id": None,
                    "current_stage": None,
                    "revision": 0,
                    "created_at": timestamp,
                    "updated_at": timestamp,
                    "reused_chunks": [],
                    "computed_units": [],
                    "reused_units": [],
                    "late_rejections": [],
                    "cost": unknown_cost(),
                    "media_recomputed": False,
                    "model_recomputed": False,
                }
                result = self._public(self._save(state, initial=True))
                self._source = selected
                self._fingerprint = current_fp
        if auto_start:
            self.start(selected_build_id)
        return result

    # --------------------------------------------------------------------- build
    def _child_store(self, chunk: Mapping[str, Any]) -> CatalogStore:
        # chunk_id is generated by media.long_video and is a single safe path segment.
        return CatalogStore(
            self.store.root / "chunks" / str(chunk["chunk_id"]),
            video_id=str(chunk["source_id"]),
        )

    def _builder(self, chunk: Mapping[str, Any]) -> tuple[SessionBuild, CoverageCube, CatalogStore]:
        store = self._child_store(chunk)
        cube = CoverageCube(
            coverage_cube_id=f"cc_{self.investigation_id}_{chunk['chunk_id']}",
            investigation_id=self.investigation_id,
        )
        if self.builder_factory is not None:
            builder = self.builder_factory(
                store=store,
                coverage_cube=cube,
                handlers=dict(self.handlers),
                session_store=self.session_store,
            )
        else:
            builder = SessionBuild(
                store,
                handlers=self.handlers,
                session_store=self.session_store,
                coverage_cube=cube,
            )
        return builder, cube, store

    def _staged_coverage(
        self,
        store: CatalogStore,
        chunk: Mapping[str, Any],
        fingerprint: Mapping[str, Any],
    ) -> list[dict[str, Any]]:
        record = store.stage(LONG_VIDEO_COVERAGE_STAGE)
        if record is None:
            return []
        if (
            record.meta.get("build_id") != chunk["build_id"]
            or record.meta.get("fingerprint") != fingerprint
        ):
            raise LongVideoError("coverage_checkpoint_mismatch")
        return _json_copy(record.meta.get("records", ()))

    def _stage_coverage(
        self,
        store: CatalogStore,
        chunk: Mapping[str, Any],
        fingerprint: Mapping[str, Any],
        cube: CoverageCube,
    ) -> list[dict[str, Any]]:
        records = [_json_copy(item) for item in cube.records]
        store.mark(
            LONG_VIDEO_COVERAGE_STAGE,
            status=StageStatus.READY,
            key="coverage:" + _digest({
                "build_id": chunk["build_id"],
                "fingerprint": fingerprint,
                "coverage_ids": [item["coverage_id"] for item in records],
            }),
            version=LONG_VIDEO_VERSION,
            meta={
                "build_id": chunk["build_id"],
                "fingerprint": _json_copy(fingerprint),
                "records": records,
                "projection_of": "SessionBuild.coverage_cube",
            },
        )
        return records

    def _project_child(self, chunk: Mapping[str, Any], build: Mapping[str, Any]) -> None:
        chunk["stage_status"] = _json_copy(build.get("stage_status", {}))
        chunk["completed_stages"] = list(build.get("completed_stages", ()))
        chunk["reused_stages"] = list(build.get("reused_stages", ()))
        chunk["computed_units"] = _json_copy(build.get("computed_units", ()))
        chunk["reused_units"] = _json_copy(build.get("reused_units", ()))
        chunk["failed_units"] = _json_copy(build.get("failed_units", ()))
        chunk["late_rejections"] = _json_copy(build.get("late_rejections", ()))
        chunk["child_revision"] = int(build.get("revision", 0) or 0)
        chunk["child_cost"] = _json_copy(build.get("cost") or unknown_cost())

    def _accept_chunk(
        self,
        state: Mapping[str, Any],
        chunk: Mapping[str, Any],
        build: Mapping[str, Any],
        records: Iterable[Mapping[str, Any]],
        *,
        reused: bool,
    ) -> dict[str, Any]:
        candidate = _json_copy(state)
        target = next(item for item in candidate["chunks"] if item["chunk_id"] == chunk["chunk_id"])
        self._project_child(target, build)
        converted = []
        window = chunk["window"]
        for raw in records:
            coverage = raw if isinstance(raw, CoverageObservation) else CoverageObservation.model_validate(raw)
            if (
                coverage.investigation_id != self.investigation_id
                or coverage.tenant_id != self.tenant_id
                or coverage.user_id != self.user_id
                or coverage.source_id != chunk["source_id"]
                or coverage.question_id != chunk["question_id"]
                or coverage.timebase_id != window["timebase_id"]
                or coverage.window.timebase_version != window["timebase_version"]
                or coverage.window.t_start < window["t_start"]
                or coverage.window.t_end > window["t_end"]
            ):
                raise LongVideoError("coverage_scope_mismatch")
            converted.append(coverage)
        target["coverage"] = [_json_copy(item) for item in converted]
        target["status"] = "ready" if build["status"] == "ready" else "failed"
        target["reason_code"] = str(build.get("reason_code") or target["status"])
        target["error"] = _json_copy(build.get("error"))
        computed = _json_copy(build.get("computed_units", ()))
        reused_units = _json_copy(build.get("reused_units", ()))
        if reused:
            candidate.setdefault("reused_chunks", []).append(target["chunk_id"])
        for item in computed:
            pair = {"chunk_id": target["chunk_id"], **item}
            if pair not in candidate.setdefault("computed_units", []):
                candidate["computed_units"].append(pair)
        for item in reused_units:
            pair = {"chunk_id": target["chunk_id"], **item}
            if pair not in candidate.setdefault("reused_units", []):
                candidate["reused_units"].append(pair)
        candidate["media_recomputed"] = bool(candidate["computed_units"])
        candidate["model_recomputed"] = any(
            item.get("stage") in _MODEL_STAGES for item in candidate["computed_units"]
        )
        candidate["current_chunk_id"] = target["chunk_id"]
        candidate["current_stage"] = None
        saved = self._save(candidate, expected_revision=int(state["revision"]))
        # Publish to the shared cube only after the parent CAS checkpoint commits.
        for coverage in converted:
            self._restore_coverage(coverage)
        return saved

    def _cancelled_chunk(
        self,
        state: Mapping[str, Any],
        chunk: Mapping[str, Any],
        build: Mapping[str, Any],
    ) -> dict[str, Any]:
        latest = self._load(str(state["build_id"]))
        target = next(item for item in latest["chunks"] if item["chunk_id"] == chunk["chunk_id"])
        self._project_child(target, build)
        target["status"] = "cancelled"
        target["reason_code"] = "build_cancelled"
        latest["status"] = "cancelled"
        latest["reason_code"] = "build_cancelled"
        latest["current_chunk_id"] = None
        latest["current_stage"] = None
        return self._save(latest, expected_revision=int(latest["revision"]))

    def _run_chunk(
        self,
        state: Mapping[str, Any],
        chunk: Mapping[str, Any],
    ) -> dict[str, Any]:
        build_id = str(state["build_id"])
        candidate = _json_copy(state)
        target = next(item for item in candidate["chunks"] if item["chunk_id"] == chunk["chunk_id"])
        target["status"] = "building"
        target["reason_code"] = "chunk_building"
        target["attempts"] = int(target.get("attempts", 0) or 0) + 1
        candidate["status"] = "building"
        candidate["reason_code"] = "long_video_chunk_building"
        candidate["current_chunk_id"] = target["chunk_id"]
        candidate["current_stage"] = None
        current = self._save(candidate, expected_revision=int(state["revision"]))
        builder, cube, child_store = self._builder(target)
        self._active_builders[build_id] = builder
        self._active_chunks[build_id] = target["chunk_id"]
        try:
            try:
                child = builder.status(target["build_id"])
            except (KeyError, ValueError):
                child = None
            fingerprint = current["fingerprint"]
            if child is not None and child["status"] == "ready":
                staged = self._staged_coverage(child_store, target, fingerprint)
                self._project_child(target, child)
                return self._accept_chunk(current, target, child, staged, reused=True)
            if child is None:
                queued = builder.enqueue(
                    investigation_id=self.investigation_id,
                    source_id=str(target["source_id"]),
                    fingerprint=fingerprint,
                    stages=current["stages"],
                    scope=self._chunk_scope(target["gap"]),
                    build_id=str(target["build_id"]),
                )
                child = builder.run(queued["build_id"])
            elif child["status"] in {"cancelled", "failed", "partial"}:
                child = builder.resume(target["build_id"])
            else:
                child = builder.run(target["build_id"])
            self._project_child(target, child)
            if self._cancel_events[build_id].is_set() or child["status"] in {"cancelled", "cancelling"}:
                return self._cancelled_chunk(current, target, child)
            staged = self._stage_coverage(child_store, target, fingerprint, cube)
            if not staged:
                staged = self._staged_coverage(child_store, target, fingerprint)
            return self._accept_chunk(current, target, child, staged, reused=False)
        finally:
            self._active_builders.pop(build_id, None)
            self._active_chunks.pop(build_id, None)

    def _chunk_ready_for_reuse(self, chunk: Mapping[str, Any], fingerprint: Mapping[str, Any]) -> bool:
        if chunk.get("status") != "ready":
            return False
        try:
            builder, _cube, child_store = self._builder(chunk)
            child = builder.status(str(chunk["build_id"]))
            if child["status"] != "ready" or child["fingerprint"] != fingerprint:
                return False
            self._staged_coverage(child_store, chunk, fingerprint)
            return True
        except (KeyError, ValueError, LongVideoError):
            return False

    def run(self, build_id: str) -> dict[str, Any]:
        with self._lock:
            initial = self._load(build_id)
            if initial["status"] == "ready":
                initial["reused_chunks"] = [chunk["chunk_id"] for chunk in initial["chunks"]]
                initial["media_recomputed"] = False
                initial["model_recomputed"] = False
                return self._public(initial)
            if initial["status"] in {"cancelled", "cancelling"}:
                return self._public(initial)
            if build_id in self._running:
                initial["reason_code"] = "build_already_running"
                return self._public(initial)
            self._running.add(build_id)
            self._cancel_events.setdefault(build_id, threading.Event())
        try:
            state = _json_copy(initial)
            state["status"] = "building"
            state["reason_code"] = "long_video_build_running"
            state["reused_chunks"] = []
            state["computed_units"] = []
            state["reused_units"] = []
            state["media_recomputed"] = False
            state["model_recomputed"] = False
            state = self._save(state, expected_revision=int(initial["revision"]))
            for chunk in state["chunks"]:
                if self._cancel_events[build_id].is_set():
                    break
                if self._chunk_ready_for_reuse(chunk, state["fingerprint"]):
                    latest = self._load(build_id)
                    latest.setdefault("reused_chunks", []).append(chunk["chunk_id"])
                    state = self._save(latest, expected_revision=int(latest["revision"]))
                    continue
                state = self._run_chunk(state, chunk)
                if state["status"] in {"cancelled", "cancelling"}:
                    break
            latest = self._load(build_id)
            if self._cancel_events[build_id].is_set() or latest["status"] in {"cancelled", "cancelling"}:
                latest["status"] = "cancelled"
                latest["reason_code"] = "build_cancelled"
            else:
                statuses = [chunk["status"] for chunk in latest["chunks"]]
                if all(status == "ready" for status in statuses):
                    latest["status"] = "ready"
                    latest["reason_code"] = "long_video_build_ready"
                elif any(status == "ready" for status in statuses):
                    latest["status"] = "partial"
                    latest["reason_code"] = "long_video_build_partial"
                else:
                    latest["status"] = "failed"
                    latest["reason_code"] = "long_video_build_failed"
            latest["current_chunk_id"] = None
            latest["current_stage"] = None
            final = self._save(latest, expected_revision=int(latest["revision"]))
            return self._public(final)
        except LongVideoError as exc:
            if exc.code in {"revision_conflict", "build_superseded"}:
                return self.status(build_id)
            raise
        finally:
            with self._lock:
                self._running.discard(build_id)

    # ----------------------------------------------------------- cancel / resume
    def cancel(self, build_id: str, *, expected_revision: int | None = None) -> dict[str, Any]:
        with self._lock:
            state = self._load(build_id)
            self._assert_revision(state, expected_revision)
            if state["status"] in {"ready", "cancelled"}:
                return self._public(state)
            event = self._cancel_events.setdefault(build_id, threading.Event())
            event.set()
            active = build_id in self._active_builders
            state["status"] = "cancelling" if active else "cancelled"
            state["reason_code"] = "build_cancel_requested"
            saved = self._save(state, expected_revision=int(state["revision"]))
            builder = self._active_builders.get(build_id)
            child_id = self._active_chunks.get(build_id)
        if builder is not None and child_id is not None:
            chunk = next(item for item in saved["chunks"] if item["chunk_id"] == child_id)
            builder.cancel(str(chunk["build_id"]))
        return self._public(saved)

    def resume(
        self,
        build_id: str,
        *,
        expected_revision: int | None = None,
        auto_start: bool = False,
        execute: bool = True,
    ) -> dict[str, Any]:
        with self._lock:
            state = self._load(build_id)
            self._assert_revision(state, expected_revision)
            if state["status"] == "ready":
                return self._public(state)
            self._cancel_events[build_id] = threading.Event()
            state["status"] = "queued"
            state["reason_code"] = "long_video_resume_queued"
            saved = self._save(state, expected_revision=int(state["revision"]))
        if auto_start:
            self.start(build_id)
            return self._public(saved)
        if execute:
            return self.run(build_id)
        return self._public(saved)

    def start(self, build_id: str) -> threading.Thread | None:
        with self._lock:
            state = self._load(build_id)
            if state["status"] == "ready":
                return None
            if state["status"] in {"cancelled", "cancelling", "failed", "partial"}:
                self.resume(build_id, execute=False)
            running = self._threads.get(build_id)
            if running is not None and running.is_alive():
                return running
            thread = threading.Thread(
                target=self.run,
                args=(build_id,),
                daemon=True,
                name=f"long-video-{build_id}",
            )
            self._threads[build_id] = thread
            thread.start()
            return thread

    def join(self, build_id: str, timeout: float | None = None) -> dict[str, Any]:
        thread = self._threads.get(build_id)
        if thread is not None:
            thread.join(timeout)
        return self.status(build_id)

    # --------------------------------------------------------------------- query
    def _all_source_frames(self) -> list[dict[str, Any]]:
        state = self._load()
        frames: dict[tuple[Any, ...], dict[str, Any]] = {}
        for chunk in state["chunks"]:
            store = self._child_store(chunk)
            record = store.stage("timebase")
            if record is None:
                continue
            incremental = record.meta.get("incremental") or {}
            units = incremental.get("units") or {}
            for unit in units.values():
                for raw in unit.get("source_frames", ()) or ():
                    key = (
                        raw.get("source_id"), raw.get("timebase_id"),
                        raw.get("presentation_index"), raw.get("pts_ticks"),
                    )
                    frames[key] = _json_copy(raw)
        return sorted(
            frames.values(),
            key=lambda item: (item.get("presentation_index", 0), item.get("normalized_t_s") or 0.0),
        )

    def _persist_query_coverage(self, build: Mapping[str, Any]) -> None:
        with self._lock:
            source = self._source or LongVideoSource.from_dict(self._load()["source"])
            record = self.store.stage(LONG_VIDEO_QUERY_STAGE)
            existing = []
            bindings = {}
            if record is not None:
                existing = _json_copy(record.meta.get("records", ()))
                bindings = _json_copy(record.meta.get("bindings", {}))
            known = {item["coverage_id"] for item in existing}
            for coverage in self.coverage_cube.records:
                if coverage.coverage_id not in known:
                    existing.append(_json_copy(coverage))
                    bindings[coverage.coverage_id] = _json_copy(build["fingerprint"])
                    known.add(coverage.coverage_id)
            self.store.mark(
                LONG_VIDEO_QUERY_STAGE,
                status=StageStatus.READY,
                key="long-video-query:" + _digest(sorted(known)),
                version=LONG_VIDEO_VERSION,
                meta={
                    "source": source.to_dict(),
                    "records": existing,
                    "bindings": bindings,
                    "projection_of": "LongVideoCatalog.coverage_cube",
                },
            )

    def _coverage_bindings(self) -> dict[str, Any]:
        """Bind every persisted coverage id to its actual producing fingerprint."""
        bindings: dict[str, Any] = {}
        state = self._load()
        for chunk in state["chunks"]:
            for coverage in chunk.get("coverage", ()):
                bindings[coverage["coverage_id"]] = _json_copy(state["fingerprint"])
        record = self.store.stage(LONG_VIDEO_QUERY_STAGE)
        if record is not None:
            bindings.update(_json_copy(record.meta.get("bindings", {})))
        return bindings

    def _query_identity(self, request: IncrementalRequest) -> dict[str, Any]:
        return {
            "investigation_id": request.investigation_id,
            "source_id": request.source_id,
            "question_id": request.question_id,
            "question": request.question,
            "method": request.method,
            "window": request.window.model_dump(mode="json"),
            "rois": [roi.model_dump(mode="json") for roi in request.rois],
            "modalities": list(request.modalities),
            "entity_ids": list(request.entity_ids),
            "fingerprint": request.fingerprint,
        }

    def query(
        self,
        value: IncrementalRequest | Any,
        *,
        build_id: str | None = None,
        resume: bool = False,
    ) -> dict[str, Any]:
        state = self._load()
        source = LongVideoSource.from_dict(state["source"])
        request = IncrementalRequest.from_scope(value, fingerprint=state["fingerprint"])
        if request.investigation_id != self.investigation_id or request.source_id != source.source_id:
            raise LongVideoError("coverage_scope_mismatch")
        if (
            request.window.timebase_id != source.timebase_id
            or request.window.timebase_version != source.timebase_version
            or request.window.t_start < 0
            or request.window.t_end > source.duration_s
        ):
            raise LongVideoError("query_window_out_of_scope")
        if request.fingerprint is None:
            raise LongVideoError("fingerprint_invalid")
        identity = self._query_identity(request)
        query_root = self.store.root / "queries" / ("query_" + _digest(identity, 20))
        query_store = CatalogStore(query_root, video_id=source.source_id)
        delegate = SessionBuild(
            query_store,
            handlers=self.handlers,
            session_store=self.session_store,
            coverage_cube=self.coverage_cube,
        )
        builder = _QueryBuild(self, delegate)
        engine = CatalogIncremental(
            store=query_store,
            coverage_cube=self.coverage_cube,
            builder=builder,
            fingerprint=request.fingerprint,
            source_frame_manifest=self._all_source_frames(),
            coverage_bindings=self._coverage_bindings(),
        )
        result = engine.execute(request, build_id=build_id, resume=resume)
        result["query_scope_hash"] = _digest(identity)
        result["real_long_video_gate"] = source.validation_gate
        return result

    def coverage_by_second(self, value: IncrementalRequest | Any) -> dict[str, Any]:
        from .incremental import per_second_coverage

        return per_second_coverage(self.coverage_cube, value)


_IN_PROCESS_LEADER_LOCKS: dict[str, float] = {}
_LEADER_LOCK_GUARD = threading.Lock()


def schedule_catalog_autobuild(
    *,
    video_id: str,
    settings: Any = None,
    resume_leader: bool | None = None,
    auto_build: bool | None = None,
    distributed_lock_fn: Callable[[str], bool] | None = None,
    release_lock_fn: Callable[[str], None] | None = None,
    build_runner: Callable[[], Any] | None = None,
    run_async: bool = False,
) -> dict[str, Any]:
    """059 T024: Schedule async L0/L1/L2 catalog build only on the election leader replica.

    Honors ``PANOPTES_CATALOG_AUTO_BUILD`` and ``PANOPTES_RESUME_LEADER`` plus an
    optional ``056`` distributed lease lock so multi-replica deployments never run
    duplicate catalog compilations for the same ``video_id``.
    """
    is_auto = (
        bool(auto_build)
        if auto_build is not None
        else bool(getattr(settings, "catalog_auto_build", False))
    )
    if not is_auto:
        return {"scheduled": False, "video_id": str(video_id), "skipped_reason": "catalog_auto_build_disabled"}

    is_leader = (
        bool(resume_leader)
        if resume_leader is not None
        else bool(getattr(settings, "resume_leader", True))
    )
    if not is_leader:
        return {"scheduled": False, "video_id": str(video_id), "skipped_reason": "not_resume_leader"}

    lock_key = f"catalog_build:{video_id}"
    if distributed_lock_fn is not None:
        acquired = bool(distributed_lock_fn(lock_key))
    else:
        with _LEADER_LOCK_GUARD:
            if lock_key in _IN_PROCESS_LEADER_LOCKS:
                acquired = False
            else:
                _IN_PROCESS_LEADER_LOCKS[lock_key] = 1.0
                acquired = True
    if not acquired:
        return {"scheduled": False, "video_id": str(video_id), "skipped_reason": "distributed_lock_held"}

    def _run_and_release() -> Any:
        try:
            return build_runner() if build_runner is not None else {"status": "ready", "video_id": str(video_id)}
        finally:
            if release_lock_fn is not None:
                release_lock_fn(lock_key)
            elif distributed_lock_fn is None:
                with _LEADER_LOCK_GUARD:
                    _IN_PROCESS_LEADER_LOCKS.pop(lock_key, None)

    if run_async:
        t = threading.Thread(target=_run_and_release, name=f"catalog-autobuild-{video_id[:8]}", daemon=True)
        t.start()
        return {"scheduled": True, "async": True, "video_id": str(video_id), "lock_key": lock_key}
    outcome = _run_and_release()
    return {"scheduled": True, "async": False, "video_id": str(video_id), "lock_key": lock_key, "result": outcome}


__all__ = [
    "LONG_VIDEO_CONTROL_STAGE",
    "LONG_VIDEO_COVERAGE_STAGE",
    "LONG_VIDEO_QUERY_STAGE",
    "LONG_VIDEO_API_STAGE",
    "LONG_VIDEO_VERSION",
    "LongVideoCatalog",
    "LongVideoError",
    "schedule_catalog_autobuild",
]
