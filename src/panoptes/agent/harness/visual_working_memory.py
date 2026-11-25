"""045 T027: VisualWorkingMemory and ContextEngine processor.

Implements controllable Visual Working Memory projected over ``WorkingSet`` and
``EvidenceGraph`` (Constitution XI) without creating a second database truth store:

1. **Pinned high-evidence cards** (``PinnedVisualCard``): retains ``ArtifactRef`` and
   ``SourceFrameLocator`` handles across context folding.
2. **Pinned negative spans** (``NegativeMemorySpan``): exempts verified negative
   assessments and fine-inspected spans from folding so the agent does not re-scan
   already verified intervals.
3. **Retraction eviction** (``RetractedMemoryRef``): reconciles against
   ``WorkingSet.invalidations`` and superseded/withdrawn Claims in ``EvidenceGraph``
   on every ``BEFORE_MODEL_CALL`` / ``on_get_context_window``, immediately evicting
   retracted assertions from active working memory.
4. **Folding declaration** (``FoldingDeclaration``): explicitly declares folded
   observations, preserved pointer counts, and token estimates when budget folding
   is applied.
"""
from __future__ import annotations

from collections.abc import Callable

import copy
import json
import re
import threading
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Mapping, Sequence

from .rails import RailTraceEmitter

MEMORY_SCHEMA_VERSION = "045.visual-working-memory@1"
SOFT_ACTIVE_CONTEXT_TARGET_TOKENS = 128_000
AUTO_UNMOUNT_CONTEXT_THRESHOLD_TOKENS = 256_000


def _estimate_tokens(text: str) -> int:
    if not text:
        return 0
    return max(1, (len(text.encode("utf-8")) + 3) // 4)


@dataclass(frozen=True)
class PinnedVisualCard:
    observation_id: str
    source_id: str
    window: dict[str, Any]
    artifact_ref: dict[str, Any]
    source_frame: dict[str, Any]
    roi: dict[str, Any]
    summary_zh: str
    summary_en: str
    pinned_reason: str
    pinned_at_revision: int
    coverage_id: str | None = None
    linked_claim_ids: tuple[str, ...] = ()
    linked_hypothesis_ids: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "observation_id": self.observation_id,
            "coverage_id": self.coverage_id,
            "source_id": self.source_id,
            "window": copy.deepcopy(self.window),
            "artifact_ref": copy.deepcopy(self.artifact_ref),
            "source_frame": copy.deepcopy(self.source_frame),
            "roi": copy.deepcopy(self.roi),
            "summary_zh": self.summary_zh,
            "summary_en": self.summary_en,
            "pinned_reason": self.pinned_reason,
            "pinned_at_revision": int(self.pinned_at_revision),
        }


@dataclass(frozen=True)
class NegativeMemorySpan:
    question_id: str
    source_id: str
    window: dict[str, Any]
    roi: dict[str, Any]
    coverage_id: str
    negative_ready: bool
    max_gap_s: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "question_id": self.question_id,
            "source_id": self.source_id,
            "window": copy.deepcopy(self.window),
            "roi": copy.deepcopy(self.roi),
            "coverage_id": self.coverage_id,
            "max_gap_s": self.max_gap_s,
            "negative_ready": bool(self.negative_ready),
        }


@dataclass(frozen=True)
class RetractedMemoryRef:
    ref_kind: str
    ref_id: str
    status: str
    reason_code: str
    superseded_by_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "ref_kind": self.ref_kind,
            "ref_id": self.ref_id,
            "superseded_by_id": self.superseded_by_id,
            "status": self.status,
            "reason_code": self.reason_code,
        }


@dataclass(frozen=True)
class FoldingDeclaration:
    applied: bool
    folded_observation_ids: tuple[str, ...] = ()
    preserved_pointer_count: int = 0
    pinned_negative_count: int = 0
    retracted_evicted_count: int = 0
    token_budget_target: int | None = None
    token_estimate_before: int | None = None
    token_estimate_after: int | None = None
    declared_at: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "applied": bool(self.applied),
            "folded_observation_ids": list(self.folded_observation_ids),
            "preserved_pointer_count": int(self.preserved_pointer_count),
            "pinned_negative_count": int(self.pinned_negative_count),
            "retracted_evicted_count": int(self.retracted_evicted_count),
            "token_budget_target": self.token_budget_target,
            "token_estimate_before": self.token_estimate_before,
            "token_estimate_after": self.token_estimate_after,
            "declared_at": self.declared_at,
        }


@dataclass
class VisualWorkingMemory:
    investigation_id: str
    working_set_revision: int = 0
    pinned_evidence: list[PinnedVisualCard] = field(default_factory=list)
    entity_cards: list[dict[str, Any]] = field(default_factory=list)
    pinned_negative_spans: list[NegativeMemorySpan] = field(default_factory=list)
    retracted_items: list[RetractedMemoryRef] = field(default_factory=list)
    folding_declaration: FoldingDeclaration = field(
        default_factory=lambda: FoldingDeclaration(applied=False),
    )

    def to_dict(self) -> dict[str, Any]:
        return {
            "memory_schema_version": MEMORY_SCHEMA_VERSION,
            "investigation_id": self.investigation_id,
            "working_set_revision": int(self.working_set_revision),
            "pinned_evidence": [card.to_dict() for card in self.pinned_evidence],
            "entity_cards": copy.deepcopy(self.entity_cards),
            "pinned_negative_spans": [span.to_dict() for span in self.pinned_negative_spans],
            "retracted_items": [item.to_dict() for item in self.retracted_items],
            "folding_declaration": self.folding_declaration.to_dict(),
        }


