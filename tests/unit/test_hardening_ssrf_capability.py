"""安全收口单测（SSRF 通用闸配套 / 能力协商 contextvar / 口令策略 / 白名单护栏）。

全部离线、零 token、零真实凭证：临时 sqlite + 假 Key + mock 会话。
契约级行为（resolve 四出口拦截 / 冻结调用方能力流通 / 重定向拒绝）在
`tests/contract/test_model_ssrf_gate.py`；这里聚焦纯函数与机制边界。
"""

from __future__ import annotations

import copy
import sys
import threading
from pathlib import Path

import pytest
import requests

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from panoptes.config import RunConfig  # noqa: E402
from panoptes.llm import client as client_mod  # noqa: E402
from panoptes.llm import credentials as cr  # noqa: E402
from panoptes.llm.client import LLMClient  # noqa: E402
from panoptes.llm.credentials import Gateway  # noqa: E402
from panoptes.platform import modelconfig as mc  # noqa: E402
from panoptes.platform import security  # noqa: E402


@pytest.fixture(autouse=True)
def _clean_capability_context():
    cr.clear_gateway_capabilities()
    yield
    cr.clear_gateway_capabilities()


# ---------------------------------------------------------------------------
# C6 口令策略：与前端 auth.js 对齐（≥8 位 + 字母 + 数字）+ 常见弱口令拒绝
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("pw", ["", "x", "1234567", "abcdefg", "Ab1"])
def test_password_too_short(pw):
    assert security.password_problem(pw) == "password_too_short"


@pytest.mark.parametrize("pw", ["abcdefgh", "ABCDEFGH", "abcd-efgh", "12345678", "1234567890", "11111111"])
def test_password_needs_letter_and_digit(pw):
    assert security.password_problem(pw) == "password_needs_letter_digit"


@pytest.mark.parametrize("pw", [
    "password1", "Password1", "PASSWORD123", "passw0rd", "p@ssw0rd",
    "abc12345", "admin123", "qwerty123", "1q2w3e4r", "a12345678",
    "12345678a", "welcome1", "woaini1314",
])
def test_password_common_weak_rejected(pw):
    assert security.password_problem(pw) == "password_too_common"


@pytest.mark.parametrize("pw", ["Passw0rd-123", "Nimei1234", "Ops-Passw0rd", "Brand-New-Pass1", "xK9#mQ2vLp"])
def test_password_strong_accepted(pw):
    assert security.password_problem(pw) == ""


def test_password_problem_message_bilingual():
    for code in ("password_too_short", "password_needs_letter_digit", "password_too_common"):
        zh = security.password_problem_message(code, "zh")
        en = security.password_problem_message(code, "en")
        assert zh and en and zh != en, code
    # 未知码退化为码本身（不静默空串）。
    assert security.password_problem_message("unknown_code", "zh") == "unknown_code"


def test_password_policy_matches_frontend_rule():
    # auth.js:341 的口径：p.length >= 8 && /[A-Za-z]/.test(p) && /\d/.test(p)
    import re
    for pw in ("abcdefgh", "12345678", "Passw0rd-123", "Nimei1234!", "aaaa1111", "短口令1"):
        frontend_ok = len(pw) >= 8 and bool(re.search(r"[A-Za-z]", pw)) and bool(re.search(r"\d", pw))
        backend_ok = security.password_problem(pw) == ""
        if frontend_ok and pw.strip().lower() not in security._WEAK_PASSWORDS:
            assert backend_ok, pw
        if not frontend_ok:
            assert not backend_ok, pw


# ---------------------------------------------------------------------------
# C7 白名单护栏：公共后缀 / 过宽单标签条目拒绝（双语），具体主机名仍合法
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("bad", [
    "com", "COM", "net", "org", "cn", "io", "dev", "app",
    "internal", "local", "lan", "intranet", "corp", "test", "invalid",
    "com.cn", "co.uk", "com.au", "gov.cn", "co.jp",
    "good.invalid,com",  # 混在合法列表里也必须拒绝
])
def test_normalize_rejects_broad_entries(bad):
    with pytest.raises(ValueError) as ei:
        mc.normalize_allowed_hosts(bad)
    msg = str(ei.value)
    assert "过宽" in msg and "too broad" in msg, "双语提示"


