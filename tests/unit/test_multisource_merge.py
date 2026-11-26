"""T068：多源三态合并与覆盖并集（033 FR-079/080/082）。

机制级验收：

1. **三态**：所有来源确认/否决 → `agree`；确认与否决并存 → `conflict`；
   缺来源/未知/只有 1 个来源 → `insufficient_evidence`，绝不写成"都没有"。
2. **冲突并列**：双方原话 + 时间点 + 证据都保留，`resolution=None`（不投票、不平均）。
3. **覆盖并集**：细看/测量/抽样/仅索引/失败/未看分别求和；失败子勘查的未看部分
   计入 failed，不抵消其它子；不提供平均覆盖率。
4. **确定性**：输入顺序变化不影响 verdicts/sources/coverage 的排序与内容。
"""

from __future__ import annotations

import json

import pytest

from panoptes.agent.loop import coverage as coverage_mod
from panoptes.agent.loop import multisource as ms

DURATION = 10.0


def make_claim(claim_id: str, claim_key: str, state: str, *,
               statement_zh: str = "", statement_en: str = "",
               t_start: float = 1.0) -> dict:
    claim = {
        "claim_id": claim_id,
        "claim_key": claim_key,
        "state": state,
        "statement_zh": statement_zh,
        "statement_en": statement_en,
        "quote_zh": f"原话-{claim_id}",
        "quote_en": f"quote-{claim_id}",
        "evidence": [{"kind": "frame", "ref": f"frame_{int(t_start * 100):04d}"}],
        "t_start": t_start,
        "t_end": t_start + 1.0,
    }
    if state == "unknown":
        claim["evidence"] = []
    return claim


def make_coverage(duration: float = DURATION, delta: dict | None = None) -> dict:
    return coverage_mod.merge(coverage_mod.empty(duration), delta or {})


def make_child(video_id: str, *, claims=(), status: str = "completed",
               coverage: dict | None = None, duration: float = DURATION,
               error_zh: str = "", error_en: str = "") -> ms.ChildRun:
    return ms.ChildRun(
        video_id=video_id, duration_s=duration,
        budget={"dims": {"tokens": {"total": 100.0, "used": 10.0}}},
        coverage=coverage if coverage is not None else coverage_mod.empty(duration),
        verifier_ref=f"verifier:{video_id}", status=status, claims=tuple(claims),
        error_zh=error_zh, error_en=error_en,
        cost={"tokens": 10.0, "wall_ms": 100.0})


# ---------------------------------------------------------------------------
# 三态
# ---------------------------------------------------------------------------
def test_agree_when_all_sources_confirm() -> None:
    report = ms.merge_sources([
        make_child("vA", claims=[make_claim("a1", "person_in_zone", "confirmed",
                                            statement_zh="有人闯入", statement_en="intrusion")]),
        make_child("vB", claims=[make_claim("b1", "person_in_zone", "confirmed",
                                            statement_zh="有人闯入", statement_en="intrusion")]),
    ])
    assert report["overall_state"] == "agree"
    assert report["counts"] == {"agree": 1, "conflict": 0, "insufficient_evidence": 0}
    verdict = report["verdicts"][0]
    assert verdict["state"] == "agree"
    assert verdict["polarity"] == "positive"
    assert verdict["resolution"] is None
    assert [row["video_id"] for row in verdict["sources"]] == ["vA", "vB"]
    assert all(row["provided"] for row in verdict["sources"])
    assert "所有子勘查都确认" in verdict["reason_zh"]
    assert "confirmed" in verdict["reason_en"]


def test_agree_negative_keeps_absence_wording_honest() -> None:
    report = ms.merge_sources([
        make_child("vA", claims=[make_claim("a1", "wrong_way", "rejected",
                                            statement_zh="没有逆行", statement_en="no wrong-way")]),
        make_child("vB", claims=[make_claim("b1", "wrong_way", "rejected",
                                            statement_zh="没有逆行", statement_en="no wrong-way")]),
    ])
    verdict = report["verdicts"][0]
    assert report["overall_state"] == "agree"
    assert verdict["polarity"] == "negative"
    assert "一致否定" in verdict["reason_zh"] and "没有证据" in verdict["reason_zh"]
    assert "consistent negative" in verdict["reason_en"]


