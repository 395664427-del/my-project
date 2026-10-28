"""报告必须给出明确结论：是哪类事件、是否确认、哪些类型未检出。"""

from __future__ import annotations

from panoptes.models.budget import BudgetLedger
from panoptes.models.event import Event
from panoptes.models.profile import AnalysisPlan, VideoProfile
from panoptes.models.report import Report, ReportEventType
from panoptes.pipeline.p6_report import render_html, render_markdown
from panoptes.pipeline.report_narrative import explicit_conclusion


def _event(
    *,
    event_id: str = "evt_001",
    type_: str = "near_miss",
    label: str = "near_miss",
    name_zh: str = "险情",
    name_en: str = "Near miss",
    state: str = "suspected",
    verdict: str = "near_miss",
    quote: str = "模型原话",
) -> Event:
    return Event.model_validate({
        "event_id": event_id,
        "video_id": "v1",
        "type": type_,
        "severity": "low",
        "label": label,
        "t_start": 1.0,
        "t_end": 2.0,
        "confidence": 0.9,
        "state": state,
        "name_zh": name_zh,
        "name_en": name_en,
        "guidance_zh": "建议人工复核。",
        "guidance_en": "Recommend human review.",
        "evidence": {
            "frames": ["frames/f_0001_00s.jpg"],
            "measurement": {"method": "template_match", "verdict": verdict},
            "model_quotes": [quote],
        },
    })


def _report(events: list[Event], checked: list[tuple[str, str, str, str]]) -> Report:
    return Report(
        lang="zh",
        profile=VideoProfile(
            video_id="v1", path="v1.mp4", n_frames=50, fps=10.0, width=640, height=360
        ),
        plan=AnalysisPlan(window_s=5.0, stride_s=2.0, fps=10, width=640),
        events=events,
        ledger=BudgetLedger(
            video_duration_s=5.0,
            max_calls_per_minute=30,
            max_input_tokens_per_minute=600000,
        ),
        checked_event_types=[
            ReportEventType(id=i, name_zh=zh, name_en=en, label=label)
            for i, zh, en, label in checked
        ],
    )


TRAFFIC_CHECKS = [
    ("collision", "碰撞", "Collision", "event"),
    ("scratch", "刮蹭", "Scratch", "event"),
    ("near_miss", "险情", "Near miss", "near_miss"),
    ("abnormal_stop", "异常停车", "Abnormal stop", "event"),
    ("illegal_parking", "违停", "Illegal parking", "event"),
    ("wrong_way", "逆行", "Wrong-way driving", "near_miss"),
    ("debris_spill", "抛洒物", "Spilled cargo", "near_miss"),
    ("road_obstacle", "路面障碍", "Road obstacle", "near_miss"),
]


def test_near_miss_says_what_happened_without_repeating_no_collision():
    report = _report([_event()], TRAFFIC_CHECKS)
    zh = explicit_conclusion(report, "zh")
    assert zh["headline"] == "险情 1 起（无接触危险行为）"
    assert zh["state"] == "疑似"
    assert "碰撞" in zh["not_detected"]
    assert "异常停车" in zh["not_detected"]
    assert "逆行" in zh["not_detected"]
    assert "抛洒物" in zh["not_detected"]
    assert "险情" not in zh["not_detected"]
    assert "未确认车辆碰撞" not in zh["headline"]

    en = explicit_conclusion(report, "en")
    assert "Near miss" in en["headline"]
    assert "No vehicle collision confirmed" not in en["headline"]


def test_confirmed_near_miss_state_is_confirmed_not_suspected():
    report = _report(
        [_event(state="confirmed", verdict="near_miss")],
        TRAFFIC_CHECKS,
    )
    zh = explicit_conclusion(report, "zh")
    assert zh["state"] == "已确认"
    assert "险情 1 起" in zh["headline"]


def test_specific_hazard_type_is_the_conclusion_without_collision_noise():
    report = _report(
        [_event(type_="near_miss", name_zh="逆行", name_en="Wrong-way driving")],
        [("wrong_way", "逆行", "Wrong-way driving", "near_miss")],
    )
    zh = explicit_conclusion(report, "zh")
    assert zh["headline"] == "疑似逆行 1 起"
    assert zh["scope"] == "逆行"
    assert "未确认车辆碰撞" not in zh["headline"]


