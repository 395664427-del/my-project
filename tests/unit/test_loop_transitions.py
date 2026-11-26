"""032 内核：五转移的分支测试（T022–T025 / T031）。

重点不是"快乐路径能跑"，而是**五道闸门每一道都真的会拦**，以及四态判定与证据闸门
不会在边界上放水。每个拒绝都必须带原因码——否则统计不出"它为什么没看这里"。
"""

from __future__ import annotations

import pytest

from panoptes.agent.loop import coverage as cov_mod
from panoptes.agent.loop import execute as execute_mod
from panoptes.agent.loop import schema as contract
from panoptes.agent.loop import transitions as tr
from panoptes.agent.loop import triplet
from panoptes.agent.loop.ports import NullPorts
from panoptes.agent.loop.state import InvestigationState

DURATION = 120.0


def _state(**kwargs) -> InvestigationState:
    return InvestigationState.new(question="有没有值得看的事", lang="zh", video_id="v1",
                                 duration_s=DURATION, fps_measured=10.0, **kwargs)


def _running(**kwargs) -> InvestigationState:
    return _state(**kwargs).start(first_op="catalog", coverage_ratio=1.0)


def _focus(t0: float = 10.0, t1: float = 16.0, purpose: str = "explore") -> dict:
    return {"op": "focus", "args": {"span": {"t_start": t0, "t_end": t1}, "fps": 8},
            "why": {"text": "目录提示这里有事", "lang": "zh"},
            "expect": {"text": "看到细节", "lang": "zh"}, "purpose": purpose}


# ---------------------------------------------------------------------------
# decide：五道闸门
# ---------------------------------------------------------------------------

def test_decide_rejects_invalid_contract() -> None:
    decision = tr.decide(_running(), {"op": "hover", "args": {}, "why": "x", "expect": "y"})
    assert not decision.accepted and decision.rejection == "tool_not_allowed"
    assert decision.state.steps[-1]["decision"] == "rejected"


def test_decide_rejects_primitive_outside_role() -> None:
    verifier = InvestigationState.new(question="q", lang="zh", video_id="v1",
                                      duration_s=DURATION, fps_measured=10.0,
                                      role_id="verifier").start(first_op="catalog", coverage_ratio=1.0)
    decision = tr.decide(verifier, _focus())
    assert not decision.accepted and decision.rejection == "tool_not_allowed"
    assert "不可用原语" in decision.detail_zh


def test_decide_requires_free_signal_first() -> None:
    """宪法 II：还没做零 token 扫描就调视觉，直接拒绝。"""
    decision = tr.decide(_state(), _focus())
    assert not decision.accepted and decision.rejection == "tool_not_allowed"
    assert "零 token" in decision.detail_zh


def test_decide_rejects_span_out_of_scope() -> None:
    decision = tr.decide(_running(), _focus(100.0, DURATION + 30.0))
    assert decision.rejection == "span_out_of_scope"


def test_decide_rejects_missing_span() -> None:
    decision = tr.decide(_running(), {"op": "catalog", "args": {},
                                      "why": {"text": "x", "lang": "zh"},
                                      "expect": {"text": "y", "lang": "zh"}})
    assert decision.rejection == "tool_not_allowed"


def test_decide_accepts_then_rejects_repeat() -> None:
    state = _running()
    ports = NullPorts()
    first = tr.decide(state, _focus(10.0, 16.0))
    assert first.accepted
    state = execute_mod.merge_observation(
        first.state, execute_mod.execute(first.action, first.state, ports), first.action)
    again = tr.decide(state, _focus(11.0, 17.0))
    assert not again.accepted and again.rejection == "already_looked"
    assert "复核" in again.detail_zh


def test_decide_allows_repeat_when_purpose_is_verify() -> None:
    state = _running()
    ports = NullPorts()
    first = tr.decide(state, _focus(10.0, 16.0))
    state = execute_mod.merge_observation(
        first.state, execute_mod.execute(first.action, first.state, ports), first.action)
    again = tr.decide(state, _focus(10.0, 16.0, purpose="verify"))
    assert again.accepted, again.detail_zh


def test_decide_rejects_when_budget_exhausted() -> None:
    state = _running()
    data = state.to_dict()
    data["budget"]["dims"]["frames"] = {"total": 4.0, "used": 4.0}
    decision = tr.decide(InvestigationState(data), _focus())
    assert decision.rejection == "budget_exhausted"
    assert "预算" in decision.detail_zh


def test_decide_reports_extension_locked() -> None:
    state = _running()
    data = state.to_dict()
    data["budget"]["dims"]["frames"] = {"total": 4.0, "used": 4.0}
    data["budget"]["extension_locked"] = True
    decision = tr.decide(InvestigationState(data), _focus())
    assert decision.rejection == "extension_locked"


# ---------------------------------------------------------------------------
# check：四态
# ---------------------------------------------------------------------------

