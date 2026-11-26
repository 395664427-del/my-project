"""T098：investigation_only + 长视频 → 202 后台作业，消息终态回写（不阻塞、不静默）。"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from panoptes.platform import repo
from support import H, client, login_admin, settings  # noqa: F401

pytestmark = pytest.mark.contract


def _seed_long_video(client: TestClient, *, seconds: float = 600.0) -> dict:
    db = client.app.state.db
    row = db.one("SELECT id, tenant_id FROM users WHERE username = ?", ("jamespang",))
    return repo.create_video(db, tenant_id=row["tenant_id"], user_id=row["id"],
                             name="long.mp4", rel_path="uploads/missing_long.mp4",
                             size_bytes=1,
                             probe={"duration_s": seconds, "fps": 25.0,
                                    "n_frames": int(seconds * 25), "width": 320,
                                    "height": 240})


def test_long_video_chat_returns_202_and_writes_back_failure(client: TestClient) -> None:
    login_admin(client)
    app_settings = client.app.state.settings
    app_settings.investigation_mode = "investigation_only"
    app_settings.investigation_chat_async_threshold_s = 60.0
    video = _seed_long_video(client)

    r = client.post("/api/agent/chat", headers=H,
                    json={"text": "看看有没有异常", "video_ids": [video["id"]]})
    assert r.status_code == 202, r.text
    body = r.json()
    assert body["requested_mode"] == "investigation"
    assert body["job_id"] and body["investigation_id"]
    # T063: chat message, job and Session use the same deterministic Session ID.
    from panoptes.agent import core

    expected_session_id = core._session_id_for(
        client.app.state.db.one("SELECT tenant_id FROM users WHERE username = ?", ("jamespang",))["tenant_id"],
        client.app.state.db.one("SELECT id FROM users WHERE username = ?", ("jamespang",))["id"],
        body["conversation"]["id"], "")
    assert body["investigation_id"] == expected_session_id
    assistant = body["messages"][1]
    assert assistant["payload"]["execution_status"] == "queued"
    assert assistant["payload"]["investigation_id"] == expected_session_id

    # TestClient 会等 BackgroundTask 结束；媒体缺失 → 作业 failed，消息必须回写成失败。
    conv = client.get(f"/api/conversations/{body['conversation']['id']}", headers=H)
    assert conv.status_code == 200, conv.text
    messages = {m["id"]: m for m in conv.json()["messages"]}
    updated = messages[assistant["id"]]
    assert updated["payload"]["execution_status"] == "failed"
    assert updated["payload"]["job_id"] == body["job_id"]
    assert "不等于" in updated["text"]


def test_short_video_does_not_take_async_path(client: TestClient) -> None:
    login_admin(client)
    app_settings = client.app.state.settings
    app_settings.investigation_mode = "investigation_only"
    app_settings.investigation_chat_async_threshold_s = 600.0
    video = _seed_long_video(client, seconds=10.0)
    # 不等待完整勘查：只断言"没有走 202 异步分支"（会走既有同步路径/可能 500）。
    r = client.post("/api/agent/chat", headers=H,
                    json={"text": "看看有没有异常", "video_ids": [video["id"]]})
    assert r.status_code != 202
