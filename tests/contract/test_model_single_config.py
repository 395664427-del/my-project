"""一套共享配置契约（2026-11-26 收敛，镜像形态）：allow_user_config=0 时
管理员配一套系统档案（URL+Key+自动模型列表），全员 resolve 到它；普通用户
不能自配、不能触碰 system 作用域，只能读生效状态。未配置时诚实 none。

mock 网关/假 Key，不消耗真实 token（宪法 VIII）。后端机制不变，本文件钉住
的是「单配置模式」的产品行为；前端 models.js 依 presets.allow_user_config
开关切换单卡片形态（管理员写 scope=system，普通用户只读）。
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from panoptes.platform import modelconfig as mc
from panoptes.platform.app import create_app
from support import H, login_admin, platform_settings, register_user  # noqa: F401

pytestmark = pytest.mark.contract

URL = "https://gw.example.com/v1"


def _auth(tok):
    return {**H, "Authorization": f"Bearer {tok}"}


def _member_token(c, name):
    register_user(c, name)
    r = c.post("/api/auth/login", headers=H, json={"username": name, "password": "Passw0rd-123"})
    assert r.status_code == 200, r.text
    return r.json()["token"]


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(mc, "validate_endpoint", lambda *a, **k: "")
    monkeypatch.setattr(mc, "_post_chat", lambda *a, **k: (True, "ok", "", 0.1, False, "auto"))
    app = create_app(platform_settings(tmp_path, allow_user_config=False, allow_local_gateway=False))
    with TestClient(app, raise_server_exceptions=False) as c:
        yield c, app
    app.state.runner.shutdown()


def _body(**over):
    body = {"name": "shared", "preset": "custom", "base_url": URL,
            "models": ["m-flash", "m-pro"], "fast_model": "m-flash", "strong_model": "m-pro",
            "api_key": "sk-fake", "scope": "system"}
    body.update(over)
    return body


def test_presets_payload_carries_single_mode_switch(env):
    """前端单卡片形态的唯一开关来自服务端策略，不在前端推断。"""
    c, _app = env
    tok = login_admin(c)["token"]
    d = c.get("/api/model/presets", headers=_auth(tok)).json()
    assert d["allow_user_config"] is False


def test_admin_sets_one_shared_config_everyone_resolves(env):
    c, app = env
    tok = login_admin(c)["token"]
    r = c.post("/api/model/profiles", headers=_auth(tok), json=_body())
    assert r.status_code == 201, r.text
    pid = r.json()["profile"]["id"]
    assert r.json()["profile"]["scope"] == "system"
    assert r.json()["profile"]["vision_ok"] is False  # 保存未测=未验证
    tr = c.post(f"/api/model/profiles/{pid}/test", headers=_auth(tok))
    assert tr.status_code == 200 and tr.json()["profile"]["vision_ok"] is True
    assert c.post(f"/api/model/profiles/{pid}/activate", headers=_auth(tok)).status_code == 200

    tok_m = _member_token(c, "single_member")
    # 普通用户自配被拒（单配置模式）
    assert c.post("/api/model/profiles", headers=_auth(tok_m),
                  json=_body(scope="user")).status_code == 403
    # 但全员 resolve 到管理员配的那一套；密钥永不回显
    cfg = c.get("/api/model/config", headers=_auth(tok_m)).json()
    assert cfg["source"] == "system"
    assert cfg["effective"]["base_url"] == URL
    assert cfg["effective"]["fast_model"] == "m-flash"
    assert "api_key" not in cfg["effective"]
    # 会话能力面：普通用户也看到 allow_user_config=False 与已验证可分析
    sess = c.get("/api/auth/session", headers=_auth(tok_m)).json()
    assert sess["capabilities"]["allow_user_config"] is False
    assert sess["capabilities"]["can_submit_analyze"] is True


def test_member_cannot_touch_system_scope(env):
    c, _app = env
    tok_m = _member_token(c, "single_member2")
    assert c.post("/api/model/profiles", headers=_auth(tok_m), json=_body()).status_code == 404
    assert c.get("/api/model/profiles?scope=system", headers=_auth(tok_m)).status_code == 404


def test_unconfigured_single_mode_is_honest_none(env):
    c, _app = env
    tok_m = _member_token(c, "single_member3")
    cfg = c.get("/api/model/config", headers=_auth(tok_m)).json()
    assert cfg["source"] == "none"
    sess = c.get("/api/auth/session", headers=_auth(tok_m)).json()
    assert sess["capabilities"]["can_submit_analyze"] is False


def test_chat_catalog_lists_the_one_shared_gateway(env, monkeypatch):
    """聊天模型选择器：单配置模式下普通用户只看到这一套网关的实时模型清单。"""
    c, _app = env
    tok = login_admin(c)["token"]
    pid = c.post("/api/model/profiles", headers=_auth(tok), json=_body()).json()["profile"]["id"]
    c.post(f"/api/model/profiles/{pid}/test", headers=_auth(tok))
    c.post(f"/api/model/profiles/{pid}/activate", headers=_auth(tok))

    class _R:
        status_code = 200
        is_redirect = False
        text = ""

        def json(self):
            return {"data": [{"id": "m-flash"}, {"id": "m-pro"}]}

    monkeypatch.setattr(mc.requests, "get", lambda *a, **k: _R())
    tok_m = _member_token(c, "single_member4")
    d = c.get("/api/model/catalog", headers=_auth(tok_m)).json()
    assert {e["id"] for e in d["entries"]} == {"m-flash", "m-pro"}
    assert all(e["profile_id"] == pid and e["verified"] for e in d["entries"])
    assert all(e["source"] == "gateway" for e in d["entries"])
