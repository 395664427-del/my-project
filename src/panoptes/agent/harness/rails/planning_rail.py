"""045 T033: TaskPlanningRail for dynamic QuestionGraph/HypothesisSet projection.

Runs inside the single ``SessionRuntimeAdapter`` / ``HarnessRuntime`` ``ReActAgent``
loop (Constitution X).  It NEVER pre-determines a fixed sequence of tools; it only
projects open required questions, active competing hypotheses, and unseen/coarse
coverage gaps from the authoritative ``WorkingSet`` so the model can dynamically
branch, backtrack in reverse chronological order, or ascend out of dead ends.
"""
from __future__ import annotations

from typing import Any, Callable, Mapping

from . import RailTraceEmitter

try:
    from openjiuwen.core.single_agent.rail.base import AgentRail as _BaseAgentRail
except Exception:  # pragma: no cover - SDK-less fallback
    class _BaseAgentRail:  # type: ignore[no-redef]
        pass


class TaskPlanningRail(_BaseAgentRail):
    """Dynamic working-set gap & hypothesis projection rail (zero fixed tool sequence)."""

    def __init__(
        self,
        *,
        working_set_provider: Callable[[], Any],
        trace_emitter: RailTraceEmitter | None = None,
        lang: str = "zh",
    ) -> None:
        super().__init__()
        self._working_set_provider = working_set_provider
        self.trace_emitter = trace_emitter
        self.lang = "en" if str(lang).lower().startswith("en") else "zh"
        self.last_packet: dict[str, Any] | None = None
        self.last_dossier_view: dict[str, Any] | None = None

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
        inspected_ranges = [
            (float(s.get("t_start", 0.0)), float(s.get("t_end", 0.0)))
            for s in inspected_segs if isinstance(s, Mapping)
        ]
        for seg in sampled_segs:
            if not isinstance(seg, Mapping):
                continue
            t0 = float(seg.get("t_start", 0.0))
            t1 = float(seg.get("t_end", 0.0))
            covered_fine = any(i0 <= t0 and i1 >= t1 for i0, i1 in inspected_ranges)
            if not covered_fine:
                gaps.append({
                    "source_id": str(seg.get("source_id") or "primary"),
                    "gap_window": [round(t0, 3), round(t1, 3)],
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

        # 4. Suggested graph deltas (advisory only, never a static tool script)
        deltas: list[dict[str, Any]] = []
        if falsified_hyps:
            deltas.append({
                "target_tool": "update_hypotheses",
                "trigger_code": "hypothesis_falsified_ascend_or_backtrack",
                "rationale_zh": f"假说 {falsified_hyps} 已被反证，建议回粗（ascend）或倒序切换时窗探索替代假说。",
                "rationale_en": f"Hypotheses {falsified_hyps} were falsified; ascend or backtrack to an earlier window to test alternatives.",
            })
        if gaps and open_questions:
            deltas.append({
                "target_tool": "update_question_graph",
                "trigger_code": "coverage_gap_refinement",
                "rationale_zh": "仍存在仅粗看或失败的覆盖区间，可按最新线索裂变倒追子问题或局部精看。",
                "rationale_en": "Coarse-only or failed coverage intervals remain; refine subquestions or inspect target windows.",
            })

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

            self.last_dossier_view = build_dossier_view(ws)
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

    def render_prompt_section(self, packet: Mapping[str, Any] | None = None) -> str:
        pkt = dict(packet or self.last_packet or self.build_hint_packet())
        dossier = dict(self.last_dossier_view or {})
        open_q = dossier.get("open_required_questions") or pkt.get("open_required_questions") or []
        active_h = dossier.get("active_hypotheses") or pkt.get("active_hypotheses") or []
        entity_summary = dossier.get("entity_summary") or {}
        handles = entity_summary.get("handles") or []
        gaps = pkt.get("coverage_gaps") or []
        deltas = pkt.get("suggested_graph_deltas") or []
        if self.lang == "en":
            q_labels = [f"{q.get('question_id')}: {str(q.get('text_en') or q.get('text_zh') or '')[:80]}" for q in open_q]
            h_labels = [f"{h.get('hypothesis_id')}({h.get('status')}): {str(h.get('statement_en') or h.get('statement_zh') or '')[:80]}" for h in active_h]
            lines = [
                f"[Dynamic WorkingSet State r{pkt.get('working_set_revision', 0)}]",
                f"- Open required subquestions: {q_labels}",
                f"- Active hypotheses: {h_labels}",
                f"- Entity ledger: tracklets={entity_summary.get('unique_tracklet_count')}, entities={entity_summary.get('unique_entity_count')}, handles={len(handles)}",
                f"- Coverage gaps (coarse/failed): {len(gaps)}",
            ]
            if handles:
                lines.append(
                    "- Top target handles: " + ", ".join(
                        f"{h.get('handle_id')}({h.get('label')}@{h.get('t_last')}s)" for h in handles[:6]
                    )
                )
            for d in deltas:
                lines.append(f"- Advisory hint ({d.get('trigger_code')}): {d.get('rationale_en')}")
            return "\n".join(lines)
        q_labels = [f"{q.get('question_id')}: {str(q.get('text_zh') or q.get('text_en') or '')[:80]}" for q in open_q]
        h_labels = [f"{h.get('hypothesis_id')}({h.get('status')}): {str(h.get('statement_zh') or h.get('statement_en') or '')[:80]}" for h in active_h]
        lines = [
            f"【动态工作集状态 r{pkt.get('working_set_revision', 0)}】",
            f"- 未闭合必需子问题：{q_labels}",
            f"- 活动假说：{h_labels}",
            f"- 实体台账：tracklet={entity_summary.get('unique_tracklet_count')}，entity={entity_summary.get('unique_entity_count')}，句柄数={len(handles)}",
            f"- 待细看/待重试覆盖缺口数：{len(gaps)}",
        ]
        if handles:
            lines.append(
                "- 可引用目标句柄：" + "、".join(
                    f"{h.get('handle_id')}({h.get('label')}@{h.get('t_last')}s)" for h in handles[:6]
                )
            )
        for d in deltas:
            lines.append(f"- 动态规划提示（{d.get('trigger_code')}）：{d.get('rationale_zh')}")
        return "\n".join(lines)

    def init(self, agent: Any) -> None:
        self._agent = agent

    def uninit(self, agent: Any) -> None:
        if getattr(self, "_agent", None) is agent:
            self._agent = None

    async def before_model_call(self, ctx: Any) -> None:
        packet = self.build_hint_packet()
        rendered = self.render_prompt_section(packet)
        target_agent = getattr(ctx, "agent", None) or getattr(self, "_agent", None)
        injected = False
        if target_agent is not None and hasattr(target_agent, "add_prompt_builder_section"):
            target_agent.add_prompt_builder_section(
                "dynamic_planning_hints",
                rendered,
                priority=40,
            )
            builder = getattr(target_agent, "prompt_builder", None)
            if builder is not None and hasattr(builder, "build"):
                built = str(builder.build() or "")
                injected = rendered.strip()[:32] in built
            else:
                injected = True
        elif target_agent is not None:
            builder = getattr(target_agent, "prompt_builder", None)
            if builder is not None and hasattr(builder, "add_section"):
                from openjiuwen.core.single_agent.prompt_builder import PromptSection

                builder.add_section(
                    PromptSection(
                        name="dynamic_planning_hints",
                        content={"cn": rendered, "en": rendered},
                        priority=40,
                    )
                )
                built = str(builder.build() or "") if hasattr(builder, "build") else rendered
                injected = rendered.strip()[:32] in built
        if injected:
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
                        "prompt_chars": len(rendered),
                    },
                )


__all__ = ["TaskPlanningRail"]
