"""成本账本（P0-6）：每一次模型/工具调用都必须可归因。

**问题**：此前 planner / revise / synthesis 的 token 完全不进账，像素工具把
`wall_ms/cpu_s` 写死 0，`run.used` 只来自观察 cost——于是"谁决定看这帧、花了多少"
答不出来，也无法与 `calls.jsonl` 对账。

**口径**：

- 每条 `CostEntry` 对应一次 invocation（含失败/迟到）；
- `role` 覆盖 make_plan / next_action / revise / vision / verifier / synthesis / merge / tool；
- `status` 与 `validity` 正交：`ok / error / timeout / late_after_cancel / unknown`；
- 未知用量写 `unknown`（`None`），**不得写 0**；
- `run.used = Σ entries`，逐笔可复算。
"""

from __future__ import annotations

import time
import uuid
from typing import Any, Iterable

ROLES = (
    "make_plan", "next_action", "revise", "vision", "verifier",
    "synthesis", "merge", "tool",
)
STATUSES = ("ok", "error", "timeout", "late_after_cancel", "unknown")


def now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def new_entry(*, role: str, status: str = "ok", model: str = "",
              prompt_version: str = "", input_tokens: int | None = None,
              output_tokens: int | None = None, cached_tokens: int | None = None,
              image_count: int | None = None, wall_ms: float | None = None,
              cpu_s: float | None = None, frames: int | None = None,
              amount: float | None = None,
              provider: str = "", provider_request_id: str = "",
              error_type: str | None = None, run_id: str = "",
              parent_run_id: str = "", step_seq: int = 0,
              invocation_id: str = "", op: str = "",
              capability: str = "") -> dict[str, Any]:
    """构造一条成本记录。未知用量用 ``None``，不要填 0。"""
    return {
        "entry_id": f"cost_{uuid.uuid4().hex[:12]}",
        "run_id": run_id,
        "parent_run_id": parent_run_id,
        "step_seq": int(step_seq),
        "invocation_id": invocation_id or f"call_{uuid.uuid4().hex[:12]}",
        "role": role if role in ROLES else "tool",
        "status": status if status in STATUSES else "unknown",
        "provider": str(provider or ""),
        "provider_request_id": str(provider_request_id or ""),
        "model": str(model or ""),
        "prompt_version": str(prompt_version or ""),
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "cached_tokens": cached_tokens,
        "image_count": image_count,
        "wall_ms": wall_ms,
        "cpu_s": cpu_s,
        "frames": frames,
        "amount": amount,
        "error_type": error_type,
        "at": now_iso(),
        **({"op": str(op)} if str(op or "").strip() else {}),
        **({"capability": str(capability)} if str(capability or "").strip() else {}),
    }


def entry_from_llm(*, role: str, result: Any, model: str = "",
                   prompt_version: str = "", run_id: str = "",
                   step_seq: int = 0, wall_ms: float | None = None) -> dict[str, Any]:
    """从 `LLMResult`（或等价对象）生成记录；失败也记，且用量未知不填 0。"""
    ok = bool(getattr(result, "ok", False))
    error = str(getattr(result, "error", "") or "")
    latency = getattr(result, "latency_s", None)
    elapsed_ms = float(latency) * 1000.0 if latency is not None else wall_ms
    return new_entry(
        role=role,
        status="ok" if ok else ("timeout" if "timeout" in error.lower() else "error"),
        model=str(getattr(result, "model", "") or model or ""),
        prompt_version=prompt_version,
        input_tokens=getattr(result, "input_tokens", None),
        output_tokens=getattr(result, "output_tokens", None),
        wall_ms=elapsed_ms,
        run_id=run_id,
        step_seq=step_seq,
        error_type=error or None,
    )


def totals(entries: Iterable[dict[str, Any]]) -> dict[str, float]:
    """汇总；未知值不计入数值，但单独计数 ``unknown_entries``。"""
    out = {axis: 0.0 for axis in ("input_tokens", "output_tokens", "wall_ms", "cpu_s", "frames")}
    unknown = 0
    for entry in entries:
        if entry.get("input_tokens") is None and entry.get("output_tokens") is None:
            unknown += 1
        for axis in ("input_tokens", "output_tokens", "wall_ms", "cpu_s"):
            value = entry.get(axis)
            if value is None:
                continue
            out[axis] += float(value)
    out["unknown_entries"] = float(unknown)
    return out


