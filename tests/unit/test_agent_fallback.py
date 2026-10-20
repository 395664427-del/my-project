"""ReAct → 单次回答的诚实降级（不联网、零 token）。"""

from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from panoptes.platform import agent_runtime, assistant  # noqa: E402
from panoptes.platform.assistant import Reply  # noqa: E402


class FakeRuntime:
    def __init__(self, reply: Reply):
        self.reply = reply
        self.calls = 0

    def run(self, *args, **kwargs):
        self.calls += 1
        return self.reply


def _call(monkeypatch, runtime):
    monkeypatch.setattr(
        assistant, "answer",
        lambda *a, **kw: Reply(ok=True, text="fallback answer", model="fast-model",
                               input_tokens=10, output_tokens=4, latency_ms=120),
    )
    return agent_runtime.answer_with_fallback(
        runtime, None, None, None, user_id="u", tenant_id="t", profile_id="",
        lang="zh", context={}, conversation_id="c", text="你好",
        history=[], task_facts="",
    )


def test_react_success_wins(monkeypatch):
    rt = FakeRuntime(Reply(ok=True, text="ReAct answer", model="fast-model",
                           engine="openjiuwen.ReActAgent",
                           tool_trace=[{"tool": "get_task_status"}]))
    out = _call(monkeypatch, rt)
    assert out.ok and out.text == "ReAct answer"
    assert out.engine == "openjiuwen.ReActAgent"
    assert out.tool_trace[0]["tool"] == "get_task_status"
    assert rt.calls == 1


def test_failure_falls_back_and_reports_reason(monkeypatch):
    rt = FakeRuntime(Reply(ok=False, reason="timeout", error="ReAct loop timed out",
                           engine="openjiuwen.ReActAgent"))
    out = _call(monkeypatch, rt)
    assert out.ok and out.text == "fallback answer"
    assert out.engine == "chat.completion"
    assert "ReAct loop timed out" in out.fallback_reason


def test_disabled_runtime_does_not_noise_the_fallback(monkeypatch):
    rt = FakeRuntime(Reply(ok=False, reason="disabled", engine="openjiuwen.ReActAgent"))
    out = _call(monkeypatch, rt)
    assert out.ok and out.text == "fallback answer"
    assert out.fallback_reason == "", "显式关闭不是故障，不应在回复里显示回退告警"
