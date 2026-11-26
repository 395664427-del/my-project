"""033 T045：持有 / 交接 / 实例台账（计数判据 / 合并审计 / ordinal_map / 时长上下界）。"""

from __future__ import annotations

import json

import pytest

from panoptes.agent.loop.ledger import (
    DURATION_UNCERTAINTY_S,
    HANDOVER_CONFIDENCE_FACTOR,
    Holding,
    HoldingLedger,
    Handover,
    InstanceLedger,
    InvalidHandover,
    InvalidHolding,
    InvalidInstance,
    InvalidMeasurement,
    LedgerError,
    Measurement,
    handover_confidence,
)


def _m(validity: str = "valid", value: float = 1.0) -> Measurement:
    return Measurement(value=value, unit="count", method="detector.v1", validity=validity)


def _ledger(kind: str = "smoke") -> InstanceLedger:
    return InstanceLedger(kind=kind)


# -- Measurement -------------------------------------------------------

def test_measurement_validation_and_coerce() -> None:
    measurement = _m()
    assert measurement.valid is True
    assert measurement.to_dict() == {"value": 1.0, "unit": "count", "method": "detector.v1",
                                     "validity": "valid", "reason": ""}
    with pytest.raises(LedgerError):
        Measurement(value="x", unit="count", method="detector.v1")
    with pytest.raises(InvalidMeasurement):
        Measurement(value=1, unit="", method="detector.v1")
    with pytest.raises(InvalidMeasurement):
        Measurement(value=1, unit="count", method="", validity="valid")
    with pytest.raises(InvalidMeasurement):
        Measurement(value=1, unit="count", method="detector.v1", validity="maybe")
    assert Measurement.coerce(None) is None
    coerced = Measurement.coerce({"value": 3, "unit": "count", "method": "vision.v1"})
    assert coerced is not None and coerced.validity == "valid"
    with pytest.raises(InvalidMeasurement):
        Measurement.coerce({"value": 3, "unit": "count"})


# -- Instance 与计数 ----------------------------------------------------

def test_instance_requires_evidence_method_and_ordered_time() -> None:
    ledger = _ledger()
    with pytest.raises(LedgerError):
        ledger.add(0.0, 2.0, method="detector", measurement=_m(), evidence=[])
    with pytest.raises(InvalidInstance):
        ledger.add(2.0, 1.0, method="detector", measurement=_m(), evidence=["f"])
    with pytest.raises(LedgerError):
        ledger.add(0.0, 2.0, method="", measurement=_m(), evidence=["f"])
    with pytest.raises(LedgerError):
        InstanceLedger().add(0.0, 2.0, method="detector", measurement=_m(), evidence=["f"])
    instance = ledger.add(0.0, 2.0, method="detector", measurement=_m(), evidence=["f0"])
    with pytest.raises(InvalidInstance):
        ledger.add(0.0, 2.0, method="detector", measurement=_m(), evidence=["f1"],
                   instance_id=instance.instance_id)


def test_count_without_valid_measurement_is_candidates_only() -> None:
    ledger = _ledger()
    first = ledger.add(0.0, 2.0, method="detector", measurement=_m(), evidence=["f0"])
    second = ledger.add(3.0, 4.0, method="detector", evidence=["f3"])  # 没判据
    third = ledger.add(5.0, 6.0, method="detector", measurement=_m("invalid"),
                       evidence=["f5"])  # 判据无效
    result = ledger.count()
    assert result["count"] is None
    assert result["candidates"] == 3 and result["countable"] is False
    assert result["missing_measurement"] == [second.instance_id, third.instance_id]
    assert "不计数" in result["wording_zh"] and "not counted" in result["wording_en"]
    assert len(result["instances"]) == 3  # FR-044：必须给清单，不能只给数字
    by_id = {item["instance_id"]: item for item in result["instances"]}
    assert by_id[first.instance_id]["measurement"]["validity"] == "valid"
    assert by_id[third.instance_id]["measurement"]["validity"] == "invalid"


def test_count_with_all_valid_gives_number_and_instance_list() -> None:
    ledger = _ledger()
    one = ledger.add(0.0, 2.0, method="detector", measurement=_m(), evidence=["f0"])
    two = ledger.add(5.0, 6.0, method="detector", measurement=_m(value=1), evidence=["f5"])
    result = ledger.count()
    assert result["count"] == 2 and result["candidates"] == 2
    assert result["countable"] is True and result["missing_measurement"] == []
    assert "观察到 2 次" in result["wording_zh"] and "observed 2" in result["wording_en"]
    fields = {"instance_id", "kind", "t_start", "t_end", "method", "measurement", "evidence"}
    for item in result["instances"]:
        assert fields <= set(item)
    assert {item["instance_id"] for item in result["instances"]} == {
        one.instance_id, two.instance_id}


