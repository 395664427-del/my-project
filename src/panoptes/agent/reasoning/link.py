"""Legacy 012 event-chain projection, retained for **offline replay only**.

This module is not a production mechanism writer.  New mechanism relations must
be built as T014 ``Relation`` objects and validated by ``EvidenceGraph`` with an
explicit subject, object, action predicate, time order, bound mechanism evidence
and alternative-explanation search.  A global measurement flag or two nearby
observations never promotes this legacy timeline to ``triggers``.

- `before/after` only expresses temporal order, not causation;
- `same_entity` only describes legacy appearance continuity, not identity;
- historical `triggers` values may be displayed as replay data, but this builder
  does not create them.

Partial views still do not acquire a fabricated preceding cause.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .models import localized

OFFLINE_REPLAY_ONLY = True
PRODUCTION_MECHANISM_WRITER = False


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
    """Replay model-produced nodes as a temporal chain, never a mechanism graph.

    Args:
        raw_nodes: `[{t_s,label_zh,label_en,kind,evidence_ids}]` from a legacy record.
        measurement_available: ignored compatibility argument.  A global flag is not
            subject/object/window-bound mechanism evidence.
        fallback_nodes: observed nodes used when the replay has no interpreted nodes.
        corroboration_groups: ignored compatibility argument; independent observations
            alone are likewise insufficient for a mechanism relation.
    """
    del measurement_available, corroboration_groups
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
    for left, right in zip(nodes, nodes[1:], strict=False):
        # Offline replay keeps temporal adjacency only.  Mechanism promotion lives
        # exclusively in EvidenceGraph.add_relation and needs typed bindings.
        edges.append(ChainEdge(left.node_id, right.node_id, "before"))
    mechanism = False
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
