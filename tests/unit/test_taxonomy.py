"""报告结论分类：必须写清事故形态与当事方，而不是只写“P3 险情”。"""

from __future__ import annotations

from panoptes.models.event import (
    ConfirmationState,
    Event,
    EventLabel,
    EventType,
    Severity,
)
from panoptes.models.evidence import Entity, Evidence, Measurement, MeasurementVerdict
from panoptes.scenario import loader
from panoptes.scenario.taxonomy import classify_event


def _event(
    type_, label, name_zh, name_en, rationale, *,
    state=ConfirmationState.SUSPECTED,
    verdict=MeasurementVerdict.NEAR_MISS,
    entities=None,
    pair_labels=None,
    track_motion=None,
    impact_kind="",
) -> Event:
    measurement = None
    if state is ConfirmationState.CONFIRMED or pair_labels or track_motion or impact_kind:
        measurement = Measurement(
            method="pixel_scan",
            verdict=verdict,
            pair_labels=list(pair_labels or []),
            track_motion=list(track_motion or []),
            impact_kind=impact_kind,
        )
    return Event(
        event_id="evt_001", video_id="v", type=type_, severity=Severity.LOW,
        label=label, t_start=0.0, t_end=1.0,
        name_zh=name_zh, name_en=name_en,
        guidance_zh="建议人工复核", guidance_en="Request human review",
        rationale=rationale, state=state, entities=entities or [],
        evidence=Evidence(measurement=measurement) if measurement else Evidence(),
    )


def _category(event: Event) -> str:
    return classify_event(event, loader.load("traffic"))[0]


def test_rear_end_collision_is_named_by_form_and_parties():
    got = _category(_event(
        EventType.COLLISION, EventLabel.EVENT, "碰撞", "Collision",
        "前方银色MPV与右侧白色面包车发生追尾碰撞",
    ))
    assert got.startswith("疑似道路交通事故")
    assert "机动车—机动车" in got
    assert "追尾" in got
    assert "险情" not in got
    assert "P3" not in got


def test_confirmed_collision_uses_accident_prefix_without_suspected():
    got = _category(_event(
        EventType.COLLISION, EventLabel.EVENT, "碰撞", "Collision",
        "前方车辆追尾碰撞",
        state=ConfirmationState.CONFIRMED,
        verdict=MeasurementVerdict.COLLISION,
    ))
    assert got.startswith("道路交通事故 · ")
    assert "追尾" in got
    assert "疑似" not in got


def test_near_miss_is_risk_not_confirmed_accident():
    got = _category(_event(
        EventType.NEAR_MISS, EventLabel.NEAR_MISS, "险情", "Near miss",
        "电动车骑手从左侧切入，与MPV间距急剧缩小，最终贴近并停顿",
    ))
    assert got.startswith("道路交通事故风险")
    assert "机动车—非机动车" in got
    assert "未接触" in got
    assert "已确认" not in got


def test_confirmed_near_miss_is_a_confirmed_hazard_without_contact():
    got = _category(_event(
        EventType.NEAR_MISS, EventLabel.NEAR_MISS, "险情", "Near miss",
        "电动车骑手从左侧切入，与MPV间距急剧缩小，最终贴近并停顿，未发生接触",
        state=ConfirmationState.CONFIRMED,
    ))
    assert got.startswith("已确认险情 · ")
    assert "机动车—非机动车" in got
    assert "未接触" in got
    assert "疑似" not in got
    assert "道路交通事故 ·" not in got


def test_category_names_the_concrete_actors():
    got = _category(_event(
        EventType.NEAR_MISS, EventLabel.NEAR_MISS, "险情", "Near miss",
        "电动车骑手从左侧切入，与MPV间距急剧缩小，最终贴近并停顿，未发生接触",
        state=ConfirmationState.CONFIRMED,
        entities=[
            Entity(role="非机动车", desc="画面左侧穿反光背心的电动车骑手"),
            Entity(role="前方车辆", desc="画面中央偏左的银色MPV"),
            Entity(role="右侧车辆", desc="画面右侧的绿色大型客车"),
        ],
    ))
    assert "电动车骑手" in got
    assert "银色MPV" in got
    assert "绿色大型客车" not in got, "第二位应选当事车辆，而不是同框的无关车辆"


def test_pedestrian_collision_names_party():
    got = _category(_event(
        EventType.COLLISION, EventLabel.EVENT, "碰撞", "Collision",
        "车辆撞到横穿马路的行人",
    ))
    assert "机动车—行人" in got
    assert "碰撞" in got


def test_named_hazard_uses_event_name():
    got = _category(_event(
        EventType.NEAR_MISS, EventLabel.NEAR_MISS, "逆行", "Wrong-way driving",
        "车辆逆主车流方向行驶，持续逼近对向车辆",
    ))
    assert got == "道路交通事故风险 · 逆行；未接触"