def test_conflict_keeps_both_sides_without_resolution() -> None:
    report = ms.merge_sources([
        make_child("vA", claims=[make_claim("a1", "person_in_zone", "confirmed",
                                            statement_zh="有人闯入", statement_en="intrusion")]),
        make_child("vB", claims=[make_claim("b1", "person_in_zone", "rejected",
                                            statement_zh="没有人闯入", statement_en="no intrusion")]),
    ])
    assert report["overall_state"] == "conflict"
    assert report["counts"]["conflict"] == 1
    verdict = report["verdicts"][0]
    assert verdict["state"] == "conflict"
    assert verdict["resolution"] is None, "冲突不得投票/平均消解"
    assert verdict["requires_review"] is True
    assert "不投票" in verdict["reason_zh"] and "不平均" in verdict["reason_zh"]
    assert "no voting" in verdict["reason_en"]

    states = {row["video_id"]: row["state"] for row in verdict["sources"]}
    assert states == {"vA": "confirmed", "vB": "rejected"}
    for row in verdict["sources"]:
        assert row["statement_zh"] and row["statement_en"]
        assert row["evidence"], "冲突双方都必须带证据引用"
        assert row["t_start"] == pytest.approx(1.0)
    # 扁平清单里两边都在（可供报告并列引用）
    assert {row["claim_id"] for row in report["claims"]} == {"a1", "b1"}


def test_missing_claim_is_insufficient_evidence_not_agreement() -> None:
    report = ms.merge_sources([
        make_child("vA", claims=[make_claim("a1", "person_in_zone", "confirmed",
                                            statement_zh="有人闯入", statement_en="intrusion")]),
        make_child("vB"),  # 没有提交该结论
    ])
    verdict = report["verdicts"][0]
    assert report["overall_state"] == "insufficient_evidence"
    assert verdict["state"] == "insufficient_evidence"
    assert verdict["missing_videos"] == ["vB"]
    missing = [row for row in verdict["sources"] if not row["provided"]]
    assert len(missing) == 1 and missing[0]["video_id"] == "vB"
    assert "未提交" in missing[0]["reason_zh"] and "did not submit" in missing[0]["reason_en"]
    assert "不得写成「都没有」" in verdict["reason_zh"]


def test_unknown_source_is_insufficient_evidence() -> None:
    report = ms.merge_sources([
        make_child("vA", claims=[make_claim("a1", "person_in_zone", "confirmed",
                                            statement_zh="有人闯入", statement_en="intrusion")]),
        make_child("vB", claims=[make_claim("b1", "person_in_zone", "unknown")]),
    ])
    verdict = report["verdicts"][0]
    assert verdict["state"] == "insufficient_evidence"
    assert "未知：vB" in verdict["reason_zh"]
    assert "unknown ['vB']" in verdict["reason_en"]


def test_single_source_is_insufficient_not_agree() -> None:
    report = ms.merge_sources([
        make_child("vA", claims=[make_claim("a1", "person_in_zone", "confirmed",
                                            statement_zh="有人闯入", statement_en="intrusion")]),
    ])
    assert report["overall_state"] == "insufficient_evidence"
    assert "只有 1 个子勘查" in report["verdicts"][0]["reason_zh"]


def test_no_claims_overall_is_insufficient_with_coverage() -> None:
    report = ms.merge_sources([make_child("vA"), make_child("vB")])
    assert report["overall_state"] == "insufficient_evidence"
    assert report["verdicts"] == []
    assert report["counts"] == {"agree": 0, "conflict": 0, "insufficient_evidence": 0}
    assert report["coverage"]["duration_s"] == pytest.approx(20.0)
    assert "证据不足" in report["declarations_zh"][0]


# ---------------------------------------------------------------------------
# 覆盖并集
# ---------------------------------------------------------------------------
def test_coverage_union_sums_lanes_and_balances() -> None:
    child_a = make_child("vA", coverage=make_coverage(delta={
        "inspected": [{"t_start": 0.0, "t_end": 5.0, "precision": "fine"}]}))
    child_b = make_child("vB", coverage=make_coverage(delta={
        "measured": [{"t_start": 2.0, "t_end": 4.0, "metric": "gap",
                      "method": "gap_scan.v1", "validity": "valid"}],
        "sampled": [{"t_start": 7.0, "t_end": 8.0, "density": {"count": 4, "fps": 4.0}}]}))
    report = ms.merge_sources([child_a, child_b])
    coverage = report["coverage"]

    assert coverage["duration_s"] == pytest.approx(20.0)
    assert coverage["inspected_s"] == pytest.approx(5.0)
    assert coverage["measured_s"] == pytest.approx(2.0)
    assert coverage["sampled_s"] == pytest.approx(1.0)
    assert coverage["indexed_s"] == pytest.approx(0.0)
    assert coverage["failed_s"] == pytest.approx(0.0)
    assert coverage["unwatched_s"] == pytest.approx(12.0)
    assert coverage["balanced"] is True
    assert coverage["accounted_s"] == pytest.approx(8.0)
    assert "平均覆盖率" in " ".join(coverage["declarations_zh"])
    assert "average coverage" in " ".join(coverage["declarations_en"])


