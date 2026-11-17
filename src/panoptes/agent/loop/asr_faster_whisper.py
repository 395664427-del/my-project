"""Local-only faster-whisper production adapter.

``media.audio.FasterWhisperBackend`` owns decoding, transcription and timestamp
validation.  This module only resolves configuration and adapts its typed result
for the legacy callable catalog API.  Model names are never passed to a hub:
only an existing local weight directory is accepted.
"""
from __future__ import annotations

import importlib.util
import os
import time
from pathlib import Path
from typing import Any

from ...media.audio import (
    ASRBackend,
    ASRBackendError,
    ASRCancelled,
    ASRTimeout,
    AudioReason,
    AudioWindow,
    BackendCost,
    CancellationToken,
    CapabilityGap,
    FasterWhisperBackend,
    TranscriptionStatus,
    normalize_transcript,
    outcome_for_status,
    probe_audio,
)

DEFAULT_MODEL = "small"
DEFAULT_MODEL_PATH = Path("var/models/faster-whisper-small")


def _gap(code: str = "asr_backend_missing") -> CapabilityGap:
    from .asr import state_payload

    reason = state_payload("backend_missing")["reason"] | {"code": code}
    return CapabilityGap(
        code="asr_backend_missing",
        capability_id="asr.local",
        reason=AudioReason.model_validate(reason),
        alternatives=("set_PANOPTES_ASR_MODEL_PATH", "install_faster_whisper", "keep_audio_untranscribed"),
    )


def _failure_payload(
    status: str,
    *,
    reason_code: str,
    backend: ASRBackend | None = None,
    gap: CapabilityGap | None = None,
    cost: BackendCost | None = None,
) -> dict[str, Any]:
    from .asr import state_payload

    state = "backend_missing" if status == "unavailable" else (
        "no_audio_track" if status == "no_audio_track" else "transcription_failed"
    )
    reason = state_payload(state)["reason"] | {"code": reason_code}
    identity = None
    if backend is not None:
        try:
            identity = backend.identity().model_dump(mode="json")
        except Exception:
            identity = None
    return {
        "status": status,
        "reason_code": reason_code,
        "reason": reason,
        "segments": [],
        "complete": False,
        "backend": identity,
        "speaker": "unknown",
        "speaker_status": "unknown",
        "cost": (cost or BackendCost.unknown()).usage(),
        "capability_gap": gap.model_dump(mode="json") if gap is not None else None,
    }


def backend_from_env() -> tuple[ASRBackend | None, CapabilityGap | None]:
    """Resolve existing local weights and package metadata without transcribing."""
    spec = os.environ.get("PANOPTES_ASR_BACKEND", "faster_whisper").strip() or "faster_whisper"
    if spec not in {"faster_whisper", "faster-whisper"}:
        return None, _gap("asr_backend_spec_invalid")
    raw_path = os.environ.get("PANOPTES_ASR_MODEL_PATH", "").strip()
    if not raw_path:
        # PANOPTES_ASR_MODEL is accepted only as a path, never as a downloadable
        # hub model id.  The default is likewise a local path and may be absent.
        raw_model = os.environ.get("PANOPTES_ASR_MODEL", "").strip()
        raw_path = raw_model if raw_model and any(mark in raw_model for mark in ("/", "\\", ".")) else str(DEFAULT_MODEL_PATH)
    model_path = Path(raw_path).expanduser()
    if not model_path.is_dir():
        return None, _gap("asr_model_weights_missing")
    if importlib.util.find_spec("faster_whisper") is None:
        return None, _gap("asr_dependency_missing")
    backend = FasterWhisperBackend(
        model_path,
        device=os.environ.get("PANOPTES_ASR_DEVICE", "cpu").strip() or "cpu",
        compute_type=os.environ.get("PANOPTES_ASR_COMPUTE_TYPE", "int8").strip() or "int8",
    )
    try:
        identity = backend.identity()
    except Exception:
        return None, _gap("asr_model_weights_missing")
    if identity.backend_version == "not_installed":
        return None, _gap("asr_dependency_missing")
    return backend, None


