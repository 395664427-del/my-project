"""052 D7（T016）：完成门 fail-closed 收口。

剩余调用次数不可知（known_rems 为空）时不再跳过覆盖检查直接判 answered
（现状红：fail-open）；剩余已知且 <3 时仍评估缺口，返回 partial 并注明预算不足。
任何存在缺口的分支不得返回 answered（宪法 V）。
"""
from __future__ import annotations

from types import SimpleNamespace

from panoptes.agent.session import runtime as session_runtime
from panoptes.agent.session.runtime import SessionRuntimeAdapter


def _fake_self(rem_inv, rem_ws, *, duration=30.0):
    return SimpleNamespace(
        _stop_decision=None,
        stop_policy=object(),                     # 非 None → 进入评估
        working_set=SimpleNamespace(
            question_graph=SimpleNamespace(required_open_question_ids=("q1",)),
            hypothesis_set=SimpleNamespace(hypotheses=()),
            budget_ledger=rem_ws,
        ),
        observations=SimpleNamespace(accepted_invocations=["i1", "i2"]),
        invocations=SimpleNamespace(ledger=rem_inv),
        _reopen_feedback=[],
        _obs_count_at_reopen=0,
        _obs_count_at_falsification=None,
        _effort_profile=SimpleNamespace(short_clip_min_coverage_ratio=0.85),
        _video_duration_s=duration,
        _l0_candidate_windows=[],
        _ambiguity_hints=[],
        _zoom_call_count=0,
    )


def _with_gap_stubs(monkeypatch):
    monkeypatch.setattr(
        session_runtime, "_short_clip_uninspected_gaps",
        lambda *a, **k: [(1.0, 9.0)])
    monkeypatch.setattr(
        session_runtime, "_long_clip_completion_gap", lambda *a, **k: None)


def test_unknown_remaining_calls_still_blocks_on_gap(monkeypatch):
    _with_gap_stubs(monkeypatch)
    fake = _fake_self(rem_inv=None, rem_ws=None)   # 余额不可知
    verdict = SessionRuntimeAdapter._live_completion_evaluator(
        fake, {"inspect_video_window"})
    assert verdict.status != "answered"            # 现状红：直接 answered
    assert verdict.status == "partial"


def test_low_remaining_calls_report_partial_with_reason(monkeypatch):
    _with_gap_stubs(monkeypatch)
    fake = _fake_self(rem_inv=2, rem_ws=None)      # 已知剩余 2 < 3
    verdict = SessionRuntimeAdapter._live_completion_evaluator(
        fake, {"inspect_video_window"})
    assert verdict.status == "partial"
    assert verdict.reasons and verdict.reasons[0]["code"] == "visual_coverage_gap_uninspected"


def test_no_gap_still_answers(monkeypatch):
    monkeypatch.setattr(
        session_runtime, "_short_clip_uninspected_gaps", lambda *a, **k: [])
    monkeypatch.setattr(
        session_runtime, "_long_clip_completion_gap", lambda *a, **k: None)
    fake = _fake_self(rem_inv=None, rem_ws=None)
    verdict = SessionRuntimeAdapter._live_completion_evaluator(
        fake, {"inspect_video_window"})
    assert verdict.status == "answered"            # 无缺口时不拦截（行为不变）
