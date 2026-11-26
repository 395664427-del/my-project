"""任务图：节点、类型化端口、依赖与结构校验。

与 012 的关键区别：这张图**逐节点真执行**（`run.py` 把节点交给调度器），不是展示物。
因此校验失败必须是硬失败——图错了就没有"合理的近似执行"。

校验规则（任一失败即拒绝建图）：
- 唯一 `L0.scan` 根，且它是所有 `L1.segment` 的祖先（FR-061 的结构化保证）；
- `L1.segment` 抽样 ≤2fps、单次 ≤30 帧（宪法载荷档）；
- `L2.window` 窗口 3–5s、单次 8–16 帧；
- `L3.frame_verify` 必带 `sub_question` + `roi` + `trigger`（FR-015/FR-065）；
- 子节点范围不得超出父节点范围；
- `measure` 必须声明方法；`merge` 必须声明输入节点；
- 图必须无环。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .contracts import AnalysisTask, PlanNode, Scope

KINDS = (
    "L0.scan", "index_reuse", "L1.segment", "L2.window", "L3.frame_verify",
    "measure", "tile.scan", "tile.detect", "merge",
)
PERCEPTION_KINDS = {"L0.scan", "index_reuse", "L1.segment", "tile.scan", "tile.detect", "measure"}
VISION_KINDS = {"L2.window", "L3.frame_verify"}


class GraphError(ValueError):
    """图结构非法。"""


@dataclass
class TaskNode:
    node_id: str
    kind: str
    scope_kind: str
    scope: dict[str, Any] = field(default_factory=dict)
    parent_id: str | None = None
    camera_id: str = "default"
    tile_id: str | None = None
    worker_id: str | None = None
    worker_version: str | None = None
    sub_question: str | None = None
    roi: dict[str, Any] | None = None
    trigger: str | None = None
    inputs: list[str] = field(default_factory=list)
    method: str | None = None
    input_result_ids: list[str] = field(default_factory=list)
    fps: float | None = None
    frames_per_call: int | None = None
    est_calls: int = 0
    est_cost_usd: float | None = None
    priority: float = 0.0
    state: str = "pending"
    attempts: int = 0
    skip_reason: str | None = None

    def t_range(self) -> tuple[float, float] | None:
        t0, t1 = self.scope.get("t0"), self.scope.get("t1")
        if t0 is None or t1 is None:
            return None
        return float(t0), float(t1)

    def as_plan_node(self) -> PlanNode:
        return PlanNode(
            node_id=self.node_id, parent_id=self.parent_id, kind=self.kind,
            scope_kind=self.scope_kind, scope=Scope(**self.scope), camera_id=self.camera_id,
            tile_id=self.tile_id, worker_id=self.worker_id, worker_version=self.worker_version,
            sub_question=self.sub_question, roi=self.roi, trigger=self.trigger,
            est_calls=self.est_calls, est_cost_usd=self.est_cost_usd, priority=self.priority,
        )

    def as_task(self, run_id: str, *, now: str | None = None,
                started_at: str | None = None, finished_at: str | None = None) -> AnalysisTask:
        started = started_at if started_at is not None else (
            now if self.state == "running" else None)
        finished = finished_at if finished_at is not None else (
            now if self.state in {"done", "failed", "cancelled"} else None)
        return AnalysisTask(
            run_id=run_id, node_id=self.node_id, parent_id=self.parent_id, kind=self.kind,
            scope_kind=self.scope_kind, scope=Scope(**self.scope), camera_id=self.camera_id,
            tile_id=self.tile_id, state=self.state, skip_reason=self.skip_reason,
            attempts=min(self.attempts, 3), worker_id=self.worker_id,
            worker_version=self.worker_version, sub_question=self.sub_question,
            roi=self.roi, trigger=self.trigger,
            started_at=started, finished_at=finished,
        )


def _contained(child: TaskNode, parent: TaskNode) -> bool:
    if parent.scope_kind == "tile":
        keys = ("x", "y", "w", "h")
        if all(k in parent.scope for k in keys) and all(k in child.scope for k in keys):
            return (child.scope["x"] >= parent.scope["x"]
                    and child.scope["y"] >= parent.scope["y"]
                    and child.scope["x"] + child.scope["w"] <= parent.scope["x"] + parent.scope["w"]
                    and child.scope["y"] + child.scope["h"] <= parent.scope["y"] + parent.scope["h"])
        return child.scope.get("tile_id") in (None, parent.scope.get("tile_id"))
    parent_range, child_range = parent.t_range(), child.t_range()
    if parent_range is None or child_range is None:
        return True
    return child_range[0] >= parent_range[0] - 1e-6 and child_range[1] <= parent_range[1] + 1e-6


class TaskGraph:
    def __init__(self) -> None:
        self.nodes: dict[str, TaskNode] = {}

    def add(self, node: TaskNode) -> TaskNode:
        if node.node_id in self.nodes:
            raise GraphError(f"duplicate node_id: {node.node_id}")
        if node.kind not in KINDS:
            raise GraphError(f"unknown node kind: {node.kind}")
        if node.parent_id and node.parent_id not in self.nodes:
            raise GraphError(f"parent {node.parent_id} must be added before {node.node_id}")
        self.nodes[node.node_id] = node
        return node

    def __len__(self) -> int:
        return len(self.nodes)

    def children(self, node_id: str) -> list[TaskNode]:
        return [n for n in self.nodes.values() if n.parent_id == node_id]

    def ancestors(self, node_id: str) -> list[str]:
        chain: list[str] = []
        parent = self.nodes[node_id].parent_id
        while parent:
            chain.append(parent)
            parent = self.nodes[parent].parent_id
        return chain

    def topological(self) -> list[TaskNode]:
        ordered: list[TaskNode] = []
        seen: set[str] = set()

        def visit(node: TaskNode, stack: tuple[str, ...]) -> None:
            if node.node_id in seen:
                return
            if node.node_id in stack:
                raise GraphError(f"cycle detected at {node.node_id}")
            if node.parent_id:
                visit(self.nodes[node.parent_id], stack + (node.node_id,))
            seen.add(node.node_id)
            ordered.append(node)

        for node in self.nodes.values():
            visit(node, ())
        return ordered

    def validate(self) -> None:
        self.topological()  # 先查环
        l0 = [n for n in self.nodes.values() if n.kind == "L0.scan"]
        if len(l0) != 1:
            raise GraphError("graph requires exactly one L0.scan node (FR-061)")
        root = l0[0]
        if root.parent_id:
            raise GraphError("L0.scan must be a root")
        for node in self.nodes.values():
            if node.kind == "L1.segment":
                if root.node_id not in self.ancestors(node.node_id):
                    raise GraphError(f"L1 node {node.node_id} must descend from L0.scan")
                if node.fps is not None and node.fps > 2.0:
                    raise GraphError(f"L1 fps must be <= 2 (got {node.fps})")
                if node.frames_per_call is not None and node.frames_per_call > 30:
                    raise GraphError(f"L1 frames per call must be <= 30 (got {node.frames_per_call})")
                if node.t_range() is None:
                    raise GraphError(f"L1 node {node.node_id} requires t0/t1")
            if node.kind == "L2.window":
                t_range = node.t_range()
                if t_range is None:
                    raise GraphError("L2.window requires t0/t1")
                if not 3.0 - 1e-6 <= t_range[1] - t_range[0] <= 5.0 + 1e-6:
                    raise GraphError("L2.window must span 3-5 seconds")
                if node.frames_per_call is not None and not 8 <= node.frames_per_call <= 16:
                    raise GraphError("L2 frames per call must be 8-16")
            if node.kind == "L3.frame_verify":
                if not node.sub_question or node.roi is None or not node.trigger:
                    raise GraphError("L3.frame_verify requires sub_question/roi/trigger (FR-015)")
            if node.kind == "measure" and not node.method:
                raise GraphError("measure node requires method")
            if node.kind == "merge" and not (node.inputs or node.parent_id):
                raise GraphError("merge node requires inputs")
            if node.kind.startswith("tile."):
                if not node.scope.get("tile_id"):
                    raise GraphError("tile node requires tile_id")
                if node.scope.get("w", 0) > 1024 or node.scope.get("h", 0) > 1024:
                    raise GraphError("tile size must be <= 1024px")
            if node.parent_id:
                if not _contained(node, self.nodes[node.parent_id]):
                    raise GraphError(
                        f"node {node.node_id} scope exceeds parent {node.parent_id}")
