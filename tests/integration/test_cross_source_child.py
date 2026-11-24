"""055 T024（US2）：跨源子勘查端到端集成（本地 HTTP mock 模型 + 2 路真实视频）。

与契约测试（tests/contract/test_investigate_source_real.py）互补：这里走**生产
组合根** build_session_turn_runner + InvestigationSession 的完整父回合——父 ReAct
自己决定调用 investigate_source（先越权 404、再真实跨源子勘查），子勘查复用同一
会话内核真实解码帧/执行工具，轮末子图并轨进父证据图。断言：

- 041 父子链接（parent/root 继承）且只创建被授权源的子会话；
- 子轨迹含真实 inspect_video_window 执行（非桩）；
- 父最终证据图含 B 路观察，子命题出生非 confirmed / body_eligible=False；
- 子账本独立（独立 investigation_id + 独立 cost entries）。

模型是 mock，机制/隔离/契约证明，不是真实摄像头质量证据（宪法 VI）。
"""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from panoptes.agent import agent_runtime, core as core_mod, run_events, scene_guard
from panoptes.agent.session.service import InvestigationSession
from panoptes.agent.session.store import InvestigationSessionStore
from panoptes.platform import modelconfig, repo
from panoptes.platform.config import PlatformSettings
from panoptes.platform.db import Database

pytestmark = pytest.mark.integration

CHILD_MARK = "核查B路"
PARENT_ID = "inv_055_t024_parent"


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
    """父 ReAct：越权 404 → 跨源子勘查 → 收尾；子 ReAct：scan → 观察 → stop。"""

    def __init__(self, *, alien_id: str, cam_b_id: str) -> None:
        srv = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):  # noqa: A003 - silence test server
                pass

            def do_POST(self):  # noqa: N802 - BaseHTTPRequestHandler API
                n = int(self.headers.get("content-length") or 0)
                body = json.loads(self.rfile.read(n) or b"{}")
                messages = body.get("messages") or []
                user_text = ""
                for msg in messages:
                    if msg.get("role") == "user":
                        content = msg.get("content")
                        user_text = content if isinstance(content, str) else json.dumps(content, ensure_ascii=False)
                tool_msgs = [m for m in messages if m.get("role") == "tool"]
                is_child = CHILD_MARK in str(user_text)
                if _has_image(messages):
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
                elif not tool_msgs:
                    # 父第一轮：先拿越权源试一次（必须同形 404，不创建子会话）。
                    msg = {"role": "assistant", "content": "", "tool_calls": [{
                        "id": "call_parent_alien", "type": "function",
                        "function": {"name": "investigate_source",
                                     "arguments": json.dumps({
                                         "source_id": srv.alien_id,
                                         "question_zh": "越权检查", "question_en": "alien"})},
                    }]}
                    finish = "tool_calls"
                elif len(tool_msgs) == 1:
                    msg = {"role": "assistant", "content": "", "tool_calls": [{
                        "id": "call_parent_child", "type": "function",
                        "function": {"name": "investigate_source",
                                     "arguments": json.dumps({
                                         "source_id": srv.cam_b_id,
                                         "question_zh": f"{CHILD_MARK}0–2秒有没有行人",
                                         "question_en": "Check cam_b 0-2s for a pedestrian",
                                         "start_s": 0.0, "end_s": 2.0})},
                    }]}
                    finish = "tool_calls"
                else:
                    msg = {"role": "assistant",
                           "content": "已完成跨源核查：B路观察已以疑似态合入父案卷，越权源被拒绝。"}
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

        self.alien_id = alien_id
        self.cam_b_id = cam_b_id
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.server.server_address[1]}/v1"

    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture()
def env(tmp_path: Path, monkeypatch):
    pytest.importorskip("openjiuwen")
    # mock 模型走 loopback：httpx trust_env 会带上 macOS 系统代理，把 127.0.0.1
    # 请求转发给代理进程拿 502。与 054/055 契约测试同口径显式绕过。
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    monkeypatch.setenv("no_proxy", "127.0.0.1,localhost")
    settings = PlatformSettings(var_dir=tmp_path / "var", repo_root=tmp_path, embedded_worker=False)
    settings.agent_runtime = "openjiuwen"
    settings.agent_timeout_s = 90
    db = Database(settings.db_path)
    owner = repo.bootstrap_admin(db, username="owner_t024", password="pw-non-prod", tenant_name="T024")["user"]
    alien = repo.bootstrap_admin(db, username="alien_t024", password="pw-non-prod", tenant_name="T024Alien")["user"]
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
    mock = _MockModel(alien_id=cam_alien["id"], cam_b_id=cam_b["id"])
    resolved = modelconfig.Resolved(
        source="user", profile_id="p_t024", base_url=mock.base_url, api_key="test-key",
        fast_model="mock", strong_model="mock", models=["mock"], vision=True, vision_ok=True)
    monkeypatch.setattr(modelconfig, "resolve", lambda *a, **kw: resolved)
    monkeypatch.setattr(scene_guard, "cached", lambda *a, **k: {"domain": "road_traffic"})
    yield SimpleNamespace(
        settings=settings, db=db, owner=owner, cam_a=cam_a, cam_b=cam_b,
        cam_alien=cam_alien, mock=mock, resolved=resolved,
    )
    mock.stop()


