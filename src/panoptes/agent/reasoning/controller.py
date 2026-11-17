"""Legacy 012 bounded reasoning executor, retained for explicit offline replay.

Production construction is fail-closed: ``run()`` never enters the old locate /
observe / link / assess loop.  A caller must either inject the one
InvestigationSession delegate or explicitly opt into ``offline_replay``.  The
legacy body below is therefore regression machinery, not a second production
planner or execution engine.  Historical traces remain available through the
read-only :func:`project_historical_trace` projection; no old record is deleted.
"""

from __future__ import annotations

import copy
import time
from dataclasses import dataclass, field

from ...evidence import store as evidence_store
from ...evidence.models import Citation, ClaimSubject, LocalizedText, Observation
from ...perception import state as state_mod
from ...platform.db import Database, now_iso
from ...platform.security import gen_id
from .. import run_events
from .budget import BudgetLedger, ReasoningBudget, plan_budget_degradation
from . import assess as assess_mod
from . import answer_gate
from . import measurements as measurements_mod
from . import planner
from . import compose as compose_mod
from . import count as count_mod
from . import coverage as coverage_mod
from . import link as link_mod
from . import locate as locate_mod
from . import observe as observe_mod
from . import premise as premise_mod
from .models import (
    EvidenceSlot,
    ReasoningState,
    RoundTrace,
    Termination,
    localized,
)
from .ports import (
    IndexPort,
    InterpreterPort,
    Interpretation,
    MemoryPort,
    NullIndex,
    NullInterpreter,
    NullMemory,
    NullVision,
    VisionPort,
)
from .question import QuestionPlan
from .task_contract import build_question_contract
from .costs import CostLedger, ModelCallRecord
from . import coverage_v2
from . import trace_v2


OFFLINE_REPLAY_ONLY = True
PRODUCTION_EXECUTION_ENABLED = False
RETIREMENT_CODE = "legacy_reasoning_controller_retired"


def project_historical_trace(trace: dict) -> dict:
    """Return a read-only replay projection without inferring execution from plans.

    Evidence and observations are copied verbatim.  Only the explicit historical
    ``executed`` lists count as execution; a planned step with no such fact stays
    unexecuted.  This helper never loads ports, writes events or mutates ``trace``.
    """
    projected = copy.deepcopy(trace)
    history = projected.get("plan_history")
    planned = 0
    executed = 0
    if isinstance(history, list):
        for entry in history:
            if not isinstance(entry, dict):
                continue
            plan = entry.get("plan") or {}
            steps = plan.get("steps") if isinstance(plan, dict) else []
            actual = entry.get("executed")
            planned += len(steps) if isinstance(steps, list) else 0
            executed += len(actual) if isinstance(actual, list) else 0
    else:
        planned_rows = projected.get("planned_actions")
        executed_rows = projected.get("executed_actions")
        planned = len(planned_rows) if isinstance(planned_rows, list) else 0
        executed = len(executed_rows) if isinstance(executed_rows, list) else 0
    projected["replay"] = {
        "read_only": True,
        "planned_actions": planned,
        "executed_actions": executed,
        "execution_inferred_from_plan": False,
    }
    return projected


def _negative_memory_approved(
    record: dict, *, current_index_generation: str | None = None,
    context: dict | None = None,
) -> bool:
    """Use the single T094 active read gate; the legacy name is kept private."""
    from ..loop import learning as learning_mod

    return learning_mod.negative_memory_active(
        record,
        current_index_generation=current_index_generation,
        context=context,
    )


class ReasoningError(ValueError):
    def __init__(self, code: str, detail: str = "") -> None:
        self.code = code
        self.detail = detail
        super().__init__(detail or code)


@dataclass
class ReasoningOutcome:
    answer: dict
    state: ReasoningState
    observations: list[Observation]
    claim_id: str = ""
    degradations: list[dict] = field(default_factory=list)
    trace_v2_data: dict = field(default_factory=dict)

    @property
    def trace(self) -> dict:
        return self.state.as_trace()

    @property
    def trace_v2(self) -> dict:
        return self.trace_v2_data or self.state.as_trace()


