"""SSRF 通用闸 + 能力协商生产闭环的契约测试（安全收口批）。

覆盖任务书要求：
- **聊天路径经 resolve 的 SSRF 拦截**：构造 base_url=http://169.254.169.254 的档案
  → resolve 返回 source="none"（双语原因），冻结调用方模式（core.py:351 的
  `Gateway(base_url=resolved.base_url, …)` + 不传 capabilities 的 LLMClient）零改动受益；
- resolve 的**四个可用出口**（显式档案/用户默认/系统默认/本机网关）全部被闸覆盖；
- **重定向拒绝**：公网端点 302 → redirect_blocked，不跟随、不静默成功；
- 能力流通 resolve→Gateway→LLMClient（含 base_url 守卫 / 用后即清 / worker 环境注入）。

全部 mock 网关 / 临时 sqlite / 假 Key，不消耗真实 token、不读真实凭证（宪法 VIII）。
"""

from __future__ import annotations

import copy
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from panoptes.config import RunConfig  # noqa: E402
from panoptes.llm import credentials as cr  # noqa: E402
from panoptes.llm.client import LLMClient  # noqa: E402
from panoptes.llm.credentials import Gateway  # noqa: E402
from panoptes.platform import modelconfig as mc  # noqa: E402
from panoptes.platform import repo  # noqa: E402
from panoptes.platform.config import PlatformSettings  # noqa: E402
from panoptes.platform.db import Database  # noqa: E402
from panoptes.platform.secrets import SecretBox  # noqa: E402

pytestmark = pytest.mark.contract

FAKE_KEY = "sk-example-fake-AAAA1234"


@pytest.fixture()
def db(tmp_path):
    return Database(tmp_path / "ssrf_gate.db")


@pytest.fixture()
def box(tmp_path):
    return SecretBox(tmp_path / "var" / "secret.key")


@pytest.fixture()
def settings(tmp_path):
    # 生产纪律：https-only / 拒私网环回 / 白名单 env 引导为空；
    # 关本机网关出口，避免测试触碰宿主真实 CLI 凭证（需要时单独打开）。
    return PlatformSettings(var_dir=tmp_path / "var", repo_root=REPO,
                            model_url_allowed_hosts="",
                            allow_insecure_model_urls=False, allow_local_model_urls=False,
                            allow_local_gateway=False)


@pytest.fixture(autouse=True)
def _clean_state():
    cr.clear_gateway_capabilities()
    mc._REJECTS_THINKING_RE.clear()
    yield
    cr.clear_gateway_capabilities()
    mc._REJECTS_THINKING_RE.clear()


@pytest.fixture(autouse=True)
def _offline_dns(monkeypatch):
    """确定性离线 DNS：宿主机代理可能把 *.invalid 解析到 198.18.0.0/15 fake-IP
    （保留网段，AGENTS.md 已记录），会让私网检查误拦、测试随宿主网络状态漂移。
    这里统一模拟 NXDOMAIN（解析失败交给请求层，与 validate_endpoint 语义一致）；
    需要特定解析结果的用例自行 monkeypatch 覆盖（teardown 逆序恢复）。"""
    def _nx(*args, **kwargs):
        raise OSError("offline test DNS: NXDOMAIN")

    monkeypatch.setattr(mc.socket, "getaddrinfo", _nx)


def _profile(db, box, base_url, *, scope="system", owner="", caps=None, default=False):
    row = repo.save_model_profile(
        db, scope=scope, owner_id=owner, preset="custom", label="L", kind="openai",
        base_url=base_url, api_key_enc=box.encrypt(FAKE_KEY), api_key_hint="****",
        models=["m-fast", "m-strong"], fast_model="m-fast", strong_model="m-strong")
    if caps:
        mc.persist_profile_capabilities(db, row["id"], caps)
    if default:
        repo.set_default_model_profile(db, row["id"])
    return row


