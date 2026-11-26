"""043 T087/T091/T092: EvidenceUnit seven-fingerprint reuse gates."""
from __future__ import annotations

import copy

import pytest

from panoptes.agent.loop import evidence_units as legacy_units
from panoptes.agent.session.catalog import catalog_generation
from panoptes.agent.session.reuse import (
    FINGERPRINT_ITEMS,
    canonical_fingerprint,
    fingerprint_changes,
    reuse_evidence_unit,
    reuse_or_recompute,
)
from panoptes.catalog.stages import StageRecord, StageStatus
from panoptes.catalog.store import CatalogDoc, CatalogStore
from panoptes.platform.db import Database

QUESTION = "窗口内有几个对象？"
BASE = {
    "source_id": "v_test",
    "content_hash": "a" * 64,
    "timebase_version": "decoded-pts@1",
    "index_version": "generation-7",
    "criteria_version": "criteria@2",
    "model_profile_id": "vision@3",
    "tool_versions": {"scan": "scan@4", "semantic": "semantic@2"},
    "prompt_version": "prompt@5",
}


def _unit(**changes) -> dict:
    fingerprint = copy.deepcopy(BASE)
    fingerprint.update(changes.pop("fingerprint", {}))
    params = dict(
        unit_id="eu_reuse001",
        question=QUESTION,
        lang="zh",
        t_start=0.0,
        t_end=10.0,
        parent_segment_id="seg_test",
        method="semantic",
        valid=True,
        reason="",
        status="match",
        evidence_frames=[{"t": 1.0, "ref": "frame-artifact-1"}],
        answer_zh="两个对象",
        answer_en="two objects",
        answer_kind="count",
        investigation_id="inv_reuse",
        evidence_ids=["obs_reuse"],
        fingerprint=fingerprint,
        approval_status="approved",
    )
    params.update(changes)
    # The legacy builder retains unknown fields in neither its schema nor its DB;
    # tests that need approval/withdrawal attach them after construction instead.
    approval_status = params.pop("approval_status", "approved")
    withdrawn = params.pop("withdrawn", False)
    unit = legacy_units.build_unit(**params)
    unit["approval_status"] = approval_status
    unit["withdrawn"] = withdrawn
    return unit


def test_seven_fingerprint_schema_is_exact_and_legacy_aliases_do_not_add_an_eighth_item() -> None:
    assert FINGERPRINT_ITEMS == (
        "content_hash",
        "timebase_version",
        "index_version",
        "criteria_version",
        "model_profile_id",
        "tool_versions",
        "prompt_version",
    )
    canonical = canonical_fingerprint({
        "source_id": "v_test",
        "content_sha256": BASE["content_hash"],
        "timebase": BASE["timebase_version"],
        "index": BASE["index_version"],
        "criteria": BASE["criteria_version"],
        "model": BASE["model_profile_id"],
        "tools": "scan@4,semantic@2",
        "prompt": BASE["prompt_version"],
    })
    assert set(canonical) == {"source_id", *FINGERPRINT_ITEMS}
    assert canonical["tool_versions"] == BASE["tool_versions"]


def test_match_short_circuits_both_media_and_model_and_returns_original_answer() -> None:
    calls = []
    result = reuse_or_recompute(
        _unit(),
        BASE,
        media=lambda: calls.append("media") or {"frames": 1},
        model=lambda _media: calls.append("model") or "new answer",
    )
    assert result.status == "match"
    assert result.reused is True
    assert result.value == {"zh": "两个对象", "en": "two objects", "kind": "count"}
    assert result.media_recomputed is False
    assert result.model_recomputed is False
    assert result.cost_status == "reuse_no_new_media_or_model"
    assert calls == []


@pytest.mark.parametrize(
    ("field", "new_value"),
    [
        ("content_hash", "b" * 64),
        ("timebase_version", "decoded-pts@2"),
        ("index_version", "generation-8"),
        ("criteria_version", "criteria@3"),
        ("model_profile_id", "vision@4"),
        ("tool_versions", {"scan": "scan@5", "semantic": "semantic@2"}),
        ("prompt_version", "prompt@6"),
    ],
)
def test_every_fingerprint_change_is_stale_and_fully_reacquired(field: str, new_value) -> None:
    current = copy.deepcopy(BASE)
    current[field] = new_value
    calls = []
    result = reuse_or_recompute(
        _unit(),
        current,
        media=lambda: calls.append("media") or "fresh frames",
        model=lambda media: calls.append(("model", media)) or "fresh answer",
    )
    assert result.status == "stale"
    assert result.changed_items == (field,)
    assert result.reused is False
    assert result.media_recomputed is True
    assert result.model_recomputed is True
    assert result.value == "fresh answer"
    assert calls == ["media", ("model", "fresh frames")]
    assert result.cost_status == "reacquired_cost_unknown"
    assert result.unknown_cost["usage"]["model_calls"] is None