class VisualWorkingMemoryProcessor:
    """Controllable Visual Working Memory processor compatible with openjiuwen ContextEngine."""

    def __init__(
        self,
        *,
        investigation_id: str,
        token_budget_target: int = 3200,
        max_unfolded_observations: int = 8,
        keep_recent_tool_messages: int = 2,
        trace_emitter: RailTraceEmitter | None = None,
        working_set_provider: Callable[[], Any] | None = None,
        evidence_graph_provider: Callable[[], Any] | None = None,
        on_compression: Callable[[FoldingDeclaration], None] | None = None,
        planning_hints_provider: Callable[[], str] | None = None,
        dynamic_context_provider: Callable[[], str] | None = None,
        belief_map: Any = None,
    ) -> None:
        self.investigation_id = str(investigation_id or "inv_default")
        self.token_budget_target = max(256, int(token_budget_target))
        self.max_unfolded_observations = max(2, int(max_unfolded_observations))
        self.keep_recent_tool_messages = max(1, int(keep_recent_tool_messages))
        self.trace_emitter = trace_emitter
        self.working_set_provider = working_set_provider
        self.evidence_graph_provider = evidence_graph_provider
        self.on_compression = on_compression
        self.planning_hints_provider = planning_hints_provider
        self.dynamic_context_provider = dynamic_context_provider
        self.belief_map = belief_map
        self._reset_retracted_ids: set[str] = set()
        self.open_bookmarks: list[dict[str, Any]] = []
        self.memory = VisualWorkingMemory(investigation_id=self.investigation_id)
        self._unfolded_notes: dict[str, dict[str, Any]] = {}
        self._mounted_segments: dict[str, dict[str, Any]] = {}
        self._unmounted_segment_ids: set[str] = set()
        self._evicted_obs_ids: set[str] = set()
        self._evicted_tokens: set[str] = set()
        self._last_emitted_fold_key: tuple[int, tuple[str, ...]] | None = None
        self._last_compression_key: tuple[str, ...] | None = None
        self._dynamic_planning_hints: str = ""
        self._dynamic_runtime_context: str = ""

    def mount_segment(
        self,
        *,
        segment_id: str,
        source_id: str,
        t_start: float,
        t_end: float,
        summary_text: str,
        archive_observation_id: str | None = None,
    ) -> dict[str, Any]:
        """059 T025: Mount one segment summary into active prompt context without cumulative limit."""
        sid = str(segment_id or "").strip()
        if not sid:
            raise ValueError("segment_id is required")
        clean_text = " ".join(str(summary_text or "").split())[:2400]
        entry = {
            "segment_id": sid,
            "source_id": str(source_id or "unknown"),
            "t_start": round(float(t_start or 0.0), 3),
            "t_end": round(float(t_end or 0.0), 3),
            "summary": clean_text,
            "token_estimate": _estimate_tokens(clean_text),
            "state": "mounted",
            "archive_observation_id": archive_observation_id,
        }
        self._mounted_segments[sid] = entry
        self._unmounted_segment_ids.discard(sid)
        return dict(entry)

    def unmount_segment(
        self,
        *,
        segment_id: str,
        archive_observation_id: str | None = None,
    ) -> dict[str, Any]:
        """059 T025: Remove segment prose from subsequent LLM messages while keeping Trace/DB intact."""
        sid = str(segment_id or "").strip()
        removed = self._mounted_segments.pop(sid, None)
        self._unmounted_segment_ids.add(sid)
        return {
            "segment_id": sid,
            "state": "unmounted",
            "was_mounted": removed is not None,
            "freed_tokens": int((removed or {}).get("token_estimate") or 0),
            "archive_observation_id": archive_observation_id or (removed or {}).get("archive_observation_id"),
            "mounted_count": len(self._mounted_segments),
        }

    def set_dynamic_planning_hints(self, text: str) -> None:
        """Receive dynamic planning hints from TaskPlanningRail for tail injection."""
        self._dynamic_planning_hints = str(text or "").strip()

    def set_dynamic_runtime_context(self, text: str) -> None:
        """061 P2: Receive cross-turn dynamic context for [RuntimeDynamicContext] tail injection."""
        self._dynamic_runtime_context = str(text or "").strip()

    def record_observation(
        self,
        *,
        observation_id: str,
        source_id: str,
        window: Mapping[str, Any],
        artifact_ref: Mapping[str, Any],
        source_frame: Mapping[str, Any],
        roi: Mapping[str, Any] | None = None,
        summary_zh: str,
        summary_en: str,
        detail_text: str = "",
        pinned_reason: str = "high_evidence",
        working_set_revision: int = 1,
        coverage_id: str | None = None,
        linked_claim_ids: Sequence[str] = (),
        linked_hypothesis_ids: Sequence[str] = (),
        pin: bool = True,
    ) -> None:
        self.memory.working_set_revision = max(
            self.memory.working_set_revision, int(working_set_revision),
        )
        if pin:
            existing_ids = {item.observation_id for item in self.memory.pinned_evidence}
            if observation_id not in existing_ids:
                self.memory.pinned_evidence.append(
                    PinnedVisualCard(
                        observation_id=str(observation_id),
                        coverage_id=coverage_id,
                        source_id=str(source_id),
                        window=dict(window),
                        artifact_ref=dict(artifact_ref),
                        source_frame=dict(source_frame),
                        roi=dict(roi or {"kind": "full_frame"}),
                        summary_zh=str(summary_zh or observation_id),
                        summary_en=str(summary_en or summary_zh or observation_id),
                        pinned_reason=pinned_reason if pinned_reason in {
                            "high_evidence", "active_hypothesis", "boundary_anchor", "user_referenced",
                        } else "high_evidence",
                        pinned_at_revision=int(working_set_revision),
                        linked_claim_ids=tuple(str(cid) for cid in linked_claim_ids if str(cid)),
                        linked_hypothesis_ids=tuple(str(hid) for hid in linked_hypothesis_ids if str(hid)),
                    )
                )
        self._unfolded_notes[str(observation_id)] = {
            "observation_id": str(observation_id),
            "coverage_id": coverage_id,
            "source_id": str(source_id),
            "window": dict(window),
            "artifact_ref": dict(artifact_ref),
            "source_frame": dict(source_frame),
            "summary_zh": str(summary_zh or ""),
            "summary_en": str(summary_en or ""),
            "detail_text": str(detail_text or summary_zh or summary_en or ""),
            "linked_claim_ids": tuple(str(cid) for cid in linked_claim_ids if str(cid)),
            "linked_hypothesis_ids": tuple(str(hid) for hid in linked_hypothesis_ids if str(hid)),
        }

    def sync_working_set(
        self,
        working_set: Any,
        *,
        evidence_graph: Any = None,
    ) -> VisualWorkingMemory:
        """Reconcile entities, negative spans, and invalidations/retractions from WorkingSet."""
        rev = int(getattr(working_set, "revision", 0) or 0)
        self.memory.working_set_revision = max(self.memory.working_set_revision, rev)

        # 1. Collect retracted / superseded / falsified claims & hypotheses
        retracted_ids: set[str] = set()
        retracted_obs_ids: set[str] = set()
        retracted_refs: dict[str, RetractedMemoryRef] = {
            item.ref_id: item for item in self.memory.retracted_items
        }

        for inv in getattr(working_set, "invalidations", ()) or ():
            affected = getattr(inv, "affected_refs", None)
            if affected is None and isinstance(inv, Mapping):
                affected = inv.get("affected_refs", ())
            reason_code = (
                getattr(inv, "reason_code", None)
                or (inv.get("reason_code") if isinstance(inv, Mapping) else None)
                or "invalidated"
            )
            for ref in affected or ():
                ref_str = str(ref)
                if ref_str.startswith("obs_"):
                    retracted_obs_ids.add(ref_str)
                elif ref_str.startswith("hyp_"):
                    retracted_ids.add(ref_str)
                    retracted_refs[ref_str] = RetractedMemoryRef(
                        ref_kind="hypothesis",
                        ref_id=ref_str,
                        status="retracted",
                        reason_code=str(reason_code),
                    )
                else:
                    retracted_ids.add(ref_str)
                    retracted_refs[ref_str] = RetractedMemoryRef(
                        ref_kind="claim",
                        ref_id=ref_str,
                        status="retracted",
                        reason_code=str(reason_code),
                    )

        # Check HypothesisSet for falsified/withdrawn hypotheses
        hyp_set = getattr(working_set, "hypothesis_set", None)
        for hyp in getattr(hyp_set, "hypotheses", ()) or ():
            hid = str(getattr(hyp, "hypothesis_id", "") or (hyp.get("hypothesis_id") if isinstance(hyp, Mapping) else ""))
            hstatus = str(getattr(hyp, "status", "") or (hyp.get("status") if isinstance(hyp, Mapping) else ""))
            if hid and hstatus in {"falsified", "withdrawn"}:
                retracted_ids.add(hid)
                retracted_refs[hid] = RetractedMemoryRef(
                    ref_kind="hypothesis",
                    ref_id=hid,
                    status="falsified" if hstatus == "falsified" else "retracted",
                    reason_code=f"hypothesis_{hstatus}",
                )

        # Check EvidenceGraph for withdrawn or superseded claims
        if evidence_graph is not None:
            claims = getattr(evidence_graph, "claims", ()) or ()
            for clm in claims:
                cid = str(getattr(clm, "claim_id", "") or (clm.get("claim_id") if isinstance(clm, Mapping) else ""))
                lstate = str(
                    getattr(clm, "lifecycle_state", "")
                    or (clm.get("lifecycle_state") if isinstance(clm, Mapping) else "")
                )
                supersedes = (
                    getattr(clm, "supersedes", ())
                    or (clm.get("supersedes", ()) if isinstance(clm, Mapping) else ())
                )
                if cid and lstate == "withdrawn":
                    retracted_ids.add(cid)
                    retracted_refs[cid] = RetractedMemoryRef(
                        ref_kind="claim",
                        ref_id=cid,
                        status="retracted",
                        reason_code="claim_withdrawn",
                    )
                for old_id in supersedes or ():
                    old_str = str(old_id)
                    retracted_ids.add(old_str)
                    retracted_refs[old_str] = RetractedMemoryRef(
                        ref_kind="claim",
                        ref_id=old_str,
                        superseded_by_id=cid or None,
                        status="superseded",
                        reason_code="claim_superseded",
                    )

        self.memory.retracted_items = list(retracted_refs.values())
        if self.belief_map is not None:
            for item in self.memory.retracted_items:
                rid = str(item.ref_id or "").strip()
                if rid and rid not in self._reset_retracted_ids:
                    self._reset_retracted_ids.add(rid)
                    try:
                        self.belief_map.reset_hypothesis_entropy(
                            rid,
                            reason=str(item.reason_code or item.status or "retracted"),
                        )
                    except Exception:  # noqa: BLE001
                        pass

        # 2. Evict any pinned cards or unfolded notes exclusively bound to retracted claims/hypotheses/observations
        kept_pinned: list[PinnedVisualCard] = []
        evicted_count = 0
        for card in self.memory.pinned_evidence:
            if card.observation_id in retracted_obs_ids:
                evicted_count += 1
                continue
            if card.linked_claim_ids and set(card.linked_claim_ids).issubset(retracted_ids):
                evicted_count += 1
                continue
            if card.linked_hypothesis_ids and set(card.linked_hypothesis_ids).issubset(retracted_ids):
                evicted_count += 1
                continue
            kept_pinned.append(card)
        self.memory.pinned_evidence = kept_pinned

        for obs_id in list(self._unfolded_notes):
            note = self._unfolded_notes[obs_id]
            if obs_id in retracted_obs_ids:
                self._unfolded_notes.pop(obs_id, None)
                evicted_count += 1
                continue
            cids = note.get("linked_claim_ids") or ()
            hids = note.get("linked_hypothesis_ids") or ()
            if (cids and set(cids).issubset(retracted_ids)) or (hids and set(hids).issubset(retracted_ids)):
                self._unfolded_notes.pop(obs_id, None)
                evicted_count += 1

        # 3. Sync negative spans (folding-exempt) from CoverageCube
        cube = getattr(working_set, "coverage_cube", None) or {}
        if isinstance(cube, Mapping):
            neg_list = cube.get("negative_assessments") or []
            records = cube.get("records") or []
        else:
            neg_list = getattr(cube, "negative_assessments", ()) or ()
            records = getattr(cube, "records", ()) or ()

        # 054 FR-003 (D3): Do NOT pollute [NEG] slots with normal `partition == "inspected"`
        # fine-inspection records; rebuild explicit negative spans from real negative assessments
        # or explicitly verified negative coverage controls only.
        rebuilt_neg: dict[str, NegativeMemorySpan] = {}
        for neg in neg_list:
            d = dict(neg) if isinstance(neg, Mapping) else neg.model_dump(mode="json")
            cov_id = str(d.get("assessment_id") or d.get("claim_id") or "")
            if not cov_id:
                continue
            rebuilt_neg[cov_id] = NegativeMemorySpan(
                question_id=str(d.get("question_id") or "q_turn_1"),
                source_id=str(d.get("source_id") or "unknown"),
                window=dict(d.get("window") or {}),
                roi=dict(d.get("roi") or {"kind": "full_frame"}),
                coverage_id=cov_id,
                max_gap_s=d.get("max_gap_s"),
                negative_ready=bool(d.get("negative_ready", True)),
            )
        for rec in records:
            d = dict(rec) if isinstance(rec, Mapping) else rec.model_dump(mode="json")
            ctrl = d.get("control") if isinstance(d.get("control"), Mapping) else {}
            explicit_neg = bool(d.get("negative_checked")) or str(ctrl.get("status") or "") == "verified_negative"
            if explicit_neg and d.get("semantic_status") == "succeeded" and d.get("record_status") == "committed":
                cov_id = str(d.get("coverage_id") or "")
                if cov_id and cov_id not in rebuilt_neg:
                    rebuilt_neg[cov_id] = NegativeMemorySpan(
                        question_id=str(d.get("question_id") or "q_turn_1"),
                        source_id=str(d.get("source_id") or "unknown"),
                        window=dict(d.get("window") or {}),
                        roi=dict(d.get("roi") or {"kind": "full_frame"}),
                        coverage_id=cov_id,
                        max_gap_s=d.get("max_gap_s"),
                        negative_ready=True,
                    )
        self.memory.pinned_negative_spans = list(rebuilt_neg.values())

        # 4. Sync entity cards from WorkingSet.entity_graph
        eg = getattr(working_set, "entity_graph", None) or {}
        entities = eg.get("entities", ()) if isinstance(eg, Mapping) else getattr(eg, "entities", ())
        cards: list[dict[str, Any]] = []
        for ent in entities or ():
            ed = dict(ent) if isinstance(ent, Mapping) else ent.model_dump(mode="json")
            cards.append({
                "entity_id": str(ed.get("entity_id") or ed.get("id") or ""),
                "identity_state": str(ed.get("identity_state") or ed.get("state") or "candidate"),
                "tracklet_refs": list(ed.get("tracklet_ids") or ed.get("tracklet_refs") or ()),
            })
        self.memory.entity_cards = cards

        # 5. 059 T020: Sync open VisualBookmarks from WorkingSet.bookmarks (folding-exempt)
        raw_bookmarks = getattr(working_set, "bookmarks", ()) or ()
        open_bm: list[dict[str, Any]] = []
        for bm in raw_bookmarks:
            bd = dict(bm) if isinstance(bm, Mapping) else bm.model_dump(mode="json")
            if str(bd.get("status") or "open") != "open":
                continue
            bid = str(bd.get("bookmark_id") or "").strip()
            if not bid:
                continue
            open_bm.append({
                "bookmark_id": bid,
                "source_id": str(bd.get("source_id") or ""),
                "t_start": float(bd.get("t_start") or 0.0),
                "t_end": float(bd.get("t_end") or 0.0),
                "priority": str(bd.get("priority") or "high"),
                "target_handle": bd.get("target_handle"),
                "note": " ".join(str(bd.get("note") or "").split())[:90],
            })
        self.open_bookmarks = open_bm

        if evicted_count and self.trace_emitter is not None:
            self.trace_emitter.emit(
                rail_id="visual_working_memory",
                hook_event="BEFORE_MODEL_CALL",
                working_set_revision=self.memory.working_set_revision,
                action_taken="evict_retracted_assertions",
                reason={
                    "code": "retracted_memory_evicted",
                    "evicted_count": evicted_count,
                    "retracted_ids": sorted(retracted_ids | retracted_obs_ids),
                },
            )
        return self.memory

    def on_get_context_window(
        self,
        *,
        working_set: Any = None,
        evidence_graph: Any = None,
        lang: str = "zh",
        emit_trace: bool = True,
    ) -> dict[str, Any]:
        """Fold redundant observation prose when exceeding budget while preserving all pointers."""
        ws = working_set if working_set is not None else (
            self.working_set_provider() if self.working_set_provider is not None else None
        )
        eg = evidence_graph if evidence_graph is not None else (
            self.evidence_graph_provider() if self.evidence_graph_provider is not None else None
        )
        if ws is not None:
            self.sync_working_set(ws, evidence_graph=eg)

        for item in self.memory.retracted_items:
            if item.ref_id:
                self._evicted_tokens.add(str(item.ref_id))

        raw_blocks = [
            f"[{obs_id}] {note['detail_text']}"
            for obs_id, note in self._unfolded_notes.items()
        ]
        pinned_blocks = [
            (
                f"[PIN {card.observation_id} frame={card.source_frame.get('presentation_index')} "
                f"art={card.artifact_ref.get('artifact_id')}"
                + (f" src={card.source_id}" if card.source_id else "")
                + f"] {card.summary_zh if lang != 'en' else card.summary_en}"
            )
            for card in self.memory.pinned_evidence
        ]
        neg_blocks = [
            (
                f"[NEG {span.coverage_id} {span.window.get('t_start')}-{span.window.get('t_end')}s "
                f"ready={span.negative_ready}]"
                + (f" src={span.source_id}" if span.source_id else "")
            )
            for span in self.memory.pinned_negative_spans
        ]
        bm_blocks = (
            [
                "[OPEN BOOKMARKS]",
                *[
                    f"[BOOKMARK {bm['bookmark_id']} {bm['source_id']} "
                    f"{bm['t_start']:.1f}-{bm['t_end']:.1f}s prio={bm['priority']}"
                    + (f" handle={bm['target_handle']}" if bm.get("target_handle") else "")
                    + f"] {bm['note']}"
                    for bm in self.open_bookmarks
                ],
            ]
            if self.open_bookmarks
            else []
        )

        full_text = "\n".join([*bm_blocks, *pinned_blocks, *neg_blocks, *raw_blocks])
        tokens_before = _estimate_tokens(full_text)

        need_fold = (
            tokens_before > self.token_budget_target
            or len(self._unfolded_notes) > self.max_unfolded_observations
        )
        folded_ids: list[str] = []
        active_notes: list[str] = []
        items = list(self._unfolded_notes.items())
        keep_recent = max(2, min(int(self.keep_recent_tool_messages or 2), len(items)))
        if need_fold and len(items) > keep_recent:
            for obs_id, note in items[:-keep_recent]:
                folded_ids.append(obs_id)
                short = note["summary_zh"] if lang != "en" else note["summary_en"]
                digest = " ".join(str(short or "").split())[:280]
                active_notes.append(
                    f"[FOLDED {obs_id} art={note['artifact_ref'].get('artifact_id')} "
                    f"pts={note['source_frame'].get('presentation_index')}] {digest}"
                )
            for obs_id, note in items[-keep_recent:]:
                active_notes.append(f"[{obs_id}] {note['detail_text']}")
        else:
            active_notes = raw_blocks

        rendered = "\n".join([*bm_blocks, *pinned_blocks, *neg_blocks, *active_notes])
        tokens_after = _estimate_tokens(rendered)
        now_iso = datetime.now(UTC).isoformat().replace("+00:00", "Z")
        declaration = FoldingDeclaration(
            applied=bool(folded_ids),
            folded_observation_ids=tuple(folded_ids),
            preserved_pointer_count=len(self.memory.pinned_evidence),
            pinned_negative_count=len(self.memory.pinned_negative_spans),
            retracted_evicted_count=len(self.memory.retracted_items),
            token_budget_target=self.token_budget_target,
            token_estimate_before=tokens_before,
            token_estimate_after=tokens_after,
            declared_at=now_iso if folded_ids else None,
        )
        self.memory.folding_declaration = declaration
        if declaration.applied:
            comp_key = tuple(sorted(set(declaration.folded_observation_ids)))
            if comp_key != self._last_compression_key:
                self._last_compression_key = comp_key
                if self.on_compression is not None:
                    self.on_compression(declaration)
        if emit_trace and folded_ids and self.trace_emitter is not None:
            fold_key = (
                int(self.memory.working_set_revision),
                tuple(sorted({str(fid) for fid in folded_ids if str(fid)})),
            )
            if fold_key != self._last_emitted_fold_key:
                self._last_emitted_fold_key = fold_key
                self.trace_emitter.emit(
                    rail_id="visual_working_memory",
                    hook_event="ON_GET_CONTEXT_WINDOW",
                    working_set_revision=self.memory.working_set_revision,
                    action_taken="fold_observations_preserve_pointers",
                    reason={
                        "code": "context_budget_folded",
                        "folded_count": len(folded_ids),
                        "preserved_pointer_count": len(self.memory.pinned_evidence),
                        "pinned_negative_count": len(self.memory.pinned_negative_spans),
                    },
                )
        return {
            "rendered_context": rendered,
            "memory": self.memory.to_dict(),
            "folding_declaration": declaration.to_dict(),
        }

    @staticmethod
    def _pack_priority_memory(rendered_mem: str, *, max_chars: int) -> str:
        """Pack rendered C1/C2 lines under ``max_chars`` without dropping tail notes or [NEG] spans.

        Allocation priority (053 FR-010):
        1. ``[NEG ...]`` negative-evidence anchors (chronological);
        2. Recent unfolded active observations (newest first so live context survives);
        3. Recent ``[FOLDED ...]`` pointers (newest first);
        4. Older ``[PIN ...]`` cards (newest first) filling any remaining budget.
        Selected lines are emitted in canonical order ``pin + neg + folded + raw``.
        """
        if max_chars <= 0 or len(rendered_mem) <= max_chars:
            return rendered_mem
        indexed_lines = list(enumerate(rendered_mem.splitlines()))
        bookmarks: list[tuple[int, str]] = []
        pins: list[tuple[int, str]] = []
        negs: list[tuple[int, str]] = []
        folded: list[tuple[int, str]] = []
        raws: list[tuple[int, str]] = []
        for idx, line in indexed_lines:
            if line == "[OPEN BOOKMARKS]" or line.startswith("[BOOKMARK "):
                bookmarks.append((idx, line))
            elif line.startswith("[PIN "):
                pins.append((idx, line))
            elif line.startswith("[NEG "):
                negs.append((idx, line))
            elif line.startswith("[FOLDED "):
                folded.append((idx, line))
            else:
                raws.append((idx, line))

        selected_idx: dict[int, str] = {}
        used_chars = 0

        def _extract_source_id(line: str) -> str:
            m = re.search(r"\bsrc=([^\s\]]+)", line)
            if m:
                return m.group(1)
            if line.startswith("[BOOKMARK "):
                parts = line.split()
                if len(parts) >= 3 and not parts[2].endswith("s"):
                    return parts[2]
            return ""

        def _add_candidate(idx: int, line: str, *, force_cap: int | None = None) -> bool:
            nonlocal used_chars
            if idx in selected_idx:
                return True
            sep = 1 if selected_idx else 0
            remaining = max_chars - used_chars - sep
            if remaining <= 0:
                return False
            cap = min(remaining, force_cap) if force_cap is not None else remaining
            if len(line) <= cap:
                selected_idx[idx] = line
                used_chars += sep + len(line)
                return True
            if force_cap is not None or not selected_idx or idx in {c[0] for c in negs} or idx in {c[0] for c in bookmarks}:
                clipped = line[:cap]
                if not clipped:
                    return False
                selected_idx[idx] = clipped
                used_chars += sep + len(clipped)
                return True
            return False

        distinct_sources: list[str] = []
        seen_src: set[str] = set()
        for _idx, ln in indexed_lines:
            sid = _extract_source_id(ln)
            if sid and sid not in seen_src:
                seen_src.add(sid)
                distinct_sources.append(sid)

        if len(distinct_sources) > 1:
            fair_cap = max(84, (max_chars - 24) // max(2, len(distinct_sources) + 1))
            per_source_pool: list[tuple[int, str]] = [
                *(c for c in bookmarks if c[1] != "[OPEN BOOKMARKS]"),
                *negs,
                *reversed(raws),
                *reversed(folded),
                *reversed(pins),
            ]
            for sid in distinct_sources:
                for c_idx, c_line in per_source_pool:
                    if _extract_source_id(c_line) == sid:
                        if c_line.startswith("[BOOKMARK ") and bookmarks and bookmarks[0][1] == "[OPEN BOOKMARKS]":
                            _add_candidate(bookmarks[0][0], bookmarks[0][1])
                        _add_candidate(c_idx, c_line, force_cap=fair_cap)
                        break

        def _take_lines(candidates: list[tuple[int, str]], *, reverse_order: bool) -> None:
            seq = list(reversed(candidates)) if reverse_order else candidates
            for idx, line in seq:
                if used_chars >= max_chars:
                    break
                _add_candidate(idx, line)

        _take_lines(bookmarks, reverse_order=False)
        _take_lines(negs, reverse_order=False)
        _take_lines(raws, reverse_order=True)
        _take_lines(folded, reverse_order=True)
        _take_lines(pins, reverse_order=True)

        if not selected_idx:
            return rendered_mem[-max_chars:]
        return "\n".join(line for _, line in sorted(selected_idx.items()))

    def apply_to_context_window(
        self,
        context_window: Any,
        *,
        working_set: Any = None,
        evidence_graph: Any = None,
        lang: str = "zh",
    ) -> dict[str, Any]:
        """Mutate an actual openjiuwen ContextWindow before LLM invocation.

        Performs live budget-constrained folding of stale ToolMessages (preserving
        `tool_call_id` and pointer refs), strips retracted Claim/Hypothesis text,
        and appends ONE bounded `[VisualWorkingMemory]` + `[DynamicPlanningHints]`
        UserMessage at the tail so `messages[0]` and history prefixes keep KV Cache.
        """
        from openjiuwen.core.foundation.llm import UserMessage

        prev_folded_ids = tuple(self.memory.folding_declaration.folded_observation_ids)
        summary = self.on_get_context_window(
            working_set=working_set,
            evidence_graph=evidence_graph,
            lang=lang,
            emit_trace=False,
        )
        sys_msgs = list(getattr(context_window, "system_messages", ()) or ())
        ctx_msgs = list(getattr(context_window, "context_messages", ()) or ())
        tokens_before = sum(_message_tokens(m) for m in [*sys_msgs, *ctx_msgs])

        # Fold older ToolMessages:
        # 049 FR-011: Trigger immediate token-threshold folding even when tool_indices <= keep_recent
        # (fixes the legacy keep_recent=24 deadlock that let context explode to 223K tokens),
        # while always preserving at least the most recent 1-2 tool outputs verbatim.
        tool_indices = [i for i, m in enumerate(ctx_msgs) if str(getattr(m, "role", "")) == "tool"]
        over_token_budget = tokens_before > self.token_budget_target
        over_count_budget = len(tool_indices) > self.keep_recent_tool_messages
        folded_msg_ids: list[str] = []
        evicted_msgs = 0
        retracted_terms = {
            str(item.ref_id)
            for item in self.memory.retracted_items
            if str(item.ref_id)
        } | self._evicted_obs_ids | self._evicted_tokens

        new_ctx_msgs = list(ctx_msgs)
        foldable_tool_indices: set[int] = set()
        if over_count_budget:
            foldable_tool_indices.update(tool_indices[:-self.keep_recent_tool_messages])
        if over_token_budget and len(tool_indices) >= 2:
            # Progressively fold oldest tool messages beyond the latest verbatim message(s)
            # until estimated tokens fit under token_budget_target (keeping >=1 latest verbatim).
            running_tokens = tokens_before
            keep_floor = 1 if self.token_budget_target < 1000 else min(2, len(tool_indices) - 1)
            for t_idx in tool_indices[:-keep_floor]:
                if t_idx in foldable_tool_indices:
                    continue
                if running_tokens <= self.token_budget_target:
                    break
                cur_txt = _message_text(new_ctx_msgs[t_idx])
                if len(cur_txt) > 140 and "[FOLDED_TOOL" not in cur_txt:
                    foldable_tool_indices.add(t_idx)
                    running_tokens = max(0, running_tokens - max(0, _estimate_tokens(cur_txt) - 45))
        running_tokens = tokens_before
        for idx in range(len(new_ctx_msgs)):
            msg = new_ctx_msgs[idx]
            raw_txt = _message_text(msg)
            if not raw_txt:
                continue
            updated_txt = raw_txt
            msg_modified = False
            if retracted_terms:
                for term in sorted(retracted_terms, key=len, reverse=True):
                    if term and term in updated_txt:
                        updated_txt = updated_txt.replace(term, f"[EVICTED:{term}]")
                        msg_modified = True
                if msg_modified and idx in foldable_tool_indices:
                    evicted_msgs += 1
            if idx in foldable_tool_indices and len(updated_txt) > 140 and "[FOLDED_TOOL" not in updated_txt:
                compact = _fold_tool_message_text(updated_txt, lang=lang)
                if len(compact) < len(updated_txt):
                    running_tokens = max(0, running_tokens - max(0, _estimate_tokens(updated_txt) - _estimate_tokens(compact)))
                    updated_txt = compact
                    msg_modified = True
                    folded_msg_ids.append(str(getattr(msg, "tool_call_id", f"tool_{idx}")))
            if msg_modified:
                if hasattr(msg, "model_copy"):
                    new_ctx_msgs[idx] = msg.model_copy(update={"content": updated_txt})
                else:
                    msg.content = updated_txt

        # 061 P1: Condense stale verbose intermediate assistant turns if token pressure remains above budget.
        if running_tokens > self.token_budget_target:
            asst_indices = [
                i for i, m in enumerate(new_ctx_msgs)
                if str(getattr(m, "role", "")) == "assistant"
            ]
            keep_asst_floor = 1 if self.token_budget_target < 1000 else min(2, max(1, len(asst_indices) - 1))
            if len(asst_indices) > keep_asst_floor:
                for a_idx in asst_indices[:-keep_asst_floor]:
                    if running_tokens <= self.token_budget_target:
                        break
                    msg = new_ctx_msgs[a_idx]
                    raw_txt = _message_text(msg)
                    if len(raw_txt) > 320 and "[FOLDED_ASSISTANT" not in raw_txt:
                        snippet = _extract_salient_observation_snippet(raw_txt, max_chars=220)
                        compact_asst = f"[FOLDED_ASSISTANT len={len(raw_txt)}] {snippet}"
                        if len(compact_asst) < len(raw_txt):
                            running_tokens = max(
                                0,
                                running_tokens - max(0, _estimate_tokens(raw_txt) - _estimate_tokens(compact_asst)),
                            )
                            if hasattr(msg, "model_copy"):
                                new_ctx_msgs[a_idx] = msg.model_copy(update={"content": compact_asst})
                            else:
                                msg.content = compact_asst
                            folded_msg_ids.append(f"assistant_{a_idx}")

        # 054 FR-009 (D6a): Strip any legacy [VisualWorkingMemory] from system_messages so
        # messages[0] + conversation history keep immutable prefix KV Cache. Inject the
        # bounded working memory + dynamic planning hints at the trailing context tail.
        rendered_mem = str(summary.get("rendered_context") or "").strip()
        if not rendered_mem and (folded_msg_ids or prev_folded_ids or self.memory.folding_declaration.applied):
            folded_n = len(dict.fromkeys([*prev_folded_ids, *self.memory.folding_declaration.folded_observation_ids, *folded_msg_ids]))
            rendered_mem = (
                f"[VisualWorkingMemory rev={self.memory.working_set_revision}] "
                f"folded_tools={folded_n}"
            )
        new_sys_msgs = [
            m for m in sys_msgs
            if not _message_text(m).startswith("[VisualWorkingMemory")
        ]
        new_ctx_msgs = [
            m for m in new_ctx_msgs
            if not _is_dynamic_tail_message(m)
            and not any(
                f"[MOUNTED_SEG segment_id={sid}" in _message_text(m)
                or f"[MOUNTED_SEG {sid} " in _message_text(m)
                for sid in self._unmounted_segment_ids
            )
        ]
        # Dynamic 256K -> <=128K auto-unmount pressure on oldest mounted segments (054 FR-008: ZERO cumulative cutoff)
        auto_unmounted: list[str] = []
        est_active = sum(_message_tokens(m) for m in [*new_sys_msgs, *new_ctx_msgs]) + sum(
            int(seg.get("token_estimate") or 0) for seg in self._mounted_segments.values()
        )
        soft_cap = (
            min(self.token_budget_target, SOFT_ACTIVE_CONTEXT_TARGET_TOKENS)
            if self.token_budget_target >= SOFT_ACTIVE_CONTEXT_TARGET_TOKENS
            else SOFT_ACTIVE_CONTEXT_TARGET_TOKENS
        )
        pressure_cap = AUTO_UNMOUNT_CONTEXT_THRESHOLD_TOKENS if self.token_budget_target >= 1000 else self.token_budget_target
        if est_active > pressure_cap and self._mounted_segments:
            for sid in list(self._mounted_segments.keys()):
                if est_active <= soft_cap:
                    break
                info = self.unmount_segment(segment_id=sid)
                auto_unmounted.append(sid)
                est_active = max(0, est_active - int(info.get("freed_tokens") or 0))

        for seg in self._mounted_segments.values():
            seg_line = (
                f"[MOUNTED_SEG segment_id={seg['segment_id']} {seg['source_id']} "
                f"{seg['t_start']:.1f}-{seg['t_end']:.1f}s] {seg['summary']}"
            )
            new_ctx_msgs.append(UserMessage(content=seg_line))

        tail_blocks: list[str] = []
        if rendered_mem:
            max_mem_chars = min(18000, max(400, int(self.token_budget_target)))
            mem_body = self._pack_priority_memory(rendered_mem, max_chars=max_mem_chars)
            prev_body = getattr(self, "_last_rendered_mem_body", None)
            prev_block = getattr(self, "_last_rendered_mem_block", None)
            if prev_body == mem_body and prev_block:
                mem_block = prev_block
            else:
                mem_block = f"[VisualWorkingMemory rev={self.memory.working_set_revision}]\n{mem_body}"
                self._last_rendered_mem_body = mem_body
                self._last_rendered_mem_block = mem_block
            tail_blocks.append(mem_block)

        hints_raw = (
            self.planning_hints_provider()
            if self.planning_hints_provider is not None
            else self._dynamic_planning_hints
        )
        hints_txt = str(hints_raw or "").strip()
        if hints_txt:
            tail_blocks.append(f"[DynamicPlanningHints]\n{hints_txt[:3200]}")

        dyn_raw = (
            self.dynamic_context_provider()
            if self.dynamic_context_provider is not None
            else self._dynamic_runtime_context
        )
        dyn_txt = str(dyn_raw or "").strip()
        if dyn_txt:
            if not dyn_txt.startswith("[RuntimeDynamicContext]"):
                dyn_txt = f"[RuntimeDynamicContext]\n{dyn_txt}"
            tail_blocks.append(dyn_txt[:6000])

        injected_sys = bool(tail_blocks)
        if tail_blocks:
            new_ctx_msgs.append(UserMessage(content="\n\n".join(tail_blocks)))

        context_window.system_messages = new_sys_msgs
        context_window.context_messages = new_ctx_msgs
        tokens_after = sum(_message_tokens(m) for m in [*new_sys_msgs, *new_ctx_msgs])

        all_folded = list(dict.fromkeys([*prev_folded_ids, *self.memory.folding_declaration.folded_observation_ids, *folded_msg_ids]))
        now_iso = datetime.now(UTC).isoformat().replace("+00:00", "Z")
        decl = FoldingDeclaration(
            applied=bool(all_folded),
            folded_observation_ids=tuple(all_folded),
            preserved_pointer_count=len(self.memory.pinned_evidence),
            pinned_negative_count=len(self.memory.pinned_negative_spans),
            retracted_evicted_count=max(len(self.memory.retracted_items), evicted_msgs),
            token_budget_target=self.token_budget_target,
            token_estimate_before=tokens_before,
            token_estimate_after=tokens_after,
            declared_at=now_iso if all_folded else self.memory.folding_declaration.declared_at,
        )
        self.memory.folding_declaration = decl
        if decl.applied:
            comp_key = tuple(sorted({str(fid) for fid in all_folded if str(fid)}))
            if comp_key != self._last_compression_key:
                self._last_compression_key = comp_key
                if self.on_compression is not None:
                    self.on_compression(decl)

        if self.trace_emitter is not None:
            if folded_msg_ids or all_folded:
                fold_key = (
                    int(self.memory.working_set_revision),
                    tuple(sorted({str(fid) for fid in all_folded if str(fid)})),
                )
                if fold_key != self._last_emitted_fold_key:
                    self._last_emitted_fold_key = fold_key
                    self.trace_emitter.emit(
                        rail_id="visual_working_memory",
                        hook_event="ON_GET_CONTEXT_WINDOW",
                        working_set_revision=self.memory.working_set_revision,
                        action_taken="fold_observations_preserve_pointers",
                        reason={
                            "code": "context_budget_folded",
                            "folded_messages": len(folded_msg_ids),
                            "folded_observations": len(all_folded),
                            "tokens_before": tokens_before,
                            "tokens_after": tokens_after,
                            "preserved_pointer_count": len(self.memory.pinned_evidence),
                            "pinned_negative_count": len(self.memory.pinned_negative_spans),
                        },
                    )
            elif injected_sys:
                self.trace_emitter.emit(
                    rail_id="visual_working_memory",
                    hook_event="ON_GET_CONTEXT_WINDOW",
                    working_set_revision=self.memory.working_set_revision,
                    action_taken="inject_working_memory",
                    reason={
                        "code": "working_memory_injected",
                        "tokens_before": tokens_before,
                        "tokens_after": tokens_after,
                        "pinned_count": len(self.memory.pinned_evidence),
                        "pinned_negative_count": len(self.memory.pinned_negative_spans),
                    },
                )
        return {
            "applied": bool(folded_msg_ids or injected_sys or evicted_msgs or self._mounted_segments or auto_unmounted),
            "tokens_before": tokens_before,
            "tokens_after": tokens_after,
            "folded_messages": list(folded_msg_ids),
            "mounted_segment_ids": list(self._mounted_segments.keys()),
            "unmounted_segment_ids": sorted(self._unmounted_segment_ids | set(auto_unmounted)),
            "memory": self.memory.to_dict(),
            "folding_declaration": decl.to_dict(),
        }


def _is_dynamic_tail_message(msg: Any) -> bool:
    if str(getattr(msg, "role", "")) != "user":
        return False
    txt = _message_text(msg).lstrip()
    return txt.startswith((
        "[VisualWorkingMemory",
        "[DynamicPlanningHints]",
        "[RuntimeDynamicContext]",
    ))


def _message_text(msg: Any) -> str:
    content = getattr(msg, "content", "")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, Mapping) and item.get("text"):
                parts.append(str(item["text"]))
        return "\n".join(parts)
    return str(content or "")


