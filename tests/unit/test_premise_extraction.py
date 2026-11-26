"""T051/T055：预设抽取、映射与否定规划（空覆盖不得否定）。"""

from __future__ import annotations

from panoptes.agent.reasoning import premise


def test_extracts_occurrence_and_count_presuppositions() -> None:
    items = premise.extract("警察开了几枪？")
    kinds = {item.kind for item in items}
    assert {"count", "occurrence"} <= kinds
    assert all(item.negated is False for item in items)


def test_extracts_negated_premise() -> None:
    items = premise.extract("是不是没有发生碰撞？")
    assert items
    assert any(item.negated for item in items)


def test_extracts_causal_presupposition() -> None:
    items = premise.extract("为什么会追尾？")
    assert any(item.kind == "occurrence" for item in items)
    assert any("occurred" in item.implied for item in items)


def test_pack_mapping_prefers_declared_events() -> None:
    items = premise.map_to_pack(
        premise.extract("这里发生了碰撞吗？"), ["碰撞", "collision", "near_miss"])
    assert any(item.pack_event_id == "碰撞" for item in items)


def test_pack_mapping_without_match_stays_unknown() -> None:
    items = premise.map_to_pack(
        premise.extract("警察开了几枪？"), ["collision", "near_miss"])
    assert all(item.supported is not False for item in items)


def test_empty_coverage_cannot_refute() -> None:
    plan = premise.plan_refutation(
        premise.extract("开了几枪？"), coverage_sufficient=False)
    assert plan.status == "insufficient"
    assert "覆盖不足" in plan.reason_zh


def test_full_coverage_without_counter_evidence_can_refute() -> None:
    plan = premise.plan_refutation(
        premise.extract("开了几枪？"), coverage_sufficient=True)
    assert plan.status == "refuted"
    assert plan.coverage_required is True


def test_counter_evidence_is_preserved() -> None:
    plan = premise.plan_refutation(
        premise.extract("开了几枪？"), coverage_sufficient=True,
        counter_evidence_ids=["obs_abc"])
    assert plan.status == "refuted"
    assert plan.counter_evidence_ids == ["obs_abc"]


def test_insistence_records_disagreement_without_agreeing() -> None:
    state = premise.note_disagreement(None, "可是明明开了三枪")
    assert state["repeat_correction"] is True
    again = premise.note_disagreement(state, "就是开了")
    assert len(again["premise_disagreements"]) == 2
    assert "不改变结论" in again["note"]["zh"]
