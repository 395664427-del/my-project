"""T063：claim 版本 / supersedes / 改判 corrections / as_of 复现。"""

from __future__ import annotations

import pytest

from panoptes.agent.loop import claims
from panoptes.agent.loop.transitions import build_claim


def _claim(text: str = "门开了") -> dict:
    return build_claim(statement_zh=text, statement_en="the door opened",
                       t_start=1.0, t_end=2.0,
                       evidence=[{"observation_id": "obs_1", "t_start": 1.0,
                                  "t_end": 2.0}])


def test_revise_is_append_only_and_links_supersedes() -> None:
    old = _claim()
    old["revision"] = 1
    out = claims.revise(old, statement_zh="门其实没开", statement_en="the door did not open",
                        t_start=1.0, t_end=2.0,
                        evidence=[{"observation_id": "obs_2", "t_start": 1.0,
                                   "t_end": 2.0}],
                        status="suspected", as_of="2026-01-02T00:00:00Z")
    new, sealed = out["claim"], out["superseded"]
    assert new["revision"] == 2 and new["supersedes"] == [old["claim_id"]]
    assert sealed["claim_id"] == old["claim_id"]
    assert sealed["superseded_by"] == new["claim_id"]
    # 旧对象本身没被改写
    assert old.get("superseded_by") is None


def test_as_of_reconstructs_old_and_new_answers() -> None:
    history = claims.ClaimHistory()
    old = _claim("门开了")
    history.add(old, at="2026-01-01T00:00:00Z")
    out = claims.revise(old, statement_zh="门其实没开", statement_en="the door did not open",
                        t_start=1.0, t_end=2.0,
                        evidence=[{"observation_id": "obs_2", "t_start": 1.0,
                                   "t_end": 2.0}],
                        as_of="2026-01-02T00:00:00Z")
    history.add(out["claim"], at="2026-01-02T00:00:00Z")
    history.add(out["superseded"], at="2026-01-02T00:00:00Z")

    before = history.answers_at("2026-01-01T12:00:00Z")
    after = history.answers_at("2026-01-03T00:00:00Z")
    assert [item["claim_id"] for item in before] == [old["claim_id"]]
    assert [item["claim_id"] for item in after] == [out["claim"]["claim_id"]]
    assert [item["claim_id"] for item in history.active()] == [out["claim"]["claim_id"]]


def test_correction_requires_basis_and_bilingual_reason() -> None:
    old, new = _claim("A"), _claim("B")
    with pytest.raises(claims.ClaimError):
        claims.correction(old, new, reason_zh="看错了", reason_en="misread",
                          basis_evidence=[])
    with pytest.raises(claims.ClaimError):
        claims.correction(old, new, reason_zh="", reason_en="misread",
                          basis_evidence=[{"observation_id": "obs_2", "t_start": 1.0,
                                           "t_end": 2.0}])
    corr = claims.correction(old, new, reason_zh="看错了", reason_en="misread",
                             basis_evidence=[{"observation_id": "obs_2", "t_start": 1.0,
                                              "t_end": 2.0}],
                             at="2026-01-02T00:00:00Z")
    assert corr["from_claim_ids"] == [old["claim_id"]]
    assert corr["to_claim_id"] == new["claim_id"]
    again = claims.correction(old, new, reason_zh="看错了", reason_en="misread",
                              basis_evidence=[{"observation_id": "obs_2", "t_start": 1.0,
                                               "t_end": 2.0}],
                              at="2026-01-02T00:00:00Z")
    assert corr["correction_id"] == again["correction_id"]  # 确定性 id


def test_double_revision_and_invalid_as_of() -> None:
    history = claims.ClaimHistory()
    first = _claim("v1")
    history.add(first, at="2026-01-01T00:00:00Z")
    second = claims.revise(first, statement_zh="v2", statement_en="v2", t_start=1.0,
                           t_end=2.0, evidence=[{"observation_id": "o2", "t_start": 1.0,
                                                 "t_end": 2.0}],
                           as_of="2026-01-02T00:00:00Z")["claim"]
    third = claims.revise(second, statement_zh="v3", statement_en="v3", t_start=1.0,
                          t_end=2.0, evidence=[{"observation_id": "o3", "t_start": 1.0,
                                                "t_end": 2.0}],
                          as_of="2026-01-03T00:00:00Z")["claim"]
    assert third["revision"] == 3 and third["supersedes"] == [second["claim_id"]]
    with pytest.raises(claims.ClaimError):
        history.answers_at("")
