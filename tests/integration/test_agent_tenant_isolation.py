"""011 集成：计划/证据/Claim/运行记录的跨租户隔离（同形 404）。"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from support import H, platform_settings, register_user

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
    register_user(b, "isolation_user_b")
    yield a, b, app
    app.state.runner.shutdown()


def test_plan_and_run_are_invisible_across_tenants(two_clients, tmp_path: Path) -> None:
    a, b, _app = two_clients
    data = a.post("/api/agent/chat", headers=H, json={"text": "你能做什么"}).json()
    run_id = data["result"]["run"]["run_id"]
    assert b.get(f"/api/agent/runs/{run_id}", headers=H).status_code == 404

    # Create a plan without executing it: A3 preview.
    from support import make_video, upload_seed_video

    path = make_video(tmp_path / "clip.mp4", 1.0)
    video = upload_seed_video(a, path)
    result = a.post("/api/agent/chat", headers=H, json={
        "text": "有没有交通事故", "video_ids": [video["id"]],
    }).json()["result"]
    plan_id = result["plan"]["plan_id"]
    assert a.get(f"/api/agent/plans/{plan_id}", headers=H).status_code == 200
    assert b.get(f"/api/agent/plans/{plan_id}", headers=H).status_code == 404
    assert b.post(f"/api/agent/plans/{plan_id}/confirm", headers=H,
                  json={"token": result["confirmation"]["confirmation_token"]}).status_code == 404


def test_evidence_and_claims_are_scoped(two_clients) -> None:
    a, b, app = two_clients
    from panoptes.evidence import store

    from fixtures.agent import claim, observation

    db = app.state.db
    row = db.one("SELECT tenant_id, id FROM users WHERE username = ?", ("jamespang",))
    tenant_id = dict(row)["tenant_id"]
    user_id = dict(row)["id"]
    obs = observation(tenant_id=tenant_id, user_id=user_id)
    store.create_observation(db, obs)
    assert a.get(f"/api/evidence/{obs.observation_id}", headers=H).status_code == 200
    assert b.get(f"/api/evidence/{obs.observation_id}", headers=H).status_code == 404

    item = claim(tenant_id=tenant_id, user_id=user_id)
    store.create_claim(db, item)
    assert a.get(f"/api/claims/{item.claim_id}", headers=H).status_code == 200
    assert b.get(f"/api/claims/{item.claim_id}", headers=H).status_code == 404
    assert b.post(f"/api/claims/{item.claim_id}/state", headers=H,
                  json={"state": "refuted"}).status_code == 404
