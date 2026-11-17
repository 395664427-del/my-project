"""ASR backend selection and the five user-visible audio states.

The production provider contract lives in :mod:`panoptes.media.audio`; this module
keeps the older callable adapter used by the 033 catalog and adds one canonical
state projection.  No function here downloads weights or calls a paid service.
"""
from __future__ import annotations

import importlib
import os
from typing import Any, Callable

from ...i18n.strings import STRINGS
from ...media.audio import SpeakerStatus, TranscriptionOutcome, TranscriptionStatus

AsrBackend = Callable[..., dict[str, Any]]
_BACKEND: AsrBackend | None = None

FIVE_STATES: tuple[str, ...] = (
    "no_audio_track",
    "no_speech",
    "backend_missing",
    "transcription_failed",
    "speaker_unknown",
)
_STATE_REASON_CODES = {
    "no_audio_track": "no_audio_track",
    "no_speech": "no_speech",
    "backend_missing": "asr_backend_missing",
    "transcription_failed": "asr_failed",
    "speaker_unknown": "diarization_missing",
    "speaker_candidate": "diarization_candidate",
}


def register_backend(fn: AsrBackend | None) -> None:
    """Register/clear the legacy in-process callable used by 033 tests/hosts."""
    global _BACKEND
    _BACKEND = fn


def _load_from_env() -> tuple[AsrBackend | None, str]:
    raw = os.environ.get("PANOPTES_ASR_BACKEND", "").strip()
    if not raw:
        return None, "未配置 PANOPTES_ASR_BACKEND"
    if raw in {"faster_whisper", "faster-whisper"}:
        from . import asr_faster_whisper

        _backend, gap = asr_faster_whisper.backend_from_env()
        if _backend is None:
            return None, gap.reason.zh if gap is not None else "ASR 后端或权重缺失"
        return asr_faster_whisper.transcribe, ""
    module_name, _, attr = raw.partition(":")
    attr = attr or "transcribe"
    try:
        module = importlib.import_module(module_name)
        fn = getattr(module, attr)
    except (ImportError, AttributeError) as exc:
        return None, f"ASR 后端加载失败：{type(exc).__name__}"
    if not callable(fn):
        return None, "ASR 后端不是可调用对象"
    return fn, ""


def load_backend() -> tuple[AsrBackend | None, str]:
    """Return the legacy ``fn(path=..., lang=...)`` adapter, if configured."""
    if _BACKEND is not None:
        return _BACKEND, ""
    return _load_from_env()


def state_payload(state: str | TranscriptionStatus | SpeakerStatus) -> dict[str, Any]:
    """Project one state with stable reason code and required zh/en text.

    ``succeeded`` is not a sixth audio condition: after a successful transcript,
    the remaining speaker-attribution fact is ``speaker_unknown`` unless a real
    diarization provider has produced an anonymous candidate.
    """
    raw = getattr(state, "value", state)
    aliases = {
        "unavailable": "backend_missing",
        "failed": "transcription_failed",
        "asr_failed": "transcription_failed",
        "unknown": "speaker_unknown",
        "candidate": "speaker_candidate",
        "succeeded": "speaker_unknown",
        "ok": "speaker_unknown",
    }
    canonical = aliases.get(str(raw), str(raw))
    if canonical not in {*FIVE_STATES, "speaker_candidate"}:
        raise ValueError(f"unknown audio state: {raw}")
    zh, en = STRINGS[f"audio.state.{canonical}"]
    return {
        "status": canonical,
        "reason": {
            "code": _STATE_REASON_CODES[canonical],
            "zh": zh,
            "en": en,
        },
        **({"speaker": "unknown"} if canonical == "speaker_unknown" else {}),
    }


def five_state_catalog() -> list[dict[str, Any]]:
    """Return all five states for doctor/UI projections, always bilingual."""
    return [state_payload(state) for state in FIVE_STATES]


def state_for_outcome(outcome: TranscriptionOutcome) -> str:
    """Map a typed ASR outcome without conflating content and execution facts."""
    mapping = {
        TranscriptionStatus.NO_AUDIO_TRACK: "no_audio_track",
        TranscriptionStatus.NO_SPEECH: "no_speech",
        TranscriptionStatus.BACKEND_MISSING: "backend_missing",
        TranscriptionStatus.FAILED: "transcription_failed",
        TranscriptionStatus.TIMED_OUT: "transcription_failed",
        TranscriptionStatus.CANCELLED: "transcription_failed",
        TranscriptionStatus.LATE_REJECTED: "transcription_failed",
        TranscriptionStatus.PARTIAL: "transcription_failed",
    }
    if outcome.status in mapping:
        return mapping[outcome.status]
    return "speaker_candidate" if outcome.speaker_status == SpeakerStatus.CANDIDATE else "speaker_unknown"


__all__ = [
    "AsrBackend",
    "FIVE_STATES",
    "five_state_catalog",
    "load_backend",
    "register_backend",
    "state_for_outcome",
    "state_payload",
]
