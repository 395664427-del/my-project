"""033 T047–T050：对象 → 答案映射（状态迁移 / 交接 / 计数 / 时长）。"""

from __future__ import annotations

import pytest

from panoptes.agent.loop.ledger import Holding, InstanceLedger, Measurement
from panoptes.agent.loop.object_answers import (
    MIN_HANDOVER_CONFIDENCE,
    count_answer,
    duration_answer,
    object_interaction_states,
    object_state_transitions,
    transfer_events,
)


def _m(validity: str = "valid") -> Measurement:
    return Measurement(value=1.0, unit="count", method="detector.v1", validity=validity)


def _ledger(kind: str = "smoke") -> InstanceLedger:
    return InstanceLedger(kind=kind)


def _frames(*items: dict) -> list[dict]:
    return list(items)


# -- T047：对象可见性六态迁移 ------------------------------------------

def test_object_state_transitions_derive_all_six_states() -> None:
    tracks = [{
        "track_id": "trk_1", "entity_id": "ent_A",
        "frames": [
            {"t": 0.0, "confidence": 0.9, "evidence": "f0", "shot_id": "s1"},
            {"t": 1.0, "confidence": 0.9, "evidence": "f1", "shot_id": "s1"},
            {"t": 2.0, "confidence": 0.8, "evidence": "f2", "visible": False,
             "occluded": True},
            {"t": 5.0, "confidence": 0.85, "evidence": "f5", "shot_id": "s1"},
            {"t": 6.0, "confidence": 0.85, "evidence": "f6", "shot_id": "s2"},
        ],
    }]
    rows = object_state_transitions(tracks, end_s=40.0)
    assert [row["state"] for row in rows] == [
        "appearing", "visible", "occluded", "reappeared", "offscreen",
        "reappeared", "lost"]
    assert {row["entity_id"] for row in rows} == {"ent_A"}
    assert {row["track_id"] for row in rows} == {"trk_1"}
    # 每个迁移都带时间/证据/来源；来源只有 observed 与 inferred
    for row in rows:
        assert {"entity_id", "state", "t", "evidence", "source"} <= set(row)
        assert row["source"] in ("observed", "inferred")
        assert row["evidence"], row
    observed = {row["state"] for row in rows if row["source"] == "observed"}
    inferred = {row["state"] for row in rows if row["source"] == "inferred"}
    assert observed == {"appearing", "visible"}
    assert inferred == {"occluded", "reappeared", "offscreen", "lost"}
    # 推断必降置信：遮挡 = 0.8×0.9，恢复 = 0.85×0.6，跨镜恢复 = 0.85×0.5
    by_state = [(row["state"], row["t"], row["confidence"], row["cross_shot"]) for row in rows]
    assert by_state[2] == ("occluded", 2.0, 0.72, False)
    assert by_state[3][0] == "reappeared" and by_state[3][2] == 0.51
    assert by_state[5][0] == "reappeared" and by_state[5][2] == 0.425
    assert by_state[5][3] is True  # 跨镜头恢复必须标 cross_shot
    assert "推断" in rows[2]["note_zh"] and rows[2]["note_en"]
    assert rows[-1]["state"] == "lost" and rows[-1]["t"] == 36.0


def test_object_state_transitions_short_gap_stays_visible() -> None:
    rows = object_state_transitions([{
        "track_id": "trk_1", "frames": _frames(
            {"t": 0.0, "confidence": 0.9, "evidence": "f0"},
            {"t": 1.5, "confidence": 0.9, "evidence": "f1"},
        ),
    }])
    assert [row["state"] for row in rows] == ["appearing", "visible"]
    assert all(row["source"] == "observed" for row in rows)


def test_object_state_transitions_long_gap_is_inferred_occlusion() -> None:
    rows = object_state_transitions([{
        "track_id": "trk_1", "frames": _frames(
            {"t": 0.0, "confidence": 0.9, "evidence": "f0"},
            {"t": 10.0, "confidence": 0.9, "evidence": "f10"},
        ),
    }])
    assert [row["state"] for row in rows] == ["appearing", "occluded", "reappeared"]
    assert rows[1]["source"] == "inferred" and rows[2]["source"] == "inferred"
    assert "断档" in rows[1]["note_zh"] and "gap" in rows[1]["note_en"]
    # 没有片尾时间就不推断 lost
    assert all(row["state"] != "lost" for row in rows)


