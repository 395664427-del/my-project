"""043 resumable Session BUILD over the 033 CatalogStore stage framework.

Only stage state, quality, coverage and small checkpoints are written here.  Existing
033 model artifacts are never rewritten by this adapter.  Expensive providers are
injected as stage handlers; their actual 041 cost events can be projected into the
session :class:`BudgetLedger`, and their free text is returned with an explicit
non-authoritative disclosure instead of being promoted to an artifact.

The control checkpoint lives in the ``session.build`` stage's metadata.  Stage keys
come from :func:`catalog.stages.stage_key`, so a ready/key hit is a real cache hit.
Every completion is revision fenced.  Cancellation keeps prior checkpoints and
quarantines a late stage result rather than merging it into the new generation.
"""
from __future__ import annotations

import copy
import hashlib
import json
import threading
import uuid
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from ...catalog.incremental import (
    CatalogIncremental,
    aggregate_stage_key,
    gap_identity,
    incremental_stage_key,
    is_incremental_scope,
    merge_stage_unit,
    normalize_gap,
    select_source_frames,
    stable_incremental_scope,
    stage_readiness,
    stage_units,
    stored_source_frames,
)
from ...catalog.quality import QualityCheck, QualityReport
from ...catalog.stages import StageStatus, stage_key
from ...catalog.store import CatalogStore
from ...evidence.coverage import CoverageCube, CoverageObservation
from ...evidence.graph import ROI, Window
from ...media.source_frames import SourceFrameLocatorManifest, validate_manifest_dict
from .budget import DIMENSIONS, BudgetLedger
from .reuse import canonical_fingerprint, unknown_cost
from .store import InvestigationSessionStore, RevisionConflict

BUILD_STAGES: tuple[str, ...] = (
    "timebase",
    "shots",
    "detect",
    "tracks",
    "ocr",
    "asr",
    "embed",
    "semantic",
)
CONTROL_STAGE = "session.build"
_BUILD_VERSION = "session-build@1"
_ACTIVE = frozenset({"queued", "building", "cancelling"})
_TERMINAL = frozenset({"ready", "failed", "cancelled"})


def _now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def _json_copy(value: Any) -> Any:
    if hasattr(value, "model_dump"):
        value = value.model_dump(mode="json")
    # Round-tripping both copies and proves the checkpoint is JSON safe.  NaN is not
    # a valid unknown value; unknowns must be null or an explicit status.
    return json.loads(json.dumps(value, ensure_ascii=False, allow_nan=False))


def disclose_model_free_text(value: str | None) -> dict[str, Any]:
    """Disclose model prose without editing it or treating it as a model artifact."""
    if value is None:
        return {
            "present": False,
            "text": None,
            "authority": "not_applicable",
            "disclosure_zh": "本次阶段没有返回模型自由文本。",
            "disclosure_en": "No model free text was returned by this stage.",
        }
    text = str(value)
    return {
        "present": True,
        "text": text,
        "authority": "unverified_model_text",
        "disclosure_zh": "以下是模型自由文本，仅供审阅；未改写为033模型产物，也不是独立证据或确定性结论。",
        "disclosure_en": (
            "The following is unverified model free text for review only; it was not rewritten "
            "into a 033 model artifact and is neither independent evidence nor a deterministic conclusion."
        ),
    }