def test_failed_child_counts_as_failed_without_offsetting_others() -> None:
    child_a = make_child("vA", coverage=make_coverage(delta={
        "inspected": [{"t_start": 0.0, "t_end": 5.0, "precision": "fine"}]}))
    child_b = make_child("vB", status="failed", error_zh="视频不可读",
                         error_en="video unreadable")  # 全片未看
    coverage = ms.merge_sources([child_a, child_b])["coverage"]

    assert coverage["duration_s"] == pytest.approx(20.0)
    assert coverage["inspected_s"] == pytest.approx(5.0), "完成的子勘查覆盖不被失败抵消"
    assert coverage["failed_s"] == pytest.approx(10.0), "失败子的未看部分计入失败"
    assert coverage["unwatched_s"] == pytest.approx(5.0)
    assert coverage["balanced"] is True
    failed_row = [row for row in coverage["videos"] if row["video_id"] == "vB"][0]
    assert failed_row["status"] == "failed"
    assert failed_row["failure_reason_zh"] == "视频不可读"
    assert any("vB" in item and "视频不可读" in item for item in coverage["declarations_zh"])
    assert any("does not offset" in item for item in coverage["declarations_en"])


def test_unsubmitted_videos_count_as_unwatched() -> None:
    child_a = make_child("vA", coverage=make_coverage(delta={
        "inspected": [{"t_start": 0.0, "t_end": 5.0, "precision": "fine"}]}))
    report = ms.merge_sources([child_a], unsubmitted=[
        {"video_id": "vC", "duration_s": 4.0}])
    coverage = report["coverage"]

    assert coverage["duration_s"] == pytest.approx(14.0)
    assert coverage["unwatched_s"] == pytest.approx(5.0 + 4.0)
    assert coverage["balanced"] is True
    assert any(row["status"] == "not_submitted" and row["video_id"] == "vC"
               for row in coverage["videos"])


# ---------------------------------------------------------------------------
# 确定性与引用
# ---------------------------------------------------------------------------
def test_merge_is_deterministic_regardless_of_input_order() -> None:
    child_a = make_child("vA", claims=[
        make_claim("a2", "second_key", "confirmed", statement_zh="甲", statement_en="a"),
        make_claim("a1", "first_key", "unknown"),
    ])
    child_b = make_child("vB", claims=[
        make_claim("b1", "first_key", "rejected", statement_zh="乙", statement_en="b"),
        make_claim("b2", "second_key", "confirmed", statement_zh="丙", statement_en="c"),
    ])
    forward = ms.merge_sources([child_a, child_b])
    backward = ms.merge_sources([child_b, child_a])

    assert [item["claim_key"] for item in forward["verdicts"]] == ["first_key", "second_key"]
    assert [item["claim_key"] for item in backward["verdicts"]] == ["first_key", "second_key"]
    assert forward["verdicts"] == backward["verdicts"]
    assert forward["children"] == backward["children"]
    assert forward["claims"] == backward["claims"]
    assert forward["coverage"] == backward["coverage"]
    assert forward["overall_state"] == backward["overall_state"] == "insufficient_evidence"
    assert forward["counts"] == {"agree": 1, "conflict": 0, "insufficient_evidence": 1}


def test_conflict_claims_carry_citations() -> None:
    report = ms.merge_sources([
        make_child("vA", claims=[make_claim("a1", "person_in_zone", "confirmed",
                                            statement_zh="有人", statement_en="yes")]),
        make_child("vB", claims=[make_claim("b1", "person_in_zone", "rejected",
                                            statement_zh="没人", statement_en="no")]),
    ])
    rows = report["claims"]
    assert len(rows) == 2
    for row in rows:
        assert row["claim_key"] == "person_in_zone"
        assert row["video_id"] in ("vA", "vB")
        assert row["claim_id"] in ("a1", "b1")
        assert row["t_start"] is not None and row["t_end"] >= row["t_start"]
        assert row["evidence"], "进正文的结论必须带证据指针（FR-082）"
    assert [row["video_id"] for row in rows] == ["vA", "vB"]


def test_parent_merge_includes_cost_and_child_statuses() -> None:
    parent = ms.ParentRun(
        run_id="run1",
        children=(make_child("vB", claims=[make_claim("b1", "k", "confirmed",
                                                      statement_zh="是", statement_en="yes")]),
                  make_child("vA", claims=[make_claim("a1", "k", "rejected",
                                                      statement_zh="否", statement_en="no")])),
        merge_cost={"tokens": 2.0, "wall_ms": 20.0}, review_cost={"tokens": 1.0},
        status="completed")
    report = parent.merge()

    assert report["overall_state"] == "conflict"
    assert report["cost"]["total"]["tokens"] == pytest.approx(20.0 + 2.0 + 1.0)
    assert [(row["video_id"], row["status"]) for row in report["children"]] == [
        ("vA", "completed"), ("vB", "completed")]
    assert all(row["verifier_ref"] for row in report["children"])


def test_merge_rejects_single_child_and_bad_unsubmitted() -> None:
    with pytest.raises(ms.MultisourceError, match="多个 child"):
        ms.merge_sources(make_child("vA"))
    with pytest.raises(ms.MultisourceError, match="unsubmitted"):
        ms.merge_sources([make_child("vA")], unsubmitted=["not-a-mapping"])