def _message_tokens(msg: Any) -> int:
    return _estimate_tokens(_message_text(msg))


_BOILERPLATE_SECTION_RE = re.compile(
    r"^\s*(?:[①②③④⑤]|\d+[.、)])\s*"
    r"(?:视角与时钟|镜头与视角|环境与时钟|机位与时钟|画面视角与时间|场景概览"
    r"|Camera\s*[&/]\s*Clock|View\s*[&/]\s*Clock|Viewpoint)\b[^。\n]*(?:[。\n]|$)"
)
_SALIENT_TIME_RE = re.compile(r"(?:\d+(?:\.\d+)?\s*(?:s|秒)\b|\d{1,2}:\d{2})")


def _format_window_val(win: Any) -> str:
    """Parse list/tuple ``[t0, t1]`` or dict ``{t_start, t_end}`` into ``t0-t1s``."""
    t0: Any = None
    t1: Any = None
    if isinstance(win, Mapping):
        t0 = win.get("t_start", win.get("start_s"))
        t1 = win.get("t_end", win.get("end_s"))
    elif isinstance(win, (list, tuple)) and len(win) >= 2:
        t0, t1 = win[0], win[1]
    if t0 is None or t1 is None:
        return ""
    try:
        return f"{float(t0):.1f}-{float(t1):.1f}s"
    except (TypeError, ValueError):
        return ""


