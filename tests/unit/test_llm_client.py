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


def test_model_is_remembered_so_later_calls_skip_the_probe():
    client, session = make_client([THINKING_400, OK_REPLY, OK_REPLY])
    client.call_vision(["AAAA"], "第一窗", model="glm-5.3-flash")
    session.bodies.clear()
    result = client.call_vision(["AAAA"], "第二窗", model="glm-5.3-flash")

    assert result.ok
    assert len(session.bodies) == 1, "同一模型第二次调用不应再白试一次"
    assert "thinking" not in session.bodies[0], "已记住的模型后续调用直接不带该字段"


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