class ReasoningController:
    """Fail-closed production shim around an explicit offline legacy replay."""

    def __init__(self, *, db: Database | None, tenant_id: str, user_id: str,
                 video: dict, question: str, plan: QuestionPlan, run_id: str,
                 index: IndexPort | None = None, vision: VisionPort | None = None,
                 memory: MemoryPort | None = None, interpreter: InterpreterPort | None = None,
                 budget: ReasoningBudget | None = None, lang: str = "zh",
                 conversation_id: str = "", task_id: str = "",
                 prior_scanned: list[dict] | None = None,
                 prior_claim_id: str = "",
                 prior_refuted: list[dict] | None = None,
                 max_cost_usd: float | None = None,
                 pack_events: list[str] | None = None,
                 scene: str = "",
                 should_cancel=None,
                 offline_replay: bool = False,
                 session_delegate=None,
                 replay_tool_plan: dict | None = None) -> None:
        self.db = db
        self.tenant_id = tenant_id
        self.user_id = user_id
        self.video = video
        self.video_id = str(video.get("id") or "")
        self.duration = float(video.get("duration_s") or 0.0)
        self.question = question
        self.plan = plan
        self.run_id = run_id
        self.index = index or NullIndex()
        self.vision = vision or NullVision()
        self.memory = memory or NullMemory()
        self.interpreter = interpreter or NullInterpreter()
        self.budget = (budget or ReasoningBudget()).for_duration(self.duration)
        self.lang = lang
        self.conversation_id = conversation_id
        self.task_id = task_id
        self.should_cancel = should_cancel or (lambda: False)
        self.offline_replay = bool(offline_replay)
        if session_delegate is not None and not callable(session_delegate):
            raise TypeError("session_delegate must be callable")
        self.session_delegate = session_delegate
        self.scene = str(scene or "")
        self.memory_records: list[dict] = []
        self._negatives: list[dict] = []
        self._pending_negatives: list[dict] = []
        #: T119：被负记忆跳过的区间与记录 id（必须写进回答，不能静默跳过）。
        self._negative_skips: list[dict] = []
        #: T121：负记忆与本次问题冲突（用户点名了负记忆区间）→ 本轮优先并候选入队。
        self._conflicts: list[dict] = []
        #: T120：学习关闭时不注入历史记忆。
        self._memory_disabled = False
        self.plan_history: list[dict] = []
        self.prior_scanned = list(prior_scanned or [])
        self.prior_claim_id = str(prior_claim_id or "")
        self.prior_refuted = list(prior_refuted or [])
        self.max_cost_usd = max_cost_usd
        self.ledger = BudgetLedger(budget=self.budget)
        self.degradations: list[dict] = []
        self.observations: list[Observation] = []
        self._observation_ids: set[str] = set()
        self._index_version = "none"
        self._index_segments: list[dict] = []
        self._interpretation: Interpretation | None = None
        self._last_windows: list[dict] = []
        #: 已经观察过的窗口（跨轮去重）：长视频多轮不能重复扫同一段。
        self._seen_ranges: list[dict] = []
        self.tool_notes: list[dict] = []
        self.tool_plan: dict | None = copy.deepcopy(replay_tool_plan)
        self._last_filled = 0
        self._last_assessment: assess_mod.AssessResult | None = None
        self.cost_ledger = CostLedger()
        self.provenance: list = []
        self.frame_refs: list = []
        self._candidates_by_round: dict[int, list[dict]] = {}
        self._chains_by_round: dict[int, dict] = {}
        self._assessments_by_round: dict[int, dict] = {}
        self._provenance_by_round: dict[int, list] = {}
        self.presuppositions = premise_mod.map_to_pack(
            premise_mod.extract(question), pack_events) \
            if plan.question_type == "T6" else []
        self._count_result = None

    # -- public ---------------------------------------------------------
    def run(self) -> ReasoningOutcome:
        """Delegate to Session, replay explicitly, or fail closed without side effects."""
        if self.offline_replay:
            return self._replay_legacy()
        if self.session_delegate is not None:
            return self._delegate_to_session()
        return self._capability_gap_outcome()

    def _new_state(self) -> ReasoningState:
        return ReasoningState(
            run_id=self.run_id, tenant_id=self.tenant_id, user_id=self.user_id,
            question=self.question, question_type=self.plan.question_type,
            conversation_id=self.conversation_id, video_id=self.video_id,
            slots=list(self.plan.slots), created_at=now_iso(),
        )

    def _capability_gap_outcome(self) -> ReasoningOutcome:
        """Return a specific bilingual gap before reading any port or writing any fact."""
        state = self._new_state()
        termination = self._termination("failed", 0, RETIREMENT_CODE)
        state.termination = termination
        state.cost = self._cost()
        degradation = {
            "code": "capability_gap",
            "reason": RETIREMENT_CODE,
            "step": "delegate",
            "capability": "investigation_session",
        }
        state.degradations = [degradation]
        report = compose_mod.empty_coverage(
            video_ids=[self.video_id], duration_s=max(0.0, self.duration),
            index_version="none")
        assessment = assess_mod.AssessResult(
            sufficient=False,
            reason=RETIREMENT_CODE,
            note=localized(
                "旧深推理控制器已退出生产，必须委托唯一 InvestigationSession。",
                "The legacy reasoning controller is retired; delegate to the one "
                "InvestigationSession."),
        )
        answer = compose_mod.compose(
            level="A2", question=self.question, question_type=self.plan.question_type,
            interpretation=None, assessment=assessment, coverage_report=report,
            observations=[], termination=termination,
            degradation_codes=["capability_gap"], lang=self.lang,
            engine="investigation_session_required")
        gap = {
            "code": RETIREMENT_CODE,
            "required_capability": "investigation_session",
            "alternative": "session_delegate_or_explicit_offline_replay",
            "zh": "旧深推理控制器已退出生产；本次未执行旧规划、模型、工具或记忆写入。"
                  "请委托唯一 InvestigationSession，历史样本仅能显式离线回放。",
            "en": "The legacy reasoning controller is retired. No legacy plan, model, tool "
                  "or memory write was executed. Delegate to the one InvestigationSession; "
                  "historical samples require explicit offline replay.",
        }
        answer.update({
            "status": "capability_gap",
            "text": {"zh": gap["zh"], "en": gap["en"]},
            "capability_gap": gap,
            "execution_status": "not_executed",
            "planned_actions": [],
            "executed_actions": [],
            "observations": [],
            "evidence_ids": [],
        })
        trace = state.as_trace()
        trace.update({
            "evidence_status": "capability_gap",
            "execution": {"planned": 0, "executed": 0},
            "read_only": True,
            "offline_replay": False,
        })
        answer["reasoning_trace"] = trace
        return ReasoningOutcome(
            answer=answer, state=state, observations=[], degradations=[degradation],
            trace_v2_data=trace)

    def _delegate_to_session(self) -> ReasoningOutcome:
        """Use the caller's one Session; never fall back to the legacy executor."""
        request = {
            "tenant_id": self.tenant_id,
            "user_id": self.user_id,
            "video": copy.deepcopy(self.video),
            "question": self.question,
            "plan": self.plan,
            "run_id": self.run_id,
            "conversation_id": self.conversation_id,
            "task_id": self.task_id,
            "prior_scanned": copy.deepcopy(self.prior_scanned),
            "prior_claim_id": self.prior_claim_id,
            "prior_refuted": copy.deepcopy(self.prior_refuted),
        }
        raw = self.session_delegate(request)
        if isinstance(raw, ReasoningOutcome):
            answer = dict(raw.answer)
            answer.setdefault("execution_mode", "investigation_session")
            return ReasoningOutcome(
                answer=answer, state=raw.state, observations=raw.observations,
                claim_id=raw.claim_id, degradations=raw.degradations,
                trace_v2_data=raw.trace_v2_data)
        if not isinstance(raw, dict):
            raise TypeError("session_delegate must return ReasoningOutcome or a mapping")
        raw_answer = raw.get("answer")
        if not isinstance(raw_answer, dict) or not raw_answer:
            raise ValueError("session_delegate returned no answer")
        answer = dict(raw_answer)
        observations = raw.get("observations", answer.get("observations", []))
        if observations is None:
            observations = []
        elif not isinstance(observations, list):
            observations = list(observations)
        # Preserve supplied evidence exactly, including measurement/relation IDs.
        # Derive IDs only when the Session omitted the optional answer projection.
        if "evidence_ids" not in answer:
            answer["evidence_ids"] = [
                str(item.get("observation_id") if isinstance(item, dict)
                    else getattr(item, "observation_id", ""))
                for item in observations
            ]
        answer["evidence_ids"] = [
            item for item in answer["evidence_ids"] if str(item)]
        answer.setdefault("execution_mode", "investigation_session")
        degradations = list(raw.get("degradations") or [])
        state = raw.get("state")
        if not isinstance(state, ReasoningState):
            state = self._new_state()
            state.termination = self._termination("sufficient", 0, "session_delegate")
            state.degradations = degradations
            if isinstance(raw.get("cost"), dict):
                state.cost = dict(raw["cost"])
        trace = (
            raw.get("trace_v2_data") or raw.get("trace")
            or answer.get("reasoning_trace") or state.as_trace()
        )
        return ReasoningOutcome(
            answer=answer, state=state, observations=observations,
            claim_id=str(raw.get("claim_id") or ""),
            degradations=degradations, trace_v2_data=trace)

    def _replay_legacy(self) -> ReasoningOutcome:
        started = time.monotonic()
        state = self._new_state()
        self.ledger.start(started)
        status = self.index.index_status(video_id=self.video_id) or {}
        self._index_version = str(status.get("version") or "none")
        self._load_memory()
        if status.get("status") in ("missing", "failed", None):
            self.degradations.append({
                "code": "index_stale", "reason": "index_missing",
                "step": "locate", "capability": "segment_index"})
        if self.duration <= 0:
            return self._fail(state, "invalid_duration")

        self._record_deterministic_measurements()

        hint = self.plan.time_hint
        termination: Termination | None = None
        previous_windows: list[dict] = []
        for round_index in range(self.budget.rounds):
            if self.should_cancel():
                termination = self._termination("cancelled", round_index, "user_requested")
                break
            if self.ledger.exhausted(time.monotonic()):
                termination = self._termination(
                    "budget", round_index, self.ledger.exhausted(time.monotonic()))
                break
            self.ledger.record_round()
            self._event("round_started", {"current_round": round_index + 1}, round_index + 1)
            located = locate_mod.locate(
                self.index, video_id=self.video_id, duration_s=self.duration,
                question=self.question, hint=hint,
                top_k=self._candidate_pool_size())
            windows = self._windows_for_round(located.windows, round_index)
            windows = self._drop_negative_windows(windows)
            # 开放式叙述（"这段视频里发生了什么"）首轮必须覆盖全片：
            # 只按免费信号定位会漏掉"没有明显前景变化"的关键瞬间（2026-11-01 实测：
            # 42s 追尾视频只看了 16s/21s 两窗，碰撞发生在 4s 完全没看到）。
            # 只有在"没有可用索引、locate 退回固定窗"时才补全片均匀覆盖。
            # 有索引时按分段候选看即可——否则长视频会把预算摊在粗看窗上，
            # 既看不到事故又提前耗尽（2026-11-02 455s 实测：2 轮就 budget）。
            if (round_index == 0 and not self.prior_scanned
                    and str(self.plan.question_type or "") in ("", "T8")
                    and bool(located.degraded)
                    and 0 < self.duration <= 600.0):
                windows = self._uniform_windows(windows)
            self._event("locate_completed", {
                "candidate_id": str((windows[0] if windows else {}).get("candidate_id") or "fixed_window"),
                "current_round": round_index + 1}, round_index + 1)
            if located.degraded:
                self._degrade("index_stale", located.degraded, "locate")
            if not windows:
                termination = self._termination("failed", round_index, "no_window")
                break

            round_start = time.monotonic()
            budget_frames = max(0, self.budget.max_frames - self.ledger.frames)
            budget_calls = max(0, self.budget.max_vision_calls - self.ledger.vision_calls)
            windows, frames_per_call, budget_degs = plan_budget_degradation(
                windows, remaining_frames=budget_frames, remaining_calls=budget_calls,
                default_frames_per_call=int(self.budget.frames_per_window))
            for deg in budget_degs:
                self._degrade(str(deg["code"]), str(deg["reason"]), str(deg["step"]),
                              capability=str(deg.get("capability") or ""),
                              action=str(deg.get("action") or ""),
                              reason_text=deg.get("reason_text"))
            self._remember_windows(windows)
            batch = observe_mod.observe_windows(
                self.vision, tenant_id=self.tenant_id, user_id=self.user_id,
                video_id=self.video_id, windows=windows, question=self.question,
                run_id=self.run_id, task_id=self.task_id, lang=self.lang,
                max_frames=budget_frames, max_calls=budget_calls,
                frames_per_call=frames_per_call, should_cancel=self.should_cancel)
            self._candidates_by_round[round_index + 1] = list(windows)
            self._provenance_by_round[round_index + 1] = list(batch.provenance)
            self.provenance.extend(batch.provenance)
            self.frame_refs.extend(batch.frame_refs)
            for call in batch.model_calls:
                call.round_index = round_index + 1
                self.cost_ledger.add(call)
                self._event("model_call_completed", {
                    "model_call_id": call.model_call_id, "status": call.status,
                    "cost": self.cost_ledger.summary()}, round_index + 1)
            for item in batch.degradations:
                self._degrade(str(item.get("code") or "degraded"),
                              str(item.get("reason") or ""), "observe")
            fresh = self._persist_observations(batch)
            self._event("observation_recorded", {
                "observation_id": fresh[0].observation_id if fresh else "",
                "frames_observed": batch.frames_observed,
                "new_evidence_groups": len({item.corroboration_group for item in batch.provenance})},
                round_index + 1)
            self._event("cost_updated", {"cost": self.cost_ledger.summary()}, round_index + 1)
            # Offline replay may consume a previously recorded plan, but never calls
            # a model/heuristic Planner.  Empty plans remain plans, never executions.
            if not self.plan_history:
                if self.tool_plan is None:
                    self.tool_plan = {"source": "offline_replay_empty", "steps": []}
                self.plan_history.append({"round": round_index + 1,
                                          "plan": copy.deepcopy(self.tool_plan),
                                          "executed": []})
                self._event("plan_recorded", {
                    "scene": self.scene or "unknown",
                    "steps": self.tool_plan.get("steps") or [],
                    "source": self.tool_plan.get("source", "")}, round_index + 1)
            policy = self._scene_policy()
            allowed = set(policy.tools) if policy is not None else None
            _plan_steps = [
                item for item in (self.tool_plan.get("steps") or [])
                if item.get("tool") in ("scan", "zoom", "dense_frames")
                and (allowed is None or item.get("tool") in allowed)]
            _want_tool = bool(_plan_steps) and len(self.tool_notes) < 3
            if _want_tool and hasattr(self.vision, "tool_evidence"):
                try:
                    _step = _plan_steps[len(self.tool_notes) % len(_plan_steps)]
                    _kind = str(_step.get("tool") or "scan")
                    _t0 = float(_step.get("t0") or 0.0)
                    _t1 = float(_step.get("t1") or self.duration)
                    ev = self.vision.tool_evidence(
                        video_id=self.video_id, t_start=_t0, t_end=_t1,
                        kind=_kind, max_frames=int(self.budget.frames_per_window),
                        scene=self.scene, honor_window=True)
                except Exception as exc:  # noqa: BLE001 - 工具失败不得打断推理
                    ev = None
                    self._degrade("tool_failed", type(exc).__name__, "tool")
                if ev is not None and getattr(ev, "ok", False):
                    from .. import eyes as eyes_mod

                    res = self.vision.observe(
                        frames=[type("F", (), {"t_s": t, "path": "", "data_b64": b})()
                                for t, b in zip(ev.timestamps, ev.frames_b64, strict=False)],
                        question=self.question,
                        system_note=eyes_mod.describe(ev, self.lang))
                    if getattr(res, "ok", False):
                        self.tool_notes.append({
                            "tool": ev.tool, "meta": ev.meta,
                            "span": [ev.timestamps[0], ev.timestamps[-1]] if ev.timestamps else [0, 0],
                            "frames": len(ev.frames_b64), "text": str(res.text or "")[:1500],
                            "line": eyes_mod.meta_line(ev, self.lang)})
                        # 事件类型必须在 run_events.EVENT_TYPES 里；取证属于一次观察。
                        _span = self.tool_notes[-1]["span"]
                        note_span = f"{_span[0]:.2f}-{_span[1]:.2f}s"
                        self._event("observation_recorded", {
                            "kind": ev.tool, "frames_observed": len(ev.frames_b64),
                            "message": note_span}, round_index + 1)
                        self.ledger.record_observe(
                            frames=len(ev.frames_b64), calls=1,
                            input_tokens=int(getattr(res, "input_tokens", 0) or 0),
                            output_tokens=int(getattr(res, "output_tokens", 0) or 0),
                            observations=0)
                        executed = {
                            "tool": ev.tool,
                            "window": [round(float(_span[0]), 2), round(float(_span[1]), 2)],
                            "planned": [round(float(_t0), 2), round(float(_t1), 2)],
                            "honored": bool(float(_t1) > float(_t0))}
                        if self.plan_history:
                            self.plan_history[-1].setdefault("executed", []).append(executed)
                        self._event("plan_executed", {
                            "planned": executed["planned"],
                            "actual": executed["window"],
                            "tool": executed["tool"]}, round_index + 1)
                        # Replay never revises a plan through a second Planner.
                        # Actual execution remains separate from the recorded plan.
                    else:
                        # 工具拿到了帧但"看图说话"失败：必须留痕，不能静默跳过取证。
                        self._degrade("tool_observe_failed",
                                      str(getattr(res, "error", "") or "unknown")[:120], "tool")
                elif ev is not None and getattr(ev, "unavailable", ""):
                    self._degrade("tool_unavailable", str(ev.unavailable)[:120], "tool")

            if batch.vision_calls:
                self.ledger.record_observe(
                    frames=batch.frames_observed, calls=batch.vision_calls,
                    input_tokens=batch.input_tokens, output_tokens=batch.output_tokens,
                    observations=len(fresh))

            fine_ranges = self._fine_ranges(windows if fresh else [])
            coarse_ranges = self._coarse_ranges(windows if fresh else [])
            self._index_segments = self.index.segments(
                video_id=self.video_id, level="segment", limit=2000)
            report = self._coverage(fine_ranges, coarse_ranges=coarse_ranges,
                                    sufficient=False)
            fully_watched = not report.unscanned_ranges and not [
                item for item in report.scanned_ranges
                if str(item.get("mode")) == "index_only"]

            interpretation = (self._interpret(report)
                              if self.observations and not self.should_cancel() else None)
            self._interpretation = interpretation
            slots = self._fill_slots(state.slots, interpretation, fully_watched,
                                     fine_ranges)
            state.slots = slots

            chain = link_mod.build_chain(
                (interpretation.chain if interpretation and interpretation.ok else []),
                measurement_available=self._has_measurement(),
                fallback_nodes=self._timeline_nodes(),
                corroboration_groups={item.observation_id: item.corroboration_group
                                      for item in self.provenance})
            mechanism = chain.mechanism_observed if chain else False
            assessment = assess_mod.assess(
                self.plan, slots, report,
                event_boundaries=chain.boundaries,
                time_points=[obs.time.start_s for obs in self._observations_in(fine_ranges)],
                occlusions=self._occlusion_count(interpretation),
                identity_ambiguous=False,
                chain_nodes=len(chain.nodes) if chain else 0,
                mechanism_observed=mechanism,
                seconds_precision=(self.plan.question_type == "T2"),
                fully_watched=fully_watched,
            )
            # 计划里的取证步骤没走完时，不因为"槽位够了"就提前收工：
            # 开放式/时序问题至少走 2 次工具轮（最多仍受 3 轮上限约束）。
            min_tool_rounds = 2 if str(self.plan.question_type or "") in ("", "T2", "T5", "T8") else 1
            if (assessment.sufficient and self.tool_notes
                    and len(self.tool_notes) < min_tool_rounds):
                assessment.sufficient = False
                assessment.reason = "tool_gap"
                assessment.note = localized(
                    "计划中的取证步骤还没走完", "Planned evidence steps are not finished")
            self._chains_by_round[round_index + 1] = chain.as_dict()
            self._assessments_by_round[round_index + 1] = {
                "slot_filled": state.slot_progress()[0], "slot_total": state.slot_progress()[1],
                "new_evidence_groups": len({item.corroboration_group for item in batch.provenance}),
                "marginal_gain": max(0, state.slot_progress()[0] - self._last_filled) /
                max(1, len(state.slots)),
                "decision": "stop" if assessment.sufficient else "continue",
                "reason": "sufficient" if assessment.sufficient else "slot_gap",
                "note": assessment.note,
            }
            self._event("link_completed", {
                "observation_id": fresh[0].observation_id if fresh else "",
                "new_evidence_groups": len({item.corroboration_group for item in batch.provenance})},
                round_index + 1)
            filled, total = state.slot_progress()
            self._event("assess_completed", {
                "slot_filled": filled, "slot_total": total,
                "decision": "stop" if assessment.sufficient else "continue",
                "reason": "sufficient" if assessment.sufficient else "slot_gap",
                "cost": self.cost_ledger.summary()}, round_index + 1)
            state.rounds.append(RoundTrace(
                round_index=round_index, action="observe",
                candidate_windows=windows, frames_observed=batch.frames_observed,
                vision_calls=batch.vision_calls,
                observation_ids=[obs.observation_id for obs in fresh],
                slot_filled=filled, slot_total=total,
                latency_ms=(time.monotonic() - round_start) * 1000,
                note=localized(
                    f"看 {batch.frames_observed} 帧，填 {filled}/{total} 槽位",
                    f"Observed {batch.frames_observed} frames; {filled}/{total} slots filled"),
            ))
            report = self._coverage(fine_ranges, coarse_ranges=coarse_ranges,
                                    sufficient=assessment.sufficient)
            state.coverage = report
            self._last_assessment = assessment

            if self.should_cancel():
                termination = self._termination("cancelled", round_index, "user_requested")
                break
            cost_reason = self._cost_cap_reason()
            if cost_reason:
                termination = self._termination("budget", round_index, cost_reason)
                break
            if assessment.sufficient:
                termination = self._termination("sufficient", round_index, assessment.reason)
                break
            if self.ledger.exhausted(time.monotonic()):
                termination = self._termination(
                    "budget", round_index, self.ledger.exhausted(time.monotonic()))
                break
            if round_index > 0 and assess_mod.oscillating(previous_windows, windows):
                termination = self._termination("oscillation", round_index, "windows")
                break
            if round_index > 0 and assess_mod.low_gain(
                    self._last_filled, filled, 0, len(fresh)):
                termination = self._termination("low_gain", round_index, "slots")
                break
            if not fresh and round_index > 0:
                termination = self._termination("low_gain", round_index, "no_new_observation")
                break
            previous_windows = windows
            self._last_filled = filled
            self._last_windows = windows
        if termination is None:
            termination = self._termination("budget", self.ledger.rounds, "rounds")

        state.termination = termination
        state.cost = self._cost()
        state.versions = {
            "segment_index": self._index_version or "none",
            "prompt": "reasoning.interpret@1",
            "model": str(
                getattr(self.interpreter, "model", "") or "none"),
        }
        state.degradations = list(self.degradations)
        final_report = state.coverage or self._coverage([], sufficient=False)
        assessment = self._last_assessment or assess_mod.AssessResult(
            sufficient=False, reason="not_assessed",
            note=localized("没有完成评估", "Assessment did not run"))
        # 第二轮取证：开放式叙述下"看完还差点感觉"，再逐帧摊开看一次峰值附近。
        if (len(self.tool_notes) == 1 and str(self.plan.question_type or "") in ("", "T8")
                and hasattr(self.vision, "tool_evidence")):
            try:
                from .. import eyes as _eyes

                _steps = [x for x in ((self.tool_plan or {}).get("steps") or [])
                          if x.get("tool") in ("scan", "zoom", "dense_frames")]
                _kind2 = (_steps[1]["tool"] if len(_steps) > 1 else "dense_frames")
                ev2 = self.vision.tool_evidence(
                    video_id=self.video_id, t_start=0.0, t_end=self.duration,
                    kind=_kind2, max_frames=int(self.budget.frames_per_window))
                if ev2 is not None and getattr(ev2, "ok", False):
                    res2 = self.vision.observe(
                        frames=[type("F", (), {"t_s": t, "path": "", "data_b64": b})()
                                for t, b in zip(ev2.timestamps, ev2.frames_b64, strict=False)],
                        question=self.question,
                        system_note=_eyes.describe(ev2, self.lang))
                    if getattr(res2, "ok", False):
                        self.tool_notes.append({
                            "tool": ev2.tool, "meta": ev2.meta,
                            "span": ([ev2.timestamps[0], ev2.timestamps[-1]]
                                     if ev2.timestamps else [0, 0]),
                            "frames": len(ev2.frames_b64),
                            "text": str(res2.text or "")[:1500],
                            "line": _eyes.meta_line(ev2, self.lang)})
                        self.ledger.record_observe(
                            frames=len(ev2.frames_b64), calls=1,
                            input_tokens=int(getattr(res2, "input_tokens", 0) or 0),
                            output_tokens=int(getattr(res2, "output_tokens", 0) or 0),
                            observations=0)
            except Exception as exc:  # noqa: BLE001 - 第二轮取证失败不得影响回答
                self._degrade("tool_round2_failed", type(exc).__name__, "tool")

        answer = compose_mod.compose(
            level="A2", question=self.question, question_type=self.plan.question_type,
            interpretation=self._interpretation, assessment=assessment,
            coverage_report=final_report.as_dict(), observations=self.observations,
            termination=termination,
            degradation_codes=[item["code"] for item in self.degradations],
            lang=self.lang, followup=bool(self.prior_scanned),
            count_detail=(self._count_result.as_dict() if self._count_result else None),
            repeat_correction=bool(self.prior_refuted
                                   and self.plan.question_type == "T6"),
        )
        if self.tool_notes:
            # 取证段并入回答（FR-004：必须能说出"用了什么工具、看了哪一段"）
            extra = []
            for note in self.tool_notes:
                tag = "【取证】" if self.lang == "zh" else "[Evidence] "
                extra.append(tag + note["line"] + "\n" + note["text"])
            joined = "\n\n".join(extra)
            text = answer.get("text")
            if isinstance(text, dict):
                key = "zh" if self.lang == "zh" else "en"
                text = dict(text)
                text[key] = (text.get(key) or "") + "\n\n" + joined
                answer["text"] = text
            else:
                answer["text"] = {"zh": joined, "en": joined}
        limitations = list(answer.get("limitations") or []) + self._memory_limitations()
        answer["limitations"] = limitations
        if self._count_result is not None:
            answer["count"] = self._count_result.as_dict()
        claim_id = self._write_claim(answer, final_report, assessment)
        if self._conflicts:
            self._queue_conflicts(claim_id)
        if claim_id and self.db is not None:
            claim = evidence_store.get_claim(
                self.db, self.tenant_id, self.user_id, claim_id)
            if claim is not None:
                answer["claims"] = [{
                    "claim_id": claim["claim_id"], "state": claim["state"],
                    "statement": claim["statement"],
                    "evidence_ids": claim["evidence_ids"],
                    "counter_evidence_ids": claim["counter_evidence_ids"],
                    "citations": claim["citations"],
                }]
        contract = build_question_contract(self.question)
        task_plan = planner.build_task_graph(contract, [self.video_id])
        coverage2 = coverage_v2.build_coverage_v2(
            video_id=self.video_id, duration_s=self.duration,
            frame_times=[item.time_s for item in self.frame_refs],
            observed_ranges=[item for item in final_report.scanned_ranges if item.get("mode") == "fine"],
            index_ranges=[item for item in final_report.scanned_ranges if item.get("mode") == "index_only"],
            index_version=self._index_version, sufficient=assessment.sufficient,
            failed_decode=any(item.get("reason", "").startswith("frame_extract") for item in self.degradations))
        answer["cost_v2"] = self.cost_ledger.summary()
        answer = answer_gate.apply_answer_gate(
            answer, evidence_sufficient=assessment.sufficient,
            negation_eligible=coverage2["negation_eligible"])
        answer["coverage_v2"] = coverage2
        answer["task_graph"] = task_plan
        trace = trace_v2.build(
            state, question=self.question, video_id=self.video_id,
            provenance=self.provenance, model_calls=self.cost_ledger.calls, coverage=coverage2,
            candidates_by_round=self._candidates_by_round, chains_by_round=self._chains_by_round,
            assessment_by_round=self._assessments_by_round, answer=answer,
            plan_version=task_plan["plan_version"],
            provenance_by_round=self._provenance_by_round)
        answer["reasoning_trace"] = trace
        return ReasoningOutcome(
            answer=answer, state=state, observations=self.observations,
            claim_id=claim_id, degradations=self.degradations, trace_v2_data=trace)

    def _memory_limitations(self) -> list[str]:
        """Declare only actual learning disablement and active-memory skips."""
        out: list[str] = []
        if self._memory_disabled:
            out.append("未使用历史记忆（学习已关闭，PANOPTES_LEARNING_OFF）。"
                       if self.lang == "zh" else
                       "Historical memory was not used (learning is disabled).")
        if self._negative_skips:
            spans = "、".join(f"{float(item['start_s']):.1f}–{float(item['end_s']):.1f}s"
                              for item in self._negative_skips[:6])
            ids = "、".join(sorted({item["record_id"] for item in self._negative_skips
                                    if item["record_id"]})[:4]) or "未记录"
            out.append(
                f"因 {len(self._negative_skips)} 条经人工审批的负记忆（记录 {ids}），"
                f"已跳过 {spans}；负记忆不替代本轮证据。"
                if self.lang == "zh" else
                f"Skipped {spans} based on {len(self._negative_skips)} human-approved "
                f"negative-memory record(s) [{ids}]; negative memory is not evidence "
                "for this turn.")
        if self._conflicts:
            out.append(
                "负记忆与本次提问冲突：本轮以重新取证为准（冲突样本已入待复核队列）。"
                if self.lang == "zh" else
                "Negative memory conflicts with this question: this turn re-collects evidence "
                "and the conflict is queued for review.")
        return out

    def _queue_conflicts(self, claim_id: str) -> None:
        """T121：冲突只进候选队列（待复核），绝不自动改判据。"""
        from ..loop import learning as learning_mod

        evidence_ids = [item.observation_id for item in self.observations[:6]]
        if not evidence_ids:
            self._event("learning_conflict_unproven", {"count": len(self._conflicts)})
            return
        for item in self._conflicts[:4]:
            try:
                case = learning_mod.propose(
                    "conflict",
                    payload={"window": item["window"], "records": item["records"]},
                    provenance={
                        "run_id": self.run_id,
                        "investigation_id": "inv_" + str(self.run_id).replace("run_", ""),
                        "evidence_ids": evidence_ids,
                        "version": 1,
                    },
                    scope={"video_id": self.video_id, "tenant_id": self.tenant_id},
                    reason_zh="负记忆与本次取证冲突：本轮证据优先，待人工复核。",
                    reason_en="Negative memory conflicts with this turn's evidence; "
                              "the current turn wins and is queued for review.",
                    claims=[{"claim_id": claim_id}] if claim_id else [],
                )
                self._event("learning_conflict_queued", {"case_id": case["case_id"],
                                                         "window": item["window"]})
            except Exception as exc:  # noqa: BLE001 - 学习入队失败不得阻断回答
                self._event("learning_conflict_queue_failed",
                            {"error": type(exc).__name__})

    # -- internals ------------------------------------------------------
    def _event(self, event_type: str, payload: dict | None = None,
               round_index: int | None = None) -> None:
        """Publish safe execution facts after their corresponding state is committed."""
        if self.db is None:
            return
        run_events.append(self.db, tenant_id=self.tenant_id, user_id=self.user_id,
                          run_id=self.run_id, event_type=event_type,
                          payload=payload or {}, round_index=round_index)

    def _load_memory(self) -> None:
        """Replay only active, scoped negative memory from the current index generation."""
        from ..loop import learning as learning_mod

        if not learning_mod.enabled():
            self._memory_disabled = True
            self.memory_records = []
            self._negatives = []
            self._pending_negatives = []
            self._event("memory_disabled", {"reason": "PANOPTES_LEARNING_OFF"})
            return
        try:
            recalled = [
                record for record in self.memory.recall(
                    video_id=self.video_id, question=self.question, limit=8)
                if isinstance(record, dict)
            ]
        except Exception:  # noqa: BLE001 - 记忆不可用不得阻断分析
            recalled = []
        try:
            negatives = [
                record for record in self.memory.negative_findings(
                    video_id=self.video_id, limit=20)
                if isinstance(record, dict)
            ]
        except Exception:  # noqa: BLE001
            negatives = []

        def is_negative(record: dict) -> bool:
            return str(record.get("kind") or "") in {"negative", "negative_memory"}

        # Negative memory has exactly one behavioural path: _negatives ->
        # _drop_negative_windows.  It never enters summary/planning context.
        self.memory_records = [record for record in recalled if not is_negative(record)]
        candidates = [record for record in recalled if is_negative(record)] + negatives
        current = str(self._index_version or "")
        context = {
            "tenant_id": self.tenant_id,
            "user_id": self.user_id,
            "video_id": self.video_id,
        }
        kept: list[dict] = []
        pending: list[dict] = []
        rejected = 0
        duplicates = 0
        seen_pending: set[str] = set()
        seen_kept: set[str] = set()
        for record in candidates:
            record_id = str(
                record.get("record_id") or record.get("case_id") or record.get("id") or "")
            if not _negative_memory_approved(
                    record, current_index_generation=current, context=context):
                lifecycle = str(
                    record.get("status") or record.get("lifecycle_status")
                    or record.get("approval_status") or "pending_review")
                if lifecycle in {"pending_review", "approved", ""}:
                    if record_id not in seen_pending:
                        pending.append(record)
                        seen_pending.add(record_id)
                else:
                    rejected += 1
                continue
            if record_id in seen_kept:
                duplicates += 1
                continue
            kept.append(record)
            seen_kept.add(record_id)
        self._negatives = kept
        self._pending_negatives = pending
        if self.memory_records or candidates:
            self._event("memory_reuse", {
                "summaries": len(self.memory_records),
                "negative_windows": len(kept),
                "pending_negative_windows": len(pending),
                "inactive_negative_windows": len(pending) + rejected,
                "rejected_or_stale_negative_windows": rejected,
                "duplicate_negative_windows": duplicates,
                "index_version": current})

    def _memory_note(self) -> str:
        """给计划提示词的"别重复看"上下文；摘要不得作为证据。"""
        spans: list[str] = []
        for record in self.memory_records[:4]:
            scope = record.get("scope") or {}
            time_range = scope.get("time") or {}
            start = float(time_range.get("start_s") or 0.0)
            end = float(time_range.get("end_s") or 0.0)
            if end > start:
                spans.append(f"{start:.1f}-{end:.1f}s")
        for note in self.tool_notes:
            span = note.get("span") or []
            if len(span) == 2:
                spans.append(f"{float(span[0]):.1f}-{float(span[1]):.1f}s")
        if not spans:
            return ""
        return "已经看过/有记忆的窗口：" + "、".join(dict.fromkeys(spans)) + "（避免重复看）"

    def _scene_policy(self):
        try:
            from .. import eyes_tools

            return eyes_tools.scene_policy(self.scene or "unknown")
        except Exception:  # noqa: BLE001
            return None

    def _drop_negative_windows(self, windows: list[dict]) -> list[dict]:
        """Drop only windows covered by an active record's exact approved scope."""
        if not windows or not self._negatives:
            return windows
        kept: list[dict] = []
        dropped = 0
        current = str(getattr(self, "_index_version", "") or "")
        base_context = {
            "tenant_id": str(getattr(self, "tenant_id", "") or ""),
            "user_id": str(getattr(self, "user_id", "") or ""),
            "video_id": str(getattr(self, "video_id", "") or ""),
        }
        for window in windows:
            start = float(window.get("start_s") or 0.0)
            end = float(window.get("end_s") or 0.0)
            context = dict(base_context)
            context["subject_scope_required"] = True
            subject = str(
                window.get("subject") or window.get("subject_id")
                or window.get("target_id") or "")
            if subject:
                context["subject"] = subject
            hit_record: dict | None = None
            for record in self._negatives:
                if not _negative_memory_approved(
                        record, current_index_generation=current, context=context):
                    continue
                scope = record.get("scope") or {}
                span = scope.get("time") or {}
                n_start = float(span.get("start_s") or 0.0)
                n_end = float(span.get("end_s") or 0.0)
                if end >= n_start and start <= n_end:
                    hit_record = record
                    break
            if hit_record is not None:
                hint = self.plan.time_hint or {}
                hint_start = float(hint.get("start_s") or 0.0)
                hint_end = float(hint.get("end_s") or 0.0)
                if hint and end >= hint_start and start <= hint_end:
                    # 用户点名了负记忆覆盖的区间：本轮证据优先，不跳过，记冲突候选。
                    kept.append(window)
                    self._conflicts.append({
                        "window": {"start_s": start, "end_s": end},
                        "records": [str(
                            hit_record.get("record_id") or hit_record.get("case_id")
                            or hit_record.get("id") or "")],
                        "reason": "user_asked_about_negative_window",
                    })
                    continue
                self._negative_skips.append({
                    "record_id": str(
                        hit_record.get("record_id") or hit_record.get("case_id")
                        or hit_record.get("id") or ""),
                    "start_s": start, "end_s": end,
                })
                dropped += 1
            else:
                kept.append(window)
        if dropped:
            self._event("memory_reuse", {
                "dropped_windows": dropped, "kept_windows": len(kept),
                "reason": "negative_finding_current_index",
                "skips": [dict(item) for item in self._negative_skips]})
        if not kept:
            return windows
        return kept

    def _uniform_windows(self, existing: list[dict]) -> list[dict]:
        """把首轮窗口换成"覆盖全片"的均匀切片（保留原有窗口数上限）。"""
        count = max(2, min(int(self.budget.windows_per_round or 4), 8))
        step = self.duration / count
        out = [
            {"start_s": round(i * step, 3), "end_s": round(min(self.duration, (i + 1) * step), 3),
             "mode": "coarse", "candidate_id": f"uniform_{i}"}
            for i in range(count)
        ]
        # 定位窗里已明确的时间点仍然保留（例如用户问了"第几秒"），只补首轮全片覆盖。
        for window in existing or []:
            out.append({**dict(window), "candidate_id": str(window.get("candidate_id") or "located")})
        return out

    def _windows_for_round(self, windows: list[dict], round_index: int) -> list[dict]:
        """首轮尊重定位；追问时只补未看区间（US6 增量覆盖）。"""
        if round_index == 0 and self.prior_scanned:
            unseen: list[dict] = []
            for window in windows:
                unseen.extend(coverage_mod.increment_ranges(
                    self.prior_scanned, start_s=float(window["start_s"]),
                    end_s=float(window["end_s"])))
            if unseen:
                windows = unseen[: self.budget.windows_per_round]
            else:
                # 上一轮已覆盖定位窗：改看尚未覆盖的区间，而不是重复扫描同一段。
                remaining = coverage_mod.increment_ranges(
                    self.prior_scanned, start_s=0.0, end_s=self.duration)
                if remaining:
                    windows = remaining[: self.budget.windows_per_round]
        # 短片的排除类问题：整段细看一次，才能诚实地否定预设。
        if (self.plan.question_type == "T6" and self.duration <= 120.0
                and round_index == 0 and self._budget_allows_full_short()):
            windows = [{"start_s": 0.0, "end_s": self.duration, "mode": "fine"}]
        # Keep adjacent candidate windows separate for independent model calls;
        # coverage normalization happens only when calculating viewed ranges.
        valid = [dict(window) for window in windows
                 if 0 <= float(window["start_s"]) < float(window["end_s"])
                 and float(window["start_s"]) < self.duration]
        # 选窗口按"定位打分顺序"（locate 已排序），执行顺序再按时间排；
        # 否则有了候选池也只会永远看最早的那几段。
        selected = self._novel_windows(valid)
        return sorted(selected, key=lambda item: float(item["start_s"]))

    def _candidate_pool_size(self) -> int:
        """一次定位拿多少个候选：够所有轮次各取 windows_per_round，且不超过调用上限。

        旧实现每轮只取 3 个候选、且 locate 是确定性的——第 2/3 轮会把同一段再看一遍，
        长视频里等于花 3 倍预算看同一个窗口。池子按 `轮数 × 每轮窗口` 取，
        由 `_novel_windows` 保证每轮看的是新窗口。
        """
        per_round = max(1, int(self.budget.windows_per_round))
        rounds = max(1, int(self.budget.rounds))
        cap = max(per_round, int(self.budget.max_vision_calls))
        return max(per_round, min(cap, per_round * rounds))

    def _remember_windows(self, windows: list[dict]) -> None:
        for window in windows or []:
            self._seen_ranges.append({
                "start_s": float(window.get("start_s") or 0.0),
                "end_s": float(window.get("end_s") or 0.0)})

    def _novel_windows(self, windows: list[dict]) -> list[dict]:
        """本轮只看没看过的窗口；全都看过才退回原窗口（不能空转）。"""
        limit = max(1, int(self.budget.windows_per_round))
        if not self._seen_ranges:
            return windows[:limit]
        fresh = [window for window in windows if not self._window_seen(window)]
        return (fresh or windows)[:limit]

    def _window_seen(self, window: dict) -> bool:
        start = float(window.get("start_s") or 0.0)
        end = float(window.get("end_s") or 0.0)
        for seen in self._seen_ranges:
            overlap = (min(end, float(seen["end_s"]))
                       - max(start, float(seen["start_s"])))
            if overlap > 0.5:
                return True
        return False

    def _budget_allows_full_short(self) -> bool:
        remaining_frames = self.budget.max_frames - self.ledger.frames
        remaining_calls = self.budget.max_vision_calls - self.ledger.vision_calls
        return remaining_frames >= 6 and remaining_calls >= 1

    def _persist_observations(self, batch: observe_mod.ObservationBatch) -> list[Observation]:
        if batch.observations:
            batch.observations = [
                obs for obs in batch.observations
                if obs.observation_id not in self._observation_ids]
        stored: list[Observation] = []
        if self.db is not None:
            stored = observe_mod.persist(
                self.db, batch, run_id=self.run_id, task_id=self.task_id,
                video_id=self.video_id)
        else:
            stored = list(batch.observations)
        for obs in stored:
            if obs.observation_id in self._observation_ids:
                continue
            self._observation_ids.add(obs.observation_id)
            self.observations.append(obs)
        return stored

    def _fine_ranges(self, windows: list[dict]) -> list[dict]:
        # 只有 `fine` 窗口算细看；`coarse`（均匀粗看）单独记为"看过但不够细"。
        # 旧实现把 coarse 也改写成 fine，导致 300s 视频 3 个粗看窗被当成
        # "全片细看"，进而写负记忆（宪法 V：覆盖声明必须如实）。
        ranges = list(self.prior_scanned)
        ranges.extend({**dict(window), "mode": "fine"} for window in windows
                      if str(window.get("mode") or "fine") == "fine")
        return coverage_mod.normalize_ranges(ranges, duration_s=self.duration)

    def _coarse_ranges(self, windows: list[dict]) -> list[dict]:
        rows = [{**dict(window), "mode": "index_only"} for window in windows
                if str(window.get("mode")) == "coarse"]
        if not rows:
            return []
        return coverage_mod.normalize_ranges(rows, duration_s=self.duration)

    def _coverage(self, fine_ranges: list[dict], *, sufficient: bool,
                  coarse_ranges: list[dict] | None = None):
        index_ranges = []
        for segment in self._index_segments:
            time = segment.get("time") or {}
            index_ranges.append({
                "start_s": float(time.get("start_s") or 0.0),
                "end_s": float(time.get("end_s") or 0.0),
                "mode": "index_only",
            })
        # `watched_frames` 是"实际看过多少帧"，必须包含粗看窗；否则 90 帧粗看
        # 会被报成 0 帧（2026-11-02 实测），审计会误判成"什么都没看"。
        frame_times = sorted({item.time_s for item in self.frame_refs})
        viewed_ranges = list(fine_ranges) + list(coarse_ranges or [])
        # Precision is local to each viewed window, never averaged across a long
        # unviewed gap between two candidates.
        fps_by_range = []
        for row in viewed_ranges:
            local = [value for value in frame_times
                     if float(row["start_s"]) <= value <= float(row["end_s"])]
            span = local[-1] - local[0] if len(local) > 1 else 0.0
            fps_by_range.append((len(local) - 1) / span if span > 0 else (1.0 if local else 0.0))
        effective_fps = max(fps_by_range, default=0.0)
        # 粗看窗只记为"看过但不够细"（index_only 粒度），不得支持否定结论。
        return coverage_mod.build_coverage(
            level="A2", video_ids=[self.video_id], duration_s=self.duration,
            fine_ranges=fine_ranges,
            index_ranges=list(index_ranges) + list(coarse_ranges or []),
            watched_frames=len(frame_times),
            sampling={"method": "decoded_frames",
                      "fps": round(effective_fps, 6), "max_frames": self.budget.max_frames},
            index_version=self._index_version or "none", sufficient=sufficient,
            notes=localized(
                "覆盖只描述本次实际查看/索引的范围，不等于全视频已核实。",
                "Coverage describes only what was viewed or indexed in this run; "
                "it is not a full-video verification."),
            created_at=now_iso(),
        )

    def _observations_in(self, ranges: list[dict]) -> list[Observation]:
        out: list[Observation] = []
        for obs in self.observations:
            t = float(obs.time.start_s)
            if any(float(item["start_s"]) - 0.05 <= t <= float(item["end_s"]) + 0.05
                   for item in ranges):
                out.append(obs)
        return out

    def _nearest(self, t: float | None, limit: int = 4) -> list[str]:
        if not self.observations:
            return []
        if t is None:
            return [obs.observation_id for obs in self.observations[:limit]]
        ordered = sorted(self.observations,
                         key=lambda obs: abs(float(obs.time.start_s) - float(t)))
        return [obs.observation_id for obs in ordered[:limit]]

    def _fill_slots(self, slots: list[EvidenceSlot],
                    interpretation: Interpretation | None,
                    fully_watched: bool,
                    fine_ranges: list[dict]) -> list[EvidenceSlot]:
        if not self.observations:
            return slots
        ok = bool(interpretation and interpretation.ok)
        answer_present = bool(
            interpretation and (interpretation.answer_zh or interpretation.answer_en)
            and interpretation.confidence >= 0.2) if ok else False
        time_present = bool(interpretation and interpretation.time_s is not None) if ok else False
        evidence_near = self._nearest(
            interpretation.time_s if interpretation else None)
        evidence_all = [obs.observation_id for obs in self.observations][:6]
        refuted_full = bool(
            fully_watched and ok and interpretation is not None
            and interpretation.premise_status == "refuted")
        out: list[EvidenceSlot] = []
        for slot in slots:
            if slot.status == "filled":
                out.append(slot)
                continue
            if refuted_full and slot.type != "counter_evidence":
                # 预设被充分否定时，时间/实体槽位由同一批观察共同支撑。
                out.append(slot.model_copy(update={
                    "status": "filled", "evidence_ids": evidence_all}))
                continue
            if slot.type == "counter_evidence":
                plan = premise_mod.plan_refutation(
                    self.presuppositions, coverage_sufficient=fully_watched,
                    counter_evidence_ids=(
                        evidence_all if ok and interpretation.premise_status == "refuted"
                        else []))
                if plan.status == "refuted":
                    out.append(slot.model_copy(update={
                        "status": "filled", "evidence_ids": evidence_all}))
                elif plan.status == "insufficient" and fully_watched:
                    out.append(slot.model_copy(update={
                        "status": "insufficient",
                        "note": localized(plan.reason_zh, plan.reason_en)}))
                else:
                    out.append(slot)
                continue
            if slot.type == "time" and time_present:
                out.append(slot.model_copy(update={
                    "status": "filled", "evidence_ids": evidence_near}))
                continue
            explicit_insufficient = bool(
                interpretation and (interpretation.insufficient_reason_zh
                                    or interpretation.insufficient_reason_en)
                and not answer_present)
            if answer_present or (fully_watched and ok and fine_ranges and not explicit_insufficient):
                out.append(slot.model_copy(update={
                    "status": "filled", "evidence_ids": evidence_near or evidence_all}))
                continue
            out.append(slot)
        return out

    def _interpret(self, report) -> Interpretation | None:
        payload = [{
            "observation_id": obs.observation_id,
            "t_start": obs.time.start_s,
            "t_end": obs.time.end_s,
            "capability_id": obs.method.capability_id,
            "summary": obs.content.summary.model_dump(mode="json"),
        } for obs in self.observations]
        call = ModelCallRecord.started(
            call_id="call_" + gen_id("").replace("-", "")[:16],
            task_id=self.task_id or self.run_id, purpose="interpretation",
            model=str(getattr(self.interpreter, "model", "") or "unknown"),
            model_profile_id=str(getattr(self.interpreter, "profile_id", "") or "default"),
            prompt_version="reasoning.interpret@1", round_index=max(1, self.ledger.rounds))
        self.cost_ledger.add(call)
        try:
            result = self.interpreter.interpret(
                question=self.question, question_type=self.plan.question_type,
                observations=payload, coverage=report.as_dict(), lang=self.lang)
        except Exception as exc:
            call.finish(error_code=type(exc).__name__)
            round_no = max(1, self.ledger.rounds)
            self._event("model_call_completed", {
                "model_call_id": call.model_call_id, "status": call.status,
                "cost": self.cost_ledger.summary()}, round_no)
            self._event("cost_updated", {"cost": self.cost_ledger.summary()}, round_no)
            self._degrade("model_unavailable", type(exc).__name__, "interpret",
                          capability="reasoning.interpret")
            return Interpretation(ok=False, error=type(exc).__name__)
        call.finish(input_tokens=result.input_tokens, output_tokens=result.output_tokens,
                    amount=result.amount, error_code=None if result.ok else result.error or "model_error",
                    timed_out="timeout" in result.error.lower())
        round_no = max(1, self.ledger.rounds)
        self._event("model_call_completed", {
            "model_call_id": call.model_call_id, "status": call.status,
            "cost": self.cost_ledger.summary()}, round_no)
        self._event("cost_updated", {"cost": self.cost_ledger.summary()}, round_no)
        if not result.ok:
            self._degrade("model_unavailable", result.error or "interpreter",
                          "interpret", capability="reasoning.interpret")
        else:
            self._attach_evidence_to_chain(result)
        if self._count_result is not None and self._count_result.method == "track_dedup_v1":
            result.count_value = self._count_result.confirmed
            result.count_range = self._count_result.range
            return result
        if (result.ok and self.plan.question_type == "T4"
                and result.count_value is not None):
            self._count_result = count_mod.CountResult(
                confirmed=int(result.count_value),
                range=list(result.count_range or [result.count_value, result.count_value]),
                method="interpreter")
        if (result.ok and self.plan.question_type == "T4"
                and result.count_value is None and result.count_range is None):
            # 计数题：模型没给数时，用逐帧观察文本的中位数+范围兜底；
            # 遮挡/不一致时只给范围（不把峰值当总量）。
            fallback = count_mod.count_from_texts(
                [obs["summary"].get("zh", "") for obs in payload],
                occluded=self._occlusion_count(result) > 0)
            result.count_value = fallback.confirmed
            result.count_range = fallback.range
            result.count_unit_zh = result.count_unit_zh or "个"
            result.count_unit_en = result.count_unit_en or "items"
            self._count_result = fallback
        return result

    def _attach_evidence_to_chain(self, result: Interpretation) -> None:
        """把链节点挂到最近的观察上；否则“机制边”永远缺独立证据。"""
        for node in result.chain:
            t = node.get("t_s")
            if t is None:
                continue
            def distance(obs: Observation, target: float = float(t)) -> float:
                start, end = float(obs.time.start_s), float(obs.time.end_s)
                if start <= target <= end:
                    return 0.0
                return min(abs(start - target), abs(end - target))

            nearest = sorted(self.observations, key=distance)[:2]
            node["evidence_ids"] = [obs.observation_id for obs in nearest
                                    if distance(obs) <= 2.0]

    def _timeline_nodes(self) -> list[dict]:
        return [{"t_s": obs.time.start_s,
                 "label_zh": obs.content.summary.zh[:160],
                 "label_en": obs.content.summary.en[:160],
                 "kind": "observed"} for obs in self.observations]

    def _has_measurement(self) -> bool:
        return any(obs.method.capability_id.startswith("measurement")
                   or obs.modality == "structured" for obs in self.observations)

    def _occlusion_count(self, interpretation: Interpretation | None) -> int:
        if interpretation is None:
            return 0
        text = (interpretation.insufficient_reason_zh + " "
                + interpretation.insufficient_reason_en).lower()
        return 1 if any(key in text for key in ("遮挡", "occlu", "ambiguous", "歧义")) else 0

    def _coverage_for_claim(self, report) -> dict:
        return {
            "sufficient": bool(report.sufficient),
            "index_version": report.index_version,
            "scanned": coverage_mod.counts(report.as_dict()),
        }

    def _write_claim(self, answer: dict, report, assessment) -> str:
        if self.db is None or not self.observations:
            return ""
        claim_id = "claim_" + gen_id("").replace("-", "")[:16]
        statement = LocalizedText(
            zh=str((answer.get("text") or {}).get("zh") or "深推理观察")[:1200],
            en=str((answer.get("text") or {}).get("en") or "Deep reasoning observation")[:1200],
        )
        citations = [
            Citation(citation_id=str(item["citation_id"]),
                     observation_id=str(item["observation_id"]),
                     locator=item.get("locator") or {}, accessible=True)
            for item in answer.get("citations") or []
        ]
        value = {
            "video_id": self.video_id,
            "question_type": self.plan.question_type,
            "time_s": (self._interpretation.time_s if self._interpretation else None),
            "coverage": self._coverage_for_claim(report),
            "assessment": assessment.as_dict(),
            "premise_status": (self._interpretation.premise_status
                               if self._interpretation else "unknown"),
        }
        if self.prior_claim_id:
            # 纠错不覆盖历史：新 Claim 指向被更正的旧 Claim，旧引用仍在。
            value["supersedes_claim_id"] = self.prior_claim_id
        refuted = bool(
            self._interpretation and self._interpretation.ok
            and self._interpretation.premise_status == "refuted"
            and assessment.sufficient
            and compose_mod.fully_watched(report.as_dict()))
        try:
            claim = evidence_store.make_claim(
                claim_id=claim_id, tenant_id=self.tenant_id, user_id=self.user_id,
                statement=statement,
                subject=ClaimSubject(type="video", id=self.video_id),
                predicate=f"reasoning.{self.plan.question_type}",
                value=value, state="refuted" if refuted else "suspected",
                score=(self._interpretation.confidence if self._interpretation else 0.3),
                evidence_ids=[] if refuted else
                [obs.observation_id for obs in self.observations],
                counter_evidence_ids=(
                    [obs.observation_id for obs in self.observations] if refuted else []),
                citations=citations, fusion="reasoning.evidence_loop@1",
            )
            evidence_store.create_claim(
                self.db, claim, run_id=self.run_id, task_id=self.task_id)
            return claim_id
        except Exception as exc:  # noqa: BLE001 - Claim 写入失败需可见但不阻断回答
            self._degrade("evidence_insufficient", f"claim:{type(exc).__name__}",
                          "claim")
            return ""

    def _cost_cap_reason(self) -> str:
        if self.max_cost_usd is None or not self.cost_ledger.calls:
            return ""
        summary = self.cost_ledger.summary()
        if summary.get("amount_status") == "unavailable":
            self._degrade(
                "cost_cap_unverifiable", "amount_unavailable", "budget",
                capability="cost_ledger", action="skip_optional_review",
                reason_text=localized(
                    "设置了费用上限但模型调用单价不可用，无法核验费用上限。",
                    "max_cost_usd is configured, but model pricing is unavailable to verify the cap."))
            return "cost_cap_unverifiable"
        amount = summary.get("amount")
        if amount is not None and float(amount) >= float(self.max_cost_usd):
            return "max_cost_usd"
        return ""

    def _record_deterministic_measurements(self) -> None:
        batch = observe_mod.ObservationBatch()
        seed = self.run_id.replace("_", "").replace("-", "")[:8]
        state_series = self.video.get("state_series")
        if isinstance(state_series, list) and state_series:
            series_res = state_mod.detect_changes(state_series)
            for idx, change in enumerate(series_res.changes, 1):
                obs_id = f"obs_state{seed}{idx}"
                summary = LocalizedText(
                    zh=f"ROI 状态在 {change.t_s:.2f}s 由 {change.before} 变为 {change.after}",
                    en=f"ROI state changed from {change.before} to {change.after} at {change.t_s:.2f}s",
                )
                batch.observations.append(evidence_store.make_observation(
                    observation_id=obs_id, tenant_id=self.tenant_id, user_id=self.user_id,
                    source_type="sensor", source_id=f"{self.video_id}:state:{change.t_s:.2f}",
                    modality="structured", summary=summary,
                    capability_id="measurement.state_change@1", version="1.0",
                    score=1.0, calibrated=True, confidence_source="rule",
                    start_s=change.t_s, end_s=change.t_s,
                    frame_path=f"/api/agent/observations/{obs_id}/frame",
                    label="state_change",
                    attributes={"run_id": self.run_id, **change.as_dict(),
                                "corroboration_group": f"measure_state_{idx}"},
                ))
        tracks = self.video.get("tracks")
        if isinstance(tracks, list) and tracks:
            contract = build_question_contract(self.question)
            if self.plan.question_type == "T4" or "T3" in (contract.get("evaluation_tags") or []):
                self._count_result = count_mod.count_tracks(
                    tracks, occlusions=int(self.video.get("occlusions") or 0))
            for rule in contract.get("rules") or []:
                if rule.get("kind") == "dwell":
                    dwells = measurements_mod.dwell_intervals(
                        tracks, threshold_s=float(rule["threshold_s"]),
                        operator=str(rule["operator"]))
                    for idx, item in enumerate(dwells, 1):
                        obs_id = f"obs_dwell{seed}{idx}"
                        summary = LocalizedText(
                            zh=(f"轨迹 {item['track_id']} 在 {item['start_s']:.2f}–{item['end_s']:.2f}s "
                                f"停留 {item['duration_s']:.2f}s（{item['operator']} {item['threshold_s']}s）"),
                            en=(f"Track {item['track_id']} dwelled {item['duration_s']:.2f}s "
                                f"at {item['start_s']:.2f}-{item['end_s']:.2f}s "
                                f"({item['operator']} {item['threshold_s']}s)"),
                        )
                        batch.observations.append(evidence_store.make_observation(
                            observation_id=obs_id, tenant_id=self.tenant_id, user_id=self.user_id,
                            source_type="sensor", source_id=f"{self.video_id}:dwell:{item['track_id']}",
                            modality="structured", summary=summary,
                            capability_id="measurement.dwell@1", version="1.0",
                            score=1.0, calibrated=True, confidence_source="rule",
                            start_s=float(item["start_s"]), end_s=float(item["end_s"]),
                            frame_path=f"/api/agent/observations/{obs_id}/frame",
                            label="dwell_measurement",
                            attributes={"run_id": self.run_id, **item,
                                        "corroboration_group": f"measure_dwell_{idx}"},
                        ))
            roi_polygon = self.video.get("roi_polygon")
            if isinstance(roi_polygon, list) and len(roi_polygon) >= 3:
                intrusions = measurements_mod.intrusion_intervals(tracks, polygon=roi_polygon)
                for idx, item in enumerate(intrusions, 1):
                    obs_id = f"obs_roi{seed}{idx}"
                    summary = LocalizedText(
                        zh=f"轨迹 {item['track_id']} 在 {item['start_s']:.2f}–{item['end_s']:.2f}s 进入授权 ROI 区域",
                        en=f"Track {item['track_id']} entered the authorized ROI during {item['start_s']:.2f}-{item['end_s']:.2f}s",
                    )
                    batch.observations.append(evidence_store.make_observation(
                        observation_id=obs_id, tenant_id=self.tenant_id, user_id=self.user_id,
                        source_type="sensor", source_id=f"{self.video_id}:roi:{item['track_id']}",
                        modality="structured", summary=summary,
                        capability_id="measurement.roi_intrusion@1", version="1.0",
                        score=1.0, calibrated=True, confidence_source="rule",
                        start_s=float(item["start_s"]), end_s=float(item["end_s"]),
                        frame_path=f"/api/agent/observations/{obs_id}/frame",
                        label="roi_intrusion",
                        attributes={"run_id": self.run_id, **item,
                                    "region": {"shape": "polygon", "coordinates": roi_polygon},
                                    "corroboration_group": f"measure_roi_{idx}"},
                    ))
        if batch.observations:
            self._persist_observations(batch)

    def _degrade(self, code: str, reason: str, step: str,
                 capability: str = "", action: str = "",
                 reason_text: dict | None = None) -> None:
        for item in self.degradations:
            if (item.get("code"), item.get("reason"), item.get("step")) == (
                    code, reason, step):
                return
        entry = {
            "code": code, "reason": reason or code, "step": step,
            "capability": capability}
        if action:
            entry["action"] = action
        if isinstance(reason_text, dict):
            entry["reason_text"] = reason_text
        self.degradations.append(entry)

    def _termination(self, reason: str, round_index: int, detail: str) -> Termination:
        return Termination(
            reason=reason,  # type: ignore[arg-type]
            round=int(round_index),
            note=localized(
                f"终止原因：{reason}（{detail}）",
                f"Terminated: {reason} ({detail})"))

    def _cost(self) -> dict:
        return {
            "calls": self.ledger.vision_calls + (1 if self._interpretation else 0),
            "input_tokens": self.ledger.input_tokens + int(
                self._interpretation.input_tokens if self._interpretation else 0),
            "output_tokens": self.ledger.output_tokens + int(
                self._interpretation.output_tokens if self._interpretation else 0),
            "amount": round(self.ledger.amount + float(
                (self._interpretation.amount or 0.0) if self._interpretation else 0.0), 6),
            "currency": "USD",
        }

    def _fail(self, state: ReasoningState, code: str) -> ReasoningOutcome:
        report = compose_mod.empty_coverage(
            video_ids=[self.video_id], duration_s=max(0.0, self.duration),
            index_version=self._index_version or "none")
        state.coverage = None
        state.termination = self._termination("failed", 0, code)
        state.cost = self._cost()
        state.degradations = [{"code": "capability_unavailable", "reason": code,
                               "step": "locate"}]
        answer = compose_mod.compose(
            level="A2", question=self.question, question_type=self.plan.question_type,
            interpretation=None,
            assessment=assess_mod.AssessResult(
                sufficient=False, reason=code,
                note=localized(f"无法开始取证：{code}", f"Cannot start: {code}")),
            coverage_report=report, observations=[], termination=state.termination,
            degradation_codes=[code], lang=self.lang)
        return ReasoningOutcome(answer=answer, state=state, observations=[],
                                degradations=state.degradations)


