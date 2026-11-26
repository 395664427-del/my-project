"""Offline audio/ASR domain contracts for 043 T128/T131/T132.

The module deliberately contains no paid-service client.  A backend is an
injected, synchronous local capability.  ``FasterWhisperBackend`` accepts only
an existing local model directory; it never downloads weights and never treats
an empty transcript as proof of missing speech.

Five facts are kept separate: no audio track, no speech, a missing backend, an
actual transcription failure, and unknown speaker attribution.  Timeout,
cooperative cancellation and late completion are execution states implemented
by ``agent.session.audio_tools`` rather than being folded into these statuses.
"""
from __future__ import annotations

import hashlib
import importlib
import importlib.metadata
import json
import math
import os
import subprocess
import tempfile
import threading
from collections.abc import Callable, Mapping, Sequence
from enum import Enum
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field, model_validator


AUDIO_API_VERSION = "panoptes.audio@1"
_EPS = 1e-9


class TranscriptionStatus(str, Enum):
    SUCCEEDED = "succeeded"
    PARTIAL = "partial"
    NO_AUDIO_TRACK = "no_audio_track"
    NO_SPEECH = "no_speech"
    BACKEND_MISSING = "backend_missing"
    FAILED = "transcription_failed"
    TIMED_OUT = "timed_out"
    CANCELLED = "cancelled"
    LATE_REJECTED = "late_rejected"


class SpeakerStatus(str, Enum):
    UNKNOWN = "unknown"
    CANDIDATE = "candidate"


class AudioModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class AudioReason(AudioModel):
    code: str = Field(pattern=r"^[a-z][a-z0-9_]{1,63}$")
    zh: str = Field(min_length=1)
    en: str = Field(min_length=1)


class CapabilityGap(AudioModel):
    code: str
    capability_id: str
    reason: AudioReason
    alternatives: tuple[str, ...] = ()


class AudioWindow(AudioModel):
    t_start: float = Field(ge=0, allow_inf_nan=False)
    t_end: float = Field(gt=0, allow_inf_nan=False)

    @model_validator(mode="after")
    def _ordered(self) -> AudioWindow:
        if self.t_end <= self.t_start:
            raise ValueError("audio window must be non-empty and ordered")
        return self

    @property
    def duration_s(self) -> float:
        return self.t_end - self.t_start

    def intersection(self, other: AudioWindow) -> AudioWindow | None:
        start = max(self.t_start, other.t_start)
        end = min(self.t_end, other.t_end)
        if end - start <= _EPS:
            return None
        return AudioWindow(t_start=start, t_end=end)


class AudioMediaInfo(AudioModel):
    path: Path
    has_audio: bool
    duration_s: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    audio_stream_count: int = Field(default=0, ge=0)
    content_hash: str = ""
    duration_source: str = "container_hint"
    probe_method: str = "ffprobe.streams@1"


class WordTiming(AudioModel):
    t_start: float = Field(ge=0, allow_inf_nan=False)
    t_end: float = Field(gt=0, allow_inf_nan=False)
    text: str = Field(min_length=1)
    confidence: float | None = Field(default=None, ge=0, le=1, allow_inf_nan=False)

    @model_validator(mode="after")
    def _ordered(self) -> WordTiming:
        if self.t_end <= self.t_start or not self.text.strip():
            raise ValueError("word timing must be non-empty and ordered")
        return self


class TranscriptSegment(AudioModel):
    segment_id: str = Field(min_length=1)
    t_start: float = Field(ge=0, allow_inf_nan=False)
    t_end: float = Field(gt=0, allow_inf_nan=False)
    text: str = Field(min_length=1)
    words: tuple[WordTiming, ...] = Field(min_length=1)
    speaker: str = "unknown"
    speaker_candidates: tuple[str, ...] = ()
    confidence: float | None = Field(default=None, ge=0, le=1, allow_inf_nan=False)

    @model_validator(mode="after")
    def _words_are_actual_and_contained(self) -> TranscriptSegment:
        if self.t_end <= self.t_start or not self.text.strip():
            raise ValueError("transcript segment must be non-empty and ordered")
        previous_end = self.t_start
        for word in self.words:
            if word.t_start < self.t_start - _EPS or word.t_end > self.t_end + _EPS:
                raise ASRBackendError("word_outside_segment")
            if word.t_start < previous_end - _EPS:
                raise ASRBackendError("word_timestamps_not_monotonic")
            previous_end = word.t_start
        # ASR timestamps alone are not diarization evidence.  Anonymous speaker
        # candidates are attached only by the separate provider/link layer.
        if self.speaker != "unknown" and not self.speaker_candidates:
            raise ValueError("speaker attribution requires explicit candidates; use unknown otherwise")
        return self


