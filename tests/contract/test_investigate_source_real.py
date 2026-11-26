"""055 T016（US2）：investigate_source 真实跨源子勘查契约（去桩）。

模型是本地 HTTP mock（OpenAI 兼容），但子执行是真实的：同一
InvestigationSession 内核（service.create(parent_investigation_id=父) +
同一 build_session_turn_runner/SessionRuntimeAdapter），真实解码视频帧、
真实工具轨迹、真实证据图合并。断言覆盖 quickstart §3 / cross-source-child.schema.json：

- 真实执行（非桩）：evidence_graph 非 None、子会话父子链接、真实工具轨迹；
- 租约预算 ≤ 父剩余 × 0.5，token 上限按比缩放，未知维度保持 null；
- 越权/不存在同形 404；父剩余耗尽 429；
- 子结论出生 suspected / body_eligible=False；
- 跨源借框 handle_source_mismatch 拒绝；
- 子失败诚实进 failed_ranges（不伪造证据图）。

这些测试证明机制/隔离/契约，不是真实摄像头质量证据（宪法 VI）。
"""
from __future__ import annotations

import asyncio
import json
import threading
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from panoptes.agent import agent_runtime, scene_guard
from panoptes.agent.harness import HarnessRuntime
from panoptes.agent.harness.rails.subagent_rail import SubagentRail, SubagentScopeError
from panoptes.agent.session.budget import BudgetLedger
from panoptes.agent.session.contracts import (
    AcceptanceCriterion,
    QuestionGraph,
    QuestionNode,
    Reason,
    RequiredEvidence,
)
from panoptes.agent.session.handles import HandleResolutionError, resolve_target_handle
from panoptes.agent.session.invocation import ToolInvocationWrapper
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
from panoptes.platform import modelconfig, repo
from panoptes.platform.config import PlatformSettings
from panoptes.platform.db import Database

pytestmark = pytest.mark.contract

CHILD_MARK = "核查B路"


def _make_video(path: Path, color: tuple[int, int, int]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 8.0, (160, 90))
    for _ in range(16):
        img = np.full((90, 160, 3), 25, dtype=np.uint8)
        img[20:70, 30:80] = color
        writer.write(img)
    writer.release()
    return path


def _has_image(messages: list) -> bool:
    for msg in messages:
        content = msg.get("content")
        if isinstance(content, list):
            for part in content:
                if isinstance(part, dict) and part.get("type") == "image_url":
                    return True
    return False


class _MockModel:
    """确定性本地 mock：视觉请求回观察文本；子 ReAct 先 scan 再收尾。"""

    def __init__(self, *, fail_child_vision: bool = False) -> None:
        self.bodies: list[dict] = []
        self.fail_child_vision = fail_child_vision
        srv = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):  # noqa: A003 - silence test server
                pass

            def do_POST(self):  # noqa: N802 - BaseHTTPRequestHandler API
                n = int(self.headers.get("content-length") or 0)
                body = json.loads(self.rfile.read(n) or b"{}")
                srv.bodies.append(body)
                messages = body.get("messages") or []
                user_text = ""
                for msg in messages:
                    if msg.get("role") == "user":
                        content = msg.get("content")
                        user_text = content if isinstance(content, str) else json.dumps(content, ensure_ascii=False)
                tool_msgs = [m for m in messages if m.get("role") == "tool"]
                is_child = CHILD_MARK in str(user_text)
                if _has_image(messages):
                    # 视觉请求只带工具 question（不含父问句 CHILD_MARK），无法按
                    # is_child 识别；本契约套件里只有子勘查会发视觉请求，故
                    # fail_child_vision 直接作用于全部视觉请求。
                    if srv.fail_child_vision:
                        self.send_response(500)
                        self.send_header("content-length", "0")
                        self.end_headers()
                        return
                    msg = {"role": "assistant",
                           "content": "画面中可见一名行人沿路边行走，未见异常接触。t=0.5–1.5s。"}
                    finish = "stop"
                elif is_child and not tool_msgs:
                    msg = {"role": "assistant", "content": "", "tool_calls": [{
                        "id": "call_child_1", "type": "function",
                        "function": {"name": "inspect_video_window",
                                     "arguments": json.dumps({
                                         "tool": "scan", "start_s": 0.0, "end_s": 2.0,
                                         "question": "B路有没有行人？"})},
                    }]}
                    finish = "tool_calls"
                elif is_child:
                    msg = {"role": "assistant",
                           "content": "B路0–2秒可见一名行人沿路边行走（疑似，需复核）。"}
                    finish = "stop"
                else:
                    msg = {"role": "assistant", "content": "ok"}
                    finish = "stop"
                out = {"id": "chatcmpl-test", "object": "chat.completion", "created": 0,
                       "model": "mock",
                       "choices": [{"index": 0, "message": msg, "finish_reason": finish}],
                       "usage": {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120}}
                raw = json.dumps(out).encode()
                self.send_response(200)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.server.server_address[1]}/v1"

    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()


