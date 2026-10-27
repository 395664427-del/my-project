"""011 契约：MCP 工具清单固定版/哈希、schema 校验、写操作确认与 allowlist。"""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from support import H, make_video, platform_settings, upload_seed_video

pytestmark = pytest.mark.contract


@pytest.fixture()
def mcp_client(tmp_path):
    from panoptes.platform.app import create_app

    settings = platform_settings(tmp_path, embedded_worker=False)
    settings.agent_runtime = "off"
    settings.mcp_enabled = True
    app = create_app(settings)
    with TestClient(app, raise_server_exceptions=False) as client:
        client.post("/api/auth/login", headers=H,
                    json={"username": "jamespang", "password": "Nimei1234"})
        client.app = app
        yield client
    app.state.runner.shutdown()


def _rpc(client: TestClient, method: str, params: dict | None = None, *, rid: int = 1) -> dict:
    r = client.post("/api/mcp", headers=H, json={
        "jsonrpc": "2.0", "id": rid, "method": method, "params": params or {},
    })
    assert r.status_code == 200, r.text
    return r.json()


def test_disabled_mcp_returns_unavailable(tmp_path) -> None:
    from panoptes.platform.app import create_app

    settings = platform_settings(tmp_path, embedded_worker=False)
    settings.mcp_enabled = False
    app = create_app(settings)
    with TestClient(app, raise_server_exceptions=False) as client:
        client.post("/api/auth/login", headers=H,
                    json={"username": "jamespang", "password": "Nimei1234"})
        r = client.post("/api/mcp", headers=H, json={"jsonrpc": "2.0", "id": 1,
                                                     "method": "initialize"})
        assert r.status_code == 503
        assert "capability_unavailable" in r.text
    app.state.runner.shutdown()


def test_tools_list_has_versions_and_hashes(mcp_client) -> None:
    data = _rpc(mcp_client, "tools/list")
    tools = {tool["name"]: tool for tool in data["result"]["tools"]}
    assert {"search_videos", "get_evidence", "start_analysis", "confirm_analysis"} <= set(tools)
    for tool in tools.values():
        assert tool["version"]
        assert tool["hash"].startswith("sha256:")
        assert "inputSchema" in tool
    assert tools["start_analysis"]["write"] is True
    assert tools["search_videos"]["write"] is False


def test_tool_call_validates_schema_and_hash(mcp_client) -> None:
    data = _rpc(mcp_client, "tools/call", {
        "name": "get_video", "arguments": {},
    })
    assert data["error"]["code"] == -32602
    tools = {tool["name"]: tool for tool in _rpc(mcp_client, "tools/list")["result"]["tools"]}
    data = _rpc(mcp_client, "tools/call", {
        "name": "get_capabilities", "arguments": {},
        "expected_hash": tools["get_capabilities"]["hash"],
    })
    assert "result" in data
    payload = json.loads(data["result"]["content"][0]["text"])
    assert payload["capabilities"]
    data = _rpc(mcp_client, "tools/call", {
        "name": "get_capabilities", "arguments": {},
        "expected_hash": "sha256:deadbeef",
    })
    assert data["error"]["code"] == -32004


def test_start_analysis_requires_confirmation_then_executes(mcp_client, tmp_path) -> None:
    video = upload_seed_video(mcp_client, make_video(tmp_path / "mcp.mp4", 1.0))
    data = _rpc(mcp_client, "tools/call", {
        "name": "start_analysis",
        "arguments": {"video_id": video["id"], "mode": "scan", "concern": "smoke"},
    })
    payload = json.loads(data["result"]["content"][0]["text"])
    assert payload["status"] == "confirmation_required"
    assert payload["confirmation_token"]
    assert not mcp_client.get("/api/tasks", headers=H).json()["tasks"]
    data = _rpc(mcp_client, "tools/call", {
        "name": "confirm_analysis",
        "arguments": {"request_id": payload["request_id"],
                      "token": payload["confirmation_token"]},
    })
    executed = json.loads(data["result"]["content"][0]["text"])
    assert executed["status"] == "executed"
    assert mcp_client.get("/api/tasks", headers=H).json()["tasks"]


def test_allowlist_blocks_other_tools(tmp_path) -> None:
    from panoptes.platform.app import create_app

    settings = platform_settings(tmp_path, embedded_worker=False)
    settings.agent_runtime = "off"
    settings.mcp_enabled = True
    settings.mcp_tool_allowlist = "get_capabilities"
    app = create_app(settings)
    with TestClient(app, raise_server_exceptions=False) as client:
        client.post("/api/auth/login", headers=H,
                    json={"username": "jamespang", "password": "Nimei1234"})
        tools = client.post("/api/mcp", headers=H, json={
            "jsonrpc": "2.0", "id": 1, "method": "tools/list"}).json()["result"]["tools"]
        assert [tool["name"] for tool in tools] == ["get_capabilities"]
        data = client.post("/api/mcp", headers=H, json={
            "jsonrpc": "2.0", "id": 2, "method": "tools/call",
            "params": {"name": "search_videos", "arguments": {"query": "x"}},
        }).json()
        assert data["error"]["code"] == -32003
    app.state.runner.shutdown()