@pytest.mark.parametrize("ok,expected", [
    ("gw.example.invalid", "gw.example.invalid"),
    ("intranet-gw", "intranet-gw"),  # 056 既有契约：具体单标签私有主机名仍合法
    ("st8tp3ajl0df3n8b8l8qu.apigateway-cn-beijing.volceapi.com",
     "st8tp3ajl0df3n8b8l8qu.apigateway-cn-beijing.volceapi.com"),
    ("volceapi.com", "volceapi.com"),  # 可注册域名（非公共后缀）合法
    ("Good.Invalid , SUB.Example.COM ", "good.invalid,sub.example.com"),
])
def test_normalize_specific_hosts_still_ok(ok, expected):
    assert mc.normalize_allowed_hosts(ok) == expected


# ---------------------------------------------------------------------------
# B4 contextvar 机制：base_url 守卫 / 用后即清 / 线程隔离
# ---------------------------------------------------------------------------
def test_contextvar_consume_requires_base_url_match():
    cr.set_gateway_capabilities("https://a.invalid/v1", {"supports_thinking": "no"})
    assert cr.consume_gateway_capabilities("https://b.invalid/v1") == {}
    # 不匹配不消费：正确的 Gateway 随后仍能取走。
    assert cr.consume_gateway_capabilities("https://a.invalid/v1") == {"supports_thinking": "no"}
    # 用后即清。
    assert cr.consume_gateway_capabilities("https://a.invalid/v1") == {}


def test_contextvar_trailing_slash_guard():
    cr.set_gateway_capabilities("https://a.invalid/v1/", {"supports_thinking": "yes"})
    assert cr.consume_gateway_capabilities("https://a.invalid/v1") == {"supports_thinking": "yes"}


def test_contextvar_empty_publish_clears():
    cr.set_gateway_capabilities("https://a.invalid/v1", {"supports_thinking": "no"})
    cr.set_gateway_capabilities("https://a.invalid/v1", {})
    assert cr.consume_gateway_capabilities("https://a.invalid/v1") == {}


def test_contextvar_thread_isolation():
    cr.set_gateway_capabilities("https://a.invalid/v1", {"supports_thinking": "no"})
    seen: list[dict] = []

    def worker():
        # 新线程不继承发布方上下文：不得串走主线程的能力。
        seen.append(cr.consume_gateway_capabilities("https://a.invalid/v1"))

    t = threading.Thread(target=worker)
    t.start()
    t.join()
    assert seen == [{}]
    # 主线程的发布仍在（未被工作线程消费）。
    assert cr.consume_gateway_capabilities("https://a.invalid/v1") == {"supports_thinking": "no"}


def test_gateway_default_capabilities_empty_and_repr_masks():
    gw = Gateway(base_url="https://a.invalid/v1", api_key="sk-example-fake-AAAA1234")
    assert gw.capabilities == {}
    assert "sk-example-fake" not in repr(gw)


def test_gateway_explicit_capabilities_win_over_contextvar():
    cr.set_gateway_capabilities("https://a.invalid/v1", {"supports_thinking": "no"})
    gw = Gateway(base_url="https://a.invalid/v1", api_key="k",
                 capabilities={"supports_thinking": "yes"})
    assert gw.capabilities == {"supports_thinking": "yes"}
    # 显式传参不消费 contextvar（它不属于本次发布）。
    assert cr.consume_gateway_capabilities("https://a.invalid/v1") == {"supports_thinking": "no"}


def test_gateway_identity_ignores_capabilities():
    a = Gateway(base_url="https://a.invalid/v1", api_key="k", source="s")
    b = Gateway(base_url="https://a.invalid/v1", api_key="k", source="s",
                capabilities={"supports_thinking": "no"})
    assert a == b and hash(a) == hash(b), "网关身份仍由 base_url/api_key/source 决定"


def test_env_capabilities_parsing(monkeypatch):
    monkeypatch.setenv("PANOPTES_GATEWAY_CAPABILITIES", '{"supports_thinking":"no","supports_reasoning_effort":true}')
    assert cr._env_capabilities() == {"supports_thinking": "no", "supports_reasoning_effort": True}
    monkeypatch.setenv("PANOPTES_GATEWAY_CAPABILITIES", "not-json")
    assert cr._env_capabilities() == {}
    monkeypatch.setenv("PANOPTES_GATEWAY_CAPABILITIES", '{"supports_thinking":"bogus"}')
    assert cr._env_capabilities() == {"supports_thinking": "auto", "supports_reasoning_effort": False}
    monkeypatch.delenv("PANOPTES_GATEWAY_CAPABILITIES")
    assert cr._env_capabilities() == {}


