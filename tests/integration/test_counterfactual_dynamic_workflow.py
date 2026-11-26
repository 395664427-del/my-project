"""046 US3 (T019): Four counterfactual dynamic workflow integration tests on live openjiuwen.ReActAgent."""

from __future__ import annotations

import json
import threading
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from panoptes.agent.harness import HarnessBudget, HarnessRuntime
from panoptes.agent.session.budget import DIMENSIONS, BudgetLedger
from panoptes.agent.session.contracts import (
    AcceptanceCriterion,
    QuestionGraph,
    QuestionNode,
    Reason,
    RequiredEvidence,
)
from panoptes.agent.session.invocation import ExecutionOutcome, ToolDescriptor, ToolInvocationWrapper
from panoptes.agent.session.runtime import SessionRuntimeAdapter
from panoptes.agent.session.state import (
    CountSemantics,
    EntityGraph,
    EvidenceGraphRef,
    Fingerprint,
    HypothesisSet,
    TaskContractRef,
    TraceRef,
    WorkingSet,
)
from panoptes.agent.session.stop import StopPolicy
from panoptes.platform.db import Database
from panoptes.platform.modelconfig import Resolved

pytestmark = pytest.mark.integration


def _usage() -> dict[str, Any]:
    return {**{d: 0 for d in DIMENSIONS}, "unknown_dimensions": []}


_STEP_COUNTER = [0]


def _tool_msgs(msgs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for m in msgs:
        if m.get("role") != "tool":
            continue
        raw = str(m.get("content") or "{}")
        if raw.lstrip().startswith("{"):
            out.append(json.loads(raw))
        else:
            out.append({"_folded": raw})
    return out


def _env(tool_args: dict[str, Any], why_en: str = "step") -> str:
    _STEP_COUNTER[0] += 1
    reason = f"{why_en} #{_STEP_COUNTER[0]}"
    return json.dumps({
        "arguments": tool_args,
        "question_id": "q_turn_1",
        "why": {"zh": reason, "en": reason},
        "expected_evidence_gain": {"zh": "获得证据", "en": "gain evidence"},
        "gap_kind": "time",
        "estimated_usage": _usage(),
        "coverage_intent": {"scope": "window"},
    })


class _CounterfactualHttpServer:
    def __init__(self, handler_fn) -> None:
        self.bodies: list[dict[str, Any]] = []
        self._handler_fn = handler_fn
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), self._make_handler())
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.server.server_address[1]}/v1"

    def _make_handler(self) -> type[BaseHTTPRequestHandler]:
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:
                return

            def do_POST(self) -> None:  # noqa: N802
                length = int(self.headers.get("content-length") or 0)
                body = json.loads(self.rfile.read(length) or b"{}")
                idx = len(outer.bodies)
                outer.bodies.append(body)
                msg, finish = outer._handler_fn(idx, body)
                resp = {
                    "id": f"chatcmpl-cf-{idx}",
                    "object": "chat.completion",
                    "created": 0,
                    "model": "fake-vision",
                    "choices": [{"index": 0, "message": msg, "finish_reason": finish}],
                    "usage": {"prompt_tokens": 20, "completion_tokens": 12, "total_tokens": 32},
                }
                raw = json.dumps(resp).encode("utf-8")
                self.send_response(200)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        return Handler

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)


