"""三态裁决契约的单测（VSS 复核范式的平台化）。

覆盖：JSON / 裸 token / 文本回退 / 显式 null / 截断优先 / 垃圾输出 / 证据字段提取 /
自定义字段名 / 状态校验。核心断言只有一句——**"没复核"绝不能变成"否决"**。
"""

from __future__ import annotations

import pytest

from panoptes.agent.verdict import (
    CONFIRMED,
    REJECTED,
    UNREVIEWED,
    Verdict,
    parse_verdict,
)


def test_json_true_confirms():
    v = parse_verdict('{"present": true, "confidence": "high"}')
    assert v.state == CONFIRMED and v.confirmed is True and v.how == "json"


def test_json_false_rejects():
    v = parse_verdict('{"present": false}')
    assert v.state == REJECTED and v.confirmed is False


def test_json_null_is_unreviewed_not_rejected():
    v = parse_verdict('{"present": null, "negative_hit": "N4"}')
    assert v.state == UNREVIEWED
    assert v.confirmed is None is not False  # 关键：不是 False
    assert v.reason_code == "insufficient_evidence"
    assert v.reviewed is False


def test_truncated_wins_over_content():
    """半截 JSON 里出现过 "true"，也必须判未复核（宪法 V）。"""
    v = parse_verdict('{"present": true, "checks": {"P1": tr', truncated=True)
    assert v.state == UNREVIEWED and v.how == "truncated"


def test_bare_token_gate():
    assert parse_verdict("true").state == CONFIRMED
    assert parse_verdict("FALSE").state == REJECTED
    assert parse_verdict(" true ").how == "bare"


def test_json_survives_surrounding_prose():
    v = parse_verdict('判定结果：{"present": false} —— 见上')
    assert v.state == REJECTED and v.how == "json"


def test_substring_fallback_keeps_legacy_outputs():
    """模型把 JSON 写坏、只剩键值时仍要能读出来（旧版 1.0 输出）。"""
    v = parse_verdict('我的判断是 "present": false，因为轨道上没有车体')
    assert v.state == REJECTED and v.how == "substring"


def test_empty_and_garbage_are_unreviewed():
    for raw in ("", "   ", "我觉得有", "不太确定"):
        assert parse_verdict(raw).state == UNREVIEWED


def test_evidence_fields_are_extracted():
    raw = ('{"train_present": true, "checks": {"P1": true, "P2": false, "P3": true}, '
           '"negative_hit": null, "counterfactual": "不能，涂黑后车体消失", '
           '"quote": "灰白色车体横跨股道", "confidence": "medium"}')
    v = parse_verdict(raw, key="train_present")
    assert v.state == CONFIRMED
    assert v.checks == {"P1": True, "P2": False, "P3": True}
    assert v.negative_hit is None
    assert "涂黑后车体消失" in v.counterfactual
    assert v.quote == "灰白色车体横跨股道"
    assert v.confidence == "medium"
    assert v.to_dict()["confirmed"] is True


def test_custom_field_name():
    assert parse_verdict('{"is_hazard": true}', key="is_hazard").state == CONFIRMED
    assert parse_verdict('{"present": true}', key="is_hazard").state == UNREVIEWED


def test_reason_zh_is_human_readable():
    assert "未复核" in parse_verdict("garbage").reason_zh
    assert "确认" in parse_verdict('{"present": true}').reason_zh


def test_unknown_state_is_rejected_at_construction():
    with pytest.raises(ValueError):
        Verdict("maybe", "json")


# --- 记录层：多次尝试与一致性（FR-014） -------------------------------------
from panoptes.agent.verdict import VerdictRecord, tier_summary  # noqa: E402


def _v(state, **kw):
    from panoptes.agent.verdict import Verdict

    if state == "unreviewed":
        kw.setdefault("reason_code", "timeout")
    return Verdict(state, **kw)


def test_record_single():
    rec = VerdictRecord.from_attempts([_v("confirmed", quote="灰色车体")])
    assert rec.consistency == "single" and rec.final_state == "confirmed"
    assert rec.evidence_complete is True and rec.displayable is True


def test_record_consistent():
    rec = VerdictRecord.from_attempts([_v("confirmed", quote="a"), _v("confirmed", quote="b")])
    assert rec.consistency == "consistent" and rec.final_state == "confirmed"


def test_record_inconsistent_keeps_all_and_refuses_to_decide():
    rec = VerdictRecord.from_attempts([_v("confirmed", quote="a"), _v("rejected", quote="b")])
    assert rec.consistency == "inconsistent"
    assert rec.final_state is None  # 不替人决定
    assert rec.displayable is False
    assert len(rec.attempts) == 2


def test_record_without_quote_is_not_displayable():
    rec = VerdictRecord.from_attempts([_v("confirmed")])
    assert rec.evidence_complete is False and rec.displayable is False


def test_tier_summary_separates_gate_and_verdict():
    gate = parse_verdict("true", tier="gate")
    verdict = parse_verdict('{"present": true, "checks": {"P1": true}, '
                            '"quote": "一句比较长的可见特征描述"}', tier="verdict")
    summary = tier_summary([gate, gate, verdict])
    assert summary["gate"]["count"] == 2
    assert summary["verdict"]["count"] == 1
    assert summary["gate"]["avg_chars"] < summary["verdict"]["avg_chars"]


def test_record_roundtrip_keeps_original_verdict():
    """FR-012：历史记录按当时内容读回，不按当前判据重算。"""
    from panoptes.agent.verdict import Verdict

    original = parse_verdict(
        '{"train_present": false, "checks": {"P1": false}, "negative_hit": "N3",'
        ' "quote": "汽车停在道口"}',
        key="train_present", time_span=(11.5, 19.0))
    restored = Verdict.from_dict(original.to_dict())
    assert restored.state == original.state
    assert restored.checks == original.checks
    assert restored.negative_hit == "N3"
    assert restored.time_span == (11.5, 19.0)
