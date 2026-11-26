"""多源（多视频）父子 Run、三态合并与取消/恢复（033 P5 · T067–T069 · FR-076..083）。

本模块是**库层**：只负责账本结构、合并规则与取消/恢复语义，不接平台 API、
不启动子进程、不调用模型。合成测试证明机制成立；真实的"多视频并行勘查"仍要等
执行面接线（见 T070+ 与既有多视频入口的迁移）。

三条纪律（对应 033 design §11）：

1. **每个子勘查独立**：自己的 `budget`、`coverage`、`verifier_ref` 与 `claims`；
   父级能逐子列出状态与失败原因（FR-078），不把子账本揉成一个。
2. **父成本分列**：`父 = Σ子 + merge + review`，三段分别可查，另给合计；
   不把公共成本摊进子预算、也不把子成本合并成"一坨"（T067）。
3. **合并三态、不投票**：`agree / conflict / insufficient_evidence`（FR-079）。
   冲突并列保留双方原话与引用（FR-082）；证据不足不得说成"都没有"；
   覆盖按**并集**声明（FR-080），不提供平均覆盖率来掩盖失败。
"""

from __future__ import annotations

import copy
import time
import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from . import coverage as coverage_mod
from .inherit import BUDGET_AXES

#: 子勘查状态。
CHILD_STATUSES = ("pending", "running", "completed", "failed", "cancelled")

#: 父 Run 状态。
PARENT_STATUSES = ("pending", "running", "completed", "failed", "cancelled")

#: claim 状态（与 031 裁决同词，不新造词）。
CLAIM_STATES = ("confirmed", "rejected", "suspected", "unreviewed", "unknown")

#: 合并三态（与 claim/裁决的词区分开，避免"没证据"被读成"否定"）。
MERGE_STATES = ("agree", "conflict", "insufficient_evidence")

#: 三态的中英标签（声明用）。
MERGE_LABELS: dict[str, tuple[str, str]] = {
    "agree": ("一致", "agree"),
    "conflict": ("冲突", "conflict"),
    "insufficient_evidence": ("证据不足", "insufficient evidence"),
}

#: 成本轴（与 `loop/cost.py` 的条目字段对齐）。
COST_AXES = ("tokens", "wall_ms", "cpu_s", "frames", "amount")

#: 多源并发上限（design §11.1：N = min(len(videos), max_children)）。
#: 062：8→16（用户决议 2026-11-26）；平台可经 PANOPTES_MAX_CHILDREN 覆盖
#: （settings.max_children → investigation.investigate 默认 cap）。
#: 超出部分仍按 055 语义显式"未提交、计入未看覆盖"，不静默丢弃。
MAX_CHILDREN = 16


class MultisourceError(ValueError):
    """多源账本结构错误（调用方用法问题，不是业务状态）。"""


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def _text(value: Any, label: str, *, allow_empty: bool = False) -> str:
    text = str(value or "").strip()
    if not text and not allow_empty:
        raise MultisourceError(f"{label} 不能为空")
    return text


def _num(value: Any, label: str) -> float:
    if isinstance(value, bool) or value is None:
        raise MultisourceError(f"{label} 必须是数值，收到 {value!r}")
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise MultisourceError(f"{label} 必须是数值，收到 {value!r}") from None
    if number != number or number in (float("inf"), float("-inf")):
        raise MultisourceError(f"{label} 必须是有限数值，收到 {value!r}")
    return number


def _deep(value: Any) -> Any:
    return copy.deepcopy(value)


# ---------------------------------------------------------------------------
# Claim（子勘查提交的结论）
# ---------------------------------------------------------------------------
def normalize_claim(claim: Mapping[str, Any]) -> dict[str, Any]:
    """校验单个 claim 并返回浅规整后的副本。

    `confirmed` / `rejected` 必须带：双语陈述 + 证据（引用哪段视频的哪个时间点）；
    `unknown` 允许空（它就是"不知道"的落点）。缺证据的"确认"会被拒收——
    这是宪法 I 在库层的入口检查。
    """
    if not isinstance(claim, Mapping):
        raise MultisourceError("claim 必须是 Mapping")
    claim_id = _text(claim.get("claim_id"), "claim.claim_id")
    claim_key = _text(claim.get("claim_key"), "claim.claim_key")
    state = _text(claim.get("state"), "claim.state")
    if state not in CLAIM_STATES:
        raise MultisourceError(f"claim.state 必须是 {CLAIM_STATES}，收到 {state!r}")
    statement_zh = str(claim.get("statement_zh") or "").strip()
    statement_en = str(claim.get("statement_en") or "").strip()
    evidence = _deep(list(claim.get("evidence") or []))
    if state in ("confirmed", "rejected", "suspected", "unreviewed"):
        if not statement_zh or not statement_en:
            raise MultisourceError(f"claim {claim_id} 是 {state}，必须给双语陈述")
        if not evidence:
            raise MultisourceError(f"claim {claim_id} 是 {state}，必须给证据引用")
    t_start = claim.get("t_start")
    t_end = claim.get("t_end")
    if t_start is not None:
        t_start = _num(t_start, "claim.t_start")
    if t_end is not None:
        t_end = _num(t_end, "claim.t_end")
    if t_start is not None and t_end is not None and t_end < t_start:
        raise MultisourceError(f"claim {claim_id} 的 t_end < t_start")
    return {
        "claim_id": claim_id,
        "claim_key": claim_key,
        "state": state,
        "statement_zh": statement_zh,
        "statement_en": statement_en,
        "evidence": evidence,
        "quote_zh": str(claim.get("quote_zh") or "").strip(),
        "quote_en": str(claim.get("quote_en") or "").strip(),
        "t_start": t_start,
        "t_end": t_end,
    }


def _public_claim(claim: Mapping[str, Any], video_id: str) -> dict[str, Any]:
    row = _deep(dict(claim))
    row["video_id"] = video_id
    return row