def _working_set(inv_id: str, tenant: str, user: str, source_ids: list[str]) -> WorkingSet:
    now = datetime.now(UTC)
    node = QuestionNode(
        question_id="q_turn_1", parent_id=None,
        text={"zh": "B 路是否出现行人？", "en": "Does cam_b show a pedestrian?"},
        requirement="required",
        acceptance_criteria=(AcceptanceCriterion(
            criterion_id="c_1", kind="evidence",
            description={"zh": "需证据", "en": "Need evidence"},
            evidence_policy_ref="043.claim-policy@1"),),
        required_evidence=RequiredEvidence(
            claim_types=("scene_attribute",), observation_kinds=("visual",),
            measurement_requirement="not_applicable",
            measurement_not_applicable_reason=Reason(code="test", text={"zh": "t", "en": "t"}),
            min_independent_sources=1),
        status="investigating",
    )
    return WorkingSet(
        working_set_id=f"wrk_{inv_id}", investigation_id=inv_id, tenant_id=tenant, user_id=user,
        revision=1, parent_revision=0, as_of=now, created_at=now,
        trace_cursor=TraceRef.after_planned(trace_id=f"trc_{inv_id}", run_id=f"run_{inv_id}", last_event_id="evt_0", last_seq=1),
        task_contract_ref=TaskContractRef(task_contract_id=f"tsc_{inv_id}", revision=1),
        question_graph=QuestionGraph(
            question_graph_id=f"qg_{inv_id}", investigation_id=inv_id, revision=1, as_of=now,
            root_question_ids=("q_turn_1",), questions=(node,), status="open"),
        entity_graph=EntityGraph(
            entity_graph_id=f"eg_{inv_id}", investigation_id=inv_id, revision=1, as_of=now,
            status="active",
            count_semantics=CountSemantics(
                detection_count=None, unique_tracklet_count=None, candidate_entity_count=None,
                dedupe_policy="tracklets_not_entities.v1", fragmentation_policy="breaks_not_merged.v1")),
        hypothesis_set=HypothesisSet(hypothesis_set_id=f"hs_{inv_id}", investigation_id=inv_id, revision=1, as_of=now, status="open"),
        evidence_graph_ref=EvidenceGraphRef(graph_id=f"evg_{inv_id}", revision=1),
        coverage_cube={"coverage_cube_id": f"cc_{inv_id}", "investigation_id": inv_id, "revision": 1},
        budget_ledger={"revision": 1, "status": "active", "stopped_by_budget": False},
        delivery_state={"delivery_state_id": f"ds_{inv_id}", "investigation_id": inv_id, "revision": 1,
                        "as_of": now, "contract_revision": 1, "items": [], "status": "pending"},
        source_joint_state={},
        fingerprints=tuple(
            Fingerprint(source_id=sid, content_hash=("a" * 64) if i == 0 else ("b" * 64),
                        timebase_version="v1", index_version="none", criteria_version="c",
                        model_profile_id="p", tool_versions={"scan": "1"}, prompt_version="p1")
            for i, sid in enumerate(source_ids)
        ),
        status="current",
    )