def test_empty_ledger_count_and_duration_do_not_claim_absence() -> None:
    ledger = _ledger()
    result = ledger.count()
    assert result["count"] == 0 and result["candidates"] == 0
    assert "不等于" in result["wording_zh"] and "not evidence" in result["wording_en"]
    duration = ledger.duration()
    assert duration["at_least_s"] == 0.0 and duration["segments"] == []
    assert "不代表全片没有" in duration["note_zh"]
    assert "not evidence" in duration["note_en"]


# -- 合并 / 拆分 / ordinal_map -----------------------------------------

def test_merge_keeps_earliest_id_and_records_ordinal_map() -> None:
    ledger = _ledger()
    first = ledger.add(0.0, 2.0, method="detector", measurement=_m(), evidence=["f0"])
    second = ledger.add(5.0, 7.0, method="detector", measurement=_m(), evidence=["f5"])
    third = ledger.add(9.0, 10.0, method="detector", measurement=_m(), evidence=["f9"])
    assert ledger.ordinal_map() == [
        {"ordinal": 1, "instance_id": first.instance_id, "at": 0.0},
        {"ordinal": 2, "instance_id": second.instance_id, "at": 5.0},
        {"ordinal": 3, "instance_id": third.instance_id, "at": 9.0},
    ]
    # 顺序故意给反：保留的是时间最早者的 instance_id（历史引用不悬空）
    merged = ledger.merge([second.instance_id, first.instance_id],
                          rule="同一对象重复识别，断档 ≤5s", evidence=["fm"])
    assert merged.instance_id == first.instance_id
    assert merged.merged_from == (first.instance_id, second.instance_id)
    assert (merged.t_start, merged.t_end) == (0.0, 7.0)
    assert merged.is_countable is True and merged.measurement is not None
    assert merged.measurement.valid is True
    assert ledger.count()["count"] == 2
    assert ledger.ordinal_map() == [
        {"ordinal": 1, "instance_id": first.instance_id, "at": 0.0},
        {"ordinal": 2, "instance_id": third.instance_id, "at": 9.0},
    ]
    record = ledger.audit()[-1]
    assert record["action"] == "merge"
    assert record["rule"] == "同一对象重复识别，断档 ≤5s"
    assert record["count_before"] == 3 and record["count_after"] == 2
    assert len(record["ordinal_map_before"]) == 3
    assert len(record["ordinal_map_after"]) == 2
    assert record["instance_ids"] == [first.instance_id, second.instance_id]


def test_merge_rejects_mixed_methods_and_bad_ids() -> None:
    ledger = _ledger()
    first = ledger.add(0.0, 2.0, method="detector", measurement=_m(), evidence=["f0"])
    second = ledger.add(3.0, 4.0, method="detector", measurement=_m(), evidence=["f3"])
    vision = ledger.add(5.0, 6.0, method="vision", measurement=_m(), evidence=["f5"])
    with pytest.raises(InvalidInstance):
        ledger.merge([first.instance_id], rule="one")
    with pytest.raises(InvalidInstance):
        ledger.merge([first.instance_id, first.instance_id], rule="dup")
    with pytest.raises(InvalidInstance):
        ledger.merge([first.instance_id, "inst_missing"], rule="unknown")
    with pytest.raises(InvalidInstance):
        ledger.merge([first.instance_id, vision.instance_id], rule="mixed method")
    with pytest.raises(InvalidInstance):
        ledger.merge([first.instance_id, second.instance_id], rule="",
                     evidence=["e"])
    with pytest.raises(InvalidInstance):
        ledger.merge([first.instance_id, second.instance_id], rule="keep missing",
                     keep="inst_missing")
    # 显式 keep 可以指定保留者（虽然默认保留最早者）
    kept = ledger.merge([first.instance_id, second.instance_id], rule="keep second",
                        keep=second.instance_id)
    assert kept.instance_id == second.instance_id


def test_split_keeps_original_id_and_reason() -> None:
    ledger = _ledger()
    original = ledger.add(0.0, 10.0, method="detector", measurement=_m(),
                          evidence=["f0", "f5"])
    first, second = ledger.split(original.instance_id, 4.0,
                                 reason="方法/区域变化，拆成两段", evidence=["f4"])
    assert first.instance_id == original.instance_id  # 原 id 留给前一段
    assert (first.t_start, first.t_end) == (0.0, 4.0)
    assert second.instance_id != original.instance_id
    assert (second.t_start, second.t_end) == (4.0, 10.0)
    assert first.split_reason == second.split_reason == "方法/区域变化，拆成两段"
    assert "f4" in first.evidence and "f4" in second.evidence
    assert len(ledger) == 2
    assert ledger.count()["count"] == 2
    assert len(ledger.ordinal_map()) == 2
    record = ledger.audit()[-1]
    assert record["action"] == "split"
    assert record["reason"] == "方法/区域变化，拆成两段"
    assert record["instance_id"] == original.instance_id
    assert record["new_instance_id"] == second.instance_id
    assert record["count_before"] == 1 and record["count_after"] == 2
    assert record["ordinal_map_before"] == [
        {"ordinal": 1, "instance_id": original.instance_id, "at": 0.0}]