def _init_working_set(inv_id: str) -> WorkingSet:
    now = datetime.now(UTC)
    node = QuestionNode(
        question_id="q_turn_1",
        parent_id=None,
        text={"zh": "包在哪里交接的？", "en": "Where did the bag change hands?"},
        requirement="required",
        acceptance_criteria=(
            AcceptanceCriterion(
                criterion_id="c_1",
                kind="evidence",
                description={"zh": "需证据", "en": "Need evidence"},
                evidence_policy_ref="043.claim-policy@1",
            ),
        ),
        required_evidence=RequiredEvidence(
            claim_types=("scene_attribute",),
            observation_kinds=("visual", "tool_output"),
            measurement_requirement="not_applicable",
            measurement_not_applicable_reason=Reason(code="test", text={"zh": "测试", "en": "test"}),
            min_independent_sources=1,
        ),
        status="investigating",
    )
    return WorkingSet(
        working_set_id="wrk_cf_1",
        investigation_id=inv_id,
        tenant_id="t1",
        user_id="u1",
        revision=1,
        parent_revision=0,
        as_of=now,
        created_at=now,
        trace_cursor=TraceRef.after_planned(trace_id="trc_cf", run_id="run_cf", last_event_id="evt_cf_1", last_seq=1),
        task_contract_ref=TaskContractRef(task_contract_id="tsc_cf", revision=1),
        question_graph=QuestionGraph(
            question_graph_id="qg_cf",
            investigation_id=inv_id,
            revision=1,
            as_of=now,
            root_question_ids=("q_turn_1",),
            questions=(node,),
            status="open",
        ),
        entity_graph=EntityGraph(
            entity_graph_id="eg_cf",
            investigation_id=inv_id,
            revision=1,
            as_of=now,
            status="active",
            count_semantics=CountSemantics(
                detection_count=None,
                unique_tracklet_count=None,
                candidate_entity_count=None,
                dedupe_policy="tracklets_not_entities.v1",
                fragmentation_policy="breaks_not_merged.v1",
            ),
        ),
        hypothesis_set=HypothesisSet(
            hypothesis_set_id="hs_cf",
            investigation_id=inv_id,
            revision=1,
            as_of=now,
            status="open",
        ),
        evidence_graph_ref=EvidenceGraphRef(graph_id="evg_cf", revision=1),
        coverage_cube={"coverage_cube_id": "cc_cf", "investigation_id": inv_id, "revision": 1},
        budget_ledger={"revision": 1, "status": "active", "stopped_by_budget": False},
        delivery_state={
            "delivery_state_id": "ds_cf",
            "investigation_id": inv_id,
            "revision": 1,
            "as_of": now,
            "contract_revision": 1,
            "items": [],
            "status": "pending",
        },
        source_joint_state={},
        fingerprints=(
            Fingerprint(
                source_id="vid_1",
                content_hash="a" * 64,
                timebase_version="v1",
                index_version="idx",
                criteria_version="crit",
                model_profile_id="prof",
                tool_versions={"detect_window": "1.0"},
                prompt_version="p1",
            ),
        ),
        status="current",
    )


