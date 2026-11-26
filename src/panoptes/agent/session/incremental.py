"""043 incremental QUERY planning over actual CoverageCube gaps.

A full BUILD is never the default answer to a follow-up.  Each requested
window × ROI × entity × modality is projected independently; only its uncovered
intervals are sent to :class:`SessionBuild`.  Indexed/inspected/measured/sampled
coverage is reused, while failed/unknown intervals remain explicit gaps.

An EvidenceUnit match bypasses the planner and answer/model callback completely.
Every response declares compaction, and model free text remains verbatim beside an
unverified-text disclosure.  Unmetered costs stay null, including on partial paths.
"""
from __future__ import annotations

import copy
import hashlib
import json
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from ...evidence.coverage import CoverageCube
from ...evidence.graph import ROI, Window
from ...evidence.policies import (
    check_coverage_reuse_eligibility,
    policy_for,
)
from ..session.build import BUILD_STAGES, SessionBuild, disclose_model_free_text
from .reuse import ReuseDecision, ReuseResult, unknown_cost

_MODALITIES = frozenset({"visual", "audio", "ocr", "asr", "metadata"})
_MODEL_STAGES = frozenset({"semantic", "ocr", "asr", "embed"})
_SUCCESS_PARTITIONS = ("inspected", "measured", "sampled")


def _full_roi() -> ROI:
    return ROI(kind="full_frame", coordinate_space="not_applicable")


@dataclass(frozen=True)
class QueryScope:
    source_id: str
    question_id: str
    window: Window
    question: str = ""
    method: str = "semantic"
    investigation_id: str = "inv_session"
    rois: tuple[ROI, ...] = field(default_factory=lambda: (_full_roi(),))
    modalities: tuple[str, ...] = ("visual",)
    entity_ids: tuple[str, ...] = ()
    fingerprint: Mapping[str, Any] | None = None
    claim_type: str = "scene_attribute"
    evidence_policy_ref: str | None = None

    def __post_init__(self) -> None:
        if not self.source_id or not self.question_id:
            raise ValueError("source_id and question_id are required")
        if not isinstance(self.window, Window):
            object.__setattr__(self, "window", Window.model_validate(self.window))
        rois = tuple(item if isinstance(item, ROI) else ROI.model_validate(item) for item in self.rois)
        if not rois:
            raise ValueError("at least one explicit ROI is required")
        object.__setattr__(self, "rois", rois)
        modalities = tuple(dict.fromkeys(str(item) for item in self.modalities))
        if not modalities or any(item not in _MODALITIES for item in modalities):
            raise ValueError("unsupported or empty modalities")
        object.__setattr__(self, "modalities", modalities)
        object.__setattr__(self, "entity_ids", tuple(dict.fromkeys(self.entity_ids)))
        policy_for(self.claim_type)  # validate ClaimType eagerly


@dataclass(frozen=True)
class IncrementalPlan:
    gaps: tuple[dict[str, Any], ...] = ()
    reused: tuple[dict[str, Any], ...] = ()
    full_build: bool = False

    @property
    def stages(self) -> tuple[str, ...]:
        wanted = {stage for gap in self.gaps for stage in gap.get("stages", ())}
        return tuple(stage for stage in BUILD_STAGES if stage in wanted)

    def as_scope(self) -> dict[str, Any]:
        return {
            "gaps": copy.deepcopy(list(self.gaps)),
            "reused": copy.deepcopy(list(self.reused)),
            "full_build": False,
        }

    def to_dict(self) -> dict[str, Any]:
        return {
            **self.as_scope(),
            "stages": list(self.stages),
        }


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


def _clip(segment: Any, window: Window) -> tuple[float, float] | None:
    start = max(window.t_start, float(segment.t_start))
    end = min(window.t_end, float(segment.t_end))
    return (start, end) if end > start else None


