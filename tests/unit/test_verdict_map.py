"""T062 / FR-063：三套词表的唯一映射 + 双向校验。

三套词表（design §9.1）：

- 结论状态（032）：`confirmed / suspected / unreviewed`
- 复核裁决（033）：`supported / unsupported / undecidable`
- 031 裁决：`confirmed / rejected / unreviewed`（`agent.verdict.STATES`）

要求：只允许一条映射、未知值必须报错（不得静默回退）、双向可逆；032 answer 契约
`review.verdict` 的 `undecidable → unreviewed` 只是序列化规则，不是第四套词表。
"""

from __future__ import annotations

import pytest

from panoptes.agent import verdict as verdict_mod
from panoptes.agent.loop import verdict_map

#: design §9.1 的唯一映射表（本测试把它当作契约真值，硬编码一遍作对照）。
EXPECTED_ROWS = [
    ("confirmed", "supported", "confirmed"),
    ("suspected", "unsupported", "rejected"),
    ("unreviewed", "undecidable", "unreviewed"),
]


def test_mapping_table_matches_design_contract() -> None:
    assert verdict_map.CLAIM_STATES == ("confirmed", "suspected", "unreviewed")
    assert verdict_map.VERIFIER_STATES == ("supported", "unsupported", "undecidable")
    assert verdict_map.VERDICT_STATES == tuple(verdict_mod.STATES)
    assert verdict_map.VERDICT_STATES == ("confirmed", "rejected", "unreviewed")
    assert verdict_map.MAPPING == {
        "supported": {"claim": "confirmed", "verifier": "supported",
                      "verdict": "confirmed"},
        "unsupported": {"claim": "suspected", "verifier": "unsupported",
                        "verdict": "rejected"},
        "undecidable": {"claim": "unreviewed", "verifier": "undecidable",
                        "verdict": "unreviewed"},
    }
    assert sorted(
        (row["claim"], row["verifier"], row["verdict"])
        for row in verdict_map.MAPPING.values()
    ) == sorted(EXPECTED_ROWS)


@pytest.mark.parametrize(
    ("claim", "verifier", "verdict"),
    EXPECTED_ROWS,
)
def test_map_state_is_the_single_function_and_round_trips(
    claim: str, verifier: str, verdict: str,
) -> None:
    assert verdict_map.map_state(verifier, source="verifier", target="claim") == claim
    assert verdict_map.map_state(claim, source="claim", target="verifier") == verifier
    assert verdict_map.map_state(verifier, source="verifier", target="verdict") == verdict
    assert verdict_map.map_state(verdict, source="verdict", target="verifier") == verifier
    assert verdict_map.map_state(claim, source="claim", target="verdict") == verdict
    assert verdict_map.map_state(verdict, source="verdict", target="claim") == claim

    assert verdict_map.to_claim_state(verifier) == claim
    assert verdict_map.to_verifier_state(claim) == verifier
    assert verdict_map.to_verdict_state(verifier) == verdict
    assert verdict_map.from_verdict_state(verdict) == verifier
    assert verdict_map.claim_to_verdict(claim) == verdict
    assert verdict_map.verdict_to_claim(verdict) == claim


def test_self_check_declares_bijection() -> None:
    result = verdict_map.validate_mapping()
    assert result["ok"] is True
    assert result["vocabularies"] == ["claim", "verifier", "verdict"]
    assert result["states"] == {"claim": 3, "verifier": 3, "verdict": 3}
    assert result["rows"] == 3
    assert result["roundtrips"] == 18  # 3 套词表 × 6 个有向两两方向
    assert verdict_map.VALIDATION == result


@pytest.mark.parametrize(
    ("vocab", "value"),
    [
        ("claim", "rejected"), ("claim", "SUPPORTED"), ("claim", "maybe"),
        ("verifier", "confirmed"), ("verifier", "insufficient"), ("verifier", ""),
        ("verdict", "suspected"), ("verdict", "supported"), ("verdict", "UNKNOWN"),
    ],
)
def test_unknown_values_raise_instead_of_silent_fallback(vocab: str, value: str) -> None:
    with pytest.raises(verdict_map.UnknownState) as excinfo:
        verdict_map.map_state(value, source=vocab, target="claim")
    assert value in str(excinfo.value) or "未知" in str(excinfo.value)


@pytest.mark.parametrize("value", [None, 1, True, [], {}])
def test_non_string_values_raise(value: object) -> None:
    with pytest.raises(verdict_map.UnknownState):
        verdict_map.to_claim_state(value)


@pytest.mark.parametrize("vocab", ["", "claim_state", "reviewer", "031"])
def test_unknown_vocabulary_raises(vocab: str) -> None:
    with pytest.raises(verdict_map.UnknownVocabulary):
        verdict_map.map_state("supported", source=vocab, target="claim")


def test_mapping_feeds_031_verdict_constructor() -> None:
    # 映射出来的 031 状态必须能直接喂给 `agent.verdict.Verdict`（含 unreviewed 的 reason_code 要求）。
    confirmed = verdict_mod.Verdict(verdict_map.to_verdict_state("supported"))
    rejected = verdict_mod.Verdict(verdict_map.to_verdict_state("unsupported"))
    unreviewed = verdict_mod.Verdict(
        verdict_map.to_verdict_state("undecidable"), reason_code="insufficient_evidence")
    assert confirmed.state == "confirmed" and confirmed.confirmed is True
    assert rejected.state == "rejected" and rejected.confirmed is False
    assert unreviewed.state == "unreviewed" and unreviewed.confirmed is None
    assert verdict_mod.UNREVIEWED == "unreviewed"


def test_review_verdict_serialization_is_not_a_fourth_vocabulary() -> None:
    assert verdict_map.VOCABULARIES == ("claim", "verifier", "verdict")
    assert verdict_map.to_review_verdict("supported") == "supported"
    assert verdict_map.to_review_verdict("unsupported") == "unsupported"
    # 032 answer 契约没有 undecidable 字面量：序列化时还原成 unreviewed。
    assert verdict_map.to_review_verdict("undecidable") == "unreviewed"
    assert verdict_map.review_verdict_to_state("supported") == "supported"
    assert verdict_map.review_verdict_to_state("unsupported") == "unsupported"
    assert verdict_map.review_verdict_to_state("unreviewed") == "undecidable"
    with pytest.raises(verdict_map.UnknownState):
        verdict_map.to_review_verdict("confirmed")
    with pytest.raises(verdict_map.UnknownState):
        verdict_map.review_verdict_to_state("undecidable")


def test_self_check_detects_drift(monkeypatch) -> None:
    drifted = dict(verdict_map.MAPPING)
    drifted["supported"] = {"claim": "suspected", "verifier": "supported",
                            "verdict": "confirmed"}
    monkeypatch.setattr(verdict_map, "MAPPING", drifted)
    with pytest.raises(ValueError):
        verdict_map.validate_mapping()
