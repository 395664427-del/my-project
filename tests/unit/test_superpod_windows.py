"""窗口与帧级约束：8–16 帧/次、单次 ≤45、L3 三字段、缺一即拒。"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from panoptes.agent.superpod.contracts import AnalysisTask, SuperpodPlan
from panoptes.agent.superpod.graph import GraphError, TaskGraph, TaskNode
from panoptes.agent.superpod.plan import (CapabilityGap, PlanBudget, PlanInputs,
                                          build_graph)
from panoptes.agent.superpod.workers.window import FRAMES_PER_CALL, MAX_FRAMES, _batches


def test_batches_respect_eight_to_sixteen_frames():
    assert 8 <= FRAMES_PER_CALL <= 16
    batches = _batches(["x"] * 40, FRAMES_PER_CALL)
    assert all(len(batch) <= FRAMES_PER_CALL for batch in batches)
    assert sum(len(batch) for batch in batches) == 40
    assert MAX_FRAMES <= 45


def test_plan_frame_granularity_without_justification_returns_capability_gap():
    with pytest.raises(CapabilityGap) as exc:
        build_graph(PlanInputs(run_id="spr_abcdef", duration_s=30.0, mode="focus",
                               granularity="frame", question="逐帧确认",
                               budget=PlanBudget(max_calls=10, deadline_s=60)))
    gap = exc.value.as_dict()
    assert gap["code"] == "frame_granularity_requires_justification"
    assert gap["alternatives"]


def test_plan_frame_granularity_with_justification_builds_l3():
    graph, plan = build_graph(PlanInputs(
        run_id="spr_abcdef", duration_s=30.0, mode="focus", granularity="frame",
        question="逐帧确认", budget=PlanBudget(max_calls=10, deadline_s=60),
        frame_justification={"sub_question": "是否接触", "roi": {"x": 0, "y": 0, "w": 10, "h": 10},
                             "trigger": "candidate_activity", "budget_override": {"max_calls": 4}}))
    l3 = [node for node in graph.topological() if node.kind == "L3.frame_verify"]
    assert l3
    assert all(node.sub_question and node.roi and node.trigger for node in l3)
    assert all(node.frames_per_call <= 4 for node in l3)
    SuperpodPlan.model_validate(plan)


def test_graph_rejects_l3_without_all_three_fields():
    graph = TaskGraph()
    graph.add(TaskNode(node_id="L0.scan:video", kind="L0.scan", scope_kind="video",
                       scope={"t0": 0.0, "t1": 10.0}))
    graph.add(TaskNode(node_id="L3.frame:0", kind="L3.frame_verify", scope_kind="frame",
                       scope={"t0": 1.0, "t1": 2.0}, parent_id="L0.scan:video",
                       sub_question="问题", trigger="t"))
    with pytest.raises(GraphError):
        graph.validate()


def test_analysis_task_requires_l3_fields():
    with pytest.raises(ValidationError):
        AnalysisTask(run_id="spr_abcdef", node_id="L3.frame:0", kind="L3.frame_verify",
                     scope_kind="frame", scope={"t0": 1.0, "t1": 2.0}, state="pending")
    AnalysisTask(run_id="spr_abcdef", node_id="L3.frame:0", kind="L3.frame_verify",
                 scope_kind="frame", scope={"t0": 1.0, "t1": 2.0}, state="pending",
                 sub_question="问题", roi={"x": 0, "y": 0, "w": 1, "h": 1}, trigger="t")
