"""043 T149 unified Provider manifest API and tenant-isolation contracts."""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from panoptes.platform.capabilities_api import mount_capabilities_api
from panoptes.providers.manifest import ProviderCapability
from unit.session.test_extension_catalog import _catalog, _register

OWNER = {"tenant_id": "tenant_ext", "user_id": "user_ext"}


class _ApiError(Exception):
    def __init__(self, code, status=400, lang="zh", **details):
        self.code, self.status, self.lang, self.details = code, status, lang, details


def _client():
    app = FastAPI()
    principal = SimpleNamespace(**OWNER)
    app.state.test_principal = principal
    catalog = _catalog()
    projected, _ = _register(catalog, ProviderCapability.INTERACTION_MEASUREMENT, "prv_api_pair")

    def lang_of(request, _principal):
        return request.headers.get("x-lang", "zh")

    def lang_response(request, payload, _principal):
        return payload

    def principal_of(request):
        return app.state.test_principal

    @app.exception_handler(_ApiError)
    async def handle(request, exc):
        return JSONResponse(
            {
                "error": {
                    "code": exc.code,
                    "message": {"zh": "资源不存在", "en": "Resource not found"},
                    "request_id": "req_same",
                    "lang": exc.lang,
                }
            },
            status_code=exc.status,
        )

    mount_capabilities_api(
        app,
        principal_of=principal_of,
        lang_response=lang_response,
        lang_of=lang_of,
        api_error=_ApiError,
        directory_factory=lambda _principal, _app: catalog,
    )
    return TestClient(app), projected


def test_manifest_and_catalog_are_same_typed_projection_with_bilingual_cards() -> None:
    client, projected = _client()
    listed = client.get("/api/capability-providers")
    assert listed.status_code == 200
    assert any(item["capability_id"] == projected["capability_id"] for item in listed.json()["items"])
    response = client.get(f"/api/capability-providers/{projected['capability_id']}/manifest")
    assert response.status_code == 200
    payload = response.json()
    assert payload["capability_id"] == projected["capability_id"]
    assert payload["tool_card"] == projected["tool_card"]
    assert payload["session_projection"]["typed_schema"] == projected["typed_schema"]
    text = response.text
    assert "静态接触" in text
    assert "Static contact" in text
    assert "sk-test" not in text and '"api_key":' not in text


def test_unknown_cross_owner_and_missing_manifest_have_identical_404() -> None:
    client, projected = _client()
    missing = client.get("/api/capability-providers/missing/manifest")
    other = client.get(f"/api/capability-providers/{projected['capability_id']}/manifest")
    assert other.status_code == 200
    other_app = client.app
    other_app.state.test_principal = SimpleNamespace(tenant_id="tenant_other", user_id="user_other")
    cross = client.get(f"/api/capability-providers/{projected['capability_id']}/manifest")
    assert cross.status_code == missing.status_code == 404
    assert cross.json() == missing.json()


def test_projection_isolation_does_not_leak_manifest_mutations() -> None:
    client, projected = _client()
    first = client.get(f"/api/capability-providers/{projected['capability_id']}/manifest").json()
    first["tool_card"]["name"] = "tampered"
    second = client.get(f"/api/capability-providers/{projected['capability_id']}/manifest").json()
    assert second["tool_card"]["name"] != "tampered"
