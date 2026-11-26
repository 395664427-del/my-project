"""Seven-item evidence fingerprint and strict inheritance checks (043 T091).

The canonical shape contains exactly seven fingerprint items plus ``source_id``
(ownership metadata, not an eighth item)::

    content_hash / timebase_version / index_version / criteria_version /
    model_profile_id / tool_versions / prompt_version

``index_version`` is a real 004 generation id or a deterministic generation of the
ready catalog stage-key set.  ``none`` means that no index exists; readiness labels
such as ``ready``/``missing`` and unknown generations can never authorize reuse.

The 033 compatibility policy allowed model/prompt changes to reuse evidence with a
label.  043 FR-053/054 deliberately supersedes that policy: **only a complete match
is reusable**.  Every mismatch, unknown item, stale record, withdrawal or missing
approval must reacquire the affected media/model evidence.  Legacy fingerprints are
still accepted as read-only migration input through the alias mapping below; they
are not promoted to a match when any dimension is unverifiable.
"""

from __future__ import annotations

import ast
import hashlib
import json
from collections.abc import Mapping
from typing import Any

CRITERIA_VERSION = "033-criteria@1"
TOOLS_VERSION = "033-tools@1"
PROMPT_VERSION = "synthesize@1"

FINGERPRINT_ITEMS: tuple[str, ...] = (
    "content_hash",
    "timebase_version",
    "index_version",
    "criteria_version",
    "model_profile_id",
    "tool_versions",
    "prompt_version",
)

# Legacy keys remain a read-only migration projection.  When both forms occur (for
# example ``base.update({"model": "new"})``), the explicit legacy value wins so old
# callers cannot accidentally leave a stale canonical value beside their override.
_ALIASES: dict[str, tuple[str, ...]] = {
    "source_id": ("source_id", "video_id"),
    "content_hash": ("content_sha256", "content_hash", "content"),
    "timebase_version": ("timebase", "timebase_version"),
    "index_version": ("index", "index_generation", "index_version"),
    "criteria_version": ("criteria", "criteria_version"),
    "model_profile_id": ("model", "model_profile_id"),
    "tool_versions": ("tools", "tool_versions"),
    "prompt_version": ("prompt", "prompt_version"),
}
_LEGACY_NAME = {
    "content_hash": "content",
    # 033's interval adapter only special-cases the legacy spelling "timebase";
    # the canonical spelling deliberately takes the hard-invalidation/reacquire path.
    "timebase_version": "timebase_version",
    "index_version": "index",
    "criteria_version": "criteria",
    "model_profile_id": "model",
    "tool_versions": "tools",
    "prompt_version": "prompt",
}
_UNKNOWN_TEXT = frozenset({"", "unknown", "null", "none", "unverified", "0"})
_INVALID_GENERATIONS = frozenset({"", "ready", "missing", "unknown", "null", "0"})
_GENERATION_STATUSES = frozenset({"stale", "withdrawn", "retired", "disabled", "deleted"})

# Kept for the 033 interval-invalidation projection.  All seven items now invalidate
# reuse; DEGRADING is intentionally empty rather than silently allowing old answers.
INVALIDATING = tuple(_LEGACY_NAME[item] for item in FINGERPRINT_ITEMS)
DEGRADING: tuple[str, ...] = ()


def _mapping(value: Any) -> dict[str, Any]:
    if value is None:
        return {}
    if hasattr(value, "model_dump"):
        return dict(value.model_dump(mode="python"))
    if isinstance(value, Mapping):
        return dict(value)
    raise TypeError("fingerprint must be a mapping or Fingerprint model")