class BackendIdentity(AudioModel):
    backend_id: str = Field(min_length=1)
    backend_version: str = Field(min_length=1)
    model_id: str = Field(min_length=1)
    model_version: str = Field(min_length=1)
    weights_hash: str = Field(pattern=r"^[A-Fa-f0-9]{64}$")
    parameters_hash: str = Field(pattern=r"^[A-Fa-f0-9]{64}$")
    api_version: str = AUDIO_API_VERSION

    @property
    def fingerprint(self) -> str:
        return stable_hash(self.model_dump(mode="json"))

    def method_ref(self, capability_id: str = "asr.local") -> dict[str, str]:
        return {
            "capability_id": capability_id,
            "capability_version": self.api_version,
            "provider_id": self.backend_id,
            "provider_version": self.backend_version,
            "parameters_hash": self.parameters_hash,
        }


class BackendCost(AudioModel):
    """Measured backend cost; unknown is null, never a fabricated zero."""

    model_calls: int | None = Field(default=None, ge=0)
    input_tokens: int | None = Field(default=None, ge=0)
    output_tokens: int | None = Field(default=None, ge=0)
    cpu_s: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    wall_s: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    decoded_frames: int | None = Field(default=None, ge=0)
    storage_bytes: int | None = Field(default=None, ge=0)
    audio_s: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    money_amount: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    money_currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")

    @classmethod
    def local(
        cls,
        *,
        cpu_s: float | None,
        wall_s: float | None,
        audio_s: float | None,
        storage_bytes: int | None = 0,
    ) -> BackendCost:
        return cls(
            model_calls=1,
            input_tokens=None,
            output_tokens=None,
            cpu_s=cpu_s,
            wall_s=wall_s,
            decoded_frames=0,
            storage_bytes=storage_bytes,
            audio_s=audio_s,
            money_amount=None,
            money_currency=None,
        )

    @classmethod
    def unknown(cls) -> BackendCost:
        return cls()

    def usage(self) -> dict[str, Any]:
        fields = (
            "model_calls", "input_tokens", "output_tokens", "cpu_s", "wall_s",
            "decoded_frames", "storage_bytes", "audio_s",
        )
        result = {name: getattr(self, name) for name in fields}
        result["unknown_dimensions"] = [name for name in fields if result[name] is None]
        return result

    def budget_usage(self) -> dict[str, Any]:
        fields = (
            "model_calls", "input_tokens", "output_tokens", "cpu_s", "wall_s",
            "decoded_frames", "storage_bytes",
        )
        result = {name: getattr(self, name) for name in fields}
        result["unknown_dimensions"] = [name for name in fields if result[name] is None]
        return result


class SpeechCoverage(AudioModel):
    requested_s: float = Field(gt=0, allow_inf_nan=False)
    attempted_s: float = Field(ge=0, allow_inf_nan=False)
    transcribed_s: float = Field(ge=0, allow_inf_nan=False)
    attempted_ratio: float = Field(ge=0, le=1, allow_inf_nan=False)
    transcribed_ratio: float = Field(ge=0, le=1, allow_inf_nan=False)
    complete: bool
    attempted_windows: tuple[AudioWindow, ...] = ()
    speech_windows: tuple[AudioWindow, ...] = ()


class Transcript(AudioModel):
    segments: tuple[TranscriptSegment, ...] = ()
    complete: bool
    language: str | None = None
    coverage: SpeechCoverage


