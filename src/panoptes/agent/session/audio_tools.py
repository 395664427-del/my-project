"""Bounded, read-only audio tools for the 043 Session catalogue.

This is not another planner or execution loop.  ``AudioToolService`` only invokes
an injected local ASR capability and returns typed facts.  The daemon worker is
an isolation detail for a synchronous provider: timeout never blocks caller
completion, and a later result is audit-only instead of overwriting a terminal
state or a newer WorkingSet revision.
"""
from __future__ import annotations

import copy
import threading
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from pydantic import Field

from ...evidence.audio import TranscriptEvidence, diarization_capability_gap, transcript_evidence
from ...evidence.graph import Observation
from ...media.audio import (
    ASRBackend,
    ASRBackendError,
    ASRCancelled,
    ASRTimeout,
    AudioMediaInfo,
    AudioModel,
    AudioWindow,
    BackendCost,
    CancellationToken,
    CapabilityGap,
    TranscriptionOutcome,
    TranscriptionStatus,
    load_asr_backend,
    normalize_transcript,
    outcome_for_status,
    probe_audio,
)
from .invocation import ExecutionOutcome, ToolDescriptor, ToolExecutionError


class TranscriptionRequest(AudioModel):
    invocation_id: str = Field(pattern=r"^call_[A-Za-z0-9_-]+$")
    working_set_revision: int = Field(ge=1)
    path: Path
    window: AudioWindow
    language: str | None = "zh"
    timeout_s: float = Field(default=30.0, gt=0, allow_inf_nan=False)

    def model_post_init(self, _context: Any) -> None:
        if not self.invocation_id.startswith("call_") or len(self.invocation_id) <= 5:
            raise ValueError("invocation_id must use the call_ prefix")
        if isinstance(self.working_set_revision, bool) or self.working_set_revision < 1:
            raise ValueError("working_set_revision must be positive")
        if isinstance(self.timeout_s, bool) or self.timeout_s <= 0:
            raise ValueError("timeout_s must be positive")


class AudioExecutionResult(AudioModel):
    status: TranscriptionStatus
    outcome: TranscriptionOutcome
    audit_only: bool = False
    late_reason: str | None = None

    @property
    def merge_allowed(self) -> bool:
        return not self.audit_only and self.status == TranscriptionStatus.SUCCEEDED and self.outcome.merge_allowed

    def evidence(self, **context: Any) -> TranscriptEvidence:
        if not self.merge_allowed:
            gaps = (self.outcome.capability_gap,) if self.outcome.capability_gap is not None else ()
            return TranscriptEvidence(status=self.status, complete=False, capability_gaps=gaps)
        return transcript_evidence(self.outcome, **context)

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status.value,
            "reason": self.outcome.reason.model_dump(mode="json"),
            "audit_only": self.audit_only,
            "late_reason": self.late_reason,
            "merge_allowed": self.merge_allowed,
            "speaker_status": self.outcome.speaker_status.value,
            "coverage": self.outcome.coverage.model_dump(mode="json") if self.outcome.coverage else None,
            "backend": self.outcome.backend.model_dump(mode="json") if self.outcome.backend else None,
            "cost": self.outcome.cost.usage(),
            "capability_gap": self.outcome.capability_gap.model_dump(mode="json") if self.outcome.capability_gap else None,
            "transcript": self.outcome.transcript.model_dump(mode="json") if self.outcome.transcript else None,
        }


def _missing_backend(gap: CapabilityGap | None, cost: BackendCost) -> TranscriptionOutcome:
    outcome = outcome_for_status(TranscriptionStatus.BACKEND_MISSING, cost=cost)
    return outcome.model_copy(update={
        "capability_gap": gap or CapabilityGap(
            code="asr_backend_missing",
            capability_id="asr.local",
            reason=outcome.reason,
            alternatives=("configure_local_backend", "supply_real_audio_for_gate"),
        ),
    })


