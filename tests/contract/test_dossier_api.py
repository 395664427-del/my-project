"""011 契约：多视频调查简报形状与红线声明。"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from support import H, client, login_admin, make_video, settings, upload_seed_video  # noqa: F401

pytestmark = pytest.mark.contract


def test_dossier_shape_and_redlines(client: TestClient, tmp_path) -> None:
    login_admin(client)
    v1 = upload_seed_video(client, make_video(tmp_path / "a.mp4", 1.0), "a.mp4")
    v2 = upload_seed_video(client, make_video(tmp_path / "b.mp4", 1.0), "b.mp4")
    r = client.post("/api/agent/investigate", headers=H,
                    json={"video_ids": [v1["id"], v2["id"]], "query": ""})
    assert r.status_code == 200, r.text
    data = r.json()
    assert {"status", "dossier", "timeline", "run"} <= set(data)
    dossier = data["dossier"]
    for key in ("timeline", "candidate_links", "coverage_gaps",
                "unexplained_periods", "limitations", "evidence_coverage"):
        assert key in dossier
    assert "身份确认" in dossier["report"]["zh"]
    assert "责任" in dossier["report"]["zh"]
    assert data["timeline"]["alignment"] in ("exact", "unknown")


def test_dossier_requires_two_videos(client: TestClient) -> None:
    login_admin(client)
    r = client.post("/api/agent/investigate", headers=H, json={"video_ids": ["v1"]})
    assert r.status_code == 200
    assert r.json()["error"]["code"] == "clarification_required"
