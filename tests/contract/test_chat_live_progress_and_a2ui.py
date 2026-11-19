"""Contract & integration checks for live async chat progress, collapsible thinking & A2UI lists."""
from __future__ import annotations

import json
import shutil
import subprocess
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from panoptes.agent import agent_runtime
from panoptes.agent.session.service import SessionTurnResult
from panoptes.platform.app import create_app
from panoptes.platform.chat_progress import ChatProgressRecorder, sanitize_step_text
from support import H, REPO, login_admin, make_video, platform_settings, upload_seed_video

pytestmark = pytest.mark.contract


def test_sanitize_step_text_strips_internal_ids() -> None:
    raw = "Inspect [obs_abc12345] claim clm_xyz9876 for q_turn_1 (body_eligible=false) termination=done"
    cleaned = sanitize_step_text(raw)
    assert "obs_abc12345" not in cleaned
    assert "clm_xyz9876" not in cleaned
    assert "q_turn_1" not in cleaned
    assert "body_eligible" not in cleaned
    assert "termination=" not in cleaned
    assert "Inspect" in cleaned


def test_async_auto_video_chat_returns_202_and_streams_progress_steps(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    cfg = platform_settings(tmp_path, var_dir=tmp_path / "var", agent_loop_enabled=True)
    app = create_app(cfg)
    with TestClient(app, raise_server_exceptions=False) as client:
        login_admin(client)
        video = upload_seed_video(client, make_video(tmp_path / "clip.mp4", 3.0), "clip.mp4")

        def fake_builder(*_args, **kwargs):
            progress_cb = kwargs.get("progress_cb")

            def _runner(turn_context):
                if progress_cb is not None:
                    progress_cb({
                        "event": "tool_started",
                        "capability_id": "inspect_video_window",
                        "arguments": {"tool": "dense_frames", "start_s": 0.0, "end_s": 3.0, "question": "count passes"},
                        "invocation_id": "inv_demo1",
                    })
                    progress_cb({
                        "event": "tool_completed",
                        "capability_id": "inspect_video_window",
                        "arguments": {"tool": "dense_frames", "start_s": 0.0, "end_s": 3.0},
                        "invocation_id": "inv_demo1",
                        "execution_status": "succeeded",
                        "summary": "Observed [obs_99999] two passes and one shot cleanly",
                    })
                return SessionTurnResult(
                    working_set=turn_context.working_set,
                    updates={},
                    harness=SimpleNamespace(
                        ok=True,
                        text="- **0.0–3.0s**：完成全片精看，确认 2 次传球。\n- **结论**：无漏检。",
                        usage={"input_tokens": 12, "output_tokens": 8},
                        reason="",
                        error="",
                        tool_trace=[{
                            "tool": "inspect_video_window",
                            "latency_ms": 42,
                            "ok": True,
                            "summary": "Observed [obs_99999] two passes",
                        }],
                        latency_ms=42,
                        engine_path="openjiuwen.ReActAgent",
                    ),
                    stop_kwargs={},
                )

            return _runner, ()

        monkeypatch.setattr(agent_runtime, "build_session_turn_runner", fake_builder)
        res = client.post(
            "/api/agent/chat",
            headers={**H, "Prefer": "respond-async"},
            json={
                "text": "统计传球和投篮次数",
                "video_ids": [video["id"]],
                "mode": "auto",
            },
        )
        assert res.status_code == 202, res.text
        accepted = res.json()
        assert accepted["execution_status"] == "running"
        conv_id = accepted["conversation"]["id"]
        assert accepted["messages"][1]["payload"]["progress_steps"]

        deadline = time.monotonic() + 8.0
        final_conv = {}
        while time.monotonic() < deadline:
            conv_resp = client.get(f"/api/conversations/{conv_id}", headers=H)
            assert conv_resp.status_code == 200
            final_conv = conv_resp.json()
            if not final_conv["running"]:
                break
            time.sleep(0.05)

        assert final_conv["running"] is False
        assistant = [m for m in final_conv["messages"] if m["role"] == "assistant"][-1]
        pl = assistant["payload"]
        assert pl["execution_status"] in ("completed", "degraded")
        steps = pl.get("thinking_steps") or []
        assert any("0.0–3.0s" in (s.get("label_zh") or "") for s in steps)
        assert all("obs_99999" not in json.dumps(s, ensure_ascii=False) for s in steps)

        # Simulate stale cached client omitting Prefer header, using body.respond_async=True
        # on initial video AND on a follow-up turn inheriting conversation video_id.
        res_body_async = client.post(
            "/api/agent/chat",
            headers=H,
            json={
                "text": "再描述一下关键动作",
                "conversation_id": conv_id,
                "video_ids": [],
                "mode": "auto",
                "respond_async": True,
            },
        )
        assert res_body_async.status_code == 202, res_body_async.text
        deadline2 = time.monotonic() + 8.0
        while time.monotonic() < deadline2:
            c2 = client.get(f"/api/conversations/{conv_id}", headers=H).json()
            if not c2["running"]:
                break
            time.sleep(0.05)
        assert client.get(f"/api/conversations/{conv_id}", headers=H).json()["running"] is False
    app.state.runner.shutdown()


def test_async_auto_video_chat_run_stays_readable_for_the_workbench(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """受理即落运行记录：工作台按 run_id 取数，运行期间与结束后都不得 404。

    2026-11-19 回归：异步视频聊天受理时只回了一个 run_id，却不落运行记录，
    `/api/agent/runs/{id}` 与 plan/trace/artifacts/events 在整轮运行期间全部 404
    （跨用户/不存在同形 404），推理工作台因此显示"加载失败"，用户看到"跑着跑着停了"。
    """
    from panoptes.agent import run_record
    from panoptes.platform import agent_api

    cfg = platform_settings(tmp_path, var_dir=tmp_path / "var", agent_loop_enabled=True)
    app = create_app(cfg)
    with TestClient(app, raise_server_exceptions=False) as client:
        login_admin(client)
        video = upload_seed_video(client, make_video(tmp_path / "clip.mp4", 3.0), "clip.mp4")

        observed: dict = {}

        def fake_turn(*_args, **kwargs):
            principal = kwargs["p"]
            run_id = str(kwargs.get("run_id") or "")
            observed["run_id"] = run_id
            # 轮次刚开始时运行记录就必须已经可读，否则整轮 404。
            observed["record"] = run_record.get(
                app.state.db, principal.tenant_id, principal.user_id, run_id)
            raise RuntimeError("stubbed turn failure")

        monkeypatch.setattr(agent_api, "_run_chat_turn_sync", fake_turn)
        res = client.post(
            "/api/agent/chat",
            headers={**H, "Prefer": "respond-async"},
            json={"text": "统计传球和投篮次数", "video_ids": [video["id"]], "mode": "auto"},
        )
        assert res.status_code == 202, res.text
        run_id = res.json()["run_id"]
        assert observed["run_id"] == run_id
        assert observed["record"] is not None
        assert (observed["record"].get("plan") or {}).get("status") == "running"

        # 工作台的五个取数入口：任何一个 404 都会让工作台显示"加载失败"。
        for suffix in ("", "/plan", "/trace?include_rounds=true",
                       "/artifacts", "/events?after_seq=0"):
            r = client.get(f"/api/agent/runs/{run_id}{suffix}", headers=H)
            assert r.status_code == 200, (suffix, r.status_code, r.text)

        # 后台失败必须落终态：工作台不能永远停在 running。
        detail = client.get(f"/api/agent/runs/{run_id}", headers=H).json()["reasoning_run"]
        assert detail["execution_status"] == "failed"
    app.state.runner.shutdown()


def test_frontend_a2ui_lists_and_thinking_ui_smoke() -> None:
    node = shutil.which("node") or ("/usr/local/bin/node" if Path("/usr/local/bin/node").is_file() else None)
    assert node, "node binary required"

    cards_url = (REPO / "web/app/cards.js").as_uri()
    a2ui_url = (REPO / "web/app/a2ui.js").as_uri()
    script = f"""
globalThis.localStorage = {{ getItem: () => "zh", setItem: () => {{}} }};
globalThis.document = {{ documentElement: {{ lang: "zh-CN" }} }};
const cards = await import({json.dumps(cards_url)});
const a2ui = await import({json.dumps(a2ui_url)});

const mdHtml = cards.formatAnswerMarkdown(
  "- **0.0–16.5s**：传球 1 次，投篮 2 次\\n  - 详情 [obs_12345] 确认未穿网\\n- **16.5–33.0s**：传球 2 次，命中 1 球"
);
if (!mdHtml.includes("ans-a2ui-list") || !mdHtml.includes("0.0–16.5s")) {{
  throw new Error("Expected elevated A2UI list in markdown output: " + mdHtml);
}}
if (mdHtml.includes("obs_12345")) {{
  throw new Error("Internal ID leaked into formatted markdown: " + mdHtml);
}}

const specHtml = a2ui.renderUISpec({{
  ui_spec_version: "1.0",
  components: [
    {{
      component_id: "comp_metrics",
      type: "metrics",
      data_refs: [],
      actions: [],
      props: {{ title_zh: "核心统计", items: [{{ label_zh: "传球", value: 4, unit_zh: "次" }}] }}
    }},
    {{
      component_id: "comp_list",
      type: "list",
      data_refs: [],
      actions: [],
      props: {{ title_zh: "分段明细", ordered: true, items: [{{ t_start: 0, t_end: 16.5, label_zh: "首段", detail_zh: "传球 1 次" }}] }}
    }}
  ]
}});
if (!specHtml.includes("a2ui-metrics-card") || !specHtml.includes("a2ui-list-card") || !specHtml.includes("0.0–16.5s")) {{
  throw new Error("Expected list & metrics A2UI cards: " + specHtml);
}}
"""
    done = subprocess.run(
        [node, "--no-warnings", "--input-type=module", "-e", script],
        cwd=REPO, text=True, capture_output=True, check=False,
    )
    assert done.returncode == 0, done.stderr or done.stdout


def test_frontend_important_findings_red_emphasis() -> None:
    node = shutil.which("node") or ("/usr/local/bin/node" if Path("/usr/local/bin/node").is_file() else None)
    assert node, "node binary required"

    cards_url = (REPO / "web/app/cards.js").as_uri()
    script = f"""
globalThis.localStorage = {{ getItem: () => "zh", setItem: () => {{}} }};
globalThis.document = {{ documentElement: {{ lang: "zh-CN" }} }};
const cards = await import({json.dumps(cards_url)});

const crashHtml = cards.formatAnswerMarkdown([
  "- **发生碰撞**：约 **t=11.50s**（回放 **t≈24.1–24.3s**），发生**侧向斜角碰撞**",
  "- **排查结果**：**没有发生交通事故**，**本车未参与碰撞**，==关键证据<script>x</script>==",
  "",
  "| 时段 | 状态 |",
  "|---|---|",
  "| **11.50s** | 碰撞 |",
].join("\\n"));

if (!crashHtml.includes('ans-a2ui-lead ans-important">发生碰撞')) {{
  throw new Error("Expected lead to be highlighted red: " + crashHtml);
}}
if (!crashHtml.includes('<strong class="ans-important">t=11.50s</strong>') || !crashHtml.includes('<strong class="ans-important">t≈24.1–24.3s</strong>')) {{
  throw new Error("Expected timestamp in collision context to be highlighted red: " + crashHtml);
}}
if (!crashHtml.includes('<strong class="ans-important">侧向斜角碰撞</strong>')) {{
  throw new Error("Expected collision finding to be highlighted red: " + crashHtml);
}}
if (!crashHtml.includes("<strong>没有发生交通事故</strong>") || !crashHtml.includes("<strong>本车未参与碰撞</strong>")) {{
  throw new Error("Negated statements must stay plain bold without red alarm: " + crashHtml);
}}
if (!crashHtml.includes('<mark class="ans-em-red">关键证据&lt;script&gt;x&lt;/script&gt;</mark>')) {{
  throw new Error("Explicit ==highlight== must escape HTML safely: " + crashHtml);
}}
if (!crashHtml.includes('<span class="ans-important-tag">碰撞</span>')) {{
  throw new Error("Table status cell '碰撞' must render important pill: " + crashHtml);
}}
if (!crashHtml.includes('<tr><td><strong class="ans-important">11.50s</strong></td>')) {{
  throw new Error("Timestamp in critical table row must be highlighted red: " + crashHtml);
}}
"""
    done = subprocess.run(
        [node, "--no-warnings", "--input-type=module", "-e", script],
        cwd=REPO, text=True, capture_output=True, check=False,
    )
    assert done.returncode == 0, done.stderr or done.stdout