def _extract_salient_observation_snippet(text: str, *, max_chars: int = 360) -> str:
    """Strip camera/clock boilerplate headers and retain salient timed/entity facts."""
    raw = str(text or "").strip()
    if not raw:
        return ""
    normalized_blocks = re.sub(r"\s*([①②③④⑤])\s*", r"\n\1 ", raw).splitlines()
    kept_blocks: list[str] = []
    for block in normalized_blocks:
        clean = " ".join(block.split())
        if not clean:
            continue
        stripped = _BOILERPLATE_SECTION_RE.sub("", clean).strip()
        if not stripped:
            continue
        kept_blocks.append(stripped)
    body = " ".join(kept_blocks).strip() or " ".join(raw.split())
    if len(body) <= max_chars:
        return body

    clauses = [
        c.strip()
        for c in re.split(r"(?<=[。！？.!?;；])\s*", body)
        if c.strip()
    ]
    if len(clauses) <= 1:
        return body[:max_chars].rstrip()

    timed_indices = {i for i, c in enumerate(clauses) if _SALIENT_TIME_RE.search(c)}
    selected: dict[int, str] = {}
    used = 0

    def _try_add(indices: Sequence[int]) -> None:
        nonlocal used
        for idx in indices:
            if idx in selected:
                continue
            clause = clauses[idx]
            sep = 1 if selected else 0
            if used + sep + len(clause) <= max_chars:
                selected[idx] = clause
                used += sep + len(clause)
            elif not selected:
                selected[idx] = clause[:max_chars].rstrip()
                used = len(selected[idx])
                break

    _try_add(sorted(timed_indices))
    _try_add([i for i in range(len(clauses)) if i not in timed_indices])
    if not selected:
        return body[:max_chars].rstrip()
    return " ".join(selected[i] for i in sorted(selected))[:max_chars].rstrip()


