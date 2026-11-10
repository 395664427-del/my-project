"""033 T044：实体时间线六态状态机（非法迁移 / inferred 降置信 / 合并审计）。"""

from __future__ import annotations

import json

import pytest

from panoptes.agent.loop.timeline import (
    CROSS_SHOT_FACTOR,
    INFERRED_FACTORS,
    INFERRED_ONLY,
    TIMELINE_STATES,
    TRANSITIONS,
    EntityTimeline,
    InferredRequired,
    InvalidTransition,
    MergeError,
    TimelineError,
    can_transition,
)


def _visible(entity: str = "ent_A", *, start: float = 0.0, confidence: float = 0.9,
             track: str = "trk_1") -> EntityTimeline:
    timeline = EntityTimeline(entity, track_ids=[track])
    timeline.add("appearing", t=start, confidence=confidence, evidence=[f"f{start}"],
                 track_id=track)
    timeline.add("visible", t=start + 1.0, confidence=confidence, evidence=[f"f{start + 1}"])
    return timeline


# -- 状态集与合法生命周期 ----------------------------------------------

def test_exactly_six_states_and_transition_table() -> None:
    assert set(TIMELINE_STATES) == {
        "appearing", "visible", "occluded", "offscreen", "reappeared", "lost"}
    assert len(TIMELINE_STATES) == 6
    assert set(TRANSITIONS) == set(TIMELINE_STATES)
    assert can_transition("visible", "occluded") is True
    assert can_transition("visible", "lost") is True
    assert can_transition("lost", "appearing") is False
    assert can_transition("lost", "visible") is False
    assert INFERRED_ONLY == frozenset({"occluded", "offscreen", "reappeared"})
    assert set(INFERRED_FACTORS) == set(TIMELINE_STATES)
    assert all(0.0 < factor < 1.0 for factor in INFERRED_FACTORS.values())


def test_legal_lifecycle_keeps_sources_and_evidence() -> None:
    timeline = EntityTimeline("ent_A", track_ids=["trk_1"])
    appearing = timeline.add("appearing", t=0.0, confidence=0.9, evidence=["f0"],
                            track_id="trk_2")
    assert appearing.source == "observed" and appearing.confidence == 0.9
    timeline.add("visible", t=0.5, confidence=0.9, evidence=["f5"])
    occluded = timeline.add("occluded", t=2.0, confidence=0.8, evidence=["f20"],
                            source="inferred")
    assert occluded.source == "inferred" and occluded.inferred is True
    timeline.add("reappeared", t=5.0, confidence=0.8, evidence=["f50"], source="inferred")
    timeline.add("visible", t=5.2, confidence=0.85, evidence=["f52"])
    timeline.add("lost", t=8.0, confidence=0.9, evidence=["f80"])
    assert [item.state for item in timeline.transitions] == [
        "appearing", "visible", "occluded", "reappeared", "visible", "lost"]
    assert timeline.current_state == "lost"
    assert timeline.track_ids == ["trk_1", "trk_2"]
    assert timeline.span == (0.0, 8.0)
    assert all(item.evidence for item in timeline.transitions)


def test_illegal_transitions_raise() -> None:
    with pytest.raises(InvalidTransition):
        EntityTimeline("ent_A").add("visible", t=0.0, confidence=0.9, evidence=["f0"])
    timeline = _visible()
    with pytest.raises(InvalidTransition):
        timeline.add("appearing", t=2.0, confidence=0.9, evidence=["f2"])
    with pytest.raises(InvalidTransition):
        timeline.add("reappeared", t=2.0, confidence=0.8, evidence=["f2"], source="inferred")
    # lost 在普通迁移里是终态：跨 lost 的再识别只能走 merge()
    lost = _visible()
    lost.add("lost", t=3.0, confidence=0.9, evidence=["f3"])
    with pytest.raises(InvalidTransition):
        lost.add("visible", t=4.0, confidence=0.9, evidence=["f4"])
    with pytest.raises(InvalidTransition):
        lost.add("appearing", t=4.0, confidence=0.9, evidence=["f4"])