class BuildError(RuntimeError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


class StageValidationError(BuildError):
    pass


class LateBuildResult(BuildError):
    """A completion from an old checkpoint/cancelled generation was not merged."""

    def __init__(self, code: str = "revision_conflict", *, stage: str = ""):
        self.stage = stage
        super().__init__(code)


@dataclass(frozen=True)
class StageOutcome:
    """Provider result projected into quality/coverage/cost, not an artifact write."""

    quality: QualityReport | Mapping[str, Any] | None = None
    coverage: tuple[CoverageObservation | Mapping[str, Any], ...] = ()
    cost_events: tuple[Mapping[str, Any], ...] = ()
    source_frame_manifest: SourceFrameLocatorManifest | Mapping[str, Any] | None = None
    checkpoint: Mapping[str, Any] = field(default_factory=dict)
    output: Any = None
    model_free_text: str | None = None


@dataclass(frozen=True)
class StageContext:
    build_id: str
    stage: str
    scope: Mapping[str, Any]
    fingerprint: Mapping[str, Any]
    checkpoint: Mapping[str, Any]
    attempt: int
    _cancelled: Callable[[], bool]

    def cancelled(self) -> bool:
        return bool(self._cancelled())


class SessionBuild:
    """Session-scoped, synchronous core with an optional background-thread facade."""

    def __init__(
        self,
        store: CatalogStore,
        *,
        handlers: Mapping[str, Callable[[StageContext], StageOutcome | Mapping[str, Any]]] | None = None,
        session_store: InvestigationSessionStore | None = None,
        coverage_cube: CoverageCube | None = None,
        budget_ledger: BudgetLedger | None = None,
        clock: Callable[[], str] | None = None,
    ) -> None:
        self.store = store
        self.handlers = dict(handlers or {})
        self.session_store = session_store
        self.coverage_cube = coverage_cube
        self.budget_ledger = budget_ledger
        self.clock = clock or _now
        self._lock = threading.RLock()
        self._cancel_events: dict[str, threading.Event] = {}
        self._threads: dict[str, threading.Thread] = {}

    # --------------------------------------------------------------- checkpoints
    def _control(self) -> dict[str, Any] | None:
        record = self.store.stage(CONTROL_STAGE)
        if record is None:
            return None
        raw = record.meta.get("build")
        return copy.deepcopy(raw) if isinstance(raw, Mapping) else None

    def _load(self, build_id: str | None = None) -> dict[str, Any]:
        record = self._control()
        if record is None:
            raise KeyError(build_id or "current BUILD")
        if build_id is not None and record["build_id"] != build_id:
            raise LateBuildResult("build_superseded")
        return record

    @staticmethod
    def _request_fingerprint(record: Mapping[str, Any]) -> dict[str, Any]:
        scope = record["scope"]
        if is_incremental_scope(scope):
            scope = stable_incremental_scope(scope)
        return _json_copy({
            "investigation_id": record["investigation_id"],
            "source_id": record["source_id"],
            "fingerprint": record["fingerprint"],
            "stages": record["stages"],
            "scope": scope,
        })

    @staticmethod
    def _build_key(record: Mapping[str, Any]) -> str:
        digest = hashlib.sha256(
            json.dumps(SessionBuild._request_fingerprint(record), sort_keys=True).encode("utf-8"),
        ).hexdigest()[:16]
        return f"session-build:{digest}"

    def _stage_key(
        self,
        record: Mapping[str, Any],
        stage: str,
        gap: Mapping[str, Any] | None = None,
    ) -> str:
        fingerprint = record["fingerprint"]
        if gap is not None:
            return incremental_stage_key(fingerprint, stage, gap)
        tools = fingerprint.get("tool_versions") or {}
        version = str(tools.get(stage) or tools.get("legacy_tools") or "unknown")
        scope = record["scope"]
        scoped = {
            "fingerprint": fingerprint,
            "scope": scope,
            "build_stage": stage,
        }
        params = hashlib.sha256(
            json.dumps(scoped, ensure_ascii=False, sort_keys=True).encode("utf-8"),
        ).hexdigest()[:24]
        return stage_key(fingerprint["content_hash"], stage, _BUILD_VERSION, params_hash=params, upstream_hash=version)

    def _sync_session(
        self,
        record: Mapping[str, Any],
        status: str,
        *,
        expected_session_revision: int | None = None,
    ) -> None:
        if self.session_store is None:
            return
        investigation_id = str(record["investigation_id"])
        head = self.session_store.get_session(investigation_id)
        expected = head["revision"] if expected_session_revision is None else expected_session_revision
        self.session_store.update_session_head(
            investigation_id,
            expected_revision=expected,
            status=status,
            job_id=str(record["build_id"]),
        )

    def _save(
        self,
        record: Mapping[str, Any],
        *,
        expected_revision: int,
        session_status: str,
        expected_session_revision: int | None = None,
        sync_session: bool = True,
    ) -> dict[str, Any]:
        """CAS the control record, then let 033 persist its small stage projection."""
        with self._lock:
            current = self._control()
            if current is None or current["build_id"] != record["build_id"]:
                raise LateBuildResult("build_superseded")
            if int(current["revision"]) != int(expected_revision):
                raise LateBuildResult("revision_conflict")
            candidate = copy.deepcopy(dict(record))
            candidate["revision"] = int(expected_revision) + 1
            candidate["updated_at"] = self.clock()
            # Fence the Session projection before making the provider checkpoint
            # visible.  033's atomic JSON write then protects readers from half JSON.
            if sync_session:
                self._sync_session(
                    candidate,
                    session_status,
                    expected_session_revision=expected_session_revision,
                )
            status = StageStatus.BUILDING
            error = ""
            if candidate["status"] == "ready":
                status = StageStatus.READY
            elif candidate["status"] in {"failed", "cancelled"}:
                status = StageStatus.FAILED
                error = str(candidate.get("reason_code") or candidate["status"])
            self.store.mark(
                CONTROL_STAGE,
                status=status,
                key=self._build_key(candidate),
                version=_BUILD_VERSION,
                error=error,
                meta={"build": candidate},
            )
            return candidate

    def _initial(self, record: Mapping[str, Any]) -> dict[str, Any]:
        candidate = copy.deepcopy(dict(record))
        candidate["revision"] = 1
        candidate["created_at"] = self.clock()
        candidate["updated_at"] = candidate["created_at"]
        self._sync_session(candidate, "queued")
        self.store.mark(
            CONTROL_STAGE,
            status=StageStatus.BUILDING,
            key=self._build_key(candidate),
            version=_BUILD_VERSION,
            meta={"build": candidate},
        )
        return candidate

    # ------------------------------------------------------------------ public API
    def enqueue(
        self,
        *,
        investigation_id: str,
        source_id: str,
        fingerprint: Mapping[str, Any],
        stages: Iterable[str] = BUILD_STAGES,
        scope: Mapping[str, Any] | None = None,
        build_id: str | None = None,
        auto_start: bool = False,
    ) -> dict[str, Any]:
        """Persist a real queued BUILD before optionally starting its worker."""
        stage_names = tuple(dict.fromkeys(str(stage).strip() for stage in stages if str(stage).strip()))
        if not stage_names:
            raise ValueError("at least one BUILD stage is required")
        normalized_scope = _json_copy(scope or {})
        if is_incremental_scope(normalized_scope):
            normalized_scope["investigation_id"] = investigation_id
            normalized_scope["source_id"] = source_id
            normalized_gaps = []
            for raw_gap in normalized_scope.get("gaps", ()):
                gap = dict(raw_gap)
                gap.setdefault("investigation_id", investigation_id)
                gap.setdefault("source_id", source_id)
                gap.setdefault("question_id", normalized_scope.get("question_id") or "")
                normalized_gaps.append(normalize_gap(gap))
            normalized_scope["gaps"] = normalized_gaps
        canonical = canonical_fingerprint({**dict(fingerprint), "source_id": source_id})
        build_id = build_id or f"build_{uuid.uuid4().hex[:20]}"
        with self._lock:
            existing = self._control()
            if existing is not None and existing["build_id"] == build_id:
                request = self._request_fingerprint(existing)
                candidate_request = {
                    "investigation_id": investigation_id,
                    "source_id": source_id,
                    "fingerprint": canonical,
                    "stages": list(stage_names),
                    "scope": normalized_scope,
                }
                if request != _json_copy(candidate_request):
                    raise BuildError("build_idempotency_conflict")
                if auto_start and existing["status"] in {"queued", "building"}:
                    self.start(build_id)
                return existing
            record = {
                "build_id": build_id,
                "investigation_id": investigation_id,
                "source_id": source_id,
                "fingerprint": canonical,
                "stages": list(stage_names),
                "scope": normalized_scope,
                "status": "queued",
                "reason_code": "build_queued",
                "error": None,
                "completed_stages": [],
                "reused_stages": [],
                "stage_status": {stage: "missing" for stage in stage_names},
                "checkpoints": {},
                "incremental_checkpoints": {},
                "unit_status": {},
                "computed_units": [],
                "reused_units": [],
                "completed_units": [],
                "failed_units": [],
                "late_rejections": [],
                "cost": unknown_cost(),
                "metered_event_count": 0,
                "model_free_text": None,
                "compact_declared": True,
                "compact_declaration": {
                    "zh": "阶段检查点只保存必要状态；模型自由文本单独披露，不回写模型产物。",
                    "en": "Stage checkpoints retain only required state; model free text is disclosed separately and never rewritten into model artifacts.",
                },
            }
            result = self._initial(record)
            self._cancel_events[build_id] = threading.Event()
        if auto_start:
            self.start(build_id)
        return result

    def status(self, build_id: str | None = None) -> dict[str, Any]:
        with self._lock:
            return copy.deepcopy(self._load(build_id))

    def start(self, build_id: str) -> threading.Thread:
        with self._lock:
            running = self._threads.get(build_id)
            if running is not None and running.is_alive():
                return running
            thread = threading.Thread(
                target=self.run,
                args=(build_id,),
                daemon=True,
                name=f"session-catalog-{build_id}",
            )
            self._threads[build_id] = thread
            thread.start()
            return thread

    def join(self, build_id: str, timeout: float | None = None) -> dict[str, Any]:
        thread = self._threads.get(build_id)
        if thread is not None:
            thread.join(timeout)
        return self.status(build_id)

    def cancel(self, build_id: str) -> dict[str, Any]:
        with self._lock:
            record = self._load(build_id)
            if record["status"] in _TERMINAL:
                return record
            event = self._cancel_events.setdefault(build_id, threading.Event())
            event.set()
            record["status"] = "cancelled" if record["status"] == "queued" else "cancelling"
            record["reason_code"] = "build_cancel_requested"
            saved = self._save(
                record,
                expected_revision=int(record["revision"]),
                session_status="cancelling" if record["status"] == "cancelling" else "cancelled",
            )
            if saved["status"] == "cancelling":
                return saved
            # A queued worker has not started, so no provider can complete later.
            return saved

    def resume(self, build_id: str) -> dict[str, Any]:
        with self._lock:
            record = self._load(build_id)
            if record["status"] not in {"cancelled", "failed", "partial"}:
                return self.run(build_id)
            self._cancel_events[build_id] = threading.Event()
            record["status"] = "queued"
            record["reason_code"] = "build_resume_queued"
            record["error"] = None
            self._save(
                record,
                expected_revision=int(record["revision"]),
                session_status="queued",
            )
        return self.run(build_id)

    # --------------------------------------------------------------- stage quality
    @staticmethod
    def _quality_report(outcome: StageOutcome) -> dict[str, Any]:
        quality = outcome.quality
        if quality is None:
            raise StageValidationError("quality_report_required")
        report = quality.to_dict() if isinstance(quality, QualityReport) else _json_copy(quality)
        if not isinstance(report, dict) or not isinstance(report.get("checks"), list):
            raise StageValidationError("quality_report_invalid")
        return report

    @staticmethod
    def _manifest(outcome: StageOutcome) -> SourceFrameLocatorManifest | None:
        value = outcome.source_frame_manifest
        if value is None:
            return None
        if isinstance(value, SourceFrameLocatorManifest):
            return value
        try:
            return validate_manifest_dict(_json_copy(value))
        except (TypeError, ValueError) as exc:
            raise StageValidationError("measured_source_pts_invalid") from exc

    def _validate_timing(self, record: Mapping[str, Any], outcome: StageOutcome, report: dict[str, Any]) -> None:
        manifest = self._manifest(outcome)
        problem = ""
        if manifest is None:
            problem = "measured_source_pts_required"
        else:
            timing = manifest.timing
            frames = manifest.frames
            if (
                timing.source_id != record["source_id"]
                or timing.validity != "valid"
                or timing.decoded_frame_count is None
                or timing.decoded_frame_count < 1
                or timing.measured_duration_s is None
                or not any(frame.clock_source in {"decoded_pts", "packet_pts"} for frame in frames)
                or any(frame.clock_source == "synthesized_unverified" for frame in frames)
            ):
                problem = "measured_source_pts_invalid"
        if not problem:
            return
        check = QualityCheck(
            name="measured_source_pts",
            ok=False,
            value=None,
            threshold=1.0,
            unit="frames",
            note_zh="时基必须来自实际解码PTS/帧清单；容器fps/duration不能冒充实测定位。",
            note_en="The timebase requires decoded PTS/frame evidence; container FPS/duration is not measured localization.",
        )
        report["checks"] = [*report.get("checks", []), check.to_dict()]
        report["ok"] = False
        report["failed"] = [*report.get("failed", []), problem]
        report["summary_zh"] = "实测源帧PTS质量门未通过；容器参数未被当作实测时间。"
        report["summary_en"] = "Measured source PTS quality failed; container metadata was not promoted to measured time."
        raise StageValidationError(problem)

    @staticmethod
    def _coverage(outcome: StageOutcome) -> list[CoverageObservation]:
        result = []
        for raw in outcome.coverage:
            try:
                item = raw if isinstance(raw, CoverageObservation) else CoverageObservation.model_validate(raw)
            except (TypeError, ValueError) as exc:
                raise StageValidationError("coverage_observation_invalid") from exc
            if (
                item.record_status == "committed"
                and item.partition in {"inspected", "sampled", "measured"}
                and item.legacy_unverified
            ):
                raise StageValidationError("measured_source_pts_required")
            result.append(item)
        return result

    def _preflight_merge(
        self,
        record: Mapping[str, Any],
        coverage: Iterable[CoverageObservation] = (),
        *,
        expected_session_revision: int | None,
        gap: Mapping[str, Any] | None = None,
    ) -> None:
        """Reject a late or out-of-scope completion before any side effect."""
        current = self._load(str(record["build_id"]))
        if int(current["revision"]) != int(record["revision"]):
            raise LateBuildResult("revision_conflict", stage=str(record.get("current_stage") or ""))
        if expected_session_revision is not None and self.session_store is not None:
            head = self.session_store.get_session(str(record["investigation_id"]))
            if int(head["revision"]) != int(expected_session_revision):
                raise LateBuildResult("session_revision_conflict")
        expected_window = Window.model_validate(gap["window"]) if gap is not None else None
        expected_roi = ROI.model_validate(gap["roi"]) if gap is not None else None
        for item in coverage:
            if (
                item.investigation_id != record["investigation_id"]
                or item.source_id != record["source_id"]
                or item.window.timebase_version != record["fingerprint"]["timebase_version"]
            ):
                raise StageValidationError("coverage_scope_mismatch")
            if gap is not None and expected_window is not None and expected_roi is not None:
                if (
                    (gap.get("question_id") and item.question_id != gap["question_id"])
                    or item.roi != expected_roi
                    or item.modality != gap["modality"]
                    or item.timebase_id != expected_window.timebase_id
                    or item.window.t_start < expected_window.t_start
                    or item.window.t_end > expected_window.t_end
                ):
                    raise StageValidationError("coverage_scope_mismatch")
            if self.coverage_cube is not None:
                if self.coverage_cube.investigation_id != item.investigation_id:
                    raise StageValidationError("coverage_scope_mismatch")
                existing = next(
                    (value for value in self.coverage_cube.records if value.coverage_id == item.coverage_id),
                    None,
                )
                if existing is not None and gap is None:
                    raise StageValidationError("duplicate_coverage_id")
                if (
                    existing is not None
                    and existing.model_dump(mode="json") != item.model_dump(mode="json")
                ):
                    raise StageValidationError("duplicate_coverage_id")

    def _quarantine_late(
        self,
        record: dict[str, Any],
        stage: str,
        code: str,
        outcome: StageOutcome | None,
    ) -> dict[str, Any]:
        """Append audit-only late evidence while preserving the newer lifecycle."""
        latest = self._load(record["build_id"])
        self._late(latest, stage, code, outcome)
        session_status = {
            "ready": "queued",
            "cancelled": "cancelled",
            "failed": "failed",
            "cancelling": "cancelling",
        }.get(latest["status"], "preprocessing")
        return self._save(
            latest,
            expected_revision=int(latest["revision"]),
            session_status=session_status,
            sync_session=False,
        )

    def _consume_costs(self, record: dict[str, Any], outcome: StageOutcome) -> None:
        if outcome.cost_events and self.budget_ledger is None:
            raise StageValidationError("budget_ledger_required")
        consumed = 0
        if self.budget_ledger is not None:
            consumed = self.budget_ledger.consume_trace_events(list(outcome.cost_events))
        record["metered_event_count"] = int(record.get("metered_event_count", 0)) + consumed
        if not record["metered_event_count"]:
            record["cost"] = unknown_cost()
            return
        assert self.budget_ledger is not None
        snapshot = self.budget_ledger.snapshot()
        usage = {dimension: snapshot["limits"][dimension]["used"] for dimension in DIMENSIONS}
        unknown = [dimension for dimension in DIMENSIONS if usage[dimension] is None]
        record["cost"] = {
            "status": "unknown" if unknown else "known",
            "usage": usage,
            "unknown_dimensions": unknown,
            "entries": snapshot["entries"],
            "balance_state": snapshot["balance_state"],
        }

    def _accept_stage(
        self,
        record: dict[str, Any],
        stage: str,
        outcome: StageOutcome,
        *,
        expected_session_revision: int | None,
        gap: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        report = self._quality_report(outcome)
        validation_error = ""
        if stage == "timebase":
            try:
                self._validate_timing(record, outcome, report)
            except StageValidationError as exc:
                validation_error = exc.code
        coverage = self._coverage(outcome)
        self._preflight_merge(
            record,
            coverage,
            expected_session_revision=expected_session_revision,
            gap=gap,
        )
        if not report.get("ok") and not validation_error:
            validation_error = "quality_gate_failed"
        key = self._stage_key(record, stage, gap)
        if validation_error:
            if gap is not None:
                raise StageValidationError(validation_error)
            self.store.mark(
                stage,
                status=StageStatus.FAILED,
                key=key,
                version=_BUILD_VERSION,
                error=validation_error,
                quality=report,
                meta={"scope": record["scope"]},
            )
            raise StageValidationError(validation_error)

        # Consume actual cost and coverage only after the quality gate.  No output or
        # model prose is written to ArtifactStore by this adapter.
        self._consume_costs(record, outcome)
        coverage_ids = []
        if self.coverage_cube is not None:
            existing_by_id = {item.coverage_id: item for item in self.coverage_cube.records}
            for item in coverage:
                if item.coverage_id not in existing_by_id:
                    self.coverage_cube.append(item)
                    existing_by_id[item.coverage_id] = item
                coverage_ids.append(item.coverage_id)
        else:
            coverage_ids = [item.coverage_id for item in coverage]
        manifest = self._manifest(outcome)
        if gap is not None:
            return self._accept_incremental_stage(
                record,
                stage,
                outcome,
                gap=gap,
                report=report,
                key=key,
                coverage_ids=coverage_ids,
                manifest=manifest,
                expected_session_revision=expected_session_revision,
            )
        meta = {
            "scope": record["scope"],
            "coverage_ids": coverage_ids,
            "source_frame_manifest_ref": (
                manifest.timing.frame_manifest_ref.artifact_id if manifest is not None else None
            ),
            "artifact_write": "not_performed_by_session_adapter",
        }
        self.store.mark(
            stage,
            status=StageStatus.READY,
            key=key,
            version=_BUILD_VERSION,
            quality=report,
            meta=meta,
        )
        previous = record["checkpoints"].get(stage, {})
        record["checkpoints"][stage] = {
            "stage": stage,
            "key": key,
            "quality": report,
            "coverage_ids": coverage_ids,
            "checkpoint": _json_copy(outcome.checkpoint),
            "attempt": int(previous.get("attempt", 0)) + 1,
            "cost": copy.deepcopy(record["cost"]),
        }
        if stage not in record["completed_stages"]:
            record["completed_stages"].append(stage)
        record["stage_status"][stage] = "ready"
        if outcome.model_free_text is not None:
            record["model_free_text"] = disclose_model_free_text(outcome.model_free_text)
        remaining = [name for name in record["stages"] if name not in record["completed_stages"]]
        record["status"] = "building" if remaining else "ready"
        record["reason_code"] = "stage_checkpointed" if remaining else "build_ready"
        saved = self._save(
            record,
            expected_revision=int(record["revision"]),
            session_status="preprocessing" if remaining else "queued",
            expected_session_revision=expected_session_revision,
        )
        return saved

    # ---------------------------------------------------------- incremental units
    @staticmethod
    def _incremental_gaps(record: dict[str, Any]) -> list[dict[str, Any]]:
        scope = record["scope"]
        gaps = []
        for raw in scope.get("gaps", ()):
            gap = dict(raw)
            gap.setdefault("investigation_id", record["investigation_id"])
            gap.setdefault("source_id", record["source_id"])
            gap.setdefault("question_id", scope.get("question_id") or "")
            gaps.append(normalize_gap(gap))
        scope["gaps"] = gaps
        return gaps

    def _current_stage_states(
        self,
        record: Mapping[str, Any],
        stage: str,
        *,
        units: Mapping[str, Mapping[str, Any]] | None = None,
    ) -> dict[str, dict[str, Any]]:
        existing = self.store.stage(stage)
        states = stage_units(existing.meta if existing is not None else None)
        if units:
            for unit_id, state in units.items():
                states[str(unit_id)] = copy.deepcopy(dict(state))
        current = {}
        for gap in self._incremental_gaps(dict(record)):
            if stage not in gap.get("stages", ()):
                continue
            unit_id = gap["unit_id"]
            current[unit_id] = states.get(unit_id, {
                "key": self._stage_key(record, stage, gap),
                "status": "missing",
                "attempt": 0,
            })
        return current

    def _accept_incremental_stage(
        self,
        record: dict[str, Any],
        stage: str,
        outcome: StageOutcome,
        *,
        gap: Mapping[str, Any],
        report: Mapping[str, Any],
        key: str,
        coverage_ids: list[str],
        manifest: SourceFrameLocatorManifest | None,
        expected_session_revision: int | None,
    ) -> dict[str, Any]:
        unit_id = str(gap["unit_id"])
        existing = self.store.stage(stage)
        previous = stage_units(existing.meta if existing is not None else None).get(unit_id, {})
        if manifest is not None:
            frames = select_source_frames(manifest, gap)
            source_frames = [frame.model_dump(mode="json") for frame in frames]
        else:
            source_frames = _json_copy(gap.get("source_frames", ()))
        state = {
            "unit_id": unit_id,
            "stage": stage,
            "key": key,
            "status": "ready",
            "reason_code": "stage_key_match",
            "fingerprint": _json_copy(record["fingerprint"]),
            "scope": gap_identity(gap),
            "coverage_ids": list(coverage_ids),
            "source_frames": source_frames,
            "source_frame_manifest_ref": (
                manifest.timing.frame_manifest_ref.artifact_id if manifest is not None else None
            ),
            "checkpoint": _json_copy(outcome.checkpoint),
            "quality": _json_copy(report),
            "attempt": int(previous.get("attempt", 1) or 1),
            "cost": copy.deepcopy(record["cost"]),
            "artifact_write": "not_performed_by_session_adapter",
        }
        meta = merge_stage_unit(existing.meta if existing is not None else {"scope": record["scope"]}, unit_id, state)
        meta["scope"] = _json_copy(record["scope"])
        current_states = self._current_stage_states(record, stage, units={unit_id: state})
        all_ready = all(
            item.get("status") == "ready"
            and item.get("key") == self._stage_key(record, stage, gap)
            for gap in self._incremental_gaps(record)
            if stage in gap.get("stages", ())
            for item in [current_states[gap["unit_id"]]]
        )
        any_failed = any(item.get("status") == "failed" for item in current_states.values())
        aggregate_status = (
            StageStatus.READY if all_ready
            else StageStatus.FAILED if any_failed and all(
                item.get("status") in {"ready", "failed"} for item in current_states.values()
            )
            else StageStatus.BUILDING
        )
        aggregate_key = aggregate_stage_key(record["fingerprint"], stage, current_states)
        self.store.mark(
            stage,
            status=aggregate_status,
            key=aggregate_key,
            version=_BUILD_VERSION,
            error="incremental_partial" if aggregate_status is StageStatus.FAILED else "",
            quality=report if aggregate_status is StageStatus.READY else None,
            attempts=max(int(existing.attempts if existing is not None else 0), int(state["attempt"])),
            meta=meta,
        )
        unit_checkpoints = record.setdefault("incremental_checkpoints", {}).setdefault(unit_id, {})
        unit_checkpoints[stage] = copy.deepcopy(state)
        unit_status = record.setdefault("unit_status", {}).setdefault(unit_id, {
            "unit_id": unit_id,
            "status": "building",
            "stages": {},
        })
        unit_status["stages"][stage] = {
            "status": "ready",
            "reason_code": "stage_key_match",
            "key": key,
            "coverage_ids": list(coverage_ids),
        }
        unit_status["status"] = "building"
        computed = {"unit_id": unit_id, "stage": stage}
        if computed not in record.setdefault("computed_units", []):
            record["computed_units"].append(computed)
        record["stage_status"][stage] = aggregate_status.value
        if outcome.model_free_text is not None:
            record["model_free_text"] = disclose_model_free_text(outcome.model_free_text)
        record["status"] = "building"
        record["reason_code"] = "stage_checkpointed"
        return self._save(
            record,
            expected_revision=int(record["revision"]),
            session_status="preprocessing",
            expected_session_revision=expected_session_revision,
        )

    # --------------------------------------------------------------- running stages
    @staticmethod
    def _outcome(raw: StageOutcome | Mapping[str, Any]) -> StageOutcome:
        if isinstance(raw, StageOutcome):
            return raw
        if isinstance(raw, Mapping):
            try:
                return StageOutcome(**dict(raw))
            except TypeError as exc:
                raise StageValidationError("stage_outcome_invalid") from exc
        raise StageValidationError("stage_outcome_invalid")

    def _late(self, record: dict[str, Any], stage: str, code: str, outcome: StageOutcome | None = None) -> None:
        rejection = {
            "stage": stage,
            "reason_code": code,
            "cost_events": _json_copy(outcome.cost_events if outcome is not None else ()),
            "merge_policy": "audit_only_no_checkpoint_merge",
        }
        record.setdefault("late_rejections", []).append(rejection)

    def _finish_cancelled(self, record: dict[str, Any]) -> dict[str, Any]:
        # cancel() itself checkpoints ``cancelling`` and advances the revision.  Reload
        # that head so a provider returning afterwards cannot write through the old one.
        latest = self._load(record["build_id"])
        known = {(item["stage"], item["reason_code"]) for item in latest.get("late_rejections", [])}
        for item in record.get("late_rejections", []):
            key = (item["stage"], item["reason_code"])
            if key not in known:
                latest.setdefault("late_rejections", []).append(item)
                known.add(key)
        latest["status"] = "cancelled"
        latest["reason_code"] = "build_cancelled"
        return self._save(
            latest,
            expected_revision=int(latest["revision"]),
            session_status="cancelled",
        )

    def _fail(self, record: dict[str, Any], stage: str, error: BuildError | Exception) -> dict[str, Any]:
        code = error.code if isinstance(error, BuildError) else "stage_failed"
        if stage:
            existing = self.store.stage(stage)
            self.store.mark(
                stage,
                status=StageStatus.FAILED,
                key=self._stage_key(record, stage),
                version=_BUILD_VERSION,
                error=code,
                quality=existing.quality if existing is not None else None,
                meta={"scope": record["scope"]},
            )
        record["status"] = "failed"
        record["reason_code"] = code
        record["error"] = {
            "code": code,
            "stage": stage,
            "zh": f"阶段 {stage} 未完成：{code}；已完成检查点保留，不把失败写成目录就绪。",
            "en": f"Stage {stage} did not complete: {code}; completed checkpoints are retained and failure is not reported as catalog readiness.",
        }
        if stage:
            record["stage_status"][stage] = "failed"
        return self._save(
            record,
            expected_revision=int(record["revision"]),
            session_status="failed",
        )

    def _fail_incremental_unit(
        self,
        record: dict[str, Any],
        gap: Mapping[str, Any],
        stage: str,
        error: BuildError | Exception,
    ) -> dict[str, Any]:
        """Checkpoint one failed unit and keep independent units executable."""
        code = error.code if isinstance(error, BuildError) else "stage_failed"
        unit_id = str(gap["unit_id"])
        key = self._stage_key(record, stage, gap)
        existing = self.store.stage(stage)
        previous = stage_units(existing.meta if existing is not None else None).get(unit_id, {})
        state = {
            **copy.deepcopy(previous),
            "unit_id": unit_id,
            "stage": stage,
            "key": key,
            "status": "failed",
            "reason_code": code,
            "fingerprint": _json_copy(record["fingerprint"]),
            "scope": gap_identity(gap),
            "coverage_ids": [],
            "attempt": int(previous.get("attempt", 1) or 1),
        }
        meta = merge_stage_unit(existing.meta if existing is not None else {"scope": record["scope"]}, unit_id, state)
        meta["scope"] = _json_copy(record["scope"])
        current_states = self._current_stage_states(record, stage, units={unit_id: state})
        terminal = all(item.get("status") in {"ready", "failed"} for item in current_states.values())
        aggregate_status = StageStatus.FAILED if terminal else StageStatus.BUILDING
        self.store.mark(
            stage,
            status=aggregate_status,
            key=aggregate_stage_key(record["fingerprint"], stage, current_states),
            version=_BUILD_VERSION,
            error=code if aggregate_status is StageStatus.FAILED else "",
            quality=None,
            attempts=max(int(existing.attempts if existing is not None else 0), int(state["attempt"])),
            meta=meta,
        )
        unit_status = record.setdefault("unit_status", {}).setdefault(unit_id, {
            "unit_id": unit_id,
            "status": "failed",
            "stages": {},
        })
        unit_status["status"] = "failed"
        unit_status["stages"][stage] = {"status": "failed", "reason_code": code, "key": key}
        failure = {
            "unit_id": unit_id,
            "stage": stage,
            "reason_code": code,
            "scope": gap_identity(gap),
        }
        record.setdefault("failed_units", []).append(failure)
        record["stage_status"][stage] = aggregate_status.value
        record["status"] = "building"
        record["reason_code"] = "incremental_unit_failed"
        record["error"] = {
            "code": code,
            "stage": stage,
            "unit_id": unit_id,
            "zh": f"局部单元 {unit_id} 的阶段 {stage} 未完成：{code}；其它窗口/ROI/实体/模态不因此被标记为全片覆盖。",
            "en": f"Scoped unit {unit_id} stage {stage} did not complete: {code}; no whole-source coverage is inferred for other windows, ROIs, entities or modalities.",
        }
        return self._save(
            record,
            expected_revision=int(record["revision"]),
            session_status="preprocessing",
        )

    def _run_incremental(self, record: dict[str, Any]) -> dict[str, Any]:
        """Run independent scoped units; no branch can request a full-source BUILD."""
        build_id = str(record["build_id"])
        gaps = self._incremental_gaps(record)
        for gap in gaps:
            unit_id = str(gap["unit_id"])
            unit_status = record.setdefault("unit_status", {}).setdefault(unit_id, {
                "unit_id": unit_id,
                "status": "building",
                "stages": {},
            })
            unit_failed = False
            for stage in gap.get("stages", ()):
                event = self._cancel_events.setdefault(build_id, threading.Event())
                if event.is_set():
                    return self._finish_cancelled(record)
                if unit_failed:
                    unit_status["stages"].setdefault(stage, {
                        "status": "stale",
                        "reason_code": "upstream_unit_failed",
                    })
                    continue
                readiness = stage_readiness(self.store, stage, gap, record["fingerprint"])
                if readiness.reusable:
                    unit_status["stages"][stage] = {
                        "status": "ready",
                        "reason_code": readiness.reason_code,
                        "key": readiness.key,
                    }
                    reused = {"unit_id": unit_id, "stage": stage}
                    if reused not in record.setdefault("reused_units", []):
                        record["reused_units"].append(reused)
                    continue
                handler = self.handlers.get(stage)
                if handler is None:
                    record = self._fail_incremental_unit(
                        record,
                        gap,
                        stage,
                        BuildError("stage_capability_unavailable"),
                    )
                    unit_failed = True
                    continue
                expected_session_revision = None
                if self.session_store is not None:
                    expected_session_revision = self.session_store.get_session(record["investigation_id"])["revision"]
                existing = self.store.stage(stage)
                persisted = stage_units(existing.meta if existing is not None else None).get(unit_id, {})
                previous = record.setdefault("incremental_checkpoints", {}).get(unit_id, {}).get(stage, persisted)
                attempt = max(
                    int(previous.get("attempt", 0) or 0),
                    int(persisted.get("attempt", 0) or 0),
                ) + 1
                building_state = {
                    **copy.deepcopy(persisted),
                    "unit_id": unit_id,
                    "stage": stage,
                    "key": readiness.key,
                    "status": "building",
                    "reason_code": "stage_running",
                    "fingerprint": _json_copy(record["fingerprint"]),
                    "scope": gap_identity(gap),
                    # A new generation must not bind its fingerprint to old coverage.
                    "coverage_ids": [],
                    "checkpoint": _json_copy(previous.get("checkpoint", {})),
                    "attempt": attempt,
                }
                meta = merge_stage_unit(
                    existing.meta if existing is not None else {"scope": record["scope"]},
                    unit_id,
                    building_state,
                )
                meta["scope"] = _json_copy(record["scope"])
                self.store.mark(
                    stage,
                    status=StageStatus.BUILDING,
                    key=readiness.key,
                    version=_BUILD_VERSION,
                    attempts=attempt,
                    meta=meta,
                )
                unit_status["stages"][stage] = {
                    "status": "building",
                    "reason_code": "stage_running",
                    "key": readiness.key,
                }
                if not gap.get("source_frames"):
                    frames = stored_source_frames(self.store, gap)
                    gap["source_frames"] = [frame.model_dump(mode="json") for frame in frames]
                    gap["source_frame_refs"] = [{
                        "presentation_index": frame.presentation_index,
                        "pts_ticks": frame.pts_ticks,
                        "normalized_t_s": frame.normalized_t_s,
                        "timebase_version": frame.timebase_version,
                    } for frame in frames]
                scoped = copy.deepcopy(record["scope"])
                scoped["gaps"] = [copy.deepcopy(gap)]
                scoped["current_gap_id"] = unit_id
                scoped["full_build"] = False
                context = StageContext(
                    build_id=build_id,
                    stage=stage,
                    scope=scoped,
                    fingerprint=copy.deepcopy(record["fingerprint"]),
                    checkpoint=copy.deepcopy(previous.get("checkpoint", {})),
                    attempt=attempt,
                    _cancelled=event.is_set,
                )
                try:
                    raw = handler(context)
                    outcome = self._outcome(raw)
                except Exception as exc:  # noqa: BLE001 - failure remains scoped to this unit
                    record = self._fail_incremental_unit(record, gap, stage, exc)
                    unit_failed = True
                    continue
                if event.is_set():
                    self._late(record, stage, "cancelled_late_result", outcome)
                    return self._finish_cancelled(record)
                try:
                    record = self._accept_stage(
                        record,
                        stage,
                        outcome,
                        expected_session_revision=expected_session_revision,
                        gap=gap,
                    )
                    unit_status = record["unit_status"][unit_id]
                except LateBuildResult as exc:
                    return self._quarantine_late(record, stage, exc.code, outcome)
                except RevisionConflict:
                    return self._quarantine_late(record, stage, "session_revision_conflict", outcome)
                except Exception as exc:  # noqa: BLE001 - quality/coverage/cost failures stay local
                    record = self._fail_incremental_unit(record, gap, stage, exc)
                    unit_failed = True
                    continue

            required = list(gap.get("stages", ()))
            if all(unit_status["stages"].get(stage, {}).get("status") == "ready" for stage in required):
                unit_status["status"] = "ready"
                completed = {"unit_id": unit_id}
                if completed not in record.setdefault("completed_units", []):
                    record["completed_units"].append(completed)
            elif unit_failed:
                unit_status["status"] = "failed"

        record["completed_stages"] = []
        record["reused_stages"] = []
        computed_pairs = {(item["unit_id"], item["stage"]) for item in record.get("computed_units", ())}
        for stage in record["stages"]:
            scoped_gaps = [gap for gap in gaps if stage in gap.get("stages", ())]
            if not scoped_gaps:
                continue
            states = [
                record["unit_status"].get(gap["unit_id"], {}).get("stages", {}).get(stage, {})
                for gap in scoped_gaps
            ]
            if all(item.get("status") == "ready" for item in states):
                record["completed_stages"].append(stage)
                record["stage_status"][stage] = "ready"
                if not any(pair_stage == stage for _pair_unit, pair_stage in computed_pairs):
                    record["reused_stages"].append(stage)
            elif any(item.get("status") == "failed" for item in states):
                record["stage_status"][stage] = "failed"
            else:
                record["stage_status"][stage] = "partial"

        if record.get("failed_units"):
            record["status"] = "partial" if record.get("completed_units") or record.get("reused_units") else "failed"
            record["reason_code"] = "incremental_partial"
            session_status = "preprocessing" if record["status"] == "partial" else "failed"
        else:
            record["status"] = "ready"
            record["reason_code"] = "build_ready"
            record["error"] = None
            session_status = "queued"
        return self._save(
            record,
            expected_revision=int(record["revision"]),
            session_status=session_status,
        )

    def plan_incremental(
        self,
        request: Any,
        *,
        source_frame_manifest: Any = None,
    ) -> Any:
        """Expose the pure scoped planner without executing media or models."""
        if self.coverage_cube is None:
            raise ValueError("coverage_cube_required")
        engine = CatalogIncremental(
            store=self.store,
            coverage_cube=self.coverage_cube,
            builder=self,
            source_frame_manifest=source_frame_manifest,
        )
        return engine.plan(request)

    def execute_incremental(
        self,
        request: Any,
        *,
        source_frame_manifest: Any = None,
        build_id: str | None = None,
        resume: bool = False,
    ) -> dict[str, Any]:
        """Facade for T098; always plans gaps before enqueueing any stage."""
        if self.coverage_cube is None:
            raise ValueError("coverage_cube_required")
        engine = CatalogIncremental(
            store=self.store,
            coverage_cube=self.coverage_cube,
            builder=self,
            source_frame_manifest=source_frame_manifest,
        )
        return engine.execute(request, build_id=build_id, resume=resume)

    build_incremental = execute_incremental

    def run(self, build_id: str) -> dict[str, Any]:
        with self._lock:
            record = self._load(build_id)
            if record["status"] == "ready":
                record["reused_stages"] = [
                    stage for stage in record["stages"] if stage in record["completed_stages"]
                ]
                return copy.deepcopy(record)
            if record["status"] == "cancelled":
                return copy.deepcopy(record)
            if record["status"] == "cancelling":
                return self._finish_cancelled(record)
            if record["status"] not in {"queued", "building", "failed", "partial"}:
                raise BuildError("build_not_runnable")
            record["status"] = "building"
            record["reason_code"] = "build_running"
            record["error"] = None
            record["reused_stages"] = []
            record["computed_units"] = []
            record["reused_units"] = []
            record["failed_units"] = []
            record = self._save(
                record,
                expected_revision=int(record["revision"]),
                session_status="preprocessing",
            )

        if is_incremental_scope(record["scope"]):
            return self._run_incremental(record)

        for stage in record["stages"]:
            if self._cancel_events.setdefault(build_id, threading.Event()).is_set():
                return self._finish_cancelled(record)
            key = self._stage_key(record, stage)
            existing = self.store.stage(stage)
            if stage in record["completed_stages"] or (
                existing is not None and existing.status is StageStatus.READY and existing.key == key
            ):
                if stage not in record["completed_stages"]:
                    record["completed_stages"].append(stage)
                record["stage_status"][stage] = "ready"
                record["reused_stages"].append(stage)
                continue
            handler = self.handlers.get(stage)
            if handler is None:
                return self._fail(record, stage, BuildError("stage_capability_unavailable"))
            expected_session_revision = None
            if self.session_store is not None:
                expected_session_revision = self.session_store.get_session(record["investigation_id"])["revision"]
            previous = record["checkpoints"].get(stage, {})
            # BUILDING is persisted before entering user/provider code.  A crash can
            # therefore never leave an earlier READY label for this new stage key.
            self.store.mark(
                stage,
                status=StageStatus.BUILDING,
                key=key,
                version=_BUILD_VERSION,
                attempts=int(previous.get("attempt", 0)) + 1,
                meta={"scope": record["scope"]},
            )
            context = StageContext(
                build_id=build_id,
                stage=stage,
                scope=copy.deepcopy(record["scope"]),
                fingerprint=copy.deepcopy(record["fingerprint"]),
                checkpoint=copy.deepcopy(previous.get("checkpoint", {})),
                attempt=int(previous.get("attempt", 0)) + 1,
                _cancelled=self._cancel_events[build_id].is_set,
            )
            try:
                raw = handler(context)
                outcome = self._outcome(raw)
            except Exception as exc:  # noqa: BLE001 - a failed provider is an explicit BUILD failure
                return self._fail(record, stage, exc)
            if self._cancel_events[build_id].is_set():
                self._late(record, stage, "cancelled_late_result", outcome)
                return self._finish_cancelled(record)
            try:
                record = self._accept_stage(
                    record,
                    stage,
                    outcome,
                    expected_session_revision=expected_session_revision,
                )
            except LateBuildResult as exc:
                return self._quarantine_late(record, stage, exc.code, outcome)
            except RevisionConflict:
                return self._quarantine_late(record, stage, "session_revision_conflict", outcome)
            except Exception as exc:  # noqa: BLE001 - quality/coverage/cost failures stay visible
                return self._fail(record, stage, exc)
        record["status"] = "ready"
        record["reason_code"] = "build_ready"
        # Usually _accept_stage already persisted ready; this also covers all-cache-hit
        # resumes where no provider was invoked.
        latest = self._load(build_id)
        if latest["status"] != "ready":
            record = self._save(
                record,
                expected_revision=int(record["revision"]),
                session_status="queued",
            )
        else:
            record = latest
            record["reused_stages"] = list(record.get("reused_stages", []))
        return copy.deepcopy(record)

    def complete_stage(
        self,
        build_id: str,
        stage: str,
        *,
        expected_revision: int,
        outcome: StageOutcome | Mapping[str, Any],
    ) -> dict[str, Any]:
        """External worker completion with CAS; useful for leased stage executors."""
        converted = self._outcome(outcome)
        with self._lock:
            record = self._load(build_id)
            if (
                int(record["revision"]) != int(expected_revision)
                or record["status"] in _TERMINAL
                or stage not in record["stages"]
                or stage in record["completed_stages"]
            ):
                self._quarantine_late(record, stage, "revision_conflict", converted)
                raise LateBuildResult("revision_conflict", stage=stage)
            if record["status"] == "queued":
                record["status"] = "building"
            try:
                return self._accept_stage(
                    record,
                    stage,
                    converted,
                    expected_session_revision=None,
                )
            except LateBuildResult as exc:
                self._quarantine_late(record, stage, exc.code, converted)
                raise
            except Exception as exc:
                self._fail(record, stage, exc)
                if isinstance(exc, BuildError):
                    raise
                raise BuildError("stage_failed") from exc


SessionBuildManager = SessionBuild
CatalogBuilder = SessionBuild

__all__ = [
    "BUILD_STAGES",
    "CONTROL_STAGE",
    "BuildError",
    "CatalogBuilder",
    "LateBuildResult",
    "SessionBuild",
    "SessionBuildManager",
    "StageContext",
    "StageOutcome",
    "StageValidationError",
    "disclose_model_free_text",
]
