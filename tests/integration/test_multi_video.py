"""011 集成：多视频调查时间线、候选关联、覆盖缺口与红线。"""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from support import H, client, login_admin, make_video, settings, upload_seed_video  # noqa: F401

pytestmark = pytest.mark.integration


def _ids(app) -> tuple[str, str]:
    row = app.state.db.one(
        "SELECT tenant_id, id FROM users WHERE username = ?", ("jamespang",))
    data = dict(row)
    return data["tenant_id"], data["id"]


def _fake_package(run_dir, video_id: str) -> None:
    run_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "package_version": "1.1",
        "video": {"video_id": video_id, "name": "clip", "duration_s": 60.0},
        "events": [{
            "event_id": "ev_test_1", "type": "collision",
            "severity": "high", "state": "suspected",
            "name_zh": "碰撞", "name_en": "Collision",
            "t_start": 10.0, "t_end": 12.0,
        }],
    }
    (run_dir / "player_package.json").write_text(
        json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def test_investigation_without_analysis_is_honest(client: TestClient, tmp_path) -> None:
    login_admin(client)
    v1 = upload_seed_video(client, make_video(tmp_path / "a.mp4", 1.0), "a.mp4")
    v2 = upload_seed_video(client, make_video(tmp_path / "b.mp4", 1.0), "b.mp4")
    client.patch(f"/api/videos/{v1['id']}/metadata", headers=H,
                 json={"camera_id": "cam_1", "site_id": "site_1",
                       "capture_time": "2026-10-23T08:00:00+08:00",
                       "timezone": "Asia/Shanghai"})
    r = client.post("/api/agent/investigate", headers=H,
                    json={"video_ids": [v1["id"], v2["id"]], "query": ""})
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["status"] == "ok"
    dossier = data["dossier"]
    assert dossier["level"] == "A4"
    assert dossier["candidate_links"] == []
    assert "身份" in dossier["report"]["zh"]
    assert any("责任" in line for line in dossier["report"]["zh"].splitlines())
    # 没有分析产物的视频必须写 no_analyzed_events，不能写“无异常”
    assert any(g["reason"] == "no_analyzed_events" for g in dossier["coverage_gaps"])
    assert data["timeline"]["alignment"] == "exact"


def test_timeline_includes_existing_events(client: TestClient, tmp_path) -> None:
    login_admin(client)
    from panoptes.platform import repo

    v1 = upload_seed_video(client, make_video(tmp_path / "c.mp4", 1.0), "c.mp4")
    v2 = upload_seed_video(client, make_video(tmp_path / "d.mp4", 1.0), "d.mp4")
    tenant_id, user_id = _ids(client.app)
    run_dir = tmp_path / "run_ev"
    _fake_package(run_dir, v1["id"])
    task = repo.create_task(
        client.app.state.db, tenant_id=tenant_id, user_id=user_id,
        video_id=v1["id"], mode="scan", concern="", pack="traffic",
        strictness="normal", lang="zh", model_source="none", model_label="",
        model_fast="", model_strong="")
    repo.update_task(client.app.state.db, task["id"], run_dir=str(run_dir),
                     status="succeeded")
    r = client.post("/api/agent/investigate", headers=H,
                    json={"video_ids": [v1["id"], v2["id"]], "query": ""})
    assert r.status_code == 200, r.text
    timeline = r.json()["timeline"]
    assert timeline["entries"]
    assert timeline["entries"][0]["event_id"] == "ev_test_1"
    assert timeline["entries"][0]["state"] == "suspected"


def test_a4_plan_confirmation_returns_dossier_not_fake_task(client: TestClient, tmp_path) -> None:
    login_admin(client)
    v1 = upload_seed_video(client, make_video(tmp_path / "e.mp4", 1.0), "e.mp4")
    v2 = upload_seed_video(client, make_video(tmp_path / "f.mp4", 1.0), "f.mp4")
    data = client.post("/api/agent/chat", headers=H, json={
        "text": "这两段里有哪些相似片段", "video_ids": [v1["id"], v2["id"]],
    }).json()
    result = data["result"]
    assert result["ladder"]["level"] == "A4"
    # 043 cutover: A4 has no pre-issued plan/confirmation; the unified Session
    # answers the turn.  The dossier remains available from the investigate API.
    assert result["requires_confirmation"] is False
    assert result["plan"] is None and result["confirmation"] is None
    r = client.post("/api/agent/investigate", headers=H,
                    json={"video_ids": [v1["id"], v2["id"]],
                          "query": "这两段里有哪些相似片段"})
    assert r.status_code == 200, r.text
    dossier = r.json()["dossier"]
    assert dossier["level"] == "A4"
    assert "candidate_links" in dossier