class TranscriptionOutcome(AudioModel):
    status: TranscriptionStatus
    reason: AudioReason
    transcript: Transcript | None = None
    coverage: SpeechCoverage | None = None
    backend: BackendIdentity | None = None
    cost: BackendCost = Field(default_factory=BackendCost.unknown)
    speaker_status: SpeakerStatus = SpeakerStatus.UNKNOWN
    capability_gap: CapabilityGap | None = None

    @property
    def merge_allowed(self) -> bool:
        return bool(
            self.status == TranscriptionStatus.SUCCEEDED
            and self.transcript is not None
            and self.transcript.complete
            and self.transcript.segments
            and all(segment.words for segment in self.transcript.segments)
        )


class ASRBackendError(RuntimeError):
    """Safe backend contract/configuration failure (no credentials or media text)."""


class ASRTimeout(ASRBackendError):
    pass


class ASRCancelled(ASRBackendError):
    pass


class AudioProbeError(ASRBackendError):
    pass


class CancellationToken:
    """Small cooperative token; late results remain quarantined by the executor."""

    def __init__(self) -> None:
        self._event = threading.Event()

    def cancel(self) -> None:
        self._event.set()

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()

    def raise_if_cancelled(self) -> None:
        if self.cancelled:
            raise ASRCancelled("asr_cancelled")


@runtime_checkable
class ASRBackend(Protocol):
    def identity(self) -> BackendIdentity: ...

    def transcribe(
        self,
        *,
        path: Path,
        window: AudioWindow,
        language: str | None,
        cancellation: CancellationToken,
    ) -> Mapping[str, Any]: ...


def stable_hash(value: Any) -> str:
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str, allow_nan=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def hash_model_directory(path: str | Path) -> str:
    """Hash file names, sizes and bytes of an existing local model directory."""
    root = Path(path).expanduser().resolve()
    if not root.is_dir():
        raise ASRBackendError("asr_model_weights_missing")
    files = sorted(item for item in root.rglob("*") if item.is_file())
    if not files:
        raise ASRBackendError("asr_model_weights_missing")
    digest = hashlib.sha256()
    for item in files:
        resolved = item.resolve()
        try:
            relative = resolved.relative_to(root)
        except ValueError:
            raise ASRBackendError("asr_model_weights_outside_root") from None
        digest.update(relative.as_posix().encode("utf-8"))
        digest.update(str(resolved.stat().st_size).encode("ascii"))
        with resolved.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
    return digest.hexdigest()


def _duration_union(windows: Sequence[AudioWindow]) -> float:
    ordered = sorted((item.t_start, item.t_end) for item in windows)
    merged: list[list[float]] = []
    for start, end in ordered:
        if merged and start <= merged[-1][1] + _EPS:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    return math.fsum(end - start for start, end in merged)


def coverage_for(
    *,
    requested: AudioWindow,
    attempted: Sequence[AudioWindow],
    segments: Sequence[TranscriptSegment],
    backend_complete: bool,
) -> SpeechCoverage:
    attempted_windows = tuple(attempted)
    attempted_s = _duration_union(attempted_windows)
    speech_windows = tuple(
        AudioWindow(t_start=item.t_start, t_end=item.t_end) for item in segments
    )
    transcribed_s = _duration_union(speech_windows)
    requested_s = requested.duration_s
    attempted_ratio = min(1.0, attempted_s / requested_s)
    complete = bool(
        backend_complete
        and math.isclose(attempted_s, requested_s, rel_tol=0, abs_tol=_EPS)
    )
    return SpeechCoverage(
        requested_s=requested_s,
        attempted_s=attempted_s,
        transcribed_s=transcribed_s,
        attempted_ratio=attempted_ratio,
        transcribed_ratio=min(1.0, transcribed_s / requested_s),
        complete=complete,
        attempted_windows=attempted_windows,
        speech_windows=speech_windows,
    )


