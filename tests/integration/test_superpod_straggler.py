"""US5 慢 worker：hedge 只在有空闲容量时启用，重复结果不计两份。"""

from __future__ import annotations

import time

from panoptes.agent.superpod.graph import TaskNode
from panoptes.agent.superpod.plan import PlanBudget
from panoptes.agent.superpod.pools import Pools
from panoptes.agent.superpod.scheduler import Scheduler


def _result(node, *, slow: bool) -> dict:
    return {"node_id": node.node_id, "status": "ok", "worker_kind": "vision",
            "cost": {"calls": 1, "duration_ms": 120 if slow else 5}}


def test_slow_node_is_hedged_then_deduped():
    pools = Pools(perception_workers=2, vision_workers=2, queue_limit=4)
    scheduler = Scheduler(run_id="spr_abcdef", pools=pools,
                          budget=PlanBudget(max_calls=10, deadline_s=30),
                          p95_s=0.02)
    node = TaskNode(node_id="L2.window:0", kind="L2.window", scope_kind="window",
                    scope={"t0": 0.0, "t1": 4.0}, est_calls=1, priority=1.0)

    def execute(item):
        time.sleep(0.12)
        return _result(item, slow=True)

    results = scheduler.run([node], execute)
    metrics = scheduler.metrics()
    assert metrics["hedges"] >= 1
    assert len(results) == 1  # 克隆结果按 node 去重
    pools.shutdown()


def test_hedges_are_bounded_and_results_deduped():
    pools = Pools(perception_workers=1, vision_workers=1, queue_limit=4)
    scheduler = Scheduler(run_id="spr_abcdef", pools=pools,
                          budget=PlanBudget(max_calls=10, deadline_s=30),
                          p95_s=0.01)
    nodes = [TaskNode(node_id=f"L2.window:{i}", kind="L2.window", scope_kind="window",
                      scope={"t0": float(i), "t1": float(i) + 4}, est_calls=1)
             for i in range(2)]

    def execute(item):
        time.sleep(0.05)
        return _result(item, slow=True)

    results = scheduler.run(nodes, execute)
    # 每个节点最多克隆一次，且克隆结果不得被当成第二个证据
    assert scheduler.metrics()["hedges"] <= len(nodes)
    assert len({row["node_id"] for row in results}) == len(results)
    assert len(results) == len(nodes)
    assert scheduler.metrics()["queue_depth"] == 0
    pools.shutdown()