def run_reasoning(*, db: Database | None, tenant_id: str, user_id: str,
                  video: dict, question: str, run_id: str,
                  index: IndexPort | None = None, vision: VisionPort | None = None,
                  memory: MemoryPort | None = None,
                  interpreter: InterpreterPort | None = None,
                  question_type: str = "", lang: str = "zh",
                  conversation_id: str = "", task_id: str = "",
                  prior_scanned: list[dict] | None = None,
                  prior_claim_id: str = "",
                  prior_refuted: list[dict] | None = None,
                  max_cost_usd: float | None = None,
                  budget: ReasoningBudget | None = None,
                  pack_events: list[str] | None = None,
                  scene: str = "",
                  offline_replay: bool = False,
                  session_delegate=None,
                  replay_tool_plan: dict | None = None) -> ReasoningOutcome:
    """Compatibility entry; production fails closed unless Session is delegated."""
    from .question import build_question_plan

    plan = build_question_plan(question, question_type=question_type, deep=True)
    controller = ReasoningController(
        db=db, tenant_id=tenant_id, user_id=user_id, video=video, question=question,
        plan=plan, run_id=run_id, index=index, vision=vision, memory=memory,
        interpreter=interpreter, lang=lang, conversation_id=conversation_id,
        task_id=task_id, prior_scanned=prior_scanned, prior_claim_id=prior_claim_id,
        prior_refuted=prior_refuted, max_cost_usd=max_cost_usd, budget=budget,
        pack_events=pack_events, scene=scene, offline_replay=offline_replay,
        session_delegate=session_delegate, replay_tool_plan=replay_tool_plan)
    return controller.run()