@pytest.fixture()
def env(tmp_path: Path, monkeypatch):
    pytest.importorskip("openjiuwen")
    # mock 模型走 loopback：httpx trust_env 会带上 macOS 系统代理（scutil），
    # 把 127.0.0.1 请求转发给代理进程拿 502，子 ReAct 第一步即失败。
    # 与 tests/unit/test_spin_loop_and_vwm_054.py 同口径显式绕过。
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    monkeypatch.setenv("no_proxy", "127.0.0.1,localhost")
    settings = PlatformSettings(var_dir=tmp_path / "var", repo_root=tmp_path, embedded_worker=False)
    settings.agent_runtime = "openjiuwen"
    settings.agent_timeout_s = 90
    db = Database(settings.db_path)
    owner = repo.bootstrap_admin(db, username="owner_055", password="pw-non-prod", tenant_name="T055")["user"]
    alien = repo.bootstrap_admin(db, username="alien_055", password="pw-non-prod", tenant_name="T055Alien")["user"]
    va = _make_video(settings.var_dir / "uploads" / "cam_a.mp4", (220, 40, 40))
    vb = _make_video(settings.var_dir / "uploads" / "cam_b.mp4", (40, 220, 40))
    vc = _make_video(settings.var_dir / "uploads" / "alien.mp4", (40, 40, 220))
    probe = {"duration_s": 2.0, "fps": 8, "width": 160, "height": 90, "n_frames": 16}
    cam_a = repo.create_video(db, tenant_id=owner["tenant_id"], user_id=owner["id"], name="cam_a.mp4",
                              rel_path="uploads/cam_a.mp4", size_bytes=va.stat().st_size, probe=probe, sha256="a" * 64)
    cam_b = repo.create_video(db, tenant_id=owner["tenant_id"], user_id=owner["id"], name="cam_b.mp4",
                              rel_path="uploads/cam_b.mp4", size_bytes=vb.stat().st_size, probe=probe, sha256="b" * 64)
    cam_alien = repo.create_video(db, tenant_id=alien["tenant_id"], user_id=alien["id"], name="alien.mp4",
                                  rel_path="uploads/alien.mp4", size_bytes=vc.stat().st_size, probe=probe, sha256="c" * 64)
    mock = _MockModel()
    resolved = modelconfig.Resolved(
        source="user", profile_id="p055", base_url=mock.base_url, api_key="test-key",
        fast_model="mock", strong_model="mock", models=["mock"], vision=True, vision_ok=True)
    monkeypatch.setattr(modelconfig, "resolve", lambda *a, **kw: resolved)
    monkeypatch.setattr(scene_guard, "cached", lambda *a, **k: {"domain": "road_traffic"})
    yield SimpleNamespace(
        settings=settings, db=db, owner=owner, alien=alien,
        cam_a=cam_a, cam_b=cam_b, cam_alien=cam_alien, mock=mock, resolved=resolved,
    )
    mock.stop()


