"""043 T098 scoped incremental Catalog BUILD planning.

The unit of work is exactly one missing ``window × ROI × entity × modality``.
CoverageCube supplies actual temporal gaps; CatalogStore supplies stage keys,
per-unit checkpoints and the fingerprint binding for every generated coverage id.
A successful stage without current, accessible coverage is never promoted to
whole-source coverage.

This module contains no media decoder or model provider.  ``SessionBuild`` injects
those providers and consumes the compact SourceFrameLocator lists attached to each
unit.  No API in this module can request a full-source rebuild.
"""
from __future__ import annotations

import copy
import hashlib
import json
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from ..agent.session.reuse import canonical_fingerprint
from ..evidence.coverage import PARTITIONS, PRIORITY, CoverageCube, CoverageObservation
from ..evidence.graph import ROI, Window
from ..evidence.policies import (
    REUSABLE_PARTITIONS as _SUCCESS_PARTITIONS,
    check_coverage_reuse_eligibility,
    policy_for,
)
from ..media.source_frames import SourceFrameLocator, SourceFrameLocatorManifest
from .stages import StageStatus, stage_key
from .store import CatalogStore

INCREMENTAL_VERSION = "catalog-incremental@1"
_BUILD_VERSION = "session-build@1"
_MODALITIES = frozenset({"visual", "audio", "ocr", "asr", "metadata"})
_MODEL_STAGES = frozenset({"semantic", "ocr", "asr", "embed"})
_STAGE_ORDER = ("timebase", "shots", "detect", "tracks", "ocr", "asr", "embed", "semantic")


def _json_copy(value: Any) -> Any:
    return json.loads(json.dumps(value, ensure_ascii=False, allow_nan=False))


def _full_roi() -> ROI:
    return ROI(kind="full_frame", coordinate_space="not_applicable")


def _as_roi(value: ROI | Mapping[str, Any]) -> ROI:
    return value if isinstance(value, ROI) else ROI.model_validate(value)


def _as_window(value: Window | Mapping[str, Any]) -> Window:
    return value if isinstance(value, Window) else Window.model_validate(value)


@dataclass(frozen=True)
class IncrementalRequest:
    """One explicit query scope; empty ROI/modality lists are rejected."""

    investigation_id: str
    source_id: str
    question_id: str
    window: Window | Mapping[str, Any]
    rois: tuple[ROI | Mapping[str, Any], ...] = field(default_factory=lambda: (_full_roi(),))
    modalities: tuple[str, ...] = ("visual",)
    entity_ids: tuple[str, ...] = ()
    fingerprint: Mapping[str, Any] | None = None
    question: str = ""
    method: str = "semantic"
    claim_type: str = "scene_attribute"
    evidence_policy_ref: str | None = None

    def __post_init__(self) -> None:
        if not self.investigation_id or not self.source_id or not self.question_id:
            raise ValueError("investigation_id, source_id and question_id are required")
        object.__setattr__(self, "window", _as_window(self.window))
        rois = tuple(_as_roi(item) for item in self.rois)
        if not rois:
            raise ValueError("at least one explicit ROI is required")
        object.__setattr__(self, "rois", rois)
        modalities = tuple(dict.fromkeys(str(item) for item in self.modalities))
        if not modalities or any(item not in _MODALITIES for item in modalities):
            raise ValueError("unsupported or empty modalities")
        object.__setattr__(self, "modalities", modalities)
        object.__setattr__(self, "entity_ids", tuple(dict.fromkeys(str(item) for item in self.entity_ids)))
        policy_for(self.claim_type)  # validate ClaimType eagerly
        if self.fingerprint is not None:
            object.__setattr__(
                self,
                "fingerprint",
                canonical_fingerprint({**dict(self.fingerprint), "source_id": self.source_id}),
            )

    def to_dict(self) -> dict[str, Any]:
        return {
            "investigation_id": self.investigation_id,
            "source_id": self.source_id,
            "question_id": self.question_id,
            "window": self.window.model_dump(mode="json"),
            "rois": [roi.model_dump(mode="json") for roi in self.rois],
            "modalities": list(self.modalities),
            "entity_ids": list(self.entity_ids),
            "fingerprint": _json_copy(self.fingerprint),
            "question": self.question,
            "method": self.method,
            "claim_type": self.claim_type,
            "evidence_policy_ref": self.evidence_policy_ref,
        }

    def model_dump(self, *, mode: str = "json", **_kwargs: Any) -> dict[str, Any]:
        """Dataclass equivalent of the Pydantic JSON projection used by API clients."""
        if mode != "json":
            raise ValueError("IncrementalRequest supports JSON mode only")
        return self.to_dict()

    @classmethod
    def from_scope(cls, value: Any, *, fingerprint: Mapping[str, Any] | None = None) -> IncrementalRequest:
        """Adapt this request, a mapping, or the T087 ``QueryScope`` shape."""
        if isinstance(value, cls) and fingerprint is None:
            return value
        if isinstance(value, Mapping):
            raw = dict(value)
        else:
            raw = {
                name: getattr(value, name)
                for name in (
                    "investigation_id", "source_id", "question_id", "window", "rois",
                    "modalities", "entity_ids", "fingerprint", "question", "method",
                    "claim_type", "evidence_policy_ref",
                )
                if hasattr(value, name)
            }
        if fingerprint is not None:
            raw["fingerprint"] = fingerprint
        return cls(**raw)


