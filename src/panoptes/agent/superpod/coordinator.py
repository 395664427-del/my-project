"""协调器：候选 → 有界细看 → 记录每轮增益 → 五类停止条件。

单协调器（v1 不做多协调器分片，FR-036）。每轮必须留下：
候选来源、预期信息增益、实际新增证据、成本、覆盖增量（FR-024）；
停止条件只能是：证据充分、预算触顶、边际增益低于阈值、连续两轮无新增、用户取消（FR-025）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

STOP_REASONS = (
    "sufficient_evidence", "budget_exhausted", "marginal_gain",
    "no_new_evidence", "cancelled", "max_rounds",
)


@dataclass
class Candidate:
    node_id: str
    t0: float
    t1: float
    activity: float
    source: str = "L1.segment"

    @property
    def duration(self) -> float:
        return max(0.0, self.t1 - self.t0)


@dataclass
class RoundRecord:
    index: int
    candidate: str
    expected_gain: float
    actual_gain: float
    new_evidence: int
    cost_usd: float | None
    coverage_gain_s: float
    window: tuple[float, float]
    stop_reason: str | None = None

    def as_dict(self) -> dict:
        return {
            "index": self.index, "candidate": self.candidate,
            "expected_gain": round(self.expected_gain, 4),
            "actual_gain": round(self.actual_gain, 4),
            "new_evidence": self.new_evidence, "cost_usd": self.cost_usd,
            "coverage_gain_s": round(self.coverage_gain_s, 3),
            "window": [round(self.window[0], 3), round(self.window[1], 3)],
            "stop_reason": self.stop_reason,
        }


@dataclass
class CoordinatorResult:
    rounds: list[RoundRecord] = field(default_factory=list)
    stop_reason: str = "max_rounds"
    calls_spent: int = 0
    sampled: int = 0

    def as_dict(self) -> dict:
        return {"rounds": [row.as_dict() for row in self.rounds],
                "stop_reason": self.stop_reason, "calls_spent": self.calls_spent,
                "sampled": self.sampled}


def window_for(candidate: Candidate, *, window_s: float = 4.0) -> tuple[float, float]:
    """把候选片段压成一个 3–5s 窗口，优先放在活动峰值附近（片段中心是代理）。"""
    span = min(window_s, max(0.5, candidate.duration))
    center = (candidate.t0 + candidate.t1) / 2.0
    start = max(candidate.t0, center - span / 2.0)
    stop = min(candidate.t1, start + span)
    return round(start, 3), round(stop, 3)


def candidates_from(results: list[dict], *, limit: int = 12) -> list[Candidate]:
    """从 L1/L0 结果里挑候选：activity 分数 + change_point，按分数降序。"""
    rows: list[Candidate] = []
    for result in results:
        if result.get("status") != "ok":
            continue
        scope = result.get("scope") or {}
        t0 = float(scope.get("t0") or 0.0)
        t1 = float(scope.get("t1") or 0.0)
        for obs in result.get("observations") or []:
            kind = obs.get("kind")
            if kind not in {"activity", "change_point"}:
                continue
            score = float(obs.get("score") or 0.0)
            start = float(obs.get("t0") if obs.get("t0") is not None else t0)
            stop = float(obs.get("t1") if obs.get("t1") is not None else t1)
            if stop - start < 0.5:
                stop = start + 0.5
            rows.append(Candidate(node_id=result.get("node_id", ""), t0=start, t1=stop,
                                  activity=score, source=str(result.get("worker_id") or "")))
    rows.sort(key=lambda row: row.activity, reverse=True)
    return rows[:limit]


class Coordinator:
    def __init__(self, *, max_rounds: int = 3,
                 min_gain: float = 0.02, max_empty_rounds: int = 2) -> None:
        self.max_rounds = max(1, max_rounds)
        self.min_gain = min_gain
        self.max_empty_rounds = max(1, max_empty_rounds)

    def run(self, candidates: list[Candidate], execute: Callable[[Candidate, int], dict | None],
            *, max_calls: int | None = None, cancelled: Callable[[], bool] | None = None,
            sufficient: Callable[[], bool] | None = None) -> CoordinatorResult:
        out = CoordinatorResult()
        if not candidates:
            out.stop_reason = "no_candidates"
            return out
        empty_streak = 0
        for index, candidate in enumerate(candidates[: self.max_rounds]):
            if cancelled and cancelled():
                out.stop_reason = "cancelled"
                break
            if sufficient and sufficient():
                out.stop_reason = "sufficient_evidence"
                break
            if max_calls is not None and out.calls_spent >= max_calls:
                out.stop_reason = "budget_exhausted"
                break
            window = window_for(candidate)
            result = execute(candidate, index) or {}
            new_evidence = int(result.get("new_evidence") or 0)
            cost = (result.get("cost") or {}).get("amount")
            record = RoundRecord(
                index=index, candidate=candidate.node_id,
                expected_gain=candidate.activity,
                actual_gain=(new_evidence / max(1.0, candidate.activity * 10.0)),
                new_evidence=new_evidence,
                cost_usd=None if cost is None else float(cost),
                coverage_gain_s=(window[1] - window[0]) if result.get("status") == "ok" else 0.0,
                window=window,
            )
            out.calls_spent += 1 if (result.get("cost") or {}).get("calls") else 0
            out.sampled += 1
            empty_streak = empty_streak + 1 if new_evidence == 0 else 0
            out.rounds.append(record)
            if empty_streak >= self.max_empty_rounds:
                record.stop_reason = "no_new_evidence"
                out.stop_reason = "no_new_evidence"
                break
            if record.actual_gain < self.min_gain:
                record.stop_reason = "marginal_gain"
                out.stop_reason = "marginal_gain"
                break
        else:
            out.stop_reason = "max_rounds"
        if not out.stop_reason:
            out.stop_reason = "max_rounds"
        return out
