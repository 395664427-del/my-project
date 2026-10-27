"""Rank explanations without turning them into observed facts."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Hypothesis:
    hypothesis_id: str
    statement: dict
    support_ids: list[str] = field(default_factory=list)
    counter_ids: list[str] = field(default_factory=list)
    status: str = "possible"


def rank_hypotheses(candidates: list[Hypothesis], *, sufficient_evidence: bool) -> list[dict]:
    ranked = sorted(candidates, key=lambda item: (len(item.counter_ids), -len(item.support_ids),
                                                  item.hypothesis_id))
    output = []
    for item in ranked:
        status = "unknown"
        if sufficient_evidence and item.support_ids:
            status = "refuted" if item.counter_ids and not item.support_ids else "plausible"
        output.append({"hypothesis_id": item.hypothesis_id, "statement": item.statement,
                       "mode": "inferred", "status": status,
                       "support_ids": item.support_ids, "counter_ids": item.counter_ids,
                       "review_status": "pending"})
    return output