def _parent_tools(env, *, ledger_limits: dict | None = None, with_provider: bool = True):
    from panoptes.agent.session.store import InvestigationSessionStore

    inv_id = "inv_055_parent"
    scope = agent_runtime._Scope(
        db=env.db, settings=env.settings, tenant_id=env.owner["tenant_id"], user_id=env.owner["id"],
        lang="zh", context={"video_ids": [env.cam_a["id"], env.cam_b["id"]],
                            "video_id": env.cam_a["id"], "video_duration_s": 2.0, "effort": "medium"},
        conversation_id="conv_055_contract",
    )
    limits = ledger_limits or {"model_calls": 10, "wall_s": 120, "input_tokens": 10000,
                               "output_tokens": 2000, "cpu_s": 120, "decoded_frames": 400,
                               "storage_bytes": 1000000}
    ledger = BudgetLedger(inv_id, budget_ledger_id="bl_055", limits=limits)
    ws = _working_set(inv_id, env.owner["tenant_id"], env.owner["id"], [env.cam_a["id"], env.cam_b["id"]])
    ws = ws.model_copy(update={"budget_ledger": ledger.snapshot()})
    # 真实父会话行（子会话 create 的父级同属主校验/root 继承依赖它）。
    store = InvestigationSessionStore(env.db, tenant_id=env.owner["tenant_id"], user_id=env.owner["id"])
    if store.find_session(inv_id) is None:
        store.create_session(
            investigation_id=inv_id, trace_id=f"trc_{inv_id}", run_id=f"run_{inv_id}",
            video_id=env.cam_a["id"], conversation_id="conv_055_contract",
            question_zh="B 路是否出现行人？", question_en="Does cam_b show a pedestrian?")
    wrapper = ToolInvocationWrapper(
        env.db, tenant_id=env.owner["tenant_id"], user_id=env.owner["id"],
        trace_id=f"trc_{inv_id}", run_id=f"run_{inv_id}", turn_id="turn_055",
        investigation_id=inv_id, tools=(), ledger=ledger, config_hash="cfg_055")
    provider = None
    if with_provider:
        provider = agent_runtime._make_child_investigation_provider(
            agent_runtime.PanoptesAgentRuntime(env.settings), env.db, env.settings, None,
            tenant_id=env.owner["tenant_id"], user_id=env.owner["id"], profile_id="p055",
            lang="zh", conversation_id="conv_055_contract",
            parent_context={"effort": "medium", "video_ids": [env.cam_a["id"], env.cam_b["id"]]},
        )
    adapter = SessionRuntimeAdapter(
        HarnessRuntime(env.settings), invocations=wrapper, working_set=ws,
        child_investigation_provider=provider,
    )
    scope.session_context = adapter.session_context
    tools = agent_runtime._make_tools(scope, "run_055_contract", resolved=env.resolved,
                                      model="mock", session_state=True)
    return SimpleNamespace(scope=scope, ws=ws, adapter=adapter, tools=tools, inv_id=inv_id, ledger=ledger)


def _invoke(tool, args: dict) -> dict:
    return json.loads(asyncio.run(tool.invoke(args)))


def test_real_child_execution_is_not_a_stub(env) -> None:
    """真实子执行：子会话父子链接 + 真实工具轨迹 + 非 None 证据图合并。"""
    p = _parent_tools(env)
    res = _invoke(p.tools["investigate_source"], {
        "source_id": env.cam_b["id"],
        "question_zh": f"{CHILD_MARK}0–2秒有没有行人",
        "question_en": "Check cam_b 0-2s for a pedestrian",
        "start_s": 0.0, "end_s": 2.0,
    })
    assert res["ok"] is True, res
    print("DBG_FAILURE", json.dumps(res.get("failure_reason"), ensure_ascii=False), res.get("child_trace_ref"))
    assert res["child_status"] in {"completed", "partial"}, res
    assert res["child_investigation_id"].startswith("inv_")
    assert res["child_investigation_id"] != p.inv_id
    # 去桩断言：真实证据图合并（子观察非空），不再是 evidence_graph=None 空转。
    assert res["merge_summary"]["merged_observation_ids"], res["merge_summary"]
    assert res["frames_observed"] > 0
    assert res["next_source_request"]["source_id"] == env.cam_b["id"]
    assert res["next_source_request"]["window"]["timebase_id"] == f"tb_{env.cam_b['id']}"
    # 041 父子链接：子会话行 parent_investigation_id/root 继承。
    child_row = env.db.one(
        "SELECT parent_investigation_id, root_investigation_id FROM investigations WHERE investigation_id = ?",
        (res["child_investigation_id"],))
    assert child_row is not None
    assert child_row["parent_investigation_id"] == p.inv_id
    assert child_row["root_investigation_id"] == p.inv_id
    # 子轨迹含真实 inspect_video_window 执行（非 4 帧桩）。
    from panoptes.agent import run_events
    child_trace = run_events.trace_projection(
        env.db, env.owner["tenant_id"], env.owner["id"], res["child_trace_ref"]["trace_id"])
    child_tools_executed = [
        str((view.get("planned") or {}).get("payload", {}).get("capability", {}).get("capability_id") or "")
        for view in (child_trace.get("invocations") or {}).values()
        if view.get("execution_status") in {"succeeded", "failed"}
    ]
    assert "inspect_video_window" in child_tools_executed, child_tools_executed
    # 子成本经 cost_entries 上报（独立账本条目，非共享 scope.cost_entries）。
    assert res["cost_entries"], "child cost entries must be reported"
    assert p.scope.cost_entries == [] or all(
        e.get("entry_id") not in {c.get("entry_id") for c in res["cost_entries"]}
        for e in p.scope.cost_entries
    )
    # 合并图暂存在适配器（轮末并轨），子命题出生非确认。
    assert p.adapter._pending_child_graphs
    merged = p.adapter._pending_child_graphs[0]
    assert merged.observations
    for claim in merged.claims:
        assert claim.status != "confirmed"
        assert claim.body_eligible is False


