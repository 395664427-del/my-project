"""P0-6：planner 的每次模型调用都进 usage（含失败），未知用量不写 0。"""

from __future__ import annotations

import json

from panoptes.agent.loop.planner import Planner
from panoptes.agent.loop.service import budget_dims
from panoptes.agent.loop.state import InvestigationState
from panoptes.llm.client import LLMResult


class _Client:
    def __init__(self, results: list[LLMResult | Exception]) -> None:
        self.results = list(results)
        self.calls = 0

    def call_text(self, messages, *, model, **kwargs):
        self.calls += 1
        item = self.results.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def _action_payload() -> str:
    return json.dumps({
        "op": "catalog",
        "args": {"span": {"t_start": 0, "t_end": 60}},
        "why": {"text": "先读目录", "lang": "zh"},
        "expect": {"text": "拿到镜头清单", "lang": "zh"},
        "purpose": "explore",
    }, ensure_ascii=False)


def test_make_plan_records_usage() -> None:
    client = _Client([LLMResult(text=json.dumps([
        {"question_zh": "谁拿走了包", "question_en": "who took the bag"}], ensure_ascii=False),
        latency_s=0.2, input_tokens=300, output_tokens=40, model="m")]
    )
    planner = Planner(client, "m")
    planner.make_plan(question="q", view_text="v", duration_s=60.0)
    assert len(planner.usage) == 1
    assert planner.usage[0]["role"] == "make_plan"
    assert planner.usage[0]["input_tokens"] == 300
    assert planner.usage[0]["status"] == "ok"


def test_failed_call_is_recorded_with_error_status() -> None:
    planner = Planner(_Client([RuntimeError("boom")]), "m")
    assert planner.make_plan(question="q", view_text="v", duration_s=60.0) == []
    assert planner.usage[0]["status"] == "error"
    assert planner.usage[0]["input_tokens"] is None


def test_next_action_records_usage() -> None:
    client = _Client([LLMResult(text=_action_payload(), latency_s=0.3,
                                input_tokens=500, output_tokens=80, model="m")])
    planner = Planner(client, "m")
    state = InvestigationState.new(
        question="q", lang="zh", video_id="v1", duration_s=60.0, fps_measured=25.0,
        preset="standard", budget_dims=budget_dims(None, "standard"), threshold=0.8)
    action = planner.next_action(question="q", view_text="v", state=state)
    assert action and action["op"] == "catalog"
    assert planner.usage[0]["role"] == "next_action"
    assert planner.usage[0]["wall_ms"] == 300.0
