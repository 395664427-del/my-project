"""Read-only speech search over accepted catalog transcripts.

The production backend reads ``asr`` artifacts; it never transcribes, downloads
weights, mutates the catalog or calls a paid service.  Legacy injected search
backends remain supported.  Empty hits are scoped to accepted complete
word-timed transcripts and are never evidence that speech was absent.
"""
from __future__ import annotations

import importlib
import os
from pathlib import Path
from typing import Any, Callable

from ...i18n.strings import STRINGS

SpeechBackend = Callable[..., dict[str, Any]]
_BACKEND: SpeechBackend | None = None


class SpeechCatalogUnavailable(RuntimeError):
    """A configured catalog exists only as an explicit capability/failure gap."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


def register_backend(fn: SpeechBackend | None) -> None:
    """Register/clear a legacy search backend (test and host integration)."""
    global _BACKEND
    _BACKEND = fn


def _load_from_env() -> tuple[SpeechBackend | None, str]:
    raw = os.environ.get("PANOPTES_SPEECH_BACKEND", "").strip()
    if not raw:
        return None, "未配置 PANOPTES_SPEECH_BACKEND；可显式选择 catalog 只读目录后端"
    if raw in {"catalog", "catalog_asr", "panoptes.catalog.asr"}:
        return search, ""
    module_name, _, attr = raw.partition(":")
    attr = attr or "search"
    try:
        module = importlib.import_module(module_name)
        fn = getattr(module, attr)
    except (ImportError, AttributeError) as exc:
        return None, f"语音后端加载失败：{type(exc).__name__}"
    if not callable(fn):
        return None, "语音后端不是可调用对象"
    return fn, ""


def load_backend() -> tuple[SpeechBackend | None, str]:
    """Load an explicitly configured read-only backend, never an implicit ASR run."""
    if _BACKEND is not None:
        return _BACKEND, ""
    return _load_from_env()


def _note() -> dict[str, str]:
    zh, en = STRINGS["audio.search.scope"]
    return {"zh": zh, "en": en}


def _empty(status: str, code: str, **extra: Any) -> dict[str, Any]:
    from .asr import state_payload

    state = {
        "no_audio_track": "no_audio_track",
        "no_speech": "no_speech",
        "backend_missing": "backend_missing",
        "transcription_failed": "transcription_failed",
    }.get(status)
    reason = state_payload(state)["reason"] if state else {
        "code": code,
        "zh": "语音目录未就绪或不可读；未检索到证据，不等于没有相关语音。",
        "en": "The speech catalog is not ready or readable; no evidence was searched, which is not evidence of absent speech.",
    }
    reason = dict(reason) | {"code": code}
    return {
        "status": status,
        "reason_code": code,
        "reason": reason,
        "hits": [],
        "hit_count": 0,
        "complete": False,
        "coverage": "unavailable",
        "coverage_scope": "unavailable",
        "negative_allowed": False,
        "note": _note(),
        **extra,
    }


def _candidate_roots(root: Path) -> list[Path]:
    if (root / "artifacts" / "asr.json").is_file():
        return [root]
    if not root.is_dir():
        return []
    return sorted(
        (item for item in root.iterdir() if item.is_dir() and (item / "artifacts" / "asr.json").is_file()),
        key=lambda item: item.name,
    )


def _matches_source(
    artifact: dict[str, Any],
    path: str | Path | None,
    *,
    tenant_id: str,
    user_id: str,
) -> bool:
    source = artifact.get("source") or {}
    if str(source.get("tenant_id") or "local") != str(tenant_id):
        return False
    if str(source.get("user_id") or "local") != str(user_id):
        return False
    if path is None or not str(path):
        return True
    recorded = str(source.get("path") or "")
    if not recorded:
        return False
    try:
        return Path(recorded).expanduser().resolve() == Path(path).expanduser().resolve()
    except (OSError, RuntimeError):
        return False


def search_catalog(
    *,
    root: str | Path,
    path: str | Path | None,
    span: dict[str, float],
    query: str,
    max_hits: int = 5,
    tenant_id: str = "local",
    user_id: str = "local",
) -> dict[str, Any]:
    """Search only ready, source-matched, complete ASR catalog artifacts."""
    needle = str(query or "").strip().casefold()
    if not needle:
        raise ValueError("query_required")
    if isinstance(max_hits, bool) or not 1 <= int(max_hits) <= 100:
        raise ValueError("max_hits must be between 1 and 100")
    start = float(span.get("t_start") or 0.0)
    end = float(span.get("t_end") or 0.0)
    if end <= start:
        raise ValueError("span must be non-empty and ordered")
    catalog_root = Path(root).expanduser()
    candidates = _candidate_roots(catalog_root)
    matched: list[tuple[Path, dict[str, Any], dict[str, Any]]] = []
    failures: list[dict[str, Any]] = []
    for candidate in candidates:
        try:
            from ...catalog.artifacts import ArtifactStore
            from ...catalog.store import CatalogStore

            artifact = ArtifactStore(candidate).payload("asr") or {}
            record = CatalogStore(candidate, video_id=candidate.name).stage("asr")
        except Exception:
            failures.append(_empty("transcription_failed", "asr_catalog_corrupt"))
            continue
        if not _matches_source(artifact, path, tenant_id=tenant_id, user_id=user_id):
            continue
        status = str(getattr(getattr(record, "status", None), "value", "") or "missing")
        if status != "ready":
            failures.append(_empty(
                str(artifact.get("status") or "backend_missing"),
                str(artifact.get("reason", {}).get("code") or "asr_catalog_not_ready"),
                catalog_status=status,
            ))
            continue
        matched.append((candidate, artifact, record.meta))
    if not matched:
        if len(failures) == 1:
            return failures[0]
        return _empty(
            "backend_missing",
            "asr_catalog_missing" if not failures else "asr_catalog_not_ready",
            catalog_candidates=len(candidates),
        )
    if path is None and len(matched) != 1:
        return _empty("backend_missing", "asr_catalog_source_required", catalog_candidates=len(matched))

    _candidate, artifact, _meta = matched[0]
    if artifact.get("status") != "succeeded" or not (artifact.get("coverage") or {}).get("complete"):
        return _empty(
            str(artifact.get("status") or "transcription_failed"),
            str((artifact.get("reason") or {}).get("code") or "asr_transcript_incomplete"),
        )
    hits: list[dict[str, Any]] = []
    for segment in artifact.get("segments") or []:
        seg_start = float(segment.get("t_start") or 0.0)
        seg_end = float(segment.get("t_end") or 0.0)
        if seg_end <= start or seg_start >= end:
            continue
        text = str(segment.get("text") or "")
        if needle not in text.casefold():
            continue
        hits.append({
            "segment_id": str(segment.get("segment_id") or ""),
            "t_start": seg_start,
            "t_end": seg_end,
            "text": text,
            "score": None,
            "match_method": "casefold_substring@1",
            "speaker": str(segment.get("speaker") or "unknown"),
            "speaker_status": str(artifact.get("speaker_status") or "unknown"),
            "speaker_candidates": list(segment.get("speaker_candidates") or []),
            "words": list(segment.get("words") or []),
        })
        if len(hits) >= int(max_hits):
            break
    return {
        "status": "succeeded",
        "reason_code": "speech_search_completed",
        "reason": _note(),
        "hits": hits,
        "hit_count": len(hits),
        "complete": True,
        "coverage": "accepted_transcribed_speech_only",
        "coverage_scope": "accepted_transcribed_speech_only",
        "negative_allowed": False,
        "method": "catalog.asr.casefold_substring@1",
        "backend_fingerprint": artifact.get("backend_fingerprint"),
        "speaker": str(artifact.get("speaker") or "unknown"),
        "speaker_status": str(artifact.get("speaker_status") or "unknown"),
        "speech_coverage": artifact.get("coverage"),
        "cost": artifact.get("cost"),
        "query": query,
        "max_hits": int(max_hits),
        "note": _note(),
    }


def search(*, path: str | Path | None, span: dict[str, float], query: str,
           max_hits: int) -> dict[str, Any]:
    """Configured production callable used by ``RealPorts.search_speech``."""
    configured = os.environ.get("PANOPTES_SPEECH_CATALOG_ROOT", "").strip()
    if configured:
        root = Path(configured)
    else:
        root = Path(os.environ.get("PANOPTES_VAR_DIR", "var")) / "catalog"
    tenant_id = os.environ.get("PANOPTES_SPEECH_TENANT_ID", "").strip()
    user_id = os.environ.get("PANOPTES_SPEECH_USER_ID", "").strip()
    if not tenant_id or not user_id:
        # The legacy RealPorts signature has no owner arguments.  Fail closed
        # rather than searching a process-wide catalog across tenant boundaries.
        raise SpeechCatalogUnavailable("asr_catalog_owner_required")
    result = search_catalog(
        root=root,
        path=path,
        span=span,
        query=query,
        max_hits=max_hits,
        tenant_id=tenant_id,
        user_id=user_id,
    )
    if result["status"] != "succeeded":
        raise SpeechCatalogUnavailable(str(result["reason_code"]))
    return result


def catalog_backend(
    root: str | Path,
    *,
    tenant_id: str = "local",
    user_id: str = "local",
) -> SpeechBackend:
    """Bind one authorized tenant/user catalog root for RealPorts injection."""
    def bound(*, path: str | Path | None, span: dict[str, float], query: str,
              max_hits: int) -> dict[str, Any]:
        result = search_catalog(
            root=root,
            path=path,
            span=span,
            query=query,
            max_hits=max_hits,
            tenant_id=tenant_id,
            user_id=user_id,
        )
        if result["status"] != "succeeded":
            raise SpeechCatalogUnavailable(str(result["reason_code"]))
        return result

    return bound


__all__ = [
    "SpeechBackend",
    "SpeechCatalogUnavailable",
    "catalog_backend",
    "load_backend",
    "register_backend",
    "search",
    "search_catalog",
]