def _fold_tool_message_text(raw: str, *, lang: str = "zh") -> str:
    obs_id = ""
    raw_summary = ""
    raw_obs = ""
    window = ""
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, Mapping):
            res = parsed.get("result") if isinstance(parsed.get("result"), Mapping) else {}
            obs_id = str(parsed.get("observation_id") or res.get("observation_id") or "")
            for seq_key in ("observations", "session_observations"):
                seq = parsed.get(seq_key)
                if not obs_id and isinstance(seq, list) and seq and isinstance(seq[0], Mapping):
                    first = seq[0]
                    ev = first.get("evidence") if isinstance(first.get("evidence"), Mapping) else {}
                    obs_id = str(ev.get("id") or first.get("observation_id") or first.get("id") or "")

            raw_summary = str(parsed.get("summary") or res.get("summary") or "")
            raw_obs = str(
                parsed.get("observation")
                or res.get("observation")
                or res.get("model_quote")
                or parsed.get("hint")
                or ""
            )

            win_candidates: list[Any] = [
                parsed.get("window"),
                res.get("window"),
                res.get("actual_window"),
            ]
            if isinstance(parsed.get("observations"), list) and parsed["observations"]:
                first_obs = parsed["observations"][0]
                if isinstance(first_obs, Mapping):
                    win_candidates.append(first_obs.get("window"))
            if isinstance(parsed.get("coverage_delta"), list) and parsed["coverage_delta"]:
                first_cov = parsed["coverage_delta"][0]
                if isinstance(first_cov, Mapping):
                    win_candidates.append(first_cov.get("window"))
            for cand in win_candidates:
                window = _format_window_val(cand)
                if window:
                    break
            if not window:
                s0 = parsed.get("start_s", res.get("start_s"))
                s1 = parsed.get("end_s", res.get("end_s"))
                window = _format_window_val([s0, s1])
    except Exception:
        pass

    chosen_text = (
        raw_obs
        if raw_obs and (not raw_summary or len(raw_obs) > len(raw_summary))
        else (raw_summary or raw_obs)
    )
    max_snippet = min(360, max(90, len(raw) - 56))
    snippet = (
        _extract_salient_observation_snippet(chosen_text, max_chars=max_snippet)
        if chosen_text
        else _extract_salient_observation_snippet(raw, max_chars=min(240, max_snippet))
    )
    prefix = f"[FOLDED_TOOL obs={obs_id or 'none'} win={window or 'na'}]"
    note_hdr = "已折叠：" if lang != "en" else "Folded: "
    return f"{prefix} {note_hdr}{snippet}"