def test_lease_budget_at_most_half_parent_remaining(env) -> None:
    p = _parent_tools(env)
    res = _invoke(p.tools["investigate_source"], {
        "source_id": env.cam_b["id"],
        "question_zh": f"{CHILD_MARK}预算",
        "question_en": "budget check",
        "start_s": 0.0, "end_s": 2.0,
    })
    assert res["ok"] is True
    allocated = res["subagent_lease"]["allocated_budget"]
    # 父剩余：model_calls=10 / wall_s=120 / input=10000 / output=2000（全新账本）。
    assert allocated["max_model_calls"] == 5
    assert allocated["max_wall_s"] == 60.0
    assert allocated["max_input_tokens"] == 5000
    assert allocated["max_output_tokens"] == 1000
    assert allocated["max_model_calls"] <= 10 * 0.5
    assert allocated["max_wall_s"] <= 120 * 0.5
    assert res["subagent_lease"]["budget_fraction"] == 0.5


def test_lease_token_unknown_stays_null() -> None:
    rail = SubagentRail(parent_investigation_id="inv_x", parent_run_id="run_x",
                        tenant_id="t", user_id="u", authorized_source_ids=["v1"])
    lease = rail.create_lease(
        requested_source_ids=["v1"],
        parent_remaining_budget={"max_model_calls": 8, "max_wall_s": 40.0,
                                 "max_input_tokens": None, "max_output_tokens": None},
        objective_zh="子调查", objective_en="child")
    assert lease["allocated_budget"]["max_input_tokens"] is None
    assert lease["allocated_budget"]["max_output_tokens"] is None
    assert lease["allocated_budget"]["max_model_calls"] == 4
    assert lease["allocated_budget"]["max_wall_s"] == 20.0


def test_unauthorized_and_missing_sources_share_same_404(env) -> None:
    p = _parent_tools(env)
    alien = _invoke(p.tools["investigate_source"], {
        "source_id": env.cam_alien["id"], "question_zh": "越权", "question_en": "alien"})
    missing = _invoke(p.tools["investigate_source"], {
        "source_id": "v_does_not_exist", "question_zh": "不存在", "question_en": "missing"})
    assert alien["ok"] is False and missing["ok"] is False
    assert alien["code"] == missing["code"] == "scope_denied"
    assert alien["status"] == missing["status"] == 404
    assert set(alien.keys()) == set(missing.keys())
    # 越权不执行：没有子会话被创建。
    rows = env.db.query("SELECT investigation_id FROM investigations WHERE parent_investigation_id = ?", (p.inv_id,))
    assert rows == []


def test_budget_exhausted_rejected_before_execution(env) -> None:
    # 父剩余为 0：租约创建即 429，不执行子调查。
    limits = {"model_calls": 0, "wall_s": 0, "input_tokens": 0, "output_tokens": 0,
              "cpu_s": 0, "decoded_frames": 0, "storage_bytes": 0}
    p = _parent_tools(env, ledger_limits=limits)
    res = _invoke(p.tools["investigate_source"], {
        "source_id": env.cam_b["id"], "question_zh": f"{CHILD_MARK}预算耗尽", "question_en": "exhausted"})
    assert res["ok"] is False
    assert res["code"] == "subagent_budget_exhausted"
    assert res["status"] == 429
    rail = SubagentRail(parent_investigation_id="inv_x", parent_run_id="run_x",
                        tenant_id="t", user_id="u", authorized_source_ids=["v1"])
    with pytest.raises(SubagentScopeError) as exc:
        rail.create_lease(requested_source_ids=["v1"],
                          parent_remaining_budget={"max_model_calls": 0, "max_wall_s": 0.0},
                          objective_zh="子", objective_en="child")
    assert exc.value.status == 429