def test_object_state_transitions_explicit_offscreen_marker() -> None:
    rows = object_state_transitions([{
        "track_id": "trk_1", "frames": _frames(
            {"t": 0.0, "confidence": 0.9, "evidence": "f0", "shot_id": "s1"},
            {"t": 1.0, "confidence": 0.9, "evidence": "f1", "shot_id": "s1"},
            {"t": 2.0, "visible": False, "offscreen": True},
            {"t": 5.0, "confidence": 0.8, "evidence": "f5", "shot_id": "s2"},
        ),
    }])
    assert [row["state"] for row in rows] == [
        "appearing", "visible", "offscreen", "reappeared"]
    offscreen = rows[2]
    assert offscreen["source"] == "inferred" and offscreen["t"] == 2.0
    assert "离画" in offscreen["note_zh"] and "off-screen" in offscreen["note_en"]
    # 离画后跨镜头回来：仍必须 inferred + cross_shot，并按跨镜系数降置信
    recovered = rows[3]
    assert recovered["source"] == "inferred" and recovered["cross_shot"] is True
    assert recovered["confidence"] == round(0.8 * 0.5, 4) == 0.4
    assert "跨镜头" in recovered["note_zh"] and "cross-shot" in recovered["note_en"]


def test_object_state_transitions_keeps_tracks_separate() -> None:
    rows = object_state_transitions([
        {"track_id": "trk_a", "entity_id": "ent_1", "frames": _frames(
            {"t": 0.0, "confidence": 0.9, "evidence": "a0"},
            {"t": 1.0, "confidence": 0.9, "evidence": "a1"})},
        {"track_id": "trk_b", "entity_id": "ent_1", "frames": _frames(
            {"t": 10.0, "confidence": 0.8, "evidence": "b0"},
            {"t": 11.0, "confidence": 0.8, "evidence": "b1"})},
    ])
    assert {row["track_id"] for row in rows} == {"trk_a", "trk_b"}
    # 不跨轨拼接：ent_1 的每个 track 各自从 appearing 开始
    appearing = [row for row in rows if row["state"] == "appearing"]
    assert [row["track_id"] for row in appearing] == ["trk_a", "trk_b"]


def test_object_state_transitions_accepts_track_window_shape() -> None:
    """兼容 `agent/tools/track.py` 的 {track_id, boxes, breaks} 形态（含显式断档）。"""
    rows = object_state_transitions([{
        "track_id": 7, "class_name": "person",
        "boxes": [{"t": 0.0, "score": 0.9, "frame_index": 0},
                  {"t": 1.0, "score": 0.85, "frame_index": 10}],
        "breaks": [{"at_s": 0.5, "reason": "occlusion_gap",
                    "reason_zh": "目标在该区间没有检测（遮挡/跟丢）",
                    "reason_en": "no detection in this gap"}],
    }])
    # 1s 断档默认不足 2s 阈值，但 track 原语已登记 break → 必须 inferred 遮挡 + 重出现
    assert [row["state"] for row in rows] == ["appearing", "occluded", "reappeared"]
    assert rows[1]["source"] == "inferred" and rows[2]["source"] == "inferred"
    assert rows[1]["evidence"] == ["frame:0"]  # 用断档前最后一帧作证据
    assert "遮挡" in rows[1]["note_zh"] and "no detection" in rows[1]["note_en"]
    assert rows[0]["entity_id"] == "7"  # 没给 entity_id 时用 track_id 兜底


def test_object_state_transitions_rejects_malformed_input() -> None:
    assert object_state_transitions([]) == []  # 空输入不是"没有发生"
    with pytest.raises(ValueError):
        object_state_transitions([{"track_id": "trk_1"}])  # 没有 frames
    with pytest.raises(ValueError):
        object_state_transitions([{"track_id": "trk_1", "frames": []}])
    with pytest.raises(ValueError):  # 首帧不可见：出现时刻未知就不假装知道
        object_state_transitions([{"track_id": "trk_1", "frames": _frames(
            {"t": 0.0, "visible": False, "occluded": True})}])
    with pytest.raises(ValueError):  # 不可见但没说遮挡还是离画
        object_state_transitions([{"track_id": "trk_1", "frames": _frames(
            {"t": 0.0, "confidence": 0.9, "evidence": "f0"},
            {"t": 1.0, "visible": False})}])
    with pytest.raises(ValueError):  # 可见帧缺证据
        object_state_transitions([{"track_id": "trk_1", "frames": _frames(
            {"t": 0.0, "confidence": 0.9})}])
    with pytest.raises(ValueError):  # 同一时刻两帧
        object_state_transitions([{"track_id": "trk_1", "frames": _frames(
            {"t": 0.0, "confidence": 0.9, "evidence": "f0"},
            {"t": 0.0, "confidence": 0.9, "evidence": "f1"})}])
    with pytest.raises(ValueError):  # 片尾早于最后可见
        object_state_transitions([{"track_id": "trk_1", "frames": _frames(
            {"t": 5.0, "confidence": 0.9, "evidence": "f5"})}], end_s=1.0)


