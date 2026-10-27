"""011 契约：A2A Agent Card 与任务生命周期（input-required）。"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from support import H, client, login_admin, make_video, platform_settings, settings, upload_seed_video  # noqa: F401

pytestmark = pytest.mark.contract


@pytest.fixture()
def a2a_client(tmp_path):
    from panoptes.platform.app import create_app

    cfg = platform_settings(tmp_path, embedded_worker=False)
    cfg.agent_runtime = "off"
    cfg.a2a_enabled = True
    app = create_app(cfg)
    with TestClient(app, raise_server_exceptions=False) as client:
        client.post("/api/auth/login", headers=H,
                    json={"username": "jamespang", "password": "Nimei1234"})
        client.app = app
        yield client
    app.state.runner.shutdown()


def _send(client: TestClient, text: str, **metadata) -> dict:
    return client.post("/api/a2a", headers=H, json={
        "jsonrpc": "2.0", "id": 1, "method": "message/send",
        "params": {"message": {"parts": [{"type": "text", "text": text}]},
                   "metadata": metadata},
    }).json()


def test_disabled_a2a_is_404_or_503(tmp_path) -> None:
    from panoptes.platform.app import create_app

    cfg = platform_settings(tmp_path, embedded_worker=False)
    cfg.a2a_enabled = False
    app = create_app(cfg)
    with TestClient(app, raise_server_exceptions=False) as client:
        client.post("/api/auth/login", headers=H,
                    json={"username": "jamespang", "password": "Nimei1234"})
        assert client.get("/api/a2a/agent-card").status_code == 404
        r = client.post("/api/a2a", headers=H, json={"jsonrpc": "2.0", "id": 1,
                                                     "method": "message/send"})
        assert r.status_code == 503
    app.state.runner.shutdown()


def test_agent_card_is_discoverable(a2a_client) -> None:
    r = a2a_client.get("/api/a2a/agent-card")
    assert r.status_code == 200
    card = r.json()
    assert card["name"].startswith("Panoptes")
    assert card["capabilities"]["streaming"] is False
    assert card["skills"][0]["id"] == "video_question"
    assert a2a_client.get("/.well-known/agent.json").status_code == 200


def test_message_send_completes_a0(a2a_client) -> None:
    data = _send(a2a_client, "你好")
    task = data["result"]
    assert task["status"]["state"] == "completed"
    assert task["artifacts"]
    assert task["metadata"]["level"] == "A0"
    assert task["metadata"]["evidence_coverage"]["watched_frames"] == 0


def test_message_send_returns_input_required_for_deep_analysis(a2a_client, tmp_path) -> None:
    video = upload_seed_video(a2a_client, make_video(tmp_path / "a2a.mp4", 1.0))
    task = _send(a2a_client, "有没有交通事故", video_ids=[video["id"]])["result"]
    assert task["status"]["state"] == "input-required"
    assert task["metadata"]["requires_confirmation"] is True
    assert task["metadata"]["confirmation"]["one_time"] is True
    assert task["metadata"]["plan"]["step_count"] == 6
    # 确认前不创建任务
    assert not a2a_client.get("/api/tasks", headers=H).json()["tasks"]


def test_task_get_and_cancel(a2a_client, tmp_path) -> None:
    video = upload_seed_video(a2a_client, make_video(tmp_path / "b.mp4", 1.0))
    task = _send(a2a_client, "有没有交通事故", video_ids=[video["id"]])["result"]
    task_id = task["id"]
    got = a2a_client.post("/api/a2a", headers=H, json={
        "jsonrpc": "2.0", "id": 2, "method": "tasks/get", "params": {"id": task_id}}).json()
    assert got["result"]["status"]["state"] == "input-required"
    canceled = a2a_client.post("/api/a2a", headers=H, json={
        "jsonrpc": "2.0", "id": 3, "method": "tasks/cancel", "params": {"id": task_id}}).json()
    assert canceled["result"]["status"]["state"] == "canceled"
