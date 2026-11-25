"""056 一键化契约：探测不落脚、保存→验证→激活三态、缺视觉不假装、跨用户同形 404、旧端点兼容。

mock 网关/假 Key，不消耗真实 token（宪法 VIII）。
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from panoptes.platform import modelconfig as mc
from panoptes.platform import repo
from panoptes.platform.app import create_app
from support import H, login_admin, platform_settings, register_user  # noqa: F401

pytestmark = pytest.mark.contract

URL = "https://gw.example.com/v1"


def _auth(tok):
    return {**H, "Authorization": f"Bearer {tok}"}


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(mc, "validate_endpoint", lambda *a, **k: "")
    app = create_app(platform_settings(tmp_path))
    with TestClient(app, raise_server_exceptions=False) as c:
        yield c, app
    app.state.runner.shutdown()


def _profile_body(**over):
    body = {"name": "gw", "preset": "custom", "base_url": URL,
            "models": ["m-flash", "m-pro"], "fast_model": "m-flash", "strong_model": "m-pro",
            "api_key": "sk-fake"}
    body.update(over)
    return body


def test_available_suggestions_and_no_persist(env, monkeypatch):
    c, app = env

    class _R:
        status_code = 200
        is_redirect = False
        text = ""

        def json(self):
            return {"data": [{"id": "m-flash"}, {"id": "m-pro"}]}

    monkeypatch.setattr(mc.requests, "get", lambda *a, **k: _R())
    tok = login_admin(c)["token"]
    before_p = len(repo.list_model_profiles(app.state.db, "user", ""))
    r = c.get("/api/model/available", headers=_auth(tok),
              params={"base_url": URL, "api_key": "sk-fake"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["suggested_fast"] == "m-flash" and d["suggested_strong"] == "m-pro"
    assert len(repo.list_model_profiles(app.state.db, "user", "")) == before_p  # 探测不落脚


def test_save_test_activate_verified_path(env, monkeypatch):
    c, app = env
    monkeypatch.setattr(mc, "_post_chat",
                        lambda *a, **k: (True, "ok", "", 0.1, False, "auto"))
    tok = login_admin(c)["token"]
    r = c.post("/api/model/profiles", headers=_auth(tok), json=_profile_body())
    assert r.status_code == 201, r.text
    pid = r.json()["profile"]["id"]
    assert r.json()["profile"]["vision_ok"] is False  # 保存未测=未验证
    r = c.post(f"/api/model/profiles/{pid}/test", headers=_auth(tok))
    assert r.status_code == 200, r.text
    assert r.json()["profile"]["vision_ok"] is True
    r = c.post(f"/api/model/profiles/{pid}/activate", headers=_auth(tok))
    assert r.status_code == 200, r.text
    assert r.json()["active_id"] == pid


def test_vision_missing_blocks_activate_honestly(env, monkeypatch):
    c, app = env

    def fake_post(base_url, api_key, model, *, with_image, **kw):
        if with_image:
            return (False, "model_error", "image rejected", 0.1, False, "auto")
        return (True, "text ok", "", 0.1, False, "auto")

    monkeypatch.setattr(mc, "_post_chat", fake_post)
    tok = login_admin(c)["token"]
    pid = c.post("/api/model/profiles", headers=_auth(tok), json=_profile_body()).json()["profile"]["id"]
    r = c.post(f"/api/model/profiles/{pid}/test", headers=_auth(tok))
    assert r.status_code == 200, r.text
    assert r.json()["profile"]["vision_ok"] is False
    r = c.post(f"/api/model/profiles/{pid}/activate", headers=_auth(tok))
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "model_not_verified"


def test_cross_user_profile_same_shape_404(env, monkeypatch):
    c, app = env
    monkeypatch.setattr(mc, "_post_chat", lambda *a, **k: (True, "ok", "", 0.1, False, "auto"))
    tok_a = login_admin(c)["token"]
    pid = c.post("/api/model/profiles", headers=_auth(tok_a), json=_profile_body()).json()["profile"]["id"]
    register_user(c, "onb_other")
    r = c.post("/api/auth/login", headers=H, json={"username": "onb_other", "password": "Passw0rd-123"})
    tok_b = r.json()["token"]
    for method, path in (("post", f"/api/model/profiles/{pid}/test"),
                         ("post", f"/api/model/profiles/{pid}/activate"),
                         ("put", f"/api/model/profiles/{pid}")):
        rr = getattr(c, method)(path, headers=_auth(tok_b), json=_profile_body())
        assert rr.status_code == 404, (path, rr.status_code)


def test_legacy_config_put_still_works(env):
    c, app = env
    tok = login_admin(c)["token"]
    r = c.put("/api/model/config", headers=_auth(tok), json={
        "preset": "custom", "base_url": URL, "models": ["m-flash"],
        "fast_model": "m-flash", "strong_model": "m-flash", "api_key": "sk-fake"})
    assert r.status_code == 200, r.text
    assert r.json()["ok"] is True
