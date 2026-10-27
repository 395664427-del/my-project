"""011 集成：新增端点（预警/动作/元数据/调查/边缘）跨租户同形 404。"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from support import H, make_video, platform_settings, register_user, upload_seed_video

pytestmark = pytest.mark.integration


@pytest.fixture()
def two_clients(tmp_path: Path):
    from panoptes.platform.app import create_app

    settings = platform_settings(tmp_path, embedded_worker=False)
    settings.agent_runtime = "off"
    app = create_app(settings)
    a = TestClient(app, raise_server_exceptions=False)
    b = TestClient(app, raise_server_exceptions=False)
    a.post("/api/auth/login", headers=H,
           json={"username": "jamespang", "password": "Nimei1234"})
    register_user(b, "isolation_b2")
    yield a, b, app
    app.state.runner.shutdown()


def test_alerts_actions_metadata_and_investigation_are_scoped(two_clients, tmp_path) -> None:
    a, b, app = two_clients
    row = app.state.db.one("SELECT tenant_id, id FROM users WHERE username = ?", ("jamespang",))
    data = dict(row)
    from panoptes.platform import alerts

    alert = alerts.create_alert(
        app.state.db, tenant_id=data["tenant_id"], user_id=data["id"],
        risk_type="collision", severity="high",
        recommendation_zh="复核", recommendation_en="Review", task_id="t1", event_id="e1")
    assert a.get(f"/api/alerts/{alert['alert_id']}", headers=H).status_code == 200
    assert b.get(f"/api/alerts/{alert['alert_id']}", headers=H).status_code == 404

    video = upload_seed_video(a, make_video(tmp_path / "a.mp4", 1.0))
    assert a.patch(f"/api/videos/{video['id']}/metadata", headers=H,
                   json={"camera_id": "cam"}).status_code == 200
    assert b.patch(f"/api/videos/{video['id']}/metadata", headers=H,
                   json={"camera_id": "hijack"}).status_code == 404

    proposal = a.post("/api/agent/actions", headers=H, json={
        "action": "export_evidence", "payload": {"task_id": "task_x"}})
    # task 不存在时提案应 404；用真实任务验证作用域
    assert proposal.status_code == 404
    task = a.post("/api/tasks", headers=H, json={
        "video_id": video["id"], "mode": "scan"}).json()["task"]
    proposal = a.post("/api/agent/actions", headers=H, json={
        "action": "export_evidence", "payload": {"task_id": task["id"]}}).json()
    request_id = proposal["action_request"]["request_id"]
    assert b.get(f"/api/agent/actions/{request_id}", headers=H).status_code == 404
    assert b.post(f"/api/agent/actions/{request_id}/confirm", headers=H,
                  json={"token": proposal["action_request"]["confirmation_token"]}).status_code == 404

    # 调查需要两段视频；B 不能借用 A 的视频
    second = upload_seed_video(a, make_video(tmp_path / "b.mp4", 1.0))
    assert b.post("/api/agent/investigate", headers=H,
                  json={"video_ids": [video["id"], second["id"]]}).status_code == 404