def _resolve(db, settings, box, *, profile_id="", user_id="u1", lang="zh"):
    return mc.resolve(db, settings, box, user_id=user_id,
                      fast_default="m-fast", strong_default="m-strong",
                      lang=lang, profile_id=profile_id)


class FakeResp:
    def __init__(self, status_code=200, payload=None, text=""):
        self.status_code = status_code
        self._payload = payload if payload is not None else {}
        self.text = text
        self.is_redirect = 300 <= status_code < 400

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise AssertionError("3xx/4xx 应在 raise_for_status 之前分流")


class FakeSession:
    def __init__(self, script):
        self.script = list(script)
        self.bodies = []

    def post(self, url, json=None, headers=None, timeout=None):  # noqa: A002
        self.bodies.append(copy.deepcopy(json))
        return self.script.pop(0) if self.script else FakeResp(500)


OK_PAYLOAD = {"choices": [{"message": {"content": "红色"}, "finish_reason": "stop"}],
              "usage": {"prompt_tokens": 12, "completion_tokens": 3}}


def _frozen_caller_client(resolved, script):
    """**逐字复刻冻结调用方**（agent/core.py:351）：不传 capabilities。"""
    client = LLMClient(
        Gateway(base_url=resolved.base_url, api_key=resolved.api_key, source=resolved.source),
        RunConfig(timeout_s=60.0, max_retries=0),
    )
    session = FakeSession(script)
    client._session = session
    return client, session


# ---------------------------------------------------------------------------
# A1 聊天路径：元数据端点档案经 resolve 被拦（任务书指定场景）
# ---------------------------------------------------------------------------
def test_chat_path_metadata_profile_blocked_by_resolve(db, settings, box):
    row = _profile(db, box, "http://169.254.169.254/latest")
    r = _resolve(db, settings, box, profile_id=row["id"])
    assert r.source == "none" and not r.configured
    assert "model_url_blocked" in r.note and "安全策略" in r.note
    # 冻结调用方模式：configured=False → 聊天路径不会构造客户端（零改动受益）。
    assert not (r.base_url and r.api_key) or not r.configured
    # 被拦档案不得发布能力。
    assert cr.consume_gateway_capabilities("http://169.254.169.254/latest") == {}


def test_blocked_note_is_bilingual(db, settings, box):
    row = _profile(db, box, "http://169.254.169.254/latest")
    en = _resolve(db, settings, box, profile_id=row["id"], lang="en")
    assert en.source == "none"
    assert "security policy" in en.note and "allowlist" in en.note


def test_explicit_blocked_profile_does_not_fall_back(db, settings, box):
    _profile(db, box, "https://public-gw.invalid/v1", default=True)  # 可用系统默认
    bad = _profile(db, box, "https://10.0.0.5/v1")
    r = _resolve(db, settings, box, profile_id=bad["id"])
    assert r.source == "none", "显式档案被拦不回退（优先级语义不变）"


# ---------------------------------------------------------------------------
# A1 四个可用出口全部被闸覆盖
# ---------------------------------------------------------------------------
def test_user_default_exit_gated(db, settings, box):
    _profile(db, box, "https://10.0.0.5/v1", scope="user", owner="u1", default=True)
    assert _resolve(db, settings, box).source == "none"


def test_system_default_exit_gated(db, settings, box):
    _profile(db, box, "http://127.0.0.1/v1", default=True)
    assert _resolve(db, settings, box).source == "none"


def test_local_gateway_exit_gated(db, tmp_path, box):
    s = PlatformSettings(var_dir=tmp_path / "var", repo_root=REPO,
                         model_url_allowed_hosts="",
                         allow_insecure_model_urls=False, allow_local_model_urls=False,
                         allow_local_gateway=True)
    s.gateway_base_url = "http://169.254.169.254/latest"
    s.gateway_api_key = FAKE_KEY
    assert _resolve(db, s, box).source == "none"


