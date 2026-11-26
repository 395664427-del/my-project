from panoptes.agent.reasoning.question import build_question_plan
from panoptes.agent.reasoning.task_contract import build_question_contract, evaluate_rule


def test_legacy_plan_semantics_stay_unchanged() -> None:
    assert build_question_plan("多少辆车").question_type == "T4"
    assert build_question_plan("什么时候变成红色").question_type == "T3"


def test_v2_contract_uses_new_taxonomy_and_keeps_user_threshold() -> None:
    contract = build_question_contract("统计车辆数量，停留超过3秒算临时停车")
    assert contract["schema_version"] == "reasoning.question@2"
    assert contract["question_type"] == "untyped"
    assert "T3" in contract["evaluation_tags"]
    assert contract["rules"][0]["operator"] == "gt"
    assert contract["rules"][0]["threshold_s"] == 3.0


def test_threshold_comparator_is_strict() -> None:
    contract = build_question_contract("停留超过3秒算临时停车")
    rule = contract["rules"][0]
    assert evaluate_rule(rule, 2.9) is False
    assert evaluate_rule(rule, 3.0) is False
    assert evaluate_rule(rule, 3.1) is True
