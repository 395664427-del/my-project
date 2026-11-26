"""准入、优先级、deadline、背压、取消、hedge。

纪律：
- **L0 是硬前置，永不因预算跳过**（FR-061）；预算不足时先降档（降 fps → 减窗口 → 跳 L3）。
- **不静默超支**：每次派发前向预算断路器预留；预留失败 → 节点 `skipped(budget_exceeded)`，
  并写进降级列表。
- **不存在"成功但有未完成节点"**：调度器只负责派发与状态；终态判定在 `run.py`。
- **hedge 只在有空闲容量时启用**（SC-005 收紧）：饱和区间不克隆，避免把限流变成自伤。
"""

from __future__ import annotations

import threading
import time
from collections import deque
from concurrent.futures import FIRST_COMPLETED, wait
from dataclasses import dataclass, field

from ...i18n import strings
from ...platform.db import now_iso
from .graph import PERCEPTION_KINDS, VISION_KINDS, TaskNode
from .plan import PlanBudget, estimate_nodes
from .pools import Pools

TERMINAL_OK = {"done"}
TERMINAL_BAD = {"failed", "skipped", "cancelled"}


def _degradation(code: str, detail_zh: str = "", detail_en: str = "") -> dict:
    key = f"superpod.degrade.{code}"
    try:
        zh = strings.t(key, "zh")
        en = strings.t(key, "en")
    except KeyError:
        zh, en = detail_zh or code, detail_en or code
    return {"code": code, "detail_zh": zh, "detail_en": en, "at": now_iso()}


class BudgetBreaker:
    """调用/token/每分钟三重预算。未知金额不参与（金额由成本台账单独判定）。"""

    def __init__(self, budget: PlanBudget, *, per_minute_calls: int = 40,
                 per_minute_tokens: int = 400_000, clock=time.monotonic) -> None:
        self.budget = budget
        self.per_minute_calls = max(1, per_minute_calls)
        self.per_minute_tokens = max(1, per_minute_tokens)
        self.clock = clock
        self.calls = 0
        self.tokens = 0
        self._window: deque[tuple[float, int, int]] = deque()
        self._lock = threading.Lock()

    def _prune(self, now: float) -> None:
        while self._window and now - self._window[0][0] > 60.0:
            self._window.popleft()

    def reserve(self, calls: int = 0, tokens: int = 0) -> str | None:
        """返回 `None` 表示允许；否则返回拒绝原因码。"""
        with self._lock:
            now = self.clock()
            self._prune(now)
            window_calls = sum(row[1] for row in self._window)
            window_tokens = sum(row[2] for row in self._window)
            if self.calls + calls > self.budget.max_calls:
                return "max_calls"
            if (self.budget.max_input_tokens is not None
                    and self.tokens + tokens > self.budget.max_input_tokens):
                return "max_input_tokens"
            if window_calls + calls > self.per_minute_calls:
                return "calls_per_minute"
            if window_tokens + tokens > self.per_minute_tokens:
                return "tokens_per_minute"
            self.calls += calls
            self.tokens += tokens
            self._window.append((now, calls, tokens))
            return None

    def snapshot(self) -> dict:
        with self._lock:
            return {"calls": self.calls, "tokens": self.tokens,
                    "max_calls": self.budget.max_calls,
                    "max_input_tokens": self.budget.max_input_tokens,
                    "remaining_calls": max(0, self.budget.max_calls - self.calls)}


@dataclass
class Admission:
    nodes: list[TaskNode]
    skipped: dict[str, str] = field(default_factory=dict)
    degradations: list[dict] = field(default_factory=list)
    estimate: dict = field(default_factory=dict)

    def skip_reason(self, node_id: str) -> str | None:
        return self.skipped.get(node_id)


