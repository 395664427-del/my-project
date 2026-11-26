"""045 T033: TaskPlanningRail for dynamic QuestionGraph/HypothesisSet projection.

Runs inside the single ``SessionRuntimeAdapter`` / ``HarnessRuntime`` ``ReActAgent``
loop (Constitution X).  It NEVER pre-determines a fixed sequence of tools; it only
projects open required questions, active competing hypotheses, and unseen/coarse
coverage gaps from the authoritative ``WorkingSet`` so the model can dynamically
branch, backtrack in reverse chronological order, or ascend out of dead ends.
"""
from __future__ import annotations

import os
from typing import Any, Callable, Mapping

from ..belief_math import render_dynamic_planning_hints
from . import RailTraceEmitter

try:
    from openjiuwen.core.single_agent.rail.base import AgentRail as _BaseAgentRail
except Exception:  # pragma: no cover - SDK-less fallback
    class _BaseAgentRail:  # type: ignore[no-redef]
        pass


#: 052 D4：覆盖缺口差集判定参数——区间合并容差与最小可报残余。
_GAP_MERGE_TOLERANCE_S = 0.25
_MIN_RESIDUAL_GAP_S = 1.5


def _merge_ranges(ranges: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """排序并合并相邻/重叠（含端点相接 ±0.25s 容差）的已细看区间。"""
    spans = sorted((float(a), float(b)) for a, b in ranges if float(b) > float(a))
    merged: list[tuple[float, float]] = []
    for start, end in spans:
        if merged and start <= merged[-1][1] + _GAP_MERGE_TOLERANCE_S:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def _residual_spans(
    t0: float, t1: float, merged: list[tuple[float, float]]
) -> list[tuple[float, float]]:
    """粗扫段 [t0, t1] 扣除已细看合并区间后的残余子区间（精准残余，非整段）。"""
    residuals: list[tuple[float, float]] = []
    cursor = float(t0)
    for start, end in merged:
        if end <= cursor:
            continue
        if start > cursor:
            residuals.append((cursor, min(start, float(t1))))
        cursor = max(cursor, end)
        if cursor >= t1:
            break
    if cursor < t1:
        residuals.append((cursor, float(t1)))
    return [(a, b) for a, b in residuals if b > a]


class TaskPlanningRail(_BaseAgentRail):
    """Dynamic working-set gap & hypothesis projection rail (zero fixed tool sequence)."""

    def __init__(
        self,
        *,
        working_set_provider: Callable[[], Any],
        trace_emitter: RailTraceEmitter | None = None,
        lang: str = "zh",
        hints_sink: Callable[[str], None] | None = None,
        belief_map: Any = None,
        eig_hints_enabled: bool | None = None,
    ) -> None:
        super().__init__()
        self._working_set_provider = working_set_provider
        self.trace_emitter = trace_emitter
        self.lang = "en" if str(lang).lower().startswith("en") else "zh"
        self._hints_sink = hints_sink
        self.belief_map = belief_map
        self._eig_hints_override = eig_hints_enabled
        self.last_packet: dict[str, Any] | None = None
        self.last_dossier_view: dict[str, Any] | None = None
        self.last_injected_packet: dict[str, Any] | None = None
        self.last_eig_hints: dict[str, Any] = {}
        self._last_eig_lines: list[str] = []
        self.latest_rendered_hints: str = ""
        self._last_rendered_hint: str | None = None
        self._last_rendered_agent: Any = None

    def _eig_enabled(self) -> bool:
        if self._eig_hints_override is not None:
            return bool(self._eig_hints_override)
        raw = os.environ.get("PANOPTES_EIG_HINTS", "1").strip().lower()
        return raw not in {"0", "false", "no", "off"}

    def build_hint_packet(
        self,
        working_set: Any = None,
        *,
        emit_trace: bool = False,
    ) -> dict[str, Any]:
        ws = working_set if working_set is not None else self._working_set_provider()
        rev = int(getattr(ws, "revision", 0) or 0)

        # 1. Open required questions
        qg = getattr(ws, "question_graph", None)
        open_questions: list[dict[str, Any]] = []
        for node in getattr(qg, "questions", ()) or ():
            req = str(getattr(node, "requirement", "") or (node.get("requirement") if isinstance(node, Mapping) else ""))
            status = str(getattr(node, "status", "") or (node.get("status") if isinstance(node, Mapping) else ""))
            allowed = tuple(
                getattr(node, "allowed_terminal_states", None)
                or (node.get("allowed_terminal_states") if isinstance(node, Mapping) else None)
                or ("satisfied", "falsified")
            )
            if req == "required" and status not in allowed:
                qid = str(getattr(node, "question_id", "") or (node.get("question_id") if isinstance(node, Mapping) else ""))
                text_obj = getattr(node, "text", None) or (node.get("text") if isinstance(node, Mapping) else {})
                zh = str(getattr(text_obj, "zh", "") or (text_obj.get("zh") if isinstance(text_obj, Mapping) else "") or qid)
                en = str(getattr(text_obj, "en", "") or (text_obj.get("en") if isinstance(text_obj, Mapping) else "") or zh)
                deps = list(getattr(node, "dependencies", ()) or (node.get("dependencies", ()) if isinstance(node, Mapping) else ()))
                open_questions.append({
                    "question_id": qid,
                    "text_zh": zh,
                    "text_en": en,
                    "blocked_by": deps,
                })

        # 2. Active hypotheses
        hs = getattr(ws, "hypothesis_set", None)
        active_hyps: list[dict[str, Any]] = []
        falsified_hyps: list[str] = []
        for hyp in getattr(hs, "hypotheses", ()) or ():
            hid = str(getattr(hyp, "hypothesis_id", "") or (hyp.get("hypothesis_id") if isinstance(hyp, Mapping) else ""))
            hstatus = str(getattr(hyp, "status", "") or (hyp.get("status") if isinstance(hyp, Mapping) else ""))
            stmt = getattr(hyp, "statement", None) or (hyp.get("statement") if isinstance(hyp, Mapping) else {})
            zh = str(getattr(stmt, "zh", "") or (stmt.get("zh") if isinstance(stmt, Mapping) else "") or hid)
            en = str(getattr(stmt, "en", "") or (stmt.get("en") if isinstance(stmt, Mapping) else "") or zh)
            if hstatus == "falsified":
                falsified_hyps.append(hid)
            elif hstatus not in {"withdrawn", "confirmed"}:
                active_hyps.append({
                    "hypothesis_id": hid,
                    "status": hstatus,
                    "statement_zh": zh,
                    "statement_en": en,
                    "missing_evidence_kinds": ["visual", "measurement"] if hstatus == "undetermined" else ["visual"],
                })

        # 3. Coverage gaps (unseen / coarse_only / failed_retryable)
        cube = getattr(ws, "coverage_cube", None) or {}
        parts = (
            cube.get("partitions", {})
            if isinstance(cube, Mapping)
            else getattr(cube, "partitions", {}) or {}
        )
        gaps: list[dict[str, Any]] = []
        sampled_segs = parts.get("sampled", []) if isinstance(parts, Mapping) else []
        inspected_segs = parts.get("inspected", []) if isinstance(parts, Mapping) else []
        failed_segs = parts.get("failed", []) if isinstance(parts, Mapping) else []
        # 052 D4：先合并相邻/重叠已细看区间，再对每个粗扫段求差集残余——拼接细看
        # （0–6/4–10/8–14/12–16.6）不再被判"未细看整段"（曾致同窗重看 11 次）；
        # 真实残余以精准子区间上报，<1.5s 残余不构成缺口。
        inspected_ranges = _merge_ranges([
            (float(s.get("t_start", 0.0)), float(s.get("t_end", 0.0)))
            for s in inspected_segs if isinstance(s, Mapping)
        ])
        for seg in sampled_segs:
            if not isinstance(seg, Mapping):
                continue
            t0 = float(seg.get("t_start", 0.0))
            t1 = float(seg.get("t_end", 0.0))
            for r0, r1 in _residual_spans(t0, t1, inspected_ranges):
                if (r1 - r0) >= _MIN_RESIDUAL_GAP_S:
                    gaps.append({
                        "source_id": str(seg.get("source_id") or "primary"),
                        "gap_window": [round(r0, 3), round(r1, 3)],
                        "gap_kind": "coarse_only",
                    })
        for seg in failed_segs:
            if not isinstance(seg, Mapping):
                continue
            gaps.append({
                "source_id": str(seg.get("source_id") or "primary"),
                "gap_window": [round(float(seg.get("t_start", 0.0)), 3), round(float(seg.get("t_end", 0.0)), 3)],
                "gap_kind": "failed_retryable",
            })
        # Once candidate-level fine inspection has started and no failed intervals remain,
        # keep at most a compact preview of coarse-only spans and stop nagging with
        # `coverage_gap_refinement` on every step (prevents 15-30m idle dense-tiling).
        coarse_screened_done = bool(inspected_ranges) and not failed_segs
        if coarse_screened_done and len(gaps) > 6:
            gaps = gaps[:6]

        # 4. Suggested graph deltas (advisory only, never a static tool script)
        deltas: list[dict[str, Any]] = []
        if falsified_hyps:
            deltas.append({
                "target_tool": "update_hypotheses",
                "trigger_code": "hypothesis_falsified_ascend_or_backtrack",
                "rationale_zh": f"假说 {falsified_hyps} 已被反证，建议回粗（ascend）或倒序切换时窗探索替代假说。",
                "rationale_en": f"Hypotheses {falsified_hyps} were falsified; ascend or backtrack to an earlier window to test alternatives.",
            })
        if gaps and open_questions and not coarse_screened_done:
            deltas.append({
                "target_tool": "update_question_graph",
                "trigger_code": "coverage_gap_refinement",
                "rationale_zh": "仍存在仅粗看或失败的覆盖区间，可按最新线索裂变倒追子问题或局部精看。",
                "rationale_en": "Coarse-only or failed coverage intervals remain; refine subquestions or inspect target windows.",
            })

        eig_lines, eig_meta = render_dynamic_planning_hints(
            ws,
            belief_map=self.belief_map,
            coverage_gaps=gaps,
            eig_enabled=self._eig_enabled(),
            lang=self.lang,
        )
        self.last_eig_hints = eig_meta
        self._last_eig_lines = eig_lines
        packet = {
            "working_set_revision": rev,
            "open_required_questions": open_questions,
            "active_hypotheses": active_hyps,
            "coverage_gaps": gaps,
            "suggested_graph_deltas": deltas,
        }
        self.last_packet = packet
        try:
            from panoptes.agent.session.runtime import build_dossier_view

            self.last_dossier_view = build_dossier_view(ws, lang=self.lang)
        except Exception:
            self.last_dossier_view = None
        if emit_trace and self.trace_emitter is not None:
            self.trace_emitter.emit(
                rail_id="task_planning_rail",
                hook_event="BEFORE_MODEL_CALL",
                working_set_revision=rev,
                action_taken="project_planning_hints",
                reason={
                    "code": "planning_hints_projected",
                    "open_question_count": len(open_questions),
                    "active_hypothesis_count": len(active_hyps),
                    "gap_count": len(gaps),
                },
            )
        return packet

    @staticmethod
    def _pick_localized(item: Mapping[str, Any], primary_key: str, fallback_key: str) -> str:
        val = str(item.get(primary_key) or "").strip()
        if not val or val.startswith("="):
            alt = str(item.get(fallback_key) or "").strip()
            if alt and not alt.startswith("="):
                return alt
        return val

    def render_prompt_section(self, packet: Mapping[str, Any] | None = None) -> str:
        pkt = dict(packet or self.last_packet or self.build_hint_packet())
        dossier = dict(self.last_dossier_view or {})
        open_q = dossier.get("open_required_questions") or pkt.get("open_required_questions") or []
        active_h = dossier.get("active_hypotheses") or pkt.get("active_hypotheses") or []
        entity_summary = dossier.get("entity_summary") or {}
        handles = entity_summary.get("handles") or []
        falsified_h = dossier.get("falsified_hypothesis_ids") or []
        rejected_claims = dossier.get("rejected_claims") or []
        gaps = pkt.get("coverage_gaps") or []
        deltas = pkt.get("suggested_graph_deltas") or []
        if self.lang == "en":
            q_labels = [f"{q.get('question_id')}: {self._pick_localized(q, 'text_en', 'text_zh')[:320]}" for q in open_q]
            h_labels = [f"{h.get('hypothesis_id')}({h.get('status')}): {self._pick_localized(h, 'statement_en', 'statement_zh')[:160]}" for h in active_h]
            lines = [
                "[Dynamic WorkingSet State]",
                f"- Open required subquestions: {q_labels}",
                f"- Active hypotheses: {h_labels}",
                f"- Entity ledger: tracklets={entity_summary.get('unique_tracklet_count')}, entities={entity_summary.get('unique_entity_count')}, handles={len(handles)}",
                f"- Coverage gaps (coarse/failed): {len(gaps)}",
            ]
            if falsified_h:
                lines.append(f"- Falsified hypotheses: {list(falsified_h)[:8]}")
            if rejected_claims:
                lines.append(f"- Rejected claims awaiting recheck: {[c.get('claim_id') for c in rejected_claims[:6]]}")
            if handles:
                lines.append(
                    "- Top target handles: " + ", ".join(
                        f"{h.get('handle_id')}({h.get('label')}@{h.get('t_last')}s)" for h in handles[:6]
                    )
                )
            for d in deltas:
                lines.append(f"- Advisory hint ({d.get('trigger_code')}): {d.get('rationale_en')}")
            for el in self._last_eig_lines:
                lines.append(str(el))
            return "\n".join(lines)
        q_labels = [f"{q.get('question_id')}: {self._pick_localized(q, 'text_zh', 'text_en')[:320]}" for q in open_q]
        h_labels = [f"{h.get('hypothesis_id')}({h.get('status')}): {self._pick_localized(h, 'statement_zh', 'statement_en')[:160]}" for h in active_h]
        lines = [
            "【动态工作集状态】",
            f"- 未闭合必需子问题：{q_labels}",
            f"- 活动假说：{h_labels}",
            f"- 实体台账：tracklet={entity_summary.get('unique_tracklet_count')}，entity={entity_summary.get('unique_entity_count')}，句柄数={len(handles)}",
            f"- 待细看/待重试覆盖缺口数：{len(gaps)}",
        ]
        if falsified_h:
            lines.append(f"- 已证伪假说：{list(falsified_h)[:8]}")
        if rejected_claims:
            lines.append(f"- 待定向复核命题：{[c.get('claim_id') for c in rejected_claims[:6]]}")
        if handles:
            lines.append(
                "- 可引用目标句柄：" + "、".join(
                    f"{h.get('handle_id')}({h.get('label')}@{h.get('t_last')}s)" for h in handles[:6]
                )
            )
        for d in deltas:
            lines.append(f"- 动态规划提示（{d.get('trigger_code')}）：{d.get('rationale_zh')}")
        for el in self._last_eig_lines:
            lines.append(str(el))
        return "\n".join(lines)

    def init(self, agent: Any) -> None:
        self._agent = agent

    def uninit(self, agent: Any) -> None:
        if getattr(self, "_agent", None) is agent:
            self._agent = None

    async def before_model_call(self, ctx: Any) -> None:
        packet = self.build_hint_packet()
        rendered = self.render_prompt_section(packet)
        self.latest_rendered_hints = rendered
        if self._hints_sink is not None:
            self._hints_sink(rendered)
        extra = getattr(ctx, "extra", None)
        if isinstance(extra, dict):
            extra["dynamic_planning_hints"] = rendered
        if rendered == self._last_rendered_hint:
            return
        self._last_rendered_hint = rendered
        self.last_injected_packet = packet
        if self.trace_emitter is not None:
            self.trace_emitter.emit(
                rail_id="task_planning_rail",
                hook_event="BEFORE_MODEL_CALL",
                working_set_revision=packet["working_set_revision"],
                action_taken="inject_working_set_snapshot",
                reason={
                    "code": (
                        packet["suggested_graph_deltas"][0]["trigger_code"]
                        if packet["suggested_graph_deltas"]
                        else "working_set_snapshot"
                    ),
                    "open_questions": len(packet["open_required_questions"]),
                    "coverage_gaps": len(packet["coverage_gaps"]),
                    "prompt_section": "dynamic_planning_hints",
                    "placement": "tail",
                    "prompt_chars": len(rendered),
                },
            )


__all__ = ["TaskPlanningRail"]