# ---------------------------------------------------------------------------
# ChildRun / ParentRun
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class ChildRun:
    """一个源的勘查账本。`budget`/`coverage`/`verifier_ref` **互相独立**。"""

    video_id: str
    duration_s: float
    budget: Mapping[str, Any]
    coverage: Mapping[str, Any]
    verifier_ref: str
    status: str = "pending"
    claims: tuple[dict[str, Any], ...] = ()
    cost: Mapping[str, Any] = field(default_factory=dict)
    error_zh: str = ""
    error_en: str = ""
    termination_reason_zh: str = ""
    termination_reason_en: str = ""
    attempts: int = 1
    previous_failures: tuple[dict[str, Any], ...] = ()
    started_at: str = ""
    finished_at: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "video_id", _text(self.video_id, "child.video_id"))
        object.__setattr__(self, "duration_s", round(max(0.0, _num(self.duration_s, "child.duration_s")), 6))
        if self.status not in CHILD_STATUSES:
            raise MultisourceError(f"child.status 必须是 {CHILD_STATUSES}，收到 {self.status!r}")
        object.__setattr__(self, "verifier_ref", _text(self.verifier_ref, "child.verifier_ref"))
        # 每个 child 的预算/覆盖/成本都是独立副本：调用方传同一个 dict 也不会串账。
        budget = _deep(dict(self.budget or {}))
        for axis in BUDGET_AXES:
            dim = dict(budget.get("dims", {}).get(axis) or {})
            dim.setdefault("total", 0.0)
            dim.setdefault("used", 0.0)
            budget.setdefault("dims", {})[axis] = dim
        budget.setdefault("preset", "standard")
        budget.setdefault("used_ratio", 0.0)
        budget.setdefault("threshold", 0.8)
        budget.setdefault("extension_locked", False)
        budget.setdefault("expansions", [])
        budget.setdefault("acknowledgement", None)
        budget.setdefault("stopped_by_budget", False)
        object.__setattr__(self, "budget", budget)
        object.__setattr__(self, "coverage", _deep(dict(self.coverage or {})))
        cleaned: list[dict[str, Any]] = []
        seen: set[str] = set()
        for claim in self.claims:
            item = normalize_claim(claim)
            if item["claim_id"] in seen:
                raise MultisourceError(f"child {self.video_id} 的 claim_id 重复：{item['claim_id']}")
            seen.add(item["claim_id"])
            cleaned.append(item)
        object.__setattr__(self, "claims", tuple(cleaned))
        object.__setattr__(self, "cost", _deep(dict(self.cost or {})))
        object.__setattr__(self, "attempts", max(1, int(self.attempts)))
        object.__setattr__(self, "previous_failures", tuple(_deep(list(self.previous_failures))))
        if self.status == "failed":
            if not self.error_zh or not self.error_en:
                raise MultisourceError("failed child 必须给双语失败原因（FR-081/083）")
        if self.status == "cancelled":
            if not self.termination_reason_zh or not self.termination_reason_en:
                raise MultisourceError("cancelled child 必须给双语终止原因（FR-083）")

    def claim(self, claim_key: str) -> dict[str, Any] | None:
        for item in self.claims:
            if item["claim_key"] == str(claim_key):
                return dict(item)
        return None

    @property
    def finished(self) -> bool:
        return self.status in ("completed", "failed", "cancelled")

    @property
    def coverage_partition(self) -> dict[str, float]:
        if not self.coverage:
            return coverage_mod.partition(
                coverage_mod.empty(float(self.duration_s)))
        return coverage_mod.partition(dict(self.coverage))

    def to_dict(self) -> dict[str, Any]:
        return {
            "video_id": self.video_id,
            "duration_s": self.duration_s,
            "status": self.status,
            "verifier_ref": self.verifier_ref,
            "budget": _deep(dict(self.budget)),
            "coverage": _deep(dict(self.coverage)),
            "claims": [_deep(item) for item in self.claims],
            "cost": _deep(dict(self.cost)),
            "error_zh": self.error_zh,
            "error_en": self.error_en,
            "termination_reason_zh": self.termination_reason_zh,
            "termination_reason_en": self.termination_reason_en,
            "attempts": self.attempts,
            "previous_failures": _deep(list(self.previous_failures)),
            "started_at": self.started_at,
            "finished_at": self.finished_at,
        }