def test_cross_source_child_end_to_end(env) -> None:
    """父回合经生产组合根真实派生子勘查：404 → 子执行 → 轮末并轨。"""
    tenant, user = env.owner["tenant_id"], env.owner["id"]
    context = {
        "video_ids": [env.cam_a["id"], env.cam_b["id"]],
        "video_id": env.cam_a["id"],
        "video_duration_s": 2.0,
        "effort": "medium",
    }
    parent_text = "请比较两路视频，B路是否出现行人？"
    runner, tools = agent_runtime.build_session_turn_runner(
        agent_runtime.PanoptesAgentRuntime(env.settings), env.db, env.settings, None,
        tenant_id=tenant, user_id=user, profile_id="p_t024", lang="zh",
        text=parent_text, history=None, context=context,
        conversation_id="conv_t024", timeout_s=90,
    )
    captured: dict = {}

    def _capture(turn_context):
        raw = runner(turn_context)
        captured["raw"] = raw
        return raw

    contract = core_mod._session_contract(
        investigation_id=PARENT_ID, tenant_id=tenant, user_id=user,
        text=parent_text, lang="zh", profile_id="p_t024",
        context=context, videos=[env.cam_a, env.cam_b],
        independent_review_available=False, settings=env.settings,
    )
    service = InvestigationSession(
        env.db, tenant_id=tenant, user_id=user, tools=tools,
        turn_runner=_capture,
        evidence_graph_loader=lambda _ref: getattr(captured.get("raw"), "evidence_graph", None),
        config_hash="055.t024@1", max_reentries=0,
    )
    created = service.create(
        investigation_id=PARENT_ID, conversation_id="conv_t024",
        task_contract=contract, question_graph=core_mod._session_graph(contract),
        source_refs=core_mod._session_sources([env.cam_a, env.cam_b]),
        idempotency_key="t024.create", prompt_version="055.t024@1",
    )
    contract = core_mod._session_contract(
        investigation_id=PARENT_ID, tenant_id=tenant, user_id=user,
        text=parent_text, lang="zh", profile_id="p_t024",
        context=context, videos=[env.cam_a, env.cam_b], current=created,
        independent_review_available=False, settings=env.settings,
    )
    result = service.turn(
        PARENT_ID, task_contract=contract,
        question_graph=core_mod._session_graph(contract, current=created),
        expected_working_set_revision=created.working_set_revision,
        idempotency_key="t024.turn",
    )
    status = str((result.session or {}).get("status") or "")
    assert status in {"answered", "partial", "degraded"}, status

    # 041 父子链接：越权源没有子会话，只有 cam_b 一个子调查，root 继承父。
    rows = env.db.query(
        "SELECT investigation_id, parent_investigation_id, root_investigation_id "
        "FROM investigations WHERE parent_investigation_id = ?", (PARENT_ID,))
    assert len(rows) == 1, rows
    child_id = rows[0]["investigation_id"]
    assert child_id.startswith("inv_") and child_id != PARENT_ID
    assert rows[0]["root_investigation_id"] == PARENT_ID

    # 子轨迹含真实 inspect_video_window 执行（非 4 帧桩）。
    store = InvestigationSessionStore(env.db, tenant_id=tenant, user_id=user)
    child_ws = store.current_working_set(child_id)
    assert child_ws is not None
    child_trace = run_events.trace_projection(
        env.db, tenant, user, child_ws.trace_cursor.trace_id)
    child_tools_executed = [
        str((view.get("planned") or {}).get("payload", {}).get("capability", {}).get("capability_id") or "")
        for view in (child_trace.get("invocations") or {}).values()
        if view.get("execution_status") in {"succeeded", "failed"}
    ]
    assert "inspect_video_window" in child_tools_executed, child_tools_executed
    # 子账本独立：自己的 investigation_id 上有真实成本条目。
    child_entries = list((child_ws.budget_ledger or {}).get("entries") or ())
    assert child_entries, "child must keep its own cost entries"

    # 父回合真实调过两次 investigate_source（越权 404 + 真实子勘查）。
    parent_ws = store.current_working_set(PARENT_ID)
    parent_trace = run_events.trace_projection(
        env.db, tenant, user, parent_ws.trace_cursor.trace_id)
    parent_dispatches = [
        view for view in (parent_trace.get("invocations") or {}).values()
        if str((view.get("planned") or {}).get("payload", {}).get("capability", {}).get("capability_id") or "")
        == "investigate_source"
        and view.get("execution_status") in {"succeeded", "failed"}
    ]
    assert len(parent_dispatches) >= 2, len(parent_dispatches)

    # 轮末并轨：父最终证据图含 B 路观察；子命题出生非确认、不进正文。
    parent_graph = getattr(captured.get("raw"), "evidence_graph", None)
    assert parent_graph is not None
    cam_b_obs = [obs for obs in parent_graph.observations if obs.source_id == env.cam_b["id"]]
    assert cam_b_obs, [obs.source_id for obs in parent_graph.observations]
    cam_b_obs_ids = {obs.observation_id for obs in cam_b_obs}
    child_claims = [
        clm for clm in parent_graph.claims
        if cam_b_obs_ids.intersection(clm.evidence_ids)
    ]
    assert child_claims, "child observations must ground at least one parent-graph claim"
    for clm in child_claims:
        assert clm.status != "confirmed"
        assert clm.body_eligible is False