def test_split_rejects_bad_point_and_missing_reason() -> None:
    ledger = _ledger()
    instance = ledger.add(0.0, 10.0, method="detector", measurement=_m(), evidence=["f0"])
    with pytest.raises(InvalidInstance):
        ledger.split(instance.instance_id, 0.0, reason="x")
    with pytest.raises(InvalidInstance):
        ledger.split(instance.instance_id, 10.0, reason="x")
    with pytest.raises(InvalidInstance):
        ledger.split(instance.instance_id, 4.0, reason="")
    with pytest.raises(InvalidInstance):
        ledger.split("inst_missing", 4.0, reason="x")


# -- 时长 --------------------------------------------------------------

def test_duration_bounds_for_single_instance() -> None:
    ledger = _ledger()
    instance = ledger.add(10.0, 20.0, method="detector", measurement=_m(), evidence=["f"])
    bounds = ledger.duration(instance_id=instance.instance_id)
    assert bounds["at_least_s"] == 7.0 and bounds["at_most_s"] == 13.0
    assert bounds["uncertainty_s"] == DURATION_UNCERTAINTY_S
    assert bounds["contiguous"] is True
    assert bounds["segments"] == [{"t_start": 10.0, "t_end": 20.0}]
    assert "至少" in bounds["note_zh"] and "at least" in bounds["note_en"]
    with pytest.raises(InvalidInstance):
        ledger.duration(instance_id="inst_missing")


def test_duration_declares_discontinuity_and_gap() -> None:
    ledger = _ledger()
    ledger.add(0.0, 2.0, method="detector", measurement=_m(), evidence=["f0"])
    ledger.add(10.0, 12.0, method="detector", measurement=_m(), evidence=["f10"])
    bounds = ledger.duration()
    assert bounds["contiguous"] is False
    assert bounds["segments"] == [{"t_start": 0.0, "t_end": 2.0},
                                  {"t_start": 10.0, "t_end": 12.0}]
    assert bounds["gaps_s"] == [8.0]
    assert bounds["at_least_s"] == 1.0 and bounds["at_most_s"] == 7.0
    assert "不连续" in bounds["note_zh"] and "discontinuous" in bounds["note_en"]
    # 放宽容差后可以视为连续（口径必须显式给）
    relaxed = ledger.duration(continuity_gap_s=10.0)
    assert relaxed["contiguous"] is True and relaxed["segments"] == [
        {"t_start": 0.0, "t_end": 12.0}]


# -- Holding / Handover ------------------------------------------------

def test_holding_requires_exactly_one_holder_and_evidence() -> None:
    base = dict(object_entity_id="obj_pkg", t_start=0.0, t_end=5.0,
                evidence=["f0"], confidence=0.8)
    with pytest.raises(InvalidHolding):
        Holding(**base)  # 既没有 entity 也没有 region
    with pytest.raises(InvalidHolding):
        Holding(**base, holder_entity_id="ent_A", region_id="zone_B")
    with pytest.raises(LedgerError):
        Holding(**{**base, "confidence": 1.5}, holder_entity_id="ent_A")
    with pytest.raises(LedgerError):
        Holding(**{**base, "evidence": []}, holder_entity_id="ent_A")
    with pytest.raises(InvalidHolding):
        Holding(**{**base, "t_start": 5.0, "t_end": 0.0}, holder_entity_id="ent_A")
    with pytest.raises(LedgerError):
        Holding(**base, holder_entity_id="")
    holding = Holding(**base, holder_entity_id="ent_A")
    assert holding.holding_id.startswith("hold_")
    assert holding.holder_kind == "entity" and holding.holder_id == "ent_A"


def test_holding_ledger_holder_at() -> None:
    book = HoldingLedger()
    holding = book.add_holding("obj_pkg", 0.0, 5.0, holder_entity_id="ent_A",
                               evidence=["f0"], confidence=0.8)
    region = book.add_holding("obj_pkg", 5.0, 8.0, region_id="zone_B",
                              evidence=["f5"], confidence=0.7)
    assert book.holder_at("obj_pkg", 2.0) is not None
    assert book.holder_at("obj_pkg", 2.0).holding_id == holding.holding_id
    assert book.holder_at("obj_pkg", 6.0).holder_kind == "region"
    assert book.holder_at("obj_pkg", 6.0).holding_id == region.holding_id
    assert book.holder_at("obj_pkg", 9.0) is None  # 没有记录 ≠ 没有持有者
    with pytest.raises(LedgerError):
        book.holder_at("obj_pkg", -1.0)
    assert len(book.holdings("obj_pkg")) == 2
    assert book.holdings("obj_other") == []


