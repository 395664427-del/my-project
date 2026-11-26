"""029 US3：客户版能力目录 HTTP 契约（FR-013/014/019）。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from support import H, client, login_admin, settings  # noqa: F401

pytestmark = pytest.mark.contract

SCHEMA = Path(__file__).resolve().parents[2] / (
    "specs/029-extension-contract/contracts/capability-catalog.schema.json"
)


def test_catalog_requires_auth(client):
    resp = client.get("/api/capabilities/catalog")
    assert resp.status_code in (401, 403)


def test_catalog_matches_contract(client):
    login_admin(client)
    resp = client.get("/api/capabilities/catalog", headers=H)
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["deployment"] == "central"
    assert payload["items"]
    Draft202012Validator(json.loads(SCHEMA.read_text(encoding="utf-8"))).validate(
        {key: payload[key] for key in ("deployment", "generated_at", "items", "coverage")}
    )


def test_catalog_has_no_internal_fields(client):
    login_admin(client)
    payload = client.get("/api/capabilities/catalog", headers=H).json()
    for item in payload["items"]:
        assert "resources" not in item


def test_catalog_rejects_bad_deployment(client):
    login_admin(client)
    resp = client.get("/api/capabilities/catalog?deployment=cloud", headers=H)
    assert resp.status_code == 400


def test_edge_catalog_marks_inapplicable(client):
    login_admin(client)
    payload = client.get("/api/capabilities/catalog?deployment=edge", headers=H).json()
    inapplicable = [i for i in payload["items"] if not i["applicable"]]
    assert inapplicable, "edge 下应当有能力不适用"
    for item in inapplicable:
        assert item["unavailable_reason"]["zh"]
        assert isinstance(item["alternatives"], list)


def test_coverage_endpoint(client):
    login_admin(client)
    resp = client.get("/api/capabilities/coverage", headers=H)
    assert resp.status_code == 200
    cov = resp.json()
    assert cov["measured"] + cov["unknown"] == cov["total"]
