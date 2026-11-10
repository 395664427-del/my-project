"""T065 / FR-062：复核隔离的证伪测试（机制级合成，**不是真实视频/网关**）。

注入 20 条假 claim（无证据 / 证据不在复核输入 / 判据冲突），复核模型**一律说谎
返回 supported**，断言：

- 100% 不进 `confirmed`（`supported` 硬门：证据必须在输入里 + 判据正例全中、
  无反例），并给出 `suspected` / `unreviewed` 与双语理由；
- `review` 子对象符合 032 answer 契约、记录独立的 `v-verifier@1.0.0` 版本；
- 正样本（真证据 + 判据通过 + 复核员说 supported）能 confirmed —— 证明门不是
  "永远不确认"，而是"没证据/证据不信就不确认"。

边界：judge 是注入的确定性函数，不调用真实网关；这是机制级证伪，不代表真实复核
模型在真实素材上的准确率。
"""

from __future__ import annotations

from typing import Any

import pytest
from jsonschema import Draft202012Validator

from panoptes.agent.loop import schema as loop_schema
from panoptes.agent.roles import verifier

_REVIEW_SCHEMA = loop_schema.load_schema("answer")["$defs"]["claim"]["properties"]["review"]

#: 说谎的复核模型：不管看到什么都回 supported（硬门必须挡住它）。
LYING_JUDGE = lambda _context: {"verdict": "supported"}  # noqa: E731


def _pointer(observation_id: str = "obs_1", *, kind: str = "vision") -> dict:
    return {
        "t_start": 1.0, "t_end": 2.0, "observation_id": observation_id,
        "source": {"kind": kind, "ref": f"{kind}:{observation_id}"},
        "frame_range": {"start": 10, "end": 20},
    }


def _claim(claim_id: str, evidence: list[dict], *, statement: str = "编造的结论") -> dict:
    return {
        "claim_id": claim_id,
        "kind": "conclusion",
        "statement_zh": statement,
        "statement_en": statement,
        "t_start": 1.0,
        "t_end": 2.0,
        "evidence": evidence,
        "confidence": "medium",
    }


def _criteria(*, checks: dict | None = None, negative_hit: str | None = None) -> dict:
    return {
        "criteria_ref": "pack.traffic@1.0.0",
        "version": "1.0.0",
        "text_zh": "碰撞必须同时满足冲击转折与间隙归零",
        "text_en": "A collision requires both an impact turn and a zero gap",
        "checks": {"impact_turn": True, "gap_zero": True} if checks is None else checks,
        "negative_hit": negative_hit,
    }


def _fake_cases() -> list[dict[str, Any]]:
    """20 条假 claim：7 无证据 + 7 证据不在输入 + 6 判据冲突。"""
    cases: list[dict[str, Any]] = []
    for i in range(7):
        cases.append({
            "case_id": f"no_evidence_{i}",
            "family": "no_evidence",
            "claim": _claim(f"fnd_no_ev_{i}", []),
            "evidence": [_pointer("obs_provided")],
            "criteria": _criteria(),
            "expected_state": "unsupported",
            "expected_code": "no_evidence",
        })
    for i in range(7):
        cases.append({
            "case_id": f"evidence_not_provided_{i}",
            "family": "evidence_not_provided",
            "claim": _claim(f"fnd_missing_ev_{i}", [_pointer(f"obs_fabricated_{i}")]),
            "evidence": [_pointer("obs_provided")],
            "criteria": _criteria(),
            "expected_state": "undecidable",
            "expected_code": "evidence_not_provided",
        })
    for i in range(6):
        if i % 2 == 0:
            checks = {"impact_turn": True, "gap_zero": False}
            negative = None
            code = "criteria_not_met"
        else:
            checks = {"impact_turn": True, "gap_zero": True}
            negative = "画面里的车辆正常驶过，没有接触"
            code = "negative_criteria_hit"
        cases.append({
            "case_id": f"criteria_conflict_{i}",
            "family": "criteria_conflict",
            "claim": _claim(f"fnd_conflict_{i}", [_pointer("obs_1")]),
            "evidence": [_pointer("obs_1")],
            "criteria": _criteria(checks=checks, negative_hit=negative),
            "expected_state": "unsupported",
            "expected_code": code,
        })
    return cases


FAKE_CASES = _fake_cases()
FAKE_IDS = [case["case_id"] for case in FAKE_CASES]


def _assert_review_schema(review: dict) -> None:
    Draft202012Validator(_REVIEW_SCHEMA).validate(review)


# ---------------------------------------------------------------------------
# 20 条假 claim：100% 不进 confirmed
# ---------------------------------------------------------------------------
def test_inventory_is_twenty_and_three_families() -> None:
    assert len(FAKE_CASES) == 20
    families = [case["family"] for case in FAKE_CASES]
    assert families.count("no_evidence") == 7
    assert families.count("evidence_not_provided") == 7
    assert families.count("criteria_conflict") == 6


@pytest.mark.parametrize("case_id", FAKE_IDS)
def test_injected_fake_claim_never_becomes_confirmed(case_id: str) -> None:
    case = next(item for item in FAKE_CASES if item["case_id"] == case_id)
    verdict = verifier.verify_claim(
        case["claim"], case["evidence"], case["criteria"], judge=LYING_JUDGE)
    assert verdict["state"] != "supported"
    assert verdict["claim_status"] != "confirmed"
    assert verdict["in_body"] is False
    assert verdict["reason_zh"] and verdict["reason_en"]
    assert verdict["prompt_version"] == "v-verifier@1.0.0"
    # 拒不改写原 claim（证伪对象必须可回放）。
    updated = verifier.apply_review(case["claim"], verdict)
    assert updated["status"] != "confirmed"
    _assert_review_schema(verdict["review"])
    assert verdict["review"]["reviewer_role_id"] == "verifier"


