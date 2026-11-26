"""011 契约：A1 检索回答的形状、范围与不可用/无结果区分。"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from support import H, client, login_admin, settings  # noqa: F401

pytestmark = pytest.mark.contract


def test_a1_answer_contract(client: TestClient) -> None:
    login_admin(client)
    r = client.post("/api/agent/chat", headers=H, json={"text": "找白色面包车"})
    assert r.status_code == 201, r.text
    result = r.json()["result"]
    assert result["ladder"]["level"] == "A1"
    assert result["task_id"] == ""
    answer = result["answer"]
    assert answer["level"] == "A1"
    assert isinstance(answer["citations"], list)
    assert answer["evidence_coverage"]["level"] == "A1"
    assert "searched_scope" in answer["evidence_coverage"]
    assert result["status"] in ("answered", "degraded")
    assert isinstance(result.get("routings"), list)


def test_retrieval_scope_is_visible_in_answer(client: TestClient) -> None:
    login_admin(client)
    r = client.post("/api/agent/chat", headers=H, json={
        "text": "找白色面包车",
        "video_ids": [],
        "context": {"time_range": {"start_s": 0, "end_s": 10}},
    })
    result = r.json()["result"]
    coverage = result["answer"]["evidence_coverage"]
    assert coverage["level"] == "A1"
    assert coverage["searched_scope"] is not None
