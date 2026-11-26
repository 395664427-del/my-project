"""046 T045–T047 TDD tests: runtime error honesty, /api/agent/chat dossier & 041 trace, frontend workbench wiring."""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from panoptes.agent import agent_runtime, core
from panoptes.agent.session.service import SessionTurnResult
from panoptes.platform.app import create_app
from support import H, REPO, login_admin, make_video, platform_settings, upload_seed_video

pytestmark = pytest.mark.contract


def test_core_preserves_session_runtime_error_reason_and_hints(tmp_path) -> None:
    """_default_runner must propagate real setup failure (e.g. model_url_blocked) rather than masking as capability_gap."""
    cfg = platform_settings(tmp_path, var_dir=tmp_path / "var")
    app = create_app(cfg)
    with TestClient(app, raise_server_exceptions=False) as client:
        auth = login_admin(client)
        video = upload_seed_video(client, make_video(tmp_path / "clip.mp4", 2.0), "clip.mp4")
        db, box = app.state.db, app.state.box
        tenant_id, user_id = auth["user"]["tenant_id"], auth["user"]["id"]

        out_blocked = core.handle_turn(
            db, cfg, box,
            tenant_id=tenant_id, user_id=user_id, conversation_id="c_err_1",
            text="发生了什么？", lang="zh", video_ids=[video["id"]],
            context={"session_runtime_error": "model_url_blocked: gateway"},
            session_turn_runner=None,
        )
        limits_zh = "\n".join(out_blocked["answer"].get("limitations") or [])
        body_zh = out_blocked["answer"]["text"]["zh"]
        assert "model_url_blocked" in limits_zh
        assert "PANOPTES_MODEL_URL_ALLOWED_HOSTS" in body_zh
        assert "model_url_blocked" in out_blocked["degradations"][0]["reason"]

        out_en = core.handle_turn(
            db, cfg, box,
            tenant_id=tenant_id, user_id=user_id, conversation_id="c_err_en",
            text="What happened?", lang="en", video_ids=[video["id"]],
            context={"session_runtime_error": "no_model: empty"},
            session_turn_runner=None,
        )
        limits_en = "\n".join(out_en["answer"].get("limitations") or [])
        body_en = out_en["answer"]["text"]["en"]
        assert "no_model" in limits_en
        assert "no_model" in body_en

        out_default = core.handle_turn(
            db, cfg, box,
            tenant_id=tenant_id, user_id=user_id, conversation_id="c_err_default",
            text="发生了什么？", lang="zh", video_ids=[video["id"]],
            context={},
            session_turn_runner=None,
        )
        assert "capability_gap" in "\n".join(out_default["answer"].get("limitations") or [])
    app.state.runner.shutdown()


