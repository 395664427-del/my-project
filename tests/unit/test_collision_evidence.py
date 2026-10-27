"""碰撞证据归集：模型说“撞了/气囊/引擎盖遮挡”时，不能被 P4 的 near_miss 吞掉。"""

from __future__ import annotations

from types import SimpleNamespace

from panoptes.models.candidate import Candidate, CandidateSource
from panoptes.models.evidence import Measurement, MeasurementVerdict
from panoptes.pipeline.collision_evidence import assess_collision, supports_collision
from panoptes.pipeline.p4_measure import MeasureOutcome
from panoptes.pipeline.orchestrator import _infer_type_id


def test_explicit_collision_is_contact_but_not_strong_consequence():
    ev = assess_collision(["右侧白车突然向左变道，与本车发生碰撞。"])
    assert ev.contact is True
    assert ev.strong is False
    assert ev.sources == 1


def test_negated_collision_and_risk_wording_are_not_contact():
    assert assess_collision(["未发生碰撞，仅间距缩小。"]).contact is False
    assert assess_collision(["两车有碰撞风险，但未接触。"]).contact is False
    assert assess_collision(["无碰撞，车辆正常行驶。"]).contact is False


def test_airbag_and_hood_covering_are_strong_consequences():
    ev = assess_collision([
        "约21.3秒起，自车引擎盖突然被大面积白色物体（疑似安全气囊）覆盖，"
        "车速从104km/h骤降至0km/h，车辆最终停止。"
    ])
    assert ev.strong is True
    assert ev.stopped is True


def test_body_occluding_the_camera_is_a_strong_contact_clue():
    ev = assess_collision(["右侧紫色车辆突然向左变道挤压本车，画面被其车身遮挡。"])
    assert ev.strong is True


def test_single_contact_source_without_l4_support_is_not_enough():
    ev = assess_collision(["与本车发生碰撞。"])
    assert supports_collision(ev, impact=False, gap_zero=False)[0] is False


def test_multiple_contact_sources_can_promote_without_impact():
    ev = assess_collision([
        "右侧白车突然向左变道，与本车发生碰撞。",
        "右侧白车突然向左变道，发生碰撞。",
    ])
    assert supports_collision(ev, impact=False, gap_zero=False)[0] is True


def test_infer_type_promotes_near_miss_with_strong_consequence():
    outcome = MeasureOutcome(
        candidate=Candidate(t_start=17.7, t_end=24.7, source=CandidateSource.MODEL_SWEEP),
        measurement=Measurement(
            method="template_match", verdict=MeasurementVerdict.NEAR_MISS,
            impact_detected=True, gap_px_end=100.8,
        ),
    )
    ev = assess_collision([
        "前方货车尾部间距急剧缩小，引擎盖被白色物体覆盖，安全气囊弹出，车辆最终停止。"
    ])
    assert _infer_type_id(outcome.candidate, outcome, None, ev) == "collision"


def test_infer_type_promotes_normal_measurement_with_two_contact_sources():
    outcome = MeasureOutcome(
        candidate=Candidate(t_start=0.0, t_end=10.0, source=CandidateSource.MODEL_SWEEP),
        measurement=Measurement(
            method="template_match", verdict=MeasurementVerdict.NORMAL,
            impact_detected=False, gap_px_end=182.1,
        ),
    )
    ev = assess_collision([
        "右侧白车突然向左变道，与本车发生碰撞。",
        "右侧白车突然向左变道，发生碰撞。",
    ])
    cont = SimpleNamespace(verdict="near_miss", parse_failed=False)
    assert _infer_type_id(outcome.candidate, outcome, cont, ev) == "collision"


def test_infer_type_keeps_near_miss_when_evidence_is_weak():
    outcome = MeasureOutcome(
        candidate=Candidate(t_start=0.0, t_end=4.5, source=CandidateSource.MODEL_SWEEP),
        measurement=Measurement(
            method="template_match", verdict=MeasurementVerdict.NEAR_MISS,
            impact_detected=False, gap_px_end=150.0,
        ),
    )
    ev = assess_collision(["电动车骑手从左侧切入，贴近后停顿，未发生接触。"])
    assert _infer_type_id(outcome.candidate, outcome, None, ev) == "near_miss"


def test_no_measurement_contact_only_stays_near_miss_but_strong_consequence_promotes():
    cand = Candidate(t_start=0.0, t_end=5.0, source=CandidateSource.MODEL_SWEEP)
    cont = SimpleNamespace(verdict="contact", parse_failed=False)
    contact_only = assess_collision(["与本车发生碰撞。"])
    assert _infer_type_id(cand, None, cont, contact_only) == "near_miss"
    strong = assess_collision(["安全气囊弹出，引擎盖被覆盖，车速降至0。"])
    assert _infer_type_id(cand, None, cont, strong) == "collision"
