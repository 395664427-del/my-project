"""055 修复轮 item 1b：wrap-up 综合观察收集缺口回归。

真实 4 路 HGN 30min 聊天异步勘查终答泄漏重入前导语（无时间锚点）、claims=0：
``_synthesis_trigger_reason`` 开头 ``if not items: return ""`` 短路——
``_collect_observations_for_wrapup`` 只读 C0/WorkingSet/041 projection，本轮观察
未摄入这些存储时收集为空，证据驱动综合不触发。

修复：保存本轮 harness 结果 ``_last_harness_result``，``_collect`` 末尾经模块级
``_harness_result_observation_envelopes`` 从 tool_trace/rail_events 兜底收集真实
观察喂 ``_ingest_env``。本测试以最小可测单元（object.__new__ 适配器 + 注入属性）
验证收集与触发，mock 不依赖真实网关。
"""
from __future__ import annotations

import threading
import types

import pytest

from panoptes.agent.session.runtime import (
    SessionRuntimeAdapter,
    _harness_result_observation_envelopes,
)

pytestmark = pytest.mark.unit


class _ObsStub:
    def __init__(self, projection=None, coverage_cube=None):
        self._projection = projection or {"invocations": {}}
        self.ledger = None
        self.working_set = types.SimpleNamespace(
            coverage_cube=(coverage_cube if coverage_cube is not None else {}), revision=1)

    def projection(self):
        return self._projection


def _make_adapter(*, tool_trace=None, rail_events=None, projection=None,
                  c0=None, coverage_cube=None):
    """构造最小 SessionRuntimeAdapter，仅注入 _collect/_trigger 所需属性。

    working_set 是只读 property（读 observations.working_set），故经 stub 注入。
    """
    a = object.__new__(SessionRuntimeAdapter)
    a._state_lock = threading.Lock()
    a._c0_observations = dict(c0 or {})
    a.observations = _ObsStub(projection, coverage_cube)
    a._active_harness_budget = None
    a._last_harness_result = types.SimpleNamespace(
        tool_trace=list(tool_trace or []), rail_events=list(rail_events or []))
    return a


def _preamble_result(text="I'll re-check the disputed points with direct visual evidence."):
    return types.SimpleNamespace(text=text, ok=True, reason="", error="")


# --- 模块级提取助手 ---------------------------------------------------------

def test_helper_none_result_returns_empty():
    assert _harness_result_observation_envelopes(None) == []


def test_helper_rich_envelope_passthrough():
    env = {"evidence": {"id": "obs_x"},
           "typed_payload": {"observation": "两人走在路基上", "tool": "zoom",
                             "window": {"t_start": 10.0, "t_end": 11.9}}}
    out = _harness_result_observation_envelopes(types.SimpleNamespace(tool_trace=[env]))
    assert len(out) == 1
    assert out[0]["typed_payload"]["observation"] == "两人走在路基上"


def test_helper_observed_event_observations_array():
    entry = {"executed_event_id": "evt_1", "observations": [
        {"evidence": {"id": "obs_a"}, "observation_type": "detection",
         "typed_payload": {"observation": "站台有人", "tool": "detect_window"}},
        {"evidence": {"id": "obs_b"}, "typed_payload": {"observation": "轨道无人"}},
    ]}
    out = _harness_result_observation_envelopes(types.SimpleNamespace(tool_trace=[entry]))
    assert {e["evidence"]["id"] for e in out} == {"obs_a", "obs_b"}


def test_helper_minimal_summary_with_window():
    entry = {"tool": "zoom", "ok": True, "summary": "zoom 10.0-11.9s 12 frames",
             "stage": "P5", "cost_kind": "model"}
    out = _harness_result_observation_envelopes(types.SimpleNamespace(tool_trace=[entry]))
    assert len(out) == 1
    tp = out[0]["typed_payload"]
    assert tp["observation"] == "zoom 10.0-11.9s 12 frames"
    assert tp["window"] == {"t_start": 10.0, "t_end": 11.9}


