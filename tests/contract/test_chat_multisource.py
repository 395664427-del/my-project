"""055 US1 契约：多视频统一入口、集合继承、单路模式 capability_gap、同形 404。"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from panoptes.platform import repo
from support import H, client, login_admin, settings  # noqa: F401

pytestmark = pytest.mark.contract


def _seed_video(client: TestClient, *, name: str = "cam.mp4", seconds: float = 30.0) -> dict:
    db = client.app.state.db
    row = db.one("SELECT id, tenant_id FROM users WHERE username = ?", ("jamespang",))
    return repo.create_video(db, tenant_id=row["tenant_id"], user_id=row["id"],
                             name=name, rel_path=f"uploads/missing_{name}",
                             size_bytes=1,
                             probe={"duration_s": seconds, "fps": 25.0,
                                    "n_frames": int(seconds * 25), "width": 320,
                                    "height": 240})


def test_multi_video_statistics_returns_capability_gap_not_first_segment(client: TestClient) -> None:
    """FR-004：单路确定性管线收到多路必须显式 capability_gap，禁止静默取首段。"""
    login_admin(client)
    v1 = _seed_video(client, name="c1.mp4")
    v2 = _seed_video(client, name="c2.mp4")
    for mode in ("statistics", "monitoring"):
        r = client.post("/api/agent/chat", headers=H,
                        json={"text": "统计这个区域", "mode": mode,
                              "video_ids": [v1["id"], v2["id"]]})
        assert r.status_code == 422, (mode, r.text)
        err = r.json()["error"]
        assert err["code"] == "capability_gap", (mode, err)
        assert err.get("detail_zh") and err.get("detail_en"), (mode, err)


def test_single_video_statistics_still_executes(client: TestClient) -> None:
    """单路（N=1）不受守卫影响，仍正常建任务（不回归）。"""
    login_admin(client)
    v1 = _seed_video(client, name="solo.mp4")
    r = client.post("/api/agent/chat", headers=H,
                    json={"text": "统计车流量", "mode": "statistics",
                          "video_ids": [v1["id"]]})
    assert r.status_code == 201, r.text
    assert r.json()["executed_mode"] == "statistics"
    assert r.json()["task_id"].startswith("task_")


def test_multi_video_set_inherited_on_followup(client: TestClient) -> None:
    """FR-002：追问无附件继承上一轮完整视频集合（context_video_ids），非仅首段。"""
    login_admin(client)
    v1 = _seed_video(client, name="a.mp4")
    v2 = _seed_video(client, name="b.mp4")
    r1 = client.post("/api/agent/chat", headers=H,
                     json={"text": "这个区域有没有异常", "mode": "auto",
                           "video_ids": [v1["id"], v2["id"]]})
    assert r1.status_code == 201, r1.text
    conv_id = r1.json()["conversation"]["id"]
    # 追问不带附件 → 继承集合
    r2 = client.post("/api/agent/chat", headers=H,
                     json={"text": "第 2 路再细看", "mode": "auto",
                           "conversation_id": conv_id})
    assert r2.status_code == 201, r2.text
    user_payload = r2.json()["messages"][0]["payload"]
    inherited = user_payload.get("context_video_ids")
    assert inherited == [v1["id"], v2["id"]], user_payload
    # 兼容旧单值读取方
    assert user_payload.get("context_video_id") == v1["id"]


def test_nonexistent_video_same_shape_404(client: TestClient) -> None:
    """FR-005：不存在/越权视频同形 404，不泄露存在性。"""
    login_admin(client)
    r = client.post("/api/agent/chat", headers=H,
                    json={"text": "看看", "video_ids": ["v_does_not_exist"]})
    assert r.status_code == 404, r.text
    assert r.json()["error"]["code"] == "not_found"


def test_narrowing_updates_scope_same_conversation(client: TestClient) -> None:
    """FR-002：显式缩窄到其中一路保留同一会话并更新范围。"""
    login_admin(client)
    v1 = _seed_video(client, name="n1.mp4")
    v2 = _seed_video(client, name="n2.mp4")
    r1 = client.post("/api/agent/chat", headers=H,
                     json={"text": "区域异常", "mode": "auto",
                           "video_ids": [v1["id"], v2["id"]]})
    conv_id = r1.json()["conversation"]["id"]
    r2 = client.post("/api/agent/chat", headers=H,
                     json={"text": "只看第一路", "mode": "auto",
                           "conversation_id": conv_id, "video_ids": [v1["id"]]})
    assert r2.status_code == 201, r2.text
    assert r2.json()["conversation"]["id"] == conv_id  # 同一会话
    # 本轮显式提供单路 → attachments 只含该路（范围缩窄）
    atts = r2.json()["messages"][0]["payload"]["attachments"]
    assert [a["video_id"] for a in atts if a.get("kind") == "video"] == [v1["id"]]


def test_async_multi_video_writeback_has_region_summary(client: TestClient) -> None:
    """055 T066：异步 N>1 写回消息必须含区域投影（修复异步缺接线，与同步同口径）。"""
    login_admin(client)
    v1 = _seed_video(client, name="async_a.mp4")
    v2 = _seed_video(client, name="async_b.mp4")
    r = client.post("/api/agent/chat", headers={**H, "Prefer": "respond-async"},
                    json={"text": "这个区域这几路有没有异常", "mode": "auto",
                          "video_ids": [v1["id"], v2["id"]]})
    assert r.status_code == 202, r.text
    conv_id = r.json()["conversation"]["id"]
    # TestClient 同步执行 BackgroundTask；读回写消息。
    conv = client.get(f"/api/conversations/{conv_id}", headers=H).json()
    assistant = [m for m in conv.get("messages", []) if m.get("role") == "assistant"][-1]
    payload = assistant.get("payload") or {}
    region = payload.get("region_dossier_summary")
    assert region is not None, ("async writeback missing region summary", list(payload))
    assert region["source_count"] == 2, region
    ds = payload.get("dossier_summary") or {}
    assert ds.get("region_source_count") == 2, ds