def test_negated_contact_does_not_create_accident():
    got = _category(_event(
        EventType.NEAR_MISS, EventLabel.NEAR_MISS, "险情", "Near miss",
        "未发生碰撞，仅间距缩小",
    ))
    assert got.startswith("道路交通事故风险")
    assert "疑似" not in got


def test_measured_car_pair_outranks_bystander_pedestrian_text():
    """jilin 回归：两车碰撞 + 画面里旁观行人，不得写成机动车—行人碰撞。"""
    got = _category(_event(
        EventType.COLLISION, EventLabel.EVENT, "碰撞", "Collision",
        "白色MPV与路边停放的灰色轿车发生碰撞；画面右侧一名行人正常行走。",
        state=ConfirmationState.CONFIRMED,
        verdict=MeasurementVerdict.COLLISION,
        pair_labels=["car", "car"],
        track_motion=["moving", "stationary"],
        entities=[
            Entity(role="车辆", desc="画面中央偏右的白色MPV"),
            Entity(role="车辆", desc="画面左侧停放的灰色轿车"),
            Entity(role="行人", desc="画面右侧穿米色外套的行人"),
        ],
    ))
    assert "机动车—机动车" in got
    assert "机动车—行人" not in got
    assert "行驶车辆 × 静止/停放车辆" in got
    assert "白色MPV" in got and "灰色轿车" in got
    assert "行人" not in got, "旁观行人不得进入当事方描述"


def test_vehicle_pedestrian_pair_keeps_pedestrian_party_without_motion_phrase():
    got = _category(_event(
        EventType.COLLISION, EventLabel.EVENT, "碰撞", "Collision",
        "行驶车辆撞上横穿马路的行人",
        state=ConfirmationState.CONFIRMED,
        verdict=MeasurementVerdict.COLLISION,
        pair_labels=["car", "person"],
        track_motion=["moving", "stationary"],
        entities=[
            Entity(role="车辆", desc="画面中央的白色轿车"),
            Entity(role="行人", desc="画面右侧穿米色外套的行人"),
        ],
    ))
    assert "机动车—行人" in got
    assert "行驶车辆 × 静止/停放车辆" not in got


def test_unknown_measured_pair_writes_pending_instead_of_text_guess():
    event = _event(
        EventType.COLLISION, EventLabel.EVENT, "碰撞", "Collision",
        "车辆撞到横穿马路的行人",
        state=ConfirmationState.CONFIRMED,
        verdict=MeasurementVerdict.COLLISION,
        pair_labels=["car", "unknown"],
        track_motion=["moving", "unknown"],
        entities=[Entity(role="行人", desc="画面右侧穿米色外套的行人")],
    )
    zh, en, code = classify_event(event, loader.load("traffic"))
    assert "当事方待定" in zh
    assert "机动车—行人" not in zh
    assert "行人" not in zh, "类别未知时不得按文本/实体猜当事方"
    assert "party pending" in en
    assert code.endswith(":unknown")


def test_deterministic_barrier_impact_names_fixed_object_without_text_keywords():
    event = _event(
        EventType.COLLISION, EventLabel.EVENT, "事件", "Event",
        "轨迹运动学显示车辆高速行驶中航向突变并大幅横移",
        state=ConfirmationState.CONFIRMED,
        verdict=MeasurementVerdict.COLLISION,
        impact_kind="barrier",
    )
    zh, en, code = classify_event(event, loader.load("traffic"))
    assert "固定物" in zh
    assert "fixed object" in en
    assert "fixed_object" in code


def test_deterministic_rollover_names_single_party_rollover():
    event = _event(
        EventType.COLLISION, EventLabel.EVENT, "事件", "Event",
        "轨迹运动学显示车辆姿态翻转并停止",
        state=ConfirmationState.CONFIRMED,
        verdict=MeasurementVerdict.COLLISION,
        impact_kind="rollover",
    )
    zh, en, code = classify_event(event, loader.load("traffic"))
    assert "翻车" in zh
    assert "rollover" in en
    assert "single" in code


def test_deterministic_rear_end_names_rear_end_collision():
    event = _event(
        EventType.COLLISION, EventLabel.EVENT, "事件", "Event",
        "两车间隙持续贴零",
        state=ConfirmationState.CONFIRMED,
        verdict=MeasurementVerdict.COLLISION,
        impact_kind="rear_end",
        pair_labels=["truck", "car"],
        track_motion=["moving", "moving"],
    )
    zh, en, code = classify_event(event, loader.load("traffic"))
    assert "追尾" in zh
    assert "rear-end" in en
