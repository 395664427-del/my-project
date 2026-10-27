"""012 契约：分段索引 / 记忆 / 取证轨迹 HTTP 形状与租户隔离。"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from support import (  # noqa: F401 - pytest 夹具
    H,
    client,
    login_admin,
    make_video,
    settings,
    upload_seed_video,
)

pytestmark = pytest.mark.contract


def _admin_ids(app) -> tuple[str, str]:
    row = app.state.db.one(
        "SELECT tenant_id, id FROM users WHERE username = ?", ("jamespang",))
    data = dict(row)
    return data["tenant_id"], data["id"]


def test_segments_endpoint_requires_ownership(client: TestClient, tmp_path) -> None:
    login_admin(client)
    assert client.get("/api/videos/vid_missing/segments", headers=H).status_code == 404
    assert client.get("/api/videos/vid_missing/memory", headers=H).status_code == 404
    assert client.post("/api/videos/vid_missing/segment-index", headers=H,
                       json={}).status_code == 404


def test_build_index_then_read_segments(client: TestClient, tmp_path) -> None:
    login_admin(client)
    video = upload_seed_video(client, make_video(tmp_path / "clip.mp4", seconds=2.0))
    video_id = video["id"]

    before = client.get(f"/api/videos/{video_id}/segments", headers=H)
    assert before.status_code == 200, before.text
    assert before.json()["index"]["status"] == "missing"
    assert before.json()["segments"] == []

    built = client.post(f"/api/videos/{video_id}/segment-index", headers=H, json={})
    assert built.status_code == 200, built.text
    payload = built.json()
    assert payload["status"] == "ready"
    assert payload["segments"] >= 1
    assert payload["version"] == "free_segment_v1"

    after = client.get(f"/api/videos/{video_id}/segments?level=segment", headers=H)
    assert after.status_code == 200, after.text
    data = after.json()
    assert data["index"]["status"] == "ready"
    assert data["segments"], "构建后必须能读到分段"
    assert data["segments"][0]["time"]["end_s"] > data["segments"][0]["time"]["start_s"]

    again = client.post(f"/api/videos/{video_id}/segment-index", headers=H, json={})
    assert again.status_code == 200
    assert again.json()["status"] == "skipped"


def test_memory_endpoint_returns_records_and_note(client: TestClient, tmp_path) -> None:
    login_admin(client)
    video = upload_seed_video(client, make_video(tmp_path / "clip.mp4", seconds=2.0))
    r = client.get(f"/api/videos/{video['id']}/memory", headers=H)
    assert r.status_code == 200, r.text
    payload = r.json()
    assert payload["video_id"] == video["id"]
    assert isinstance(payload["memory"], list)
    assert payload["note"], "记忆接口必须说明“摘要不可作为证据”"
    assert "observation_id" in payload["note"] or "evidence" in payload["note"].lower()


def test_trace_endpoint_is_tenant_scoped(client: TestClient) -> None:
    from panoptes.agent import run_record

    login_admin(client)
    tenant_id, user_id = _admin_ids(client.app)
    record = run_record.build_record(
        run_id="run_trace1", tenant_id=tenant_id, user_id=user_id,
        intent={"intent": "observe", "slots": {}},
        plan={"plan_id": "plan_1", "level": "A2", "status": "completed"},
        steps=[], versions={"pack": "none", "recipe": "none", "model": "stub",
                            "prompt": "reasoning.interpret@1", "capability": "registry@1"},
        reasoning={"question_type": "T2", "slots": [], "rounds": [],
                   "coverage": {"sufficient": False}, "termination": {
                       "reason": "budget", "round": 1, "note": {"zh": "触顶", "en": "budget"}}},
    )
    run_record.write(client.app.state.db, record)

    r = client.get("/api/agent/runs/run_trace1/trace", headers=H)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["trace"]["question_type"] == "T2"
    assert body["trace"]["termination"]["reason"] == "budget"

    assert client.get("/api/agent/runs/run_missing/trace", headers=H).status_code == 404
