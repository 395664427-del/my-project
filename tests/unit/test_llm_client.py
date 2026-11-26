"""LLM 客户端的重试与"思考开关"行为（不消耗 token、无网络）。

这两条都是**真实调用打出来的**，不是推演：
1. `glm-5.3-flash` 对 `thinking:{"type":"disabled"}` 直接 400（错误码 1210「该模型始终思考」）——
   而它正是系统默认里的**强模型**。若不处理，P3 连续校验这一档会全线失败。
2. 4xx 是**确定性失败**，重试只会把同一个错再犯两遍并白等 5s+10s 退避；
   之前所有非 5xx/429 的错误都被 `raise_for_status()` 抛成"可重试"，属于错误的容错方向。
"""

from __future__ import annotations

import copy
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from panoptes.config import RunConfig  # noqa: E402
from panoptes.llm.client import LLMClient  # noqa: E402
from panoptes.llm.credentials import Gateway  # noqa: E402


class FakeResponse:
    def __init__(self, status_code: int, payload: dict | None = None, text: str = ""):
        self.status_code = status_code
        self._payload = payload or {}
        self.text = text

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise AssertionError("本期代码应在 raise_for_status 之前分流 4xx")


class FakeSession:
    """记录每次请求的 body，并按脚本返回响应。

    **必须深拷贝**：客户端复用的是同一个 `body` dict（被拒时 `pop("thinking")` 原地改它），
    直接 append 引用会让"第一次的 body"跟着变、断言全部失真（本测试第一版就踩了这个坑）。
    """

    def __init__(self, script: list[FakeResponse]):
        self.script = list(script)
        self.bodies: list[dict] = []

    def post(self, url, json=None, headers=None, timeout=None):  # noqa: A002
        self.bodies.append(copy.deepcopy(json))
        return self.script.pop(0) if self.script else FakeResponse(500)


def make_client(script) -> tuple[LLMClient, FakeSession]:
    client = LLMClient(Gateway(base_url="https://gw.invalid/v1", api_key="sk-test"), RunConfig())
    session = FakeSession(script)
    client._session = session          # 注入测试替身
    return client, session


THINKING_400 = FakeResponse(
    400,
    text='{"error":{"code":"1210","message":"该模型始终思考，不支持关闭思考；请使用 low、high 或 max。"}}',
)
OK_REPLY = FakeResponse(200, {"choices": [{"message": {"content": "红色"}, "finish_reason": "stop"}],
                              "usage": {"prompt_tokens": 12, "completion_tokens": 3}})


def test_thinking_field_is_dropped_when_model_rejects_it():
    client, session = make_client([THINKING_400, OK_REPLY])
    result = client.call_vision(["AAAA"], "描述这张图", model="glm-5.3-flash")

    assert result.ok and result.text == "红色"
    assert len(session.bodies) == 2, "应当只重试一次（去掉字段）"
    assert "thinking" in session.bodies[0], "第一次应带上关闭思考的开关"
    assert "thinking" not in session.bodies[1], "被拒后必须去掉该字段再试"
    assert "glm-5.3-flash" in client._thinking_unsupported


TEMPERATURE_400 = FakeResponse(
    400,
    text='{"error":{"message":"Parameter \'temperature\'=0.2 is not supported for kimi-k3 model.",'
         '"type":"invalid_request_error","code":"invalid_parameter_error"}}',
)


def test_temperature_dropped_when_model_rejects_it():
    client, session = make_client([TEMPERATURE_400, OK_REPLY])
    result = client.call_text([{"role": "user", "content": "hi"}], model="kimi-k3", temperature=0.2)
    assert result.ok and result.text == "红色"
    assert len(session.bodies) == 2, "去掉 temperature 兼容性重发一次"
    assert "temperature" in session.bodies[0]
    assert "temperature" not in session.bodies[1]


def test_temperature_probe_does_not_consume_retry_budget():
    client = LLMClient(Gateway(base_url="https://gw.invalid/v1", api_key="sk-test"),
                       RunConfig(max_retries=1))
    session = FakeSession([TEMPERATURE_400, OK_REPLY])
    client._session = session
    result = client.call_text([{"role": "user", "content": "hi"}], model="kimi-k3", temperature=0.2)
    assert result.ok, "max_retries=1 时兼容性探测不应耗尽重试"
    assert "temperature" not in session.bodies[1]


def test_model_is_remembered_so_later_calls_skip_the_probe():
    client, session = make_client([THINKING_400, OK_REPLY, OK_REPLY])
    client.call_vision(["AAAA"], "第一窗", model="glm-5.3-flash")
    session.bodies.clear()
    result = client.call_vision(["AAAA"], "第二窗", model="glm-5.3-flash")

    assert result.ok
    assert len(session.bodies) == 1, "同一模型第二次调用不应再白试一次"
    assert "thinking" not in session.bodies[0], "已记住的模型后续调用直接不带该字段"