@pytest.mark.parametrize("summary", [
    "invocation_rejected: ", "observation_not_found: ", "budget_exceeded:tool_calls",
    "policy_denied: ", "unavailable", "detect_window",  # 裸工具名非观察
    "", "   ",
])
def test_helper_skips_non_observation_summaries(summary):
    entry = {"tool": "detect_window", "ok": True, "summary": summary}
    assert _harness_result_observation_envelopes(
        types.SimpleNamespace(tool_trace=[entry])) == []


def test_helper_skips_failed_ok_false():
    entry = {"tool": "zoom", "ok": False, "summary": "zoom 1.0-2.0s 3 frames"}
    assert _harness_result_observation_envelopes(
        types.SimpleNamespace(tool_trace=[entry])) == []


def test_helper_reads_rail_events_too():
    env = {"evidence": {"id": "obs_r"}, "typed_payload": {"observation": "rail 观察"}}
    out = _harness_result_observation_envelopes(
        types.SimpleNamespace(tool_trace=[], rail_events=[env]))
    assert len(out) == 1


# --- _collect_observations_for_wrapup --------------------------------------

def test_collect_rich_envelope_non_empty():
    a = _make_adapter(tool_trace=[{
        "evidence": {"id": "obs_1"},
        "typed_payload": {"observation": "两人走在路基上，未踩钢轨", "tool": "zoom",
                          "window": {"t_start": 10.0, "t_end": 11.9}}}])
    items = a._collect_observations_for_wrapup()
    assert len(items) == 1
    assert items[0]["text"] == "两人走在路基上，未踩钢轨"
    assert items[0]["t_start"] == 10.0 and items[0]["t_end"] == 11.9


def test_collect_empty_without_observations():
    a = _make_adapter(tool_trace=[
        {"tool": "inspect_video_window", "ok": True, "summary": "invocation_rejected: "},
        {"tool": "recall_observation", "ok": True, "summary": "observation_not_found: "},
        {"tool": "detect_window", "ok": True, "summary": "detect_window"},
    ])
    assert a._collect_observations_for_wrapup() == []


def test_collect_dedup_by_observation_id():
    env = {"evidence": {"id": "obs_dup"},
           "typed_payload": {"observation": "重复观察", "tool": "zoom"}}
    a = _make_adapter(tool_trace=[env, env])
    assert len(a._collect_observations_for_wrapup()) == 1


def test_collect_merges_with_c0_source():
    a = _make_adapter(
        c0={"obs_c0": {"observation": "C0 观察", "tool": "visual",
                       "window": {"t_start": 0.0, "t_end": 5.0}}},
        tool_trace=[{"evidence": {"id": "obs_h"},
                     "typed_payload": {"observation": "harness 观察", "tool": "zoom",
                                       "window": {"t_start": 10.0, "t_end": 12.0}}}])
    items = a._collect_observations_for_wrapup()
    assert {i["observation_id"] for i in items} == {"obs_c0", "obs_h"}


# --- _synthesis_trigger_reason ---------------------------------------------

def test_trigger_fires_for_anchorless_preamble_with_real_observations():
    a = _make_adapter(tool_trace=[{
        "evidence": {"id": "obs_1"},
        "typed_payload": {"observation": "站台候车约 6 人，秩序正常", "tool": "detect_window",
                          "window": {"t_start": 0.0, "t_end": 30.0}}}])
    reason = a._synthesis_trigger_reason(_preamble_result())
    assert reason != ""
    assert reason in {"answer_lacks_observation_citations", "unfinished_tool_preamble"}


def test_trigger_empty_when_no_observations():
    a = _make_adapter(tool_trace=[
        {"tool": "inspect_video_window", "ok": True, "summary": "invocation_rejected: "}])
    assert a._synthesis_trigger_reason(_preamble_result()) == ""


def test_trigger_minimal_summary_real_observation_fires():
    a = _make_adapter(tool_trace=[
        {"tool": "zoom", "ok": True, "summary": "zoom 10.0-11.9s 12 frames"}])
    assert a._synthesis_trigger_reason(_preamble_result()) != ""