def _with_finding(state: InvestigationState, *, status: str = "confirmed",
                  with_evidence: bool = True) -> InvestigationState:
    data = state.to_dict()
    obs = {"observation_id": "obs_1", "op": "focus", "tool": "focus",
           "span": {"t_start": 1.0, "t_end": 2.0},
           "frames": {"start": 10, "end": 20, "count": 10},
           "source": {"kind": "vision", "ref": "focus"},
           "payload": {"summary": {"text": "一个人倒地", "lang": "zh"}, "quotes": [], "fields": {}},
           "cost": {"tokens": 0, "wall_ms": 0, "cpu_s": 0, "frames": 0},
           "budget_left": {"tokens": 0, "wall_s": 0, "cpu_s": 0, "frames": 0},
           "coverage_delta": {"inspected": [], "indexed": [], "failed": []},
           "purpose": "explore", "degraded": None, "ts": "2026-11-09T00:00:00Z"}
    data["observations"].append(obs)
    data["visited"].append({"visited_id": "vis_1", "t_start": 1.0, "t_end": 2.0,
                            "op": "focus", "purpose": "explore", "step_seq": 1,
                            "observation_id": "obs_1"})
    data["findings"].append({
        "finding_id": "fnd_1", "statement_zh": "一人倒地", "statement_en": "one person fell",
        "kind": "conclusion", "t_start": 1.0, "t_end": 2.0, "status": status,
        "evidence": [{"observation_id": "obs_1"}] if with_evidence else [],
        "revision": 1,
    })
    return InvestigationState(data)


def test_check_insufficient_without_evidence() -> None:
    assert tr.check(_running())["verdict"] == "insufficient"


def test_check_sufficient_when_findings_complete() -> None:
    state = _with_finding(_running())
    assert tr.check(state)["verdict"] == "sufficient"


def test_check_contradiction_when_conflict_flagged() -> None:
    state = _with_finding(_running(), status="conflict")
    assert tr.check(state)["verdict"] == "contradiction"


def test_check_premise_false() -> None:
    state = _running()
    data = state.to_dict()
    data["falsified"].append({"hypothesis_id": "hyp_1", "kind": "premise",
                              "statement_zh": "画面里有红绿灯", "status": "refuted",
                              "evidence_ids": ["obs_1"]})
    assert tr.check(InvestigationState(data))["verdict"] == "premise_false"


def test_check_insufficient_when_coverage_incomplete_and_no_findings() -> None:
    verdict = tr.check(_running())
    assert verdict["verdict"] == "insufficient"
    assert "coverage_incomplete" in verdict["missing"] or verdict["missing"]


# ---------------------------------------------------------------------------
# answer：证据闸门与缺口对账
# ---------------------------------------------------------------------------

def test_answer_rejects_empty_claims() -> None:
    with pytest.raises(ValueError, match="empty_answer"):
        tr.answer(_running(), claims=[], decision="finish")


def test_answer_rejects_claim_without_evidence() -> None:
    claim = tr.build_claim(statement_zh="有车", statement_en="a car", t_start=1.0, t_end=2.0,
                           evidence=[])
    with pytest.raises(ValueError, match="evidence_required"):
        tr.answer(_running(), claims=[claim], decision="finish")


def test_answer_rejects_no_anomaly_with_gaps() -> None:
    claim = tr.build_claim(statement_zh="未发现异常", statement_en="nothing found",
                           t_start=0.0, t_end=DURATION, evidence=[{"observation_id": "obs_1"}],
                           kind="no_anomaly")
    with pytest.raises(ValueError, match="no_anomaly_requires_full_coverage"):
        tr.answer(_running(), claims=[claim], decision="finish")


def test_answer_is_valid_and_gaps_match_coverage() -> None:
    state = _with_finding(_running())
    claim = tr.build_claim(statement_zh="12:41 一人倒地", statement_en="one person fell at 12:41",
                           t_start=10.0, t_end=16.0,
                           evidence=[{"t_start": 10.0, "t_end": 16.0,
                                      "observation_id": "obs_1",
                                      "source": {"kind": "vision", "ref": "focus"},
                                      "frame_range": {"start": 100, "end": 160}}],
                           measurement=triplet.not_applicable(
                               "测试结论不涉及定量测量", "test claim carries no measurement"),
                           model_quotes=["画面左侧一人倒地"])
    payload = tr.answer(state, claims=[claim], decision="finish")
    contract.validate(payload, "answer")
    assert payload["gaps_total_s"] == pytest.approx(cov_mod.gaps_total_seconds(state.coverage))
    assert len(payload["gaps"]) == len(cov_mod.gaps(state.coverage))


def test_build_claim_forces_fnd_prefix() -> None:
    claim = tr.build_claim(statement_zh="x", statement_en="x", t_start=0.0, t_end=1.0,
                           evidence=[{"observation_id": "obs_1"}], claim_id="abc")
    assert claim["claim_id"].startswith("fnd_")


def test_estimate_cost_scales_with_window() -> None:
    small = tr.estimate_cost(_focus(0.0, 5.0), _running())
    large = tr.estimate_cost(_focus(0.0, 50.0), _running())
    assert large["frames"] >= small["frames"]
    assert tr.estimate_cost({"op": "catalog", "args": {"span": {"t_start": 0, "t_end": 9}}},
                            _running())["tokens"] == 0


# ---------------------------------------------------------------------------
# 双语文案（宪法 IV / T045）
# ---------------------------------------------------------------------------

def test_every_status_and_rejection_has_both_languages() -> None:
    from panoptes.agent.loop import labels

    for name, table in labels.all_tables().items():
        assert table, name
        for key, pair in table.items():
            assert len(pair) == 2 and all(pair), f"{name}.{key} 缺翻"
            assert pair[0] != pair[1], f"{name}.{key} 中英相同，疑似没翻"


def test_missing_label_is_visible_not_silent() -> None:
    from panoptes.agent.loop import labels

    assert labels.status_label("nope", "zh").startswith("missing_label:")
    assert labels.status_label("answered", "en") == "answered"
    assert labels.status_label("answered", "zh") == "已作答"


def test_all_transition_statuses_are_labelled() -> None:
    from panoptes.agent.loop import labels
    from panoptes.agent.loop.state import STATUSES

    for status in STATUSES:
        assert labels.status_label(status) .startswith("missing_label:") is False
