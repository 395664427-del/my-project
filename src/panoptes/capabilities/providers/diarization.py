"""Optional local diarization Provider with anonymous-candidate semantics.

Diarization is deliberately independent from ASR.  Missing, failed, ambiguous or
unbound attribution never changes the transcription status and never invents a
speaker.  No cloud fallback, visual-salience heuristic or identity confirmation
is implemented here.
"""
from __future__ import annotations

import importlib
import os
import re
import time
from collections.abc import Mapping, Sequence
from typing import Any, Protocol

from pydantic import Field, model_validator

from ...evidence.audio import diarization_capability_gap
from ...media.audio import (
    ASRBackendError,
    AudioModel,
    AudioReason,
    AudioWindow,
    BackendCost,
    BackendIdentity,
    CancellationToken,
    CapabilityGap,
    SpeakerStatus,
    Transcript,
    TranscriptionOutcome,
    TranscriptionStatus,
)

_LABEL = re.compile(r"^speaker_[A-Za-z0-9_-]+$")


class DiarizationBackend(Protocol):
    def identity(self) -> BackendIdentity: ...

    def diarize(
        self,
        *,
        segments: Sequence[Mapping[str, Any]],
        window: AudioWindow,
        cancellation: CancellationToken,
    ) -> Mapping[str, Any]: ...


class SpeakerTurn(AudioModel):
    t_start: float = Field(ge=0, allow_inf_nan=False)
    t_end: float = Field(gt=0, allow_inf_nan=False)
    speaker_label: str
    candidate: bool = False
    entity_id: str | None = None
    tracklet_id: str | None = None
    evidence_refs: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _anonymous_candidate(self) -> SpeakerTurn:
        if self.t_end <= self.t_start:
            raise ASRBackendError("diarization_invalid_window")
        if not _LABEL.fullmatch(self.speaker_label):
            raise ASRBackendError("diarization_label_not_anonymous")
        if not self.candidate:
            raise ASRBackendError("diarization_candidate_required")
        if not self.entity_id or not self.tracklet_id:
            raise ASRBackendError("diarization_binding_required")
        return self


class DiarizationOutcome(AudioModel):
    """ASR facts plus a separate, non-authoritative speaker projection."""

    status: TranscriptionStatus
    reason: AudioReason
    transcript: Transcript | None = None
    speaker_status: SpeakerStatus = SpeakerStatus.UNKNOWN
    speaker_state: str = "speaker_unknown"
    capability_gap: CapabilityGap | None = None
    provider: BackendIdentity | None = None
    provider_cost: BackendCost = Field(default_factory=BackendCost.unknown)
    provider_error: str | None = None
    turns: tuple[SpeakerTurn, ...] = ()
    identity_confirmed: bool = False


def _speaker_reason() -> AudioReason:
    from ...agent.loop.asr import state_payload

    return AudioReason.model_validate(state_payload("speaker_unknown")["reason"])


def _failed_gap(code: str) -> CapabilityGap:
    return CapabilityGap(
        code=code,
        capability_id="diarization.local",
        reason=_speaker_reason(),
        alternatives=("check_diarization_provider", "keep_speaker_unknown"),
    )


def _unknown_result(
    outcome: TranscriptionOutcome,
    *,
    gap: CapabilityGap | None,
    provider: BackendIdentity | None = None,
    cost: BackendCost | None = None,
    error: str | None = None,
    turns: Sequence[SpeakerTurn] = (),
) -> DiarizationOutcome:
    return DiarizationOutcome(
        status=outcome.status,
        reason=gap.reason if gap is not None else _speaker_reason(),
        transcript=outcome.transcript,
        speaker_status=SpeakerStatus.UNKNOWN,
        speaker_state="speaker_unknown",
        capability_gap=gap,
        provider=provider,
        provider_cost=cost or BackendCost(model_calls=0, cpu_s=0.0, wall_s=0.0, audio_s=0.0),
        provider_error=error,
        turns=tuple(turns),
        identity_confirmed=False,
    )


def _window_for(outcome: TranscriptionOutcome) -> AudioWindow:
    coverage = outcome.coverage
    if coverage is not None and coverage.attempted_windows:
        start = min(item.t_start for item in coverage.attempted_windows)
        end = max(item.t_end for item in coverage.attempted_windows)
        return AudioWindow(t_start=start, t_end=end)
    if outcome.transcript is not None and outcome.transcript.segments:
        return AudioWindow(
            t_start=min(item.t_start for item in outcome.transcript.segments),
            t_end=max(item.t_end for item in outcome.transcript.segments),
        )
    raise ASRBackendError("diarization_window_required")


