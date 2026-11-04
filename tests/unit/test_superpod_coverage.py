"""覆盖代数：并集、最弱等级、逐机位、未覆盖、否定与负发现一致性。"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from panoptes.agent.superpod.contracts import CoverageLedger
from panoptes.agent.superpod.coverage import CoverageBook


def test_union_and_weakest_level():
    book = CoverageBook("spr_abcdef", 10.0)
    book.add(scope_kind="segment", scope_id="a", level="fine", t0=0, t1=5,
             frame_times=[0, 1, 2, 3, 4])
    book.add(scope_kind="segment", scope_id="b", level="index_only", t0=5, t1=10)
    rows = book.entries()
    assert [(row["t0"], row["t1"], row["level"]) for row in rows] == [
        (0.0, 5.0, "fine"), (5.0, 10.0, "index_only")]
    summary = book.summary()
    assert summary["by_scope"]["segment"]["fine_pct"] == 50.0
    assert summary["by_scope"]["segment"]["index_only_pct"] == 50.0
    assert summary["by_scope"]["segment"]["unscanned_pct"] == 0.0


def test_unscanned_gap_is_explicit_and_not_counted_as_fine():
    book = CoverageBook("spr_abcdef", 10.0)
    book.add(scope_kind="segment", scope_id="a", level="fine", t0=0, t1=4,
             frame_times=[0, 1, 2, 3])
    rows = book.entries()
    gaps = [row for row in rows if row["level"] == "unscanned"]
    assert gaps and gaps[0]["t0"] == 4.0 and gaps[0]["t1"] == 10.0
    assert book.by_scope()["segment"]["unscanned_pct"] == 60.0
    assert book.by_scope()["segment"]["fine_pct"] == 40.0


def test_two_cameras_are_not_merged_into_one_percentage():
    book = CoverageBook("spr_abcdef", 10.0)
    book.add(scope_kind="segment", scope_id="c1", level="fine", t0=0, t1=10,
             frame_times=list(range(10)), camera_id="cam1")
    book.add(scope_kind="segment", scope_id="c2", level="unscanned", t0=0, t1=10,
             camera_id="cam2")
    by_camera = book.by_camera()
    assert by_camera["cam1"]["fine_pct"] == 100.0
    assert by_camera["cam2"]["unscanned_pct"] == 100.0
    # by_scope 取最弱机位，不被 cam1 掩盖
    assert book.by_scope()["segment"]["unscanned_pct"] == 100.0


def test_fine_requires_frames_and_unscanned_forbids_them():
    book = CoverageBook("spr_abcdef", 5.0)
    with pytest.raises(ValueError):
        book.add(scope_kind="segment", scope_id="a", level="fine", t0=0, t1=5, frames_seen=0)
    with pytest.raises(ValueError):
        book.add(scope_kind="segment", scope_id="b", level="unscanned", t0=0, t1=5,
                 frames_seen=3)


def test_negation_requires_full_coverage_and_negative_finding():
    book = CoverageBook("spr_abcdef", 10.0)
    book.add(scope_kind="segment", scope_id="a", level="fine", t0=0, t1=10,
             frame_times=list(range(10)))
    assert book.evaluate_negation(has_negative_finding=False) == (False, "no_negative_finding")
    eligible, reason = book.evaluate_negation(has_negative_finding=True)
    assert eligible and reason == "eligible"
    ledger = book.ledger(negative_finding={
        "id": "nf_001", "scope_id": "video", "method": "scan",
        "coverage_level": "fine", "created_at": "2026-10-29T00:00:00+00:00"})
    assert ledger["negation_eligible"] is True
    CoverageLedger.model_validate(ledger)


def test_ledger_rejects_negation_claim_without_finding():
    book = CoverageBook("spr_abcdef", 4.0)
    book.add(scope_kind="segment", scope_id="a", level="fine", t0=0, t1=4,
             frame_times=[0, 1, 2])
    ledger = book.ledger(negation_reason="eligible")
    with pytest.raises(ValidationError):
        CoverageLedger.model_validate(ledger)


def test_tile_coverage_by_counts():
    book = CoverageBook("spr_abcdef", None, tile_total=4)
    for idx in range(3):
        book.add(scope_kind="tile", scope_id=f"t{idx}", tile_id=f"t{idx}",
                 level="fine", frames_seen=1)
    summary = book.summary()
    assert summary["by_scope"]["tile"]["fine_pct"] == 75.0
    assert summary["by_scope"]["tile"]["unscanned_pct"] == 25.0