def test_method_window_pending_and_withdrawn_never_reuse() -> None:
    cases = (
        (_unit(method="ocr"), {"method": "semantic"}, "mismatch"),
        (_unit(t_start=20.0, t_end=30.0), {"t_start": 0.0, "t_end": 10.0}, "mismatch"),
        (_unit(approval_status="pending_review"), {}, "stale"),
        (_unit(withdrawn=True), {}, "stale"),
        (_unit(status="stale"), {}, "stale"),
    )
    for unit, scope, expected in cases:
        result = reuse_or_recompute(unit, BASE, media=lambda: "frames", model=lambda _media: "fresh", **scope)
        assert result.status == expected
        assert result.reused is False
        assert result.media_recomputed and result.model_recomputed


def test_missing_or_incomplete_fingerprint_cannot_be_promoted_to_match() -> None:
    for current in (None, {}, {**BASE, "index_version": "ready"}, {key: value for key, value in BASE.items() if key != "prompt_version"}):
        result = reuse_or_recompute(_unit(), current, media=lambda: "frames", model=lambda _media: "fresh")
        assert result.status == "stale"
        assert result.reused is False
    assert "prompt_version" in fingerprint_changes(BASE, {key: value for key, value in BASE.items() if key != "prompt_version"})


def test_db_lookup_is_repeatable_and_real_catalog_generation_change_stales(tmp_path) -> None:
    db = Database(tmp_path / "reuse.db")
    unit = _unit()
    legacy_units.store(db, unit, tenant_id="t1", user_id="u1", video_id="v_test")
    calls = []
    kwargs = dict(
        db=db,
        tenant_id="t1",
        user_id="u1",
        video_id="v_test",
        question=QUESTION,
        method="semantic",
        t_start=0.0,
        t_end=10.0,
        media=lambda: calls.append("media") or "frames",
        model=lambda _media: calls.append("model") or "fresh",
    )
    first = reuse_evidence_unit(fingerprint=BASE, **kwargs)
    second = reuse_evidence_unit(fingerprint=BASE, **kwargs)
    assert first.status == second.status == "match"
    assert calls == []

    changed = {**BASE, "index_version": "generation-8"}
    third = reuse_evidence_unit(fingerprint=changed, **kwargs)
    assert third.status == "stale"
    assert calls == ["media", "model"]

    # A real CatalogStore save advances its generation; "ready" is never a generation.
    store = CatalogStore(tmp_path / "catalog", video_id="v_test")
    doc = store.save(CatalogDoc(video_id="v_test", stages={
        "timebase": StageRecord(stage="timebase", key="k1", status=StageStatus.READY),
    }))
    assert doc.catalog_version > 0
    assert str(doc.catalog_version) not in {"ready", "missing"}
    first_generation = catalog_generation(store)
    store.mark("timebase", status=StageStatus.READY, key="k1")
    assert catalog_generation(store) == first_generation, "checkpoint save is not an index rebuild"
    store.mark("timebase", status=StageStatus.READY, key="k2")
    assert catalog_generation(store) != first_generation, "a real stage-key change advances the generation"
    assert catalog_generation(store, generation_provider="gen_actual_004") == "gen_actual_004"


def test_mismatch_does_not_mark_unrelated_unit_as_reusable(tmp_path) -> None:
    db = Database(tmp_path / "mismatch.db")
    legacy_units.store(db, _unit(), tenant_id="t1", user_id="u1", video_id="v_test")
    result = reuse_evidence_unit(
        db=db,
        tenant_id="t1",
        user_id="u1",
        video_id="v_test",
        question=QUESTION,
        method="ocr",
        fingerprint=BASE,
        media=lambda: "frames",
        model=lambda _media: "fresh",
    )
    assert result.status == "mismatch"
    assert result.reused is False
    assert result.value == "fresh"