def test_public_https_profile_passes_gate(db, settings, box):
    row = _profile(db, box, "https://public-gw.invalid/v1", default=True)
    r = _resolve(db, settings, box)
    assert r.configured and r.source == "system" and r.profile_id == row["id"]
    assert r.fast_model == "m-fast" and r.strong_model == "m-strong"


def test_dns_resolved_private_ip_blocked_and_db_allowlist_overrides(db, settings, box, monkeypatch):
    # DNS 解析到私网 → 拦；DB 白名单覆盖（免重启）→ 放行。白名单是运维显式决定。
    monkeypatch.setattr(mc.socket, "getaddrinfo",
                        lambda *a, **k: [(2, 1, 6, "", ("10.1.2.3", 443))])
    row = _profile(db, box, "https://rebind.invalid/v1", default=True)
    assert _resolve(db, settings, box).source == "none"
    repo.put_settings(db, {mc.ALLOWED_HOSTS_SETTING: "rebind.invalid"})
    r = _resolve(db, settings, box)  # 同一个 settings 对象，未重建
    assert r.configured and r.profile_id == row["id"]


# ---------------------------------------------------------------------------
# B4 能力流通：resolve → Gateway → LLMClient（冻结调用方零改动）
# ---------------------------------------------------------------------------
def test_capability_flow_frozen_caller_consumes_profile_caps(db, settings, box):
    _profile(db, box, "https://public-gw.invalid/v1", default=True,
             caps={"supports_thinking": "no"})
    resolved = _resolve(db, settings, box)
    assert resolved.configured
    assert resolved.capabilities == {"supports_thinking": "no", "supports_reasoning_effort": False}
    assert mc.public_view(resolved)["capabilities"]["supports_thinking"] == "no"
    # 冻结调用方模式：不传 capabilities，自动消费档案能力。
    client, session = _frozen_caller_client(resolved, [FakeResp(200, OK_PAYLOAD)])
    assert client.capabilities["supports_thinking"] == "no"
    client.call_vision(["AAAA"], "描述", model="m-fast")
    assert "thinking" not in session.bodies[0], "no → 永不发 thinking"


def test_capability_flow_yes_always_sends(db, settings, box):
    _profile(db, box, "https://public-gw.invalid/v1", default=True,
             caps={"supports_thinking": "yes"})
    resolved = _resolve(db, settings, box)
    client, session = _frozen_caller_client(resolved, [FakeResp(200, OK_PAYLOAD)])
    client.call_vision(["AAAA"], "描述", model="m-fast")
    assert session.bodies[0].get("thinking") == {"type": "disabled"}


def test_capability_base_url_guard_and_consume_once(db, settings, box):
    a = _profile(db, box, "https://a.invalid/v1", caps={"supports_thinking": "no"})
    _profile(db, box, "https://b.invalid/v1", caps={"supports_thinking": "yes"})
    _resolve(db, settings, box, profile_id=a["id"])
    # base_url 守卫：别的端点取不走 A 的能力。
    assert Gateway(base_url="https://b.invalid/v1", api_key="k").capabilities == {}
    gw_a = Gateway(base_url="https://a.invalid/v1", api_key="k")
    assert gw_a.capabilities["supports_thinking"] == "no"
    # 用后即清：第二次构造回落 auto（与现状等价，不回归；多次构造路径的残余已如实声明）。
    assert Gateway(base_url="https://a.invalid/v1", api_key="k").capabilities == {}


def test_cross_profile_resolve_overrides_publication(db, settings, box):
    a = _profile(db, box, "https://a.invalid/v1", caps={"supports_thinking": "no"})
    b = _profile(db, box, "https://b.invalid/v1", caps={"supports_thinking": "yes"})
    _resolve(db, settings, box, profile_id=a["id"])
    _resolve(db, settings, box, profile_id=b["id"])
    assert Gateway(base_url="https://a.invalid/v1", api_key="k").capabilities == {}
    assert Gateway(base_url="https://b.invalid/v1", api_key="k").capabilities["supports_thinking"] == "yes"