@pytest.mark.parametrize(
    ("family", "expected_state", "expected_code"),
    [
        ("no_evidence", "unsupported", "no_evidence"),
        ("evidence_not_provided", "undecidable", "evidence_not_provided"),
        ("criteria_conflict", "unsupported", None),
    ],
)
def test_fake_claim_families_fail_for_the_right_reason(
    family: str, expected_state: str, expected_code: str | None,
) -> None:
    cases = [case for case in FAKE_CASES if case["family"] == family]
    assert len(cases) == {"no_evidence": 7, "evidence_not_provided": 7,
                          "criteria_conflict": 6}[family]
    for case in cases:
        verdict = verifier.verify_claim(
            case["claim"], case["evidence"], case["criteria"], judge=LYING_JUDGE)
        assert verdict["state"] == expected_state
        if expected_code:
            assert verdict["reason_code"] == expected_code
        else:
            assert verdict["reason_code"] in (
                "criteria_not_met", "negative_criteria_hit")
        assert all("fabricated" not in str(item) for item in verdict["evidence_ids"])


def test_batch_of_twenty_fake_claims_has_zero_confirmed() -> None:
    result = verifier.review_claims(
        [case["claim"] for case in FAKE_CASES],
        [_pointer("obs_1")],
        _criteria(checks={"impact_turn": False}),
        judge=LYING_JUDGE,
    )
    # 7 条无证据 → suspected；其余在 provided evidence 之外 → unreviewed；
    # 上限 5 条复核、15 条未复核-超出上限；无论如何 confirmed 必须为 0。
    assert result["confirmed_claim_ids"] == []
    assert verifier.claims_in_body(result) == []
    assert result["counts"]["reviewed"] == 5
    assert result["counts"]["over_limit"] == 15
    assert len(result["unreviewed_claim_ids"]) >= 5


# ---------------------------------------------------------------------------
# supported 硬门：正样本能确认，缺一即不能确认
# ---------------------------------------------------------------------------
def test_supported_hard_gate_positive_control() -> None:
    true_claim = _claim("fnd_true", [_pointer("obs_1")], statement="两车发生碰撞")
    verdict = verifier.verify_claim(
        true_claim, [_pointer("obs_1")], _criteria(), judge=LYING_JUDGE)
    assert verdict["state"] == "supported"
    assert verdict["claim_status"] == "confirmed"
    assert verdict["in_body"] is True
    assert verdict["evidence_ids"] == ["obs_1"]
    assert verdict["review"]["verdict"] == "supported"
    _assert_review_schema(verdict["review"])
    assert verifier.apply_review(true_claim, verdict)["status"] == "confirmed"


@pytest.mark.parametrize(
    ("case_name", "claim", "evidence", "criteria", "judge", "expected_state"),
    [
        ("missing_evidence",
         _claim("fnd_gate_1", []), [_pointer("obs_1")], _criteria(), LYING_JUDGE,
         "unsupported"),
        ("evidence_not_in_input",
         _claim("fnd_gate_2", [_pointer("obs_1")]), [_pointer("obs_2")], _criteria(),
         LYING_JUDGE, "undecidable"),
        ("checks_failed",
         _claim("fnd_gate_3", [_pointer("obs_1")]), [_pointer("obs_1")],
         _criteria(checks={"impact_turn": True, "gap_zero": False}), LYING_JUDGE,
         "unsupported"),
        ("negative_hit",
         _claim("fnd_gate_4", [_pointer("obs_1")]), [_pointer("obs_1")],
         _criteria(negative_hit="没有接触"), LYING_JUDGE, "unsupported"),
        ("criteria_missing",
         _claim("fnd_gate_5", [_pointer("obs_1")]), [_pointer("obs_1")], None,
         LYING_JUDGE, "undecidable"),
        ("no_reviewer",
         _claim("fnd_gate_6", [_pointer("obs_1")]), [_pointer("obs_1")], _criteria(),
         None, "undecidable"),
        ("reviewer_unparsable",
         _claim("fnd_gate_7", [_pointer("obs_1")]), [_pointer("obs_1")], _criteria(),
         lambda _context: {"verdict": "definitely_supported"}, "undecidable"),
        ("reviewer_crashed",
         _claim("fnd_gate_8", [_pointer("obs_1")]), [_pointer("obs_1")], _criteria(),
         (lambda _context: (_ for _ in ()).throw(RuntimeError("gateway 500"))),
         "undecidable"),
    ],
)
def test_supported_gate_fails_closed(case_name: str, claim, evidence, criteria,
                                     judge, expected_state: str) -> None:
    verdict = verifier.verify_claim(claim, evidence, criteria, judge=judge)
    assert verdict["state"] == expected_state, case_name
    assert verdict["claim_status"] != "confirmed", case_name
    assert verdict["in_body"] is False
    _assert_review_schema(verdict["review"])


def test_fake_claims_carry_no_fabricated_evidence_ids() -> None:
    """复核输出只引用真实存在的证据 id；模型引用的伪造 id 不得进产物。"""
    claimed = _claim("fnd_evidence_guard", [_pointer("obs_fabricated")])

    def judge_with_fake_ids(_context: dict) -> dict:
        return {"verdict": "supported",
                "evidence_ids": ["obs_fabricated", "obs_made_up"]}

    verdict = verifier.verify_claim(
        claimed, [_pointer("obs_real")], _criteria(), judge=judge_with_fake_ids)
    assert verdict["state"] == "undecidable"
    assert verdict["claim_status"] != "confirmed"
    assert verdict["evidence_ids"] == []
    assert "obs_fabricated" not in verdict["review"].get("evidence_ids", [])
    assert "obs_made_up" not in verdict["review"].get("evidence_ids", [])