@dataclass(frozen=True)
class StageReadiness:
    status: str
    reason_code: str
    key: str
    attempt: int = 0

    @property
    def reusable(self) -> bool:
        return self.status == "ready"

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "reason_code": self.reason_code,
            "key": self.key,
            "attempt": self.attempt,
            "reusable": self.reusable,
        }


@dataclass(frozen=True)
class IncrementalPlan:
    gaps: tuple[dict[str, Any], ...] = ()
    reused: tuple[dict[str, Any], ...] = ()
    investigation_id: str = ""
    source_id: str = ""
    question_id: str = ""
    full_build: bool = False

    @property
    def stages(self) -> tuple[str, ...]:
        wanted = {stage for gap in self.gaps for stage in gap.get("stages", ())}
        return tuple(stage for stage in _STAGE_ORDER if stage in wanted)

    def as_scope(self) -> dict[str, Any]:
        return {
            "incremental": True,
            "incremental_version": INCREMENTAL_VERSION,
            "investigation_id": self.investigation_id,
            "source_id": self.source_id,
            "question_id": self.question_id,
            "gaps": _json_copy(list(self.gaps)),
            "reused": _json_copy(list(self.reused)),
            "full_build": False,
        }

    def to_dict(self) -> dict[str, Any]:
        return {**self.as_scope(), "stages": list(self.stages)}


def _roi_key(roi: ROI) -> dict[str, Any]:
    value = roi.model_dump(mode="json")
    value["target_entity_ids"] = sorted(value["target_entity_ids"])
    value["target_tracklet_ids"] = sorted(value["target_tracklet_ids"])
    return value


def _invalidation_key(value: Any) -> list[dict[str, Any]]:
    result = []
    for item in value or ():
        if isinstance(item, str):
            result.append({"coverage_id": item, "revision": 1, "record_status": "stale"})
        elif isinstance(item, Mapping):
            result.append({
                "coverage_id": str(item.get("coverage_id") or ""),
                "revision": int(item.get("revision", 1) or 1),
                "record_status": str(item.get("record_status") or "stale"),
            })
    return sorted(
        (item for item in result if item["coverage_id"]),
        key=lambda item: (item["coverage_id"], item["revision"], item["record_status"]),
    )


def gap_identity(gap: Mapping[str, Any], *, include_invalidation: bool = True) -> dict[str, Any]:
    """Stable scope identity; runtime readiness and coverage ids never enter a key."""
    roi = _roi_key(_as_roi(gap["roi"]))
    identity = {
        "investigation_id": str(gap.get("investigation_id") or ""),
        "source_id": str(gap.get("source_id") or ""),
        "question_id": str(gap.get("question_id") or ""),
        "window": _as_window(gap["window"]).model_dump(mode="json"),
        "roi": roi,
        "modality": str(gap["modality"]),
        # Entity/tracklet identity lives in ROI; retain explicit projections for audit.
        "entity_ids": sorted(str(item) for item in gap.get("entity_ids", roi["target_entity_ids"])),
        "tracklet_ids": sorted(str(item) for item in gap.get("tracklet_ids", roi["target_tracklet_ids"])),
    }
    if include_invalidation:
        identity["invalidated_coverage"] = _invalidation_key(gap.get("invalidated_coverage"))
    return identity