def test_resolve_none_clears_stale_publication(db, settings, box):
    a = _profile(db, box, "https://a.invalid/v1", caps={"supports_thinking": "no"})
    _resolve(db, settings, box, profile_id=a["id"])
    # 换一个不存在的档案 → none；上一轮发布不得残留。
    r = _resolve(db, settings, box, profile_id="mp_nonexistent")
    assert r.source == "none"
    assert Gateway(base_url="https://a.invalid/v1", api_key="k").capabilities == {}


# ---------------------------------------------------------------------------
# A2 重定向拒绝（契约：经 resolve 的完整聊天路径）
# ---------------------------------------------------------------------------
def test_redirect_refused_on_resolved_chat_path(db, settings, box):
    _profile(db, box, "https://public-gw.invalid/v1", default=True)
    resolved = _resolve(db, settings, box)
    assert resolved.configured
    client, session = _frozen_caller_client(
        resolved, [FakeResp(302, text="moved to http://169.254.169.254/latest"),
                   FakeResp(200, OK_PAYLOAD)])
    result = client.call_vision(["AAAA"], "描述", model="m-fast")
    assert not result.ok, "302 不得静默成功"
    assert "redirect_blocked" in result.error and "HTTP 302" in result.error
    assert result.attempts == 1 and len(session.bodies) == 1, "不跟随、不重试"
    assert FAKE_KEY not in result.error, "归因必须脱敏"


# ---------------------------------------------------------------------------
# B4 worker 子进程：能力经 child_env 环境注入（get_gateway 路径）
# ---------------------------------------------------------------------------
def test_worker_env_capability_transport(db, settings, box, monkeypatch):
    _profile(db, box, "https://public-gw.invalid/v1", default=True,
             caps={"supports_thinking": "no"})
    resolved = _resolve(db, settings, box)
    env = resolved.child_env()
    assert env["PANOPTES_GATEWAY_BASE_URL"] == "https://public-gw.invalid/v1"
    assert "PANOPTES_GATEWAY_CAPABILITIES" in env
    # 模拟子进程：只设假值，绝不读宿主真实凭证。
    monkeypatch.setenv("PANOPTES_GATEWAY_BASE_URL", env["PANOPTES_GATEWAY_BASE_URL"])
    monkeypatch.setenv("PANOPTES_GATEWAY_API_KEY", FAKE_KEY)
    monkeypatch.setenv("PANOPTES_GATEWAY_CAPABILITIES", env["PANOPTES_GATEWAY_CAPABILITIES"])
    gw = cr.get_gateway()
    assert gw.capabilities["supports_thinking"] == "no"
    client = LLMClient(gw, RunConfig(max_retries=0))  # orchestrator/cli 模式：不传 capabilities
    session = FakeSession([FakeResp(200, OK_PAYLOAD)])
    client._session = session
    client.call_vision(["AAAA"], "描述", model="m-fast")
    assert "thinking" not in session.bodies[0]


# ---------------------------------------------------------------------------
# B5 probe_profile：档案不存在时响应仍带实测学到的能力（诚实 no-op 不丢学习）
# ---------------------------------------------------------------------------
def test_probe_profile_missing_profile_keeps_learned_caps(db, settings, monkeypatch):
    def fake_post(url, json=None, timeout=None, headers=None, allow_redirects=False):  # noqa: A002
        return FakeResp(200, OK_PAYLOAD)

    monkeypatch.setattr(mc.requests, "post", fake_post)
    result = mc.probe_profile("https://maas.invalid/v1", FAKE_KEY, ["m-fast"],
                              settings=settings, db=db, profile_id="mp_nonexistent")
    assert result["ok"]
    assert result["capabilities"]["supports_thinking"] == "yes", "持久化 no-op 不得吞掉实测学习"