def _run_cf(tmp_path: Path, name: str, handler_fn, *, reopen_feedback=()):
    db = Database(tmp_path / f"{name}.db")
    inv_id = f"inv_{name}"
    ws = _init_working_set(inv_id)
    ledger = BudgetLedger(
        inv_id,
        budget_ledger_id=f"bl_{name}",
        limits={
            "model_calls": 20, "input_tokens": 50_000, "output_tokens": 10_000,
            "cpu_s": 100, "wall_s": 100, "decoded_frames": 1000, "storage_bytes": 1_000_000,
        },
    )

    def _detect_handler(args: dict[str, Any]) -> ExecutionOutcome:
        return ExecutionOutcome(
            observations=({
                "evidence": {"kind": "observation", "id": "obs_cf_det"},
                "observation_type": "detection",
                "source_id": "vid_1",
                "content_hash": "sha256:" + "a" * 64,
                "validity": "valid",
                "semantic_status": "not_applicable",
                "artifact_refs": [{"kind": "artifact", "id": "art_cf_det"}],
                "typed_payload": {
                    "tracks": [{
                        "track_id": "trk_person_a",
                        "class_name": "person",
                        "boxes": [{"t": 6.0, "x1": 50.0, "y1": 60.0, "x2": 120.0, "y2": 180.0}],
                    }],
                },
            },),
            coverage_delta=(),
            cost_entries=(),
            result={"tracks": [{"track_id": "trk_person_a"}]},
        )

    def _inspect_handler(args: dict[str, Any]) -> ExecutionOutcome:
        t0 = float(args.get("start_s", 0.0))
        t1 = float(args.get("end_s", 4.0))
        obs_id = f"obs_insp_{int(t0)}_{int(t1)}"
        return ExecutionOutcome(
            observations=({
                "evidence": {"kind": "observation", "id": obs_id},
                "observation_type": "visual",
                "source_id": "vid_1",
                "content_hash": "sha256:" + "b" * 64,
                "validity": "valid",
                "semantic_status": "succeeded",
                "artifact_refs": [{"kind": "artifact", "id": f"art_{obs_id}"}],
                "typed_payload": {
                    "tool": "scan",
                    "window": {"t_start": t0, "t_end": t1},
                    "observation": f"inspected {t0}-{t1}",
                },
            },),
            coverage_delta=(),
            cost_entries=(),
            result={"observation": f"inspected {t0}-{t1}"},
        )

    def _mask_fail_handler(args: dict[str, Any]) -> ExecutionOutcome:
        from panoptes.agent.session.invocation import ToolExecutionError

        out = ExecutionOutcome(
            observations=({
                "evidence": {"kind": "observation", "id": "obs_mask_gap"},
                "observation_type": "tool_output",
                "source_id": "vid_1",
                "content_hash": "sha256:" + "c" * 64,
                "validity": "invalid",
                "semantic_status": "failed",
                "artifact_refs": [{"kind": "artifact", "id": "art_cf_mask"}],
                "typed_payload": {"available": False, "error": "mask_provider_unavailable"},
            },),
            coverage_delta=(),
            cost_entries=(),
            result={"available": False, "error": "mask_provider_unavailable"},
        )
        raise ToolExecutionError("mask_provider_unavailable", outcome=out)

    holder: dict[str, Any] = {}

    def _upd_hyps(args: dict[str, Any]) -> ExecutionOutcome:
        from panoptes.agent.session.object_tools import apply_hypothesis_action

        adapter = holder["adapter"]
        cur = adapter.working_set
        hset = apply_hypothesis_action(
            cur.hypothesis_set,
            cur.question_graph,
            **args,
            known_evidence_ids=adapter.observations.observation_ids,
        )
        return ExecutionOutcome(
            observations=(),
            coverage_delta=(),
            cost_entries=(),
            result={"session_state": {"hypothesis_set": hset.model_dump(mode="json")}},
        )

    def _upd_qg(args: dict[str, Any]) -> ExecutionOutcome:
        from panoptes.agent.session.object_tools import apply_question_action

        adapter = holder["adapter"]
        cur = adapter.working_set
        qg = apply_question_action(
            cur.question_graph,
            **args,
            known_evidence_ids=adapter.observations.observation_ids,
        )
        return ExecutionOutcome(
            observations=(),
            coverage_delta=(),
            cost_entries=(),
            result={"session_state": {"question_graph": qg.model_dump(mode="json")}},
        )

    descriptors = [
        ToolDescriptor("detect_window", "1.0", "p", "1.0", {"type": "object"}, _detect_handler, "read"),
        ToolDescriptor("inspect_video_window", "1.0", "p", "1.0", {"type": "object"}, _inspect_handler, "read"),
        ToolDescriptor("segment_mask", "1.0", "p", "1.0", {"type": "object"}, _mask_fail_handler, "read"),
        ToolDescriptor("update_hypotheses", "1.0", "p", "1.0", {"type": "object"}, _upd_hyps, "read"),
        ToolDescriptor("update_question_graph", "1.0", "p", "1.0", {"type": "object"}, _upd_qg, "read"),
    ]
    wrapper = ToolInvocationWrapper(
        db,
        tenant_id="t1",
        user_id="u1",
        trace_id="trc_cf",
        run_id=f"run_{name}",
        turn_id="turn_cf",
        investigation_id=inv_id,
        tools=descriptors,
        ledger=ledger,
        config_hash="cfg_cf",
        revision_provider=lambda: holder["adapter"].working_set.revision,
    )
    from types import SimpleNamespace
    from panoptes.agent.session.invocation import PlanRequest

    bootstrap = wrapper.plan(PlanRequest(
        working_set_revision=1,
        question_id="q_turn_1",
        capability_id="detect_window",
        arguments={"start_s": 0.0, "end_s": 1.0},
        why={"zh": "初始化游标", "en": "Bootstrap cursor"},
        expected_evidence_gain={"zh": "游标", "en": "Cursor"},
        gap_kind="time",
        estimated_usage=_usage(),
        coverage_intent={
            "question_id": "q_turn_1",
            "partition": "sampled",
            "window": {"t_start": 0.0, "t_end": 1.0, "timebase_id": "tb_cf", "timebase_version": "v1"},
            "roi": {
                "kind": "full_frame",
                "coordinate_space": "not_applicable",
                "bbox": None,
                "polygon": None,
                "frame_width": 1280,
                "frame_height": 720,
                "srid": None,
                "target_entity_ids": [],
                "target_tracklet_ids": [],
            },
            "modality": "visual",
            "max_gap_target_s": 1.0,
            "semantic_required": True,
            "measurement_required": False,
        },
        idempotency_key=f"cf.{name}.bootstrap",
    ))
    ws = ws.model_copy(update={
        "budget_ledger": ledger.snapshot(),
        "trace_cursor": TraceRef.after_planned(
            trace_id="trc_cf",
            run_id=f"run_{name}",
            last_event_id=bootstrap["trace_ref"]["last_event_id"],
            last_seq=bootstrap["trace_ref"]["last_seq"],
        ),
    })

    server = _CounterfactualHttpServer(handler_fn)
    try:
        resolved = Resolved(
            profile_id="prof_cf",
            label="FakeVision",
            source="test",
            base_url=server.base_url,
            api_key="test-key",
            fast_model="fake-vision",
            strong_model="fake-vision",
            vision=True,
            vision_ok=True,
        )
        harness = HarnessRuntime(SimpleNamespace(
            agent_runtime="openjiuwen",
            agent_concurrency=1,
            agent_verify_ssl=False,
        ))
        adapter = SessionRuntimeAdapter(
            harness,
            invocations=wrapper,
            working_set=ws,
            stop_policy=StopPolicy(),
        )
        holder["adapter"] = adapter
        res = adapter.run(
            query="查清背包归属与交接窗口",
            system_prompt="Use tools dynamically based on dossier_view.",
            model="fake-vision",
            resolved=resolved,
            budget=HarnessBudget(max_iterations=8, max_tool_calls=8, timeout_s=30.0),
            ablation_arm="wing_ab_full",
            reopen_feedback=reopen_feedback,
        )
        return res, server.bodies
    finally:
        server.close()