class AudioExecution:
    """One invocation's state, cancellation token and quarantined late result."""

    def __init__(self, service: AudioToolService, request: TranscriptionRequest) -> None:
        self.service = service
        self.request = request
        self.cancellation = CancellationToken()
        self._lock = threading.Lock()
        self._raw_ready = threading.Event()
        self._raw: TranscriptionOutcome | None = None
        self._terminal: AudioExecutionResult | None = None
        self._late: AudioExecutionResult | None = None
        self._revision = request.working_set_revision
        self._started_wall = time.monotonic()
        self._thread = threading.Thread(
            target=self._run,
            name=f"panoptes-asr-{request.invocation_id}",
            daemon=True,
        )
        self._thread.start()

    @staticmethod
    def _cost(started_cpu: float, started_wall: float, *, called: bool, audio_s: float) -> BackendCost:
        return BackendCost.local(
            cpu_s=max(0.0, time.process_time() - started_cpu),
            wall_s=max(0.0, time.monotonic() - started_wall),
            audio_s=audio_s if called else 0.0,
        ).model_copy(update={"model_calls": 1 if called else 0})

    def _run(self) -> None:
        started_cpu = time.process_time()
        started_wall = self._started_wall
        called = False
        backend = None
        try:
            media = self.service.prober(self.request.path)
            if not media.has_audio:
                outcome = outcome_for_status(TranscriptionStatus.NO_AUDIO_TRACK)
            else:
                backend = self.service.backend
                gap = None
                if backend is None:
                    backend, gap = self.service.backend_loader()
                if backend is None:
                    outcome = _missing_backend(gap, BackendCost.unknown())
                else:
                    identity = backend.identity()
                    called = True
                    raw = backend.transcribe(
                        path=self.request.path,
                        window=self.request.window,
                        language=self.request.language,
                        cancellation=self.cancellation,
                    )
                    outcome = normalize_transcript(
                        raw,
                        identity=identity,
                        requested=self.request.window,
                        attempted=[self.request.window],
                        cost=BackendCost.unknown(),
                    )
        except ASRTimeout:
            outcome = outcome_for_status(TranscriptionStatus.TIMED_OUT)
        except ASRCancelled:
            outcome = outcome_for_status(TranscriptionStatus.CANCELLED)
        except ASRBackendError as exc:
            code = str(exc)
            if any(marker in code for marker in (
                "dependency_missing", "weights_missing", "backend_spec", "backend_not_callable",
                "model_load_", "backend_version", "weights_outside_root",
            )):
                outcome = _missing_backend(None, BackendCost.unknown())
            else:
                outcome = outcome_for_status(TranscriptionStatus.FAILED)
        except TimeoutError:
            outcome = outcome_for_status(TranscriptionStatus.TIMED_OUT)
        except Exception:
            outcome = outcome_for_status(TranscriptionStatus.FAILED)
        cost = self._cost(started_cpu, started_wall, called=called, audio_s=self.request.window.duration_s)
        outcome = outcome.model_copy(update={"cost": cost})
        with self._lock:
            self._raw = outcome
            self._raw_ready.set()

    def _terminal_result(
        self,
        outcome: TranscriptionOutcome,
        *,
        audit_only: bool = False,
        late_reason: str | None = None,
    ) -> AudioExecutionResult:
        status = TranscriptionStatus.LATE_REJECTED if late_reason else outcome.status
        return AudioExecutionResult(
            status=status,
            outcome=outcome,
            audit_only=audit_only,
            late_reason=late_reason,
        )

    def _accept_raw(self) -> AudioExecutionResult:
        with self._lock:
            if self._terminal is not None:
                return self._terminal
            assert self._raw is not None
            if self._revision != self.request.working_set_revision:
                self._terminal = self._terminal_result(
                    self._raw, audit_only=True, late_reason="rejected_revision",
                )
            elif self.cancellation.cancelled:
                self._terminal = self._terminal_result(
                    outcome_for_status(TranscriptionStatus.CANCELLED, cost=self._raw.cost),
                )
            else:
                self._terminal = self._terminal_result(self._raw)
            return self._terminal

    def wait(self, *, timeout_s: float | None = None) -> AudioExecutionResult:
        timeout = self.request.timeout_s if timeout_s is None else timeout_s
        if isinstance(timeout, bool) or timeout < 0:
            raise ValueError("timeout must be non-negative")
        deadline = time.monotonic() + timeout
        while True:
            with self._lock:
                if self._terminal is not None:
                    return self._terminal
            if self._raw_ready.is_set():
                return self._accept_raw()
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                with self._lock:
                    if self._terminal is None:
                        if self._raw is not None:
                            return self._accept_raw()
                        self.cancellation.cancel()
                        self._terminal = self._terminal_result(
                            outcome_for_status(TranscriptionStatus.TIMED_OUT),
                        )
                    return self._terminal
            self._raw_ready.wait(min(0.01, remaining))

    def cancel(self) -> AudioExecutionResult:
        with self._lock:
            if self._terminal is not None:
                return self._terminal
            self.cancellation.cancel()
            outcome = outcome_for_status(
                TranscriptionStatus.CANCELLED,
                cost=BackendCost(
                    wall_s=max(0.0, time.monotonic() - self._started_wall),
                ),
            )
            self._terminal = self._terminal_result(outcome)
            return self._terminal

    def advance_revision(self, revision: int) -> None:
        if isinstance(revision, bool) or revision <= self.request.working_set_revision:
            raise ValueError("new revision must exceed the invocation revision")
        with self._lock:
            self._revision = max(self._revision, revision)

    def _late_reason(self) -> str | None:
        if self._revision != self.request.working_set_revision:
            return "rejected_revision"
        if self._terminal is not None:
            if self._terminal.status == TranscriptionStatus.CANCELLED:
                return "rejected_cancelled"
            if self._terminal.status == TranscriptionStatus.TIMED_OUT:
                # Timeout also signals cooperative cancellation.  Preserve the
                # original terminal cause instead of mislabelling it as a user cancel.
                return "rejected_timeout"
        if self.cancellation.cancelled:
            return "rejected_cancelled"
        return None

    def poll_late(self, *, timeout_s: float = 0.0) -> AudioExecutionResult | None:
        with self._lock:
            if self._late is not None:
                return self._late
            terminal = self._terminal
        if terminal is not None and terminal.status not in {
            TranscriptionStatus.TIMED_OUT, TranscriptionStatus.CANCELLED,
        }:
            # Acceptance is immutable.  A later revision fences new work; it does
            # not retroactively turn an already accepted result into a late one.
            return None
        if not self._raw_ready.is_set() and timeout_s > 0:
            self._raw_ready.wait(timeout_s)
        with self._lock:
            if self._raw is None:
                return None
            if (
                terminal is not None
                and self._raw.status == terminal.status
                and self._raw.status in {TranscriptionStatus.TIMED_OUT, TranscriptionStatus.CANCELLED}
                and self._revision == self.request.working_set_revision
            ):
                # The provider acknowledged the same terminal outcome; there is
                # no separate late payload to reject.
                return None
            reason = self._late_reason()
            if reason is None:
                return None
            self._late = self._terminal_result(self._raw, audit_only=True, late_reason=reason)
            return self._late


