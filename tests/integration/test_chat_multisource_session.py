"""055 US1 T015：多视频会话继承 + 区域案卷投影端到端集成。

通过真实 chat API（TestClient 真平台）验证：4 路进入同一会话、区域投影源计数=4、
追问继承完整集合、缩窄更新范围。区域投影接线 region_timeline+region_fusion（T047）。
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from panoptes.platform import repo
from support import H, client, login_admin, settings  # noqa: F401

pytestmark = pytest.mark.integration


def _seed(client: TestClient, name: str, cam: str) -> dict:
    db = client.app.state.db
    row = db.one("SELECT id, tenant_id FROM users WHERE username = ?", ("jamespang",))
    v = repo.create_video(db, tenant_id=row["tenant_id"], user_id=row["id"],
                          name=name, rel_path=f"uploads/{name}", size_bytes=1,
                          probe={"duration_s": 30.0, "fps": 25.0, "n_frames": 750,
                                 "width": 320, "height": 240})
    repo.update_video_metadata(db, row["tenant_id"], row["id"], v["id"],
                               {"camera_id": cam, "site_id": "site_a",
                                "capture_time": "2026-11-23T10:00:00",
                                "timezone": "Asia/Shanghai"})
    return repo.get_video(db, row["tenant_id"], v["id"], row["id"])


def test_four_videos_enter_one_session_with_region_projection(client: TestClient) -> None:
    login_admin(client)
    vids = [_seed(client, f"r{i}.mp4", f"cam{i}") for i in range(4)]
    ids = [v["id"] for v in vids]
    r = client.post("/api/agent/chat", headers=H,
                    json={"text": "这个区域这几路有没有异常", "mode": "auto",
                          "video_ids": ids})
    assert r.status_code == 201, r.text
    data = r.json()
    assert data["investigation_id"].startswith("inv_")
    # 区域投影：4 源进入同一会话（T047 接线 region_timeline+region_fusion）。
    region = data.get("region_dossier_summary") or (
        data["messages"][1]["payload"].get("region_dossier_summary"))
    assert region is not None, data.get("region_dossier_summary")
    assert region["source_count"] == 4
    assert len(region["timeline_items"]) == 4
    ds = data.get("dossier_summary") or {}
    assert ds.get("region_source_count") == 4
    conv_id = data["conversation"]["id"]
    # 追问无附件 → 继承完整 4 路集合。
    r2 = client.post("/api/agent/chat", headers=H,
                     json={"text": "第 2 路再细看", "mode": "auto",
                           "conversation_id": conv_id})
    assert r2.status_code == 201, r2.text
    up = r2.json()["messages"][0]["payload"]
    assert up.get("context_video_ids") == ids
    # 缩窄到 2 路 → 同一会话、区域投影源计数=2。
    r3 = client.post("/api/agent/chat", headers=H,
                     json={"text": "只看前两路", "mode": "auto",
                           "conversation_id": conv_id, "video_ids": ids[:2]})
    assert r3.status_code == 201, r3.text
    assert r3.json()["conversation"]["id"] == conv_id
    region3 = r3.json().get("region_dossier_summary") or (
        r3.json()["messages"][1]["payload"].get("region_dossier_summary"))
    assert region3 is not None and region3["source_count"] == 2