def test_child_claims_born_suspected_and_body_ineligible(env) -> None:
    p = _parent_tools(env)
    res = _invoke(p.tools["investigate_source"], {
        "source_id": env.cam_b["id"],
        "question_zh": f"{CHILD_MARK}结论态",
        "question_en": "status check",
        "start_s": 0.0, "end_s": 2.0,
    })
    assert res["ok"] is True
    assert res["claims_status"] == "suspected"
    assert res["body_eligible"] is False
    assert res["merge_summary"]["claims_status"] == "suspected"
    assert res["merge_summary"]["body_eligible"] is False
    merged = p.adapter._pending_child_graphs[0]
    assert merged.claims, "child must produce at least one claim from real observation"
    for claim in merged.claims:
        assert claim.status in {"suspected", "unreviewed"}
        assert claim.body_eligible is False


def test_handle_source_mismatch_rejects_cross_source_borrowing(env) -> None:
    # A 路的 tracklet 句柄拿去 B 路解析 → handle_source_mismatch（046 边界）。
    ws = {
        "entity_graph": {
            "entities": [],
            "tracklets": [{
                "tracklet_id": "trk_a_1", "video_id": env.cam_a["id"], "status": "active",
                "points": [{"t": 1.0, "bbox": [0.1, 0.1, 0.3, 0.5],
                            "coordinate_space": "normalized_xyxy"}],
            }],
        },
    }
    ok = resolve_target_handle(ws, "trk_a_1", expected_source_id=env.cam_a["id"])
    assert ok["source_id"] == env.cam_a["id"]
    with pytest.raises(HandleResolutionError) as exc:
        resolve_target_handle(ws, "trk_a_1", expected_source_id=env.cam_b["id"])
    assert exc.value.code == "handle_source_mismatch"


def test_child_failure_yields_failed_ranges_not_fabricated_graph(env) -> None:
    env.mock.fail_child_vision = True
    p = _parent_tools(env)
    res = _invoke(p.tools["investigate_source"], {
        "source_id": env.cam_b["id"],
        "question_zh": f"{CHILD_MARK}失败路径",
        "question_en": "failure path",
        "start_s": 0.0, "end_s": 2.0,
    })
    # 派发本身成功受理，但子失败必须诚实声明：failed_ranges 非空、无伪造证据图。
    assert res["ok"] is True
    assert res["child_status"] in {"failed", "partial"}
    assert res["merge_summary"]["failed_ranges"], res["merge_summary"]
    assert res["merge_summary"]["failed_ranges"][0]["source_id"] == env.cam_b["id"]
    assert not res["merge_summary"]["merged_claim_ids"]
    assert res.get("failure_reason", {}).get("zh")
    assert res.get("failure_reason", {}).get("en")


def test_executor_unavailable_degrades_honestly_without_stub(env) -> None:
    # 无 provider（旧式装配）：诚实声明执行器不可用，绝不退回 4 帧空图桩。
    p = _parent_tools(env, with_provider=False)
    res = _invoke(p.tools["investigate_source"], {
        "source_id": env.cam_b["id"], "question_zh": f"{CHILD_MARK}无执行器", "question_en": "no executor"})
    assert res["ok"] is True
    assert res["child_status"] == "failed"
    assert res["merge_summary"]["failed_ranges"][0]["reason"] == "child_executor_unavailable"
    assert res["frames_observed"] == 0
    assert not res["merge_summary"]["merged_observation_ids"]
    rows = env.db.query("SELECT investigation_id FROM investigations WHERE parent_investigation_id = ?", (p.inv_id,))
    assert rows == []