def _reason(code: str) -> AudioReason:
    messages = {
        "asr_succeeded": ("转写完成；说话人仍需独立证据。", "Transcription completed; speaker attribution still needs independent evidence."),
        "asr_partial": ("转写不完整，不能升级为完整语音覆盖。", "Transcription is incomplete and cannot be promoted to complete audio coverage."),
        "no_audio_track": ("素材没有音轨。", "The media has no audio track."),
        "no_speech": ("后端完整处理了请求范围，未检测到语音。", "The backend processed the full requested range and detected no speech."),
        "asr_backend_missing": ("缺少真实本地 ASR 后端或权重；语音未转写。", "A real local ASR backend or weights are missing; speech was not transcribed."),
        "asr_failed": ("语音转写失败；不能据此推断没有对白。", "Transcription failed; this is not evidence of no dialogue."),
        "asr_timeout": ("语音转写超时；迟到结果只能隔离审计。", "Transcription timed out; a late result is quarantined for audit only."),
        "asr_cancelled": ("语音转写已取消；迟到结果不得合并。", "Transcription was cancelled; late results must not be merged."),
        "asr_late_rejected": ("结果在超时、取消或修订变化后到达，仅隔离审计。", "The result arrived after timeout, cancellation, or a revision change and is audit-only."),
        "diarization_missing": ("未配置说话人分离 Provider；说话人保持未知。", "No diarization provider is configured; the speaker remains unknown."),
    }
    zh, en = messages.get(code, messages["asr_failed"])
    return AudioReason(code=code, zh=zh, en=en)


def outcome_for_status(
    status: TranscriptionStatus,
    *,
    code: str | None = None,
    backend: BackendIdentity | None = None,
    cost: BackendCost | None = None,
    coverage: SpeechCoverage | None = None,
    capability_gap: CapabilityGap | None = None,
) -> TranscriptionOutcome:
    reason_code = code or {
        TranscriptionStatus.SUCCEEDED: "asr_succeeded",
        TranscriptionStatus.PARTIAL: "asr_partial",
        TranscriptionStatus.NO_AUDIO_TRACK: "no_audio_track",
        TranscriptionStatus.NO_SPEECH: "no_speech",
        TranscriptionStatus.BACKEND_MISSING: "asr_backend_missing",
        TranscriptionStatus.FAILED: "asr_failed",
        TranscriptionStatus.TIMED_OUT: "asr_timeout",
        TranscriptionStatus.CANCELLED: "asr_cancelled",
        TranscriptionStatus.LATE_REJECTED: "asr_late_rejected",
    }[status]
    return TranscriptionOutcome(
        status=status,
        reason=_reason(reason_code),
        backend=backend,
        cost=cost or BackendCost.unknown(),
        coverage=coverage,
        capability_gap=capability_gap,
    )


def _point(raw: Mapping[str, Any], *, word: bool = False) -> tuple[float, float, str]:
    start = raw.get("t_start", raw.get("start"))
    end = raw.get("t_end", raw.get("end"))
    text = raw.get("text", raw.get("word") if word else "")
    try:
        return float(start), float(end), str(text or "").strip()
    except (TypeError, ValueError):
        raise ASRBackendError("invalid_word_timestamp" if word else "invalid_segment_timestamp") from None