# -- T048：持有关系变化 → 交接事件 --------------------------------------

def test_transfer_events_detect_holder_change() -> None:
    before = Holding("obj_pkg", 0.0, 5.0, ("f0", "f1"), 0.8, holder_entity_id="ent_A")
    after = Holding("obj_pkg", 6.0, 9.0, ("f6", "f7"), 0.7, holder_entity_id="ent_B")
    events = transfer_events([before, after])
    assert len(events) == 1
    event = events[0]
    assert {"from", "to", "t", "holding_id", "confidence",
            "unknown_holder", "candidates"} <= set(event)
    assert event["from"] == "ent_A" and event["to"] == "ent_B"
    assert event["t"] == 6.0 and event["object_entity_id"] == "obj_pkg"
    assert event["holding_id"] == after.holding_id
    assert event["confidence"] == round(min(0.8, 0.7) * 0.8, 4) == 0.56
    assert event["unknown_holder"] is False and event["candidates"] == []
    assert event["evidence"] == ["f0", "f1", "f6", "f7"]
    assert event["gap_s"] == 1.0
    assert event["handover_id"].startswith("hnd_")
    assert event["from_holder_id"] == "ent_A" and event["to_holder_id"] == "ent_B"
    assert "变为 ent_B" in event["note_zh"] and "from ent_A to ent_B" in event["note_en"]
    assert "断档" in event["note_zh"] and "upper bound" in event["note_en"]
    assert event["reason_code"] == ""


def test_transfer_events_unknown_holder_on_overlap() -> None:
    before = Holding("obj_pkg", 0.0, 6.0, ("f0", "f1"), 0.8, holder_entity_id="ent_A")
    after = Holding("obj_pkg", 5.0, 9.0, ("f5", "f6"), 0.7, holder_entity_id="ent_B")
    event = transfer_events([before, after])[0]
    assert event["unknown_holder"] is True
    assert event["from"] == "" and event["to"] == ""
    assert {candidate["holder_id"] for candidate in event["candidates"]} == {
        "ent_A", "ent_B"}
    assert {candidate["kind"] for candidate in event["candidates"]} == {"entity"}
    assert "holder_overlap" in event["reason_code"]
    assert "看不清持有者" in event["note_zh"] and "holder unclear" in event["note_en"]


def test_transfer_events_unknown_holder_on_low_confidence_or_evidence() -> None:
    low = transfer_events([
        Holding("obj_pkg", 0.0, 4.0, ("f0", "f1"), 0.4, holder_entity_id="ent_A"),
        Holding("obj_pkg", 5.0, 9.0, ("f5", "f6"), 0.4, holder_entity_id="ent_B"),
    ])[0]
    expected = round(min(0.4, 0.4) * 0.8, 4)
    assert low["unknown_holder"] is True
    assert low["confidence"] == expected < MIN_HANDOVER_CONFIDENCE
    assert "low_confidence" in low["reason_code"]
    assert "低于门槛" in low["note_zh"] and "below" in low["note_en"]

    thin = transfer_events([
        Holding("obj_pkg", 0.0, 4.0, ("same_frame",), 0.8, holder_entity_id="ent_A"),
        Holding("obj_pkg", 5.0, 9.0, ("same_frame",), 0.8, holder_entity_id="ent_B"),
    ])[0]
    assert thin["unknown_holder"] is True
    assert "evidence_insufficient" in thin["reason_code"]
    assert len(thin["evidence"]) == 1
    assert "不足" in thin["note_zh"] and "cannot be confirmed" in thin["note_en"]


