"""011 契约：/api/agent/* 响应形状、错误码与运行记录可读性。"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from support import H, client, login_admin, settings  # noqa: F401

pytestmark = pytest.mark.contract

REPO = Path(__file__).resolve().parents[2]


def test_primary_web_entries_route_through_the_agent() -> None:
    """首屏/对话/全局指令不能绕过 /api/agent/chat 直接提交管线（2026-10-23 回归）。"""
    for rel in ("web/app/views/welcome.js", "web/app/views/chat.js", "web/app/drawer.js"):
        text = (REPO / rel).read_text(encoding="utf-8")
        assert "agentChat(" in text, rel
        assert "postMessage(" not in text, rel


def test_chat_response_shape(client: TestClient) -> None:
    login_admin(client)
    r = client.post("/api/agent/chat", headers=H, json={"text": "你好"})
    assert r.status_code == 201, r.text
    data = r.json()
    assert {"conversation", "messages", "result", "lang"} <= set(data)
    assert len(data["messages"]) == 2
    result = data["result"]
    assert {"status", "intent", "ladder", "answer", "run", "requires_confirmation"} <= set(result)
    assert result["answer"]["text"]["zh"] and result["answer"]["text"]["en"]
    assert result["answer"]["evidence_coverage"]["level"] == "A0"
    assert result["run"]["run_id"].startswith("run_")


def test_chat_mode_contract(client: TestClient) -> None:
    """顶层 mode 是显式取证选择：analysis/deep 必须可审计，未知值拒绝。"""
    login_admin(client)
    r = client.post("/api/agent/chat", headers=H,
                    json={"text": "你好", "mode": "analysis"})
    assert r.status_code == 201, r.text
    data = r.json()
    assert data["requested_mode"] == "analysis"
    assert data["executed_mode"] == "analysis"
    assert data["messages"][0]["payload"]["mode"] == "analysis"
    assert data["messages"][1]["payload"]["requested_mode"] == "analysis"

    r = client.post("/api/agent/chat", headers=H, json={"text": "你好", "mode": "deep"})
    assert r.status_code == 201, r.text
    data = r.json()
    assert data["requested_mode"] == "deep"
    # 问候是 A0，不因为选了 deep 就强行抽帧；前端会显示“请求 deep / 实际 analysis”。
    assert data["executed_mode"] == "analysis"
    assert data["messages"][0]["payload"]["mode"] == "deep"

    r = client.post("/api/agent/chat", headers=H, json={"text": "你好", "mode": "bogus"})
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "invalid_input"


def test_auto_mode_is_the_default_and_explains_its_routing(client: TestClient) -> None:
    """默认 agentic 路由：不预设快/深，判定理由必须随回答返回（可审计）。

    2026-10-27 用户要求："模式应该是 agentic，基于提示词和视频内容判断快出还是深推理"。
    """
    login_admin(client)
    r = client.post("/api/agent/chat", headers=H, json={"text": "你好"})
    assert r.status_code == 201, r.text
    data = r.json()
    assert data["requested_mode"] == "auto"
    routing = data["routing"]
    assert routing["schema_version"] == "routing@2"
    assert routing["policy"] == "auto" and routing["legacy_label"] == "A0"
    assert routing["reason_code"] and routing["reason"]["zh"] and routing["reason"]["en"]
    # 043：routing 不再携带静态工具计划；工具由同一 Session/ReAct 在观察后决定。
    assert routing["tools"] == []
    assert routing["confirmation"]["required"] is False
    assert routing["confirmation"]["by"] == "tool_cost"
    assert routing["engine"]
    # 同一份事实也落在消息 payload 里：刷新会话仍能显示"为什么这么快"
    assert data["messages"][1]["payload"]["routing"]["reason_code"] == routing["reason_code"]

    r = client.post("/api/agent/chat", headers=H,
                    json={"text": "你好", "mode": "analysis"})
    assert r.status_code == 201, r.text
    routing = r.json()["routing"]
    # 043: explicit mode is no longer an execution ladder; it is a request hint.
    assert routing["policy"] in ("auto", "forced_fast")
    assert routing["requested"] in ("auto", "analysis", "ordinary")

    r = client.post("/api/agent/chat", headers=H, json={"text": "你好", "mode": "auto"})
    assert r.status_code == 201, r.text
    assert r.json()["routing"]["policy"] == "auto"


def test_intent_preview_shape(client: TestClient) -> None:
    login_admin(client)
    r = client.post("/api/agent/intent", headers=H, json={"text": "有没有交通事故"})
    assert r.status_code == 200
    intent = r.json()["intent"]
    assert intent["intent"] == "analyze"
    assert "slots" in intent
    assert intent["hard_constraints"]["product_redlines"]


def test_capabilities_and_packs_are_honest(client: TestClient) -> None:
    login_admin(client)
    r = client.get("/api/agent/capabilities", headers=H)
    assert r.status_code == 200
    caps = r.json()["capabilities"]
    assert caps
    vlm = next(c for c in caps if c["capability_id"] == "vlm.gateway.frame_qa")
    assert vlm["quality"]["status"] == "unknown"
    assert vlm["health"] in ("unavailable", "degraded", "ready")
    r = client.get("/api/agent/packs", headers=H)
    assert r.status_code == 200
    assert {p["pack_id"] for p in r.json()["packs"]} == {"traffic", "water_level"}
    r = client.get("/api/agent/recipes?pack=traffic", headers=H)
    assert r.status_code == 200
    assert r.json()["recipes"]


def test_run_record_is_readable_and_scoped(client: TestClient) -> None:
    login_admin(client)
    data = client.post("/api/agent/chat", headers=H, json={"text": "你好"}).json()
    run_id = data["result"]["run"]["run_id"]
    r = client.get(f"/api/agent/runs/{run_id}", headers=H)
    assert r.status_code == 200
    record = r.json()["run"]
    assert record["run_id"] == run_id
    assert record["intent"]["intent"]
    assert record["versions"]["pack"] != ""
    assert client.get("/api/agent/runs/run_missing", headers=H).status_code == 404


def test_error_shapes(client: TestClient) -> None:
    login_admin(client)
    r = client.post("/api/agent/chat", headers=H, json={"text": "x" * 4001})
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "invalid_input"
    r = client.post("/api/agent/chat", headers=H,
                    json={"text": "你好", "video_ids": ["v_missing"]})
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "not_found"
    assert client.get("/api/agent/plans/plan_missing", headers=H).status_code == 404


def test_sse_replays_finished_event(client: TestClient) -> None:
    login_admin(client)
    data = client.post("/api/agent/chat", headers=H, json={"text": "你好"}).json()
    run_id = data["result"]["run"]["run_id"]
    # EventSource 一定会带 Accept: text/event-stream；不带则按 JSON 快照返回（2026-11-01 起）。
    sse_headers = {**H, "Accept": "text/event-stream"}
    with client.stream("GET", f"/api/agent/runs/{run_id}/events", headers=sse_headers) as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        for line in response.iter_lines():
            if line.startswith("data:"):
                assert run_id in line
                break


def test_events_plain_accept_returns_json_snapshot(client: TestClient) -> None:
    """默认 Accept（*/*）必须回 JSON 快照，不能落到永不结束的 SSE。

    EventSource 会自动带 `Accept: text/event-stream`，所以前端 live 更新不受影响；
    这条守的是 fetch/Promise.all 场景（2026-11-01 工作台空白的根因）。
    """
    login_admin(client)
    data = client.post("/api/agent/chat", headers=H, json={"text": "你好"}).json()
    run_id = data["result"]["run"]["run_id"]
    r = client.get(f"/api/agent/runs/{run_id}/events", headers=H)
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("application/json")
    body = r.json()
    assert {"run_id", "items", "next_after_seq", "execution_status", "terminal"} <= set(body)
    assert isinstance(body["items"], list)
    assert isinstance(body["terminal"], bool)


def test_workbench_consumes_sse_with_event_source() -> None:
    """T112：前端 live 更新走 EventSource（它按规范自动带 Accept: text/event-stream）。

    只做静态接线断言：真正的回放/心跳由上面的 SSE 契约用例覆盖。
    """
    text = (REPO / "web/app/reasoning-workbench.js").read_text(encoding="utf-8")
    assert "new EventSource(" in text
    assert "/events" in text


def test_parity_matrix_declares_unavailable_surfaces(client: TestClient) -> None:
    login_admin(client)
    r = client.get("/api/agent/parity", headers=H)
    assert r.status_code == 200
    matrix = {row["interface"]: row for row in r.json()["matrix"]}
    assert matrix["rest"]["operations"][0]["available"] is True
    assert matrix["mcp"]["operations"][0]["available"] is False
    assert matrix["a2a"]["operations"][0]["available"] is False
