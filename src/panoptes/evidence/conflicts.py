"""043 T080 deterministic measurement/model conflicts; no text voting."""
from __future__ import annotations

from typing import Any, Literal, Mapping

from pydantic import ConfigDict, Field, StrictBool, StrictInt

from ..agent.loop import verdict_map
from .graph import Conflict, LocalizedText, Reason
from ..eval.investigation.schema import ContractModel


class ConflictResolution(ContractModel):
    model_config = ConfigDict(extra="forbid")

    revision: StrictInt = Field(ge=1)
    policy: Literal["measurement_first", "preserve_conflict", "manual_review"]
    winning_side: Literal["measurement", "model", "none"]
    basis_evidence_ids: list[str] = Field(min_length=1)
    reviewer_id: str = Field(min_length=1)
    reason: Reason
    body_eligible: StrictBool
    claim_state: Literal["confirmed", "suspected", "unreviewed"]


class ConflictAssessment(ContractModel):
    model_config = ConfigDict(extra="forbid")

    conflict: Conflict
    measurement_valid: StrictBool
    resolution: ConflictResolution | None = None


def _text(zh: str, en: str) -> LocalizedText:
    return LocalizedText(zh=zh, en=en)


def compare_measurement_and_model(
    *,
    measurement: Mapping[str, Any],
    model_claim: Mapping[str, Any],
) -> ConflictAssessment | None:
    """Compare structured facts, preserving both sources and measurement validity."""
    measurement_contact = measurement.get("contact")
    model_contact = model_claim.get("contact")
    if measurement_contact is None or model_contact is None or measurement_contact == model_contact:
        return None
    left = [str(item) for item in measurement.get("evidence_ids") or measurement.get("measurement_ids") or []]
    right = [str(item) for item in model_claim.get("evidence_ids") or model_claim.get("observation_ids") or []]
    if not left or not right:
        raise ValueError("conflict requires measurement and model evidence ids")
    valid = measurement.get("validity") == "valid"
    policy = "measurement_first" if valid else "manual_review"
    conflict = Conflict(
        code="measurement_quote_conflict",
        left_evidence_ids=left,
        right_evidence_ids=right,
        resolution_policy=policy,
        reason=_text(
            "测量与模型口供对接触状态的判断冲突；双方证据均保留，不能用文字投票覆盖测量。",
            "Measurement and model narrative disagree on contact. Preserve both sources; text voting cannot override measurement.",
        ),
    )
    return ConflictAssessment(conflict=conflict, measurement_valid=valid)


def resolve_conflict(
    assessment: ConflictAssessment,
    *,
    policy: Literal["measurement_first", "preserve_conflict", "manual_review"],
    reviewer_id: str,
    revision: int,
) -> ConflictAssessment:
    """Resolve only with a real review; model text never wins over valid measurement."""
    if revision < 1 or not reviewer_id.strip():
        raise ValueError("conflict resolution requires revision and reviewer")
    valid = assessment.measurement_valid
    if policy == "measurement_first":
        if not valid:
            raise ValueError("invalid measurement cannot take priority")
        winning = "measurement"
        body = True
        state = verdict_map.to_claim_state("supported")
    elif policy == "preserve_conflict":
        winning = "none"
        body = False
        state = verdict_map.to_claim_state("undecidable")
    elif policy == "manual_review":
        winning = "none"
        body = False
        state = verdict_map.to_claim_state("undecidable")
    else:
        raise ValueError("unknown conflict policy")
    if state == "confirmed":
        # A conflict does not become confirmed merely because one side is a sensor.
        state = "suspected"
    evidence_ids = list(dict.fromkeys([
        *assessment.conflict.left_evidence_ids,
        *assessment.conflict.right_evidence_ids,
    ]))
    reason = Reason(
        code="conflict_reviewed",
        text=_text(
            "已按证据政策记录冲突复核；有效测量优先于模型口供，其他情况保留未复核。",
            "Conflict review recorded. Valid measurement takes precedence over model narrative; other cases remain unreviewed.",
        ),
        evidence_ids=evidence_ids,
    )
    resolution = ConflictResolution(
        revision=revision,
        policy=policy,
        winning_side=winning,
        basis_evidence_ids=evidence_ids,
        reviewer_id=reviewer_id,
        reason=reason,
        body_eligible=body,
        claim_state=state,
    )
    return assessment.model_copy(update={"resolution": resolution})


class ConflictLedger:
    """Append-only conflict history; never overwrites a previous assessment."""

    def __init__(self) -> None:
        self._items: list[ConflictAssessment] = []

    @property
    def items(self) -> tuple[ConflictAssessment, ...]:
        return tuple(self._items)

    def append(self, assessment: ConflictAssessment) -> ConflictAssessment:
        if any(item.conflict == assessment.conflict for item in self._items):
            raise ValueError("duplicate conflict")
        self._items.append(assessment)
        return assessment

    def resolve(self, index: int, **kwargs: Any) -> ConflictAssessment:
        resolved = resolve_conflict(self._items[index], **kwargs)
        self._items.append(resolved)
        return resolved

    @property
    def body_eligible(self) -> bool:
        if not self._items:
            return False
        latest: dict[str, ConflictAssessment] = {}
        for item in self._items:
            latest[item.conflict.model_dump_json()] = item
        return all(
            item.resolution is not None and item.resolution.body_eligible
            for item in latest.values()
        )


__all__ = [
    "ConflictAssessment",
    "ConflictLedger",
    "ConflictResolution",
    "compare_measurement_and_model",
    "resolve_conflict",
]