def transcribe_backend(
    backend: ASRBackend,
    *,
    path: str | Path,
    window: AudioWindow,
    lang: str = "zh",
    cancellation: CancellationToken | None = None,
) -> dict[str, Any]:
    """Invoke an injected local backend and preserve its validated typed facts."""
    started_cpu = time.process_time()
    started_wall = time.monotonic()
    token = cancellation or CancellationToken()
    identity = None
    try:
        identity = backend.identity()
        raw = backend.transcribe(
            path=Path(path),
            window=window,
            language=lang or None,
            cancellation=token,
        )
        outcome = normalize_transcript(
            raw,
            identity=identity,
            requested=window,
            attempted=[window],
            cost=BackendCost.unknown(),
        )
    except (ASRTimeout, ASRCancelled) as exc:
        return _failure_payload(
            "failed",
            reason_code=str(exc),
            backend=backend,
            cost=BackendCost.local(
                cpu_s=max(0.0, time.process_time() - started_cpu),
                wall_s=max(0.0, time.monotonic() - started_wall),
                audio_s=window.duration_s,
            ),
        )
    except ASRBackendError as exc:
        code = str(exc)
        missing = any(marker in code for marker in (
            "dependency_missing", "weights_missing", "model_load_", "backend_spec",
            "backend_not_callable", "weights_outside_root",
        ))
        return _failure_payload(
            "unavailable" if missing else "failed",
            reason_code=code or TranscriptionStatus.FAILED.value,
            backend=backend,
            gap=_gap(code) if missing else None,
            cost=BackendCost.local(
                cpu_s=max(0.0, time.process_time() - started_cpu),
                wall_s=max(0.0, time.monotonic() - started_wall),
                audio_s=window.duration_s,
            ),
        )
    except Exception as exc:
        return _failure_payload(
            "failed",
            reason_code=f"asr_transcribe_{type(exc).__name__}",
            backend=backend,
            cost=BackendCost.local(
                cpu_s=max(0.0, time.process_time() - started_cpu),
                wall_s=max(0.0, time.monotonic() - started_wall),
                audio_s=window.duration_s,
            ),
        )

    cost = BackendCost.local(
        cpu_s=max(0.0, time.process_time() - started_cpu),
        wall_s=max(0.0, time.monotonic() - started_wall),
        audio_s=window.duration_s,
    )
    outcome = outcome.model_copy(update={"cost": cost})
    if outcome.status != TranscriptionStatus.SUCCEEDED:
        status = "no_speech" if outcome.status == TranscriptionStatus.NO_SPEECH else (
            "unavailable" if outcome.status == TranscriptionStatus.BACKEND_MISSING else "failed"
        )
        return _failure_payload(
            status,
            reason_code=outcome.reason.code,
            backend=backend,
            gap=outcome.capability_gap,
            cost=cost,
        )
    assert outcome.transcript is not None
    return {
        "status": "ok",
        "reason_code": outcome.reason.code,
        "reason": outcome.reason.model_dump(mode="json"),
        "complete": outcome.transcript.complete,
        "segments": [segment.model_dump(mode="json") for segment in outcome.transcript.segments],
        "language": outcome.transcript.language,
        "method": identity.backend_id,
        "model": identity.model_id,
        "backend": identity.model_dump(mode="json"),
        "backend_fingerprint": identity.fingerprint,
        "speaker": "unknown",
        "speaker_status": "unknown",
        "coverage": outcome.coverage.model_dump(mode="json") if outcome.coverage else None,
        "cost": cost.usage(),
        "capability_gap": None,
    }


def transcribe(
    *,
    path: Any,
    lang: str = "zh",
    window: AudioWindow | None = None,
    cancellation: CancellationToken | None = None,
) -> dict[str, Any]:
    """Legacy callable entry point using only the configured local backend."""
    backend, gap = backend_from_env()
    if backend is None:
        return _failure_payload(
            "unavailable",
            reason_code="asr_backend_missing",
            gap=gap,
        )
    if window is None:
        try:
            media = probe_audio(path)
        except Exception:
            return _failure_payload("failed", reason_code="audio_probe_failed", backend=backend)
        if not media.has_audio:
            outcome = outcome_for_status(TranscriptionStatus.NO_AUDIO_TRACK)
            return {
                **_failure_payload("no_audio_track", reason_code="no_audio_track", backend=backend),
                "reason": outcome.reason.model_dump(mode="json"),
            }
        if media.duration_s is None:
            return _failure_payload("failed", reason_code="asr_duration_required", backend=backend)
        window = AudioWindow(t_start=0.0, t_end=media.duration_s)
    return transcribe_backend(
        backend,
        path=path,
        window=window,
        lang=lang,
        cancellation=cancellation,
    )


__all__ = [
    "DEFAULT_MODEL",
    "DEFAULT_MODEL_PATH",
    "backend_from_env",
    "transcribe",
    "transcribe_backend",
]
