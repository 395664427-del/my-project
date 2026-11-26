"""030 编译器：拓扑序 + 依赖分层 + 预算快照。"""

from __future__ import annotations

from panoptes.agent.playbook.compile import compile_flow

from playbook_helpers import flow


def test_compile_linear_flow_levels():
    source = flow()
    plan = compile_flow(source)
    assert plan.flow_id == "demo.events"
    assert plan.version == "1.0.0"
    assert plan.order == ["input", "scope", "skill", "evidence", "claim", "report"]
    assert plan.levels == [["input"], ["scope"], ["skill"], ["evidence"], ["claim"], ["report"]]
    assert plan.ir_hash == source.semantic_hash()
    assert plan.claim_ceiling == "confirmed"
    assert plan.max_calls == 4
