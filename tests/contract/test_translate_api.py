"""运行时翻译 API 契约（`/api/translate` + `/api/translate/capabilities`）。

只验证**接口口径**，不联网、不调用模型：
- 能力清单如实声明（含"译文是机器翻译"的双语说明）；
- 同语种明确 skipped，不假装翻译过；
- 超长、未知提供方、关闭开关都有稳定错误码；
- 翻译关闭时不静默降级。
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from support import H, client, login_admin, settings  # noqa: F401

pytestmark = pytest.mark.contract


def test_capabilities_declares_machine_translation(client: TestClient) -> None:
    login_admin(client)
    r = client.get("/api/translate/capabilities", headers=H)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["enabled"] is True
    assert "gateway" in body["providers"]
    assert body["max_text_chars"] > 0
    assert body["recipe"]
    # 必须显式说明"译文是机器翻译，可切回原文"
    assert "机器翻译" in body["note_zh"]
    assert "machine-generated" in body["note_en"]


def test_same_language_is_skipped_not_translated(client: TestClient) -> None:
    login_admin(client)
    r = client.post("/api/translate", headers=H, json={
        "text": "这是一段中文", "target_language": "zh",
    })
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["skipped"] is True
    assert body["reason"] == "same_language"
    assert body["text"] == "这是一段中文"
    assert body["cached"] is False


def test_text_limit_rejected(client: TestClient) -> None:
    login_admin(client)
    cap = client.get("/api/translate/capabilities", headers=H).json()["max_text_chars"]
    r = client.post("/api/translate", headers=H, json={
        "text": "x" * (cap + 1), "target_language": "en",
    })
    assert r.status_code == 422, r.text
    assert r.json()["error"]["code"] == "translation_text_limit"


def test_unknown_provider_rejected(client: TestClient) -> None:
    login_admin(client)
    r = client.post("/api/translate", headers=H, json={
        "text": "你好", "target_language": "en", "provider": "nope",
    })
    assert r.status_code == 422, r.text
    assert r.json()["error"]["code"] == "translation_unknown_provider"


def test_disabled_deployment_returns_503(client: TestClient, monkeypatch) -> None:
    login_admin(client)
    app_settings = client.app.state.settings
    monkeypatch.setattr(app_settings, "translation_enabled", False, raising=False)
    r = client.post("/api/translate", headers=H, json={
        "text": "你好", "target_language": "en",
    })
    assert r.status_code == 503, r.text
    assert r.json()["error"]["code"] == "translation_disabled"


def test_requires_auth(client: TestClient) -> None:
    r = client.post("/api/translate", headers=H, json={
        "text": "你好", "target_language": "en",
    })
    assert r.status_code in (401, 403), r.text
