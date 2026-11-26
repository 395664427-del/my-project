"""平台助手的自由对话（不联网、零 token）。

验三件事：
1. 系统提示只允许引用注入的任务事实，并明确"没有视频不要假装开始分析"；
2. 走的是当前账号解析出来的模型档案，密钥不进入任何返回值；
3. 无模型/调用失败时如实返回原因，且错误信息经过脱敏。
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from panoptes.agent import assistant
from panoptes.llm.client import LLMResult  # noqa: E402
from panoptes.platform import modelconfig  # noqa: E402


def _resolved(**over) -> modelconfig.Resolved:
    base = dict(
        source="user", base_url="https://gw.invalid/v1",
        api_key="sk-secret-DO-NOT-LEAK", fast_model="vision-fast",
        models=["vision-fast", "vision-strong"], strong_model="vision-strong",
    )
    base.update(over)
    return modelconfig.Resolved(**base)


def test_answer_injects_facts_and_history(monkeypatch):
    monkeypatch.setattr(assistant.modelconfig, "resolve", lambda *a, **kw: _resolved())
    captured: dict = {}

    class FakeClient:
        def __init__(self, gateway, cfg):
            captured["gateway"] = gateway
            captured["cfg"] = cfg

        def call_text(self, messages, **kw):
            captured["messages"] = messages
            captured["kw"] = kw
            return LLMResult(text="先上传视频，并告诉我要检查什么。", latency_s=0.42,
                             input_tokens=30, output_tokens=12, model=kw["model"])

    monkeypatch.setattr(assistant, "LLMClient", FakeClient)

    reply = assistant.answer(
        None, None, None, user_id="u_1", profile_id="mp_1", lang="zh",
        text="你能帮我看看吗", history=[{"role": "user", "content": "你好"}],
        task_facts="task_id: t_1\nstatus: 已完成\nevents: 2 total",
    )

    assert reply.ok
    assert reply.model == "vision-fast"
    system = captured["messages"][0]
    assert system["role"] == "system"
    assert "task_id: t_1" in system["content"]
    assert "不要声称" in system["content"]
    assert captured["messages"][-1] == {"role": "user", "content": "你能帮我看看吗"}
    assert captured["messages"][1] == {"role": "user", "content": "你好"}
    assert "sk-secret" not in str(reply) and "sk-secret" not in str(reply.meta())


def test_answer_reports_missing_model(monkeypatch):
    monkeypatch.setattr(
        assistant.modelconfig, "resolve",
        lambda *a, **kw: modelconfig.Resolved(source="none"),
    )

    reply = assistant.answer(None, None, None, user_id="u_1", profile_id="",
                             lang="en", text="hello")

    assert not reply.ok
    assert reply.reason == "no_model"


def test_answer_failure_is_redacted(monkeypatch):
    monkeypatch.setattr(assistant.modelconfig, "resolve", lambda *a, **kw: _resolved())

    class FakeClient:
        def __init__(self, gateway, cfg):
            pass

        def call_text(self, messages, **kw):
            return LLMResult(text="", latency_s=0.1, input_tokens=0, output_tokens=0,
                             model=kw["model"], error="HTTP 401：sk-abcdefghijklmnop 无效")

    monkeypatch.setattr(assistant, "LLMClient", FakeClient)

    reply = assistant.answer(None, None, None, user_id="u_1", profile_id="",
                             lang="zh", text="你好")

    assert not reply.ok and reply.reason == "failed"
    assert "sk-abcdefghijklmnop" not in reply.error