class AudioToolService:
    """Read-only provider facade; no global registry, network or paid fallback."""

    def __init__(
        self,
        *,
        backend: ASRBackend | None = None,
        prober: Callable[[Path], AudioMediaInfo] = probe_audio,
        backend_loader: Callable[[], tuple[ASRBackend | None, CapabilityGap | None]] = load_asr_backend,
    ) -> None:
        self.backend = backend
        self.prober = prober
        self.backend_loader = backend_loader
        self._operations: dict[str, AudioExecution] = {}
        self._requests: dict[str, str] = {}
        self._lock = threading.Lock()

    def start(self, request: TranscriptionRequest | Mapping[str, Any]) -> AudioExecution:
        normalized = request if isinstance(request, TranscriptionRequest) else TranscriptionRequest.model_validate(request)
        fingerprint = normalized.model_dump_json()
        with self._lock:
            existing = self._operations.get(normalized.invocation_id)
            if existing is not None:
                if self._requests[normalized.invocation_id] != fingerprint:
                    raise ValueError("idempotency_conflict")
                return existing
            execution = AudioExecution(self, normalized)
            self._operations[normalized.invocation_id] = execution
            self._requests[normalized.invocation_id] = fingerprint
            return execution

    def transcribe(self, request: TranscriptionRequest | Mapping[str, Any]) -> AudioExecutionResult:
        return self.start(request).wait()