def gap_unit_id(gap: Mapping[str, Any]) -> str:
    """A unit stays addressable across fingerprint changes and withdrawal retries."""
    identity = gap_identity(gap, include_invalidation=False)
    digest = hashlib.sha256(
        json.dumps(identity, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8"),
    ).hexdigest()[:20]
    return "gap_" + digest


def normalize_gap(gap: Mapping[str, Any], request: IncrementalRequest | None = None) -> dict[str, Any]:
    result = _json_copy(dict(gap))
    if request is not None:
        result.setdefault("investigation_id", request.investigation_id)
        result.setdefault("source_id", request.source_id)
        result.setdefault("question_id", request.question_id)
    result["entity_ids"] = sorted(str(item) for item in result.get("entity_ids", ()))
    result["tracklet_ids"] = sorted(str(item) for item in result.get("tracklet_ids", ()))
    result["invalidated_coverage"] = _invalidation_key(result.get("invalidated_coverage"))
    result["unit_id"] = gap_unit_id(result)
    result.setdefault("stages", list(stages_for(result["modality"], _as_roi(result["roi"]), bool(result["entity_ids"]))))
    return result


def stages_for(modality: str, roi: ROI, has_entities: bool = False) -> tuple[str, ...]:
    base = {
        "visual": ("timebase", "shots", "semantic"),
        "ocr": ("timebase", "shots", "ocr"),
        "asr": ("timebase", "asr"),
        "audio": ("timebase", "asr"),
        "metadata": ("timebase",),
    }[modality]
    wanted = set(base)
    if modality in {"visual", "ocr"} and (has_entities or roi.target_entity_ids or roi.target_tracklet_ids):
        wanted.update({"detect", "tracks"})
    return tuple(stage for stage in _STAGE_ORDER if stage in wanted)


def incremental_stage_key(
    fingerprint: Mapping[str, Any],
    stage: str,
    gap: Mapping[str, Any],
) -> str:
    current = canonical_fingerprint(fingerprint)
    scoped = {
        "fingerprint": current,
        "gap": gap_identity(gap),
        "build_stage": stage,
    }
    params = hashlib.sha256(
        json.dumps(scoped, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8"),
    ).hexdigest()[:24]
    tools = current.get("tool_versions") or {}
    upstream = str(tools.get(stage) or tools.get("legacy_tools") or "unknown")
    return stage_key(
        current["content_hash"],
        stage,
        _BUILD_VERSION,
        params_hash=params,
        upstream_hash=upstream,
    )


def stage_units(meta: Mapping[str, Any] | None) -> dict[str, dict[str, Any]]:
    incremental = (meta or {}).get("incremental")
    if not isinstance(incremental, Mapping):
        return {}
    units = incremental.get("units")
    if not isinstance(units, Mapping):
        return {}
    return {
        str(unit_id): copy.deepcopy(dict(state))
        for unit_id, state in units.items()
        if isinstance(state, Mapping)
    }


def merge_stage_unit(
    meta: Mapping[str, Any] | None,
    unit_id: str,
    state: Mapping[str, Any],
) -> dict[str, Any]:
    """Return compact CatalogStore metadata with one unit replaced, others retained."""
    result = copy.deepcopy(dict(meta or {}))
    incremental = result.setdefault("incremental", {"version": INCREMENTAL_VERSION, "units": {}})
    incremental["version"] = INCREMENTAL_VERSION
    units = incremental.setdefault("units", {})
    units[unit_id] = _json_copy(dict(state))
    # Coverage-to-generation binding is historical, not overwritten when a later
    # BUILDING/FAILED attempt replaces the unit's mutable head.  Switching back to
    # an older still-valid generation therefore cannot invent a cache miss/hit.
    coverage = incremental.setdefault("coverage", {})
    fingerprint = state.get("fingerprint")
    if isinstance(fingerprint, Mapping):
        for coverage_id in state.get("coverage_ids", ()) or ():
            coverage[str(coverage_id)] = {
                "fingerprint": _json_copy(dict(fingerprint)),
                "unit_id": unit_id,
            }
    return result


def stage_readiness(
    store: CatalogStore,
    stage: str,
    gap: Mapping[str, Any],
    fingerprint: Mapping[str, Any],
) -> StageReadiness:
    """Resolve ready/mismatch/stale from the actual persisted unit stage key."""
    current = canonical_fingerprint(fingerprint)
    normalized = normalize_gap(gap)
    key = incremental_stage_key(current, stage, normalized)
    unit_id = normalized["unit_id"]
    record = store.stage(stage)
    if record is None:
        return StageReadiness("stale", "stage_missing", key)
    if record.status is StageStatus.STALE:
        return StageReadiness("stale", "stage_stale", key, record.attempts)
    state = stage_units(record.meta).get(unit_id)
    if state is not None:
        attempt = int(state.get("attempt", 0) or 0)
        if str(state.get("key") or "") != key:
            return StageReadiness("mismatch", "stage_fingerprint_mismatch", key, attempt)
        status = str(state.get("status") or "stale")
        if status == "ready":
            return StageReadiness("ready", "stage_key_match", key, attempt)
        reason = "stage_failed" if status == "failed" else "stage_building" if status == "building" else "stage_stale"
        return StageReadiness("stale", reason, key, attempt)
    if record.status is StageStatus.READY:
        if record.key == key:
            return StageReadiness("ready", "stage_key_match", key, record.attempts)
        return StageReadiness("mismatch", "stage_fingerprint_mismatch", key, record.attempts)
    reason = "stage_failed" if record.status is StageStatus.FAILED else "stage_building"
    return StageReadiness("stale", reason, key, record.attempts)


def aggregate_stage_key(
    fingerprint: Mapping[str, Any],
    stage: str,
    states: Mapping[str, Mapping[str, Any]],
) -> str:
    current = canonical_fingerprint(fingerprint)
    projection = {
        unit_id: str(state.get("key") or "")
        for unit_id, state in sorted(states.items())
    }
    params = hashlib.sha256(
        json.dumps(projection, sort_keys=True, separators=(",", ":")).encode("utf-8"),
    ).hexdigest()[:24]
    tools = current.get("tool_versions") or {}
    upstream = str(tools.get(stage) or tools.get("legacy_tools") or "unknown")
    return stage_key(current["content_hash"], stage, _BUILD_VERSION, params_hash=params, upstream_hash=upstream)


def select_source_frames(
    manifest: SourceFrameLocatorManifest | Mapping[str, Any] | Iterable[SourceFrameLocator | Mapping[str, Any]],
    gap: Mapping[str, Any],
) -> list[SourceFrameLocator]:
    """Select measured decoded locators inside ``[t_start, t_end)`` only.

    Container FPS/duration cannot synthesize a locator here.  Unverified or
    non-decoded frames remain absent instead of being promoted to measured input.
    """
    if isinstance(manifest, SourceFrameLocatorManifest):
        frames = list(manifest.frames)
    elif isinstance(manifest, Mapping) and "frames" in manifest:
        frames = list(SourceFrameLocatorManifest.model_validate(manifest).frames)
    else:
        frames = [
            item if isinstance(item, SourceFrameLocator) else SourceFrameLocator.model_validate(item)
            for item in manifest  # type: ignore[union-attr]
        ]
    window = _as_window(gap["window"])
    source_id = str(gap.get("source_id") or "")
    selected = []
    for frame in frames:
        if (
            frame.source_id == source_id
            and frame.timebase_id == window.timebase_id
            and frame.timebase_version == window.timebase_version
            and frame.decode_status == "decoded"
            and frame.boundary_eligible
            and frame.clock_source in {"decoded_pts", "packet_pts", "verified_cfr"}
            and frame.normalized_t_s is not None
            and window.t_start <= frame.normalized_t_s < window.t_end
        ):
            selected.append(frame)
    return sorted(selected, key=lambda item: (item.presentation_index, item.normalized_t_s or 0.0))


def stored_source_frames(store: CatalogStore, gap: Mapping[str, Any]) -> list[SourceFrameLocator]:
    """Read measured locators checkpointed by prior timebase units.

    The current unit is preferred; intersecting units may donate only their actual
    in-window locators.  No frame is interpolated to fill a missing interval.
    """
    record = store.stage("timebase")
    if record is None:
        return []
    units = stage_units(record.meta)
    unit_id = str(gap.get("unit_id") or gap_unit_id(gap))
    ordered = sorted(units.items(), key=lambda item: (item[0] != unit_id, item[0]))
    selected: dict[tuple[Any, ...], SourceFrameLocator] = {}
    for _scope_id, state in ordered:
        raw_frames = state.get("source_frames", ()) or ()
        if not raw_frames:
            continue
        try:
            frames = select_source_frames(raw_frames, gap)
        except (TypeError, ValueError):
            continue
        for frame in frames:
            key = (
                frame.source_id,
                frame.timebase_id,
                frame.timebase_version,
                frame.presentation_index,
                frame.pts_ticks,
            )
            selected[key] = frame
    return sorted(selected.values(), key=lambda item: (item.normalized_t_s or 0.0, item.presentation_index))


def stable_incremental_scope(scope: Mapping[str, Any]) -> dict[str, Any]:
    """Idempotency projection without mutable readiness, frames or reuse lists."""
    gaps = []
    for raw in scope.get("gaps", ()) or ():
        normalized = normalize_gap(raw)
        gaps.append({
            "unit_id": normalized["unit_id"],
            **gap_identity(normalized),
            "stages": list(normalized.get("stages", ())),
        })
    gaps.sort(key=lambda item: item["unit_id"])
    return {
        "incremental": True,
        "incremental_version": INCREMENTAL_VERSION,
        "investigation_id": str(scope.get("investigation_id") or ""),
        "source_id": str(scope.get("source_id") or ""),
        "question_id": str(scope.get("question_id") or ""),
        "gaps": gaps,
        "full_build": False,
    }


def is_incremental_scope(scope: Mapping[str, Any] | None) -> bool:
    if not isinstance(scope, Mapping) or scope.get("full_build") is not False:
        return False
    gaps = scope.get("gaps")
    if not isinstance(gaps, (list, tuple)):
        return False
    return all(isinstance(gap, Mapping) and "window" in gap and "roi" in gap and "modality" in gap for gap in gaps)


def _clip(record: CoverageObservation, window: Window) -> tuple[float, float] | None:
    start = max(window.t_start, record.window.t_start)
    end = min(window.t_end, record.window.t_end)
    return (start, end) if end > start else None


def _subtract(intervals: list[tuple[float, float]], start: float, end: float) -> list[tuple[float, float]]:
    remaining = []
    for left, right in intervals:
        if end <= left or start >= right:
            remaining.append((left, right))
            continue
        if left < start:
            remaining.append((left, min(start, right)))
        if right > end:
            remaining.append((max(end, left), right))
    return remaining


def _same_scope(record: CoverageObservation, *, window: Window, roi: ROI, modality: str, source_id: str, question_id: str) -> bool:
    return (
        record.question_id == question_id
        and _roi_key(record.roi) == _roi_key(roi)
        and record.modality == modality
        and record.source_id == source_id
        and record.timebase_id == window.timebase_id
        and record.window.timebase_version == window.timebase_version
        and record.window.t_start < window.t_end
        and record.window.t_end > window.t_start
    )


class CatalogIncremental:
    """Plan and execute scoped BUILD units over one CatalogStore/CoverageCube."""

    def __init__(
        self,
        *,
        store: CatalogStore,
        coverage_cube: CoverageCube,
        builder: Any = None,
        fingerprint: Mapping[str, Any] | None = None,
        source_frame_manifest: Any = None,
        coverage_bindings: Mapping[str, Any] | Callable[[], Mapping[str, Any]] | None = None,
    ) -> None:
        self.store = store
        self.coverage_cube = coverage_cube
        self.builder = builder
        self.fingerprint = copy.deepcopy(fingerprint)
        self.source_frame_manifest = source_frame_manifest
        self.external_coverage_bindings = coverage_bindings

    def _fingerprint(self, request: IncrementalRequest) -> dict[str, Any]:
        value = request.fingerprint or self.fingerprint
        if value is None:
            raise ValueError("fingerprint_required")
        return canonical_fingerprint({**dict(value), "source_id": request.source_id})

    def _manifest(self) -> Any:
        value = self.source_frame_manifest
        return value() if callable(value) else value

    def _coverage_bindings(self) -> dict[str, list[dict[str, Any]]]:
        bindings: dict[str, list[dict[str, Any]]] = {}

        def add(coverage_id: str, fingerprint: Any) -> None:
            if not isinstance(fingerprint, Mapping):
                return
            values = bindings.setdefault(str(coverage_id), [])
            if fingerprint not in values:
                values.append(copy.deepcopy(dict(fingerprint)))

        external = self.external_coverage_bindings
        if callable(external):
            external = external()
        for coverage_id, value in (external or {}).items():
            candidates = value if isinstance(value, (list, tuple)) else (value,)
            for fingerprint in candidates:
                add(str(coverage_id), fingerprint)

        for record in self.store.records().values():
            incremental = record.meta.get("incremental")
            if isinstance(incremental, Mapping):
                historical = incremental.get("coverage")
                if isinstance(historical, Mapping):
                    for coverage_id, value in historical.items():
                        if isinstance(value, Mapping):
                            add(str(coverage_id), value.get("fingerprint"))
            for state in stage_units(record.meta).values():
                fingerprint = state.get("fingerprint")
                for coverage_id in state.get("coverage_ids", ()) or ():
                    add(str(coverage_id), fingerprint)

        # T087-T091 legacy SessionBuild checkpoints carry the authoritative seven
        # fields on the control record rather than on each small stage projection.
        control = self.store.stage("session.build")
        build = (control.meta.get("build") if control is not None else None)
        if isinstance(build, Mapping) and isinstance(build.get("fingerprint"), Mapping):
            fingerprint = build["fingerprint"]
            for checkpoint in (build.get("checkpoints") or {}).values():
                if isinstance(checkpoint, Mapping):
                    for coverage_id in checkpoint.get("coverage_ids", ()) or ():
                        add(str(coverage_id), fingerprint)
            for unit in (build.get("incremental_checkpoints") or {}).values():
                if not isinstance(unit, Mapping):
                    continue
                for checkpoint in unit.values():
                    if isinstance(checkpoint, Mapping):
                        for coverage_id in checkpoint.get("coverage_ids", ()) or ():
                            add(str(coverage_id), fingerprint)
        return bindings

    @staticmethod
    def _binding_matches(
        coverage_id: str,
        bindings: Mapping[str, list[dict[str, Any]]],
        fingerprint: Mapping[str, Any],
    ) -> bool:
        for candidate in bindings.get(coverage_id, ()):
            try:
                if canonical_fingerprint(candidate) == canonical_fingerprint(fingerprint):
                    return True
            except (TypeError, ValueError):
                continue
        return False

    def stage_state(
        self,
        gap: Mapping[str, Any],
        stage: str,
        *,
        fingerprint: Mapping[str, Any],
    ) -> StageReadiness:
        return stage_readiness(self.store, stage, gap, fingerprint)

    def _entry(
        self,
        request: IncrementalRequest,
        window: Window,
        roi: ROI,
        modality: str,
        start: float,
        end: float,
    ) -> dict[str, Any]:
        scoped_window = window.model_copy(update={"t_start": start, "t_end": end})
        return {
            "investigation_id": request.investigation_id,
            "source_id": request.source_id,
            "question_id": request.question_id,
            "window": scoped_window.model_dump(mode="json"),
            "roi": roi.model_dump(mode="json"),
            "modality": modality,
            "entity_ids": list(roi.target_entity_ids),
            "tracklet_ids": list(roi.target_tracklet_ids),
            "stages": list(stages_for(modality, roi, bool(request.entity_ids))),
        }

    @staticmethod
    def _reuse_eligible(
        record: Any,
        request: IncrementalRequest,
        *,
        modality: str,
    ) -> tuple[bool, str, dict[str, Any]]:
        """T174: filter reuse deduction by partition, semantic status and ClaimPolicy."""
        return check_coverage_reuse_eligibility(
            partition=str(getattr(record, "partition", "") or "unknown"),
            semantic_status=str(getattr(record, "semantic_status", "") or "unknown"),
            measurement_validity=str(getattr(record, "measurement_validity", "") or "unknown"),
            modality=modality,
            method=request.method,
            claim_type=request.claim_type,  # type: ignore[arg-type]
            evidence_policy_ref=request.evidence_policy_ref,
        )

    def plan(self, value: IncrementalRequest | Any) -> IncrementalPlan:
        request = IncrementalRequest.from_scope(value, fingerprint=self.fingerprint)
        fingerprint = self._fingerprint(request)
        if self.coverage_cube.investigation_id != request.investigation_id:
            raise ValueError("coverage investigation mismatch")
        bindings = self._coverage_bindings()
        records = self.coverage_cube.records
        superseded = {old for item in records for old in item.supersedes}
        gaps: list[dict[str, Any]] = []
        reused: list[dict[str, Any]] = []
        seen_scopes: set[str] = set()
        manifest = self._manifest()

        for original_roi in request.rois:
            for modality in request.modalities:
                spatial_roi = ROI(kind="not_applicable", coordinate_space="not_applicable") if modality in {"asr", "audio"} else original_roi
                entities: tuple[str | None, ...] = request.entity_ids or tuple(spatial_roi.target_entity_ids) or (None,)
                for entity_id in entities:
                    roi = spatial_roi if entity_id is None else spatial_roi.model_copy(update={"target_entity_ids": [entity_id]})
                    scope_key = json.dumps({"roi": _roi_key(roi), "modality": modality}, sort_keys=True)
                    if scope_key in seen_scopes:
                        continue
                    seen_scopes.add(scope_key)
                    projection = self.coverage_cube.project(
                        window=request.window,
                        question_id=request.question_id,
                        roi=roi,
                        modality=modality,  # type: ignore[arg-type]
                        source_id=request.source_id,
                    )
                    remaining = [(request.window.t_start, request.window.t_end)]
                    rejected_reasons: list[str] = []
                    for record in projection.active_records:
                        eligible, reject_code, meta = self._reuse_eligible(
                            record, request, modality=modality,
                        )
                        if not eligible:
                            if reject_code and record.partition != "failed":
                                rejected_reasons.append(reject_code)
                            continue
                        if not self._binding_matches(record.coverage_id, bindings, fingerprint):
                            continue
                        clipped = _clip(record, request.window)
                        if clipped is None:
                            continue
                        entry = self._entry(request, request.window, roi, modality, *clipped)
                        entry.update({
                            **meta,
                            "coverage_ids": [record.coverage_id],
                            "fingerprint": copy.deepcopy(fingerprint),
                        })
                        reused.append(entry)
                        remaining = _subtract(remaining, *clipped)
                    if not remaining:
                        continue

                    matching = [
                        item for item in records
                        if _same_scope(
                            item,
                            window=request.window,
                            roi=roi,
                            modality=modality,
                            source_id=request.source_id,
                            question_id=request.question_id,
                        )
                    ]
                    withdrawn = any(item.record_status == "withdrawn" for item in matching)
                    mismatched = any(
                        item.record_status == "committed"
                        and item.coverage_id not in superseded
                        and item.partition in _SUCCESS_PARTITIONS
                        and not self._binding_matches(item.coverage_id, bindings, fingerprint)
                        for item in matching
                    )
                    failed = any(
                        item.record_status == "committed" and item.partition == "failed"
                        for item in matching
                    )
                    invalidated = [
                        {
                            "coverage_id": item.coverage_id,
                            "revision": item.revision,
                            "record_status": item.record_status,
                        }
                        for item in matching
                        if item.record_status == "withdrawn"
                        or item.coverage_id in superseded
                        or item.partition == "failed"
                        or not self._binding_matches(item.coverage_id, bindings, fingerprint)
                    ]
                    reason = (
                        "coverage_withdrawn" if withdrawn
                        else "fingerprint_mismatch" if mismatched
                        else "coverage_failed" if failed
                        else rejected_reasons[0] if rejected_reasons
                        else "coverage_gap"
                    )
                    for start, end in remaining:
                        if end <= start:
                            continue
                        gap = self._entry(request, request.window, roi, modality, start, end)
                        gap.update({
                            "reason_code": reason,
                            "invalidated_coverage": invalidated,
                        })
                        gap = normalize_gap(gap, request)
                        frames = (
                            select_source_frames(manifest, gap)
                            if manifest is not None
                            else stored_source_frames(self.store, gap)
                        )
                        gap["source_frames"] = [frame.model_dump(mode="json") for frame in frames]
                        gap["source_frame_refs"] = [{
                            "presentation_index": frame.presentation_index,
                            "pts_ticks": frame.pts_ticks,
                            "normalized_t_s": frame.normalized_t_s,
                            "timebase_version": frame.timebase_version,
                        } for frame in frames]
                        gap["stage_states"] = {
                            stage: self.stage_state(gap, stage, fingerprint=fingerprint).to_dict()
                            for stage in gap["stages"]
                        }
                        gaps.append(gap)

        unique_reused = []
        seen = set()
        for item in sorted(reused, key=lambda value: json.dumps(value, sort_keys=True)):
            identity = json.dumps(item, sort_keys=True)
            if identity not in seen:
                seen.add(identity)
                unique_reused.append(item)
        return IncrementalPlan(
            gaps=tuple(gaps),
            reused=tuple(unique_reused),
            investigation_id=request.investigation_id,
            source_id=request.source_id,
            question_id=request.question_id,
        )

    def _build_id(self, request: IncrementalRequest, plan: IncrementalPlan) -> str:
        identity = {
            "fingerprint": self._fingerprint(request),
            "scope": stable_incremental_scope(plan.as_scope()),
            "method": request.method,
        }
        digest = hashlib.sha256(
            json.dumps(identity, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8"),
        ).hexdigest()[:20]
        return "build_incremental_" + digest

    def execute(
        self,
        value: IncrementalRequest | Any,
        *,
        build_id: str | None = None,
        resume: bool = False,
    ) -> dict[str, Any]:
        request = IncrementalRequest.from_scope(value, fingerprint=self.fingerprint)
        initial = self.plan(request)
        policy = policy_for(request.claim_type)
        reuse_summary = {
            "reused": _json_copy(list(initial.reused)),
            "reused_partitions": sorted({str(item.get("partition") or "") for item in initial.reused if item.get("partition")}),
            "reused_evidence_levels": sorted({
                str(item.get("evidence_level") or "") for item in initial.reused if item.get("evidence_level")
            }),
            "evidence_policy_ref": request.evidence_policy_ref or policy.policy_ref,
        }
        if not initial.gaps:
            return {
                "status": "reused",
                "reason_code": "coverage_reused",
                "initial_incremental": initial.to_dict(),
                "incremental": initial.to_dict(),
                **reuse_summary,
                "build": None,
                "full_build": False,
                "media_recomputed": False,
                "model_recomputed": False,
            }
        if self.builder is None:
            return {
                "status": "blocked",
                "reason_code": "catalog_builder_unavailable",
                "initial_incremental": initial.to_dict(),
                "incremental": initial.to_dict(),
                **reuse_summary,
                "build": None,
                "full_build": False,
                "media_recomputed": False,
                "model_recomputed": False,
            }
        fingerprint = self._fingerprint(request)
        build_id = build_id or self._build_id(request, initial)
        existing = None
        if resume:
            try:
                existing = self.builder.status(build_id)
            except (KeyError, ValueError):
                existing = None
        if existing is not None:
            if existing["status"] in {"cancelled", "failed", "partial"}:
                build = self.builder.resume(build_id)
            else:
                build = self.builder.run(build_id)
        else:
            queued = self.builder.enqueue(
                investigation_id=request.investigation_id,
                source_id=request.source_id,
                fingerprint=fingerprint,
                stages=initial.stages,
                scope=initial.as_scope(),
                build_id=build_id,
            )
            build = self.builder.run(queued["build_id"])

        current = self.plan(request)
        computed = list(build.get("computed_units", ()) or ())
        model_recomputed = any(item.get("stage") in _MODEL_STAGES for item in computed)
        if build["status"] in {"cancelled", "cancelling"}:
            status = "cancelled"
            reason = str(build.get("reason_code") or "build_cancelled")
        elif not current.gaps and build["status"] == "ready":
            status = "ready"
            reason = "incremental_ready"
        else:
            successful = bool(build.get("completed_units") or current.reused)
            status = "partial" if successful or build["status"] == "partial" else "failed"
            reason = (
                "incremental_partial" if build.get("failed_units")
                else "coverage_incomplete" if current.gaps
                else str(build.get("reason_code") or "catalog_build_failed")
            )
        return {
            "status": status,
            "reason_code": reason,
            "initial_incremental": initial.to_dict(),
            "incremental": current.to_dict(),
            **reuse_summary,
            "build": build,
            "full_build": False,
            "media_recomputed": bool(computed),
            "model_recomputed": model_recomputed,
        }


def per_second_coverage(
    coverage_cube: CoverageCube,
    value: IncrementalRequest | Any,
) -> dict[str, Any]:
    """Project actual six-partition coverage onto clipped one-second cells.

    A cell containing several lanes uses the *weakest* lane, so a short success can
    never hide a failed or unknown remainder in the same second.  The full duration
    histogram is retained beside that conservative headline.  This is an audit
    projection, not evidence that every source frame entered a model.
    """
    request = IncrementalRequest.from_scope(value)
    if len(request.rois) != 1 or len(request.modalities) != 1:
        raise ValueError("per-second projection requires exactly one ROI and modality")
    roi = request.rois[0]
    modality = request.modalities[0]
    if modality in {"asr", "audio"}:
        roi = ROI(kind="not_applicable", coordinate_space="not_applicable")
    start_second = int(request.window.t_start // 1)
    end_second = int(request.window.t_end // 1)
    if request.window.t_end > end_second:
        end_second += 1
    items = []
    histogram = {name: 0 for name in PARTITIONS}
    durations = {name: 0.0 for name in PARTITIONS}
    for second in range(start_second, end_second):
        start = max(request.window.t_start, float(second))
        end = min(request.window.t_end, float(second + 1))
        if end <= start:
            continue
        window = request.window.model_copy(update={"t_start": start, "t_end": end})
        projection = coverage_cube.project(
            window=window,
            question_id=request.question_id,
            roi=roi,
            modality=modality,  # type: ignore[arg-type]
            source_id=request.source_id,
        )
        lane_durations = {
            name: sum(segment.t_end - segment.t_start for segment in projection.partitions[name])
            for name in PARTITIONS
        }
        for name, duration in durations.items():
            durations[name] = duration + lane_durations[name]
        # Reverse T069 priority: unknown/failed must remain visible in mixed cells.
        lane = next(
            name for name in reversed(PRIORITY + ("unknown",))
            if lane_durations[name] > 0
        )
        histogram[lane] += 1
        segments = projection.partitions[lane]
        items.append({
            "t_start": start,
            "t_end": end,
            "partition": lane,
            "coverage_ids": sorted({
                coverage_id for segment in segments for coverage_id in segment.coverage_ids
            }),
            "timestamps": [
                point.model_dump(mode="json")
                for segment in segments for point in segment.timestamps
            ],
            "max_gap_s": max(
                (segment.max_gap_s for segment in segments if segment.max_gap_s is not None),
                default=None,
            ),
            "partition_durations_s": lane_durations,
            "semantic_status": (
                segments[0].semantic_status if len(segments) == 1 else "unknown"
            ) if lane != "unknown" else "unknown",
            "measurement_validity": (
                segments[0].measurement_validity if len(segments) == 1 else "unknown"
            ) if lane != "unknown" else "unknown",
        })
    summary = {
        f"{name}_seconds": histogram[name]
        for name in PARTITIONS
    }
    summary.update({
        "cells": len(items),
        "duration_s": request.window.t_end - request.window.t_start,
        "complete": bool(items) and not histogram["unknown"] and not histogram["failed"],
        "partition_duration_s": durations,
    })
    return {
        "source_id": request.source_id,
        "question_id": request.question_id,
        "window": request.window.model_dump(mode="json"),
        "roi": roi.model_dump(mode="json"),
        "modality": modality,
        "items": items,
        "summary": summary,
        "real_long_video_gate": {
            "status": "not_run",
            "performance_claim": "not_established",
            "reason_code": "real_long_media_evaluation_required",
        },
        "note": {
            "zh": "逐秒单元采用最弱六分区；索引覆盖不表示逐帧解码、模型输入或语义成功。",
            "en": "Each one-second cell uses its weakest of six partitions; indexed coverage does not imply per-frame decoding, model input or semantic success.",
        },
    }


# Discoverable aliases for callers that use noun-first naming.
IncrementalCatalog = CatalogIncremental
CoverageRequest = IncrementalRequest


__all__ = [
    "INCREMENTAL_VERSION",
    "CatalogIncremental",
    "CoverageRequest",
    "IncrementalCatalog",
    "IncrementalPlan",
    "IncrementalRequest",
    "StageReadiness",
    "aggregate_stage_key",
    "gap_identity",
    "gap_unit_id",
    "incremental_stage_key",
    "is_incremental_scope",
    "merge_stage_unit",
    "normalize_gap",
    "per_second_coverage",
    "select_source_frames",
    "stable_incremental_scope",
    "stage_readiness",
    "stage_units",
    "stages_for",
    "stored_source_frames",
]
