"""运行时翻译 API 的**网关真实路径**契约（P0/P1 修复回归）。

既有 `tests/unit/test_translator.py` 测的是 `Translator.translate/_dispatch`，
而 `/api/translate` 走的是 `translate_api` 自写的 dispatch（_gateway_translate /
_anonymous_translate）——两条路径并不共享校验。这里把 mock 打在 API 真实路径上：

- `_resolve_model`（函数内延迟导入）→  fake 已配置档案；
- `LLMClient.call_text`（真实构造、真实提示词、真实 max_tokens 计算）→ 受控 LLMResult。

覆盖（审查报告 P1-2 / P1-3 / 顺手修）：
1. 成功译文 → 200 + 缓存落库；第二次 cached=True 且不再调模型；
2. truncated=True → translation_invalid_response，**缓存零写入**（直接查 DB）；
3. 空 content / 纯空白 → 拒绝且不缓存；
4. "仅思考无正文"占位 → 拒绝且不缓存；
5. 超时（error 文案 / 抛 Timeout / 匿名端点）→ translation_timeout(504)；
6. 缓存租户+用户双隔离：同文本跨用户/跨租户不共享；
7. 空/纯空白原文 → 422 translation_empty_text，不调模型。
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest
import requests
from fastapi.testclient import TestClient

from panoptes.agent import core
from panoptes.i18n.translator import TranslationSpec
from panoptes.llm.client import LLMClient, LLMResult
from panoptes.platform import messages, repo
from support import H, client, login_admin, register_user, settings  # noqa: F401

pytestmark = pytest.mark.contract

ZH_TEXT = "这是一段需要翻译的中文文本。"
CACHE_KEY = TranslationSpec(text=ZH_TEXT, source_language="auto",
                            target_language="en", provider="gateway").cache_key()


def _result(text: str = "", *, truncated: bool = False, error: str = "") -> LLMResult:
    return LLMResult(text=text, latency_s=0.01, input_tokens=8, output_tokens=8,
                     model="fake-fast", truncated=truncated, error=error)


@pytest.fixture()
def gateway(monkeypatch):
    """mock 打在 API 真实路径：_resolve_model + LLMClient.call_text。"""
    calls: list[dict] = []
    resolved = SimpleNamespace(
        configured=True, fast_model="fake-fast", strong_model="fake-fast",
        source="test", base_url="http://127.0.0.1:9/v1", api_key="test-key")
    monkeypatch.setattr(core, "_resolve_model", lambda *a, **k: (resolved, ""))
    state = {"result": _result("Hello from the fake gateway.")}

    def fake_call_text(self, messages_, *, model, max_tokens=900, timeout=None, **kw):
        calls.append({"messages": messages_, "model": model,
                      "max_tokens": max_tokens, "timeout": timeout})
        outcome = state["result"]
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    monkeypatch.setattr(LLMClient, "call_text", fake_call_text)
    return SimpleNamespace(calls=calls, state=state)


def _post(client: TestClient, text: str = ZH_TEXT, **extra):
    return client.post("/api/translate", headers=H,
                        json={"text": text, "target_language": "en", **extra})


def _cache_count(client: TestClient, key: str | None = None) -> int:
    db = client.app.state.db
    if key is None:
        return int(db.one("SELECT COUNT(*) AS n FROM translation_cache")["n"])
    return int(db.one(
        "SELECT COUNT(*) AS n FROM translation_cache WHERE cache_key = ?", (key,))["n"])


def _admin_ids(client: TestClient) -> tuple[str, str]:
    row = client.app.state.db.one(
        "SELECT id, tenant_id FROM users WHERE username = ?", ("jamespang",))
    return str(row["tenant_id"]), str(row["id"])


# ---------------------------------------------------------------------------
# 1. 成功路径 + 持久缓存
# ---------------------------------------------------------------------------
def test_gateway_success_writes_cache_and_second_request_hits_cache(
        client: TestClient, gateway) -> None:
    login_admin(client)
    r1 = _post(client)
    assert r1.status_code == 200, r1.text
    body1 = r1.json()
    assert body1["text"] == "Hello from the fake gateway."
    assert body1["cached"] is False and body1["skipped"] is False
    assert len(gateway.calls) == 1
    # 提示词走真实 build_gateway_prompt：固定指令 + 原文单独一条 user 消息
    msgs = gateway.calls[0]["messages"]
    assert msgs[0]["role"] == "system" and "Translate the text as written" in msgs[0]["content"]
    assert msgs[-1] == {"role": "user", "content": ZH_TEXT}
    # 缓存真实落库，且租户+用户双收窄
    tenant_id, user_id = _admin_ids(client)
    row = client.app.state.db.one(
        "SELECT * FROM translation_cache WHERE cache_key = ?", (CACHE_KEY,))
    assert row is not None
    assert row["tenant_id"] == tenant_id and row["user_id"] == user_id
    assert row["translated_text"] == "Hello from the fake gateway."

    r2 = _post(client)
    assert r2.status_code == 200, r2.text
    body2 = r2.json()
    assert body2["cached"] is True
    assert body2["text"] == "Hello from the fake gateway."
    assert len(gateway.calls) == 1  # 命中缓存不再调模型


# ---------------------------------------------------------------------------
# 2. 截断译文：拒绝 + 零缓存（宪法 V）
# ---------------------------------------------------------------------------
def test_truncated_translation_rejected_and_not_cached(client: TestClient, gateway) -> None:
    login_admin(client)
    gateway.state["result"] = _result("This is a half-translated sent", truncated=True)
    r = _post(client)
    assert r.status_code == 502, r.text
    assert r.json()["error"]["code"] == "translation_invalid_response"
    assert _cache_count(client) == 0  # 直接查 DB：截断译文绝不落库

    # 失败不是终局：模型恢复后重试必须成功，且证明刚才没被缓存污染
    gateway.state["result"] = _result("A complete translation.")
    r2 = _post(client)
    assert r2.status_code == 200, r2.text
    assert r2.json()["cached"] is False
    assert r2.json()["text"] == "A complete translation."
    assert len(gateway.calls) == 2


# ---------------------------------------------------------------------------
# 3. 空译文 / 纯空白：拒绝 + 零缓存
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("bad", ["", "   \n\t  "], ids=["empty", "whitespace"])
def test_empty_translation_rejected_and_not_cached(client: TestClient, gateway, bad) -> None:
    login_admin(client)
    gateway.state["result"] = _result(bad)  # ok=True 但正文为空
    r = _post(client)
    assert r.status_code == 502, r.text
    assert r.json()["error"]["code"] == "translation_invalid_response"
    assert _cache_count(client) == 0
    # 重试不被空串缓存挡死
    gateway.state["result"] = _result("Recovered translation.")
    r2 = _post(client)
    assert r2.status_code == 200, r2.text
    assert r2.json()["cached"] is False
    assert r2.json()["text"] == "Recovered translation."


# ---------------------------------------------------------------------------
# 4. "仅思考无正文"占位：拒绝 + 零缓存
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("truncated", [True, False], ids=["with-truncated-flag", "prefix-only"])
def test_reasoning_only_placeholder_rejected_and_not_cached(
        client: TestClient, gateway, truncated) -> None:
    login_admin(client)
    # client._parse_response 的占位串特征："[仅思考无正文] <思考尾部>"
    gateway.state["result"] = _result(
        "[仅思考无正文] 用户要求把这段中文翻译成英文，我应该……", truncated=truncated)
    r = _post(client)
    assert r.status_code == 502, r.text
    assert r.json()["error"]["code"] == "translation_invalid_response"
    assert _cache_count(client) == 0


# ---------------------------------------------------------------------------
# 5. 超时 → translation_timeout(504)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("mode", ["error-text", "raised"], ids=["llm-error-text", "raised-timeout"])
def test_gateway_timeout_maps_to_translation_timeout(client: TestClient, gateway, mode) -> None:
    login_admin(client)
    if mode == "error-text":
        # LLMClient 重试耗尽后把超时吞进 error 文案（max_retries=0 的真实形态）
        gateway.state["result"] = _result(error=(
            "尝试 1 次仍失败：HTTPSConnectionPool(host='gw.example', port=443): "
            "Read timed out. (read timeout=20.0)"))
    else:
        gateway.state["result"] = requests.exceptions.Timeout("Read timed out")
    r = _post(client)
    assert r.status_code == 504, r.text
    assert r.json()["error"]["code"] == "translation_timeout"
    assert _cache_count(client) == 0


def test_anonymous_timeout_maps_to_translation_timeout(client: TestClient, monkeypatch) -> None:
    login_admin(client)
    from panoptes.agent import general_tools
    from panoptes.platform import translate_api

    monkeypatch.setattr(general_tools, "public_url_error", lambda *a, **k: None)

    def timeout_post(*a, **k):
        raise requests.exceptions.Timeout("connect timed out")

    monkeypatch.setattr(translate_api.requests, "post", timeout_post)
    r = _post(client, provider="bing")
    assert r.status_code == 504, r.text
    assert r.json()["error"]["code"] == "translation_timeout"
    assert _cache_count(client) == 0


# ---------------------------------------------------------------------------
# 6. 缓存隔离：同文本跨用户 / 跨租户不共享
# ---------------------------------------------------------------------------
def test_cache_isolated_across_users_and_tenants(client: TestClient, gateway) -> None:
    db = client.app.state.db
    login_admin(client)
    admin_tenant, admin_user = _admin_ids(client)

    r1 = _post(client)
    assert r1.status_code == 200, r1.text
    assert r1.json()["cached"] is False
    assert len(gateway.calls) == 1

    # 跨租户用户（注册即新租户）：同文本必须重新调模型，不得命中 admin 的缓存
    gateway.state["result"] = _result("Bob's own translation.")
    register_user(client, "tr_bob")
    r2 = _post(client)
    assert r2.status_code == 200, r2.text
    assert r2.json()["cached"] is False
    assert r2.json()["text"] == "Bob's own translation."
    assert len(gateway.calls) == 2

    # 同租户另一用户：同样不共享（缓存键含 user_id）
    repo.create_user(db, tenant_id=admin_tenant, username="tr_carol",
                     password="Passw0rd-123", display_name="Carol", role="member", lang="zh")
    gateway.state["result"] = _result("Carol's own translation.")
    rc = client.post("/api/auth/login", headers=H,
                     json={"username": "tr_carol", "password": "Passw0rd-123"})
    assert rc.status_code == 200, rc.text
    r3 = _post(client)
    assert r3.status_code == 200, r3.text
    assert r3.json()["cached"] is False
    assert r3.json()["text"] == "Carol's own translation."
    assert len(gateway.calls) == 3

    # DB 事实：同一 cache_key 三条记录，(tenant_id, user_id) 各不相同
    rows = db.query(
        "SELECT tenant_id, user_id, translated_text FROM translation_cache WHERE cache_key = ?",
        (CACHE_KEY,))
    assert len(rows) == 3
    pairs = {(row["tenant_id"], row["user_id"]) for row in rows}
    assert len(pairs) == 3
    assert (admin_tenant, admin_user) in pairs

    # admin 回来仍命中**自己的**缓存，且内容没被别人覆盖
    login_admin(client)
    r4 = _post(client)
    assert r4.status_code == 200, r4.text
    assert r4.json()["cached"] is True
    assert r4.json()["text"] == "Hello from the fake gateway."
    assert len(gateway.calls) == 3


# ---------------------------------------------------------------------------
# 7. 空原文 → 422，不调模型、不产生缓存
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("body", [
    {"text": ""}, {"text": "   \n "}, {},
], ids=["empty", "whitespace", "missing"])
def test_empty_text_rejected_422(client: TestClient, gateway, body) -> None:
    login_admin(client)
    r = client.post("/api/translate", headers=H, json={"target_language": "en", **body})
    assert r.status_code == 422, r.text
    assert r.json()["error"]["code"] == "translation_empty_text"
    assert gateway.calls == []
    assert _cache_count(client) == 0


def test_new_error_code_is_bilingual() -> None:
    entry = messages.ERRORS["translation_empty_text"]
    assert entry["zh"].strip() and entry["en"].strip()
    assert messages.audit()["ok"]