def test_counterfactual_1_observation_triggers_handle_branching(tmp_path: Path) -> None:
    pytest.importorskip("openjiuwen")

    def _handler(idx: int, body: dict[str, Any]):
        msgs = body.get("messages") or []
        tool_msgs = _tool_msgs(msgs)
        if not tool_msgs:
            return {
                "role": "assistant", "content": "",
                "tool_calls": [{"id": "c1", "type": "function", "function": {
                    "name": "detect_window", "arguments": _env({"start_s": 5.0, "end_s": 8.0}),
                }}],
            }, "tool_calls"
        tail_txt = str(msgs[-1].get("content") or "")
        import re as _re
        handle_match = _re.search(r"可引用目标句柄：([^\s(]+)\(", tail_txt)
        if len(tool_msgs) == 1 and handle_match:
            hid = handle_match.group(1)
            # Sees trk_person_a automatically populated in tail [DynamicPlanningHints] -> branches to inspect window with handle!
            return {
                "role": "assistant", "content": "",
                "tool_calls": [{"id": "c2", "type": "function", "function": {
                    "name": "inspect_video_window",
                    "arguments": _env({"tool": "zoom", "start_s": 5.0, "end_s": 8.0, "target_handle": hid}),
                }}],
            }, "tool_calls"
        hid_final = handle_match.group(1) if handle_match else "trk_person_a"
        return {"role": "assistant", "content": f"通过句柄 {hid_final} 在 5-8s 确认人物轨迹。"}, "stop"

    res, _ = _run_cf(tmp_path, "cf1_branch", _handler)
    assert res.working_set.entity_graph.count_semantics.unique_tracklet_count == 1
    assert "trk_person_a" in res.harness.text


def test_counterfactual_2_falsified_hypothesis_causes_window_backtrack(tmp_path: Path) -> None:
    pytest.importorskip("openjiuwen")
    seen_backtrack_window: list[tuple[float, float]] = []

    def _handler(idx: int, body: dict[str, Any]):
        msgs = body.get("messages") or []
        tool_msgs = _tool_msgs(msgs)
        if len(tool_msgs) == 0:
            # First detect late window to produce grounded observation obs_cf_det.
            return {
                "role": "assistant", "content": "",
                "tool_calls": [{"id": "c0", "type": "function", "function": {
                    "name": "detect_window", "arguments": _env({"start_s": 5.0, "end_s": 8.0}),
                }}],
            }, "tool_calls"
        if len(tool_msgs) == 1:
            return {
                "role": "assistant", "content": "",
                "tool_calls": [{"id": "c1", "type": "function", "function": {
                    "name": "update_hypotheses",
                    "arguments": _env({
                        "action": "add",
                        "question_id": "q_turn_1",
                        "statement_zh": "后半段交接",
                        "statement_en": "late handover",
                        "alternative_zh": "前半段交接",
                        "alternative_en": "early handover",
                        "evidence_ids": ["obs_cf_det"],
                    }),
                }}],
            }, "tool_calls"
        tail_txt = str(msgs[-1].get("content") or "")
        if len(tool_msgs) == 2:
            import re as _re
            hyp_match = _re.search(r"'(hyp_[^'(]+)\(", tail_txt)
            assert hyp_match, f"Expected active hyp in tail block: {tail_txt}"
            target_hid = hyp_match.group(1)
            return {
                "role": "assistant", "content": "",
                "tool_calls": [{"id": "c2", "type": "function", "function": {
                    "name": "update_hypotheses",
                    "arguments": _env({
                        "action": "falsify",
                        "hypothesis_id": target_hid,
                        "reason_zh": "后半段无交接动作",
                        "reason_en": "no handover seen in late window",
                        "evidence_ids": ["obs_cf_det"],
                    }),
                }}],
            }, "tool_calls"
        if len(tool_msgs) == 3:
            # Verify TaskPlanningRail tail block projects falsification before backtracking earlier [0, 4]!
            assert "已证伪假说：" in tail_txt
            assert "hypothesis_falsified_ascend_or_backtrack" in tail_txt
            seen_backtrack_window.append((0.0, 4.0))
            return {
                "role": "assistant", "content": "",
                "tool_calls": [{"id": "c3", "type": "function", "function": {
                    "name": "inspect_video_window", "arguments": _env({"tool": "scan", "start_s": 0.0, "end_s": 4.0}),
                }}],
            }, "tool_calls"
        return {"role": "assistant", "content": "初判假说被反证后倒查 0-4s 找到真实交接窗口。"}, "stop"

    res, _ = _run_cf(tmp_path, "cf2_backtrack", _handler)
    assert seen_backtrack_window == [(0.0, 4.0)]
    assert any(h.status == "falsified" for h in res.working_set.hypothesis_set.hypotheses)


