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
import threading
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Mapping, Sequence

from .rails import RailTraceEmitter

MEMORY_SCHEMA_VERSION = "045.visual-working-memory@1"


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
    ) -> None:
        self.investigation_id = str(investigation_id or "inv_default")
        self.token_budget_target = max(256, int(token_budget_target))
        self.max_unfolded_observations = max(2, int(max_unfolded_observations))
        self.keep_recent_tool_messages = max(1, int(keep_recent_tool_messages))
        self.trace_emitter = trace_emitter
        self.working_set_provider = working_set_provider
        self.evidence_graph_provider = evidence_graph_provider
        self.memory = VisualWorkingMemory(investigation_id=self.investigation_id)
        self._unfolded_notes: dict[str, dict[str, Any]] = {}
        self._evicted_obs_ids: set[str] = set()
        self._evicted_tokens: set[str] = set()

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

        existing_neg = {span.coverage_id: span for span in self.memory.pinned_negative_spans}
        for neg in neg_list:
            d = dict(neg) if isinstance(neg, Mapping) else neg.model_dump(mode="json")
            cov_id = str(d.get("assessment_id") or d.get("claim_id") or "")
            if not cov_id:
                continue
            existing_neg[cov_id] = NegativeMemorySpan(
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
            if d.get("partition") == "inspected" and d.get("semantic_status") == "succeeded" and d.get("record_status") == "committed":
                cov_id = str(d.get("coverage_id") or "")
                if cov_id and cov_id not in existing_neg:
                    existing_neg[cov_id] = NegativeMemorySpan(
                        question_id=str(d.get("question_id") or "q_turn_1"),
                        source_id=str(d.get("source_id") or "unknown"),
                        window=dict(d.get("window") or {}),
                        roi=dict(d.get("roi") or {"kind": "full_frame"}),
                        coverage_id=cov_id,
                        max_gap_s=d.get("max_gap_s"),
                        negative_ready=True,
                    )
        self.memory.pinned_negative_spans = list(existing_neg.values())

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
            f"[PIN {card.observation_id} frame={card.source_frame.get('presentation_index')} art={card.artifact_ref.get('artifact_id')}] "
            f"{card.summary_zh if lang != 'en' else card.summary_en}"
            for card in self.memory.pinned_evidence
        ]
        neg_blocks = [
            f"[NEG {span.coverage_id} {span.window.get('t_start')}-{span.window.get('t_end')}s ready={span.negative_ready}]"
            for span in self.memory.pinned_negative_spans
        ]

        full_text = "\n".join([*pinned_blocks, *neg_blocks, *raw_blocks])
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

        rendered = "\n".join([*pinned_blocks, *neg_blocks, *active_notes])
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
        if emit_trace and folded_ids and self.trace_emitter is not None:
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
        pins: list[tuple[int, str]] = []
        negs: list[tuple[int, str]] = []
        folded: list[tuple[int, str]] = []
        raws: list[tuple[int, str]] = []
        for idx, line in indexed_lines:
            if line.startswith("[PIN "):
                pins.append((idx, line))
            elif line.startswith("[NEG "):
                negs.append((idx, line))
            elif line.startswith("[FOLDED "):
                folded.append((idx, line))
            else:
                raws.append((idx, line))

        selected_idx: dict[int, str] = {}
        used_chars = 0

        def _take_lines(candidates: list[tuple[int, str]], *, reverse_order: bool) -> None:
            nonlocal used_chars
            seq = list(reversed(candidates)) if reverse_order else candidates
            for idx, line in seq:
                sep = 1 if selected_idx else 0
                remaining = max_chars - used_chars - sep
                if remaining <= 0:
                    break
                if len(line) <= remaining:
                    selected_idx[idx] = line
                    used_chars += sep + len(line)
                elif not selected_idx or idx in {c[0] for c in negs}:
                    # Ensure at least the head of critical neg/latest lines fits cleanly
                    clipped = line[:remaining]
                    selected_idx[idx] = clipped
                    used_chars += sep + len(clipped)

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
        and upserts the pinned `[VisualWorkingMemory]` SystemMessage.
        """
        from openjiuwen.core.foundation.llm import SystemMessage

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
                    updated_txt = compact
                    msg_modified = True
                    folded_msg_ids.append(str(getattr(msg, "tool_call_id", f"tool_{idx}")))
            if msg_modified:
                if hasattr(msg, "model_copy"):
                    new_ctx_msgs[idx] = msg.model_copy(update={"content": updated_txt})
                else:
                    msg.content = updated_txt

        # Upsert tightly bounded C1/C2 working-memory SystemMessage AFTER static system_messages[0]
        # so the base System Prompt prefix stays 100% immutable for Prefix KV Cache friendliness.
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
        injected_sys = False
        if rendered_mem:
            max_mem_chars = min(18000, max(400, int(self.token_budget_target)))
            mem_body = self._pack_priority_memory(rendered_mem, max_chars=max_mem_chars)
            # Avoid unnecessary rev= churn when rendered memory body is unchanged across steps
            prev_body = getattr(self, "_last_rendered_mem_body", None)
            prev_block = getattr(self, "_last_rendered_mem_block", None)
            if prev_body == mem_body and prev_block:
                mem_block = prev_block
            else:
                mem_block = f"[VisualWorkingMemory rev={self.memory.working_set_revision}]\n{mem_body}"
                self._last_rendered_mem_body = mem_body
                self._last_rendered_mem_block = mem_block
            new_sys_msgs.append(SystemMessage(content=mem_block))
            injected_sys = True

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

        if self.trace_emitter is not None:
            if folded_msg_ids or all_folded:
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
            "applied": bool(folded_msg_ids or injected_sys or evicted_msgs),
            "tokens_before": tokens_before,
            "tokens_after": tokens_after,
            "folded_messages": list(folded_msg_ids),
            "memory": self.memory.to_dict(),
            "folding_declaration": decl.to_dict(),
        }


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


def _fold_tool_message_text(raw: str, *, lang: str = "zh") -> str:
    obs_id = ""
    summary = ""
    window = ""
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, Mapping):
            obs_id = str(parsed.get("observation_id") or "")
            if not obs_id and isinstance(parsed.get("observations"), list) and parsed["observations"]:
                ev = (parsed["observations"][0] or {}).get("evidence") or {}
                obs_id = str(ev.get("id") or "")
            if not obs_id and isinstance(parsed.get("session_observations"), list) and parsed["session_observations"]:
                ev = (parsed["session_observations"][0] or {}).get("evidence") or {}
                obs_id = str(ev.get("id") or "")
            summary = str(
                parsed.get("summary")
                or parsed.get("observation")
                or parsed.get("hint")
                or ""
            )
            if not summary and isinstance(parsed.get("result"), Mapping):
                summary = str(
                    parsed["result"].get("summary")
                    or parsed["result"].get("observation")
                    or parsed["result"].get("model_quote")
                    or ""
                )
            win = parsed.get("window")
            if not isinstance(win, Mapping) and isinstance(parsed.get("coverage_delta"), list) and parsed["coverage_delta"]:
                win = (parsed["coverage_delta"][0] or {}).get("window")
            if isinstance(win, Mapping):
                window = f"{win.get('t_start')}-{win.get('t_end')}s"
            elif parsed.get("start_s") is not None:
                window = f"{parsed.get('start_s')}-{parsed.get('end_s')}s"
    except Exception:
        pass
    snippet = summary or raw.replace("\n", " ")[:90]
    prefix = f"[FOLDED_TOOL obs={obs_id or 'none'} win={window or 'na'}]"
    note = f"已折叠早期工具输出（保留指针）：{snippet}" if lang != "en" else f"Folded earlier tool output (pointer kept): {snippet}"
    return f"{prefix} {note[:110]}"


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