def test_transition_requires_time_evidence_and_confidence() -> None:
    with pytest.raises(TimelineError):
        EntityTimeline("ent_A").add("appearing", t=0.0, confidence=0.9, evidence=[])
    timeline = _visible()
    with pytest.raises(InvalidTransition):
        timeline.add("occluded", t=1.0, confidence=0.8, evidence=["f"], source="inferred")
    with pytest.raises(TimelineError):
        timeline.add("occluded", t=2.0, confidence=1.5, evidence=["f"], source="inferred")
    with pytest.raises(TimelineError):
        timeline.add("occluded", t=2.0, confidence=0.8, evidence=["f"], source="guessed")
    with pytest.raises(TimelineError):
        EntityTimeline("ent_A").add("appearing", t=-1.0, confidence=0.9, evidence=["f"])
    with pytest.raises(TimelineError):
        timeline.add("occluded", t=2.0, confidence=0.8, evidence=["f"], source="inferred",
                     cross_shot=True)  # cross_shot 只对 reappeared 有意义


def test_inferred_only_states_must_not_be_observed() -> None:
    timeline = _visible()
    with pytest.raises(InferredRequired):
        timeline.add("occluded", t=2.0, confidence=0.8, evidence=["f"], source="observed")
    offscreen = _visible()
    with pytest.raises(InferredRequired):
        offscreen.add("offscreen", t=2.0, confidence=0.8, evidence=["f"], source="observed")
    recovered = _visible()
    recovered.add("occluded", t=2.0, confidence=0.8, evidence=["f"], source="inferred")
    with pytest.raises(InferredRequired):
        recovered.add("reappeared", t=3.0, confidence=0.8, evidence=["f"], source="observed")


# -- 推断降置信 --------------------------------------------------------

def test_inferred_recovery_decays_confidence() -> None:
    timeline = _visible(confidence=0.9)
    occluded = timeline.add("occluded", t=2.0, confidence=0.8, evidence=["f20"],
                            source="inferred")
    assert occluded.base_confidence == 0.8
    assert occluded.confidence == round(0.8 * INFERRED_FACTORS["occluded"], 4) == 0.72
    reappeared = timeline.add("reappeared", t=5.0, confidence=0.8, evidence=["f50"],
                              source="inferred")
    assert reappeared.confidence == round(0.8 * INFERRED_FACTORS["reappeared"], 4) == 0.48
    assert reappeared.confidence < reappeared.base_confidence
    # 跨镜头恢复：更低的固定系数，而且必须显式标 cross_shot
    timeline.add("visible", t=5.2, confidence=0.8, evidence=["f52"])
    timeline.add("offscreen", t=6.0, confidence=0.8, evidence=["f60"], source="inferred")
    cross = timeline.add("reappeared", t=7.0, confidence=0.8, evidence=["f70"],
                         source="inferred", cross_shot=True)
    assert cross.cross_shot is True
    assert cross.confidence == round(0.8 * CROSS_SHOT_FACTOR, 4) == 0.4
    assert cross.note_zh == ""  # 说明由调用方补；这里只保证降置信与标记


def test_observed_transition_keeps_confidence() -> None:
    timeline = EntityTimeline("ent_A")
    appearing = timeline.add("appearing", t=0.0, confidence=0.75, evidence=["f0"])
    visible = timeline.add("visible", t=1.0, confidence=0.75, evidence=["f1"])
    for item in (appearing, visible):
        assert item.source == "observed"
        assert item.confidence == item.base_confidence == 0.75


# -- 轨迹合并审计 ------------------------------------------------------

def test_merge_requires_rule_score_evidence_and_order() -> None:
    left = _visible("ent_A")
    right = _visible("ent_A", start=6.0, confidence=0.8, track="trk_2")
    with pytest.raises(MergeError):
        left.merge(right, rule="  ", merge_score=0.7, evidence=["bridge"])
    with pytest.raises(MergeError):
        left.merge(right, rule="gap<=5s", merge_score=1.5, evidence=["bridge"])
    with pytest.raises(MergeError):
        left.merge(right, rule="gap<=5s", merge_score=0.7, evidence=[])
    with pytest.raises(MergeError):
        left.merge(right, rule="gap<=5s", merge_score=0.7, evidence=["bridge"],
                   track_ids=None)  # 不能传 None 当轨迹列表
    overlap = _visible("ent_A", start=0.5, confidence=0.8, track="trk_3")
    with pytest.raises(MergeError):
        left.merge(overlap, rule="overlap", merge_score=0.7, evidence=["bridge"])
    other_entity = _visible("ent_B", start=6.0, confidence=0.8, track="trk_4")
    with pytest.raises(MergeError):
        left.merge(other_entity, rule="x", merge_score=0.7, evidence=["bridge"])
    with pytest.raises(MergeError):
        left.merge(left, rule="self", merge_score=0.7, evidence=["bridge"])
    with pytest.raises(MergeError):
        EntityTimeline("ent_A").merge(right, rule="empty", merge_score=0.7, evidence=["e"])
    with pytest.raises(MergeError):
        left.merge(EntityTimeline("ent_A"), rule="empty", merge_score=0.7, evidence=["e"])