# ---------------------------------------------------------------------------
# Resolved.child_env：能力先验（非凭证）进子进程环境
# ---------------------------------------------------------------------------
def test_child_env_carries_capabilities_only_when_present():
    r = mc.Resolved(source="user", base_url="https://a.invalid/v1", api_key="k")
    env = r.child_env()
    assert set(env) == {"PANOPTES_GATEWAY_BASE_URL", "PANOPTES_GATEWAY_API_KEY"}
    r.capabilities = {"supports_thinking": "no", "supports_reasoning_effort": False}
    env = r.child_env()
    assert "PANOPTES_GATEWAY_CAPABILITIES" in env
    import json
    assert json.loads(env["PANOPTES_GATEWAY_CAPABILITIES"])["supports_thinking"] == "no"
    assert mc.Resolved(source="none").child_env() == {}


# ---------------------------------------------------------------------------
# A2 重定向拒绝：不跟随 / 不重试 / 诚实归因 / 脱敏 / 双语
# ---------------------------------------------------------------------------
class FakeResp:
    def __init__(self, status_code=200, payload=None, text=""):
        self.status_code = status_code
        self._payload = payload if payload is not None else {}
        self.text = text

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise AssertionError("3xx/4xx 应在 raise_for_status 之前分流")


class FakeSession:
    def __init__(self, script):
        self.script = list(script)
        self.bodies = []
        self.urls = []

    def post(self, url, json=None, headers=None, timeout=None):  # noqa: A002
        self.urls.append(url)
        self.bodies.append(copy.deepcopy(json))
        return self.script.pop(0) if self.script else FakeResp(500)


def _client(script):
    c = LLMClient(Gateway(base_url="https://gw.invalid/v1", api_key="sk-example-fake"),
                  RunConfig(max_retries=3))
    s = FakeSession(script)
    c._session = s
    return c, s


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
def test_redirect_refused_not_followed_not_retried(status):
    c, s = _client([FakeResp(status, text="moved"), FakeResp(200, {"choices": [{"message": {"content": "ok"}}]})])
    r = c.call_vision(["AAAA"], "描述", model="m")
    assert not r.ok, "重定向不得静默成功"
    assert "redirect_blocked" in r.error
    assert f"HTTP {status}" in r.error
    assert r.attempts == 1 and len(s.bodies) == 1, "不跟随、不盲重试"
    assert "不跟随" in r.error and "does not follow" in r.error, "双语归因"


def test_redirect_error_redacts_gateway_words():
    secret = "sk-example-fake-AAAA1234BBBB"
    c, _ = _client([FakeResp(302, text=f"go to internal {secret}")])
    r = c.call_text([{"role": "user", "content": "hi"}], model="m")
    assert not r.ok and secret not in r.error


def test_no_redirect_session_forces_allow_redirects(monkeypatch):
    captured = {}

    def fake_request(self, method, url, **kwargs):
        captured.update(kwargs)
        return "sentinel"

    monkeypatch.setattr(requests.Session, "request", fake_request)
    s = client_mod._NoRedirectSession()
    s.post("https://gw.invalid/v1/chat/completions", json={})
    assert captured["allow_redirects"] is False
    # 即便调用方显式要求跟随，也强制拒绝（SSRF 纪律不可被参数放宽）。
    s.post("https://gw.invalid/v1/chat/completions", json={}, allow_redirects=True)
    assert captured["allow_redirects"] is False


# ---------------------------------------------------------------------------
# B4 LLMClient：capabilities=None 时读 gateway.capabilities；显式传参最优先
# ---------------------------------------------------------------------------
def test_client_reads_gateway_capabilities_when_param_none():
    gw = Gateway(base_url="https://gw.invalid/v1", api_key="k",
                 capabilities={"supports_thinking": "no"})
    c = LLMClient(gw, RunConfig(max_retries=0))
    assert c.capabilities["supports_thinking"] == "no"
    s = FakeSession([FakeResp(200, {"choices": [{"message": {"content": "红色"}}]})])
    c._session = s
    c.call_vision(["AAAA"], "描述", model="m")
    assert "thinking" not in s.bodies[0], "no → 永不发 thinking（冻结调用方零改动受益）"


def test_client_explicit_capabilities_override_gateway():
    gw = Gateway(base_url="https://gw.invalid/v1", api_key="k",
                 capabilities={"supports_thinking": "no"})
    c = LLMClient(gw, RunConfig(max_retries=0), capabilities={"supports_thinking": "yes"})
    assert c.capabilities["supports_thinking"] == "yes"


def test_client_empty_gateway_capabilities_is_auto():
    c = LLMClient(Gateway(base_url="https://gw.invalid/v1", api_key="k"), RunConfig())
    assert c.capabilities == {"supports_thinking": "auto", "supports_reasoning_effort": False}
