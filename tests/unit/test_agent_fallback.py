"""ReAct is the only execution path; fallback never starts a second answer."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from panoptes.agent import agent_runtime, assistant  # noqa: E402
from panoptes.agent.assistant import Reply  # noqa: E402


class FakeRuntime:
    def __init__(self, reply: Reply):
        self.reply = reply
        self.calls = 0

    def run(self, *args, **kwargs):
        self.calls += 1
        return self.reply


def _call(monkeypatch, runtime):
    def forbidden_second_answer(*args, **kwargs):
        pytest.fail("a second answer executor must not run")

    monkeypatch.setattr(assistant, "answer", forbidden_second_answer)
    return agent_runtime.answer_with_fallback(
        runtime, None, None, None, user_id="u", tenant_id="t", profile_id="",
        lang="zh", context={}, conversation_id="c", text="你好",
        history=[], task_facts="",
    )


def test_react_success_wins_without_second_answer(monkeypatch):
    rt = FakeRuntime(Reply(ok=True, text="ReAct answer", model="fast-model",
                           engine="openjiuwen.ReActAgent",
                           tool_trace=[{"tool": "get_task_status"}]))
    out = _call(monkeypatch, rt)
    assert out.ok and out.text == "ReAct answer"
    assert out.engine == "openjiuwen.ReActAgent"
    assert out.tool_trace[0]["tool"] == "get_task_status"
    assert rt.calls == 1


def test_failure_is_returned_honestly_without_second_answer(monkeypatch):
    rt = FakeRuntime(Reply(ok=False, reason="timeout", error="ReAct loop timed out",
                           engine="openjiuwen.ReActAgent"))
    out = _call(monkeypatch, rt)
    assert not out.ok
    assert out.reason == "timeout"
    assert out.error == "ReAct loop timed out"
    assert out.engine == "openjiuwen.ReActAgent"
    assert rt.calls == 1


def test_disabled_runtime_does_not_noise_the_result(monkeypatch):
    rt = FakeRuntime(Reply(ok=False, reason="disabled", engine="openjiuwen.ReActAgent"))
    out = _call(monkeypatch, rt)
    assert not out.ok
    assert out.reason == "disabled"
    assert out.fallback_reason == ""
    assert rt.calls == 1
