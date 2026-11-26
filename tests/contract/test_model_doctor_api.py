"""056 一键连接诊断契约：鉴权、四步齐全、双语、失败根因、绝不回显 Key（宪法 VIII）。

mock DNS / mock 网关 / 假 Key，不消耗真实 token。
"""

from __future__ import annotations

import socket

import pytest
from fastapi.testclient import TestClient

from panoptes.platform import modelconfig as mc
from panoptes.platform.app import create_app
from support import H, client, login_admin, platform_settings, settings  # noqa: F401

pytestmark = pytest.mark.contract

URL = "https://gw.example.com/v1"


class _Resp:
    def __init__(self, code, payload=None):
        self.status_code = code
        self.is_redirect = 300 <= code < 400
        self.text = ""
        self._payload = payload

    def json(self):
        if self._payload is None:
            raise ValueError("no json")
        return self._payload


def _dns(monkeypatch, ips):
    def fake(host, port, *a, **k):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 0)) for ip in ips]
    monkeypatch.setattr(socket, "getaddrinfo", fake)


def test_doctor_requires_auth(client):
    r = client.post("/api/model/doctor", headers=H, json={"base_url": URL})
    assert r.status_code == 401


def test_doctor_four_steps_bilingual_no_key_echo(tmp_path, monkeypatch):
    _dns(monkeypatch, ["93.184.216.34"])
    monkeypatch.setattr(mc.requests, "get",
                        lambda *a, **k: _Resp(200, {"data": [{"id": "m1"}]}))
    app = create_app(platform_settings(tmp_path))
    with TestClient(app, raise_server_exceptions=False) as c:
        tok = login_admin(c)["token"]
        r = c.post("/api/model/doctor", headers={**H, "Authorization": f"Bearer {tok}"},
                   json={"base_url": URL, "api_key": "sk-secret-fake", "models": ["m1"]})
        assert r.status_code == 200, r.text
        d = r.json()
        assert [s["id"] for s in d["steps"]] == ["dns", "ssrf", "gateway", "models"]
        assert d["ok"] is True
        assert all(s["zh"] and s["en"] for s in d["steps"])
        assert "sk-secret-fake" not in r.text
    app.state.runner.shutdown()


def test_doctor_blocked_gives_root_cause_not_bare_failure(tmp_path, monkeypatch):
    _dns(monkeypatch, ["198.18.81.127"])
    app = create_app(platform_settings(tmp_path))
    with TestClient(app, raise_server_exceptions=False) as c:
        tok = login_admin(c)["token"]
        r = c.post("/api/model/doctor", headers={**H, "Authorization": f"Bearer {tok}"},
                   json={"base_url": URL, "api_key": "sk-secret-fake"})
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["ok"] is False
        ssrf = next(s for s in d["steps"] if s["id"] == "ssrf")
        assert ssrf["status"] == "fail"
        assert "fake-IP" in ssrf["zh"] and "fake-IP" in ssrf["en"]
        assert ssrf["remedy_zh"] and ssrf["remedy_en"]
        assert "sk-secret-fake" not in r.text
    app.state.runner.shutdown()
