"""API Key v1 契约（US3）：一次性展示、元数据、统一 401、双桶限流。"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "tests"))
sys.path.insert(0, str(REPO / "src"))

from support import H, client, login_admin, settings  # noqa: E402,F401

pytestmark = pytest.mark.contract


def _issue(client, **body) -> dict:
    login_admin(client)
    r = client.post("/api/keys", headers=H, json=body or {"label": "t"})
    assert r.status_code == 201, r.text
    return r.json()


def test_full_key_only_once_and_metadata(client):
    issued = _issue(client, label="A", rate_limit_per_min=30)
    full = issued["key"]
    assert full.startswith("pk_")
    listed = client.get("/api/keys", headers=H).json()["keys"]
    assert listed[0]["prefix"] == full[:11]
    assert full not in str(listed)
    for field in ("rate_limit_per_min", "last_used_at", "revoked_at", "calls"):
        assert field in listed[0]
    assert listed[0]["rate_limit_per_min"] == 30


def test_revoke_is_idempotent_and_401_is_indistinguishable(client):
    issued = _issue(client, label="B")
    full, key_id = issued["key"], issued["api_key"]["id"]
    assert client.delete(f"/api/keys/{key_id}", headers=H).status_code == 200
    again = client.delete(f"/api/keys/{key_id}", headers=H)
    assert again.status_code == 200
    revoked = client.get("/api/tasks", headers={"Authorization": f"Bearer {full}"})
    bogus = client.get("/api/tasks", headers={"Authorization": "Bearer pk_" + "z" * 40})
    assert revoked.status_code == bogus.status_code == 401
    assert revoked.json()["error"]["code"] == bogus.json()["error"]["code"]
    assert revoked.json()["error"]["message"] == bogus.json()["error"]["message"]


def test_key_bucket_rate_limit_returns_retry_after(client):
    issued = _issue(client, label="C", rate_limit_per_min=1)
    # 把 burst 调到 1，第二次请求必然超限（默认 burst 10 会掩盖单桶测试）
    client.app.state.settings.rate_limit_burst = 1
    headers = {"Authorization": f"Bearer {issued['key']}"}
    first = client.get("/api/v1/tasks", headers=headers)
    assert first.status_code == 200
    second = client.get("/api/v1/tasks", headers=headers)
    assert second.status_code == 429
    assert second.headers.get("Retry-After")
    assert second.json()["error"]["code"] == "rate_limited"
