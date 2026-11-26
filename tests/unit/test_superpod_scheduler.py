"""调度器：准入降档、队列上限、deadline、取消、hedge 判定。"""

from __future__ import annotations

import threading
import time

from panoptes.agent.superpod.graph import TaskNode
from panoptes.agent.superpod.plan import PlanBudget
from panoptes.agent.superpod.pools import Pools
from panoptes.agent.superpod.scheduler import (BudgetBreaker, Scheduler, admit,
                                               should_hedge)


def _node(node_id: str, kind: str = "L1.segment", calls: int = 0, priority: float = 1.0,
          t0: float = 0.0, t1: float = 5.0) -> TaskNode:
    return TaskNode(node_id=node_id, kind=kind, scope_kind="segment",
                    scope={"t0": t0, "t1": t1}, est_calls=calls, priority=priority,
                    fps=1.0, frames_per_call=5)


def test_admission_keeps_l0_when_budget_is_one():
    nodes = [_node("L0.scan:video", "L0.scan", priority=1.0),
             _node("L2.window:0", "L2.window", calls=1, priority=0.9),
             _node("L2.window:1", "L2.window", calls=1, priority=0.5)]
    admission = admit(nodes, PlanBudget(max_calls=1, deadline_s=60))
    accepted = {node.node_id for node in admission.nodes}
    assert "L0.scan:video" in accepted
    assert "L2.window:0" in accepted
    assert admission.skipped == {"L2.window:1": "budget_exceeded"}
    assert "skipped_l2" in {row["code"] for row in admission.degradations}


def test_admission_drops_l3_first():
    nodes = [_node("L0.scan:video", "L0.scan"),
             _node("L3.frame:0", "L3.frame_verify", calls=1, priority=0.9),
             _node("L2.window:0", "L2.window", calls=1, priority=0.5)]
    admission = admit(nodes, PlanBudget(max_calls=1, deadline_s=60))
    assert "L3.frame:0" in admission.skipped
    assert "L2.window:0" in {node.node_id for node in admission.nodes}
    assert "skipped_l3" in {row["code"] for row in admission.degradations}


def test_budget_breaker_minute_window():
    clock = lambda: 0.0  # noqa: E731
    breaker = BudgetBreaker(PlanBudget(max_calls=100, deadline_s=60),
                            per_minute_calls=2, clock=clock)
    assert breaker.reserve(1) is None
    assert breaker.reserve(1) is None
    assert breaker.reserve(1) == "calls_per_minute"
    assert breaker.reserve(1) == "calls_per_minute"


def test_deadline_stops_dispatch_and_marks_skipped():
    pools = Pools(perception_workers=1, vision_workers=1, queue_limit=4)
    scheduler = Scheduler(run_id="spr_abcdef", pools=pools,
                          budget=PlanBudget(max_calls=10, deadline_s=1),
                          deadline_s=0)
    nodes = [_node(f"L1.segment:{i}") for i in range(3)]
    results = scheduler.run(nodes, lambda node: {"node_id": node.node_id})
    assert results == []
    assert set(scheduler.skipped) == {node.node_id for node in nodes}
    pools.shutdown()


def test_cancel_stops_new_nodes():
    pools = Pools(perception_workers=1, vision_workers=1, queue_limit=2)
    event = threading.Event()
    scheduler = Scheduler(run_id="spr_abcdef", pools=pools,
                          budget=PlanBudget(max_calls=10, deadline_s=60),
                          cancel_event=event)
    event.set()
    nodes = [_node(f"L1.segment:{i}") for i in range(2)]
    results = scheduler.run(nodes, lambda node: {"node_id": node.node_id})
    assert results == []
    assert all(reason == "cancelled_by_user" for reason in scheduler.skipped.values())
    pools.shutdown()


def test_hedge_only_with_spare_capacity():
    assert should_hedge(elapsed_s=3.0, p95_s=1.0, idle_slots=5, total_slots=8,
                        already_hedged=False)
    assert not should_hedge(elapsed_s=3.0, p95_s=1.0, idle_slots=3, total_slots=8,
                            already_hedged=False)
    assert not should_hedge(elapsed_s=0.2, p95_s=1.0, idle_slots=8, total_slots=8,
                            already_hedged=False)
    assert not should_hedge(elapsed_s=3.0, p95_s=1.0, idle_slots=8, total_slots=8,
                            already_hedged=True)


def test_parallel_execution_runs_all_nodes():
    pools = Pools(perception_workers=2, vision_workers=2, queue_limit=4)
    scheduler = Scheduler(run_id="spr_abcdef", pools=pools,
                          budget=PlanBudget(max_calls=10, deadline_s=30))
    nodes = [_node(f"L1.segment:{i}") for i in range(4)]

    def execute(node):
        time.sleep(0.01)
        return {"node_id": node.node_id, "status": "ok",
                "cost": {"calls": 0, "duration_ms": 10}}

    results = scheduler.run(nodes, execute)
    assert {row["node_id"] for row in results} == {node.node_id for node in nodes}
    pools.shutdown()