def reconcile(entries: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """对账结果：条目数、token 合计、未知条目、按 role 分布。"""
    rows = list(entries)
    by_role: dict[str, int] = {}
    for entry in rows:
        role = str(entry.get("role") or "tool")
        by_role[role] = by_role.get(role, 0) + 1
    return {"entries": len(rows), **totals(rows), "by_role": by_role}


# ---------------------------------------------------------------------------
# 按能力归因（T106 / FR-096 / SC-012）
# ---------------------------------------------------------------------------

#: 能力 → 双语标签。`capability` / `op` 显式字段优先于 `role`：
#: 工具调用想把成本算到具体原语上，就写 `op`；没写的落到 `role`。
CAPABILITY_LABELS: dict[str, tuple[str, str]] = {
    "make_plan": ("制定计划", "make plan"),
    "next_action": ("选择下一步", "choose next action"),
    "revise": ("修订计划", "revise plan"),
    "vision": ("视觉取证", "vision evidence"),
    "verifier": ("复核", "verification"),
    "synthesis": ("综合回答", "synthesis"),
    "merge": ("合并/调度", "merge/scheduling"),
    "tool": ("工具/测量（未细分）", "tool/measurement (unclassified)"),
}

#: 公共成本（合并/调度）。SC-012 允许这部分不计入"按能力归因"。
COMMON_CAPABILITIES = frozenset({"merge"})

#: 归因不到任何能力的兜底桶（role / op / capability 全空）。
UNATTRIBUTED = "unattributed"

#: SC-012：单次勘查的成本至少 90% 能归因到具体能力。
ATTRIBUTION_TARGET = 0.9

#: 份额的候选基准轴；顺序即优先级（token 是主要成本，帧/墙钟是工具成本）。
_SHARE_AXES = ("tokens", "wall_ms", "cpu_s", "amount")


def capability_of(entry: dict[str, Any]) -> str:
    """这条成本记到哪个能力上：`capability` > `op` > `role` > `unattributed`。"""
    for key in ("capability", "op", "role"):
        value = str(entry.get(key) or "").strip()
        if value:
            return value
    return UNATTRIBUTED


def capability_label(capability: str) -> tuple[str, str]:
    """能力的中英标签；未知能力原样返回（不编一个假名字）。"""
    return CAPABILITY_LABELS.get(str(capability), (str(capability), str(capability)))


def _num(value: Any, default: float | None = None) -> float | None:
    """容忍非数值的取数：非法值当未知（None），不当 0。"""
    if value is None or isinstance(value, bool):
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _entry_tokens(entry: dict[str, Any]) -> float | None:
    """一条记录的 token 数；in/out 都未知时返回 None（**不写 0**）。"""
    prompt = _num(entry.get("input_tokens"))
    completion = _num(entry.get("output_tokens"))
    if prompt is None and completion is None:
        return None
    return (prompt or 0.0) + (completion or 0.0)


def _empty_row(capability: str) -> dict[str, Any]:
    label_zh, label_en = capability_label(capability)
    return {
        "capability": capability,
        "common": capability in COMMON_CAPABILITIES,
        "label_zh": label_zh,
        "label_en": label_en,
        "entries": 0,
        "statuses": {status: 0 for status in STATUSES},
        "unknown_entries": 0,
        "input_tokens": 0.0,
        "output_tokens": 0.0,
        "tokens": 0.0,
        "wall_ms": 0.0,
        "cpu_s": 0.0,
        "amount": 0.0,
        "frames": 0.0,
    }


def _add_entry(row: dict[str, Any], entry: dict[str, Any]) -> None:
    row["entries"] += 1
    status = str(entry.get("status") or "unknown")
    row["statuses"][status if status in STATUSES else "unknown"] += 1
    prompt = _num(entry.get("input_tokens"))
    completion = _num(entry.get("output_tokens"))
    tokens = _entry_tokens(entry)
    if tokens is None:
        row["unknown_entries"] += 1
    else:
        row["tokens"] += tokens
        row["input_tokens"] += prompt or 0.0
        row["output_tokens"] += completion or 0.0
    for axis, key in (("wall_ms", "wall_ms"), ("cpu_s", "cpu_s"),
                      ("amount", "amount"), ("frames", "frames")):
        value = _num(entry.get(key))
        if value is not None:
            row[axis] += value


def _row_totals(rows: Iterable[dict[str, Any]]) -> dict[str, Any]:
    totals = {axis: 0.0 for axis in ("input_tokens", "output_tokens", "tokens",
                                     "wall_ms", "cpu_s", "amount", "frames")}
    totals.update({"entries": 0, "unknown_entries": 0,
                   "statuses": {status: 0 for status in STATUSES}})
    for row in rows:
        totals["entries"] += int(row["entries"])
        totals["unknown_entries"] += int(row["unknown_entries"])
        for axis in totals:
            if axis in ("entries", "unknown_entries", "statuses"):
                continue
            totals[axis] += float(row[axis])
        for status, count in row["statuses"].items():
            totals["statuses"][status] += int(count)
    return totals


def _pick_share_basis(totals: dict[str, Any]) -> str:
    """选份额基准：优先 token，其次墙钟/cpu/金额；全为 0 时退化为"条目数"。"""
    for axis in _SHARE_AXES:
        if float(totals.get(axis) or 0.0) > 0:
            return axis
    return "entries" if int(totals.get("entries") or 0) > 0 else "none"


def _share(value: float, total: float) -> float | None:
    if total <= 0:
        return None
    return round(float(value) / float(total), 6)


def by_capability(entries: Iterable[dict[str, Any]],
                  *, budget: dict[str, Any] | None = None) -> dict[str, Any]:
    """按能力聚合成本（FR-096）：金额/用量 + 状态 + 份额 + SC-012 达标判定。

    口径：

    - **能力** = `capability` > `op` > `role`；三者都没有才进 `unattributed`。
      `merge` 是合并/调度这类公共成本（SC-012 的允许余量），单独放 `common`，
      不计入"按能力归因"。
    - **未知用量不当 0**：in/out token 都缺失的记录计入 `unknown_entries`，
      不参与 token 合计；墙钟/cpu/金额/cpu 逐轴独立，缺就跳过。
    - **份额 `share`** 按 `share_basis` 选出的轴算（token 优先；全零成本时按
      条目数）。每行还给 `shares` 的各轴占比，避免把一种口径当成唯一真相。
    - 传 `budget`（`state.budget` 的 `dims`）时额外给 `budget` 块：
      已用预算最大的一条轴作为 SC-012 的对照轴，算 `ratio` 与 `meets_target`。
      已用预算为 0 时 `ratio=meets_target=None`（不适用），**不假装达标**。
    """
    rows: dict[str, dict[str, Any]] = {}
    count = 0
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError("成本记录必须是 dict / cost entries must be mappings")
        count += 1
        row = rows.setdefault(capability_of(entry), _empty_row(capability_of(entry)))
        _add_entry(row, entry)

    totals = _row_totals(rows.values())
    basis = _pick_share_basis(totals)
    basis_total = float(totals["entries"] if basis == "entries" else totals.get(basis) or 0.0)

    public_rows: list[dict[str, Any]] = []
    for row in rows.values():
        row["share_basis"] = basis if basis != "none" else None
        row["share"] = _share(row["entries"] if basis == "entries" else row.get(basis, 0.0),
                              basis_total) if basis != "none" else None
        row["shares"] = {
            axis: _share(row.get(axis, 0.0), float(totals.get(axis) or 0.0))
            for axis in _SHARE_AXES
        }
        public_rows.append(row)

    attributed_rows = [row for row in public_rows
                       if not row["common"] and row["capability"] != UNATTRIBUTED]
    common_rows = [row for row in public_rows if row["common"]]
    unattributed_rows = [row for row in public_rows if row["capability"] == UNATTRIBUTED]

    attributed_by_axis = {
        axis: round(sum(float(row.get(axis) or 0.0) for row in attributed_rows), 6)
        for axis in ("tokens", "wall_ms", "cpu_s", "amount", "frames")
    }
    attributed_basis = (float(sum(row["entries"] for row in attributed_rows))
                        if basis == "entries" else attributed_by_axis.get(basis, 0.0))
    ordered = sorted(
        public_rows,
        key=lambda row: (
            -float(row.get("share") or 0.0) if row["share"] is not None else 0.0,
            row["capability"],
        ),
    )

    report: dict[str, Any] = {
        "entries": count,
        "capabilities": [row for row in ordered if not row["common"] and row["capability"] != UNATTRIBUTED],
        "common": {
            "label_zh": CAPABILITY_LABELS["merge"][0],
            "label_en": CAPABILITY_LABELS["merge"][1],
            "capabilities": [row for row in ordered if row["common"]],
            "totals": _row_totals(common_rows),
        },
        "unattributed": {
            "capabilities": [row for row in ordered if row["capability"] == UNATTRIBUTED],
            "totals": _row_totals(unattributed_rows),
        },
        "totals": totals,
        "share_basis": basis if basis != "none" else None,
        "attributed": attributed_by_axis,
        "attributed_share": _share(attributed_basis, basis_total) if basis != "none" else None,
        "target": ATTRIBUTION_TARGET,
    }
    # 只有按真实成本轴（token/墙钟/cpu/金额）算出的份额才谈得上 SC-012；
    # 全零成本时按条目数给的是参考占比，不能判"达标"。
    report["meets_target"] = (
        None if basis not in _SHARE_AXES or report["attributed_share"] is None
        else bool(report["attributed_share"] >= ATTRIBUTION_TARGET)
    )
    report["budget"] = _budget_block(budget, totals, attributed_by_axis)
    return report


def _budget_block(budget: dict[str, Any] | None, totals: dict[str, Any],
                  attributed_by_axis: dict[str, float]) -> dict[str, Any] | None:
    """SC-012 的"已用预算"对照块；没给预算时返回 None（不编一个）。"""
    if not isinstance(budget, dict):
        return None
    dims = budget.get("dims") or {}
    used = {
        axis: float(_num((dims.get(axis) or {}).get("used"), default=0.0) or 0.0)
        for axis in ("tokens", "wall_s", "cpu_s", "frames")
    }
    ledger = {
        "tokens": round(float(totals["tokens"]), 6),
        "wall_s": round(float(totals["wall_ms"]) / 1000.0, 6),
        "cpu_s": round(float(totals["cpu_s"]), 6),
        "frames": round(float(totals["frames"]), 6),
    }
    attributed = {
        "tokens": attributed_by_axis["tokens"],
        "wall_s": round(attributed_by_axis["wall_ms"] / 1000.0, 6),
        "cpu_s": attributed_by_axis["cpu_s"],
        "frames": attributed_by_axis["frames"],
    }
    axis = max(("tokens", "wall_s", "cpu_s", "frames"), key=lambda key: used[key]) if any(
        value > 0 for value in used.values()) else None
    used_value = used[axis] if axis else None
    attributed_value = attributed[axis] if axis else None
    ratio = (_share(attributed_value, used_value)
             if axis and used_value and used_value > 0 else None)
    block: dict[str, Any] = {
        "used": used,
        "ledger": ledger,
        "attributed": attributed,
        "axis": axis,
        "used_value": used_value,
        "attributed_value": attributed_value,
        "ratio": ratio,
        "target": ATTRIBUTION_TARGET,
        "meets_target": None if ratio is None else bool(ratio >= ATTRIBUTION_TARGET),
        "note_zh": ("本次未消耗预算，SC-012 不适用" if ratio is None
                    else f"已用 {axis} 预算中 {ratio:.1%} 可按能力归因（目标 ≥{ATTRIBUTION_TARGET:.0%}）"),
        "note_en": ("no budget was consumed; SC-012 does not apply" if ratio is None
                    else f"{ratio:.1%} of used {axis} budget is attributable by capability "
                         f"(target >={ATTRIBUTION_TARGET:.0%})"),
    }
    return block


__all__ = [
    "ATTRIBUTION_TARGET",
    "CAPABILITY_LABELS",
    "COMMON_CAPABILITIES",
    "ROLES",
    "STATUSES",
    "UNATTRIBUTED",
    "by_capability",
    "capability_label",
    "capability_of",
    "entry_from_llm",
    "new_entry",
    "now_iso",
    "reconcile",
    "totals",
]