def audio_capability_status(service: AudioToolService | None = None) -> dict[str, Any]:
    """Read-only doctor projection; it never probes media or runs transcription."""
    selected = service or AudioToolService()
    backend = selected.backend
    gap = None
    if backend is None:
        backend, gap = selected.backend_loader()
    if backend is not None:
        try:
            identity = backend.identity()
        except Exception:
            backend = None
        else:
            return {
                "id": "asr",
                "status": "degraded",
                "available": True,
                "summary_zh": "本地 ASR 后端与权重指纹可读取；真实转写和词级时间仍须真实素材 Gate 验证。",
                "summary_en": "The local ASR backend and weight fingerprint are readable; real transcription and word timing still require the real-media gate.",
                "backend": identity.model_dump(mode="json"),
                "backend_fingerprint": identity.fingerprint,
                "real_material_gate": "not_run",
                "diarization": diarization_capability_gap().model_dump(mode="json") | {"speaker": "unknown"},
            }
    missing = _missing_backend(gap, BackendCost.unknown())
    return {
        "id": "asr",
        "status": "info",
        "available": False,
        "summary_zh": "缺少真实本地 ASR 后端或权重；语音未转写，不等于无对白。",
        "summary_en": "A real local ASR backend or weights are missing; speech is not transcribed, which is not evidence of no dialogue.",
        "backend": None,
        "capability_gap": missing.capability_gap.model_dump(mode="json") if missing.capability_gap else None,
        "real_material_gate": "blocked",
        "diarization": diarization_capability_gap().model_dump(mode="json") | {"speaker": "unknown"},
    }


def _041_hash(value: str) -> str:
    return value if value.startswith("sha256:") else f"sha256:{value}"


def _observation_for_invocation(observation: Observation) -> dict[str, Any]:
    content_hash = _041_hash(observation.content_hash)
    return {
        "evidence": {
            "kind": "observation",
            "id": observation.observation_id,
            "content_hash": content_hash,
        },
        "observation_type": observation.observation_type,
        "source_id": observation.source_id,
        "content_hash": content_hash,
        "validity": observation.validity.state,
        "semantic_status": observation.semantic_status,
        "typed_payload": observation.payload.model_dump(mode="json"),
        "artifact_refs": [
            {"kind": "artifact", "id": item.artifact_id}
            for item in observation.raw_artifact_refs
        ],
    }


def _coverage_for_invocation(evidence: TranscriptEvidence) -> tuple[dict[str, Any], ...]:
    keys = {
        "coverage_id", "question_id", "partition", "window", "timestamps", "max_gap_s",
        "roi", "modality", "method", "semantic_status", "measurement_validity",
        "record_status", "supersedes", "derivation",
    }
    result = []
    for coverage in evidence.coverage_observations:
        item = coverage.model_dump(mode="json")
        item["evidence_refs"] = [
            {"kind": "observation", "id": observation_id}
            for observation_id in coverage.observation_ids
        ]
        item["method"]["parameters_hash"] = _041_hash(item["method"]["parameters_hash"])
        item["timestamps"] = [
            {
                "t": point["t"],
                "frame_no": point.get("frame_no"),
                "observation_id": point["observation_id"],
            }
            for point in item["timestamps"]
        ]
        result.append({key: copy.deepcopy(value) for key, value in item.items() if key in keys | {"evidence_refs"}})
    return tuple(result)


def as_execution_outcome(result: AudioExecutionResult, *, evidence_context: Mapping[str, Any]) -> ExecutionOutcome:
    """Project this tool into the existing 041 wrapper, without a second ledger."""
    evidence = result.evidence(**dict(evidence_context))
    observations = tuple(_observation_for_invocation(item) for item in evidence.observations)
    coverage = _coverage_for_invocation(evidence) if result.merge_allowed else ()
    backend = result.outcome.backend
    entry = {
        "entry_id": f"cost_{result.outcome.reason.code}_{uuid_safe(result)}",
        "kind": "local_compute",
        "capability_id": backend.backend_id if backend else "asr.local",
        "model_profile_id": backend.model_id if backend else None,
        "prompt_version": None,
        "usage": result.outcome.cost.budget_usage(),
    }
    return ExecutionOutcome(
        observations=observations if result.merge_allowed else (),
        coverage_delta=coverage,
        cost_entries=(entry,),
        money={"amount": result.outcome.cost.money_amount, "currency": result.outcome.cost.money_currency},
        result=result.to_dict(),
    )


