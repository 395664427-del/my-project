"""worker 级成本明细与收尾断言。

**未知金额写 `null`，不写 0**（012 FR-106 同口径）：把"没拿到价目表"记成 0 会让
总额看起来精确，而实际上少了钱。总额只有在**每一条**明细都有金额时才是数字；
否则 `total=null` + `amount_status=unavailable` + `unavailable_count`。

**收尾断言**：`total` 与明细求和不一致 → 内部一致性错误，运行必须 `failed`
（S10），不允许带着对不上的账本宣告成功。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ...platform.db import now_iso

COST_KINDS = ("model", "perception", "retrieval", "memory")


class CostMismatch(RuntimeError):
    """成本台账内部不一致（总额 ≠ 明细求和）。"""


@dataclass
class WorkerCostEntry:
    entry_id: str
    run_id: str
    node_id: str
    worker_id: str
    kind: str
    calls: int = 0
    input_tokens: int | None = None
    output_tokens: int | None = None
    frames: int | None = None
    duration_ms: int = 0
    amount: float | None = None
    amount_status: str = "unavailable"
    at: str = field(default_factory=now_iso)

    def __post_init__(self) -> None:
        if self.kind not in COST_KINDS:
            raise ValueError(f"unknown cost kind: {self.kind}")
        if self.amount_status not in ("exact", "estimated", "unavailable"):
            raise ValueError(f"unknown amount_status: {self.amount_status}")
        if self.amount is None and self.amount_status != "unavailable":
            raise ValueError("amount=None must be amount_status=unavailable")
        if self.amount is not None and self.amount_status == "unavailable":
            raise ValueError("amount is known but status=unavailable")
        if self.calls < 0 or self.duration_ms < 0:
            raise ValueError("calls/duration_ms must be >= 0")

    def as_dict(self) -> dict:
        return {
            "entry_id": self.entry_id,
            "run_id": self.run_id,
            "node_id": self.node_id,
            "worker_id": self.worker_id,
            "kind": self.kind,
            "calls": self.calls,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "frames": self.frames,
            "duration_ms": self.duration_ms,
            "amount": self.amount,
            "amount_status": self.amount_status,
            "at": self.at,
        }


class WorkerCostLedger:
    def __init__(self, run_id: str = "") -> None:
        self.run_id = run_id
        self.entries: list[WorkerCostEntry] = []

    def add(self, entry: WorkerCostEntry) -> WorkerCostEntry:
        self.entries.append(entry)
        return entry

    def add_call(self, *, node_id: str, worker_id: str, kind: str = "model", calls: int = 1,
                 input_tokens: int | None = None, output_tokens: int | None = None,
                 frames: int | None = None, duration_ms: int = 0,
                 amount: float | None = None, amount_status: str = "",
                 entry_id: str = "") -> WorkerCostEntry:
        status = amount_status or ("exact" if amount is not None else "unavailable")
        entry = WorkerCostEntry(
            entry_id=entry_id or f"cost_{len(self.entries) + 1:04d}",
            run_id=self.run_id, node_id=node_id, worker_id=worker_id, kind=kind,
            calls=calls, input_tokens=input_tokens, output_tokens=output_tokens,
            frames=frames, duration_ms=duration_ms, amount=amount, amount_status=status,
        )
        return self.add(entry)

    @property
    def known_total(self) -> float:
        return round(sum(e.amount for e in self.entries if e.amount is not None), 6)

    @property
    def unavailable_count(self) -> int:
        return sum(1 for e in self.entries if e.amount_status == "unavailable")

    @property
    def total(self) -> float | None:
        if not self.entries or self.unavailable_count:
            return None
        return self.known_total

    @property
    def amount_status(self) -> str:
        if not self.entries or self.unavailable_count:
            return "unavailable"
        if any(e.amount_status == "estimated" for e in self.entries):
            return "estimated"
        return "exact"

    @property
    def calls(self) -> int:
        return sum(e.calls for e in self.entries)

    @property
    def input_tokens(self) -> int | None:
        values = [e.input_tokens for e in self.entries if e.kind == "model"]
        if not values or any(v is None for v in values):
            return None
        return sum(values)  # type: ignore[arg-type]

    def by_kind(self) -> dict[str, dict]:
        out: dict[str, dict] = {}
        for kind in COST_KINDS:
            rows = [e for e in self.entries if e.kind == kind]
            if not rows:
                continue
            out[kind] = {
                "calls": sum(e.calls for e in rows),
                "amount": round(sum(e.amount for e in rows if e.amount is not None), 6)
                if all(e.amount is not None for e in rows) else None,
                "entries": len(rows),
            }
        return out

    def degradation_codes(self) -> list[str]:
        """价格未知不进降级列表：由 `cost_status`/`unavailable_count` 一等公民声明。

        否则任何没有价目表的部署都无法产出 `succeeded`（schema 不允许 succeeded 带降级），
        而"价格未知"并不是分析失败。操作失败（限流/超时）由调度器写降级。
        """
        return []

    def assert_balanced(self) -> None:
        """`total` 由明细推导，求和本身不会漂移；这里守住的是重复入账与手工篡改。"""
        entry_ids = [e.entry_id for e in self.entries]
        if len(entry_ids) != len(set(entry_ids)):
            raise CostMismatch("duplicate cost entry_id (double accounting)")
        amounts = [e.amount for e in self.entries if e.amount is not None]
        if self.total is not None and abs(self.total - sum(amounts)) > 1e-6:
            raise CostMismatch(f"total {self.total} != sum(entries) {sum(amounts)}")

    def summary(self) -> dict:
        return {
            "total": self.total,
            "known_total": self.known_total,
            "amount_status": self.amount_status,
            "currency": "USD",
            "calls": self.calls,
            "input_tokens": self.input_tokens,
            "unavailable_count": self.unavailable_count,
            "entries": len(self.entries),
            "by_kind": self.by_kind(),
        }