def normalize_transcript(
    raw: Mapping[str, Any],
    *,
    identity: BackendIdentity,
    requested: AudioWindow,
    attempted: Sequence[AudioWindow],
    cost: BackendCost,
) -> TranscriptionOutcome:
    """Validate one raw backend result without repairing or inventing timestamps."""
    if not isinstance(raw, Mapping):
        raise ASRBackendError("invalid_backend_result")
    status = str(raw.get("status") or "ok").lower()
    if status in {"unavailable", "backend_missing"}:
        return outcome_for_status(
            TranscriptionStatus.BACKEND_MISSING,
            backend=identity,
            cost=cost,
            capability_gap=CapabilityGap(
                code="asr_backend_missing",
                capability_id="asr.local",
                reason=_reason("asr_backend_missing"),
                alternatives=("configure_local_backend", "supply_real_audio_for_gate"),
            ),
        )
    if status in {"failed", "error"}:
        return outcome_for_status(TranscriptionStatus.FAILED, backend=identity, cost=cost)

    backend_complete = bool(raw.get("complete", status not in {"partial"}))
    raw_segments = raw.get("segments") or []
    if not isinstance(raw_segments, Sequence) or isinstance(raw_segments, (str, bytes)):
        raise ASRBackendError("invalid_backend_segments")
    segments: list[TranscriptSegment] = []
    for index, item in enumerate(raw_segments):
        if not isinstance(item, Mapping):
            raise ASRBackendError("invalid_backend_segment")
        start, end, text = _point(item)
        if start < requested.t_start - _EPS or end > requested.t_end + _EPS:
            raise ASRBackendError("segment_outside_requested_window")
        raw_words = item.get("words") or []
        words: list[WordTiming] = []
        for raw_word in raw_words:
            if not isinstance(raw_word, Mapping):
                raise ASRBackendError("invalid_backend_word")
            w_start, w_end, w_text = _point(raw_word, word=True)
            words.append(WordTiming(
                t_start=w_start,
                t_end=w_end,
                text=w_text,
                confidence=raw_word.get("confidence"),
            ))
        if not words:
            raise ASRBackendError("word_timestamps_required")
        segments.append(TranscriptSegment(
            segment_id=str(item.get("segment_id") or f"seg_{index:06d}"),
            t_start=start,
            t_end=end,
            text=text,
            words=tuple(words),
            speaker="unknown",
            confidence=item.get("confidence"),
        ))
    segments.sort(key=lambda item: (item.t_start, item.t_end, item.segment_id))
    for before, after in zip(segments, segments[1:], strict=False):
        if after.t_start < before.t_end - _EPS:
            raise ASRBackendError("segment_timestamps_overlap")

    coverage = coverage_for(
        requested=requested,
        attempted=attempted,
        segments=segments,
        backend_complete=backend_complete,
    )
    if status == "no_speech":
        if segments:
            raise ASRBackendError("no_speech_with_segments")
        if coverage.complete:
            return outcome_for_status(
                TranscriptionStatus.NO_SPEECH,
                backend=identity,
                cost=cost,
                coverage=coverage,
            )
        # A partial/attempt-limited empty result cannot prove absence of speech.
        return outcome_for_status(
            TranscriptionStatus.PARTIAL,
            backend=identity,
            cost=cost,
            coverage=coverage,
        )
    if status not in {"ok", "succeeded", "partial"}:
        raise ASRBackendError("unknown_backend_status")
    if not segments:
        if not coverage.complete:
            return outcome_for_status(
                TranscriptionStatus.PARTIAL,
                backend=identity,
                cost=cost,
                coverage=coverage,
            )
        # Zero segments with status=ok is ambiguous, not proof of no speech.
        raise ASRBackendError("empty_success_requires_explicit_no_speech")
    transcript = Transcript(
        segments=tuple(segments),
        complete=coverage.complete,
        language=str(raw.get("language") or "") or None,
        coverage=coverage,
    )
    result_status = TranscriptionStatus.SUCCEEDED if coverage.complete else TranscriptionStatus.PARTIAL
    outcome = outcome_for_status(
        result_status,
        backend=identity,
        cost=cost,
        coverage=coverage,
    )
    return outcome.model_copy(update={"transcript": transcript})


def probe_audio(path: str | Path, *, runner: Callable[..., Any] = subprocess.run) -> AudioMediaInfo:
    """Read stream existence with ffprobe; container duration remains a hint."""
    source = Path(path)
    try:
        completed = runner(
            ["ffprobe", "-v", "error", "-print_format", "json", "-show_streams", "-show_format", str(source)],
            capture_output=True,
            text=True,
            timeout=30.0,
            check=False,
        )
    except Exception as exc:
        raise AudioProbeError(f"audio_probe_{type(exc).__name__}") from None
    if getattr(completed, "returncode", 1) != 0:
        raise AudioProbeError("audio_probe_failed")
    try:
        payload = json.loads(completed.stdout)
    except (TypeError, ValueError):
        raise AudioProbeError("audio_probe_invalid_json") from None
    streams = payload.get("streams") or []
    audio_streams = [item for item in streams if item.get("codec_type") == "audio"]
    raw_duration = (audio_streams[0] if audio_streams else payload.get("format") or {}).get("duration")
    try:
        duration = float(raw_duration) if raw_duration is not None else None
    except (TypeError, ValueError):
        duration = None
    if duration is not None and (not math.isfinite(duration) or duration <= 0):
        duration = None
    content_hash = ""
    if source.is_file():
        digest = hashlib.sha256()
        with source.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        content_hash = digest.hexdigest()
    return AudioMediaInfo(
        path=source,
        has_audio=bool(audio_streams),
        duration_s=duration,
        audio_stream_count=len(audio_streams),
        content_hash=content_hash,
        duration_source="container_hint",
    )


