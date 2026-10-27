"""事件链与观察/推断分栏（012 T063/T064/T084）。

一条链只有在**顺序、实体连续性与机制证据**都成立时才成立：

- `before/after` 只表达时间先后，不表达因果；
- `same_entity` 只依据外观连续性，**不做身份确认**；
- `triggers`（机制边）必须有测量，或两条独立观察支持；否则只给时间线。

部分视野下不补写前因：链的第一个节点若已经是接触，回答必须声明“接触前未查看”。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .models import localized


@dataclass
class ChainNode:
    node_id: str
    t_s: float | None
    label_zh: str
    label_en: str
    kind: str = "observed"  # observed | inferred
    evidence_ids: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "node_id": self.node_id,
            "t_s": self.t_s,
            "label": localized(self.label_zh, self.label_en),
            "kind": self.kind,
            "evidence_ids": list(self.evidence_ids),
        }


@dataclass
class ChainEdge:
    source: str
    target: str
    relation: str  # before | after | same_entity | triggers
    evidence_ids: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "source": self.source, "target": self.target,
            "relation": self.relation,
            "evidence_ids": list(self.evidence_ids),
        }


@dataclass
class EventChain:
    nodes: list[ChainNode] = field(default_factory=list)
    edges: list[ChainEdge] = field(default_factory=list)
    mechanism_observed: bool = False
    partial_view: bool = False

    @property
    def boundaries(self) -> int:
        """事件边界数：链上有实际时刻的节点数（供 assess 使用）。"""
        return len([node for node in self.nodes if node.t_s is not None])

    def as_dict(self) -> dict:
        return {
            "nodes": [node.as_dict() for node in self.nodes],
            "edges": [edge.as_dict() for edge in self.edges],
            "mechanism_observed": self.mechanism_observed,
            "partial_view": self.partial_view,
        }


def _evidence_of(raw: dict) -> list[str]:
    ids = raw.get("evidence_ids")
    return [str(item) for item in ids] if isinstance(ids, list) else []


def build_chain(raw_nodes: list[dict] | None, *,
                measurement_available: bool = False,
                fallback_nodes: list[dict] | None = None,
                min_gap_s: float = 0.4,
                corroboration_groups: dict[str, str] | None = None) -> EventChain:
    """把模型给出的节点规整成链；证据不足时只保留时间线。

    Args:
        raw_nodes: `[{t_s,label_zh,label_en,kind,evidence_ids}]`（来自解读模型）。
        measurement_available: 是否存在确定性测量。
        fallback_nodes: 没有解读结果时的观察节点（仍标 observed）。
    """
    source = [node for node in (raw_nodes or []) if isinstance(node, dict)]
    if not source:
        source = [node for node in (fallback_nodes or []) if isinstance(node, dict)]
    nodes: list[ChainNode] = []
    previous_t: float | None = None
    for index, raw in enumerate(source):
        try:
            t = float(raw.get("t_s")) if raw.get("t_s") is not None else None
        except (TypeError, ValueError):
            t = None
        label_zh = str(raw.get("label_zh") or raw.get("label_en") or "").strip()
        label_en = str(raw.get("label_en") or label_zh).strip()
        if not label_zh:
            continue
        # 完全同时、同类标签的重复节点合并，避免同一帧出现两次。
        if nodes and t is not None and nodes[-1].t_s is not None \
                and abs(t - nodes[-1].t_s) < min_gap_s \
                and label_zh == nodes[-1].label_zh:
            continue
        kind = "observed" if str(raw.get("kind")) == "observed" else "inferred"
        nodes.append(ChainNode(
            node_id=f"node_{index + 1:02d}", t_s=t, label_zh=label_zh[:200],
            label_en=label_en[:200], kind=kind,
            evidence_ids=_evidence_of(raw)))
        previous_t = t if t is not None else previous_t
    del previous_t
    nodes.sort(key=lambda node: (node.t_s is None, node.t_s if node.t_s is not None else 0.0))
    edges: list[ChainEdge] = []
    groups = corroboration_groups or {}
    mechanism_edges = 0
    for left, right in zip(nodes, nodes[1:], strict=False):
        edges.append(ChainEdge(left.node_id, right.node_id, "before"))
        evidence_ids = list(dict.fromkeys(left.evidence_ids + right.evidence_ids))
        support = len({groups.get(item, item) for item in evidence_ids})
        # 机制边：有测量，或两个独立调用/测量组；同次多帧不算独立证据。
        if measurement_available or support >= 2:
            mechanism_edges += 1
            edges.append(ChainEdge(left.node_id, right.node_id, "triggers", evidence_ids))
    mechanism = measurement_available or mechanism_edges > 0
    ordered = [node for node in nodes if node.t_s is not None]
    partial = bool(ordered) and len(ordered) >= 1 and all(
        node.kind == "observed" for node in ordered) and len(ordered) < 2
    return EventChain(nodes=nodes, edges=edges, mechanism_observed=mechanism,
                      partial_view=partial)


def merge_events(timeline: list[dict], *, min_gap_s: float = 1.0) -> list[dict]:
    """保留相邻事件间隔，不把多起事件合并成一起（US5 T084）。"""
    cleaned: list[dict] = []
    for item in sorted(timeline, key=lambda row: float(row.get("t_start") or 0.0)):
        start = float(item.get("t_start") or 0.0)
        end = float(item.get("t_end") or start)
        if cleaned and start - float(cleaned[-1].get("t_end") or 0.0) < min_gap_s:
            # 时间重叠的候选属于同一事件；只合并时间窗，不合并证据 id。
            previous = cleaned[-1]
            previous["t_end"] = max(float(previous.get("t_end") or 0.0), end)
            merged = list(previous.get("event_ids") or [])
            for event_id in item.get("event_ids") or []:
                if event_id not in merged:
                    merged.append(event_id)
            previous["event_ids"] = merged
            continue
        cleaned.append(dict(item))
    return cleaned


def observed_inferred_split(chain: EventChain) -> tuple[list[dict], list[dict]]:
    observed = [node.as_dict() for node in chain.nodes if node.kind == "observed"]
    inferred = [node.as_dict() for node in chain.nodes if node.kind != "observed"]
    return observed, inferred