@dataclass(frozen=True)
class ParentRun:
    """一次多源勘查的父账本：子账本 + 公共成本（merge/review）+ 状态与声明。"""

    run_id: str
    children: tuple[ChildRun, ...]
    merge_cost: Mapping[str, Any] = field(default_factory=dict)
    review_cost: Mapping[str, Any] = field(default_factory=dict)
    status: str = "pending"
    preset: str = "standard"
    declared_skipped: tuple[dict[str, Any], ...] = ()
    created_at: str = ""
    cancelled_at: str = ""
    declarations_zh: tuple[str, ...] = ()
    declarations_en: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "run_id", _text(self.run_id, "parent.run_id"))
        if self.status not in PARENT_STATUSES:
            raise MultisourceError(f"parent.status 必须是 {PARENT_STATUSES}，收到 {self.status!r}")
        children = tuple(_deep_child(child) for child in self.children)
        video_ids = [child.video_id for child in children]
        if len(set(video_ids)) != len(video_ids):
            raise MultisourceError(f"parent 的 video_id 重复：{video_ids}")
        verifier_refs = [child.verifier_ref for child in children]
        if len(set(verifier_refs)) != len(verifier_refs):
            raise MultisourceError("每个 child 必须有独立的 verifier_ref（不得共用复核员）")
        object.__setattr__(self, "children", children)
        object.__setattr__(self, "merge_cost", _deep(dict(self.merge_cost or {})))
        object.__setattr__(self, "review_cost", _deep(dict(self.review_cost or {})))
        object.__setattr__(self, "declared_skipped", tuple(_deep(list(self.declared_skipped))))
        object.__setattr__(self, "created_at", str(self.created_at or _now()))
        object.__setattr__(self, "declarations_zh", tuple(map(str, self.declarations_zh)))
        object.__setattr__(self, "declarations_en", tuple(map(str, self.declarations_en)))

    # -- 查询 -----------------------------------------------------------
    def child(self, video_id: str) -> ChildRun | None:
        for child in self.children:
            if child.video_id == str(video_id):
                return child
        return None

    def active_children(self) -> tuple[ChildRun, ...]:
        return tuple(child for child in self.children
                     if child.status in ("pending", "running"))

    def unfinished_children(self) -> tuple[ChildRun, ...]:
        """尚未**成功完成**的 child：pending/running/failed/cancelled（resume 的重跑集合）。"""
        return tuple(child for child in self.children if child.status != "completed")

    def completed_children(self) -> tuple[ChildRun, ...]:
        return tuple(child for child in self.children if child.status == "completed")

    def pending_children(self) -> tuple[ChildRun, ...]:
        return tuple(child for child in self.children
                     if child.status not in ("completed", "failed", "cancelled"))

    def cost_breakdown(self) -> dict[str, Any]:
        """父成本 = Σ子 + merge + review；三段分列，另给合计（T067）。"""
        per_child = {child.video_id: _cost_vector(child.cost) for child in self.children}
        children_total = _sum_vectors(per_child.values())
        merge = _cost_vector(self.merge_cost)
        review = _cost_vector(self.review_cost)
        total = _sum_vectors([children_total, merge, review])
        total["formula"] = "sum(children) + merge + review"
        return {
            "children": per_child,
            "children_total": children_total,
            "merge": merge,
            "review": review,
            "total": total,
            "fields_separate": True,
            "note_zh": "父成本分列：子勘查合计 / 合并 / 复核；合计=三者之和，不把公共成本摊进子预算。",
            "note_en": ("parent cost is split into children total / merge / review; total is their "
                        "sum and common cost is never folded into child budgets."),
        }

    def coverage(self) -> dict[str, Any]:
        return union_coverage(self.children, unsubmitted=self.declared_skipped)

    def merge(self) -> dict[str, Any]:
        report = merge_sources(self)
        report["cost"] = self.cost_breakdown()
        return report

    def with_status(self, status: str, *, declarations_zh: Sequence[str] = (),
                    declarations_en: Sequence[str] = ()) -> "ParentRun":
        return _replace_parent(self, status=status,
                               declarations_zh=tuple(self.declarations_zh) + tuple(declarations_zh),
                               declarations_en=tuple(self.declarations_en) + tuple(declarations_en))

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "status": self.status,
            "preset": self.preset,
            "created_at": self.created_at,
            "cancelled_at": self.cancelled_at,
            "children": [child.to_dict() for child in self.children],
            "declared_skipped": _deep(list(self.declared_skipped)),
            "merge_cost": _deep(dict(self.merge_cost)),
            "review_cost": _deep(dict(self.review_cost)),
            "declarations_zh": list(self.declarations_zh),
            "declarations_en": list(self.declarations_en),
        }


def _deep_child(child: ChildRun) -> ChildRun:
    """重建一次 child，确保父账本不共享子账本里的可变 dict。"""
    if not isinstance(child, ChildRun):
        raise MultisourceError("children 里必须都是 ChildRun")
    return ChildRun(
        video_id=child.video_id, duration_s=child.duration_s,
        budget=_deep(dict(child.budget)), coverage=_deep(dict(child.coverage)),
        verifier_ref=child.verifier_ref, status=child.status,
        claims=tuple(_deep(list(child.claims))), cost=_deep(dict(child.cost)),
        error_zh=child.error_zh, error_en=child.error_en,
        termination_reason_zh=child.termination_reason_zh,
        termination_reason_en=child.termination_reason_en,
        attempts=child.attempts, previous_failures=tuple(_deep(list(child.previous_failures))),
        started_at=child.started_at, finished_at=child.finished_at,
    )


def _replace_parent(parent: ParentRun, **patch: Any) -> ParentRun:
    data = {
        "run_id": parent.run_id, "children": parent.children,
        "merge_cost": parent.merge_cost, "review_cost": parent.review_cost,
        "status": parent.status, "preset": parent.preset,
        "declared_skipped": parent.declared_skipped, "created_at": parent.created_at,
        "cancelled_at": parent.cancelled_at,
        "declarations_zh": parent.declarations_zh,
        "declarations_en": parent.declarations_en,
    }
    data.update(patch)
    return ParentRun(**data)


# ---------------------------------------------------------------------------
# 成本向量
# ---------------------------------------------------------------------------
def _cost_vector(cost: Mapping[str, Any] | None) -> dict[str, Any]:
    """把一段成本整理成固定轴；缺失/未知轴保留 None 并单列，不当作 0。"""
    vector: dict[str, Any] = {}
    unknown: list[str] = []
    for axis in COST_AXES:
        value = (cost or {}).get(axis)
        if value is None:
            vector[axis] = None
            unknown.append(axis)
            continue
        vector[axis] = round(_num(value, f"cost.{axis}"), 6)
    vector["unknown_axes"] = unknown
    return vector