def test_counterfactual_3_verification_reject_triggers_targeted_reinspect(tmp_path: Path) -> None:
    pytest.importorskip("openjiuwen")

    def _handler(idx: int, body: dict[str, Any]):
        msgs = body.get("messages") or []
        tool_msgs = _tool_msgs(msgs)
        user_txt = " ".join(str(m.get("content") or "") for m in msgs if m.get("role") == "user")
        if len(tool_msgs) == 0:
            assert "[VERIFICATION_REOPEN]" in user_txt
            assert "claim_rej_target" in user_txt
            return {
                "role": "assistant", "content": "",
                "tool_calls": [{"id": "c1", "type": "function", "function": {
                    "name": "inspect_video_window", "arguments": _env({"tool": "dense_frames", "start_s": 2.0, "end_s": 5.0}),
                }}],
            }, "tool_calls"
        return {"role": "assistant", "content": "已按 [VERIFICATION_REOPEN] 补充查看 2-5s 关键帧。"}, "stop"

    res, _ = _run_cf(
        tmp_path,
        "cf3_reopen",
        _handler,
        reopen_feedback=[{
            "claim_id": "claim_rej_target",
            "question_ids": ["q_turn_1"],
            "reopen_code": "insufficient_coverage",
            "missing_evidence_ids": ["obs_missing_frame_3s"],
            "reason_zh": "缺少 3 秒关键帧视觉确认",
            "reason_en": "Missing 3s visual confirmation",
        }],
    )
    assert len(res.accepted_invocations) >= 1


def test_counterfactual_4_missing_backend_fails_closed_and_model_switches_tool(tmp_path: Path) -> None:
    pytest.importorskip("openjiuwen")

    def _handler(idx: int, body: dict[str, Any]):
        msgs = body.get("messages") or []
        tool_msgs = _tool_msgs(msgs)
        if len(tool_msgs) == 0:
            return {
                "role": "assistant", "content": "",
                "tool_calls": [{"id": "c1", "type": "function", "function": {
                    "name": "segment_mask", "arguments": _env({"t_s": 2.0}),
                }}],
            }, "tool_calls"
        if len(tool_msgs) == 1:
            assert tool_msgs[0].get("execution_status") == "failed" or tool_msgs[0].get("error")
            return {
                "role": "assistant", "content": "",
                "tool_calls": [{"id": "c2", "type": "function", "function": {
                    "name": "inspect_video_window", "arguments": _env({"tool": "scan", "start_s": 1.0, "end_s": 3.0}),
                }}],
            }, "tool_calls"
        return {"role": "assistant", "content": "掩码后端不可用，已切换视觉窗口观察 1-3s。"}, "stop"

    res, _ = _run_cf(tmp_path, "cf4_fallback", _handler)
    assert any(
        (((inv.get("planned") or {}).get("payload") or {}).get("capability") or {}).get("capability_id")
        == "inspect_video_window"
        for inv in res.accepted_invocations
    )
