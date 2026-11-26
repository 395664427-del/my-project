"""056 诊断根因化 + 一键连接诊断（dns_verdict / explain_block / diagnose / probe 加法字段）。

全部 mock DNS / mock 网关 / 假 Key：不消耗真实 token、不读真实凭证（宪法 VIII）。
本机 fake-IP DNS 代理环境下，getaddrinfo 逐测试 monkeypatch（同 test_model_access 口径）。
"""

from __future__ import annotations

import socket

import pytest

from panoptes.platform import modelconfig as mc
from panoptes.platform.config import PlatformSettings

pytestmark = pytest.mark.unit

URL = "https://gw.example.com/v1"


def _dns(monkeypatch, ips):
    def fake(host, port, *a, **k):
        if ips is None:
            raise socket.gaierror(8, "nodename nor servname provided")
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 0)) for ip in ips]
    monkeypatch.setattr(socket, "getaddrinfo", fake)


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


def test_dns_verdict_classifies_fake_ip_public_private_nxdomain(monkeypatch):
    _dns(monkeypatch, ["198.18.81.127"])
    assert mc.dns_verdict(URL)["class"] == "reserved_fake_ip"
    _dns(monkeypatch, ["93.184.216.34"])
    assert mc.dns_verdict(URL)["class"] == "public"
    _dns(monkeypatch, ["10.1.2.3"])
    assert mc.dns_verdict(URL)["class"] == "private"
    _dns(monkeypatch, None)
    assert mc.dns_verdict(URL)["class"] == "dns_fail"
    assert mc.dns_verdict("")["class"] == "missing"


def test_explain_block_fake_ip_gives_allowlist_remedy_bilingual(monkeypatch, tmp_path):
    _dns(monkeypatch, ["198.18.81.127"])
    ex = mc.explain_block(URL, PlatformSettings(var_dir=tmp_path))
    assert "fake-IP" in ex["root_cause_zh"] and "fake-IP" in ex["root_cause_en"]
    assert "白名单" in ex["remedy_zh"] and "allowlist" in ex["remedy_en"].lower()


def test_probe_blocked_carries_root_cause_and_remedy(monkeypatch, tmp_path):
    _dns(monkeypatch, ["198.18.81.127"])
    r = mc.probe(URL, "sk-fake", "m1", settings=PlatformSettings(var_dir=tmp_path))
    assert r["ok"] is False and r["error_code"] == "model_url_blocked"
    assert r["root_cause_zh"] and r["root_cause_en"]
    assert r["remedy_zh"] and r["remedy_en"]
    assert r["capabilities"]["supports_thinking"] == "auto"


def test_diagnose_blocked_skips_downstream(monkeypatch, tmp_path):
    _dns(monkeypatch, ["198.18.81.127"])
    d = mc.diagnose(URL, "sk-fake", ["m1"], settings=PlatformSettings(var_dir=tmp_path))
    assert d["ok"] is False
    by = {s["id"]: s for s in d["steps"]}
    assert by["ssrf"]["status"] == "fail"
    assert by["gateway"]["status"] == "skip" and by["models"]["status"] == "skip"
    assert all(s["zh"] and s["en"] for s in d["steps"])


def test_diagnose_ok_and_missing_model_warn(monkeypatch, tmp_path):
    _dns(monkeypatch, ["93.184.216.34"])
    monkeypatch.setenv("PANOPTES_MODEL_URL_ALLOWED_HOSTS", "gw.example.com")
    s = PlatformSettings(var_dir=tmp_path)
    monkeypatch.setattr(mc.requests, "get",
                        lambda *a, **k: _Resp(200, {"data": [{"id": "m1"}, {"id": "m2"}]}))
    d = mc.diagnose(URL, "sk-fake", ["m1"], settings=s)
    assert d["ok"] is True
    assert all(x["status"] == "ok" for x in d["steps"])
    d2 = mc.diagnose(URL, "sk-fake", ["m9"], settings=s)
    by = {x["id"]: x for x in d2["steps"]}
    assert by["models"]["status"] == "warn" and "m9" in by["models"]["zh"]
    assert d2["ok"] is True  # warn 不阻断


def test_diagnose_auth_fail_remedy_and_models_skip(monkeypatch, tmp_path):
    _dns(monkeypatch, ["93.184.216.34"])
    s = PlatformSettings(var_dir=tmp_path)
    monkeypatch.setattr(mc.requests, "get", lambda *a, **k: _Resp(401))
    d = mc.diagnose(URL, "sk-fake", ["m1"], settings=s)
    by = {x["id"]: x for x in d["steps"]}
    assert d["ok"] is False
    assert by["gateway"]["status"] == "fail"
    assert by["gateway"]["remedy_zh"] and by["gateway"]["remedy_en"]
    assert by["models"]["status"] == "skip"


def test_diagnose_unsupported_models_endpoint_is_warn_not_fail(monkeypatch, tmp_path):
    _dns(monkeypatch, ["93.184.216.34"])
    s = PlatformSettings(var_dir=tmp_path)
    monkeypatch.setattr(mc.requests, "get", lambda *a, **k: _Resp(404))
    d = mc.diagnose(URL, "sk-fake", [], settings=s)
    by = {x["id"]: x for x in d["steps"]}
    assert by["gateway"]["status"] == "warn"
    assert by["models"]["status"] == "skip"
    assert d["ok"] is True