def admit(nodes: list[TaskNode], budget: PlanBudget, *,
          pools: dict[str, int] | None = None) -> Admission:
    """图 → 可执行节点；按固定顺序降档，L0 永不跳过。"""
    pools = pools or {"perception_workers": 4, "vision_workers": 4}
    l0 = [n for n in nodes if n.kind == "L0.scan"]
    fixed = [n for n in nodes if n.kind in {"index_reuse", "merge"}]
    optional = [n for n in nodes if n not in l0 and n not in fixed]
    ordered = sorted(optional, key=lambda n: n.priority, reverse=True)
    accepted: list[TaskNode] = [*l0]
    skipped: dict[str, str] = {}
    degradations: list[dict] = []

    def calls_of(rows: list[TaskNode]) -> int:
        return sum(max(0, n.est_calls) for n in rows)

    def wall_of(rows: list[TaskNode]) -> float:
        # 只为降档判断服务：视觉调用按 2s/次均摊到视觉池，感知节点按 0.25s/个。
        vision_calls = sum(max(0, n.est_calls) for n in rows
                           if n.kind in VISION_KINDS)
        perception_nodes = sum(1 for n in rows if n.kind in PERCEPTION_KINDS)
        return (vision_calls * 2.0 / max(1, pools.get("vision_workers", 4))
                + perception_nodes * 0.25 / max(1, pools.get("perception_workers", 4)))

    l3 = [n for n in ordered if n.kind == "L3.frame_verify"]
    l2 = [n for n in ordered if n.kind == "L2.window"]
    l1 = [n for n in ordered if n.kind not in {"L2.window", "L3.frame_verify"}]

    if calls_of(accepted + l1 + l2 + l3) > budget.max_calls:
        for node in l3:
            skipped[node.node_id] = "budget_exceeded"
            node.skip_reason = "budget_exceeded"
        if l3:
            degradations.append(_degradation("skipped_l3"))
    if calls_of(accepted + l1 + l2) > budget.max_calls:
        # 保留高优先级窗口；从尾部（最低优先级）开始丢
        keep: list[TaskNode] = []
        used = calls_of(accepted + l1)
        for node in l2:
            if used + max(1, node.est_calls) <= budget.max_calls:
                keep.append(node)
                used += max(1, node.est_calls)
            else:
                skipped[node.node_id] = "budget_exceeded"
                node.skip_reason = "budget_exceeded"
        if len(keep) != len(l2):
            degradations.append(_degradation("skipped_l2"))
        l2 = keep
    executable_calls = calls_of(accepted + l1 + l2)
    if executable_calls > budget.max_calls:
        # 连 L1 都放不下时按时间顺序保留前面的片段；L0 仍覆盖全片
        keep_l1: list[TaskNode] = []
        for node in l1:
            if len(keep_l1) >= budget.max_calls:
                skipped[node.node_id] = "budget_exceeded"
                node.skip_reason = "budget_exceeded"
            else:
                keep_l1.append(node)
        l1 = keep_l1
        degradations.append(_degradation("budget_exceeded"))

    # deadline：先降 fps，再继续减窗口
    accepted = [*l0, *fixed[:1], *l1, *l2]
    if wall_of(accepted) > budget.deadline_s:
        changed = False
        for node in l1:
            if node.fps and node.fps > 0.25:
                node.fps = max(0.25, node.fps / 2)
                if node.frames_per_call:
                    node.frames_per_call = max(1, node.frames_per_call // 2)
                changed = True
        if changed:
            degradations.append(_degradation("downgraded_fps"))
    while wall_of(accepted) > budget.deadline_s and len(l2) > 1:
        dropped = l2.pop()
        skipped[dropped.node_id] = "budget_exceeded"
        dropped.skip_reason = "budget_exceeded"
        accepted = [*l0, *fixed[:1], *l1, *l2]
        if _degradation("skipped_l2")["code"] not in {d["code"] for d in degradations}:
            degradations.append(_degradation("skipped_l2"))

    final = [n for n in nodes if n.node_id not in skipped]
    estimate = estimate_nodes(final, pools)
    return Admission(nodes=final, skipped=skipped, degradations=degradations, estimate=estimate)


def should_hedge(*, elapsed_s: float, p95_s: float, idle_slots: int, total_slots: int,
                 already_hedged: bool, enabled: bool = True) -> bool:
    """SC-005 收紧：只有 p95 触发且空闲 ≥50% 才克隆一次。"""
    if not enabled or already_hedged:
        return False
    if elapsed_s < p95_s:
        return False
    if total_slots <= 0:
        return False
    return idle_slots / total_slots >= 0.5


class Scheduler:
    def __init__(self, *, run_id: str, pools: Pools, budget: PlanBudget,
                 deadline_s: int | None = None, cancel_event: threading.Event | None = None,
                 enable_hedge: bool = True, p95_s: float = 2.0,
                 clock=time.monotonic) -> None:
        self.run_id = run_id
        self.pools = pools
        self.budget = budget
        self.clock = clock
        effective = budget.deadline_s if deadline_s is None else deadline_s
        self.deadline_at = clock() + float(effective)
        self.cancel_event = cancel_event or threading.Event()
        self.enable_hedge = enable_hedge
        self.p95_s = p95_s
        self.breaker = BudgetBreaker(budget, clock=clock)
        self.skipped: dict[str, str] = {}
        self.degradations: list[dict] = []
        self.durations: list[float] = []
        self.hedges = 0
        self.deduped = 0
        self._queue_depth = 0
        self._inflight = 0
        self._util_samples: list[float] = []

    # -- 状态 -------------------------------------------------------------
    def cancelled(self) -> bool:
        return self.cancel_event.is_set()

    def expired(self) -> bool:
        return self.clock() >= self.deadline_at

    def metrics(self) -> dict:
        ordered = sorted(self.durations)
        def _pct(p: float) -> float | None:
            if not ordered:
                return None
            idx = min(len(ordered) - 1, max(0, int(round(p * (len(ordered) - 1)))))
            return round(ordered[idx], 3)
        samples = self._util_samples or [0.0]
        return {
            "queue_depth": self._queue_depth,
            "in_flight": self._inflight,
            "utilization": round(sum(samples) / len(samples), 3),
            "utilization_peak": round(max(samples), 3),
            "straggler_ratio": round(
                sum(1 for value in self.durations if value > self.p95_s)
                / max(1, len(self.durations)), 3),
            "p50_s": _pct(0.5), "p95_s": _pct(0.95),
            "hedges": self.hedges, "deduped": self.deduped,
            "budget": self.breaker.snapshot(),
            "skipped": len(self.skipped),
            "degradations": len(self.degradations),
        }

    # -- 执行 -------------------------------------------------------------
    def _skip(self, node: TaskNode, reason: str) -> None:
        self.skipped[node.node_id] = reason
        node.skip_reason = reason

    def _result_of_failure(self, node: TaskNode, error: str) -> dict:
        """调度器兜底失败结果：七态分类 + 覆盖仍记录（用于缺口）。"""
        from .pools import classify_error

        kind = "vision" if node.kind in VISION_KINDS else "perception"
        now = now_iso()
        return {
            "schema_version": 1, "result_id": f"res_{node.node_id.replace(':', '_')}",
            "run_id": self.run_id, "node_id": node.node_id,
            "worker_id": node.worker_id or "unknown", "worker_version": node.worker_version or "0",
            "worker_kind": kind, "status": classify_error(RuntimeError(error)),
            "scope": dict(node.scope), "camera_id": node.camera_id,
            "entities": [], "measurement": None, "model_quotes": [], "confidence": None,
            "claims": [], "cache": None,
            "cost": {"calls": 0, "input_tokens": None, "output_tokens": None, "frames": None,
                     "duration_ms": 0, "amount": None, "amount_status": "unavailable"},
            "notes_zh": f"节点执行失败：{error}", "notes_en": f"Node failed: {error}",
            "started_at": now, "finished_at": now, "deterministic": False,
            "prompt_version": None, "source_frames": [], "created_at": now,
        }

    def run(self, nodes: list[TaskNode], execute) -> list[dict]:
        """按优先级派发；返回已完成/失败结果（跳过节点不产生结果）。"""
        pending = deque(sorted(nodes, key=lambda n: n.priority, reverse=True))
        results: list[dict] = []
        inflight: dict = {}
        started: dict[str, float] = {}
        hedged: set[str] = set()
        total_slots = self.pools.perception_workers + self.pools.vision_workers

        def dispatch(node: TaskNode) -> None:
            kind = "vision" if node.kind in VISION_KINDS else "perception"
            calls = max(1, node.est_calls) if kind == "vision" else 0
            tokens = calls * 12 * 250 if kind == "vision" else 0
            refusal = self.breaker.reserve(calls, tokens)
            if refusal:
                self._skip(node, "budget_exceeded")
                self.degradations.append(_degradation("budget_exceeded"))
                return
            started[node.node_id] = self.clock()
            inflight[self.pools.submit(kind, self._execute_one, execute, node)] = node

        while pending or inflight:
            if self.cancelled():
                for node in pending:
                    self._skip(node, "cancelled_by_user")
                pending.clear()
                break
            if self.expired():
                for node in pending:
                    self._skip(node, "budget_exceeded")
                pending.clear()
                self.degradations.append(_degradation("budget_exceeded"))
                break
            while pending and len(inflight) < self.pools.queue_limit:
                dispatch(pending.popleft())
                if self.cancelled() or self.expired():
                    break
            self._queue_depth = len(pending)
            self._inflight = len(inflight)
            self._util_samples.append(len(inflight) / total_slots if total_slots else 0.0)
            if not inflight:
                continue
            now = self.clock()
            if self.enable_hedge:
                for _future, node in list(inflight.items()):
                    elapsed = now - started.get(node.node_id, now)
                    if should_hedge(
                        elapsed_s=elapsed, p95_s=self.p95_s,
                        idle_slots=max(0, total_slots - len(inflight)),
                        total_slots=total_slots, already_hedged=node.node_id in hedged,
                        enabled=self.enable_hedge,
                    ):
                        hedged.add(node.node_id)
                        self.hedges += 1
                        kind = "vision" if node.kind in VISION_KINDS else "perception"
                        inflight[self.pools.submit(kind, self._execute_one, execute, node)] = node
            done, _ = wait(list(inflight), timeout=0.05, return_when=FIRST_COMPLETED)
            for future in done:
                node = inflight.pop(future)
                try:
                    result = future.result()
                except Exception as exc:  # noqa: BLE001 - 兜底成缺口，不中断整个运行
                    result = self._result_of_failure(node, str(exc))
                seen = {r.get("node_id") for r in results}
                if node.node_id in seen:
                    self.deduped += 1
                    continue
                results.append(result)
                duration = (result.get("cost") or {}).get("duration_ms") or 0
                self.durations.append(max(0.0, float(duration) / 1000.0))
            self._inflight = len(inflight)
        self._queue_depth = len(pending)
        return results

    @staticmethod
    def _execute_one(execute, node: TaskNode) -> dict:
        return execute(node)
