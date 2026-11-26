"""Production ASR catalog stage and Session BUILD adapter.

The 033 callable API remains available for old hosts.  New production calls use
``agent.session.audio_tools`` and ``media.audio`` so backend/weight identity,
word timings, five-state failures, typed CoverageObservation and measured local
cost share one implementation.  No artifact is marked ready when any of those
facts is missing.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Callable

from ..agent.session.audio_tools import AudioExecutionResult, AudioToolService, TranscriptionRequest
from ..evidence.audio import transcript_evidence
from ..evidence.coverage import CoverageObservation
from ..media.audio import (
    AudioWindow,
    BackendCost,
    TranscriptionStatus,
    outcome_for_status,
)
from . import quality as quality_mod
from .artifacts import ArtifactStore
from .stages import stage_key
from .store import CatalogStore

STAGE_NAME = "asr"
STAGE_VERSION = "2"
ARTIFACT = "asr"
_UNSET = object()


def _digest(value: Any) -> str:
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, default=str, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def build_artifact(result: dict[str, Any], *, duration_s: float,
                   lang: str = "zh") -> dict[str, Any]:
    """Build the legacy 033 artifact without inventing word timestamps."""
    segments_in = list(result.get("segments") or [])
    segments: list[dict[str, Any]] = []
    for index, raw in enumerate(segments_in):
        if not isinstance(raw, dict):
            raise ValueError(f"ASR 段 #{index} 不是对象")
        t0 = float(raw.get("t_start"))
        t1 = float(raw.get("t_end"))
        if t1 < t0:
            raise ValueError(f"ASR 段 #{index} 结束早于开始")
        text = str(raw.get("text") or "").strip()
        if not text:
            raise ValueError(f"ASR 段 #{index} 文本为空")
        segments.append({
            "t_start": round(max(0.0, t0), 3),
            "t_end": round(min(duration_s, t1), 3),
            "text": text,
            "confidence": (float(raw["confidence"])
                           if raw.get("confidence") is not None else None),
            **({"words": [dict(word) for word in raw.get("words") or []]}
               if raw.get("words") is not None else {}),
            **({"speaker": str(raw.get("speaker") or "unknown")}
               if "speaker" in raw else {}),
        })
    segments.sort(key=lambda item: item["t_start"])
    for before, after in zip(segments, segments[1:], strict=False):
        if after["t_start"] < before["t_start"]:
            raise ValueError("ASR 段时间轴不单调")
    covered = sum(item["t_end"] - item["t_start"] for item in segments)
    return {
        "method": str(result.get("method") or "asr_backend"),
        "model": str(result.get("model") or ""),
        "lang": "en" if str(lang).lower().startswith("en") else "zh",
        "segments": segments,
        "count": len(segments),
        "duration_s": round(float(duration_s), 3),
        "covered_s": round(covered, 3),
        "coverage": {
            "duration_s": round(float(duration_s), 3),
            "covered_s": round(covered, 3),
            "ratio": round(covered / duration_s, 4) if duration_s > 0 else 0.0,
            "level": "audio_transcript",
        },
        "note_zh": "转写只覆盖检测到的语音段；沉默段不等于没有对白，也不能当全片字幕完整",
        "note_en": ("the transcript covers detected speech only; silence is not "
                    "evidence of no dialogue and the transcript may not be complete"),
    }


def quality_checks(artifact: dict[str, Any]) -> list[quality_mod.QualityCheck]:
    """Gate real output, never backend presence or a non-empty count alone."""
    segments = artifact.get("segments") or []
    covered = float(artifact.get("covered_s") or 0.0)
    monotonic = all(
        float(after.get("t_start") or 0.0) >= float(before.get("t_start") or 0.0)
        for before, after in zip(segments, segments[1:], strict=False))
    checks = [
        quality_mod.QualityCheck(
            name="asr_segments_present", ok=bool(segments), value=len(segments),
            threshold=1.0, unit="count",
            note_zh="没有语音段不能写 ready（无语音源应 failed）",
            note_en="no speech segment must not be ready (no-speech source should fail)"),
        quality_mod.QualityCheck(
            name="asr_segments_monotonic", ok=monotonic, value=float(monotonic),
            threshold=1.0, unit="ratio",
            note_zh="转写时间轴必须单调",
            note_en="transcript timestamps must be monotonic"),
        quality_mod.QualityCheck(
            name="asr_speech_covered", ok=covered > 0.0, value=round(covered, 3),
            threshold=0.001, unit="s",
            note_zh="至少要有 >0 秒语音被转写",
            note_en="at least >0 s of speech must be transcribed"),
    ]
    if artifact.get("schema") == "panoptes.catalog.asr/v2":
        backend = artifact.get("backend") or {}
        coverage = artifact.get("coverage") or {}
        typed_coverage = artifact.get("coverage_observations") or []
        words_valid = bool(segments) and all(
            segment.get("words") and all(
                float(word["t_start"]) >= float(segment["t_start"])
                and float(word["t_end"]) <= float(segment["t_end"])
                and float(word["t_end"]) > float(word["t_start"])
                and str(word.get("text") or "").strip()
                for word in segment["words"]
            )
            for segment in segments
        )
        checks.extend([
            quality_mod.QualityCheck(
                name="asr_backend_identity",
                ok=all(backend.get(key) for key in (
                    "backend_id", "backend_version", "model_id", "model_version",
                    "weights_hash", "parameters_hash",
                )),
                value=str(backend.get("backend_id") or "") or None,
                threshold=1.0,
                unit="identity",
                note_zh="真实后端、版本、权重与参数指纹必须完整。",
                note_en="Real backend, version, weight and parameter identities are required.",
            ),
            quality_mod.QualityCheck(
                name="asr_word_timestamps",
                ok=words_valid,
                value=sum(len(segment.get("words") or []) for segment in segments),
                threshold=1.0,
                unit="words",
                note_zh="每段必须保留真实且有序的词级时间，不得按段文本均摊。",
                note_en="Every segment requires real ordered word timings; timestamps are never interpolated from text.",
            ),
            quality_mod.QualityCheck(
                name="asr_complete_audio_coverage",
                ok=bool(coverage.get("complete")) and bool(typed_coverage),
                value=float(coverage.get("attempted_ratio") or 0.0),
                threshold=1.0,
                unit="ratio",
                note_zh="只有完整请求范围与已提交音频 Coverage 才可 ready。",
                note_en="Ready requires a complete requested range and committed audio Coverage.",
            ),
        ])
    return checks


def _id_factory(namespace: str) -> Callable[[str], str]:
    counts: dict[str, int] = {}

    def make(prefix: str) -> str:
        counts[prefix] = counts.get(prefix, 0) + 1
        return f"{prefix}_{_digest([namespace, prefix, counts[prefix]])[:24]}"

    return make


def _diarization(provider: Any, outcome: Any) -> Any:
    from ..capabilities.providers.diarization import apply_diarization, load_diarization_provider

    selected = provider
    if selected is _UNSET:
        selected, _gap = load_diarization_provider()
    return apply_diarization(outcome, provider=selected)


def production_artifact(
    result: AudioExecutionResult,
    *,
    duration_s: float,
    lang: str,
    evidence_context: Mapping[str, Any],
    source: Mapping[str, Any],
    diarization_provider: Any = _UNSET,
) -> dict[str, Any]:
    """Project one typed AudioExecutionResult into the durable catalog artifact."""
    outcome = result.outcome
    speaker = _diarization(diarization_provider, outcome)
    transcript = speaker.transcript
    evidence = None
    if result.merge_allowed and transcript is not None:
        evidence_outcome = outcome.model_copy(update={"transcript": transcript})
        evidence = transcript_evidence(
            evidence_outcome,
            created_at=datetime.now(UTC),
            id_factory=_id_factory(str(evidence_context["tool_invocation_id"])),
            **dict(evidence_context),
        )
    segments = list(transcript.segments) if transcript is not None else []
    coverage = outcome.coverage
    covered_s = coverage.transcribed_s if coverage is not None else 0.0
    attempted_s = coverage.attempted_s if coverage is not None else 0.0
    requested_s = coverage.requested_s if coverage is not None else float(duration_s)
    backend = outcome.backend
    status = outcome.status.value
    source_facts = dict(source)
    source_facts.setdefault("tenant_id", str(evidence_context["tenant_id"]))
    source_facts.setdefault("user_id", str(evidence_context["user_id"]))
    return {
        "schema": "panoptes.catalog.asr/v2",
        "status": status,
        "reason": outcome.reason.model_dump(mode="json"),
        "method": backend.backend_id if backend is not None else "asr_backend_missing",
        "model": backend.model_id if backend is not None else "",
        "backend": backend.model_dump(mode="json") if backend is not None else None,
        "backend_fingerprint": backend.fingerprint if backend is not None else None,
        "lang": "en" if str(lang).lower().startswith("en") else "zh",
        "language": transcript.language if transcript is not None else None,
        "segments": [segment.model_dump(mode="json") for segment in segments],
        "count": len(segments),
        "duration_s": round(float(duration_s), 6),
        "covered_s": round(covered_s, 6),
        "speaker": "unknown" if speaker.speaker_status.value == "unknown" else "candidate",
        "speaker_status": speaker.speaker_status.value,
        "speaker_state": speaker.speaker_state,
        "speaker_reason": speaker.reason.model_dump(mode="json"),
        "identity_confirmed": False,
        "diarization": {
            "provider": speaker.provider.model_dump(mode="json") if speaker.provider else None,
            "cost": speaker.provider_cost.usage(),
            "error": speaker.provider_error,
            "turns": [turn.model_dump(mode="json") for turn in speaker.turns],
            "capability_gap": speaker.capability_gap.model_dump(mode="json") if speaker.capability_gap else None,
        },
        "coverage": {
            "duration_s": round(requested_s, 6),
            "covered_s": round(covered_s, 6),
            "ratio": round(covered_s / requested_s, 6) if requested_s > 0 else 0.0,
            "level": "audio_transcript",
            "audio_s": coverage.requested_s if coverage is not None else float(duration_s),
            "attempted_s": attempted_s,
            "transcribed_s": covered_s,
            "attempted_ratio": coverage.attempted_ratio if coverage is not None else 0.0,
            "transcribed_ratio": coverage.transcribed_ratio if coverage is not None else 0.0,
            "complete": bool(coverage.complete) if coverage is not None else False,
            "scope": "accepted_complete_word_timed_transcript_only",
            "negative_allowed": False,
        },
        "coverage_observations": [
            item.model_dump(mode="json") for item in (evidence.coverage_observations if evidence else ())
        ],
        "observations": [item.model_dump(mode="json") for item in (evidence.observations if evidence else ())],
        "cost": outcome.cost.usage(),
        "capability_gap": outcome.capability_gap.model_dump(mode="json") if outcome.capability_gap else None,
        "source": source_facts,
        "note_zh": "只有完整词级转写可提交音频覆盖；空命中、缺失、无语音、失败与说话人未知是不同事实。",
        "note_en": "Only complete word-timed transcription commits audio coverage; no hit, missing backend, no speech, failure and unknown speaker are distinct facts.",
    }


def _legacy_build(
    transcriber: Callable[..., dict[str, Any]],
    *,
    path: str,
    duration: float,
    lang: str,
    method: str,
) -> dict[str, Any]:
    result = dict(transcriber(path=path, lang=lang) or {})
    status = str(result.get("status") or "ok")
    if status == "unavailable":
        detail = str(result.get("reason") or "backend unavailable")
        raise RuntimeError(f"asr_unavailable: {detail}（未转写不等于没有对白）")
    if status == "no_speech":
        raise RuntimeError("asr_no_speech_source: 没有检测到语音源（如默片）；不能写成转写完成/0 条对白")
    if not result.get("segments"):
        raise RuntimeError("asr_no_speech_source: 后端返回 0 段；无语音源应显式 status=no_speech，不能冒充转写完成")
    artifact = build_artifact(result, duration_s=duration, lang=lang)
    if method:
        artifact["method"] = method
    return artifact


def _missing_backend_result(service: AudioToolService) -> AudioExecutionResult | None:
    """Preserve a configuration gap when unreadable legacy media precedes probing."""
    if service.backend is not None:
        return None
    backend, gap = service.backend_loader()
    if backend is not None:
        service.backend = backend
        return None
    outcome = outcome_for_status(TranscriptionStatus.BACKEND_MISSING, cost=BackendCost.unknown())
    if gap is not None:
        outcome = outcome.model_copy(update={"capability_gap": gap})
    return AudioExecutionResult(status=TranscriptionStatus.BACKEND_MISSING, outcome=outcome)


def run_asr(
    store: CatalogStore,
    artifacts: ArtifactStore,
    *,
    path: str,
    content_hash: str = "",
    profile: Any = None,
    duration_s: float | None = None,
    lang: str = "zh",
    transcriber: Callable[..., dict[str, Any]] | None = None,
    method: str = "",
    service: AudioToolService | None = None,
    tenant_id: str = "local",
    user_id: str = "local",
    investigation_id: str = "",
    source_id: str = "",
    timebase_id: str = "",
    timebase_version: str = "container-hint@1",
    question_id: str = "q_catalog_asr",
    timeout_s: float = 300.0,
    diarization_provider: Any = _UNSET,
) -> Any:
    """Run/retry/reuse ASR; production defaults to the typed local service."""
    if profile is None and duration_s is None:
        from ..film import probe as film_probe

        profile = film_probe.probe_film(path)
    duration = float(duration_s if duration_s is not None else getattr(profile, "duration_s", 0.0) or 0.0)
    sha = str(content_hash or getattr(profile, "content_hash", "") or "")
    source = str(source_id or store.video_id)
    backend_fingerprint = ""
    selected_service = service or AudioToolService()
    if transcriber is None:
        try:
            media_info = selected_service.prober(Path(path))
        except Exception:
            media_info = None
        # Resolve identity before computing the cache key, but never resolve a
        # backend for media already known to have no audio track.
        if selected_service.backend is None and (media_info is None or media_info.has_audio):
            try:
                loaded, _gap = selected_service.backend_loader()
                if loaded is not None:
                    selected_service.backend = loaded
            except Exception:
                backend_fingerprint = "backend_loader_failed"
    if transcriber is None and selected_service.backend is not None:
        try:
            backend_fingerprint = selected_service.backend.identity().fingerprint
        except Exception:
            backend_fingerprint = "identity_unavailable"
    elif transcriber is None and not backend_fingerprint:
        backend_fingerprint = "backend_missing"
    params = {
        "lang": lang,
        "duration_s": duration,
        "method": method,
        "legacy_transcriber": getattr(transcriber, "__qualname__", "") if transcriber else "",
        "backend_fingerprint": backend_fingerprint,
        "backend_env": os.environ.get("PANOPTES_ASR_BACKEND", ""),
        "model_path": os.environ.get("PANOPTES_ASR_MODEL_PATH", ""),
        "device": os.environ.get("PANOPTES_ASR_DEVICE", "cpu"),
        "compute_type": os.environ.get("PANOPTES_ASR_COMPUTE_TYPE", "int8"),
    }
    key = stage_key(sha, STAGE_NAME, STAGE_VERSION, params_hash=_digest(params))
    invocation_id = f"call_asr_{key.replace(':', '_')[-40:]}"
    context = {
        "investigation_id": investigation_id or f"inv_catalog_{source}",
        "tenant_id": tenant_id,
        "user_id": user_id,
        "source_id": source,
        "content_hash": sha,
        "timebase_id": timebase_id or f"tb_{source}",
        "timebase_version": timebase_version,
        "question_id": question_id,
        "tool_invocation_id": invocation_id,
    }

    def _build() -> dict[str, Any]:
        if transcriber is not None:
            artifact = _legacy_build(
                transcriber,
                path=path,
                duration=duration,
                lang=lang,
                method=method,
            )
        else:
            if duration <= 0:
                raise RuntimeError("transcription_failed: asr_duration_required")
            result = None
            if not Path(path).is_file():
                # 033 accepted metadata-only fixture paths.  If both media and the
                # backend are absent, retain the actionable backend gap; a configured
                # backend still follows the normal media-failure path below.
                result = _missing_backend_result(selected_service)
            if result is None:
                result = selected_service.transcribe(TranscriptionRequest(
                    invocation_id=invocation_id,
                    working_set_revision=1,
                    path=Path(path),
                    window=AudioWindow(t_start=0.0, t_end=duration),
                    language=lang,
                    timeout_s=timeout_s,
                ))
            artifact = production_artifact(
                result,
                duration_s=duration,
                lang=lang,
                evidence_context=context,
                source={
                    "source_id": source,
                    "path": str(Path(path).expanduser().resolve()),
                    "content_hash": sha,
                    "timebase_id": context["timebase_id"],
                    "timebase_version": timebase_version,
                },
                diarization_provider=diarization_provider,
            )
            if method:
                artifact["method"] = method
            if result.status != TranscriptionStatus.SUCCEEDED:
                artifacts.write(ARTIFACT, artifact)
                raise RuntimeError(f"{result.status.value}: {result.outcome.reason.code}")
        artifacts.write(ARTIFACT, artifact)
        return artifact

    return store.run_stage(STAGE_NAME, key, _build, version=STAGE_VERSION,
                           gate=quality_checks)


def _scope_window(context: Any) -> tuple[dict[str, Any], AudioWindow]:
    gaps = list(context.scope.get("gaps") or [])
    if len(gaps) != 1:
        raise ValueError("asr_session_handler_requires_one_window")
    gap = dict(gaps[0])
    raw = dict(gap.get("window") or gap)
    window = AudioWindow(t_start=float(raw["t_start"]), t_end=float(raw["t_end"]))
    return gap, window


def _cost_event(result: AudioExecutionResult, invocation_id: str, attempt: int) -> dict[str, Any]:
    outcome = result.outcome
    backend = outcome.backend
    suffix = _digest([invocation_id, outcome.cost.usage()])[:24]
    timestamp = datetime.now(UTC).isoformat().replace("+00:00", "Z")
    return {
        "schema_version": "panoptes.trace_event@1",
        "event_id": f"evt_asr_{suffix}",
        "event_type": "finished",
        "seq": max(1, int(attempt)),
        "invocation_id": invocation_id,
        "parent_invocation_id": None,
        "occurred_at": timestamp,
        "recorded_at": timestamp,
        "payload": {
            "scope": "invocation",
            "status": "succeeded",
            "actual_cost": {
                "entries": [{
                    "entry_id": f"cost_asr_{suffix}",
                    "kind": "local_compute",
                    "capability_id": backend.backend_id if backend else "asr.local",
                    "model_profile_id": backend.model_id if backend else None,
                    "prompt_version": None,
                    "usage": outcome.cost.budget_usage(),
                }],
            },
        },
    }


def asr_session_handler(
    *,
    path: str | Path,
    tenant_id: str,
    user_id: str,
    service: AudioToolService | None = None,
    lang: str = "zh",
    timeout_s: float = 300.0,
    diarization_provider: Any = _UNSET,
) -> Callable[[Any], Any]:
    """Create the sole production ``SessionBuild.handlers['asr']`` adapter.

    The returned handler writes no artifact behind SessionBuild's revision fence.
    Cancellation therefore quarantines the complete StageOutcome; a later resume
    must transcribe again and only that accepted generation enters the ledger.
    """
    selected_service = service or AudioToolService()

    def handle(context: Any) -> Any:
        from ..agent.session.build import BuildError, StageOutcome

        gap, window = _scope_window(context)
        raw_window = dict(gap.get("window") or gap)
        source_id = str(context.fingerprint["source_id"])
        investigation_id = str(context.scope.get("investigation_id") or gap.get("investigation_id") or "")
        if not investigation_id:
            raise ValueError("asr_session_investigation_id_required")
        unit_id = str(gap.get("unit_id") or "full")
        invocation_id = f"call_asr_{_digest([context.build_id, unit_id, context.attempt, time.monotonic_ns()])[:32]}"
        question_id = str(gap.get("question_id") or context.scope.get("question_id") or "q_root")
        timebase_id = str(raw_window.get("timebase_id") or f"tb_{source_id}")
        timebase_version = str(raw_window.get("timebase_version") or context.fingerprint["timebase_version"])
        evidence_context = {
            "investigation_id": investigation_id,
            "tenant_id": tenant_id,
            "user_id": user_id,
            "source_id": source_id,
            "content_hash": str(context.fingerprint["content_hash"]),
            "timebase_id": timebase_id,
            "timebase_version": timebase_version,
            "question_id": question_id,
            "tool_invocation_id": invocation_id,
            "working_set_revision": int(context.attempt),
        }
        result = selected_service.transcribe(TranscriptionRequest(
            invocation_id=invocation_id,
            working_set_revision=max(1, int(context.attempt)),
            path=Path(path),
            window=window,
            language=lang,
            timeout_s=timeout_s,
        ))
        artifact = production_artifact(
            result,
            duration_s=window.duration_s,
            lang=lang,
            evidence_context=evidence_context,
            source={
                "source_id": source_id,
                "path": str(Path(path).expanduser().resolve()),
                "content_hash": str(context.fingerprint["content_hash"]),
                "timebase_id": timebase_id,
                "timebase_version": timebase_version,
            },
            diarization_provider=diarization_provider,
        )
        report = quality_mod.gate(quality_checks(artifact))
        if result.status != TranscriptionStatus.SUCCEEDED:
            raise BuildError(result.status.value)
        coverage = tuple(
            CoverageObservation.model_validate(item)
            for item in artifact["coverage_observations"]
        )
        return StageOutcome(
            quality=report,
            coverage=coverage,
            cost_events=(_cost_event(result, invocation_id, context.attempt),),
            checkpoint={
                "audio_s": artifact["coverage"]["audio_s"],
                "attempted_s": artifact["coverage"]["attempted_s"],
                "transcribed_s": artifact["coverage"]["transcribed_s"],
                "backend_fingerprint": artifact["backend_fingerprint"],
                "speaker_status": artifact["speaker_status"],
                "segment_ids": [segment["segment_id"] for segment in artifact["segments"]],
                "words": [
                    {"segment_id": segment["segment_id"], "words": segment["words"]}
                    for segment in artifact["segments"]
                ],
            },
            output=artifact,
        )

    return handle


__all__ = [
    "ARTIFACT",
    "STAGE_NAME",
    "STAGE_VERSION",
    "asr_session_handler",
    "build_artifact",
    "production_artifact",
    "quality_checks",
    "run_asr",
]