class DiarizationProvider:
    """A synchronous local provider facade; no transport or paid fallback."""

    def __init__(self, backend: DiarizationBackend) -> None:
        self.backend = backend

    def apply(self, outcome: TranscriptionOutcome) -> DiarizationOutcome:
        if not outcome.merge_allowed or outcome.transcript is None:
            return _unknown_result(outcome, gap=outcome.capability_gap)
        started_cpu = time.process_time()
        started_wall = time.monotonic()
        identity: BackendIdentity | None = None
        try:
            identity = self.backend.identity()
            window = _window_for(outcome)
            raw = self.backend.diarize(
                segments=[segment.model_dump(mode="json") for segment in outcome.transcript.segments],
                window=window,
                cancellation=CancellationToken(),
            )
            if not isinstance(raw, Mapping) or str(raw.get("status") or "ok") not in {"ok", "succeeded"}:
                raise ASRBackendError("diarization_failed")
            if raw.get("complete") is not True:
                raise ASRBackendError("diarization_partial")
            raw_turns = raw.get("turns") or []
            if not isinstance(raw_turns, Sequence) or isinstance(raw_turns, (str, bytes)):
                raise ASRBackendError("diarization_invalid_turns")
            turns = tuple(SpeakerTurn.model_validate(item) for item in raw_turns)
            for turn in turns:
                if turn.t_start < window.t_start or turn.t_end > window.t_end:
                    raise ASRBackendError("diarization_outside_window")
            segments = []
            for segment in outcome.transcript.segments:
                candidates = [
                    turn for turn in turns
                    if turn.t_start <= segment.t_start and turn.t_end >= segment.t_end
                ]
                if len(candidates) > 1:
                    raise ASRBackendError("diarization_ambiguous")
                if len(candidates) != 1:
                    return _unknown_result(
                        outcome,
                        gap=_failed_gap("diarization_unknown"),
                        provider=identity,
                        cost=self._cost(started_cpu, started_wall, window),
                        error="diarization_unknown",
                        turns=turns,
                    )
                candidate = candidates[0]
                segments.append(segment.model_copy(update={
                    "speaker": candidate.speaker_label,
                    "speaker_candidates": (candidate.speaker_label,),
                }))
            transcript = outcome.transcript.model_copy(update={"segments": tuple(segments)})
            return DiarizationOutcome(
                status=outcome.status,
                reason=AudioReason(
                    code="diarization_candidate",
                    zh="真实说话人分离 Provider 仅给出匿名候选；身份未确认，仍需音视证据复核。",
                    en="The real diarization provider produced anonymous candidates only; identity is unconfirmed and audio/visual review is still required.",
                ),
                transcript=transcript,
                speaker_status=SpeakerStatus.CANDIDATE,
                speaker_state="speaker_candidate",
                capability_gap=None,
                provider=identity,
                provider_cost=self._cost(started_cpu, started_wall, window),
                turns=turns,
                identity_confirmed=False,
            )
        except ASRBackendError as exc:
            return _unknown_result(
                outcome,
                gap=_failed_gap(str(exc)),
                provider=identity,
                cost=self._cost(started_cpu, started_wall, _window_for(outcome)),
                error=str(exc),
                turns=locals().get("turns", ()),
            )
        except Exception:
            return _unknown_result(
                outcome,
                gap=_failed_gap("diarization_failed"),
                provider=identity,
                cost=self._cost(started_cpu, started_wall, _window_for(outcome)),
                error="diarization_failed",
            )

    @staticmethod
    def _cost(started_cpu: float, started_wall: float, window: AudioWindow) -> BackendCost:
        return BackendCost.local(
            cpu_s=max(0.0, time.process_time() - started_cpu),
            wall_s=max(0.0, time.monotonic() - started_wall),
            audio_s=window.duration_s,
        )


def apply_diarization(
    outcome: TranscriptionOutcome,
    *,
    provider: DiarizationProvider | None,
) -> DiarizationOutcome:
    """Apply an optional provider without changing the underlying ASR outcome."""
    if provider is None:
        return _unknown_result(outcome, gap=diarization_capability_gap())
    if not isinstance(provider, DiarizationProvider):
        raise TypeError("provider must be a DiarizationProvider or None")
    return provider.apply(outcome)


def _import_backend(spec: str) -> Any:
    module_name, separator, attribute = spec.partition(":")
    if not separator:
        raise ASRBackendError("diarization_backend_spec_invalid")
    return getattr(importlib.import_module(module_name), attribute or "backend")


def load_diarization_provider() -> tuple[DiarizationProvider | None, CapabilityGap | None]:
    """Resolve an explicitly configured provider; absence is a structured gap."""
    spec = os.environ.get("PANOPTES_DIARIZATION_BACKEND", "").strip()
    if not spec:
        return None, diarization_capability_gap()
    try:
        target = _import_backend(spec)
        if isinstance(target, DiarizationProvider):
            return target, None
        if hasattr(target, "identity") and callable(getattr(target, "diarize", None)):
            provider = DiarizationProvider(target)
            provider.backend.identity()
            return provider, None
        raise ASRBackendError("diarization_backend_invalid")
    except Exception:
        return None, _failed_gap("diarization_provider_missing")


def diarization_capability_status() -> dict[str, Any]:
    """Read-only doctor projection; configuration never claims a real-media pass."""
    provider, gap = load_diarization_provider()
    if provider is None:
        missing = gap or diarization_capability_gap()
        return {
            "available": False,
            "status": "info",
            "speaker": "unknown",
            "speaker_state": "speaker_unknown",
            "capability_gap": missing.model_dump(mode="json"),
            "real_material_gate": "blocked",
            "permission": "read",
            "paid_fallback": False,
        }
    try:
        identity = provider.backend.identity()
    except Exception:
        return {
            "available": False,
            "status": "info",
            "speaker": "unknown",
            "speaker_state": "speaker_unknown",
            "capability_gap": _failed_gap("diarization_provider_missing").model_dump(mode="json"),
            "real_material_gate": "blocked",
            "permission": "read",
            "paid_fallback": False,
        }
    return {
        "available": True,
        "status": "degraded",
        "speaker": "unknown",
        "speaker_state": "speaker_unknown",
        "provider": identity.model_dump(mode="json"),
        "provider_fingerprint": identity.fingerprint,
        "real_material_gate": "not_run",
        "permission": "read",
        "paid_fallback": False,
    }


__all__ = [
    "DiarizationBackend",
    "DiarizationOutcome",
    "DiarizationProvider",
    "SpeakerTurn",
    "apply_diarization",
    "diarization_capability_gap",
    "diarization_capability_status",
    "load_diarization_provider",
]
