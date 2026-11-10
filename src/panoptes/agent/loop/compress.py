"""账本压缩与压缩声明（033 T060 / FR-058）。

**为什么压缩必须带声明**：账本继承的容量上限不能变成"悄悄少几条"。本模块每次压缩
都输出**逐层**的 `original / kept / dropped / reason_zh / reason_en`，再加一句人读的
压缩声明（双语）。压缩只影响**本轮注入**，不删除旧账本；被压掉的条目仍在旧账里
可按 id 回查——所以"丢"是可审计的取舍，不是数据消失。

**三层优先级**（FR-058：结论优先、时间线按实体、台账最后压）：

| 顺序 | 层 | 保留策略 | 为什么 |
|---|---|---|---|
| 1 | `findings` 结论 | 按 `priority` → `confidence` → 时间近 → id 稳定排序 | 结论是回答的主体，先保 |
| 2 | `timeline` 时间线 | **按实体**公平轮转（每个实体先保 1 条，再轮第二圈） | 不让一个大实体挤掉别的实体 |
| 3 | `ledger` 台账 | 可计数（valid measurement）优先，其次时间近 | 台账是最后压的细节，但计数线索优先留 |

预算单位是**条目数**（`unit="items"`），不是字节/token——确定性、可测试、可声明。
容量可通过 `budget`（总条目）与 `layer_caps`（单层上限）配置；`budget=0` 是合法输入，
表示本轮全部不注入（同样会声明，而不是"空结果"）。

**边界**：本模块只做"选择保留哪些条目 + 声明"，不做语义摘要、不改写条目内容；
观测按近因、覆盖摘要留给调用方（本模块不处理 `observations`/`coverage`）。
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

#: 压缩优先级（结论 → 时间线 → 台账）。
LAYERS = ("findings", "timeline", "ledger")

#: 层 → 双语标签。
LAYER_LABELS: dict[str, tuple[str, str]] = {
    "findings": ("结论", "findings"),
    "timeline": ("时间线（按实体）", "timeline (per entity)"),
    "ledger": ("实例台账", "instance ledger"),
}

#: 输入键别名：时间线既可用 `timeline`，也接受账本里的 `entities`。
INPUT_ALIASES: dict[str, str] = {
    "findings": "findings",
    "timeline": "timeline",
    "entities": "timeline",
    "ledger": "ledger",
}

#: 默认总预算（条目数）。
DEFAULT_ITEM_BUDGET = 60

#: 预算单位（写进输出，避免被误读成字/token）。
UNIT = "items"


def _as_budget(value: Any, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{label} 必须是整数条目数 / {label} must be an integer item count")
    if value < 0:
        raise ValueError(f"{label} 不能为负，收到 {value}")
    return value


def _layer_value(products: Mapping[str, Any], layer: str) -> Any:
    value = products.get(layer)
    if value is None and layer == "timeline":
        value = products.get("entities")
    return value


def _as_items(value: Any, layer: str) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, Mapping):
        raise ValueError(f"{layer} 必须是列表（时间线可用 entity_id → 事件列表的映射）")
    if isinstance(value, (str, bytes)) or not isinstance(value, Sequence):
        raise ValueError(f"{layer} 必须是列表 / {layer} must be a list")
    return list(value)


def _item_id(item: Any, layer: str, index: int) -> str:
    if isinstance(item, Mapping):
        for key in ("finding_id", "instance_id", "event_id", "entity_id", "id"):
            value = str(item.get(key) or "").strip()
            if value:
                return value
    return f"{layer}:{index}"


def _text(item: Any, key: str) -> str:
    if isinstance(item, Mapping):
        return str(item.get(key) or "").strip()
    return ""


def _number(item: Any, key: str) -> float | None:
    if not isinstance(item, Mapping):
        return None
    value = item.get(key)
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _desc(value: float | None) -> float:
    """降序键：None 排最后。"""
    return -1.0e18 if value is None else -value


def _asc(value: float | None) -> float:
    """升序键：None 排最后。"""
    return 1.0e18 if value is None else value


def _finding_key(item: Any, index: int) -> tuple[Any, ...]:
    return (
        _desc(_number(item, "priority")),
        _desc(_number(item, "confidence")),
        _desc(_number(item, "t_end")),
        _desc(_number(item, "t_start")),
        _item_id(item, "findings", index),
        index,
    )


def _valid_measurement(item: Any) -> bool:
    if not isinstance(item, Mapping):
        return False
    if item.get("is_countable") is True:
        return True
    measurement = item.get("measurement")
    return isinstance(measurement, Mapping) and str(measurement.get("validity") or "") == "valid"


def _ledger_key(item: Any, index: int) -> tuple[Any, ...]:
    return (
        0 if _valid_measurement(item) else 1,
        _desc(_number(item, "t_end")),
        _desc(_number(item, "t_start")),
        _item_id(item, "ledger", index),
        index,
    )


def _timeline_groups(value: Any) -> list[tuple[str, list[Any]]]:
    """把时间线整理成 `[(entity_id, [events...])]`，实体与事件都按确定性排序。

    支持两种输入：事件列表（每条带 `entity_id`/`track_id`）或
    `{entity_id: [events...]}` 映射。实体按 id 升序；实体内按开始时间升序
    （保留"第几次"的先后），时间相同再按原顺序。
    """
    if value is None:
        return []
    if isinstance(value, Mapping):
        groups = {str(key): list(items or ()) for key, items in value.items()}
    else:
        events = _as_items(value, "timeline")
        groups = {}
        for index, item in enumerate(events):
            entity_id = (_text(item, "entity_id") or _text(item, "track_id")
                         or _text(item, "id") or f"entity:{index}")
            groups.setdefault(entity_id, []).append(item)
    out: list[tuple[str, list[Any]]] = []
    for entity_id in sorted(groups):
        events = groups[entity_id]
        pairs = list(enumerate(events))
        pairs.sort(key=lambda pair: (_asc(_number(pair[1], "t_start")),
                                     _asc(_number(pair[1], "t_end")),
                                     pair[0]))
        out.append((entity_id, [item for _, item in pairs]))
    return out


def _flatten_timeline(groups: list[tuple[str, list[Any]]]) -> tuple[list[Any], dict[str, int]]:
    items: list[Any] = []
    offsets: dict[str, int] = {}
    for entity_id, events in groups:
        offsets[entity_id] = len(items)
        items.extend(events)
    return items, offsets


def _select_findings(items: list[Any], cap: int) -> list[int]:
    ranked = sorted(range(len(items)), key=lambda index: _finding_key(items[index], index))
    return ranked[:max(0, cap)]


def _select_timeline(groups: list[tuple[str, list[Any]]], offsets: Mapping[str, int],
                     cap: int) -> list[int]:
    """按实体公平轮转：每个实体先拿第 1 条，再轮第 2 条……直到预算用完。"""
    picked: list[int] = []
    if cap <= 0:
        return picked
    round_index = 0
    while len(picked) < cap:
        progressed = False
        for entity_id, events in groups:
            if round_index >= len(events):
                continue
            picked.append(offsets[entity_id] + round_index)
            progressed = True
            if len(picked) >= cap:
                break
        if not progressed:
            break
        round_index += 1
    return picked


def _select_ledger(items: list[Any], cap: int) -> list[int]:
    ranked = sorted(range(len(items)), key=lambda index: _ledger_key(items[index], index))
    return ranked[:max(0, cap)]


def _reason_for_layer(layer: str, *, original: int, kept: int, dropped: int,
                      entities: int | None = None) -> tuple[str, str]:
    zh_label, en_label = LAYER_LABELS[layer]
    if dropped == 0:
        return (f"{zh_label}未触发压缩（{kept}/{original} 条全部保留）。",
                f"{en_label}: no compression ({kept}/{original} kept).")
    if layer == "findings":
        return (f"结论优先：按 priority/confidence/时间保留 {kept}/{original} 条，"
                f"压掉 {dropped} 条（旧账本仍可按 id 回查）。",
                f"findings first: kept {kept}/{original} by priority/confidence/time, "
                f"dropped {dropped} (still retrievable by id in the old ledger).")
    if layer == "timeline":
        return (f"时间线按实体公平保留：{entities or 0} 个实体共 {kept}/{original} 条，"
                f"压掉 {dropped} 条（每个实体先保一条，再轮转）。",
                f"timeline kept fairly per entity: {entities or 0} entities, {kept}/{original} "
                f"events, dropped {dropped} (one per entity first, then rounds).")
    return (f"台账最后压：保留可计数且较近的 {kept}/{original} 条，压掉 {dropped} 条"
            "（缺少有效判据的条目优先压掉）。",
            f"ledger compressed last: kept {kept}/{original} countable/recent entries, "
            f"dropped {dropped} (entries without a valid measurement first).")


def _id_preview(ids: Sequence[str], limit: int = 8) -> str:
    shown = list(ids[:limit])
    text = ", ".join(shown)
    if len(ids) > limit:
        text += f" …（共 {len(ids)} 条）"
    return text


def compress(products: Mapping[str, Any], *,
             budget: int = DEFAULT_ITEM_BUDGET,
             layer_caps: Mapping[str, int] | None = None,
             order: Sequence[str] = LAYERS) -> dict[str, Any]:
    """按优先级压缩账本条目并输出压缩声明（FR-058）。

    `products` 可传 `InvestigationState`（它本身就是 Mapping）或普通 dict，键：
    `findings`、`timeline`（或 `entities`）、`ledger`。返回：

    - `layers[layer]`：`{original, kept, dropped, reason_zh, reason_en, ...}`，
      `kept`/`dropped` 都是 **id 列表**（被压条目不会静默消失，可逐条对账）；
    - `compressed_products[layer]`：保留下来的条目本体（可直接写回下一轮）；
    - `declarations_zh/en`：人读压缩声明（双语，逐层说明保留/压掉与回查方式）；
    - `budget`：总预算/已用/剩余（单位 `items`）。
    """
    total_budget = _as_budget(budget, "budget")
    if not isinstance(products, Mapping):
        raise ValueError("products 必须是 Mapping（或 InvestigationState）")
    caps: dict[str, int] = {}
    if layer_caps is not None:
        if not isinstance(layer_caps, Mapping):
            raise ValueError("layer_caps 必须是 {layer: int} 映射")
        for layer, cap in layer_caps.items():
            if layer not in LAYERS:
                raise ValueError(f"layer_caps 含未知层：{layer}")
            caps[layer] = _as_budget(cap, f"layer_caps[{layer}]")
    ordered = list(order)
    if len(ordered) != len(LAYERS) or sorted(ordered) != sorted(LAYERS):
        raise ValueError(f"order 必须是 {list(LAYERS)} 的一个排列")

    findings = _as_items(_layer_value(products, "findings"), "findings")
    timeline_groups = _timeline_groups(_layer_value(products, "timeline"))
    timeline_items, timeline_offsets = _flatten_timeline(timeline_groups)
    ledger = _as_items(_layer_value(products, "ledger"), "ledger")
    items_by_layer: dict[str, list[Any]] = {
        "findings": findings,
        "timeline": timeline_items,
        "ledger": ledger,
    }
    entity_count = len(timeline_groups)

    # 先按 order 分配预算；后面的层只能拿剩余额度。
    remaining = total_budget
    allocation: dict[str, int] = {}
    selection_by_layer: dict[str, list[int]] = {}
    for layer in ordered:
        cap = remaining if layer not in caps else min(remaining, caps[layer])
        allocation[layer] = cap
        if layer == "findings":
            selection_by_layer[layer] = _select_findings(findings, cap)
        elif layer == "timeline":
            selection_by_layer[layer] = _select_timeline(timeline_groups, timeline_offsets, cap)
        else:
            selection_by_layer[layer] = _select_ledger(ledger, cap)
        remaining = max(0, remaining - len(selection_by_layer[layer]))

    layers: dict[str, dict[str, Any]] = {}
    compressed_products: dict[str, list[Any]] = {}
    declarations_zh: list[str] = []
    declarations_en: list[str] = []
    original_total = kept_total = dropped_total = 0
    for layer in ordered:
        items = items_by_layer[layer]
        selection = selection_by_layer[layer]
        kept_set = set(selection)
        # 保留清单按**优先级顺序**（选择顺序）输出；压掉清单按原顺序输出，便于逐条对账。
        kept_items = [items[index] for index in selection]
        kept_ids = [_item_id(items[index], layer, index) for index in selection]
        dropped_ids = [_item_id(item, layer, index) for index, item in enumerate(items)
                       if index not in kept_set]
        original, kept, dropped = len(items), len(kept_items), len(dropped_ids)
        original_total += original
        kept_total += kept
        dropped_total += dropped
        reason_zh, reason_en = _reason_for_layer(
            layer, original=original, kept=kept, dropped=dropped,
            entities=entity_count if layer == "timeline" else None)
        layers[layer] = {
            "original": original,
            "kept": kept_ids,
            "dropped": dropped_ids,
            "kept_count": kept,
            "dropped_count": dropped,
            "reason_zh": reason_zh,
            "reason_en": reason_en,
            "budget_allocated": allocation[layer],
            "unit": UNIT,
        }
        compressed_products[layer] = kept_items
        zh_label, en_label = LAYER_LABELS[layer]
        if dropped:
            declarations_zh.append(
                f"压缩声明：{zh_label}保留 {kept}/{original} 条，未保留 {dropped} 条"
                f"（{_id_preview(dropped_ids)}）；完整清单见 layers.{layer}.dropped，"
                "旧账本仍可按 id 回查，不是删除。")
            declarations_en.append(
                f"compression: {en_label} kept {kept}/{original}, dropped {dropped} "
                f"({_id_preview(dropped_ids)}); the full list is layers.{layer}.dropped, and "
                "dropped entries remain retrievable by id in the old ledger.")
        else:
            declarations_zh.append(f"{zh_label}未压缩：{kept}/{original} 条全部保留。")
            declarations_en.append(f"{en_label}: no compression, {kept}/{original} kept.")

    compressed = dropped_total > 0
    if compressed:
        summary_zh = (f"压缩已声明：按 结论→时间线→台账 的优先级与总预算 {total_budget} 条，"
                      f"保留 {kept_total}/{original_total} 条，压掉 {dropped_total} 条；"
                      "被压条目未删除，可按 id 回查。")
        summary_en = (f"compression declared: with priority findings→timeline→ledger and a "
                      f"{total_budget}-item budget, kept {kept_total}/{original_total} and dropped "
                      f"{dropped_total}; dropped items are still retrievable by id.")
    else:
        summary_zh = f"未触发压缩：{original_total} 条 ≤ 总预算 {total_budget} 条，全部保留。"
        summary_en = (f"no compression: {original_total} items <= the {total_budget}-item budget; "
                      "all kept.")
    return {
        "order": ordered,
        "unit": UNIT,
        "budget": {
            "total": total_budget,
            "used": kept_total,
            "remaining": max(0, total_budget - kept_total),
            "layer_caps": dict(caps),
        },
        "compressed": compressed,
        "original_total": original_total,
        "kept_total": kept_total,
        "dropped_total": dropped_total,
        "layers": layers,
        "compressed_products": compressed_products,
        "declarations_zh": declarations_zh,
        "declarations_en": declarations_en,
        "summary_zh": summary_zh,
        "summary_en": summary_en,
        "notes_zh": ["压缩只影响本轮注入，不删除旧账本；被压掉的条目仍可按 id 回查。",
                     "预算单位是条目数（items），不是字节或 token。"],
        "notes_en": ["compression affects this round's injection only; the old ledger is not "
                     "deleted and dropped entries remain retrievable by id.",
                     "the budget unit is item count (items), not bytes or tokens."],
    }


__all__ = [
    "DEFAULT_ITEM_BUDGET",
    "INPUT_ALIASES",
    "LAYER_LABELS",
    "LAYERS",
    "UNIT",
    "compress",
]
