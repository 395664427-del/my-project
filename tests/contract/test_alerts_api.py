"""011 契约：预警形状、状态转换、反馈与通知脱敏。"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from support import H, client, login_admin, settings  # noqa: F401

pytestmark = pytest.mark.contract


def _admin_ids(app) -> tuple[str, str]:
    row = app.state.db.one(
        "SELECT tenant_id, id FROM users WHERE username = ?", ("jamespang",))
    data = dict(row)
    return data["tenant_id"], data["id"]


def _make_alert(client: TestClient, **overrides) -> dict:
    from panoptes.platform import alerts

    tenant_id, user_id = _admin_ids(client.app)
    values = {
        "tenant_id": tenant_id, "user_id": user_id,
        "risk_type": "collision", "severity": "high",
        "recommendation_zh": "建议人工复核证据帧与测量值。",
        "recommendation_en": "Review evidence frames and measurements.",
        "pack_id": "traffic", "task_id": "task_1", "event_id": "ev1",
        "confidence": 0.4,
    }
    values.update(overrides)
    return alerts.create_alert(client.app.state.db, **values)


def test_alert_shape_and_review_queue(client: TestClient) -> None:
    login_admin(client)
    alert = _make_alert(client)
    r = client.get("/api/alerts?review=1", headers=H)
    assert r.status_code == 200
    items = r.json()["alerts"]
    assert any(a["alert_id"] == alert["alert_id"] for a in items)
    one = client.get(f"/api/alerts/{alert['alert_id']}", headers=H)
    assert one.status_code == 200
    payload = one.json()["alert"]
    assert payload["recommendation"]["zh"] and payload["recommendation"]["en"]
    assert payload["review_required"] is True
    assert payload["status"] == "open"


def test_alert_transitions_are_whitelisted(client: TestClient) -> None:
    login_admin(client)
    alert = _make_alert(client)
    r = client.post(f"/api/alerts/{alert['alert_id']}/transition", headers=H,
                    json={"status": "acknowledged", "note": "taken"})
    assert r.status_code == 200
    assert r.json()["alert"]["status"] == "acknowledged"
    r = client.post(f"/api/alerts/{alert['alert_id']}/transition", headers=H,
                    json={"status": "open"})
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "invalid_input"


def test_feedback_and_notification_redaction(client: TestClient) -> None:
    login_admin(client)
    alert = _make_alert(client)
    r = client.post(f"/api/alerts/{alert['alert_id']}/feedback", headers=H,
                    json={"verdict": "false_positive", "note": "test"})
    assert r.status_code == 201
    r = client.post(f"/api/alerts/{alert['alert_id']}/notify", headers=H,
                    json={"channel": "web", "target": ""})
    assert r.status_code == 200
    notification = r.json()["notification"]
    assert notification["status"] == "delivered"
    text = str(notification)
    assert "api_key" not in text and "secret" not in text


def test_alert_requires_bilingual_recommendation(client: TestClient) -> None:
    from panoptes.platform import alerts

    tenant_id, user_id = _admin_ids(client.app)
    with pytest.raises(alerts.AlertError) as exc:
        alerts.create_alert(
            client.app.state.db, tenant_id=tenant_id, user_id=user_id,
            risk_type="collision", severity="high",
            recommendation_zh="只有中文", recommendation_en="")
    assert exc.value.code == "bilingual_missing"