_PROCESSOR_REGISTRY_LOCK = threading.Lock()
_ACTIVE_MEMORY_PROCESSORS: dict[str, VisualWorkingMemoryProcessor] = {}


def register_memory_processor(proc: VisualWorkingMemoryProcessor) -> str:
    ref_id = f"vwm_{uuid.uuid4().hex[:16]}"
    with _PROCESSOR_REGISTRY_LOCK:
        _ACTIVE_MEMORY_PROCESSORS[ref_id] = proc
    return ref_id


def unregister_memory_processor(ref_id: str) -> None:
    with _PROCESSOR_REGISTRY_LOCK:
        _ACTIVE_MEMORY_PROCESSORS.pop(ref_id, None)


def get_memory_processor(ref_id: str) -> VisualWorkingMemoryProcessor | None:
    with _PROCESSOR_REGISTRY_LOCK:
        return _ACTIVE_MEMORY_PROCESSORS.get(ref_id)


def build_context_processor_entry(
    proc: VisualWorkingMemoryProcessor,
    *,
    lang: str = "zh",
) -> tuple[str, Any, str] | None:
    """Register `proc` and return `(processor_type_name, config, ref_id)` for ReActAgentConfig."""
    if VisualWorkingMemoryContextConfig is None:
        return None
    ref_id = register_memory_processor(proc)
    cfg = VisualWorkingMemoryContextConfig(processor_ref_id=ref_id, lang=lang)
    return ("VisualWorkingMemoryContextProcessor", cfg, ref_id)