class FasterWhisperBackend:
    """Real local faster-whisper adapter with pre-existing weights only."""

    def __init__(self, model_path: str | Path, *, device: str = "cpu", compute_type: str = "int8") -> None:
        self.model_path = Path(model_path).expanduser().resolve()
        self.device = device
        self.compute_type = compute_type

    def identity(self) -> BackendIdentity:
        config_path = self.model_path / "config.json"
        config: dict[str, Any] = {}
        if config_path.is_file():
            try:
                config = json.loads(config_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                config = {}
        weights_hash = hash_model_directory(self.model_path)
        try:
            version = importlib.metadata.version("faster-whisper")
        except importlib.metadata.PackageNotFoundError:
            version = "not_installed"
        model_version = str(config.get("version") or config.get("_commit_hash") or f"sha256:{weights_hash[:16]}")
        parameters = {
            "device": self.device,
            "compute_type": self.compute_type,
            "model_config": config,
            "word_timestamps": True,
            "vad_filter": True,
        }
        return BackendIdentity(
            backend_id="faster_whisper.local",
            backend_version=version,
            model_id=str(config.get("model_type") or "faster-whisper"),
            model_version=model_version,
            weights_hash=weights_hash,
            parameters_hash=stable_hash(parameters),
        )

    def transcribe(
        self,
        *,
        path: Path,
        window: AudioWindow,
        language: str | None,
        cancellation: CancellationToken,
    ) -> Mapping[str, Any]:
        cancellation.raise_if_cancelled()
        try:
            from faster_whisper import WhisperModel  # type: ignore[import-not-found]
        except Exception:
            raise ASRBackendError("asr_dependency_missing") from None
        if not self.model_path.is_dir():
            raise ASRBackendError("asr_model_weights_missing")
        try:
            model = WhisperModel(str(self.model_path), device=self.device, compute_type=self.compute_type)
        except Exception as exc:
            raise ASRBackendError(f"asr_model_load_{type(exc).__name__}") from None

        with tempfile.TemporaryDirectory(prefix="panoptes-asr-") as temporary:
            wav = Path(temporary) / "window.wav"
            command = [
                "ffmpeg", "-v", "error", "-i", str(path),
                "-ss", f"{window.t_start:.6f}", "-t", f"{window.duration_s:.6f}",
                "-vn", "-sn", "-dn", "-map", "0:a:0", "-ac", "1", "-ar", "16000",
                "-f", "wav", str(wav),
            ]
            try:
                completed = subprocess.run(command, capture_output=True, text=True, timeout=300.0, check=False)
            except subprocess.TimeoutExpired:
                raise ASRTimeout("asr_audio_decode_timeout") from None
            if completed.returncode != 0 or not wav.is_file():
                raise ASRBackendError("asr_audio_decode_failed")
            cancellation.raise_if_cancelled()
            try:
                raw_segments, info = model.transcribe(
                    str(wav),
                    language=language or None,
                    word_timestamps=True,
                    vad_filter=True,
                )
                segments: list[dict[str, Any]] = []
                for segment in raw_segments:
                    cancellation.raise_if_cancelled()
                    text = str(getattr(segment, "text", "") or "").strip()
                    if not text:
                        continue
                    words = []
                    for word in getattr(segment, "words", None) or []:
                        words.append({
                            "t_start": window.t_start + float(word.start),
                            "t_end": window.t_start + float(word.end),
                            "text": str(getattr(word, "word", "") or "").strip(),
                        })
                    segments.append({
                        "t_start": window.t_start + float(segment.start),
                        "t_end": window.t_start + float(segment.end),
                        "text": text,
                        "words": words,
                        "confidence": None,
                    })
            except ASRCancelled:
                raise
            except Exception as exc:
                raise ASRBackendError(f"asr_transcribe_{type(exc).__name__}") from None
        cancellation.raise_if_cancelled()
        if not segments:
            return {"status": "no_speech", "complete": True, "segments": []}
        return {
            "status": "ok",
            "complete": True,
            "segments": segments,
            "speech_detected": True,
            "language": str(getattr(info, "language", "") or "") or None,
        }


class _CallableBackend:
    """Compatibility adapter for an explicitly configured local callable."""

    def __init__(self, fn: Callable[..., Mapping[str, Any]], spec: str) -> None:
        self.fn = fn
        self.spec = spec

    def identity(self) -> BackendIdentity:
        model_path = os.environ.get("PANOPTES_ASR_MODEL_PATH", "").strip()
        if not model_path:
            raise ASRBackendError("asr_model_weights_missing")
        weights_hash = hash_model_directory(model_path)
        return BackendIdentity(
            backend_id=self.spec,
            backend_version=os.environ.get("PANOPTES_ASR_BACKEND_VERSION", "unknown"),
            model_id=os.environ.get("PANOPTES_ASR_MODEL", Path(model_path).name),
            model_version=os.environ.get("PANOPTES_ASR_MODEL_VERSION", f"sha256:{weights_hash[:16]}"),
            weights_hash=weights_hash,
            parameters_hash=stable_hash({
                "model_path_name": Path(model_path).name,
                "device": os.environ.get("PANOPTES_ASR_DEVICE", "cpu"),
                "compute_type": os.environ.get("PANOPTES_ASR_COMPUTE_TYPE", "int8"),
            }),
        )

    def transcribe(
        self,
        *,
        path: Path,
        window: AudioWindow,
        language: str | None,
        cancellation: CancellationToken,
    ) -> Mapping[str, Any]:
        cancellation.raise_if_cancelled()
        raw = self.fn(path=path, lang=language or "zh")
        cancellation.raise_if_cancelled()
        if not isinstance(raw, Mapping):
            raise ASRBackendError("invalid_backend_result")
        # Legacy callables did not accept windows.  Never silently clip their
        # timestamps and pretend a bounded window was actually processed.
        raw_window = raw.get("window")
        if raw_window is not None:
            supplied = AudioWindow.model_validate(raw_window)
            if supplied != window:
                raise ASRBackendError("backend_window_mismatch")
        return raw


def load_asr_backend() -> tuple[ASRBackend | None, CapabilityGap | None]:
    """Resolve an explicitly configured local backend, never a paid service."""
    spec = os.environ.get("PANOPTES_ASR_BACKEND", "").strip()
    if not spec:
        return None, CapabilityGap(
            code="asr_backend_missing",
            capability_id="asr.local",
            reason=_reason("asr_backend_missing"),
            alternatives=("set_PANOPTES_ASR_BACKEND", "set_PANOPTES_ASR_MODEL_PATH"),
        )
    try:
        if spec in {"faster_whisper", "faster-whisper"}:
            model_path = os.environ.get("PANOPTES_ASR_MODEL_PATH", "").strip()
            if not model_path:
                raise ASRBackendError("asr_model_weights_missing")
            return FasterWhisperBackend(model_path), None
        module_name, separator, attribute = spec.partition(":")
        if not separator:
            raise ASRBackendError("asr_backend_spec_invalid")
        target = getattr(importlib.import_module(module_name), attribute or "transcribe")
        if hasattr(target, "identity") and callable(target.transcribe):
            return target, None
        if not callable(target):
            raise ASRBackendError("asr_backend_not_callable")
        return _CallableBackend(target, spec), None
    except Exception:
        return None, CapabilityGap(
            code="asr_backend_missing",
            capability_id="asr.local",
            reason=_reason("asr_backend_missing"),
            alternatives=("check_backend_module", "check_local_weights"),
        )


__all__ = [
    "AUDIO_API_VERSION",
    "ASRBackend",
    "ASRBackendError",
    "ASRCancelled",
    "ASRTimeout",
    "AudioMediaInfo",
    "AudioModel",
    "AudioProbeError",
    "AudioReason",
    "AudioWindow",
    "BackendCost",
    "BackendIdentity",
    "CancellationToken",
    "CapabilityGap",
    "FasterWhisperBackend",
    "SpeakerStatus",
    "SpeechCoverage",
    "Transcript",
    "TranscriptSegment",
    "TranscriptionOutcome",
    "TranscriptionStatus",
    "WordTiming",
    "coverage_for",
    "hash_model_directory",
    "load_asr_backend",
    "normalize_transcript",
    "outcome_for_status",
    "probe_audio",
    "stable_hash",
]