def test_chat_api_exposes_session_dossier_and_041_trace_on_run_endpoint(
    tmp_path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """/api/agent/chat persists investigation_id + dossier_summary and /api/agent/runs/{id}/trace reads session_trace_id."""
    from panoptes.platform.app import create_app

    cfg = platform_settings(tmp_path, var_dir=tmp_path / "var", agent_loop_enabled=True)
    app = create_app(cfg)
    with TestClient(app, raise_server_exceptions=False) as client:
        login_admin(client)
        video = upload_seed_video(client, make_video(tmp_path / "rally.mp4", 2.0), "rally.mp4")

        def fake_builder(*_args, **_kwargs):
            def _runner(turn_context):
                return SessionTurnResult(
                    working_set=turn_context.working_set,
                    updates={},
                    harness=SimpleNamespace(
                        ok=True,
                        text="已完成简短片段核查（测试夹具）。",
                        usage={"input_tokens": 10, "output_tokens": 5},
                        reason="",
                        error="",
                        tool_trace=[],
                        latency_ms=12,
                        engine_path="openjiuwen.ReActAgent",
                    ),
                    stop_kwargs={},
                )

            return _runner, ()

        monkeypatch.setattr(agent_runtime, "build_session_turn_runner", fake_builder)
        res = client.post("/api/agent/chat", headers=H, json={
            "text": "双方各自打了几个球？",
            "video_ids": [video["id"]],
            "mode": "auto",
        })
        assert res.status_code == 201, res.text
        data = res.json()
        inv_id = data.get("investigation_id") or data["result"].get("investigation_id")
        assert inv_id and str(inv_id).startswith("inv_")
        summary = data.get("dossier_summary") or data["messages"][1]["payload"].get("dossier_summary")
        assert isinstance(summary, dict)
        assert summary["investigation_id"] == inv_id
        assert summary["working_set_revision"] >= 1
        assert summary["trace_id"].startswith("trc_")
        assert {"open_questions", "active_hypotheses", "tracklets", "candidate_entities", "unique_entities"} <= set(summary)

        msg_payload = data["messages"][1]["payload"]
        assert msg_payload["investigation_id"] == inv_id
        assert msg_payload["dossier_summary"]["trace_id"] == summary["trace_id"]

        run_id = msg_payload["run_id"]
        trace_resp = client.get(f"/api/agent/runs/{run_id}/trace", headers=H)
        assert trace_resp.status_code == 200, trace_resp.text
        trace = trace_resp.json()["trace"]
        assert trace is not None
        assert trace["schema_version"] == "panoptes.trace@1"
        assert trace["authority"] == "041_append_only"
        assert trace["trace_id"] == summary["trace_id"]
        assert trace["events"], "expected 041 trace events from session_trace_id"

        sessions_resp = client.get("/api/investigation-sessions?limit=10", headers=H)
        assert sessions_resp.status_code == 200
        assert any(item["investigation_id"] == inv_id for item in sessions_resp.json()["items"])
    app.state.runner.shutdown()


def test_frontend_wires_session_workbench_and_preserves_routing_v2() -> None:
    """chat.js & investigations.js wire web/app/session.js and render real budget.limits + dossier state."""
    chat_js = (REPO / "web/app/views/chat.js").read_text(encoding="utf-8")
    inv_js = (REPO / "web/app/views/investigations.js").read_text(encoding="utf-8")
    chat_html = (REPO / "web/chat.html").read_text(encoding="utf-8")
    inv_html = (REPO / "web/investigations.html").read_text(encoding="utf-8")

    assert "createSessionWorkbench" in chat_js
    assert "data-open-session" in chat_js
    assert "dossier_summary" in chat_js
    assert "createSessionWorkbench" in inv_js
    assert "/api/investigation-sessions" in inv_js
    assert ("v=20261118d" in chat_html or "v=20261119" in chat_html)
    assert "v=20261118a" in inv_html

    node = shutil.which("node") or ("/usr/local/bin/node" if Path("/usr/local/bin/node").is_file() else None)
    assert node, "node binary required for ESM frontend check"
    session_url = (REPO / "web/app/session.js").as_uri()
    script = f"""
const m = await import({json.dumps(session_url)});
const budgetHtml = m.Budget({{
  budget: {{
    status: "closed",
    limits: {{
      model_calls: {{ used: 2, limit: 8, remaining: 6 }},
      wall_s: {{ used: 4.5, limit: 140, remaining: 135.5 }}
    }}
  }}
}}, "zh");
if (!budgetHtml.includes("model_calls") || !budgetHtml.includes("135.5")) {{
  throw new Error("Budget failed to read server limits map: " + budgetHtml);
}}
const sessionHtml = m.Session({{
  session: {{ status: "partial", working_set_revision: 3 }},
  working_set: {{
    revision: 3,
    question_graph: {{ questions: [{{ question_id: "q_turn_1", status: "investigating" }}] }},
    hypothesis_set: {{ hypotheses: [{{ hypothesis_id: "h1", status: "active" }}] }},
    entity_graph: {{ tracklets: [{{ id: "t1" }}], candidates: [{{ id: "c1" }}], entities: [] }}
  }}
}}, "en");
if (!sessionHtml.includes("tracklets") || !sessionHtml.includes("q_turn_1")) {{
  throw new Error("Session failed to summarize dossier working_set: " + sessionHtml);
}}
"""
    done = subprocess.run(
        [node, "--no-warnings", "--input-type=module", "-e", script],
        cwd=REPO, text=True, capture_output=True, check=False,
    )
    assert done.returncode == 0, done.stderr or done.stdout