def _stages(modality: str, roi: ROI) -> tuple[str, ...]:
    base = {
        "visual": ("timebase", "shots", "semantic"),
        "ocr": ("timebase", "shots", "ocr"),
        "asr": ("timebase", "asr"),
        "audio": ("timebase", "asr"),
        "metadata": ("timebase",),
    }[modality]
    wanted = set(base)
    if roi.target_entity_ids or roi.target_tracklet_ids:
        wanted.update({"detect", "tracks"})
    return tuple(stage for stage in BUILD_STAGES if stage in wanted)


def _entry(window: Window, roi: ROI, modality: str, start: float, end: float) -> dict[str, Any]:
    scoped_window = window.model_copy(update={"t_start": start, "t_end": end})
    return {
        "window": scoped_window.model_dump(mode="json"),
        "roi": roi.model_dump(mode="json"),
        "modality": modality,
        "entity_ids": list(roi.target_entity_ids),
        "tracklet_ids": list(roi.target_tracklet_ids),
        "stages": list(_stages(modality, roi)),
    }


def _roi_for_entity(roi: ROI, entity_id: str | None) -> ROI:
    if entity_id is None:
        return roi
    return roi.model_copy(update={"target_entity_ids": [entity_id]})


def _reuse_cost() -> dict[str, Any]:
    cost = unknown_cost()
    # These two zeros are measured control-flow facts.  Other dimensions remain
    # unknown instead of being converted into a fictional zero-cost total.
    cost["usage"]["model_calls"] = 0
    cost["usage"]["decoded_frames"] = 0
    cost["unknown_dimensions"] = [
        item for item in cost["unknown_dimensions"] if item not in {"model_calls", "decoded_frames"}
    ]
    cost["status"] = "partially_known"
    cost["cost_status"] = "reuse_no_new_media_or_model"
    return cost


def _compact_declaration(dropped_counts: Mapping[str, int] | None, recovery_refs: Iterable[str]) -> dict[str, Any]:
    dropped = dict(dropped_counts or {})
    return {
        "applied": bool(dropped),
        "dropped_counts": dropped,
        "declaration": {
            "code": "compact_declared",
            "zh": "QUERY仅保留问题所需窗口/ROI/实体/模态与恢复引用；任何丢弃计数均已声明。",
            "en": "QUERY retains only requested window/ROI/entity/modality scopes and recovery references; every dropped count is declared.",
        },
        "recovery_refs": list(recovery_refs),
    }


def compact_query_result(
    payload: Any,
    *,
    model_free_text: Any = None,
    dropped_counts: Mapping[str, int] | None = None,
    recovery_refs: Iterable[str] = (),
) -> dict[str, Any]:
    """Attach the mandatory compact/model-text disclosures without editing content."""
    if model_free_text is None and isinstance(payload, Mapping):
        model_free_text = payload.get("model_free_text")
    disclosure = model_free_text if isinstance(model_free_text, dict) and "present" in model_free_text else (
        disclose_model_free_text(model_free_text)
    )
    return {
        "result": copy.deepcopy(payload),
        "compact_declared": True,
        "compression": _compact_declaration(dropped_counts, recovery_refs),
        "model_free_text": copy.deepcopy(disclosure),
    }


