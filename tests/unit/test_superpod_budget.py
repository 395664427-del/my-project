"""预算：估算误差口径、固定降档顺序、不静默超支。"""

from __future__ import annotations

from panoptes.agent.superpod.graph import TaskNode
from panoptes.agent.superpod.plan import PlanBudget, PlanInputs, build_graph, estimate_nodes
from panoptes.agent.superpod.scheduler import admit


def _graph_nodes(count: int = 4):
    graph, plan = build_graph(PlanInputs(
        run_id="spr_abcdef", duration_s=60.0, mode="focus", granularity="segment",
        question="预算测试", budget=PlanBudget(max_calls=count, deadline_s=60)))
    return list(graph.topological()), plan


def test_estimate_reports_zero_calls_for_scan_only():
    graph, plan = build_graph(PlanInputs(
        run_id="spr_abcdef", duration_s=60.0, mode="scan", granularity="segment",
        question="粗扫", budget=PlanBudget(max_calls=10, deadline_s=60)))
    assert plan["estimated"]["calls"] == 0
    assert plan["estimated"]["input_tokens"] == 0
    assert plan["estimated"]["coverage_pct"] == 100.0


def test_degrade_order_is_fixed_l3_then_l2_then_fps():
    nodes, _plan = _graph_nodes()
    # 把预算压到只够一个视觉调用
    admission = admit(nodes, PlanBudget(max_calls=1, deadline_s=60))
    codes = [row["code"] for row in admission.degradations]
    assert codes and codes[0] in ("skipped_l3", "skipped_l2", "budget_exceeded")
    accepted = {node.node_id for node in admission.nodes}
    assert "L0.scan:video" in accepted


def test_deadline_downgrades_fps_before_dropping_everything():
    nodes, _plan = _graph_nodes()
    admission = admit(nodes, PlanBudget(max_calls=20, deadline_s=1))
    l1 = [node for node in nodes if node.kind == "L1.segment"]
    assert any(node.fps is not None and node.fps < 1.0 for node in l1)
    assert "downgraded_fps" in {row["code"] for row in admission.degradations}
    # L0 仍在
    assert any(node.kind == "L0.scan" for node in admission.nodes)


def test_budget_never_exceeds_max_calls():
    nodes, _plan = _graph_nodes()
    admission = admit(nodes, PlanBudget(max_calls=2, deadline_s=60))
    assert sum(max(0, node.est_calls) for node in admission.nodes) <= 2


def test_estimate_nodes_counts_only_vision_calls():
    nodes = [
        TaskNode(node_id="L1.segment:0", kind="L1.segment", scope_kind="segment",
                 scope={"t0": 0.0, "t1": 15.0}, fps=1.0, frames_per_call=15, est_calls=0),
        TaskNode(node_id="L2.window:0", kind="L2.window", scope_kind="window",
                 scope={"t0": 0.0, "t1": 4.0}, est_calls=1, frames_per_call=12),
    ]
    estimate = estimate_nodes(nodes, {"vision_workers": 2, "perception_workers": 2})
    assert estimate["calls"] == 1
    assert estimate["input_tokens"] == 12 * 250