def uuid_safe(result: AudioExecutionResult) -> str:
    # Stable per outcome without exposing media text or paths in the entry id.
    from ...media.audio import stable_hash

    return stable_hash({
        "status": result.status.value,
        "late_reason": result.late_reason,
        "cost": result.outcome.cost.usage(),
        "backend": result.outcome.backend.fingerprint if result.outcome.backend else None,
    })[:24]


def audio_tool_descriptor(
    service: AudioToolService,
    *,
    evidence_context: Mapping[str, Any],
) -> ToolDescriptor:
    """Create the read-only ``media.audio.transcribe`` Session tool descriptor."""
    def handler(arguments: dict[str, Any]) -> ExecutionOutcome:
        request = TranscriptionRequest.model_validate(arguments)
        result = service.transcribe(request)
        context = dict(evidence_context)
        context["tool_invocation_id"] = request.invocation_id
        outcome = as_execution_outcome(result, evidence_context=context)
        if result.status in {
            TranscriptionStatus.BACKEND_MISSING,
            TranscriptionStatus.FAILED,
            TranscriptionStatus.PARTIAL,
            TranscriptionStatus.TIMED_OUT,
            TranscriptionStatus.CANCELLED,
            TranscriptionStatus.LATE_REJECTED,
        }:
            raise ToolExecutionError(result.outcome.reason.code, outcome=outcome)
        return outcome

    return ToolDescriptor(
        capability_id="media.audio.transcribe",
        capability_version="panoptes.audio@1",
        provider_id="panoptes.local_asr",
        provider_version="1",
        input_schema=TranscriptionRequest.model_json_schema(),
        handler=handler,
        permission="read",
    )


def search_speech(
    evidence: TranscriptEvidence,
    *,
    query: str,
    window: AudioWindow | None = None,
    max_hits: int = 5,
) -> dict[str, Any]:
    """Deterministic substring search over accepted transcript observations only."""
    needle = query.strip().casefold()
    if not needle:
        raise ValueError("query_required")
    if isinstance(max_hits, bool) or not 1 <= max_hits <= 100:
        raise ValueError("max_hits must be between 1 and 100")
    hits: list[dict[str, Any]] = []
    for observation in evidence.observations:
        segment = observation.payload.fields.get("segment") or {}
        text = str(segment.get("text") or observation.payload.fields.get("text") or "")
        if needle not in text.casefold():
            continue
        start = observation.window.t_start
        end = observation.window.t_end
        if window is not None and (end <= window.t_start or start >= window.t_end):
            continue
        hits.append({
            "observation_id": observation.observation_id,
            "t_start": start,
            "t_end": end,
            "text": text,
            "match_method": "casefold_substring@1",
            "score": None,
            "speaker": "unknown",
            "words": observation.payload.fields.get("words") or [],
        })
        if len(hits) >= max_hits:
            break
    return {
        "status": evidence.status.value,
        "complete": evidence.complete,
        "hits": hits,
        "hit_count": len(hits),
        "coverage_scope": "accepted_transcribed_speech_only",
        "negative_allowed": False,
        "note": {
            "zh": "检索只覆盖已接受转写；空命中不等于没有相关语音，部分转写不能升级为完整覆盖。",
            "en": "Search covers accepted transcript evidence only; no hit is not evidence of no relevant speech, and partial transcription is not complete coverage.",
        },
    }


__all__ = [
    "AudioExecution",
    "AudioExecutionResult",
    "AudioToolService",
    "TranscriptionRequest",
    "as_execution_outcome",
    "audio_capability_status",
    "audio_tool_descriptor",
    "search_speech",
]
