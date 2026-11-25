"""Content-addressed frame and derived-artifact cache (043 T091/T100).

One key format covers frames, detection, tracking, OCR, ASR, vectors and semantic
artifacts.  Every key binds the complete seven-item fingerprint plus the artifact
kind and all acquisition parameters.  File identity is the actual SHA-256 of its
bytes; path/size/mtime remain diagnostic metadata only.

Reuse is deliberately strict:

* only ``status=match``, approved, non-withdrawn entries with seven known matching
  fingerprint items are hits;
* mismatch, stale, legacy/no-fingerprint, unknown generation and guard failures all
  invoke the producer again;
* a hit returns the payload without invoking media or model computation;
* unknown payload values (including unmetered cost dimensions) round-trip as
  ``None``/``unknown`` and are never coerced to zero.

Version-1 files are preserved for explicit read-only migration via
:func:`read_legacy`.  Version-2 entries live below ``v2/`` so reacquisition never
overwrites the old bytes.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import tempfile
from collections import OrderedDict
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from panoptes.agent.loop import fingerprint as fp

CACHE_VERSION = "frame-cache@2"
CACHE_LAYOUT = "v2"
ARTIFACT_FAMILIES: tuple[str, ...] = (
    "frames", "detection", "tracking", "ocr", "asr", "vector", "semantic", "darkroom",
)
_FAMILY_ALIASES = {
    "frames.extract": "frames",
    "frames.step": "frames",
    "roi_focus": "frames",
    "frame": "frames",
    "detect": "detection",
    "track": "tracking",
    "embed": "vector",
    "embedding": "vector",
    "semantic_judgement": "semantic",
    "darkroom.enhance": "darkroom",
    "darkroom.phys": "darkroom",
    "darkroom.neural": "darkroom",
}
_KEY_CONTEXTS: OrderedDict[str, dict[str, Any]] = OrderedDict()
_MAX_KEY_CONTEXTS = 4096

# 059 T004：帧/暗房取数参数白名单键与默认隔离规则（防正反序/步进/增强方式串缓存）
_INSPECTION_PARAM_KEYS: tuple[str, ...] = (
    "order",
    "frame_step",
    "adaptive_dedup",
    "target_handle",
    "box_hash",
    "enhance",
    "darkroom_version",
)


def inspection_cache_params(
    *,
    order: str = "forward",
    frame_step: int = 0,
    adaptive_dedup: bool = False,
    target_handle: str = "",
    box_hash: str = "",
    enhance: str = "none",
    darkroom_version: str = "",
    extra: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """构造带完整 059 隔离维度的缓存参数字典（供抽帧、跟随缩放与暗房复用）。"""
    out: dict[str, Any] = dict(extra or {})
    out.update({
        "order": str(order or "forward").strip().lower() or "forward",
        "frame_step": max(0, int(frame_step or 0)),
        "adaptive_dedup": bool(adaptive_dedup),
        "target_handle": str(target_handle or "").strip(),
        "box_hash": str(box_hash or "").strip(),
        "enhance": str(enhance or "none").strip().lower() or "none",
        "darkroom_version": str(darkroom_version or "").strip(),
    })
    return out


def enabled() -> bool:
    return os.environ.get("PANOPTES_FRAME_CACHE", "1").strip() not in ("0", "false", "False")


def cache_root() -> Path:
    override = os.environ.get("PANOPTES_FRAME_CACHE_DIR", "").strip()
    if override:
        return Path(override)
    var_dir = os.environ.get("PANOPTES_VAR_DIR", "var")
    return Path(var_dir) / "cache" / "frames"


def artifact_family(kind: str) -> str:
    text = str(kind or "").strip()
    return _FAMILY_ALIASES.get(text, text)


def file_fingerprint(path: str | Path) -> dict[str, Any]:
    """Return path diagnostics and a real streaming SHA-256 of the file bytes."""
    p = Path(path)
    size: int | None = None
    mtime_ns: int | None = None
    digest = hashlib.sha256()
    hash_status = "unknown"
    try:
        st = p.stat()
        size = int(st.st_size)
        mtime_ns = int(st.st_mtime_ns)
        with p.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        hash_status = "sha256"
    except OSError:
        # Do not convert an unreadable/missing file into hash zero or an empty-file
        # hash.  A supplied logical content id can still be used by make_key().
        digest = None
    content = digest.hexdigest() if digest is not None else ""
    try:
        resolved = str(p.resolve())
    except OSError:
        resolved = str(p)
    return {
        "path": resolved,
        "size": size,
        "mtime_ns": mtime_ns,
        "content_hash": content,
        "content_sha256": content,
        "hash_status": hash_status,
    }


def _json_params(params: Mapping[str, Any] | None) -> dict[str, Any]:
    raw_in = dict(params or {})
    # 若调用方传入任意 059 侦查参数，补全标准隔离键（保持纯旧帧参数调用哈希兼容）
    if any(k in raw_in for k in _INSPECTION_PARAM_KEYS):
        raw_in.setdefault("order", "forward")
        raw_in.setdefault("frame_step", 0)
        raw_in.setdefault("adaptive_dedup", False)
        raw_in.setdefault("target_handle", "")
        raw_in.setdefault("box_hash", "")
        raw_in.setdefault("enhance", "none")
        raw_in.setdefault("darkroom_version", "")
    raw = json.dumps(
        raw_in, ensure_ascii=False, sort_keys=True,
        separators=(",", ":"), allow_nan=False, default=str,
    )
    return json.loads(raw)


def _tool_versions_for_params(kind: str, family: str, params: Mapping[str, Any]) -> dict[str, str]:
    explicit = params.get("tool_versions")
    if isinstance(explicit, Mapping) and explicit:
        return {str(k): str(v) for k, v in explicit.items()}
    versions = {str(kind): CACHE_VERSION}
    enhance = str(params.get("enhance") or "none").strip().lower()
    darkroom_ver = str(params.get("darkroom_version") or "").strip()
    if family == "darkroom" or enhance not in ("", "none") or darkroom_ver:
        versions["darkroom"] = darkroom_ver or f"darkroom:{enhance or 'none'}@1"
    if str(params.get("order") or "forward").strip().lower() == "reverse":
        versions["reverse_order"] = "rev@1"
    if int(params.get("frame_step") or 0) > 0:
        versions["frame_step"] = f"step@{int(params.get('frame_step') or 0)}"
    return versions


def _local_generation(video_hash: str, kind: str, params: Mapping[str, Any]) -> str:
    """Stable stage-key generation for standalone artifacts without an index provider."""
    stage_payload = {
        "content_hash": video_hash or "unknown",
        "kind": kind,
        "params": _json_params(params),
        "tool_version": CACHE_VERSION,
    }
    raw = json.dumps(stage_payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    stage_key = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]
    return fp.stable_stage_generation({
        kind: {"status": "ready", "key": stage_key, "version": CACHE_VERSION},
    })


def _default_fingerprint(
    video: str | Path,
    *,
    kind: str,
    params: Mapping[str, Any],
    generation_provider: Any,
    stage_keys: Any,
    file_info: Mapping[str, Any],
) -> dict[str, Any]:
    family = artifact_family(kind)
    has_index = bool(params.get("has_index", False))
    if generation_provider is not None or stage_keys is not None or has_index:
        generation = fp.resolve_index_generation(
            has_index=has_index,
            generation_provider=generation_provider,
            stage_keys=stage_keys,
        )
    else:
        generation = _local_generation(file_info["content_hash"], kind, params)
    frame_only = family == "frames"
    phys_darkroom = family == "darkroom" and str(params.get("enhance") or "physical").strip().lower() != "neural"
    pure_pixel = frame_only or phys_darkroom
    tool_versions = _tool_versions_for_params(kind, family, params)
    return fp.canonical({
        "source_id": str(params.get("source_id") or file_info["path"]),
        "content_hash": file_info["content_hash"] or "unknown",
        "timebase_version": params.get("timebase_version") or "unverified@1",
        "index_version": generation,
        "criteria_version": params.get("criteria_version") or (
            "pixel-params@1" if pure_pixel else "unknown"
        ),
        "model_profile_id": params.get("model_profile_id") or (
            "not-applicable@1" if pure_pixel else "unknown"
        ),
        "tool_versions": tool_versions,
        "prompt_version": params.get("prompt_version") or (
            "not-applicable@1" if pure_pixel else "unknown"
        ),
    })


def _key_payload(kind: str, params: Mapping[str, Any], fingerprint: Any) -> dict[str, Any]:
    return {
        "v": CACHE_VERSION,
        "kind": str(kind),
        "family": artifact_family(kind),
        "params": _json_params(params),
        "fingerprint": fp.canonical(fingerprint),
    }


def _digest_payload(payload: Mapping[str, Any]) -> str:
    raw = json.dumps(
        payload, sort_keys=True, ensure_ascii=False,
        separators=(",", ":"), allow_nan=False, default=str,
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def _remember_key(key: str, context: Mapping[str, Any]) -> None:
    _KEY_CONTEXTS[key] = copy.deepcopy(dict(context))
    _KEY_CONTEXTS.move_to_end(key)
    while len(_KEY_CONTEXTS) > _MAX_KEY_CONTEXTS:
        _KEY_CONTEXTS.popitem(last=False)


def make_key(
    video: str | Path,
    *,
    kind: str,
    params: dict[str, Any],
    fingerprint: Mapping[str, Any] | Any | None = None,
    generation_provider: Any = None,
    stage_keys: Any = None,
) -> str:
    """Build a seven-fingerprint artifact key.

    Existing frame callers may omit ``fingerprint``: their generation is then derived
    from the stable local extraction stage key.  Detection/tracking/OCR/ASR/vector/
    semantic callers should supply their actual model/criteria/prompt fingerprint;
    otherwise those dimensions remain unknown and strict reuse stays closed.
    """
    if not str(kind or "").strip():
        raise ValueError("kind is required")
    normalized_params = _json_params(params)
    file_info = file_fingerprint(video)
    current = (
        _default_fingerprint(
            video, kind=kind, params=normalized_params,
            generation_provider=generation_provider, stage_keys=stage_keys,
            file_info=file_info,
        )
        if fingerprint is None else fp.canonical(fingerprint)
    )
    actual_hash = str(file_info["content_hash"] or "")
    if actual_hash:
        # The bytes are authoritative.  A stale supplied content id cannot pin new
        # pixels to an old cache key; compare() still reports the caller's mismatch.
        current["content_hash"] = actual_hash
    elif not current.get("content_hash"):
        current["content_hash"] = "unknown"
    if not current.get("source_id"):
        current["source_id"] = str(video)
    key = _digest_payload(_key_payload(kind, normalized_params, current))
    _remember_key(key, {
        "video": str(video),
        "kind": str(kind),
        "params": normalized_params,
        "fingerprint": current,
    })
    return key


def child_fingerprint(
    *,
    source_id: str,
    content_hash: str,
    timebase_version: str,
    kind: str = "frames.extract",
    params: Mapping[str, Any] | None = None,
    model_profile_id: str | None = None,
    criteria_version: str | None = None,
    prompt_version: str | None = None,
    index_version: Any = None,
    tool_versions: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """055 T028（R9）：子勘查获取产物的**显式七项指纹**构造器。

    子勘查调 ``make_key`` 必须显式携带 ``timebase_version/model_profile_id/
    criteria_version/prompt_version``，否则 unknown 维度永不命中、N 源=N 倍
    解码/检测成本。本构造器把七项一次性摆明：

    * ``timebase_version`` 由调用方显式传入（源实测时基；缺省 ``unverified@1``
      是诚实声明，不是已校准）；
    * 纯帧家族（frames）的 model/criteria/prompt 默认与 ``make_key`` 的帧-only
      语义一致（``not-applicable@1``/``pixel-params@1``，纯解码零模型）；
    * 非帧家族缺省保持 ``unknown`` —— 严格复用关闭，绝不伪造已知；
    * ``index_version`` 缺省按 ``make_key`` 同式本地派生（content_hash+kind+params），
      有索引提供方时应显式传入真实代际。

    返回 ``fp.canonical`` 规整后的七项 dict，可直接作 ``make_key(fingerprint=…)``
    与 ``lookup(fingerprint=…)`` 的入参。跨问题零重算冷建档复用属 047，不在此宣称。
    """
    if not str(kind or "").strip():
        raise ValueError("kind is required")
    family = artifact_family(kind)
    frame_only = family == "frames"
    normalized_params = _json_params(params)
    generation = (
        index_version if index_version is not None
        else _local_generation(str(content_hash or "unknown"), kind, normalized_params)
    )
    return fp.canonical({
        "source_id": str(source_id or ""),
        "content_hash": str(content_hash or "unknown"),
        "timebase_version": str(timebase_version or "unverified@1"),
        "index_version": generation,
        "criteria_version": criteria_version or ("pixel-params@1" if frame_only else "unknown"),
        "model_profile_id": model_profile_id or ("not-applicable@1" if frame_only else "unknown"),
        "tool_versions": dict(tool_versions) if tool_versions else {kind: CACHE_VERSION},
        "prompt_version": prompt_version or ("not-applicable@1" if frame_only else "unknown"),
    })


def lookup_declaration(key: str, *, fingerprint: Any) -> dict[str, Any]:
    """055 T028：CacheLookup 命中/未命中的**可审计声明**（落 041 trace/ChildRun）。

    只含判定与指纹元数据，**不含 payload**（帧 base64 不得进轨迹）。
    复用唯一判据仍是 ``status=match`` + ``reason_code=fingerprint_match`` +
    ``changed_items=[]``；未知维度单列，不以 0/空冒充已知。
    """
    decision = lookup(key, fingerprint=fingerprint)
    canonical = fp.canonical(fingerprint)
    unknown = list(fp.unknown_items(canonical))
    if decision.reusable:
        zh = "帧缓存复用命中：七项指纹一致（match/fingerprint_match），本轮未重解码。"
        en = ("Frame cache reuse hit: seven-item fingerprint match (match/fingerprint_match); "
              "no re-decode this run.")
    elif decision.status == "miss":
        zh = "帧缓存未命中：没有既有产物，需重新获取（不伪造复用声明）。"
        en = "Frame cache miss: no existing artifact; reacquisition required (no fabricated reuse claim)."
    else:
        zh = f"帧缓存不可复用（{decision.reason_code}）：指纹/守卫未过，需重新获取。"
        en = (f"Frame cache not reusable ({decision.reason_code}): fingerprint/guard failed; "
              "reacquisition required.")
    return {
        "key": str(key),
        "status": decision.status,
        "reason_code": decision.reason_code,
        "changed_items": list(decision.changed_items),
        "reusable": decision.reusable,
        "unknown_items": unknown,
        "fingerprint": canonical,
        "declaration_zh": zh,
        "declaration_en": en,
    }


def _path_for(key: str) -> Path:
    return cache_root() / CACHE_LAYOUT / key[:2] / f"{key}.json"


def _legacy_path_for(key: str) -> Path:
    return cache_root() / key[:2] / f"{key}.json"


def _read(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def read_legacy(key: str) -> dict[str, Any] | None:
    """Read a pre-v2 entry for migration only; this API can never produce a hit."""
    return _read(_legacy_path_for(key))


@dataclass(frozen=True)
class CacheLookup:
    status: str
    reason_code: str
    payload: dict[str, Any] | None = None
    changed_items: tuple[str, ...] = ()

    @property
    def reusable(self) -> bool:
        return self.status == "match"

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "reason_code": self.reason_code,
            "payload": copy.deepcopy(self.payload),
            "changed_items": list(self.changed_items),
            "reusable": self.reusable,
        }


def _guard(data: Mapping[str, Any]) -> tuple[str, str | None, bool, Any]:
    payload = data.get("payload")
    payload_mapping = payload if isinstance(payload, Mapping) else {}
    provenance = data.get("provenance") if isinstance(data.get("provenance"), Mapping) else {}
    payload_provenance = (
        payload_mapping.get("provenance")
        if isinstance(payload_mapping.get("provenance"), Mapping) else {}
    )
    withdrawn = (
        bool(data.get("withdrawn")) or bool(provenance.get("withdrawn"))
        or bool(payload_mapping.get("withdrawn")) or bool(payload_provenance.get("withdrawn"))
    )
    approval = data.get("approval_status")
    if approval is None:
        approval = provenance.get("approval_status")
    if approval is None:
        approval = payload_mapping.get("approval_status", payload_provenance.get("approval_status"))
    status = data.get("status", payload_mapping.get("status"))
    return str(status or ""), approval, withdrawn, payload


def _key_integrity_ok(key: str, data: Mapping[str, Any], stored_fp: Mapping[str, Any]) -> bool:
    kind = data.get("kind")
    params = data.get("params")
    if not kind or not isinstance(params, Mapping):
        # Manually imported v2 entries can lack key provenance; full comparison still
        # applies, but no hash consistency claim is invented for them.
        return True
    expected = _digest_payload(_key_payload(str(kind), params, stored_fp))
    return expected == key


def lookup(key: str, *, fingerprint: Any) -> CacheLookup:
    """Evaluate reuse guards without invoking the producer."""
    if not enabled():
        return CacheLookup("miss", "cache_disabled")
    data = _read(_path_for(key))
    if data is None:
        if _legacy_path_for(key).is_file():
            return CacheLookup("stale", "legacy_cache_read_only")
        return CacheLookup("miss", "cache_miss")
    if str(data.get("v") or "") != CACHE_VERSION:
        return CacheLookup("stale", "legacy_cache_read_only")
    status, approval, withdrawn, payload = _guard(data)
    if withdrawn:
        return CacheLookup("stale", "cache_withdrawn")
    stored = data.get("fingerprint")
    if not isinstance(stored, Mapping) or not stored:
        return CacheLookup("stale", "fingerprint_missing")
    if status != "match":
        return CacheLookup("stale", "evidence_unit_stale")
    if approval != "approved":
        return CacheLookup("stale", "memory_not_approved")
    comparison = fp.compare(dict(stored), dict(fp.canonical(fingerprint)))
    if not comparison["reusable"]:
        changed = tuple(dict.fromkeys([
            *comparison.get("changed_items", []),
            *comparison.get("unknown_items", []),
        ]))
        return CacheLookup(
            str(comparison.get("status") or "stale"),
            str(comparison.get("reason_code") or "fingerprint_changed"),
            changed_items=changed,
        )
    if not _key_integrity_ok(key, data, stored):
        return CacheLookup("stale", "cache_key_mismatch")
    if not isinstance(payload, dict):
        return CacheLookup("stale", "cache_payload_invalid")
    return CacheLookup("match", "fingerprint_match", payload)


def load(key: str, *, fingerprint: Any = None, strict: bool = False) -> dict[str, Any] | None:
    """Load a payload; supplying a fingerprint activates every reuse guard.

    The two-argument legacy frame API remains available for byte compatibility.  New
    derived-artifact callers should always pass ``fingerprint`` or ``strict=True``.
    """
    if fingerprint is not None or strict:
        decision = lookup(key, fingerprint=fingerprint)
        return copy.deepcopy(decision.payload) if decision.reusable else None
    if not enabled():
        return None
    data = _read(_path_for(key))
    if data is None or str(data.get("v") or "") != CACHE_VERSION:
        return None
    if isinstance(data.get("fingerprint"), Mapping):
        # Legacy frame call sites do not pass the current fingerprint because it is
        # already bound into ``key``.  They must still honor status/approval/withdrawal
        # and the stored seven-item integrity checks rather than bypassing lookup().
        decision = lookup(key, fingerprint=data["fingerprint"])
        return copy.deepcopy(decision.payload) if decision.reusable else None
    # Low-level pre-fingerprint v2 records are readable only through this backwards-
    # compatibility projection.  cached()/strict loads never treat them as hits.
    payload = data.get("payload")
    return payload if isinstance(payload, dict) else None


def store(
    key: str,
    payload: dict[str, Any],
    *,
    fingerprint: Any = None,
    kind: str | None = None,
    params: Mapping[str, Any] | None = None,
    status: str = "match",
    approval_status: str | None = "approved",
    withdrawn: bool = False,
    provenance: Mapping[str, Any] | None = None,
) -> None:
    """Atomically store an artifact and, when available, its full cache provenance."""
    if not enabled():
        return
    context = _KEY_CONTEXTS.get(key, {})
    selected_fp = fingerprint if fingerprint is not None else context.get("fingerprint")
    data: dict[str, Any] = {"v": CACHE_VERSION, "key": key, "payload": payload}
    selected_kind = kind if kind is not None else context.get("kind")
    selected_params = params if params is not None else context.get("params")
    if selected_kind is not None:
        data["kind"] = str(selected_kind)
    if selected_params is not None:
        data["params"] = _json_params(selected_params)
    if selected_fp is not None:
        data["fingerprint"] = fp.canonical(selected_fp)
        data["status"] = str(status)
        data["approval_status"] = approval_status
        data["withdrawn"] = bool(withdrawn)
        data["provenance"] = dict(provenance or {})
    path = _path_for(key)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, allow_nan=False, default=str)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def cached(
    key: str,
    producer: Callable[[], dict[str, Any] | None],
    *,
    fingerprint: Any = None,
    video: str | Path | None = None,
    kind: str | None = None,
    params: Mapping[str, Any] | None = None,
    generation_provider: Any = None,
    stage_keys: Any = None,
) -> tuple[dict[str, Any] | None, bool]:
    """Return ``(payload, hit)`` and skip the producer only on a strict match.

    Without a current fingerprint the function fails closed: it calls the producer
    and does not create a reusable entry.  ``video``/``kind``/``params`` may be given
    to derive ``key`` in one call; existing callers can instead pass ``make_key()``'s
    result and just the current fingerprint.
    """
    if fingerprint is None:
        return producer(), False
    if video is not None or kind is not None:
        key = make_key(
            video if video is not None else key,
            kind=kind or "artifact",
            params=dict(params or {}),
            fingerprint=fingerprint,
            generation_provider=generation_provider,
            stage_keys=stage_keys,
        )
    if enabled():
        decision = lookup(key, fingerprint=fingerprint)
        if decision.reusable:
            assert decision.payload is not None
            return copy.deepcopy(decision.payload), True
    payload = producer()
    if payload is not None and enabled() and not fp.unknown_items(fingerprint):
        store(
            key,
            payload,
            fingerprint=fingerprint,
            kind=kind,
            params=params,
            status="match",
            approval_status="approved",
            withdrawn=False,
        )
    return payload, False


def clear() -> int:
    """Explicitly clear cache files (operator/test action, not implicit migration)."""
    _KEY_CONTEXTS.clear()
    root = cache_root()
    if not root.is_dir():
        return 0
    count = 0
    for path in root.glob("**/*.json"):
        try:
            path.unlink()
            count += 1
        except OSError:
            continue
    return count


def stats() -> dict[str, Any]:
    root = cache_root()
    files = list(root.glob("**/*.json")) if root.is_dir() else []
    total = 0
    for path in files:
        try:
            total += path.stat().st_size
        except OSError:
            continue
    return {"entries": len(files), "bytes": total, "root": str(root)}


__all__ = [
    "ARTIFACT_FAMILIES",
    "CACHE_VERSION",
    "CacheLookup",
    "artifact_family",
    "cache_root",
    "cached",
    "child_fingerprint",
    "clear",
    "enabled",
    "file_fingerprint",
    "inspection_cache_params",
    "load",
    "lookup",
    "lookup_declaration",
    "make_key",
    "read_legacy",
    "stats",
    "store",
]