def test_merge_audit_preserves_before_after_and_decays_confidence() -> None:
    left = _visible("ent_A", confidence=0.9, track="trk_1")
    right = _visible("ent_A", start=6.0, confidence=0.8, track="trk_2")
    record = left.merge(right, rule="同一外观 + 断档 4s", merge_score=0.7,
                        evidence=["bridge_f"], track_ids=["trk_9"])
    assert record.rule and record.merge_id.startswith("mrg_")
    assert record.at == 6.0
    assert record.confidence == round(min(0.9, 0.8) * 0.7, 4) == 0.56
    assert [item.state for item in left.transitions] == [
        "appearing", "visible", "reappeared", "visible"]
    bridge = left.transitions[2]
    assert bridge.source == "inferred" and bridge.cross_shot is False
    assert bridge.confidence == record.confidence == 0.56
    assert "轨迹合并" in bridge.note_zh and "inferred" in bridge.note_en
    assert bridge.evidence == ("bridge_f",)
    # 前后都可审计：合并前两段原始迁移、合并后完整迁移都在记录里
    assert len(record.before["left"]) == 2 and len(record.before["right"]) == 2
    assert len(record.after) == 4
    assert record.after[2]["source"] == "inferred"
    assert left.merges[-1].merge_id == record.merge_id
    assert left.track_ids == ["trk_1", "trk_2", "trk_9"]
    assert record.source_tracks == ("trk_1", "trk_2", "trk_9")

    # 跨镜头合并：在合并置信上再乘跨镜系数 0.5（两条独立不确定性，不叠加成"更可信"）
    cross_left = _visible("ent_A", confidence=0.9, track="trk_x1")
    cross_right = _visible("ent_A", start=6.0, confidence=0.8, track="trk_x2")
    cross_record = cross_left.merge(cross_right, rule="跨镜头再识别", merge_score=0.8,
                                    evidence=["cross_f"], cross_shot=True)
    assert cross_record.confidence == round(min(0.9, 0.8) * 0.8 * CROSS_SHOT_FACTOR, 4) == 0.32
    assert cross_left.transitions[2].cross_shot is True

    later = _visible("ent_A", start=12.0, confidence=0.9, track="trk_3")
    second = left.merge(later, rule="再续一段", merge_score=0.6, evidence=["bridge2"])
    assert len(left.merges) == 2
    assert left.merges[0].rule == record.rule  # 历史不丢
    assert second.confidence == round(min(left.confidence, later.confidence) * 0.6, 4) == 0.54
    assert [item.state for item in left.transitions] == [
        "appearing", "visible", "reappeared", "visible", "reappeared", "visible"]


def test_merge_across_lost_is_explicit_and_inferred() -> None:
    left = _visible("ent_A")
    left.add("lost", t=3.0, confidence=0.9, evidence=["f3"])
    right = _visible("ent_A", start=10.0, confidence=0.8, track="trk_2")
    record = left.merge(right, rule="lost 后按外观再识别", merge_score=0.5,
                        evidence=["reid_f"])
    bridge = left.transitions[3]
    assert bridge.state == "reappeared" and bridge.source == "inferred"
    assert record.at == 10.0 and bridge.t == 10.0
    assert "推断续接" in bridge.note_zh
    assert [item.state for item in left.transitions] == [
        "appearing", "visible", "lost", "reappeared", "visible"]


def test_timeline_to_dict_is_json_ready() -> None:
    left = _visible("ent_A", confidence=0.9, track="trk_1")
    right = _visible("ent_A", start=6.0, confidence=0.8, track="trk_2")
    left.merge(right, rule="同一外观", merge_score=0.7, evidence=["bridge_f"])
    data = left.to_dict()
    assert set(data) == {"entity_id", "track_ids", "current_state", "confidence",
                         "span", "transitions", "merges"}
    assert data["entity_id"] == "ent_A" and data["current_state"] == "visible"
    assert data["span"] == {"t_start": 0.0, "t_end": 7.0}
    transition = data["transitions"][2]
    assert set(transition) == {"state", "t", "evidence", "confidence", "base_confidence",
                               "source", "cross_shot", "note_zh", "note_en"}
    assert data["merges"][0]["before"]["left"][0]["state"] == "appearing"
    assert json.loads(json.dumps(data, ensure_ascii=False))["merges"][0]["rule"] == "同一外观"
