"""058 P0-D 回归：A4 子勘查切合规会话执行器（杀 legacy 1M 崩溃路径）。

session_child_runner 复用 _make_child_investigation_provider（同一 InvestigationSession+VWM），
不再走 runtime_child_runner 的 plain runtime.run。child_view_from_session_result 从观察信封
重建覆盖图并复用 child_view_from_reply。全 mock，不联网。
"""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from panoptes.agent import agent_runtime, multi_video  # noqa: E402


def _completed_result() -> dict:
    return {
        "child_status": "completed",
        "answer_text": "站台 10–14s 有两人停留。",
        "observation_envelopes": [
            {"typed_payload": {"tool": "zoom", "window": {"t_start": 10.0, "t_end": 14.0},
                               "timestamps": [10.0, 11.0, 12.0], "observation": "两人站立"}},
        ],
        "usage": {"input_tokens": 5000, "output_tokens": 800, "model_calls": 3},
        "child_investigation_id": "inv_child_x",
        "child_trace_ref": {"trace_id": "tr_x"},
        "failure_reason": {},
    }


def test_child_view_from_session_result_completed():
    video = {"id": "v1", "duration_s": 100.0}
    view = multi_video.child_view_from_session_result(
        _completed_result(), video, goal="区域异常", lang="zh")
    assert view["status"] == "completed"
    assert view["video_id"] == "v1"
    assert view["claims"], "completed 应产 claim"
    assert view["fine_windows"], "应从观察信封重建 inspected 窗口"
    assert view["cost"]["input_tokens"] == 5000
    assert view["child_investigation_id"] == "inv_child_x"
    assert view["engine"] == "panoptes.InvestigationSession.child"


def test_child_view_from_session_result_failed_is_honest():
    result = {"child_status": "failed", "answer_text": "", "observation_envelopes": [],
              "usage": {}, "failure_reason": {"zh": "没有证据", "en": "no evidence"}}
    view = multi_video.child_view_from_session_result(
        result, {"id": "v1", "duration_s": 100.0}, goal="q", lang="zh")
    assert view["status"] == "failed"
    assert view["claims"] == []
    assert view["error_zh"] == "没有证据"
    assert view["error_en"] == "no evidence"


def test_session_child_runner_uses_compliant_provider(monkeypatch):
    calls: dict = {}

    def fake_factory(runtime, db, settings, box, **kw):
        calls["factory_kw"] = kw

        def provider(*, lease, request, video, parent_investigation_id, question_zh, question_en):
            calls["lease"] = lease
            calls["request"] = request
            calls["parent"] = parent_investigation_id
            calls["question_zh"] = question_zh
            return _completed_result()

        return provider

    monkeypatch.setattr(agent_runtime, "_make_child_investigation_provider", fake_factory)

    # legacy runtime.run 若被调用则报错——证明 A4 不再走 plain ReAct。
    class _NoLegacyRuntime:
        def run(self, *a, **k):
            raise AssertionError("A4 不得再走 legacy runtime.run（1M 崩溃路径）")

    runner = multi_video.session_child_runner(
        _NoLegacyRuntime(), None, SimpleNamespace(), None,
        tenant_id="t1", user_id="u1", conversation_id="c1", query="区域异常", tier="standard")
    view = runner({"id": "v1", "duration_s": 100.0}, None)
    assert view["status"] == "completed"
    assert calls["request"].window.t_end == 100.0
    assert calls["lease"]["allocated_budget"]["max_model_calls"] > 0
    assert calls["parent"] == "", "A4 子勘查是顶层 root，无父会话（避免伪造 parent 触发 not_found）"
    assert "v1" in calls["question_zh"]
    assert calls["factory_kw"].get("parent_context", {}).get("_child_depth") == 0


def test_session_child_runner_exception_is_honest_failed(monkeypatch):
    def fake_factory(runtime, db, settings, box, **kw):
        def provider(**kwargs):
            raise RuntimeError("session assembly down")
        return provider

    monkeypatch.setattr(agent_runtime, "_make_child_investigation_provider", fake_factory)
    runner = multi_video.session_child_runner(
        object(), None, SimpleNamespace(), None,
        tenant_id="t1", user_id="u1", conversation_id="c1", query="q", tier="standard")
    view = runner({"id": "v1", "duration_s": 100.0}, None)
    assert view["status"] == "failed"
    assert view["reason_code"] == "exception"
    assert view["claims"] == []


def test_child_view_partial_with_evidence_flows_to_fusion():
    result = {
        "child_status": "partial",
        "answer_text": "",
        "observation_envelopes": [
            {"typed_payload": {"tool": "zoom", "window": {"t_start": 10.0, "t_end": 14.0},
                               "timestamps": [10.0, 11.0], "observation": "站台有人停留"}},
        ],
        "usage": {"input_tokens": 3000, "output_tokens": 400},
        "child_investigation_id": "inv_c", "child_trace_ref": {},
        "failure_reason": {"zh": "部分完成", "en": "partial"},
    }
    view = multi_video.child_view_from_session_result(
        result, {"id": "v1", "duration_s": 100.0}, goal="q", lang="zh")
    assert view["status"] == "completed", "partial+证据应流转，不当 failed 丢弃"
    assert view["claims"], "partial 证据应产 claim 进融合"
    assert view["claims"][0]["state"] == "suspected", "候选非确认"
    assert view["child_status"] == "partial"
    assert view.get("partial_note_zh") == "部分完成"