def _sum_vectors(vectors: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    total = {axis: 0.0 for axis in COST_AXES}
    unknown: set[str] = set()
    for vector in vectors:
        for axis in COST_AXES:
            value = vector.get(axis)
            if value is None:
                unknown.add(axis)
            else:
                total[axis] += float(value)
    total = {axis: round(value, 6) for axis, value in total.items()}
    total["unknown_axes"] = sorted(unknown)
    return total


# ---------------------------------------------------------------------------
# T067：预算派生 + 建父 Run
# ---------------------------------------------------------------------------
def _budget_totals(base_budget: Mapping[str, Any]) -> dict[str, float]:
    """接受完整 budget dict 或 {axis: {total}} / {axis: 数值}，取出各轴总量。"""
    if not isinstance(base_budget, Mapping):
        raise MultisourceError("base_budget 必须是 Mapping")
    dims = base_budget.get("dims") if isinstance(base_budget.get("dims"), Mapping) else base_budget
    totals: dict[str, float] = {}
    for axis in BUDGET_AXES:
        item = dims.get(axis) if isinstance(dims, Mapping) else None
        if isinstance(item, Mapping):
            value = item.get("total", item.get("used", 0.0))
        else:
            value = item
        totals[axis] = round(max(0.0, _num(value, f"base_budget.{axis}")), 6) if value is not None else 0.0
    return totals


def allocate_budgets(base_budget: Mapping[str, Any], n_children: int, *,
                     merge_reserve: Mapping[str, Any] | None = None,
                     review_reserve: Mapping[str, Any] | None = None,
                     min_child: Mapping[str, Any] | None = None,
                     max_children: int = MAX_CHILDREN) -> dict[str, Any]:
    """按 design §11.1 派生每个子勘查的预算（FR-077）。

    `base` 先扣 `merge_reserve + review_reserve`，再在 N 个 child 间平分；
    N 先被 `max_children` 限制，再被 `min_child` 下限**继续减段数**（先减视频数、
    再减单路预算），被减掉的视频必须显式声明，不静默跳过。
    """
    if isinstance(n_children, bool) or int(n_children) < 0:
        raise MultisourceError("n_children 必须是非负整数")
    if isinstance(max_children, bool) or int(max_children) < 1:
        raise MultisourceError("max_children 必须是正整数")
    totals = _budget_totals(base_budget)
    merge = _budget_totals(merge_reserve or {})
    review = _budget_totals(review_reserve or {})
    reserve = {axis: round(merge[axis] + review[axis], 6) for axis in BUDGET_AXES}
    available = {axis: round(max(0.0, totals[axis] - reserve[axis]), 6) for axis in BUDGET_AXES}
    zero_axes = [axis for axis in BUDGET_AXES if totals[axis] > 0 and available[axis] <= 0]

    count = min(int(n_children), int(max_children))
    if all(available[axis] <= 0 for axis in BUDGET_AXES):
        count = 0          # 预留后毫无预算：一段都不应跑（声明未看，不静默满额）
    floor: dict[str, float] = {}
    if min_child:
        for axis in BUDGET_AXES:
            value = min_child.get(axis, 0.0)
            floor[axis] = round(max(0.0, _num(value, f"min_child.{axis}")), 6)
        limits = [int(available[axis] // floor[axis]) for axis in BUDGET_AXES if floor[axis] > 0]
        if limits:
            count = min(count, min(limits))
    count = max(0, count)
    per_child = {axis: (round(available[axis] / count, 6) if count else 0.0)
                 for axis in BUDGET_AXES}
    preset = str((base_budget or {}).get("preset") or "standard")
    threshold = (base_budget or {}).get("threshold", 0.8)
    budget = {
        "preset": preset,
        "dims": {axis: {"total": per_child[axis], "used": 0.0} for axis in BUDGET_AXES},
        "used_ratio": 0.0,
        "threshold": threshold,
        "extension_locked": False,
        "expansions": [],
        "acknowledgement": None,
        "stopped_by_budget": count == 0,
    }
    skipped = max(0, int(n_children) - count)
    declarations_zh: list[str] = [
        f"多源预算派生：base {totals}，先扣合并+复核 {reserve}，可用 {available}；"
        f"本次 {count} 个子勘查各分得 {per_child}。"]
    declarations_en: list[str] = [
        f"multi-source budget: base {totals} minus merge+review reserve {reserve} gives "
        f"{available}; {count} child run(s) get {per_child} each."]
    if skipped:
        declarations_zh.append(f"本次只看 {count} 段，其余 {skipped} 段未看（预算/并发上限，已声明）。")
        declarations_en.append(f"only {count} video(s) will be inspected; {skipped} remain unwatched "
                               "(budget/concurrency cap, declared).")
    if zero_axes:
        labels_zh = "、".join(zero_axes)
        declarations_zh.append(f"{labels_zh} 预算被预留吃光为 0：子勘查只能做零 token 取证，"
                               "需要模型判读时先申请扩张（不得静默按满额跑）。")
        declarations_en.append(f"{', '.join(zero_axes)} budget is 0 after reserves: child runs may only "
                               "do zero-token work; request an extension before any model call "
                               "(never silently run at full budget).")
    return {
        "budget": budget,
        "base": totals,
        "reserve": reserve,
        "available": available,
        "per_child": per_child,
        "zero_axes": zero_axes,
        "n_children": count,
        "requested": int(n_children),
        "skipped": skipped,
        "min_child": floor,
        "declarations_zh": declarations_zh,
        "declarations_en": declarations_en,
    }


def _video_specs(videos: Sequence[Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for index, item in enumerate(videos):
        if isinstance(item, Mapping):
            video_id = _text(item.get("video_id") or item.get("id"), f"videos[{index}].video_id")
            duration = _num(item.get("duration_s", 0.0), f"videos[{index}].duration_s")
        elif isinstance(item, Sequence) and not isinstance(item, (str, bytes)) and len(item) == 2:
            video_id = _text(item[0], f"videos[{index}].video_id")
            duration = _num(item[1], f"videos[{index}].duration_s")
        else:
            raise MultisourceError(f"videos[{index}] 必须是 {{video_id,duration_s}} 或 (video_id,duration_s)")
        out.append({"video_id": video_id, "duration_s": round(max(0.0, duration), 6)})
    ids = [item["video_id"] for item in out]
    if len(set(ids)) != len(ids):
        raise MultisourceError(f"videos 的 video_id 重复：{ids}")
    return out


def _cost_to_budget_reserve(cost: Mapping[str, Any] | None) -> dict[str, float]:
    """把成本口径（wall_ms）换算成预算口径（wall_s）；其余轴同名。"""
    cost = cost or {}
    return {
        "tokens": float(cost.get("tokens") or 0.0),
        "wall_s": float(cost.get("wall_ms") or 0.0) / 1000.0,
        "cpu_s": float(cost.get("cpu_s") or 0.0),
        "frames": float(cost.get("frames") or 0.0),
    }


def plan_parent_run(videos: Sequence[Any], *, base_budget: Mapping[str, Any],
                    merge_cost: Mapping[str, Any] | None = None,
                    review_cost: Mapping[str, Any] | None = None,
                    merge_reserve: Mapping[str, Any] | None = None,
                    review_reserve: Mapping[str, Any] | None = None,
                    min_child: Mapping[str, Any] | None = None,
                    max_children: int = MAX_CHILDREN,
                    run_id: str = "") -> ParentRun:
    """按预算派生建一个父 Run（每个 child 独立预算/覆盖/verifier）。

    `merge_cost` / `review_cost` 是**成本口径**（tokens/wall_ms/cpu_s/frames），
    既进入父成本分列，也按 design §11.1 从 base 里预留（wall_ms 换 wall_s）；
    要直接给预算口径的预留，用 `merge_reserve` / `review_reserve`。
    """
    specs = _video_specs(videos)
    run_id = _text(run_id, "run_id", allow_empty=True) or _new_id("mrow")
    allocation = allocate_budgets(
        base_budget, len(specs),
        merge_reserve=merge_reserve if merge_reserve is not None else _cost_to_budget_reserve(merge_cost),
        review_reserve=review_reserve if review_reserve is not None else _cost_to_budget_reserve(review_cost),
        min_child=min_child, max_children=max_children)
    count = int(allocation["n_children"])
    children: list[ChildRun] = []
    for spec in specs[:count]:
        children.append(ChildRun(
            video_id=spec["video_id"], duration_s=spec["duration_s"],
            budget=_deep(allocation["budget"]), coverage=coverage_mod.empty(spec["duration_s"]),
            verifier_ref=f"verifier:{run_id}:{spec['video_id']}",
            status="pending"))
    skipped = tuple(
        {"video_id": spec["video_id"], "duration_s": spec["duration_s"],
         "reason_zh": "未提交：多源预算/并发上限（已声明）",
         "reason_en": "not submitted: multi-source budget/concurrency cap (declared)"}
        for spec in specs[count:])
    preset = str((base_budget or {}).get("preset") or "standard")
    return ParentRun(
        run_id=run_id, children=tuple(children),
        merge_cost=_cost_vector(merge_cost) if merge_cost else {},
        review_cost=_cost_vector(review_cost) if review_cost else {},
        status="pending", preset=preset, declared_skipped=skipped,
        declarations_zh=tuple(allocation["declarations_zh"]),
        declarations_en=tuple(allocation["declarations_en"]),
    )


# ---------------------------------------------------------------------------
# T068：覆盖并集（FR-080）
# ---------------------------------------------------------------------------
def union_coverage(children: Iterable[ChildRun],
                   *, unsubmitted: Iterable[Mapping[str, Any]] = ()) -> dict[str, Any]:
    """按并集声明多源覆盖：分别列出细看/测量/抽样/仅索引/未看/失败，**不平均**。"""
    rows: list[dict[str, Any]] = []
    total = 0.0
    sums = {lane: 0.0 for lane in ("inspected", "measured", "sampled", "indexed", "failed", "unknown")}
    for child in sorted(children, key=lambda item: item.video_id):
        if not isinstance(child, ChildRun):
            raise MultisourceError("union_coverage 需要 ChildRun")
        part = child.coverage_partition
        covered = sum(part.get(lane, 0.0) for lane in ("inspected", "measured", "sampled", "indexed"))
        duration = round(max(float(child.duration_s), float(part.get("duration_s") or 0.0)), 6)
        # coverage 自身如果不足时长（中途失败/未建全），缺口按子状态归 failed 或 unwatched。
        gap = round(max(0.0, duration - covered - part.get("failed", 0.0)
                        - part.get("unknown", 0.0)), 6)
        if child.status == "failed":
            # 失败子：未看部分归 failed，而不是"没看"；也不抵消其它子。
            failed = round(part.get("failed", 0.0) + part.get("unknown", 0.0) + gap, 6)
            unwatched = 0.0
        else:
            failed = round(part.get("failed", 0.0), 6)
            unwatched = round(part.get("unknown", 0.0) + gap, 6)
        row = {
            "video_id": child.video_id,
            "status": child.status,
            "duration_s": duration,
            "inspected_s": round(part.get("inspected", 0.0), 6),
            "measured_s": round(part.get("measured", 0.0), 6),
            "sampled_s": round(part.get("sampled", 0.0), 6),
            "indexed_s": round(part.get("indexed", 0.0), 6),
            "failed_s": failed,
            "unwatched_s": unwatched,
            "failure_reason_zh": child.error_zh if child.status == "failed" else "",
            "failure_reason_en": child.error_en if child.status == "failed" else "",
        }
        rows.append(row)
        total = round(total + duration, 6)
        for lane in sums:
            key = "unknown" if lane == "unknown" else f"{lane}_s"
            if lane == "failed":
                sums[lane] = round(sums[lane] + failed, 6)
            elif lane == "unknown":
                sums[lane] = round(sums[lane] + unwatched, 6)
            else:
                sums[lane] = round(sums[lane] + float(row[key]), 6)

    for index, item in enumerate(unsubmitted):
        if not isinstance(item, Mapping):
            raise MultisourceError(f"unsubmitted[{index}] 必须是 Mapping")
        duration = round(max(0.0, _num(item.get("duration_s", 0.0), "unsubmitted.duration_s")), 6)
        rows.append({"video_id": str(item.get("video_id") or f"unsubmitted:{index}"),
                     "status": "not_submitted", "duration_s": duration,
                     "inspected_s": 0.0, "measured_s": 0.0, "sampled_s": 0.0,
                     "indexed_s": 0.0, "failed_s": 0.0, "unwatched_s": duration,
                     "failure_reason_zh": "", "failure_reason_en": ""})
        total = round(total + duration, 6)
        sums["unknown"] = round(sums["unknown"] + duration, 6)

    rows.sort(key=lambda row: (row["video_id"], row["status"]))
    accounted = round(sums["inspected"] + sums["measured"] + sums["sampled"] + sums["indexed"], 6)
    balanced = abs(accounted + sums["failed"] + sums["unknown"] - total) <= 1e-6
    failed_children = [row for row in rows if row["status"] == "failed"]
    declarations_zh = [
        f"覆盖按并集声明：总时长 {total:.2f}s；细看 {sums['inspected']:.2f}s；"
        f"测量 {sums['measured']:.2f}s；抽样 {sums['sampled']:.2f}s；"
        f"仅索引 {sums['indexed']:.2f}s；失败 {sums['failed']:.2f}s；未看 {sums['unknown']:.2f}s。",
        "不提供平均覆盖率——它会把某一段完全没看掩盖掉。",
    ]
    declarations_en = [
        f"coverage declared as a union: total {total:.2f}s; inspected {sums['inspected']:.2f}s; "
        f"measured {sums['measured']:.2f}s; sampled {sums['sampled']:.2f}s; "
        f"indexed {sums['indexed']:.2f}s; failed {sums['failed']:.2f}s; "
        f"unwatched {sums['unknown']:.2f}s.",
        "average coverage is deliberately not reported: it hides a video that was never watched.",
    ]
    for row in failed_children:
        declarations_zh.append(
            f"子勘查 {row['video_id']} 失败（{row['failure_reason_zh'] or '未给原因'}）："
            "其未看部分计入失败，且不影响其它子勘查的覆盖。")
        declarations_en.append(
            f"child run {row['video_id']} failed ({row['failure_reason_en'] or 'no reason'}): "
            "its unwatched part counts as failed and does not offset other children's coverage.")
    return {
        "duration_s": total,
        "accounted_s": accounted,
        "inspected_s": sums["inspected"],
        "measured_s": sums["measured"],
        "sampled_s": sums["sampled"],
        "indexed_s": sums["indexed"],
        "failed_s": sums["failed"],
        "unwatched_s": sums["unknown"],
        "balanced": balanced,
        "videos": rows,
        "declarations_zh": declarations_zh,
        "declarations_en": declarations_en,
        "notes_zh": ["失败与未看分开列：失败是「试过但没拿到」，未看是「根本没试」。",
                     "取消的子勘查：已看部分保留，未看部分计入未看（不是失败）。",
                     "未提交的视频按未看计入总时长。"],
        "notes_en": ["failed and unwatched are listed separately: failed means tried without a "
                     "usable result; unwatched means never attempted.",
                     "cancelled children keep what was watched; the rest counts as unwatched, not failed.",
                     "videos that were never submitted count as unwatched in the total duration."],
    }


# ---------------------------------------------------------------------------
# T068：三态合并（FR-079 / FR-082）
# ---------------------------------------------------------------------------
def _children_of(sources: Any) -> tuple[ChildRun, ...]:
    if isinstance(sources, ParentRun):
        return sources.children
    if isinstance(sources, ChildRun):
        raise MultisourceError("merge_sources 需要多个 child；单个 child 用 list 包一下")
    children = tuple(sources)
    for child in children:
        if not isinstance(child, ChildRun):
            raise MultisourceError("merge_sources 需要 ChildRun 序列或 ParentRun")
    return children


def _source_row(child: ChildRun, claim: Mapping[str, Any] | None) -> dict[str, Any]:
    if claim is None:
        return {
            "video_id": child.video_id,
            "claim_id": "",
            "provided": False,
            "state": "unknown",
            "statement_zh": "",
            "statement_en": "",
            "quote_zh": "",
            "quote_en": "",
            "t_start": None,
            "t_end": None,
            "evidence": [],
            "reason_zh": "该子勘查未提交此结论，按未知处理",
            "reason_en": "this child did not submit the claim; treated as unknown",
        }
    row = _public_claim(claim, child.video_id)
    row["provided"] = True
    row["reason_zh"] = ""
    row["reason_en"] = ""
    return row


def _merge_verdict(claim_key: str, sources: Sequence[dict[str, Any]]) -> dict[str, Any]:
    provided = [row for row in sources if row["provided"]]
    states = {row["state"] for row in provided}
    missing = [row["video_id"] for row in sources if not row["provided"]]
    row: dict[str, Any] = {
        "claim_key": claim_key,
        "sources": list(sources),
        "missing_videos": missing,
        "resolution": None,          # 冲突绝不投票/平均消解
        "requires_review": False,
    }
    if "confirmed" in states and "rejected" in states:
        row.update({
            "state": "conflict",
            "polarity": None,
            "requires_review": True,
            "reason_zh": "子勘查结论冲突：既有确认也有否决，双方原话与证据并列保留，不投票、不平均。",
            "reason_en": ("child claims conflict: both confirmations and rejections exist; quotes "
                          "and evidence are kept side by side, with no voting or averaging."),
        })
    elif len(provided) >= 2 and states == {"confirmed"} and not missing:
        row.update({"state": "agree", "polarity": "positive",
                    "reason_zh": "所有子勘查都确认该结论。",
                    "reason_en": "all child runs confirmed the claim."})
    elif len(provided) >= 2 and states == {"rejected"} and not missing:
        row.update({"state": "agree", "polarity": "negative",
                    "reason_zh": "所有子勘查都否决该结论；这是跨源一致否定，不是「没有证据」。",
                    "reason_en": ("all child runs rejected the claim; this is a consistent negative "
                                  "across sources, not absence of evidence.")})
    else:
        unknown = sorted({row["video_id"] for row in provided if row["state"] in {"unknown", "unreviewed", "suspected"}})
        missing_zh = "、".join(missing)
        unknown_zh = "、".join(unknown)
        row.update({
            "state": "insufficient_evidence",
            "polarity": None,
            "reason_zh": ("证据不足，无法合并出结论："
                          + (f"未提交：{missing_zh}；" if missing else "")
                          + (f"未知：{unknown_zh}；" if unknown else "")
                          + ("只有 1 个子勘查；" if len(provided) == 1 else "")
                          + "需要补看/追加预算，不得写成「都没有」。"),
            "reason_en": ("insufficient evidence to merge: "
                          + (f"missing {missing}; " if missing else "")
                          + (f"unknown {unknown}; " if unknown else "")
                          + ("only one child run; " if len(provided) == 1 else "")
                          + "more coverage/budget is required, and this must not be written as "
                            "'neither'."),
        })
    return row


def merge_sources(sources: Any, *, unsubmitted: Iterable[Mapping[str, Any]] | None = None
                  ) -> dict[str, Any]:
    """多源合并：三态 + 冲突并列 + 覆盖并集 + 确定性排序（FR-079/080/082）。

    `sources` 可以是 `ParentRun`（推荐，自动带 merge/review 成本）或 `ChildRun` 序列。
    每个 child 对同一 `claim_key` 至多一条 claim；缺失即按 unknown 参与合并，
    并写明"未提交"，不用静默忽略冒充一致。
    """
    children = _children_of(sources)
    skipped = (list(sources.declared_skipped) if isinstance(sources, ParentRun)
               else list(unsubmitted or []))
    keys = sorted({claim["claim_key"] for child in children for claim in child.claims})
    verdicts: list[dict[str, Any]] = []
    for key in keys:
        rows = [_source_row(child, child.claim(key)) for child in children]
        rows.sort(key=lambda row: (row["video_id"], row["claim_id"]))
        verdicts.append(_merge_verdict(key, rows))
    counts = {state: 0 for state in MERGE_STATES}
    for verdict in verdicts:
        counts[verdict["state"]] += 1
    if counts["conflict"]:
        overall = "conflict"
    elif counts["insufficient_evidence"] or not verdicts:
        overall = "insufficient_evidence"
    else:
        overall = "agree"

    coverage = union_coverage(children, unsubmitted=skipped)
    children_rows = [
        {"video_id": child.video_id, "status": child.status,
         "verifier_ref": child.verifier_ref, "claims": len(child.claims),
         "error_zh": child.error_zh, "error_en": child.error_en}
        for child in sorted(children, key=lambda item: item.video_id)
    ]
    claims_flat = [
        {"claim_key": verdict["claim_key"], **source}
        for verdict in verdicts for source in verdict["sources"] if source["provided"]
    ]
    claims_flat.sort(key=lambda row: (row["claim_key"], row["video_id"], row["claim_id"]))
    declarations_zh = [
        f"合并三态：一致 {counts['agree']} 项、冲突 {counts['conflict']} 项、"
        f"证据不足 {counts['insufficient_evidence']} 项（整体：{MERGE_LABELS[overall][0]}）。",
        "冲突并列保留，不投票、不平均；证据不足不得写成「都没有」。",
        *coverage["declarations_zh"],
    ]
    declarations_en = [
        f"merge tri-state: agree {counts['agree']}, conflict {counts['conflict']}, "
        f"insufficient_evidence {counts['insufficient_evidence']} (overall: {MERGE_LABELS[overall][1]}).",
        "conflicts are kept side by side with no voting or averaging; insufficient evidence is "
        "never written as 'neither'.",
        *coverage["declarations_en"],
    ]
    report: dict[str, Any] = {
        "overall_state": overall,
        "counts": counts,
        "verdicts": verdicts,
        "claims": claims_flat,
        "children": children_rows,
        "coverage": coverage,
        "cost": (sources.cost_breakdown() if isinstance(sources, ParentRun) else None),
        "declarations_zh": declarations_zh,
        "declarations_en": declarations_en,
        "notes_zh": [
            "合并只排序与并列，不做「多数票」或「取平均」。",
            "每条一致/冲突结论都带来源视频与时间点（引用可回查）。",
        ],
        "notes_en": [
            "merging only orders and juxtaposes claims; no majority vote and no averaging.",
            "every agreed/conflicting claim carries its source video and time point for citation.",
        ],
    }
    return report


# ---------------------------------------------------------------------------
# T069：取消 / 恢复 / 子失败入父覆盖（FR-081/083）
# ---------------------------------------------------------------------------
def cancel_parent(parent: ParentRun, *, reason_zh: str, reason_en: str) -> dict[str, Any]:
    """父取消传播到**未完成** child；已完成/已失败的 child 保留自己的状态与原因。"""
    reason_zh = _text(reason_zh, "cancel.reason_zh")
    reason_en = _text(reason_en, "cancel.reason_en")
    if parent.status in ("completed", "failed", "cancelled"):
        return {
            "applied": False,
            "parent": parent,
            "cancelled": [],
            "preserved": _preserved_rows(parent),
            "declarations_zh": [f"父 Run 已处于 {parent.status}，取消不生效。"],
            "declarations_en": [f"parent run is already {parent.status}; cancellation is a no-op."],
        }
    cancelled: list[str] = []
    children: list[ChildRun] = []
    for child in parent.children:
        if child.status in ("pending", "running"):
            cancelled.append(child.video_id)
            children.append(_replace_child(
                child, status="cancelled",
                termination_reason_zh=f"{reason_zh}（父 Run 取消传播）",
                termination_reason_en=f"{reason_en} (propagated from parent cancellation)",
                finished_at=_now()))
        else:
            children.append(child)
    updated = _replace_parent(parent, children=tuple(children), status="cancelled",
                              cancelled_at=_now())
    return {
        "applied": True,
        "parent": updated,
        "cancelled": sorted(cancelled),
        "preserved": _preserved_rows(parent),
        "declarations_zh": [
            f"取消已传播到 {len(cancelled)} 个未完成子勘查：{sorted(cancelled)}。",
            "已完成/已失败的子勘查保留自己的状态与终止原因（FR-083）。",
            "取消不重写已产出的覆盖与 claims。",
        ],
        "declarations_en": [
            f"cancellation propagated to {len(cancelled)} unfinished child run(s): {sorted(cancelled)}.",
            "completed/failed children keep their own status and termination reasons (FR-083).",
            "cancellation does not rewrite coverage or claims already produced.",
        ],
    }


def resume_parent(parent: ParentRun) -> dict[str, Any]:
    """恢复父 Run：只把**未完成** child 重新排队，已完成的 child 不重跑。"""
    if parent.status not in ("cancelled", "failed"):
        return {
            "applied": False,
            "parent": parent,
            "run": [],
            "skipped_completed": [child.video_id for child in parent.children
                                  if child.status == "completed"],
            "declarations_zh": [f"父 Run 当前状态为 {parent.status}，只有 cancelled/failed 才需要恢复。"],
            "declarations_en": [f"parent run is {parent.status}; only cancelled/failed runs can resume."],
        }
    run: list[str] = []
    skipped: list[str] = []
    children: list[ChildRun] = []
    for child in parent.children:
        if child.status == "completed":
            skipped.append(child.video_id)
            children.append(child)
            continue
        run.append(child.video_id)
        previous = list(child.previous_failures)
        if child.status != "pending" or child.error_zh or child.termination_reason_zh:
            previous.append({
                "attempt": child.attempts,
                "status": child.status,
                "error_zh": child.error_zh,
                "error_en": child.error_en,
                "termination_reason_zh": child.termination_reason_zh,
                "termination_reason_en": child.termination_reason_en,
                "at": child.finished_at,
            })
        children.append(_replace_child(
            child, status="pending", attempts=child.attempts + 1,
            error_zh="", error_en="", termination_reason_zh="",
            termination_reason_en="", previous_failures=tuple(previous),
            started_at="", finished_at=""))
    updated = _replace_parent(parent, children=tuple(children), status="running")
    return {
        "applied": True,
        "parent": updated,
        "run": run,
        "skipped_completed": skipped,
        "declarations_zh": [
            f"恢复：重跑 {len(run)} 个未完成子勘查；跳过 {len(skipped)} 个已完成子勘查（不重跑）。",
            "失败/取消的子勘查会重试，之前的失败原因保留在 previous_failures 里可审计。",
        ],
        "declarations_en": [
            f"resume: re-queued {len(run)} unfinished child run(s); skipped {len(skipped)} "
            f"completed child run(s) (never re-run).",
            "failed/cancelled children are retried and their previous failure reasons stay in "
            "previous_failures for audit.",
        ],
    }


def mark_child(parent: ParentRun, video_id: str, *, status: str,
               error_zh: str = "", error_en: str = "",
               coverage: Mapping[str, Any] | None = None,
               claims: Sequence[Mapping[str, Any]] | None = None,
               cost: Mapping[str, Any] | None = None) -> ParentRun:
    """更新一个 child 的状态/覆盖/claims/成本（失败必须带双语原因）。"""
    if status not in CHILD_STATUSES:
        raise MultisourceError(f"child.status 必须是 {CHILD_STATUSES}，收到 {status!r}")
    target = parent.child(video_id)
    if target is None:
        raise MultisourceError(f"父 Run 里没有该 video：{video_id}")
    if status == "failed" and (not error_zh or not error_en):
        raise MultisourceError("标记 child 失败必须给双语原因（FR-081）")
    patch: dict[str, Any] = {"status": status, "error_zh": error_zh, "error_en": error_en}
    if status in ("pending", "running", "completed", "failed"):
        # 旧终止原因只属于 cancelled；状态变了就清掉，避免把两段生命周期混在一起。
        patch["termination_reason_zh"] = ""
        patch["termination_reason_en"] = ""
    if coverage is not None:
        patch["coverage"] = _deep(dict(coverage))
    if claims is not None:
        patch["claims"] = tuple(_deep(list(claims)))
    if cost is not None:
        patch["cost"] = _deep(dict(cost))
    if status in ("completed", "failed"):
        patch["finished_at"] = _now()
    children = tuple(_replace_child(child, **patch) if child.video_id == target.video_id else child
                     for child in parent.children)
    return _replace_parent(parent, children=children)


def mark_child_failed(parent: ParentRun, video_id: str, *, error_zh: str,
                      error_en: str, cost: Mapping[str, Any] | None = None) -> ParentRun:
    """子勘查失败：状态 failed；其未看部分在父覆盖里计入 failed（FR-081）。"""
    return mark_child(parent, video_id, status="failed", error_zh=error_zh,
                      error_en=error_en, cost=cost)


def _replace_child(child: ChildRun, **patch: Any) -> ChildRun:
    data = child.to_dict()
    data.update(patch)
    return ChildRun(**data)


def _preserved_rows(parent: ParentRun) -> list[dict[str, Any]]:
    rows = []
    for child in parent.children:
        if child.status in ("completed", "failed", "cancelled"):
            rows.append({
                "video_id": child.video_id,
                "status": child.status,
                "reason_zh": child.error_zh or child.termination_reason_zh,
                "reason_en": child.error_en or child.termination_reason_en,
            })
    return rows


__all__ = [
    "BUDGET_AXES",
    "CHILD_STATUSES",
    "CLAIM_STATES",
    "COST_AXES",
    "ChildRun",
    "MAX_CHILDREN",
    "MERGE_LABELS",
    "MERGE_STATES",
    "MultisourceError",
    "PARENT_STATUSES",
    "ParentRun",
    "allocate_budgets",
    "cancel_parent",
    "mark_child",
    "mark_child_failed",
    "merge_sources",
    "normalize_claim",
    "plan_parent_run",
    "resume_parent",
    "union_coverage",
]
