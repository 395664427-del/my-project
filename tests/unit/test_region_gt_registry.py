"""055 US7 T057：多机位独立 GT 登记表与 provisional 门禁（宪法 VI）。"""

from __future__ import annotations

from pathlib import Path

import pytest

from panoptes.eval.region import GTRegistry, GTSlot, load_registry, score_region_fusion

REGISTRY_JSON = (Path(__file__).resolve().parents[2]
                 / "specs/055-region-multisource-investigation/gt/registry.json")


def _ready_event_slot(slot_id: str, events: int) -> GTSlot:
    return GTSlot(slot_id=slot_id, source_ids=("a", "b"), duration_s=1800.0,
                  status="ready", kind="event", gt_event_count=events,
                  content_hashes=(f"sha256:{slot_id}",), alignment="measured",
                  annotator_agreement=0.9)


def test_default_registry_all_blocked_is_provisional() -> None:
    reg = load_registry(REGISTRY_JSON)
    assert reg.slots and all(s.status == "blocked" for s in reg.slots)
    cert = reg.certification("event")
    assert cert["provisional"] is True and cert["certified"] is False
    assert cert["blocked_count"] == sum(1 for s in reg.slots if s.kind == "event")
    assert cert["reasons_zh"] and cert["reasons_en"]


def test_ready_slot_requires_content_hashes() -> None:
    with pytest.raises(ValueError):
        GTSlot(slot_id="x", source_ids=("a",), duration_s=10.0, status="ready")


def test_invalid_status_and_kind_rejected() -> None:
    with pytest.raises(ValueError):
        GTSlot(slot_id="x", source_ids=("a",), duration_s=10.0, status="done")
    with pytest.raises(ValueError):
        GTSlot(slot_id="x", source_ids=("a",), duration_s=10.0, kind="bogus")


def test_underpowered_ready_still_provisional() -> None:
    reg = GTRegistry(slots=[_ready_event_slot(f"s{i}", 3) for i in range(12)])
    cert = reg.certification("event")
    # 12 段 ≥10 但 36 事件 <50 → underpowered
    assert cert["underpowered"] is True and cert["provisional"] is True
    assert cert["certified"] is False


def test_fully_ready_and_powered_certifies() -> None:
    reg = GTRegistry(slots=[_ready_event_slot(f"s{i}", 5) for i in range(10)])
    cert = reg.certification("event")
    assert cert["ready_events"] == 50 and cert["ready_segments"] == 10
    assert cert["provisional"] is False and cert["certified"] is True
    assert cert["blocked_count"] == 0


def test_any_blocked_slot_blocks_certification() -> None:
    slots = [_ready_event_slot(f"s{i}", 5) for i in range(10)]
    slots.append(GTSlot(slot_id="pending", source_ids=("a",), duration_s=1800.0,
                        status="annotating", kind="event"))
    cert = GTRegistry(slots=slots).certification("event")
    assert cert["provisional"] is True and cert["blocked_count"] == 1


def test_missing_registry_file_is_empty_provisional(tmp_path) -> None:
    reg = load_registry(tmp_path / "nope.json")
    assert reg.slots == []
    assert reg.certification("event")["provisional"] is True


def test_state_kind_uses_interval_thresholds() -> None:
    ready = [GTSlot(slot_id=f"st{i}", source_ids=("a",), duration_s=1800.0,
                    status="ready", kind="state", gt_interval_count=4,
                    content_hashes=(f"sha256:st{i}",)) for i in range(5)]
    cert = GTRegistry(slots=ready).certification("state")
    assert cert["ready_segments"] == 5
    assert cert["provisional"] is False and cert["certified"] is True


def test_score_gate_blocked_gt_is_provisional_no_metrics() -> None:
    reg = load_registry(REGISTRY_JSON)  # 全 blocked
    out = score_region_fusion(reg, kind="event")
    assert out["provisional"] is True and out["certified"] is False
    assert out["metrics"] is None and out["reason_zh"] and out["reason_en"]


def test_score_gate_self_produced_gold_regression_only() -> None:
    reg = GTRegistry(slots=[_ready_event_slot(f"s{i}", 5) for i in range(10)])
    out = score_region_fusion(reg, kind="event", gold_origin="system_output")
    assert out["regression_only"] is True and out["certified"] is False
    assert out["metrics"] is None


def test_score_gate_ready_independent_gt_eligible() -> None:
    reg = GTRegistry(slots=[_ready_event_slot(f"s{i}", 5) for i in range(10)])
    out = score_region_fusion(reg, kind="event", gold_origin="human_raw_media")
    assert out["provisional"] is False and out["certified"] is True
    assert out["eligible"] is True
    assert out["metrics"] is None  # 门禁不硬编码分数
