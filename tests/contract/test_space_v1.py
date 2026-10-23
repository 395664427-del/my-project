"""检索空间视图的对外契约（spec 010）。

只验 HTTP 层：鉴权、正文拒绝、缺投影时的显式状态。投影的真实坐标与打分由
`tests/unit/retrieval/test_space.py` 覆盖（测试环境不加载 768 维模型）。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "tests"))
sys.path.insert(0, str(REPO / "src"))

from support import H, client, login_admin, settings  # noqa: E402,F401

pytestmark = pytest.mark.contract


def test_space_view_requires_session(client):
    response = client.get("/api/index/space")
    assert response.status_code == 401


def test_space_view_reports_missing_without_projection(client):
    login_admin(client)
    response = client.get("/api/index/space", headers=H)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "missing"
    assert body["reason"] in {"projection_missing", "index_generation_missing"}
    assert "points" not in body


def test_space_query_rejects_tenant_in_body(client):
    login_admin(client)
    response = client.post(
        "/api/search/space", headers=H,
        json={"tenant_id": "t_other", "modality": "text", "text": "red"},
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "tenant_in_body"


def test_space_query_without_projection_returns_status_not_hits(client):
    login_admin(client)
    response = client.post(
        "/api/search/space", headers=H,
        json={"modality": "text", "text": "红色毛衣女人", "top_k": 5},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] in {"missing", "stale"}
    assert "hits" not in body