try:
    from openjiuwen.core.context_engine import ContextEngine as _OJContextEngine
    from openjiuwen.core.context_engine.processor.base import ContextEvent as _OJContextEvent
    from openjiuwen.core.context_engine.processor.base import ContextProcessor as _OJContextProcessor
    from pydantic import BaseModel as _PydanticBaseModel

    class VisualWorkingMemoryContextConfig(_PydanticBaseModel):
        processor_ref_id: str
        lang: str = "zh"

    @_OJContextEngine.register_processor()
    class VisualWorkingMemoryContextProcessor(_OJContextProcessor):
        @property
        def config(self) -> VisualWorkingMemoryContextConfig:
            return self._config

        async def trigger_get_context_window(
            self,
            context: Any,
            context_window: Any,
            **kwargs: Any,
        ) -> bool:
            del context, context_window, kwargs
            return get_memory_processor(self._config.processor_ref_id) is not None

        async def on_get_context_window(
            self,
            context: Any,
            context_window: Any,
            **kwargs: Any,
        ) -> tuple[Any, Any]:
            del context, kwargs
            proc = get_memory_processor(self._config.processor_ref_id)
            if proc is None:
                return None, context_window
            outcome = proc.apply_to_context_window(context_window, lang=self._config.lang)
            event = (
                _OJContextEvent(event_type=self.processor_type(), messages_to_modify=[])
                if outcome.get("applied")
                else None
            )
            return event, context_window
except Exception:  # noqa: BLE001 - optional openjiuwen context processor when SDK unavailable
    VisualWorkingMemoryContextConfig = None  # type: ignore[assignment,misc]
    VisualWorkingMemoryContextProcessor = None  # type: ignore[assignment,misc]


__all__ = [
    "FoldingDeclaration",
    "MEMORY_SCHEMA_VERSION",
    "NegativeMemorySpan",
    "PinnedVisualCard",
    "RetractedMemoryRef",
    "VisualWorkingMemory",
    "VisualWorkingMemoryContextConfig",
    "VisualWorkingMemoryContextProcessor",
    "VisualWorkingMemoryProcessor",
    "build_context_processor_entry",
    "get_memory_processor",
    "register_memory_processor",
    "unregister_memory_processor",
]
