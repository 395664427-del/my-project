"""056 US3 模型接入契约测试（T030）。

覆盖任务书 T030 的八条 + probe 能力持久化 + 网关无关凭证识别。**全部用 mock 网关 /
临时 sqlite / 假 Key，不消耗真实 token、不读真实凭证、不落明文密钥**（宪法 VIII）。

八条：
1. 白名单 DB 覆盖免重启（API + worker 两个 settings 对象读同一 DB 一致生效）；
2. 非法主机 → 校验失败（处理器映射 422 `invalid_allowed_hosts`）；
3. 空值 = 任意公网放行，但私网/环回拒绝纪律不放宽（安全语义）；
4. huawei-maas 预设可选（双语 label/note，base_url/模型 ID 留空待核实，不猜）；
5. import-local 未知网关 → custom + 空模型名（不猜厂商模型名）；
6. capabilities no/yes/auto 三分支；
7. 4xx 不盲重试 + 诚实归因（仅"实际发送 thinking 且文案匹配"才分类能力拒绝）；
8. capabilities 不入 profile_fingerprint（能力学习不使视觉测试失效）。

app.py 的 PATCH/import-local/test 接线是 lead 的 T032；本文件测的是这些处理器将调用的
底层函数（`normalize_allowed_hosts` / `match_preset_by_host` / `validate_endpoint(db=…)` /
`probe_profile(db=…, profile_id=…)`），以及已存在的 `GET /api/model/presets`。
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

pytestmark = pytest.mark.contract


# ---------------------------------------------------------------------------
# 夹具与 mock 网关
# ---------------------------------------------------------------------------
@pytest.fixture()
def db(tmp_path):
    return Database(tmp_path / "model_access.db")


@pytest.fixture()
def settings(tmp_path):
    # env 引导默认显式置空，DB 覆盖语义才可被单独观测；生产安全纪律（https-only / 拒私网环回）。
    return PlatformSettings(var_dir=tmp_path / "var", repo_root=REPO,
                            model_url_allowed_hosts="",
                            allow_insecure_model_urls=False, allow_local_model_urls=False)


@pytest.fixture(autouse=True)
def _clear_thinking_memory():
    # _REJECTS_THINKING_RE 是模块级进程内记忆，跨用例会串档；每个用例前后清空。
    mc._REJECTS_THINKING_RE.clear()
    yield
    mc._REJECTS_THINKING_RE.clear()


@pytest.fixture(autouse=True)
def _offline_dns(monkeypatch):
    """环境无关的 DNS：宿主机 fake-IP 代理会把 *.invalid 解析到 198.18.0.0/15
    保留网段（不是 OSError），使 validate_endpoint 正确地判 model_url_blocked，
    导致依赖"公网域名放行"的断言随宿主网络状态漂移。统一模拟 NXDOMAIN
    （解析失败交给请求层，与 validate_endpoint 语义一致）；断言语义不变。"""
    def _nx(*args, **kwargs):
        raise OSError("offline test DNS: NXDOMAIN")

    monkeypatch.setattr(mc.socket, "getaddrinfo", _nx)


class FakeResp:
    """modelconfig.requests 的替身响应（_post_chat / list_models 用）。"""

    def __init__(self, status_code=200, payload=None, text=""):
        self.status_code = status_code
        self._payload = payload if payload is not None else {}
        self.text = text
        self.is_redirect = False

    def json(self):
        return self._payload


THINKING_400_TEXT = ('{"error":{"code":"1210","message":"该模型始终思考，不支持关闭思考；'
                     '请使用 low、high 或 max。"}}')
OK_PAYLOAD = {"choices": [{"message": {"content": "红色"}, "finish_reason": "stop"}],
              "usage": {"prompt_tokens": 12, "completion_tokens": 3}}


class ClientResp:
    """LLMClient.requests.Session 的替身响应。"""

    def __init__(self, status_code=200, payload=None, text=""):
        self.status_code = status_code
        self._payload = payload if payload is not None else {}
        self.text = text

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise AssertionError("4xx/5xx 应在 raise_for_status 之前分流")


class FakeSession:
    """深拷贝记录 body（客户端原地 pop thinking，直接 append 引用会失真）。"""

    def __init__(self, script):
        self.script = list(script)
        self.bodies = []

    def post(self, url, json=None, headers=None, timeout=None):  # noqa: A002
        self.bodies.append(copy.deepcopy(json))
        return self.script.pop(0) if self.script else ClientResp(500)


def make_client(script, capabilities=None, max_retries=3):
    client = LLMClient(Gateway(base_url="https://gw.invalid/v1", api_key="sk-example-fake"),
                       RunConfig(max_retries=max_retries), capabilities=capabilities)
    session = FakeSession(script)
    client._session = session
    return client, session


def _allow(db, hosts):
    repo.put_settings(db, {mc.ALLOWED_HOSTS_SETTING: hosts})


def _profile(db, base_url="https://maas.invalid/v1", models=("m-fast", "m-strong")):
    return repo.save_model_profile(
        db, scope="system", owner_id="", preset="custom", label="L", kind="openai",
        base_url=base_url, api_key_enc="enc-example", api_key_hint="****",
        models=list(models), fast_model=models[0], strong_model=models[-1])


# ---------------------------------------------------------------------------
# 1. 白名单 DB 覆盖免重启（API + worker 进程一致）
# ---------------------------------------------------------------------------
def test_db_allowlist_overrides_env_without_restart(db, settings):
    # 两个独立 settings 对象，模拟 API 进程与 worker 进程各自的启动引导值。
    api = PlatformSettings(var_dir=settings.var_dir, repo_root=REPO,
                           model_url_allowed_hosts="old.invalid", allow_local_model_urls=False)
    worker = PlatformSettings(var_dir=settings.var_dir, repo_root=REPO,
                              model_url_allowed_hosts="old.invalid", allow_local_model_urls=False)
    # DB 键缺失 → 回退 env 引导值：old 放行、new 拦截。
    assert mc.validate_endpoint("https://gw.old.invalid/v1", api, db) == ""
    assert mc.validate_endpoint("https://gw.new.invalid/v1", worker, db) == "model_url_blocked"

    # 管理台写 DB（免重启）：两个**未重建**的 settings 对象下一次调用即读到覆盖值。
    _allow(db, "new.invalid")
    assert mc.validate_endpoint("https://gw.new.invalid/v1", api, db) == ""
    assert mc.validate_endpoint("https://gw.new.invalid/v1", worker, db) == ""
    assert mc.validate_endpoint("https://gw.old.invalid/v1", api, db) == "model_url_blocked"
    assert mc.validate_endpoint("https://gw.old.invalid/v1", worker, db) == "model_url_blocked"

    # 再次改 DB（清空=任意公网放行）仍免重启生效；私网拒绝纪律不放宽。
    _allow(db, "")
    assert mc.validate_endpoint("https://any.public.invalid/v1", api, db) == ""
    assert mc.validate_endpoint("https://127.0.0.1/v1", worker, db) == "model_url_blocked"


def test_db_allowlist_missing_key_falls_back_to_env(db, tmp_path):
    s = PlatformSettings(var_dir=tmp_path / "var", repo_root=REPO,
                         model_url_allowed_hosts="bootstrap.invalid")
    # 无 DB 键 → env 引导值生效。
    assert mc.validate_endpoint("https://gw.bootstrap.invalid/v1", s, db) == ""
    assert mc.validate_endpoint("https://gw.other.invalid/v1", s, db) == "model_url_blocked"
    # 不传 db → 纯 env 行为（与既有口径一致）。
    assert mc.validate_endpoint("https://gw.bootstrap.invalid/v1", s) == ""


# ---------------------------------------------------------------------------
# 2. 非法主机 → 校验失败（处理器映射 422）
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("bad", [
    "https://good.invalid",          # 带 scheme
    "good.invalid:8443",             # 带端口
    "good.invalid/path",             # 带路径
    "*.good.invalid",                # 通配符
    "169.254.169.254",               # IP 字面量（元数据地址）
    "127.0.0.1",                     # 环回 IP
    "localhost",                     # 环回主机名
    "user:pass@good.invalid",        # 内嵌口令
])
def test_normalize_allowed_hosts_rejects_invalid(bad):
    with pytest.raises(ValueError):
        mc.normalize_allowed_hosts(bad)


def test_normalize_allowed_hosts_normalizes_valid():
    assert mc.normalize_allowed_hosts(" Good.Invalid , SUB.Example.COM ") == "good.invalid,sub.example.com"
    assert mc.normalize_allowed_hosts("") == ""
    assert mc.normalize_allowed_hosts("  ") == ""


# ---------------------------------------------------------------------------
# 3. 空值安全语义：任意公网放行，但私网/环回仍拒
# ---------------------------------------------------------------------------
def test_empty_allowlist_allows_public_but_not_private(db, settings):
    _allow(db, "")
    # 公网域名放行（DNS 解析失败交给请求层，不误报安全拦截）。
    assert mc.validate_endpoint("https://public.example.invalid/v1", settings, db) == ""
    # 私网 / 环回 / 链路本地 / 元数据一律拒绝。
    for url in ("https://127.0.0.1/v1", "https://10.0.0.5/v1",
                "https://169.254.169.254/latest", "https://192.168.1.1/v1"):
        assert mc.validate_endpoint(url, settings, db) == "model_url_blocked", url
    # 生产 https-only：http 拒绝。
    prod = PlatformSettings(var_dir=settings.var_dir, repo_root=REPO,
                            model_url_allowed_hosts="", allow_insecure_model_urls=False)
    assert mc.validate_endpoint("http://public.example.invalid/v1", prod, db) == "model_url_blocked"


# ---------------------------------------------------------------------------
# 4. huawei-maas 预设可选（双语、不猜模型名）
# ---------------------------------------------------------------------------
def test_huawei_maas_preset_present_and_bilingual():
    p = mc.PRESET_BY_ID.get("huawei-maas")
    assert p is not None, "预设目录必须新增 huawei-maas"
    assert p["kind"] == "openai" and p["needs_api_key"] is True
    assert p["label_zh"] and p["label_en"] and p["label_zh"] != p["label_en"]
    assert p["notes_zh"] and p["notes_en"]
    # base_url / 模型 ID 待华为官方文档核实：留空，不猜。
    assert p["base_url"] == ""
    assert p["models"] == []
    # 提示必须包含"核实 / 拉取验证"语义。
    assert "核实" in p["notes_zh"] and "拉取" in p["notes_zh"]
    assert "verif" in p["notes_en"].lower() or "fetch" in p["notes_en"].lower()


def test_preset_payload_includes_huawei_maas(db, settings):
    payload = mc.preset_payload(db, settings)
    ids = [p["id"] for p in payload["presets"]]
    assert "huawei-maas" in ids
    # extend, never rename：既有 7 预设仍在。
    for legacy in ("huoshan", "huoshan-gateway", "kimi-code", "deepseek", "zhipu", "dashscope", "custom"):
        assert legacy in ids


# ---------------------------------------------------------------------------
# 5. import-local 未知网关 → custom + 空模型名
# ---------------------------------------------------------------------------
def test_match_preset_by_host_unknown_is_custom():
    assert mc.match_preset_by_host("https://unknown-gateway.invalid/v1") == "custom"
    assert mc.match_preset_by_host("") == "custom"
    # custom 预设模型清单为空 → 处理器配空 fast/strong，不猜厂商模型名。
    assert mc.PRESET_BY_ID["custom"]["models"] == []


def test_match_preset_by_host_known_gateway():
    # 专属网关主机精确命中（只看主机、忽略路径）。
    assert mc.match_preset_by_host(
        "https://st8tp3ajl0df3n8b8l8qu.apigateway-cn-beijing.volceapi.com/v1") == "huoshan-gateway"
    assert mc.match_preset_by_host("https://ark.cn-beijing.volces.com/api/v3") == "huoshan"


# ---------------------------------------------------------------------------
# 6. capabilities no/yes/auto 三分支
# ---------------------------------------------------------------------------
def test_capabilities_no_never_sends_thinking():
    client, session = make_client([ClientResp(200, OK_PAYLOAD), ClientResp(200, OK_PAYLOAD)],
                                  capabilities={"supports_thinking": "no"})
    client.call_vision(["AAAA"], "描述", model="m")
    client.call_vision(["AAAA"], "描述", model="m")
    assert all("thinking" not in b for b in session.bodies), "no → 永不发 thinking"
    assert all("reasoning_effort" not in b for b in session.bodies), "未声明支持不追加 reasoning_effort"


def test_capabilities_yes_always_sends_thinking():
    client, session = make_client([ClientResp(200, OK_PAYLOAD), ClientResp(200, OK_PAYLOAD)],
                                  capabilities={"supports_thinking": "yes"})
    client.call_vision(["AAAA"], "描述", model="m")
    client.call_vision(["AAAA"], "描述", model="m")
    assert all(b.get("thinking") == {"type": "disabled"} for b in session.bodies), "yes → 恒发"


def test_capabilities_yes_rejection_is_honest_not_silent_drop():
    # 声明支持却仍被拒：不静默降级、不盲重试，诚实归因。
    client, session = make_client([ClientResp(400, text=THINKING_400_TEXT)],
                                  capabilities={"supports_thinking": "yes"})
    result = client.call_vision(["AAAA"], "描述", model="m")
    assert not result.ok and result.attempts == 1
    assert len(session.bodies) == 1, "yes 分支不做探测重发"
    assert "thinking" in session.bodies[0]
    assert "1210" in result.error


def test_capabilities_auto_probes_then_drops_thinking_only():
    client, session = make_client([ClientResp(400, text=THINKING_400_TEXT),
                                   ClientResp(200, OK_PAYLOAD), ClientResp(200, OK_PAYLOAD)],
                                  capabilities={"supports_thinking": "auto"})
    r1 = client.call_vision(["AAAA"], "第一窗", model="glm-5.3-flash")
    assert r1.ok and len(session.bodies) == 2
    assert "thinking" in session.bodies[0]
    assert "thinking" not in session.bodies[1]
    # 学习降级只丢 thinking，不追加 reasoning_effort（未声明支持）。
    assert "reasoning_effort" not in session.bodies[1]
    session.bodies.clear()
    client.call_vision(["AAAA"], "第二窗", model="glm-5.3-flash")
    assert len(session.bodies) == 1 and "thinking" not in session.bodies[0], "已记住不再白试"


def test_capabilities_auto_default_when_absent():
    client, session = make_client([ClientResp(400, text=THINKING_400_TEXT),
                                   ClientResp(200, OK_PAYLOAD)])
    assert client.capabilities["supports_thinking"] == "auto"
    client.call_vision(["AAAA"], "描述", model="m")
    assert "thinking" in session.bodies[0] and "thinking" not in session.bodies[1]


def test_learning_adds_reasoning_effort_only_if_declared():
    client, session = make_client([ClientResp(400, text=THINKING_400_TEXT),
                                   ClientResp(200, OK_PAYLOAD)],
                                  capabilities={"supports_thinking": "auto",
                                                "supports_reasoning_effort": True})
    client.call_vision(["AAAA"], "描述", model="m")
    assert "thinking" not in session.bodies[1]
    assert session.bodies[1].get("reasoning_effort") == "low", "声明支持才追加"


# ---------------------------------------------------------------------------
# 7. 4xx 不盲重试 + 诚实归因
# ---------------------------------------------------------------------------
def test_plain_4xx_not_retried_and_attributed():
    client, session = make_client([ClientResp(400, text='{"error":{"message":"max_tokens too large"}}'),
                                   ClientResp(200, OK_PAYLOAD)])
    result = client.call_vision(["AAAA"], "描述", model="m")
    assert not result.ok and result.attempts == 1
    assert len(session.bodies) == 1, "4xx 不盲重试"
    assert "max_tokens too large" in result.error, "网关原话脱敏带回"


def test_thinking_rejection_requires_actually_sent_and_text_match():
    # no 分支从不发 thinking：即便网关回 thinking 文案 400，也不分类为能力拒绝、不探测重发。
    client, session = make_client([ClientResp(400, text=THINKING_400_TEXT)],
                                  capabilities={"supports_thinking": "no"})
    result = client.call_vision(["AAAA"], "描述", model="m")
    assert not result.ok and result.attempts == 1
    assert len(session.bodies) == 1
    assert "thinking" not in session.bodies[0]


def test_4xx_error_is_redacted():
    secret = "sk-example-fake-AAAA1234BBBB"
    client, _ = make_client([ClientResp(400, text=f'bad key {secret}')])
    result = client.call_vision(["AAAA"], "描述", model="m")
    assert secret not in result.error, "错误归因必须脱敏"


# ---------------------------------------------------------------------------
# 8. capabilities 不入 profile_fingerprint
# ---------------------------------------------------------------------------
def test_capabilities_not_in_profile_fingerprint(db):
    row = _profile(db)
    fp_before = mc.profile_fingerprint(row)
    tested_fingerprint = fp_before
    # 模拟已通过视觉测试。
    repo.mark_model_profile_tested(db, row["id"], vision_ok=True,
                                   tested_models=["m-fast", "m-strong"], fingerprint=fp_before)
    assert mc.profile_verified(repo.get_model_profile(db, row["id"]))
    # 能力学习写入 capabilities_json。
    mc.persist_profile_capabilities(db, row["id"], {"supports_thinking": "no"})
    after = repo.get_model_profile(db, row["id"])
    assert mc.profile_fingerprint(after) == fp_before == tested_fingerprint, "能力不入指纹"
    assert mc.profile_verified(after), "能力学习不使视觉测试失效"
    assert mc.profile_capabilities(after)["supports_thinking"] == "no"


# ---------------------------------------------------------------------------
# probe / probe_profile：thinking 学习结果持久化到 capabilities_json（T031）
# ---------------------------------------------------------------------------
def _install_gateway(monkeypatch, mode):
    """mock modelconfig.requests.post：reject=拒绝 thinking；accept=接受；auth=401。"""
    bodies = []

    def fake_post(url, json=None, timeout=None, headers=None, allow_redirects=False):  # noqa: A002
        bodies.append(copy.deepcopy(json))
        if mode == "auth":
            return FakeResp(401, text="unauthorized")
        if mode == "reject" and "thinking" in (json or {}):
            return FakeResp(400, text=THINKING_400_TEXT)
        return FakeResp(200, OK_PAYLOAD)

    monkeypatch.setattr(mc.requests, "post", fake_post)
    return bodies


def test_probe_profile_persists_learned_no(db, settings, monkeypatch):
    _allow(db, "maas.invalid")           # DB 白名单放行，probe 的 SSRF 闸通过
    row = _profile(db)
    _install_gateway(monkeypatch, "reject")
    result = mc.probe_profile("https://maas.invalid/v1", "sk-example-fake",
                              ["m-fast", "m-strong"], settings=settings, db=db, profile_id=row["id"])
    assert result["ok"] and result["vision_ok"]
    assert result["capabilities"]["supports_thinking"] == "no"
    stored = repo.get_model_profile(db, row["id"])
    assert mc.profile_capabilities(stored)["supports_thinking"] == "no"


def test_probe_profile_persists_learned_yes(db, settings, monkeypatch):
    _allow(db, "maas.invalid")
    row = _profile(db)
    _install_gateway(monkeypatch, "accept")
    result = mc.probe_profile("https://maas.invalid/v1", "sk-example-fake",
                              ["m-fast"], settings=settings, db=db, profile_id=row["id"])
    assert result["ok"]
    assert result["capabilities"]["supports_thinking"] == "yes"
    assert mc.profile_capabilities(repo.get_model_profile(db, row["id"]))["supports_thinking"] == "yes"


def test_probe_profile_auth_failure_does_not_erase_learning(db, settings, monkeypatch):
    _allow(db, "maas.invalid")
    row = _profile(db)
    mc.persist_profile_capabilities(db, row["id"], {"supports_thinking": "no"})
    _install_gateway(monkeypatch, "auth")
    result = mc.probe_profile("https://maas.invalid/v1", "sk-example-fake",
                              ["m-fast"], settings=settings, db=db, profile_id=row["id"])
    assert not result["ok"]
    # 未知（auto）不抹掉既有确定学习。
    assert mc.profile_capabilities(repo.get_model_profile(db, row["id"]))["supports_thinking"] == "no"


def test_probe_uses_db_allowlist_override(db, tmp_path, monkeypatch):
    # env 引导为空、DB 白名单放行 → probe 的 SSRF 闸经 DB 覆盖通过（免重启口径）。
    s = PlatformSettings(var_dir=tmp_path / "var", repo_root=REPO, model_url_allowed_hosts="")
    _allow(db, "maas.invalid")
    _install_gateway(monkeypatch, "accept")
    result = mc.probe("https://maas.invalid/v1", "sk-example-fake", "m-fast", settings=s, db=db)
    assert result["ok"], "DB 白名单应让 probe 通过 SSRF 闸"
    assert result["capabilities"]["supports_thinking"] == "yes"


# ---------------------------------------------------------------------------
# T033 网关无关凭证识别（候选列表 / env 优先 / 不回显）
# ---------------------------------------------------------------------------
FAKE_KEY_A = "sk-example-fake-AAAA1234"
FAKE_KEY_B = "sk-example-fake-BBBB5678"


@pytest.fixture()
def clean_env(monkeypatch):
    monkeypatch.delenv("PANOPTES_GATEWAY_BASE_URL", raising=False)
    monkeypatch.delenv("PANOPTES_GATEWAY_API_KEY", raising=False)


def _write_config(tmp_path, text):
    path = tmp_path / "config.toml"
    path.write_text(text, encoding="utf-8")
    return path


def test_credentials_accepts_any_https_provider(tmp_path, monkeypatch, clean_env):
    path = _write_config(tmp_path,
                         '[maas]\nbase_url = "https://maas.huawei.invalid/v1"\n'
                         f'api_key = "{FAKE_KEY_A}"\n')
    monkeypatch.setattr(cr, "_CONFIG_CANDIDATES", (str(path),))
    gw = cr.get_gateway()
    assert gw.base_url == "https://maas.huawei.invalid/v1"
    assert gw.api_key == FAKE_KEY_A
    assert FAKE_KEY_A not in repr(gw), "repr 必须掩码密钥"


def test_credentials_multiple_candidates_require_explicit_choice(tmp_path, monkeypatch, clean_env):
    path = _write_config(tmp_path,
                         '[a]\nbase_url = "https://a.invalid/v1"\n'
                         f'api_key = "{FAKE_KEY_A}"\n'
                         '[b]\nbase_url = "https://b.invalid/v1"\n'
                         f'api_key = "{FAKE_KEY_B}"\n')
    monkeypatch.setattr(cr, "_CONFIG_CANDIDATES", (str(path),))
    cands = cr.list_gateways()
    assert len(cands) == 2, "多匹配必须返回候选列表"
    with pytest.raises(cr.CredentialError) as ei:
        cr.get_gateway()
    msg = str(ei.value)
    assert FAKE_KEY_A not in msg and FAKE_KEY_B not in msg, "候选提示不得回显密钥"
    # 显式选择第二个候选。
    chosen = cr.get_gateway(source=cands[1].source)
    assert chosen.base_url == "https://b.invalid/v1"


def test_credentials_env_priority(tmp_path, monkeypatch, clean_env):
    path = _write_config(tmp_path,
                         '[a]\nbase_url = "https://a.invalid/v1"\n'
                         f'api_key = "{FAKE_KEY_A}"\n')
    monkeypatch.setattr(cr, "_CONFIG_CANDIDATES", (str(path),))
    monkeypatch.setenv("PANOPTES_GATEWAY_BASE_URL", "https://env.invalid/v1")
    monkeypatch.setenv("PANOPTES_GATEWAY_API_KEY", "sk-example-fake-ENV")
    assert cr.get_gateway().base_url == "https://env.invalid/v1", "env 优先"
    assert cr.list_gateways()[0].source == "env"


def test_credentials_rejects_http_and_missing_key(tmp_path, monkeypatch, clean_env):
    path = _write_config(tmp_path,
                         '[http_only]\nbase_url = "http://insecure.invalid/v1"\n'
                         f'api_key = "{FAKE_KEY_A}"\n'
                         '[no_key]\nbase_url = "https://nokey.invalid/v1"\n')
    monkeypatch.setattr(cr, "_CONFIG_CANDIDATES", (str(path),))
    assert cr.list_gateways() == [], "http 端点 / 缺 Key 的段不受理"
    with pytest.raises(cr.CredentialError):
        cr.get_gateway()


def test_credentials_nested_provider_section(tmp_path, monkeypatch, clean_env):
    path = _write_config(tmp_path,
                         '[providers.maas]\nbase_url = "https://nested.invalid/v1"\n'
                         f'api_key = "{FAKE_KEY_A}"\n')
    monkeypatch.setattr(cr, "_CONFIG_CANDIDATES", (str(path),))
    cands = cr.list_gateways()
    assert len(cands) == 1 and cands[0].base_url == "https://nested.invalid/v1"