def test_call_text_sends_plain_messages():
    client, session = make_client([OK_REPLY])
    result = client.call_text(
        [{"role": "system", "content": "你是助手"},
         {"role": "user", "content": "你好"}],
        model="deepseek-v4.1-flash",
    )

    assert result.ok and result.text == "红色"
    body = session.bodies[0]
    assert body["model"] == "deepseek-v4.1-flash"
    assert body["messages"][1] == {"role": "user", "content": "你好"}
    assert "image_url" not in str(body), "纯文本调用不应混入图像载荷"


def test_thinking_probe_does_not_consume_retry_budget():
    """max_retries=1 的对话调用也不能因为一次兼容性探测直接放弃。"""
    client = LLMClient(Gateway(base_url="https://gw.invalid/v1", api_key="sk-test"),
                       RunConfig(max_retries=1))
    session = FakeSession([THINKING_400, OK_REPLY])
    client._session = session

    result = client.call_text([{"role": "user", "content": "你好"}], model="glm-5.3-flash")

    assert result.ok and result.text == "红色"
    assert len(session.bodies) == 2
    assert "thinking" not in session.bodies[1]


def test_zero_max_retries_still_makes_one_attempt():
    """0 是“不重试”，不是“不调用”；否则 A2/intent 会被误报为模型失败。"""
    client = LLMClient(Gateway(base_url="https://gw.invalid/v1", api_key="sk-test"),
                       RunConfig(max_retries=0))
    session = FakeSession([OK_REPLY])
    client._session = session

    result = client.call_text([{"role": "user", "content": "你好"}], model="deepseek-v4.1-flash")

    assert result.ok and result.text == "红色"
    assert len(session.bodies) == 1
    assert result.attempts == 1


def test_other_models_still_send_the_thinking_switch():
    client, session = make_client([OK_REPLY])
    client.call_vision(["AAAA"], "描述", model="deepseek-v4.1-flash")
    assert session.bodies[0].get("thinking") == {"type": "disabled"}


def test_plain_4xx_is_not_retried():
    """参数/权限类错误是确定的：重试三次只是把同一个错再犯三遍。"""
    client, session = make_client([
        FakeResponse(400, text='{"error":{"message":"max_tokens too large"}}'),
        OK_REPLY, OK_REPLY,
    ])
    result = client.call_vision(["AAAA"], "描述", model="some-model")

    assert not result.ok
    assert result.attempts == 1, "4xx 不应重试"
    assert len(session.bodies) == 1
    assert "max_tokens too large" in result.error, "网关原话要带回来供诊断"


def test_server_error_is_retried(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda *_: None)      # 不退避等待
    client, session = make_client([FakeResponse(500), OK_REPLY])
    result = client.call_vision(["AAAA"], "描述", model="m")

    assert result.ok and result.attempts == 2
    assert len(session.bodies) == 2


def test_payload_limit_is_a_hard_stop():
    from panoptes.llm.client import PayloadLimitError

    client, _ = make_client([OK_REPLY])
    with pytest.raises(PayloadLimitError):
        client.call_vision(["A"] * (client._cfg.max_frames_per_call + 1), "描述", model="m")


def test_cache_key_separates_gateways_with_the_same_model_name():
    """同一个模型名可能来自不同网关（用户 A 走火山、用户 B 走智谱）。

    缓存键必须含网关身份，否则 B 的任务会命中 A 的网关产出的缓存，
    而运行记录把结论记在 B 的模型名下——归因错了且看不出来。
    """
    from panoptes.llm.cache import cache_key

    common = dict(video_hash="v:100", t_start=0.0, t_end=5.0, fps=10.0, width=640,
                  prompt_version="v-sweep@1.0", model="glm-5.3-flash")
    k1 = cache_key(**common, gateway="aaaaaaaa")
    k2 = cache_key(**common, gateway="bbbbbbbb")
    assert k1 != k2, "不同网关必须不共用缓存条目"
    assert cache_key(**common, gateway="aaaaaaaa") == k1, "同一网关同一输入要稳定命中"


def test_gateway_id_does_not_leak_the_credential():
    from panoptes.llm.credentials import Gateway

    a = LLMClient(Gateway(base_url="https://ark.invalid/v1", api_key="sk-secret-A"), RunConfig())
    b = LLMClient(Gateway(base_url="https://ark.invalid/v1", api_key="sk-secret-B"), RunConfig())
    c = LLMClient(Gateway(base_url="https://other.invalid/v1", api_key="sk-secret-A"), RunConfig())
    assert a.gateway_id == b.gateway_id, "同一网关（不同密钥）应视为同一身份"
    assert a.gateway_id != c.gateway_id
    assert "sk-secret" not in a.gateway_id and a.gateway_id.isalnum()


def test_build_content_requests_high_detail_by_default():
    high = LLMClient.build_content(["AAAA"], "描述")
    assert high[0] == {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,AAAA", "detail": "high"}}
    assert high[1] == {"type": "text", "text": "描述"}
    batch = LLMClient.build_content(["A"] * 16, "批量描述")
    assert batch[0] == {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,A"}}
    plain = LLMClient.build_content(["AAAA"], "描述", detail=None)
    assert plain[0] == {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,AAAA"}}