def _tool_versions(value: Any) -> dict[str, str]:
    if isinstance(value, str) and value.lstrip().startswith("{"):
        try:
            decoded = ast.literal_eval(value)
        except (SyntaxError, ValueError):
            decoded = None
        if isinstance(decoded, Mapping):
            value = decoded
    if isinstance(value, Mapping):
        return {
            str(name): str(version).strip()
            for name, version in sorted(value.items(), key=lambda pair: str(pair[0]))
            if str(name).strip() and version is not None
        }
    if isinstance(value, str) and value.strip():
        text = value.strip()
        parts = [part.strip() for part in text.split(",") if part.strip()]
        parsed: dict[str, str] = {}
        for part in parts:
            if "@" in part:
                name, version = part.rsplit("@", 1)
                if name and version:
                    parsed[name] = part
                    continue
            return {"legacy_tools": text}
        return parsed
    return {}


def canonical(value: Any, *, source_id: str | None = None) -> dict[str, Any]:
    """Normalize legacy/canonical input without inventing unknown dimensions.

    Missing values stay ``None`` (or an empty tool mapping).  Use
    :func:`unknown_items` or :func:`compare` before allowing reuse; two equally
    incomplete dictionaries are not a fingerprint match.
    """
    raw = _mapping(value)
    result: dict[str, Any] = {}
    for item in ("source_id", *FINGERPRINT_ITEMS):
        selected = next((raw[name] for name in _ALIASES[item] if name in raw), None)
        if item == "tool_versions":
            result[item] = _tool_versions(selected)
        elif selected is None:
            result[item] = None
        else:
            result[item] = str(selected).strip()
    if source_id is not None:
        result["source_id"] = str(source_id).strip()
    return result


def _unknown_text(value: Any) -> bool:
    return not isinstance(value, str) or value.strip().lower() in _UNKNOWN_TEXT


def unknown_items(value: Any) -> tuple[str, ...]:
    """Return items that cannot prove reuse, including readiness-only generations."""
    current = canonical(value)
    unknown: list[str] = []
    for item in FINGERPRINT_ITEMS:
        candidate = current.get(item)
        if item == "tool_versions":
            if not candidate or any(_unknown_text(version) for version in candidate.values()):
                unknown.append(item)
        elif item == "index_version":
            if not isinstance(candidate, str) or candidate.strip().lower() in _INVALID_GENERATIONS:
                unknown.append(item)
        elif item == "content_hash" and (
            _unknown_text(candidate) or not isinstance(candidate, str) or len(candidate) < 8
        ):
            unknown.append(item)
        elif _unknown_text(candidate):
            unknown.append(item)
    return tuple(unknown)


def fingerprint_changes(previous: Any, current: Any) -> tuple[str, ...]:
    """Return all seven item-level differences, without legacy degradation rules."""
    before = canonical(previous)
    after = canonical(current)
    return tuple(item for item in FINGERPRINT_ITEMS if before.get(item) != after.get(item))


def _generation_text(value: Any) -> str:
    if isinstance(value, Mapping):
        status = str(value.get("status") or "").strip().lower()
        if value.get("withdrawn") or status in _GENERATION_STATUSES:
            return "unknown"
        value = (
            value.get("id") or value.get("generation_id") or value.get("index_generation")
            or value.get("index_version") or value.get("generation")
        )
    elif not isinstance(value, (str, int)):
        for name in ("id", "generation_id", "index_generation", "index_version", "generation"):
            candidate = getattr(value, name, None)
            if candidate is not None:
                value = candidate
                break
    text = str(value or "").strip()
    if not text or text.lower() in _INVALID_GENERATIONS or text.lower() == "none":
        return "unknown"
    return text


