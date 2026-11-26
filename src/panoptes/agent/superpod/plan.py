"""计划：问题 → 不可变计划（`plan_hash` 固化）+ 成本/墙钟估算。

**默认粒度是片段，不是帧**（FR-004）：15s 片段、±1s 重叠、1fps ⇒ 每段 ≤16 帧，
远低于宪法载荷档，也远低于 40 次/分钟的成本基线。帧级只能作为 L3 升档，
并且必须带子问题/ROI/gap 触发器；缺失时返回**具体缺口 + 替代路径**（宪法 IX），
而不是泛化拒绝。
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass, field
from typing import Any

from ...platform.db import now_iso
from .contracts import RunBudget, Scope, SuperpodPlan
from .graph import TaskGraph, TaskNode

DEFAULT_SEGMENT_S = 15.0
DEFAULT_OVERLAP_S = 1.0
L2_WINDOW_S = 4.0
L2_FRAMES_PER_CALL = 12
DEFAULT_FPS = 1.0
#: 估算用的粗口径：每帧约 250 输入 token（640px JPEG + 时间戳）。
TOKENS_PER_FRAME = 250
#: 视觉调用单价占位（USD/次）。真实价格来自模型档案；未知时估算金额为 null。
DEFAULT_CALL_USD: float | None = None


class CapabilityGap(Exception):
    """能力缺口：调用方必须把它转成结构化 `capability_gap` + 替代路径。"""

    def __init__(self, code: str, detail_zh: str, detail_en: str,
                 alternatives: list[dict] | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.detail_zh = detail_zh
        self.detail_en = detail_en
        self.alternatives = alternatives or [
            {"granularity": "segment", "note_zh": "按 15s 片段粗扫 + 4s 窗口细看",
             "note_en": "15s segment scan plus 4s windows"},
        ]

    def as_dict(self) -> dict:
        return {"code": self.code, "detail_zh": self.detail_zh, "detail_en": self.detail_en,
                "alternatives": self.alternatives}


@dataclass
class PlanBudget:
    max_calls: int
    max_input_tokens: int | None = None
    max_usd: float | None = None
    deadline_s: int = 600

    def as_contract(self) -> RunBudget:
        return RunBudget(max_calls=max(1, int(self.max_calls)),
                         max_input_tokens=self.max_input_tokens,
                         max_usd=self.max_usd, deadline_s=max(1, int(self.deadline_s)))


@dataclass
class PlanInputs:
    run_id: str
    duration_s: float
    mode: str = "scan"
    granularity: str = "segment"
    question: str = "扫描全片，列出值得进一步细看的候选片段"
    question_type: str = "scan"
    time_range: tuple[float, float] | None = None
    camera_id: str = "default"
    budget: PlanBudget = field(default_factory=lambda: PlanBudget(max_calls=240))
    pools: dict[str, int] = field(default_factory=lambda: {
        "perception_workers": 4, "vision_workers": 4, "queue_limit": 16})
    index_reuse: str = "off"
    index_reuse_reason: str | None = "no_index_manifest"
    frame_justification: dict[str, Any] | None = None
    segment_s: float = DEFAULT_SEGMENT_S
    overlap_s: float = DEFAULT_OVERLAP_S
    fps: float = DEFAULT_FPS
    #: 本租户最近若干次的 worker 延迟 EWMA（秒）；缺省时用固定占位值。
    latency_profile: dict[str, float] = field(default_factory=dict)


def segment_ranges(duration_s: float, *, segment_s: float = DEFAULT_SEGMENT_S,
                   overlap_s: float = DEFAULT_OVERLAP_S,
                   t0: float = 0.0, t1: float | None = None) -> list[tuple[float, float]]:
    """按固定步长切段并带重叠；末段贴齐终点，不越界。"""
    end = float(duration_s if t1 is None else min(t1, duration_s))
    start = max(0.0, float(t0))
    segment_s = max(1.0, float(segment_s))
    overlap_s = max(0.0, min(float(overlap_s), segment_s / 2))
    if end - start <= 0:
        return []
    step = segment_s - overlap_s
    out: list[tuple[float, float]] = []
    cursor = start
    while cursor < end - 1e-6:
        stop = min(end, cursor + segment_s)
        out.append((round(cursor, 3), round(stop, 3)))
        if stop >= end - 1e-6:
            break
        cursor = round(cursor + step, 3)
    return out


def plan_digest(payload: dict) -> str:
    """计划内容哈希：覆盖节点/范围/预算/worker 版本，不覆盖时间戳与布局。"""
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:32]


def estimate_nodes(nodes: list[TaskNode], pools: dict[str, int],
                   latency_profile: dict[str, float] | None = None) -> dict:
    calls = sum(max(0, n.est_calls) for n in nodes)
    # 只有真的会产生模型调用的节点才估 token；感知节点 est_calls=0，不能虚增载荷估算。
    frames = sum((n.frames_per_call or 0) * n.est_calls for n in nodes if n.est_calls)
    tokens = frames * TOKENS_PER_FRAME
    vision = max(1, int(pools.get("vision_workers", 4)))
    perception = max(1, int(pools.get("perception_workers", 4)))
    profile = latency_profile or {}
    vision_s = 0.0
    perception_s = 0.0
    for node in nodes:
        if node.est_calls:
            per_call = float(profile.get(node.worker_id or "", 2.0))
            vision_s += max(0, node.est_calls) * per_call
        else:
            perception_s += float(profile.get(node.worker_id or "", 0.25))
    wall_s = vision_s / vision + perception_s / perception
    coverage_pct = 100.0 if nodes else 0.0
    usd = round(calls * DEFAULT_CALL_USD, 4) if DEFAULT_CALL_USD is not None else None
    return {"calls": calls, "input_tokens": tokens, "usd": usd,
            "wall_s": round(wall_s, 2), "coverage_pct": round(coverage_pct, 2)}


def _frame_gap(inputs: PlanInputs) -> CapabilityGap:
    return CapabilityGap(
        "frame_granularity_requires_justification",
        "帧级分析需要子问题、ROI 与 gap 触发器；缺少时只能按窗口粒度执行",
        "Frame-level analysis requires a sub-question, ROI and gap trigger; "
        "without them only window granularity can run",
    )


def build_graph(inputs: PlanInputs) -> tuple[TaskGraph, dict]:
    """生成图与计划字典；`granularity=frame` 缺依据时抛 `CapabilityGap`。"""
    if inputs.granularity == "frame" and inputs.frame_justification is None:
        raise _frame_gap(inputs)
    if inputs.granularity == "frame" and not all(
            inputs.frame_justification.get(key) for key in ("sub_question", "roi", "trigger")):
        raise _frame_gap(inputs)

    graph = TaskGraph()
    total = float(inputs.duration_s)
    l0 = graph.add(TaskNode(
        node_id="L0.scan:video", kind="L0.scan", scope_kind="video",
        scope={"t0": 0.0, "t1": round(total, 3)}, camera_id=inputs.camera_id,
        worker_id="perception.l0_scan", worker_version="1.0.0", est_calls=0, priority=1.0,
    ))
    graph.add(TaskNode(
        node_id="index_reuse:video", kind="index_reuse", scope_kind="video",
        scope={"t0": 0.0, "t1": round(total, 3)}, parent_id=l0.node_id,
        camera_id=inputs.camera_id, worker_id="index.reuse", worker_version="1.0.0",
        est_calls=0, priority=1.0,
    ))

    ranges = segment_ranges(total, segment_s=inputs.segment_s, overlap_s=inputs.overlap_s,
                            t0=(inputs.time_range or (0.0, total))[0],
                            t1=(inputs.time_range or (0.0, total))[1])
    l1_nodes: list[TaskNode] = []
    for idx, (t0, t1) in enumerate(ranges):
        frames = max(1, min(30, int(math.ceil((t1 - t0) * inputs.fps))))
        node = graph.add(TaskNode(
            node_id=f"L1.segment:{idx:04d}", kind="L1.segment", scope_kind="segment",
            scope={"t0": t0, "t1": t1}, parent_id=l0.node_id, camera_id=inputs.camera_id,
            worker_id="perception.segment_scan", worker_version="1.0.0",
            fps=inputs.fps, frames_per_call=frames, est_calls=0,
            priority=round((t1 - t0), 3),
        ))
        l1_nodes.append(node)

    l2_nodes: list[TaskNode] = []
    if inputs.mode == "focus":
        budget_left = max(0, inputs.budget.max_calls)
        for idx, (t0, t1) in enumerate(ranges):
            if len(l2_nodes) >= budget_left:
                break
            if t1 - t0 < 3.0:
                continue
            window = min(L2_WINDOW_S, t1 - t0)
            node = graph.add(TaskNode(
                node_id=f"L2.window:{idx:04d}", kind="L2.window", scope_kind="window",
                scope={"t0": round(t0, 3), "t1": round(t0 + window, 3)},
                parent_id=l1_nodes[idx].node_id, camera_id=inputs.camera_id,
                worker_id="vision.window_observe", worker_version="1.0.0",
                fps=4.0, frames_per_call=L2_FRAMES_PER_CALL, est_calls=1,
                priority=max(0.1, 1.0 - idx / max(1, len(ranges))),
            ))
            l2_nodes.append(node)

    if inputs.granularity == "frame":
        justification = inputs.frame_justification or {}
        for idx, node in enumerate(l2_nodes):
            graph.add(TaskNode(
                node_id=f"L3.frame_verify:{idx:04d}", kind="L3.frame_verify",
                scope_kind="frame", scope={"t0": node.scope["t0"], "t1": node.scope["t1"]},
                parent_id=node.node_id, camera_id=inputs.camera_id,
                worker_id="vision.frame_verify", worker_version="1.0.0",
                sub_question=str(justification.get("sub_question")),
                roi=dict(justification.get("roi") or {}),
                trigger=str(justification.get("trigger")),
                frames_per_call=2, est_calls=1, priority=0.5,
            ))

    graph.add(TaskNode(
        node_id="merge:video", kind="merge", scope_kind="video",
        scope={"t0": 0.0, "t1": round(total, 3)}, parent_id=l0.node_id,
        camera_id=inputs.camera_id, worker_id="merge.evidence", worker_version="1.0.0",
        inputs=[n.node_id for n in [*l1_nodes, *l2_nodes]], est_calls=0, priority=0.1,
    ))
    graph.validate()

    nodes = graph.topological()
    estimated = estimate_nodes(nodes, inputs.pools, inputs.latency_profile)
    contract_nodes = [n.as_plan_node().model_dump(exclude_none=True) for n in nodes]
    digest_payload = {
        "mode": inputs.mode, "granularity": inputs.granularity,
        "question": inputs.question, "nodes": contract_nodes,
        "pools": inputs.pools, "index_reuse": inputs.index_reuse,
        "budget": inputs.budget.as_contract().model_dump(),
    }
    digest = plan_digest(digest_payload)
    plan = {
        "schema_version": 1,
        "run_id": inputs.run_id,
        "plan_id": f"plan_{digest[:12]}",
        "plan_hash": digest,
        "mode": inputs.mode,
        "granularity": inputs.granularity,
        "frame_justification": inputs.frame_justification,
        "question_contract": {
            "question": inputs.question[:2000],
            "question_type": inputs.question_type,
            "time_range": (None if inputs.time_range is None else {
                "t0": inputs.time_range[0], "t1": inputs.time_range[1]}),
            "negation_eligible": False,
            "required_coverage": "fine" if inputs.mode != "scan" else "index_only",
        },
        "nodes": contract_nodes,
        "pools": {k: int(v) for k, v in inputs.pools.items()},
        "index_reuse": inputs.index_reuse,
        "index_reuse_reason": inputs.index_reuse_reason,
        "estimated": estimated,
        "created_at": now_iso(),
    }
    SuperpodPlan.model_validate(plan)  # 计划自身也要过契约
    return graph, plan


def plan_scope(node: TaskNode) -> Scope:
    return Scope(**node.scope)


def load_latency_profile(path) -> dict[str, float]:
    """读本租户的 worker 延迟 EWMA；坏文件按空处理（不阻断计划）。"""
    import json
    from pathlib import Path

    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {str(k): float(v) for k, v in (data or {}).items() if isinstance(v, (int, float))}


def update_latency_profile(path, samples: dict[str, float], *, alpha: float = 0.3) -> dict:
    """按 EWMA 更新最近延迟（秒）；没有样本的 worker 保持原值。"""
    import json
    from pathlib import Path

    current = load_latency_profile(path)
    for worker_id, value in samples.items():
        if value <= 0:
            continue
        previous = current.get(worker_id)
        current[worker_id] = (round(value, 4) if previous is None
                              else round(alpha * value + (1 - alpha) * previous, 4))
    target = Path(path)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(current, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        return current
    return current