def test_transfer_events_skips_same_holder_and_accepts_dicts() -> None:
    assert transfer_events([]) == []  # 空输入不是"没有交接"
    single = Holding("obj_pkg", 0.0, 4.0, ("f0",), 0.8, holder_entity_id="ent_A")
    assert transfer_events([single]) == []
    same = Holding("obj_pkg", 5.0, 9.0, ("f5",), 0.8, holder_entity_id="ent_A")
    assert transfer_events([single, same]) == []
    # 接受 Holding 与同形 dict（HoldingLedger.to_dict 的形态）
    moved = transfer_events([single, {
        "object_entity_id": "obj_pkg", "t_start": 5.0, "t_end": 9.0,
        "evidence": ["f5", "f6"], "confidence": 0.7,
        "holder_entity_id": "ent_B", "region_id": "", "holding_id": "hold_dict",
    }])
    assert len(moved) == 1 and moved[0]["to"] == "ent_B"
    assert moved[0]["holding_id"] == "hold_dict"
    # 轻量形态 {holder_id, holder_kind} 也接受
    light = transfer_events([{"object_entity_id": "obj_pkg", "t_start": 0.0,
                              "t_end": 4.0, "evidence": ["f0", "f1"],
                              "confidence": 0.8, "holder_id": "zone_A",
                              "holder_kind": "region", "holding_id": "hold_light"},
                             {"object_entity_id": "obj_pkg", "t_start": 5.0,
                              "t_end": 9.0, "evidence": ["f5", "f6"],
                              "confidence": 0.8, "holder_id": "ent_B",
                              "holding_id": "hold_light2"}])
    assert len(light) == 1
    assert light[0]["from"] == "zone_A" and light[0]["to"] == "ent_B"


# -- T049：计数回答 ----------------------------------------------------

def test_count_answer_with_all_valid_gives_number() -> None:
    ledger = _ledger()
    first = ledger.add(0.0, 2.0, method="detector", measurement=_m(), evidence=["f0"])
    second = ledger.add(5.0, 6.0, method="detector", measurement=_m(), evidence=["f5"])
    # 两种调用方式都要支持（任务描述里既写 kind/lang 位置参数也写关键字）
    answer = count_answer(ledger, kind="smoke", lang="zh")
    assert answer["count"] == 2 and answer["candidates"] == 2
    assert answer["countable"] is True and answer["reason_code"] == ""
    assert answer["missing_measurement"] == []
    assert [item["instance_id"] for item in answer["ordinal_map"]] == [
        first.instance_id, second.instance_id]
    assert [item["ordinal"] for item in answer["ordinal_map"]] == [1, 2]
    assert len(answer["instances"]) == 2
    assert "观察到 2 次" in answer["wording_zh"] and "observed 2" in answer["wording_en"]
    assert answer["wording"] == answer["wording_zh"]
    english = count_answer(ledger, "smoke", "en")
    assert english["lang"] == "en" and english["wording"] == english["wording_en"]


def test_count_answer_without_measurement_is_candidates_only() -> None:
    ledger = _ledger()
    good = ledger.add(0.0, 2.0, method="detector", measurement=_m(), evidence=["f0"])
    missing = ledger.add(3.0, 4.0, method="detector", evidence=["f3"])
    invalid = ledger.add(5.0, 6.0, method="detector", measurement=_m("invalid"),
                        evidence=["f5"])
    answer = count_answer(ledger, "smoke", "zh")
    assert answer["count"] is None
    assert answer["candidates"] == 3 and answer["countable"] is False
    assert answer["missing_measurement"] == [missing.instance_id, invalid.instance_id]
    assert answer["reason_code"] == "count_criteria_missing"
    assert "不计数" in answer["wording_zh"] and "not counted" in answer["wording_en"]
    assert len(answer["ordinal_map"]) == 3
    assert len(answer["instances"]) == 3  # FR-044：必须给清单
    assert {item["instance_id"] for item in answer["instances"]} == {
        good.instance_id, missing.instance_id, invalid.instance_id}
    assert {item["instance_id"] for item in answer["candidate_instances"]} == {
        missing.instance_id, invalid.instance_id}
    assert answer["candidate_instances"][0]["measurement"] is None
    english = count_answer(ledger, kind="smoke", lang="en")
    assert english["wording"] == english["wording_en"]
    assert english["count"] is None


def test_count_answer_rejects_bad_lang() -> None:
    with pytest.raises(ValueError):
        count_answer(_ledger(), kind="smoke", lang="fr")


# -- T050：时长回答 ----------------------------------------------------

def test_duration_answer_bounds_for_contiguous_instance() -> None:
    ledger = _ledger()
    instance = ledger.add(10.0, 20.0, method="detector", measurement=_m(),
                          evidence=["f10"])
    answer = duration_answer(ledger, kind="smoke", instance_id=instance.instance_id,
                             lang="zh")
    assert answer["at_least_s"] == 7.0 and answer["at_most_s"] == 13.0
    assert answer["uncertainty_s"] == 3.0
    assert answer["contiguous"] is True and answer["reason_code"] == ""
    assert answer["segments"] == [{"t_start": 10.0, "t_end": 20.0}]
    assert "至少" in answer["wording_zh"] and "at least" in answer["wording_en"]
    assert answer["wording"] == answer["wording_zh"]
    english = duration_answer(ledger, kind="smoke", lang="en")
    assert english["wording"] == english["wording_en"]