def stable_stage_generation(stage_keys: Any) -> str:
    """Hash the actual ready stage keys; checkpoint revisions are not generations.

    ``stage_keys`` may be a stage mapping, a ``CatalogDoc``, or a ``CatalogStore``.
    Non-ready records are excluded.  An empty ready set returns the explicit ``none``.
    """
    source = stage_keys
    if hasattr(source, "load") and callable(source.load):
        source = source.load()
    if hasattr(source, "stages"):
        source = source.stages
    elif isinstance(source, Mapping) and isinstance(source.get("stages"), Mapping):
        source = source["stages"]
    if source is None:
        return "none"
    if isinstance(source, Mapping):
        entries = list(source.items())
    else:
        entries = list(enumerate(source))
    ready: dict[str, dict[str, str]] = {}
    for raw_name, record in entries:
        name = str(raw_name)
        if name == "session.build":
            continue
        if isinstance(record, str):
            status, key, version = "ready", record, ""
        elif isinstance(record, Mapping):
            raw_status = record.get("status") or "ready"
            status = str(getattr(raw_status, "value", raw_status))
            key = str(record.get("key") or "").strip()
            version = str(record.get("version") or "")
        else:
            raw_status = getattr(record, "status", "ready")
            status = str(getattr(raw_status, "value", raw_status))
            key = str(getattr(record, "key", "") or "").strip()
            version = str(getattr(record, "version", "") or "")
        if status.lower() == "ready" and key:
            stage_name = str(getattr(record, "stage", name) if not isinstance(record, str) else name)
            if stage_name != "session.build":
                ready[stage_name] = {"key": key, "version": version}
    if not ready:
        return "none"
    payload = json.dumps(ready, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return "catalog:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]


def resolve_index_generation(
    *,
    has_index: bool = False,
    generation_provider: Any = None,
    stage_keys: Any = None,
    index_generation: Any = None,
) -> str:
    """Resolve a real generation, or ``unknown`` when it cannot be verified.

    A supplied 004 provider takes precedence over the stable stage-key fallback.
    Provider failure/invalid output is explicit ``unknown`` and is never hidden by a
    constant generation number.
    """
    if index_generation is not None:
        return _generation_text(index_generation)
    if generation_provider is not None:
        try:
            supplied = generation_provider() if callable(generation_provider) else generation_provider
        except Exception:  # noqa: BLE001 - unavailable generation must fail closed
            return "unknown"
        return _generation_text(supplied)
    if stage_keys is not None:
        try:
            return stable_stage_generation(stage_keys)
        except (OSError, TypeError, ValueError):
            return "unknown"
    return "unknown" if has_index else "none"


def build(
    *,
    video: dict[str, Any],
    has_index: bool = False,
    model: str,
    criteria: str = CRITERIA_VERSION,
    tools: Any = TOOLS_VERSION,
    prompt: str = PROMPT_VERSION,
    timebase_version: str | None = None,
    generation_provider: Any = None,
    stage_keys: Any = None,
    index_generation: Any = None,
) -> dict[str, Any]:
    """Build the canonical seven-item fingerprint with a real index generation."""
    video = dict(video or {})
    duration = float(video.get("duration_s") or 0.0)
    fps = float(video.get("fps") or 0.0)
    nested_timebase = video.get("time_base") or video.get("timebase") or {}
    measured_timebase = (
        timebase_version or video.get("timebase_version")
        or (nested_timebase.get("timebase_version") if isinstance(nested_timebase, Mapping) else None)
        or (nested_timebase.get("version") if isinstance(nested_timebase, Mapping) else None)
    )
    if not measured_timebase:
        # Container duration/fps is a legacy projection, not a measured PTS timebase.
        measured_timebase = f"legacy-unverified:{duration:.3f}@{fps:.3f}"
    content = video.get("content_hash") or video.get("sha256") or "unknown"
    generation = resolve_index_generation(
        has_index=has_index,
        generation_provider=generation_provider,
        stage_keys=stage_keys,
        index_generation=index_generation,
    )
    return canonical({
        "source_id": video.get("source_id") or video.get("id") or video.get("video_id") or "unknown",
        "content_hash": content,
        "timebase_version": measured_timebase,
        "index_version": generation,
        "criteria_version": criteria,
        "model_profile_id": model or "unknown",
        "tool_versions": tools,
        "prompt_version": prompt,
    })


def legacy(value: Any) -> dict[str, Any]:
    """Read-only 033 projection for old ledgers; not a separate cache fingerprint."""
    current = canonical(value)
    return {
        "content_sha256": current["content_hash"] or "",
        "timebase": current["timebase_version"] or "",
        "index": current["index_version"] or "unknown",
        "criteria": current["criteria_version"] or "",
        "model": current["model_profile_id"] or "",
        "tools": current["tool_versions"],
        "prompt": current["prompt_version"] or "",
    }


def _result(
    *,
    status: str,
    code: str,
    invalidated: list[str],
    changed_items: tuple[str, ...] = (),
    unknown_items: tuple[str, ...] = (),
    reason_zh: str = "",
    reason_en: str = "",
) -> dict[str, Any]:
    reusable = status == "match"
    defaults = {
        "match": (
            "七项账本指纹完整匹配，可复用上一轮证据。",
            "All seven fingerprint items match; previous evidence can be reused.",
        ),
        "no_fingerprint": (
            "上一轮或当前账本没有完整指纹，无法校验，必须重新取证。",
            "A complete fingerprint is unavailable; evidence must be reacquired.",
        ),
        "content_changed": (
            "视频内容哈希变化，旧账本全部作废，旧证据必须重新取证。",
            "The content hash changed; old evidence is invalid and must be reacquired.",
        ),
        "content_unknown": (
            "视频内容哈希缺失，无法证明同一素材，必须重新取证。",
            "The content hash is unknown; media sameness cannot authorize reuse.",
        ),
    }
    if code in defaults:
        reason_zh, reason_en = defaults[code]
    elif not reason_zh:
        reason_zh = f"指纹不匹配或已过期（{code}）；必须重新取证，不得复用旧结果。"
        reason_en = f"Fingerprint mismatch/staleness ({code}); reacquisition is required."
    return {
        "ok": reusable,
        "reusable": reusable,
        "status": status,
        "reason_code": code,
        "invalidated": list(invalidated),
        # 043 has no reuse-with-label path.  Keep the old field as an empty projection.
        "degraded": [],
        "changed_items": list(changed_items),
        "unknown_items": list(unknown_items),
        "reason_zh": reason_zh,
        "reason_en": reason_en,
    }


def compare(prev: Any, cur: Any) -> dict[str, Any]:
    """Strict inheritance gate: only seven known, equal items authorize reuse."""
    try:
        previous_raw = _mapping(prev)
        current_raw = _mapping(cur)
    except TypeError:
        previous_raw, current_raw = {}, {}
    if not previous_raw or not current_raw:
        return _result(
            status="stale",
            code="no_fingerprint",
            invalidated=[_LEGACY_NAME[item] for item in FINGERPRINT_ITEMS],
        )
    changed = fingerprint_changes(previous_raw, current_raw)
    unknown = tuple(dict.fromkeys((*unknown_items(previous_raw), *unknown_items(current_raw))))
    if "content_hash" in changed:
        return _result(
            status="mismatch", code="content_changed", invalidated=["content"],
            changed_items=changed, unknown_items=unknown,
        )
    if "content_hash" in unknown:
        return _result(
            status="stale", code="content_unknown", invalidated=["content"],
            changed_items=changed, unknown_items=unknown,
        )
    affected = tuple(dict.fromkeys((*changed, *unknown)))
    if affected:
        invalidated = [_LEGACY_NAME[item] for item in FINGERPRINT_ITEMS if item in affected]
        if unknown:
            code = "fingerprint_unknown:" + ",".join(unknown)
        else:
            code = "invalidated:" + ",".join(invalidated)
        return _result(
            status="stale", code=code, invalidated=invalidated,
            changed_items=changed, unknown_items=unknown,
        )
    return _result(status="match", code="match", invalidated=[])


__all__ = [
    "CRITERIA_VERSION",
    "DEGRADING",
    "FINGERPRINT_ITEMS",
    "INVALIDATING",
    "PROMPT_VERSION",
    "TOOLS_VERSION",
    "build",
    "canonical",
    "compare",
    "fingerprint_changes",
    "legacy",
    "resolve_index_generation",
    "stable_stage_generation",
    "unknown_items",
]
