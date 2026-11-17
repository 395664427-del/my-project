"""043 T079 claim-type evidence policies with honest not_applicable reasons."""
from __future__ import annotations

from typing import Any

from .graph import ClaimPolicy, ClaimType, LocalizedText, Reason

_REASONS = {
    "descriptive_only": Reason(
        code="descriptive_observation_sufficient",
        text=LocalizedText(
            zh="该描述性结论只要求可访问的视觉/文本观察，不需要定量测量。",
            en="This descriptive claim requires accessible visual/text observations, not a quantitative measurement.",
        ),
    ),
    "direct_visible_relation": Reason(
        code="direct_visible_relation_sufficient",
        text=LocalizedText(
            zh="直接可见的持有/交接关系由双方实体与可见帧证据判定，无需额外几何测量。",
            en="A directly visible holding/handover relation is determined by both entities and visible frames; no additional geometric measurement is required.",
        ),
    ),
    "cross_source_candidate": Reason(
        code="cross_source_candidate_not_identity",
        text=LocalizedText(
            zh="跨源关联仅为匿名候选，测量不是身份确认的必要条件，但不得据此认定同一对象。",
            en="Cross-source association is only an anonymous candidate. Measurement is not required for this limited claim, but identity must not be inferred.",
        ),
    ),
}


def _policy(
    claim_type: ClaimType,
    requirement: str,
    *,
    triplet: bool = False,
    negative_ref: str | None = None,
    reason_key: str | None = None,
) -> ClaimPolicy:
    return ClaimPolicy(
        claim_type=claim_type,
        policy_ref=f"043.claim-policy.{claim_type}@1",
        measurement_requirement=requirement,
        measurement_not_applicable_reason=_REASONS[reason_key] if reason_key else None,
        negative_assessment_ref=negative_ref,
        triplet_required=triplet,
    )


_DEFAULTS: dict[str, ClaimPolicy] = {
    "scene_attribute": _policy("scene_attribute", "not_applicable", reason_key="descriptive_only"),
    "temporal_localization": _policy("temporal_localization", "required"),
    "unique_entity_count": _policy("unique_entity_count", "required"),
    "action_count_attribution": _policy("action_count_attribution", "required"),
    "holding_handover": _policy("holding_handover", "not_applicable", reason_key="direct_visible_relation"),
    "mechanism": _policy("mechanism", "required", triplet=True),
    "cross_source_association": _policy("cross_source_association", "not_applicable", reason_key="cross_source_candidate"),
    "negative": _policy("negative", "required", negative_ref="question-scoped-coverage-and-controls@1"),
    "high_risk_event": _policy("high_risk_event", "required", triplet=True),
    "other": _policy("other", "optional"),
}


def policy_for(claim_type: ClaimType, **overrides: Any) -> ClaimPolicy:
    """Return the immutable default policy with explicit validated overrides."""
    if claim_type not in _DEFAULTS:
        raise ValueError(f"unknown claim type: {claim_type}")
    base = _DEFAULTS[claim_type].model_dump(mode="python")
    base.update(overrides)
    return ClaimPolicy.model_validate(base)


def all_policies() -> dict[str, ClaimPolicy]:
    return dict(_DEFAULTS)


EVIDENCE_LEVEL_BY_PARTITION: dict[str, str] = {
    "inspected": "visual_inspected",
    "measured": "measured",
    "sampled": "sampled",
    "indexed": "indexed_only",
    "failed": "failed",
    "unknown": "unknown",
}
REUSABLE_PARTITIONS: frozenset[str] = frozenset({"inspected", "measured", "sampled"})


def check_coverage_reuse_eligibility(
    *,
    partition: str,
    semantic_status: str,
    measurement_validity: str,
    modality: str,
    method: str = "semantic",
    claim_type: ClaimType = "scene_attribute",
    evidence_policy_ref: str | None = None,
) -> tuple[bool, str, dict[str, str]]:
    """T174: verify partition, semantic success, and ClaimPolicy compatibility for reuse."""
    policy = policy_for(claim_type)
    expected_policy_ref = evidence_policy_ref or policy.policy_ref
    part = str(partition or "unknown")
    sem = str(semantic_status or "unknown")
    meas = str(measurement_validity or "unknown")
    evidence_level = EVIDENCE_LEVEL_BY_PARTITION.get(part, "unknown")

    if evidence_policy_ref and evidence_policy_ref != policy.policy_ref:
        return False, "evidence_policy_mismatch", {}
    if modality == "visual":
        if part == "indexed":
            return False, "indexed_insufficient_for_semantic_reuse", {}
        if part not in REUSABLE_PARTITIONS:
            return False, "partition_not_reusable", {}
        if sem != "succeeded":
            return False, "semantic_status_not_succeeded", {}
        if method == "semantic" and part not in {"inspected", "measured"}:
            return False, "evidence_level_insufficient", {}
        if policy.measurement_requirement == "required":
            if part != "measured" or meas != "valid":
                return False, "measurement_required_for_claim_policy", {}
    else:
        if part not in REUSABLE_PARTITIONS and part != "indexed":
            return False, "partition_not_reusable", {}
        if sem not in {"succeeded", "not_applicable"}:
            return False, "semantic_status_not_succeeded", {}
        if part == "measured" and meas != "valid":
            return False, "measurement_invalid", {}
    return True, "", {
        "partition": part,
        "evidence_level": evidence_level,
        "semantic_status": sem,
        "measurement_validity": meas,
        "evidence_policy_ref": expected_policy_ref,
    }


__all__ = [
    "EVIDENCE_LEVEL_BY_PARTITION",
    "REUSABLE_PARTITIONS",
    "all_policies",
    "check_coverage_reuse_eligibility",
    "policy_for",
]
