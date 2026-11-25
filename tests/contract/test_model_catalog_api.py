"""契约：具体模型目录 API + 聊天 model 覆盖 + 档案自动快/强 + 元数据管理覆盖。

全部 mock 网关 / 临时 sqlite / 假 Key，不消耗真实 token（宪法 VIII）。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO / "tests"))

from support import H, client, login_admin, settings  # noqa: F401,E402
from panoptes.platform import modelconfig as mc  # noqa: E402

pytestmark = pytest.mark.contract

GW = "https://1.1.1.1/v1"  # 公网 IP 字面量：本机 DNS 会把未知域名 fake-IP 到保留网段


@pytest.fixture()
def admin(client: TestClient):
    login_admin(client)
    return client


def _fake_gateway(monkeypatch, models=("qwen4-max", "hy4", "hy4-flash")):
    monkeypatch.setattr(mc, "list_models",
                        lambda *a, **k: {"ok": True, "supported": True,
                                         "models": list(models), "note": ""})


def test_catalog_requires_auth(client: TestClient):
    r = client.get("/api/model/catalog", headers=H)
    assert r.status_code == 401


def test_catalog_empty_when_unconfigured(admin: TestClient):
    r = admin.get("/api/model/catalog", headers=H)
    assert r.status_code == 200
    assert r.json()["entries"] == []


def test_profile_save_autofills_fast_and_strong(admin: TestClient):
    # 只给 URL+Key+模型列表（模拟前端自动拉取后的保存）：快/强不再要求手工指定
    r = admin.post("/api/model/profiles?scope=system", headers=H, json={
        "scope": "system", "preset": "custom", "name": "自动配置网关",
        "base_url": GW, "api_key": "sk-test-0000", "models": ["qwen4-max", "hy4"],
    })
    assert r.status_code == 201, r.text
    p = r.json()["profile"]
    assert p["fast_model"] == "qwen4-max"
    assert p["strong_model"] == "qwen4-max"


def test_catalog_entries_and_admin_meta_override(admin: TestClient, monkeypatch):
    _fake_gateway(monkeypatch)
    r = admin.post("/api/model/profiles?scope=system", headers=H, json={
        "scope": "system", "preset": "custom", "name": "目录网关",
        "base_url": GW, "api_key": "sk-test-0000", "models": ["qwen4-max"],
    })
    assert r.status_code == 201, r.text
    r = admin.get("/api/model/catalog", headers=H)
    assert r.status_code == 200
    entries = r.json()["entries"]
    ids = [e["id"] for e in entries]
    assert "qwen4-max" in ids and "hy4-flash" in ids  # 实时列表为准
    qwen = next(e for e in entries if e["id"] == "qwen4-max")
    assert qwen["label_zh"] and qwen["label_en"]  # 双语显示名
    assert qwen["profile_id"]

    # 管理覆盖元数据（数据驱动，不改代码）
    r = admin.patch("/api/admin/settings", headers=H, json={
        "model_catalog_meta": '{"qwen4-max": {"label_zh": "自定义显示名", "label_en": "Custom label"}}'})
    assert r.status_code in (200, 201), r.text
    r = admin.get("/api/model/catalog", headers=H)
    qwen = next(e for e in r.json()["entries"] if e["id"] == "qwen4-max")
    assert qwen["label_zh"] == "自定义显示名"
    assert qwen["label_en"] == "Custom label"


def test_admin_meta_override_rejects_non_object(admin: TestClient):
    r = admin.patch("/api/admin/settings", headers=H, json={"model_catalog_meta": "[1,2,3]"})
    assert r.status_code == 422


def test_available_models_with_profile_id(admin: TestClient, monkeypatch):
    _fake_gateway(monkeypatch, models=("hy4",))
    r = admin.post("/api/model/profiles?scope=system", headers=H, json={
        "scope": "system", "preset": "custom", "name": "拉取网关",
        "base_url": GW, "api_key": "sk-test-0000", "models": ["hy4"],
    })
    pid = r.json()["profile"]["id"]
    # 编辑留空 Key：用档案已存密钥拉取（profile_id 鉴权同档案读写）
    r = admin.get(f"/api/model/available?profile_id={pid}", headers=H)
    assert r.status_code == 200
    assert r.json()["models"] == ["hy4"]


def test_chat_rejects_malformed_model_override(admin: TestClient):
    r = admin.post("/api/agent/chat", headers=H, json={"text": "你好", "model": "bad model"})
    assert r.status_code == 422


def test_chat_accepts_concrete_model_override(admin: TestClient):
    r = admin.post("/api/agent/chat", headers=H, json={"text": "你好", "model": "qwen4-max"})
    assert r.status_code in (200, 201), r.text