def test_category_replaces_generic_near_miss_with_specific_accident_type():
    event = _event()
    event.category_zh = "道路交通事故风险 · 机动车—机动车碰撞（追尾）；未接触"
    event.category_en = (
        "Road traffic accident risk · motor vehicle–motor vehicle rear-end collision; no contact"
    )
    report = _report([event], TRAFFIC_CHECKS)

    zh = explicit_conclusion(report, "zh")
    assert "机动车—机动车" in zh["headline"]
    assert "追尾" in zh["headline"]
    assert "险情 1 起" not in zh["headline"]


def test_html_conclusion_is_highlighted():
    html = render_html(
        "> **明确结论：疑似道路交通事故 · 机动车—机动车碰撞（追尾）**", lang="zh"
    )
    assert '<blockquote class="conclusion">' in html
    assert "<strong>" in html
    assert "blockquote.conclusion" in html


def test_no_event_is_a_negative_conclusion_with_scope():
    report = _report([], TRAFFIC_CHECKS)
    zh = explicit_conclusion(report, "zh")
    assert zh["headline"] == "未发现达到阈值的事件或险情；未检出不等于安全"
    assert zh["state"] == "未检出"
    assert zh["not_detected"] == "碰撞、刮蹭、险情、异常停车、违停、逆行、抛洒物、路面障碍"


def test_model_contact_clue_without_l4_is_suspected_collision():
    """模型说追尾、但 L4 未收口：结论不能只写“未确认碰撞”而丢掉接触线索。"""
    report = _report([_event(quote="后方车辆追尾前车，但测量未确认接触。")], TRAFFIC_CHECKS)
    zh = explicit_conclusion(report, "zh")
    assert zh["headline"] == "疑似车辆碰撞（L4 定量测量未收口）；险情 1 起（无接触危险行为）"
    assert zh["state"] == "疑似"
    assert "碰撞" not in zh["not_detected"], "疑似碰撞不能再同时写进“未检出”"


def test_report_says_near_miss_has_no_contact_and_flags_unbound_measure_targets():
    report = _report([_event(state="confirmed", verdict="near_miss")], TRAFFIC_CHECKS)
    md = render_markdown(report, lang="zh")
    assert "险情级（未接触）" in md
    assert "未确认接触" not in md
    assert "测量对象" in md
    assert "未绑定到事件当事人" in md


def test_confirmed_collision_leads_suspected_collision():
    suspected = _event(
        event_id="evt_001", type_="collision", label="event",
        name_zh="碰撞", name_en="Collision", state="suspected", verdict="near_miss",
    )
    suspected.category_zh = "疑似道路交通事故 · 车辆碰撞（形态待定）；待 L4 定量确认"
    confirmed = _event(
        event_id="evt_002", type_="collision", label="event",
        name_zh="碰撞", name_en="Collision", state="confirmed", verdict="collision",
    )
    confirmed.category_zh = "道路交通事故 · 机动车—机动车碰撞（追尾）"
    report = _report([suspected, confirmed], TRAFFIC_CHECKS)
    zh = explicit_conclusion(report, "zh")
    assert zh["headline"].startswith("道路交通事故")


def test_collision_leads_the_conclusion_before_earlier_near_miss():
    near = _event(event_id="evt_001", state="confirmed", verdict="near_miss")
    near.category_zh = "已确认险情 · 机动车—机动车近距冲突；未接触"
    near.category_en = "Confirmed near miss · motor vehicle–motor vehicle near conflict; no contact"
    collision = _event(
        event_id="evt_002", type_="collision", label="event",
        name_zh="碰撞", name_en="Collision", state="suspected", verdict="near_miss",
        quote="车辆追尾前车，气囊弹出，车速降至0。",
    )
    collision.category_zh = "疑似道路交通事故 · 车辆碰撞（形态待定）；待 L4 定量确认"
    collision.category_en = (
        "Suspected road traffic accident · vehicle collision (form undetermined); "
        "pending L4 quantitative confirmation"
    )
    report = _report([near, collision], TRAFFIC_CHECKS)
    zh = explicit_conclusion(report, "zh")
    assert zh["headline"].startswith("疑似道路交通事故")
    assert "已确认险情" in zh["headline"]


def test_confirmed_collision_is_stated_as_confirmed():
    report = _report(
        [_event(
            type_="collision", label="event", name_zh="碰撞", name_en="Collision",
            state="confirmed", verdict="collision",
        )],
        TRAFFIC_CHECKS,
    )
    zh = explicit_conclusion(report, "zh")
    assert zh["headline"] == "已确认碰撞 1 起"
    assert zh["state"] == "已确认"
    assert "碰撞" not in zh["not_detected"]