class IncrementalQuery:
    def __init__(
        self,
        *,
        builder: SessionBuild | None = None,
        coverage_cube: CoverageCube | None = None,
        fingerprint: Mapping[str, Any] | None = None,
    ) -> None:
        self.builder = builder
        self.coverage_cube = coverage_cube
        self.fingerprint = copy.deepcopy(fingerprint)

    def _cube(self, scope: QueryScope) -> CoverageCube:
        if self.coverage_cube is None:
            self.coverage_cube = CoverageCube(
                coverage_cube_id=f"cc_{scope.investigation_id}",
                investigation_id=scope.investigation_id,
            )
        if self.coverage_cube.investigation_id != scope.investigation_id:
            raise ValueError("coverage investigation mismatch")
        return self.coverage_cube

    def plan(self, scope: QueryScope) -> IncrementalPlan:
        cube = self._cube(scope)
        gaps: list[dict[str, Any]] = []
        reused: list[dict[str, Any]] = []
        seen_scopes: set[str] = set()
        for original_roi in scope.rois:
            for modality in scope.modalities:
                base_roi = ROI(kind="not_applicable", coordinate_space="not_applicable") if modality in {"asr", "audio"} else original_roi
                entities: tuple[str | None, ...] = scope.entity_ids or (None,)
                for entity_id in entities:
                    roi = _roi_for_entity(base_roi, entity_id)
                    scope_key = json.dumps(
                        {"roi": roi.model_dump(mode="json"), "modality": modality},
                        sort_keys=True,
                    )
                    if scope_key in seen_scopes:
                        continue
                    seen_scopes.add(scope_key)
                    projection = cube.project(
                        window=scope.window,
                        question_id=scope.question_id,
                        roi=roi,
                        modality=modality,  # type: ignore[arg-type]
                        source_id=scope.source_id,
                    )
                    remaining = [(scope.window.t_start, scope.window.t_end)]
                    covered: list[tuple[float, float]] = []
                    rejected_reasons: list[str] = []
                    for partition in _SUCCESS_PARTITIONS:
                        for segment in projection.partitions[partition]:
                            eligible, reject_code, meta = check_coverage_reuse_eligibility(
                                partition=partition,
                                semantic_status=str(getattr(segment, "semantic_status", "") or "unknown"),
                                measurement_validity=str(getattr(segment, "measurement_validity", "") or "unknown"),
                                modality=modality,
                                method=scope.method,
                                claim_type=scope.claim_type,  # type: ignore[arg-type]
                                evidence_policy_ref=scope.evidence_policy_ref,
                            )
                            if not eligible:
                                if reject_code:
                                    rejected_reasons.append(reject_code)
                                continue
                            clipped = _clip(segment, scope.window)
                            if clipped is None:
                                continue
                            covered.append(clipped)
                            entry = _entry(scope.window, roi, modality, *clipped)
                            entry.update({**meta, "coverage_ids": list(segment.coverage_ids)})
                            reused.append(entry)
                    for start, end in sorted(covered):
                        remaining = _subtract(remaining, start, end)
                    for start, end in remaining:
                        if end > start:
                            entry = _entry(scope.window, roi, modality, start, end)
                            if projection.partitions["indexed"] and not rejected_reasons:
                                rejected_reasons.append("indexed_insufficient_for_semantic_reuse")
                            entry["reason_code"] = rejected_reasons[0] if rejected_reasons else "coverage_gap"
                            gaps.append(entry)
        # Same actual coverage can contribute to adjacent segment projections; keep
        # the public reused list deterministic and duplicate-free.
        unique_reused = []
        seen = set()
        for item in reused:
            identity = json.dumps(item, sort_keys=True)
            if identity not in seen:
                seen.add(identity)
                unique_reused.append(item)
        return IncrementalPlan(gaps=tuple(gaps), reused=tuple(unique_reused))

    def _build_id(self, scope: QueryScope, plan: IncrementalPlan, fingerprint: Mapping[str, Any]) -> str:
        identity = json.dumps(
            {
                "source": scope.source_id,
                "question": scope.question_id,
                "method": scope.method,
                "fingerprint": fingerprint,
                "plan": plan.as_scope(),
            },
            ensure_ascii=False,
            sort_keys=True,
        )
        return "build_query_" + hashlib.sha256(identity.encode("utf-8")).hexdigest()[:20]

    def execute(
        self,
        scope: QueryScope,
        *,
        answer: Callable[[Mapping[str, Any]], Any] | None = None,
        reuse: Callable[[QueryScope], ReuseResult | ReuseDecision | None] | None = None,
        dropped_counts: Mapping[str, int] | None = None,
        recovery_refs: Iterable[str] = (),
    ) -> dict[str, Any]:
        reused_unit = reuse(scope) if reuse is not None else None
        if isinstance(reused_unit, ReuseDecision):
            if reused_unit.reusable:
                reused_unit = ReuseResult.match(unit=reused_unit.unit or {})
        if isinstance(reused_unit, ReuseResult) and reused_unit.reused:
            result = compact_query_result(
                reused_unit.value,
                dropped_counts=dropped_counts,
                recovery_refs=recovery_refs,
            )
            result.update({
                "status": "reused",
                "incremental": None,
                "build": None,
                "reuse": reused_unit.to_dict(),
                "media_recomputed": False,
                "model_recomputed": False,
                "answer_synthesis_invoked": False,
                "cost": _reuse_cost(),
            })
            return result

        initial = self.plan(scope)
        build = None
        media_recomputed = False
        model_recomputed = False
        if initial.gaps:
            if self.builder is None:
                result = compact_query_result(None, dropped_counts=dropped_counts, recovery_refs=recovery_refs)
                result.update({
                    "status": "blocked",
                    "reason_code": "catalog_builder_unavailable",
                    "incremental": initial.to_dict(),
                    "build": None,
                    "media_recomputed": False,
                    "model_recomputed": False,
                    "answer_synthesis_invoked": False,
                    "cost": unknown_cost(),
                })
                return result
            fingerprint = scope.fingerprint or self.fingerprint
            if fingerprint is None:
                result = compact_query_result(None, dropped_counts=dropped_counts, recovery_refs=recovery_refs)
                result.update({
                    "status": "blocked",
                    "reason_code": "fingerprint_required",
                    "incremental": initial.to_dict(),
                    "build": None,
                    "media_recomputed": False,
                    "model_recomputed": False,
                    "answer_synthesis_invoked": False,
                    "cost": unknown_cost(),
                })
                return result
            build = self.builder.enqueue(
                investigation_id=scope.investigation_id,
                source_id=scope.source_id,
                fingerprint=fingerprint,
                stages=initial.stages,
                scope=initial.as_scope(),
                build_id=self._build_id(scope, initial, fingerprint),
            )
            build = self.builder.run(build["build_id"])
            computed = set(build["completed_stages"]) - set(build.get("reused_stages", ()))
            media_recomputed = bool(computed)
            model_recomputed = bool(computed & _MODEL_STAGES)
            if build["status"] != "ready":
                result = compact_query_result(
                    None,
                    model_free_text=build.get("model_free_text"),
                    dropped_counts=dropped_counts,
                    recovery_refs=recovery_refs,
                )
                result.update({
                    "status": "blocked",
                    "reason_code": build.get("reason_code") or "catalog_build_failed",
                    "incremental": initial.to_dict(),
                    "build": build,
                    "media_recomputed": media_recomputed,
                    "model_recomputed": model_recomputed,
                    "answer_synthesis_invoked": False,
                    "cost": copy.deepcopy(build["cost"]),
                })
                return result

        # Re-project after BUILD.  A ready stage without the requested actual coverage
        # is partial, never an invented full answer.
        current = self.plan(scope)
        if current.gaps:
            result = compact_query_result(
                None,
                model_free_text=(build or {}).get("model_free_text"),
                dropped_counts=dropped_counts,
                recovery_refs=recovery_refs,
            )
            result.update({
                "status": "partial",
                "reason_code": "coverage_incomplete",
                "incremental": current.to_dict(),
                "build": build,
                "media_recomputed": media_recomputed,
                "model_recomputed": model_recomputed,
                "answer_synthesis_invoked": False,
                "cost": copy.deepcopy((build or {}).get("cost") or unknown_cost()),
            })
            return result

        context = {
            "scope": scope,
            "initial_incremental": initial.to_dict(),
            "incremental": current.to_dict(),
            "reused": copy.deepcopy(current.reused),
            "build": build,
        }
        payload = answer(context) if answer is not None else None
        result = compact_query_result(
            payload,
            model_free_text=(build or {}).get("model_free_text"),
            dropped_counts=dropped_counts,
            recovery_refs=recovery_refs,
        )
        result.update({
            "status": "answered" if answer is not None else "ready",
            "incremental": current.to_dict(),
            "build": build,
            "media_recomputed": media_recomputed,
            "model_recomputed": model_recomputed,
            "answer_synthesis_invoked": answer is not None,
            "cost": copy.deepcopy((build or {}).get("cost") or unknown_cost()),
        })
        return result


__all__ = [
    "IncrementalPlan",
    "IncrementalQuery",
    "QueryScope",
    "compact_query_result",
    "disclose_model_free_text",
]