def test_handover_confidence_formula_and_validation() -> None:
    assert handover_confidence(0.7, 0.9) == round(min(0.7, 0.9) * HANDOVER_CONFIDENCE_FACTOR, 4)
    book = HoldingLedger()
    handover = book.add_handover("obj_pkg", 5.0, from_holder_id="ent_A",
                                 to_holder_id="ent_B", holding_id="hold_x",
                                 evidence=["f4", "f5"],
                                 holder_confidence=0.7, object_confidence=0.9)
    assert handover.confidence == 0.56
    assert handover.unknown_holder is False
    assert handover.to_dict()["from_holder_id"] == "ent_A"
    with pytest.raises(InvalidHandover):  # from == to
        book.add_handover("obj_pkg", 5.0, from_holder_id="ent_A", to_holder_id="ent_A",
                          evidence=["f"], confidence=0.5)
    with pytest.raises(InvalidHandover):  # 缺 to
        book.add_handover("obj_pkg", 5.0, from_holder_id="ent_A", evidence=["f"],
                          confidence=0.5)
    with pytest.raises(InvalidHandover):  # 两种置信口径混用
        book.add_handover("obj_pkg", 5.0, from_holder_id="ent_A", to_holder_id="ent_B",
                          evidence=["f"], confidence=0.5, holder_confidence=0.7)
    with pytest.raises(InvalidHandover):  # 缺持有者置信
        book.add_handover("obj_pkg", 5.0, from_holder_id="ent_A", to_holder_id="ent_B",
                          evidence=["f"], object_confidence=0.9)


def test_handover_unknown_holder_uses_candidates_not_fabrication() -> None:
    book = HoldingLedger()
    unknown = book.add_handover(
        "obj_pkg", 8.0, from_holder_id="ent_B", holding_id="hold_x",
        evidence=["f7", "f8"], object_confidence=0.9, unknown_holder=True,
        candidates=[{"holder_id": "ent_C", "kind": "entity", "confidence": 0.4,
                     "reason_zh": "外观相似", "reason_en": "similar appearance"},
                    {"holder_id": "zone_B", "kind": "region", "confidence": 0.2}],
    )
    assert unknown.unknown_holder is True
    assert unknown.confidence == round(min(0.4, 0.9) * 0.8, 4) == 0.32
    assert unknown.to_holder_id == ""
    assert "看不清持有者" in unknown.note_zh and "holder unclear" in unknown.note_en
    assert len(unknown.candidates) == 2
    assert unknown.candidates[0]["kind"] == "entity"
    with pytest.raises(InvalidHandover):  # 看不清却没有任何候选
        book.add_handover("obj_pkg", 9.0, evidence=["f"], confidence=0.3,
                          unknown_holder=True)
    with pytest.raises(InvalidHandover):  # 候选类别不合法
        Handover(object_entity_id="obj_pkg", t=1.0, evidence=["f"], confidence=0.3,
                 unknown_holder=True,
                 candidates=[{"holder_id": "x", "kind": "person", "confidence": 0.3}])


# -- 序列化 ------------------------------------------------------------

def test_ledger_and_book_to_dict_are_json_ready() -> None:
    ledger = _ledger()
    first = ledger.add(0.0, 2.0, method="detector", measurement=_m(), evidence=["f0"])
    ledger.add(5.0, 6.0, method="detector", measurement=_m(), evidence=["f5"])
    ledger.merge([first.instance_id, ledger.list()[1].instance_id],
                 rule="dup", evidence=["fm"])
    data = ledger.to_dict()
    assert set(data) == {"ledger_id", "kind", "revision", "instances", "ordinal_map", "audit"}
    assert data["instances"][0]["instance_id"] == first.instance_id
    assert data["audit"][-1]["action"] == "merge"
    assert json.loads(json.dumps(data, ensure_ascii=False))["instances"][0]["t_start"] == 0.0

    book = HoldingLedger()
    book.add_holding("obj_pkg", 0.0, 5.0, holder_entity_id="ent_A",
                     evidence=["f0"], confidence=0.8)
    payload = json.loads(json.dumps(book.to_dict(), ensure_ascii=False))
    assert payload["holdings"][0]["holder_kind"] == "entity"
    assert payload["handovers"] == []
