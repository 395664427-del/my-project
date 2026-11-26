"""011 集成：预警闭环与写操作“提案→确认→执行”。"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from support import H, client, login_admin, make_video, settings, upload_seed_video  # noqa: F401

pytestmark = pytest.mark.integration


def _ids(app) -> tuple[str, str]:
    row = app.state.db.one(
        "SELECT tenant_id, id FROM users WHERE username = ?", ("jamespang",))
    data = dict(row)
    return data["tenant_id"], data["id"]


def test_alert_lifecycle_and_feedback_do_not_rewrite_history(client: TestClient) -> None:
    login_admin(client)
    from panoptes.platform import alerts

    tenant_id, user_id = _ids(client.app)
    alert = alerts.create_alert(
        client.app.state.db, tenant_id=tenant_id, user_id=user_id,
        risk_type="collision", severity="high",
        recommendation_zh="建议人工复核。", recommendation_en="Review manually.",
        task_id="task_1", event_id="ev1", confidence=0.4)
    path = ["acknowledged", "dispatched", "reviewing", "resolved"]
    for status in path:
        r = client.post(f"/api/alerts/{alert['alert_id']}/transition", headers=H,
                        json={"status": status})
        assert r.status_code == 200, r.text
    detail = client.get(f"/api/alerts/{alert['alert_id']}", headers=H).json()
    assert detail["alert"]["status"] == "resolved"
    assert len(detail["transitions"]) == 4
    client.post(f"/api/alerts/{alert['alert_id']}/feedback", headers=H,
                json={"verdict": "false_positive", "note": "looks like a shadow"})
    fresh = client.get(f"/api/alerts/{alert['alert_id']}", headers=H).json()
    assert fresh["alert"]["recommendation"]["zh"] == "建议人工复核。"
    assert fresh["feedback"][0]["verdict"] == "false_positive"
    exported = client.get("/api/agent/feedback", headers=H).json()
    assert exported["count"] >= 1
    assert exported["cases"][0]["alert_id"] == alert["alert_id"]


def test_write_action_requires_confirmation_and_is_one_time(client: TestClient, tmp_path) -> None:
    login_admin(client)
    video = upload_seed_video(client, make_video(tmp_path / "clip.mp4", 1.0))
    tasks_before = client.get("/api/tasks", headers=H).json()["tasks"]
    r = client.post("/api/agent/actions", headers=H, json={
        "action": "start_analysis",
        "payload": {"video_id": video["id"], "mode": "scan", "concern": "smoke"},
    })
    assert r.status_code == 201, r.text
    proposed = r.json()["action_request"]
    assert proposed["status"] == "proposed"
    tasks_mid = client.get("/api/tasks", headers=H).json()["tasks"]
    assert len(tasks_mid) == len(tasks_before)  # 确认前无副作用

    r = client.post(f"/api/agent/actions/{proposed['request_id']}/confirm", headers=H,
                    json={"token": proposed["confirmation_token"]})
    assert r.status_code == 200, r.text
    assert r.json()["result"]["task"]["id"]
    tasks_after = client.get("/api/tasks", headers=H).json()["tasks"]
    assert len(tasks_after) == len(tasks_before) + 1

    r = client.post(f"/api/agent/actions/{proposed['request_id']}/confirm", headers=H,
                    json={"token": proposed["confirmation_token"]})
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "confirmation_expired"


def test_export_action_returns_href_only_after_confirm(client: TestClient, tmp_path) -> None:
    login_admin(client)
    video = upload_seed_video(client, make_video(tmp_path / "clip2.mp4", 1.0))
    task = client.post("/api/tasks", headers=H, json={
        "video_id": video["id"], "mode": "scan"}).json()["task"]
    r = client.post("/api/agent/actions", headers=H, json={
        "action": "export_evidence", "payload": {"task_id": task["id"]}})
    proposed = r.json()["action_request"]
    assert "href" not in proposed
    r = client.post(f"/api/agent/actions/{proposed['request_id']}/confirm", headers=H,
                    json={"token": proposed["confirmation_token"]})
    assert r.status_code == 200
    assert r.json()["result"]["href"].endswith("/export/evidence")