def test_duration_answer_declares_discontinuity() -> None:
    ledger = _ledger()
    ledger.add(0.0, 2.0, method="detector", measurement=_m(), evidence=["f0"])
    ledger.add(10.0, 12.0, method="detector", measurement=_m(), evidence=["f10"])
    answer = duration_answer(ledger, kind="smoke", lang="zh")
    assert answer["contiguous"] is False
    assert answer["reason_code"] == "duration_discontinuous"
    assert answer["segments"] == [{"t_start": 0.0, "t_end": 2.0},
                                  {"t_start": 10.0, "t_end": 12.0}]
    assert answer["gaps_s"] == [8.0]
    assert answer["at_least_s"] == 1.0 and answer["at_most_s"] == 7.0
    assert "不连续" in answer["wording_zh"] and "discontinuous" in answer["wording_en"]
    english = duration_answer(ledger, kind="smoke", lang="en")
    assert english["wording"] == english["wording_en"]
    assert "discontinuous" in english["wording"]


def test_duration_answer_rejects_bad_lang_and_unknown_instance() -> None:
    ledger = _ledger()
    with pytest.raises(ValueError):
        duration_answer(ledger, kind="smoke", lang="de")
    with pytest.raises(ValueError):
        duration_answer(ledger, kind="smoke", instance_id="inst_missing", lang="zh")


# -- T047（FR-035/036）：物体交互状态 -------------------------------------

def test_object_interaction_contact_requires_valid_measurement() -> None:
    rows = object_interaction_states(
        "obj_1",
        contacts=[
            {"t": 2.0, "evidence": ["frame:25"],
             "measurement": {"value": 0.0, "unit": "px", "method": "gap_scan.v1",
                             "validity": "valid"}},
            {"t": 5.0, "evidence": ["frame:80"], "measurement": None},
        ],
        holdings=[{"t": 6.0, "holder_entity_id": "ent_1", "holding_id": "h1",
                   "evidence": ["frame:90"]}],
        movements=[{"t": 8.0, "displacement": 12.5,
                    "measurement": {"value": 12.5, "unit": "px", "method": "flow",
                                    "validity": "valid"},
                    "evidence": ["frame:120"]}],
        left={"t": 9.0, "evidence": ["frame:140"]},
    )
    states = [row["state"] for row in rows]
    assert states == ["static", "contacted", "contacted", "held", "moved", "left"]
    measured, candidate = rows[1], rows[2]
    assert measured["candidate"] is False and measured["measurement"]["validity"] == "valid"
    assert candidate["candidate"] is True
    assert "不能写成被拿起" in candidate["note_zh"]
    assert rows[3]["holder_entity_id"] == "ent_1"
    assert rows[4]["candidate"] is False


def test_object_interaction_held_requires_holder_or_region() -> None:
    with pytest.raises(ValueError):
        object_interaction_states(
            "obj_1", holdings=[{"t": 3.0, "evidence": ["frame:1"]}])


def test_object_interaction_invalid_measurement_is_candidate_not_measured() -> None:
    rows = object_interaction_states(
        "obj_1", contacts=[{"t": 2.0,
                            "measurement": {"value": 0, "unit": "px", "method": "gap",
                                            "validity": "invalid", "reason": "occluded"},
                            "evidence": ["frame:25"]}])
    contact = [row for row in rows if row["state"] == "contacted"][0]
    assert contact["candidate"] is True
    assert contact["measurement_status"] == "invalid"
    assert contact["measurement"]["reason"] == "occluded"


def test_object_interaction_output_is_time_sorted() -> None:
    rows = object_interaction_states(
        "obj_1", contacts=[{"t": 5.0, "measurement": None, "evidence": []}],
        left={"t": 4.0, "evidence": []})
    times = [row["t"] for row in rows]
    assert times == sorted(times)
    assert [row["state"] for row in rows] == ["static", "left", "contacted"]


def test_object_interaction_unknown_is_explicit() -> None:
    rows = object_interaction_states(
        "obj_1", unknown={"t": 7.0, "evidence": ["frame:100"]})
    unknown = [row for row in rows if row["state"] == "unknown"][0]
    assert unknown["source"] == "inferred"
    assert unknown["note_zh"]
