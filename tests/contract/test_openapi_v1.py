"""v1 别名、版本头与 OpenAPI 覆盖（FR-040/041，SC-014）。"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "tests"))
sys.path.insert(0, str(REPO / "src"))

from support import H, client, login_admin, settings  # noqa: E402,F401

pytestmark = pytest.mark.contract


def test_v1_alias_serves_same_handler(client):
    r = client.get("/api/v1/health/live")
    assert r.status_code == 200
    assert r.headers.get("X-Panoptes-Api-Version") == "1"
    assert r.json()["ok"] is True
    plain = client.get("/api/health/live")
    assert plain.status_code == 200
    assert plain.headers.get("X-Panoptes-Api-Version") == "1"


def test_v1_unknown_route_returns_unified_error(client):
    r = client.get("/api/v1/nope")
    assert r.status_code == 404
    body = r.json()
    assert body["error"]["request_id"]
    assert "lang" in body["error"]


def test_openapi_documents_paths_and_aliases(client):
    spec = client.get("/api/openapi.json").json()
    for path in ("/api/auth/login", "/api/tasks", "/api/tasks/{task_id}/progress",
                 "/api/usage", "/api/tasks/{task_id}/media-token",
                 "/api/health/live", "/api/health/ready"):
        assert path in spec["paths"], f"OpenAPI 未覆盖 {path}"
    assert "/api" in spec["x-panoptes-api-aliases"]
    assert "/api/v1" in spec["x-panoptes-api-aliases"]
    assert any(s["url"] == "/api/v1" for s in spec["servers"])


def test_v1_requires_auth_with_same_error_shape(client):
    r = client.get("/api/v1/tasks")
    assert r.status_code == 401
    body = r.json()
    assert body["error"]["code"] == "unauthenticated"
    assert body["error"]["request_id"] == r.headers["X-Request-Id"]
