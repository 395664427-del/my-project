"""Holding/handover bindings, visible transfer evidence and withdrawal propagation."""
from __future__ import annotations

import pytest
from pydantic import ValidationError

from panoptes.agent.session.contracts import LocalizedText
from panoptes.agent.session.entity_tools import (
    Handover,
    HandoverEvidence,
    Holding,
    HoldingEvidence,
    HoldingHandoverLedger,
    InvalidHandoverBinding,
    InvalidHoldingBinding,
)


def _text(zh: str, en: str) -> LocalizedText:
    return LocalizedText(zh=zh, en=en)


def _holding_evidence(
    evidence_id: str,
    holder: str,
    track: str,
    start: float,
    end: float,
    *,
    visibility: str = "visible",
) -> HoldingEvidence:
    return HoldingEvidence(
        evidence_id=evidence_id,
        object_entity_id="obj_package",
        object_tracklet_id="trk_object",
        holder_entity_id=holder,
        holder_tracklet_id=track,
        t_start=start,
        t_end=end,
        visibility=visibility,
    )


def _holding(
    holding_id: str,
    holder: str,
    track: str,
    start: float,
    end: float,
) -> Holding:
    return Holding(
        holding_id=holding_id,
        object_entity_id="obj_package",
        object_tracklet_id="trk_object",
        holder_entity_id=holder,
        holder_tracklet_id=track,
        t_start=start,
        t_end=end,
        evidence=(_holding_evidence(f"obs_{holding_id}", holder, track, start, end),),
    )


def _handover(*, t: float = 5.0, visibility: str = "visible") -> Handover:
    return Handover(
        handover_id="hnd_ab",
        object_entity_id="obj_package",
        object_tracklet_id="trk_object",
        from_holding_id="hold_a",
        to_holding_id="hold_b",
        from_holder_id="ent_a",
        to_holder_id="ent_b",
        t=t,
        evidence=(HandoverEvidence(
            evidence_id="obs_visible_transfer",
            object_entity_id="obj_package",
            object_tracklet_id="trk_object",
            from_holder_id="ent_a",
            from_tracklet_id="trk_a",
            to_holder_id="ent_b",
            to_tracklet_id="trk_b",
            t_start=max(0.0, t - 0.5),
            t_end=t + 0.5,
            visibility=visibility,
        ),),
    )


def _book() -> HoldingHandoverLedger:
    book = HoldingHandoverLedger()
    book.add_holding(_holding("hold_a", "ent_a", "trk_a", 0.0, 5.0))
    book.add_holding(_holding("hold_b", "ent_b", "trk_b", 5.0, 8.0))
    return book


def test_holding_requires_visible_evidence_for_exact_object_holder_pair() -> None:
    with pytest.raises(ValidationError, match="visible"):
        Holding(
            holding_id="hold_bad",
            object_entity_id="obj_package",
            object_tracklet_id="trk_object",
            holder_entity_id="ent_a",
            holder_tracklet_id="trk_a",
            t_start=0.0,
            t_end=5.0,
            evidence=(
                _holding_evidence("obs_inferred", "ent_a", "trk_a", 0.0, 5.0, visibility="inferred"),
            ),
        )
    with pytest.raises(ValidationError, match="does not match holding"):
        Holding(
            holding_id="hold_wrong",
            object_entity_id="obj_package",
            object_tracklet_id="trk_object",
            holder_entity_id="ent_a",
            holder_tracklet_id="trk_a",
            t_start=0.0,
            t_end=5.0,
            evidence=(_holding_evidence("obs_wrong", "ent_other", "trk_a", 0.0, 5.0),),
        )


def test_handover_binds_the_current_holder_at_the_visible_boundary() -> None:
    book = _book()
    assert book.holder_at("obj_package", 4.999).holding.holder_entity_id == "ent_a"
    assert book.holder_at("obj_package", 5.0).holding.holder_entity_id == "ent_b"
    handover = book.add_handover(_handover())
    assert handover.status == "active"
    assert book.handovers() == (handover,)


def test_handover_rejects_stale_holder_and_non_boundary_time() -> None:
    book = _book()
    stale = _handover().model_copy(update={"from_holder_id": "ent_stale"})
    with pytest.raises(InvalidHandoverBinding, match="current from-holder"):
        book.add_handover(stale)
    with pytest.raises(InvalidHandoverBinding, match="visible handover boundary"):
        book.add_handover(_handover(t=6.0))
    assert book.handovers() == ()


def test_inferred_or_overlapping_holder_change_is_not_a_visible_handover() -> None:
    with pytest.raises(ValidationError, match="visible"):
        _handover(visibility="inferred")
    book = HoldingHandoverLedger()
    book.add_holding(_holding("hold_a", "ent_a", "trk_a", 0.0, 6.0))
    with pytest.raises(InvalidHoldingBinding, match="overlapping current holders"):
        book.add_holding(_holding("hold_b", "ent_b", "trk_b", 5.0, 8.0))


def test_withdraw_holding_propagates_to_handover_and_preserves_revisions() -> None:
    book = _book()
    book.add_handover(_handover())
    before_revision = book.revision
    withdrawn = book.withdraw_holding(
        "hold_a",
        reason=_text("后续复核撤回了持有关系", "Later review withdrew the holding relation"),
        evidence_ids=("obs_review_withdrawal",),
    )
    assert withdrawn.status == "withdrawn"
    assert withdrawn.revision == 2
    assert withdrawn.supersedes == ("hold_a",)
    assert book.revision == before_revision + 1

    lookup = book.holder_at("obj_package", 2.0)
    assert lookup.status == "unknown"
    assert lookup.holding is None
    assert lookup.strong_negative is False
    assert book.handovers() == ()
    handover_history = book.handover_history("hnd_ab")
    assert [item.revision for item in handover_history] == [1, 2]
    assert handover_history[-1].status == "withdrawn"
    assert [item.revision for item in book.holding_history("hold_a")] == [1, 2]


def test_missing_holder_record_is_unknown_not_a_strong_negative() -> None:
    book = HoldingHandoverLedger()
    lookup = book.holder_at("obj_missing", 1.0)
    assert lookup.status == "unknown"
    assert lookup.holding is None
    assert lookup.strong_negative is False
    assert "没有持有者" not in lookup.reason.zh
    assert "unknown" in lookup.reason.en.lower()
