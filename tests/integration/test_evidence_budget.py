"""spec 025 FR-007：真实 HTTP + ReAct 循环里的第 4 次取证必须被拒绝。

模型是确定性的 mock（本地 OpenAI 兼容服务），但循环、工具注册、策略、预算、
运行记录都是真实的；视频也是真实的 mp4（工具会真的解码，只是视觉调用失败，
这不影响"第 4 次被预算拒绝"的断言）。
"""

from __future__ import annotations

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from panoptes.platform import modelconfig, repo  # noqa: E402
from panoptes.agent import run_events  # noqa: E402
from panoptes.platform.app import create_app  # noqa: E402
from panoptes.platform.config import PlatformSettings  # noqa: E402

pytestmark = pytest.mark.integration

H = {"X-Panoptes-Client": "web"}
ADMIN = ("jamespang", "Nimei1234")


def _video(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (320, 180))
    for i in range(40):
        frame = np.full((180, 320, 3), 30, dtype=np.uint8)
        frame[60:150, 20 + (i * 5) % 240: 60 + (i * 5) % 240] = 220
        writer.write(frame)
    writer.release()


@pytest.fixture()
def settings(tmp_path: Path) -> PlatformSettings:
    s = PlatformSettings(var_dir=tmp_path / "var", repo_root=REPO, task_concurrency=1)
    s.agent_runtime = "openjiuwen"
    s.embedded_worker = False
    s.agent_timeout_s = 90
    s.agent_max_iterations = 8
    # 032：上限改为可配置软预算；这里显式设 3，保持"第 4 次被拒"的原始意图。
    s.agent_max_evidence_calls = 3
    return s


def test_fourth_evidence_call_is_rejected_in_the_real_loop(settings, tmp_path, monkeypatch):
    pytest.importorskip("openjiuwen")
    bodies: list[dict] = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):  # noqa: A003 - silence test server
            pass

        def do_POST(self):  # noqa: N802 - BaseHTTPRequestHandler API
            n = int(self.headers.get("content-length") or 0)
            body = json.loads(self.rfile.read(n) or b"{}")
            bodies.append(body)
            tool_msgs = [m for m in body.get("messages") or [] if m.get("role") == "tool"]
            last = str(tool_msgs[-1].get("content") or "") if tool_msgs else ""
            if "budget_exceeded" in last:
                msg = {"role": "assistant", "content": "取证预算已用完，基于已看窗口回答。"}
                finish = "stop"
            else:
                msg = {"role": "assistant", "content": "", "tool_calls": [{
                    "id": f"call_{len(tool_msgs) + 1}", "type": "function",
                    "function": {"name": "inspect_video_window",
                                 "arguments": json.dumps({"tool": "scan",
                                                           "start_s": 0, "end_s": 2,
                                                           "question": "画面里有什么？"})},
                }]}
                finish = "tool_calls"
            out = {"id": "chatcmpl-test", "object": "chat.completion", "created": 0,
                   "model": "mock",
                   "choices": [{"index": 0, "message": msg, "finish_reason": finish}],
                   "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}}
            raw = json.dumps(out).encode()
            self.send_response(200)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        app = create_app(settings)
        with TestClient(app, raise_server_exceptions=False) as c:
            r = c.post("/api/auth/login", headers=H,
                       json={"username": ADMIN[0], "password": ADMIN[1]})
            assert r.status_code == 200, r.text
            db = app.state.db
            user = db.one("SELECT id, tenant_id FROM users WHERE username = ?", (ADMIN[0],))
            _video(settings.var_dir / "uploads" / "probe.mp4")
            video = repo.create_video(
                db, tenant_id=user["tenant_id"], user_id=user["id"],
                name="probe.mp4", rel_path="uploads/probe.mp4", size_bytes=1000,
                probe={"duration_s": 4.0, "fps": 10, "width": 320, "height": 180,
                       "n_frames": 40})

            resolved = modelconfig.Resolved(
                source="user", base_url=f"http://127.0.0.1:{srv.server_address[1]}/v1",
                api_key="test-key", fast_model="mock", strong_model="mock", models=["mock"])
            monkeypatch.setattr(modelconfig, "resolve", lambda *a, **kw: resolved)

            cid = c.post("/api/conversations", headers=H, json={}).json()["conversation"]["id"]
            r = c.post(f"/api/conversations/{cid}/messages", headers=H, json={
                "text": "视频里第 1 秒发生了什么？先看画面。",
                "context": {"video_ids": [video["id"]]},
            })
            assert r.status_code == 201, r.text
            reply = next(m for m in r.json()["messages"] if m["role"] == "assistant")
            chat = reply["payload"].get("chat") or {}
            assert chat.get("engine") == "openjiuwen.ReActAgent", reply
            trace = chat.get("tool_trace") or []
            calls = [t for t in trace if t.get("tool") == "inspect_video_window"]
            assert len(calls) >= 4, trace
            assert any("budget_exceeded" in str(t.get("summary") or "") for t in calls), calls

            row = db.one(
                "SELECT trace_id FROM agent_run_events WHERE tenant_id = ? AND user_id = ?"
                " AND trace_id IS NOT NULL ORDER BY seq DESC LIMIT 1",
                (user["tenant_id"], user["id"]),
            )
            assert row, "041 must contain the ReAct execution trace"
            projection = run_events.trace_projection(
                db, user["tenant_id"], user["id"], row["trace_id"],
            )
            tool_steps = []
            for event in projection["events"]:
                if event["event_type"] != "observed":
                    continue
                for observation in (event["payload"].get("observations") or []):
                    typed = observation.get("typed_payload") or {}
                    if typed.get("record_kind") == "step" and typed.get("name") == "inspect_video_window":
                        tool_steps.append(typed)
            assert len(tool_steps) >= 4, projection["invocations"]
            assert any("budget_exceeded" in json.dumps(item, ensure_ascii=False) for item in tool_steps)
    finally:
        srv.shutdown()
