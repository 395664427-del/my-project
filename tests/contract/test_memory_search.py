"""T104 只读端点：/api/agent/memory/search（租户隔离 + 缺 embedder 降级）。"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from support import H, client, login_admin, register_user, settings  # noqa: F401

pytestmark = pytest.mark.contract


def _seed(db) -> tuple[str, str]:
    row = db.one("SELECT id, tenant_id FROM users WHERE username = ?", ("jamespang",))
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO memory_summaries (summary_id, tenant_id, user_id, video_id,"
            " task_id, kind, t_start, t_end, content_zh, content_en, evidence_ids_json,"
            " method_json, version, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            ("sum_api", row["tenant_id"], row["id"], "v1", "task_1", "timeline",
             0.0, 2.0, "白衣人离开画面", "a person in white leaves", '["obs_1"]',
             "{}", "v1", "now"))
    return row["tenant_id"], row["id"]


def test_memory_search_returns_hits_with_reason(client: TestClient) -> None:
    login_admin(client)
    _seed(client.app.state.db)
    r = client.get("/api/agent/memory/search", headers=H,
                   params={"q": "白衣人", "kinds": "timeline"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["available"] is True and body["count"] == 1
    assert body["results"][0]["kind"] == "timeline"
    assert body["results"][0]["reason_zh"]
    # 每次调用都会尝试 embedder；不可用时必须显式降级而不是假称语义。
    if body["semantic_used"] is False:
        assert body["degraded"]["reason_code"] == "lexical_only"


def test_memory_search_is_user_isolated(client: TestClient) -> None:
    login_admin(client)
    _seed(client.app.state.db)
    register_user(client, "memory_bob")
    r = client.get("/api/agent/memory/search", headers=H,
                   params={"q": "白衣人", "kinds": "timeline"})
    assert r.status_code == 200
    assert r.json()["count"] == 0
