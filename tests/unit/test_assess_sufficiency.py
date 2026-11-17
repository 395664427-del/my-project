"""充分性判据与终止辅助函数。"""

from __future__ import annotations

from panoptes.agent.reasoning import assess
from panoptes.agent.reasoning.coverage import build_coverage
from panoptes.agent.reasoning.models import EvidenceSlot, localized
from panoptes.agent.reasoning.question import build_question_plan


def _slot(kind: str, status: str = "filled", evidence: bool = True) -> EvidenceSlot:
    return EvidenceSlot(
        slot_id=f"slot_{kind.replace(chr(95), '')}1", type=kind,  # type: ignore[arg-type]
        target=localized(kind, kind), status=status,  # type: ignore[arg-type]
        evidence_ids=["obs_a"] if evidence and status == "filled" else [],
        note=localized("缺口", "gap") if status != "filled" else None)


def _coverage(fps: float = 1.0, sufficient: bool = False):
    return build_coverage(
        level="A2", video_ids=["v1"], duration_s=30.0,
        fine_ranges=[{"start_s": 0.0, "end_s": 30.0}],
        sampling={"method": "m", "fps": fps, "max_frames": 45},
        index_version="v1", sufficient=sufficient)


def test_open_slots_block_sufficiency() -> None:
    plan = build_question_plan("第一次出现是几秒？")
    slots = [_slot("event"), _slot("time", status="open")]
    result = assess.assess(plan, slots, _coverage())
    assert result.sufficient is False
    assert result.reason == "slots_open"


def test_insufficient_slot_blocks_with_reason() -> None:
    plan = build_question_plan("第一次出现是几秒？")
    slots = [_slot("event"), _slot("time", status="insufficient")]
    result = assess.assess(plan, slots, _coverage())
    assert result.reason == "slot_insufficient"
    assert result.note["zh"] == "缺口"


def test_t2_requires_boundary_or_two_points() -> None:
    plan = build_question_plan("第一次出现是几秒？")
    slots = [_slot("event"), _slot("time")]
    result = assess.assess(plan, slots, _coverage(), event_boundaries=0,
                           time_points=[3.0])
    assert result.reason == "no_event_boundary"
    ok = assess.assess(plan, slots, _coverage(), event_boundaries=1,
                       time_points=[3.0])
    assert ok.sufficient is True


def test_seconds_precision_requires_enough_sampling() -> None:
    plan = build_question_plan("第一次出现是几秒？")
    slots = [_slot("event"), _slot("time")]
    result = assess.assess(plan, slots, _coverage(fps=0.5), event_boundaries=1,
                           seconds_precision=True)
    assert result.reason == "sampling_too_coarse"


def test_t4_occlusion_refuses_exact_count() -> None:
    plan = build_question_plan("有几辆车？")
    slots = [_slot("entity"), _slot("attribute")]
    result = assess.assess(plan, slots, _coverage(), occlusions=1)
    assert result.reason == "count_ambiguous"


def test_t6_needs_full_coverage_to_refute() -> None:
    plan = build_question_plan("警察开了几枪？")
    slots = [_slot("counter_evidence"), _slot("time")]
    result = assess.assess(plan, slots, _coverage(), fully_watched=False)
    assert result.reason == "coverage_insufficient"
    ok = assess.assess(plan, slots, _coverage(), fully_watched=True)
    assert ok.sufficient is True


def test_chain_requires_three_nodes_and_bound_mechanism_evidence() -> None:
    plan = build_question_plan("为什么会追尾？")
    slots = [_slot("event"), _slot("event"), _slot("relation")]
    result = assess.assess(plan, slots, _coverage(), chain_nodes=2,
                           mechanism_observed=True)
    assert result.reason == "chain_incomplete"
    binding = {
        "subject_id": "entity_lead",
        "object_id": "entity_follower",
        "predicate": "deceleration_reduces_gap",
        "evidence_ids": ["mea_gap"],
        "subject_before_object": True,
        "alternative_search_evaluated": True,
    }
    without_binding = assess.assess(plan, slots, _coverage(), chain_nodes=3,
                                    mechanism_observed=True)
    assert without_binding.reason == "chain_incomplete"
    ok = assess.assess(plan, slots, _coverage(), chain_nodes=3,
                       mechanism_observed=True, mechanism_evidence=binding)
    assert ok.sufficient is True


def test_low_gain_and_oscillation_helpers() -> None:
    assert assess.low_gain(1, 1, 0, 0) is True
    assert assess.low_gain(1, 2, 0, 3) is False
    left = [{"start_s": 0.0, "end_s": 10.0}]
    right = [{"start_s": 100.0, "end_s": 110.0}]
    assert assess.oscillating(left, right) is True
    assert assess.oscillating(left, [{"start_s": 1.0, "end_s": 11.0}]) is False
