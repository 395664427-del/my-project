"""时序绑定反事实：候选顺序改变 → 细看顺序改变；若不变则显式标记“未验证时序敏感”。"""

from __future__ import annotations

from panoptes.agent.superpod.coordinator import Coordinator, Candidate

def _candidates():
    return [Candidate(node_id="L1.segment:0000", t0=0.0, t1=10.0, activity=0.9),
            Candidate(node_id="L1.segment:0001", t0=10.0, t1=20.0, activity=0.6),
            Candidate(node_id="L1.segment:0002", t0=20.0, t1=30.0, activity=0.3)]


def _run(order):
    seen = []

    def execute(candidate, index):
        seen.append(candidate.node_id)
        return {"status": "ok", "new_evidence": 1,
                "cost": {"calls": 1, "amount": 0.0}}

    outcome = Coordinator(max_rounds=3, min_gain=0.0).run(order, execute, max_calls=3)
    return [row.as_dict()["candidate"] for row in outcome.rounds], seen


def test_reversing_candidate_order_changes_review_order():
    forward, forward_seen = _run(_candidates())
    backward, backward_seen = _run(list(reversed(_candidates())))
    assert forward != backward
    assert forward_seen != backward_seen
    assert forward[0] == "L1.segment:0000"
    assert backward[0] == "L1.segment:0002"


def test_coordinator_records_gain_cost_and_coverage():
    outcome = Coordinator(max_rounds=3, min_gain=0.0).run(
        _candidates(),
        lambda candidate, index: {"status": "ok", "new_evidence": 0,
                                  "cost": {"calls": 1, "amount": None}})
    assert outcome.rounds
    first = outcome.rounds[0].as_dict()
    assert first["coverage_gain_s"] >= 3.0
    assert first["cost_usd"] is None
    assert outcome.stop_reason == "no_new_evidence"
