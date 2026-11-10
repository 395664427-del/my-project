"""T067：Parent/Child Run 独立账本与父成本分列（033 FR-077/078）。

只测库层结构，不跑真实勘查：

1. 每个 child 有独立 budget / coverage / verifier_ref（传同一个 dict 也不串账）；
2. 多源预算按 design §11.1 派生：先扣 merge+review 预留，再平分；不够时先减段数；
3. 父成本 = Σ子 + merge + review，三段分列（不摊进子预算、不合并成一坨）；
4. 子勘查失败/取消必须带双语原因（FR-081/083 的入口检查）。
"""

from __future__ import annotations

import json

import pytest

from panoptes.agent.loop import coverage as coverage_mod
from panoptes.agent.loop import multisource as ms

DURATION = 10.0


def make_budget(tokens: float = 1000.0, *, used: float = 0.0, preset: str = "standard") -> dict:
    return {
        "preset": preset,
        "dims": {
            "tokens": {"total": tokens, "used": used},
            "wall_s": {"total": 600.0, "used": 0.0},
            "cpu_s": {"total": 300.0, "used": 0.0},
            "frames": {"total": 400.0, "used": 0.0},
        },
        "used_ratio": 0.0,
        "threshold": 0.8,
        "extension_locked": False,
        "expansions": [],
        "acknowledgement": None,
        "stopped_by_budget": False,
    }


def make_claim(claim_id: str = "c1", claim_key: str = "person_in_zone",
               state: str = "confirmed") -> dict:
    return {
        "claim_id": claim_id,
        "claim_key": claim_key,
        "state": state,
        "statement_zh": "有人进入区域",
        "statement_en": "someone entered the zone",
        "evidence": [{"kind": "frame", "ref": "frame_0010"}],
        "t_start": 1.0,
        "t_end": 2.0,
    }


def make_child(video_id: str = "vA", duration: float = DURATION, status: str = "pending",
               **overrides) -> ms.ChildRun:
    data: dict = {
        "video_id": video_id,
        "duration_s": duration,
        "budget": make_budget(),
        "coverage": coverage_mod.empty(duration),
        "verifier_ref": f"verifier:{video_id}",
        "status": status,
    }
    data.update(overrides)
    return ms.ChildRun(**data)


# ---------------------------------------------------------------------------
# 预算派生与父子结构
# ---------------------------------------------------------------------------
def test_plan_parent_run_derives_independent_child_budgets() -> None:
    videos = [{"video_id": "vA", "duration_s": 10.0},
              {"video_id": "vB", "duration_s": 20.0}]
    parent = ms.plan_parent_run(
        videos, base_budget=make_budget(tokens=1000.0),
        merge_cost={"tokens": 100.0, "wall_ms": 10_000.0},
        review_cost={"tokens": 50.0}, run_id="run_x")

    assert parent.run_id == "run_x"
    assert [child.video_id for child in parent.children] == ["vA", "vB"]
    assert len({child.video_id for child in parent.children}) == 2
    for child in parent.children:
        # base 1000 - merge 100 - review 50 = 850，两段平分 425
        assert child.budget["dims"]["tokens"] == {"total": pytest.approx(425.0), "used": 0.0}
        assert child.budget["dims"]["wall_s"]["total"] == pytest.approx(295.0)  # (600-10)/2
        assert child.coverage["duration_s"] == pytest.approx(child.duration_s)
        assert child.status == "pending"
    assert parent.children[0].budget is not parent.children[1].budget
    assert parent.children[0].budget["dims"] is not parent.children[1].budget["dims"]
    assert parent.children[0].verifier_ref != parent.children[1].verifier_ref
    assert parent.children[0].verifier_ref.startswith("verifier:run_x:v")
    assert any("预算派生" in item for item in parent.declarations_zh)
    assert any("budget" in item for item in parent.declarations_en)


def test_allocate_budgets_reduces_child_count_before_child_units() -> None:
    allocation = ms.allocate_budgets(
        make_budget(tokens=1000.0), 5,
        merge_reserve={"tokens": 100.0}, min_child={"tokens": 300.0})

    # 可分配 900；每段下限 300 → 只能看 3 段（先减段数）
    assert allocation["requested"] == 5
    assert allocation["n_children"] == 3
    assert allocation["skipped"] == 2
    assert allocation["per_child"]["tokens"] == pytest.approx(300.0)
    assert allocation["budget"]["dims"]["tokens"]["total"] == pytest.approx(300.0)
    assert allocation["budget"]["stopped_by_budget"] is False
    assert any("只看 3 段" in item and "2 段未看" in item
               for item in allocation["declarations_zh"])
    assert any("2 remain unwatched" in item for item in allocation["declarations_en"])


def test_allocate_budgets_zero_axis_is_declared_not_silently_full() -> None:
    # tokens 被预留吃光，但墙钟/帧数还够：子勘查只能做零 token 取证，必须声明
    allocation = ms.allocate_budgets(make_budget(tokens=100.0), 4,
                                     merge_reserve={"tokens": 200.0})
    assert allocation["n_children"] == 4
    assert allocation["per_child"]["tokens"] == pytest.approx(0.0)
    assert allocation["zero_axes"] == ["tokens"]
    assert any("零 token" in item for item in allocation["declarations_zh"])
    assert any("zero-token" in item for item in allocation["declarations_en"])

    # 四个轴都被预留吃光 → 一段都不跑，并声明全部未看
    empty = {axis: 0.0 for axis in ms.BUDGET_AXES}
    allocation = ms.allocate_budgets({"dims": {axis: {"total": empty[axis]} for axis in ms.BUDGET_AXES}},
                                     3)
    assert allocation["n_children"] == 0
    assert allocation["skipped"] == 3
    assert allocation["budget"]["stopped_by_budget"] is True
    assert any("3 段未看" in item for item in allocation["declarations_zh"])


def test_child_ledgers_are_independent_even_with_shared_inputs() -> None:
    shared_budget = make_budget()
    shared_coverage = coverage_mod.empty(DURATION)
    first = make_child("vA", budget=shared_budget, coverage=shared_coverage,
                       claims=(make_claim(),))
    second = make_child("vB", budget=shared_budget, coverage=shared_coverage)

    # 每个 child 都持有独立副本：改 A 的账不影响 B
    first.budget["dims"]["tokens"]["used"] = 999.0
    first.coverage["accounted_s"] = 99.0
    assert second.budget["dims"]["tokens"]["used"] == pytest.approx(0.0)
    assert second.coverage["accounted_s"] == pytest.approx(0.0)
    assert first.claims and second.claims == ()
    assert shared_budget["dims"]["tokens"]["used"] == pytest.approx(0.0)


def test_parent_rejects_duplicate_videos_and_shared_verifiers() -> None:
    with pytest.raises(ms.MultisourceError, match="video_id 重复"):
        ms.ParentRun(run_id="r1", children=(make_child("vA"), make_child("vA")))
    with pytest.raises(ms.MultisourceError, match="verifier_ref"):
        ms.ParentRun(run_id="r1", children=(
            make_child("vA", verifier_ref="verifier:shared"),
            make_child("vB", verifier_ref="verifier:shared"),
        ))


def test_failed_and_cancelled_children_require_bilingual_reasons() -> None:
    with pytest.raises(ms.MultisourceError, match="双语失败原因"):
        make_child("vA", status="failed", error_zh="读不到视频", error_en="")
    with pytest.raises(ms.MultisourceError, match="双语终止原因"):
        make_child("vA", status="cancelled",
                   termination_reason_zh="父取消", termination_reason_en="")
    ok = make_child("vA", status="failed", error_zh="读不到", error_en="unreadable")
    assert ok.error_zh and ok.error_en


def test_confirmed_claims_require_evidence_and_statements() -> None:
    claim = make_claim()
    claim.pop("evidence")
    with pytest.raises(ms.MultisourceError, match="证据"):
        make_child(claims=(claim,))
    claim = make_claim()
    claim["statement_en"] = ""
    with pytest.raises(ms.MultisourceError, match="双语"):
        make_child(claims=(claim,))
    unknown = make_claim(claim_id="u1", state="unknown")
    unknown["statement_zh"] = ""
    unknown["statement_en"] = ""
    unknown["evidence"] = []
    child = make_child(claims=(unknown,))
    assert child.claims[0]["state"] == "unknown"


# ---------------------------------------------------------------------------
# 父成本分列
# ---------------------------------------------------------------------------
def test_parent_cost_breakdown_keeps_fields_separate() -> None:
    children = (
        make_child("vA", status="completed", cost={"tokens": 10, "wall_ms": 100}),
        make_child("vB", status="completed", cost={"tokens": 5, "wall_ms": 50}),
    )
    parent = ms.ParentRun(run_id="r1", children=children,
                          merge_cost={"tokens": 2, "wall_ms": 20},
                          review_cost={"tokens": 1}, status="completed")
    breakdown = parent.cost_breakdown()

    assert breakdown["fields_separate"] is True
    assert breakdown["children"]["vA"]["tokens"] == pytest.approx(10.0)
    assert breakdown["children"]["vB"]["wall_ms"] == pytest.approx(50.0)
    assert breakdown["children_total"]["tokens"] == pytest.approx(15.0)
    assert breakdown["merge"]["tokens"] == pytest.approx(2.0)
    assert breakdown["review"]["tokens"] == pytest.approx(1.0)
    total = breakdown["total"]
    assert total["tokens"] == pytest.approx(18.0)
    assert total["wall_ms"] == pytest.approx(170.0)
    assert total["formula"] == "sum(children) + merge + review"
    # 没有来源报的轴保留 unknown，不写成 0
    assert "cpu_s" in total["unknown_axes"] and "amount" in total["unknown_axes"]
    assert breakdown["note_zh"] and breakdown["note_en"]


def test_parent_status_queries_and_validation() -> None:
    parent = ms.ParentRun(run_id="r1", children=(
        make_child("vA", status="pending"),
        make_child("vB", status="running"),
        make_child("vC", status="completed"),
        make_child("vD", status="failed", error_zh="读不到", error_en="unreadable"),
    ), status="running")

    assert parent.child("vC").status == "completed"
    assert parent.child("missing") is None
    assert [child.video_id for child in parent.active_children()] == ["vA", "vB"]
    assert [child.video_id for child in parent.unfinished_children()] == ["vA", "vB", "vD"]
    assert [child.video_id for child in parent.pending_children()] == ["vA", "vB"]
    assert parent.with_status("cancelled").status == "cancelled"
    with pytest.raises(ms.MultisourceError, match="status"):
        ms.ParentRun(run_id="r1", children=(), status="mystery")


def test_parent_to_dict_is_json_serializable() -> None:
    parent = ms.plan_parent_run(
        [{"video_id": "vA", "duration_s": 5.0}], base_budget=make_budget(),
        merge_cost={"tokens": 1.0}, run_id="run_json")
    payload = json.loads(json.dumps(parent.to_dict(), ensure_ascii=False))
    assert payload["run_id"] == "run_json"
    assert payload["children"][0]["budget"]["dims"]["tokens"]["total"] > 0
    assert payload["status"] == "pending"


def test_plan_parent_run_declares_skipped_children_in_parent_coverage() -> None:
    videos = [{"video_id": f"v{index}", "duration_s": 2.0} for index in range(10)]
    parent = ms.plan_parent_run(videos, base_budget=make_budget(),
                                max_children=8, run_id="run_skip")
    assert len(parent.children) == 8
    assert len(parent.declared_skipped) == 2
    assert {row["video_id"] for row in parent.declared_skipped} == {"v8", "v9"}
    for row in parent.declared_skipped:
        assert row["reason_zh"] and row["reason_en"]
    coverage = parent.coverage()
    assert coverage["duration_s"] == pytest.approx(20.0)
    assert coverage["unwatched_s"] == pytest.approx(20.0), "未提交的 2 段按未看计入"
    assert any(row["status"] == "not_submitted" for row in coverage["videos"])


def test_mark_child_updates_and_validates() -> None:
    parent = ms.ParentRun(run_id="r1", children=(
        make_child("vA"), make_child("vB")), status="running")
    updated = ms.mark_child(parent, "vA", status="completed",
                            coverage=coverage_mod.merge(
                                coverage_mod.empty(DURATION),
                                {"inspected": [{"t_start": 0.0, "t_end": 4.0,
                                                "precision": "fine"}]}),
                            claims=(make_claim(),), cost={"tokens": 3})
    child = updated.child("vA")
    assert child.status == "completed"
    assert child.finished_at
    assert child.coverage["accounted_s"] == pytest.approx(4.0)
    assert child.claims[0]["claim_key"] == "person_in_zone"
    assert child.cost["tokens"] == pytest.approx(3.0)
    # 没动的 child 保持原样
    assert updated.child("vB").status == "pending"

    with pytest.raises(ms.MultisourceError, match="没有该 video"):
        ms.mark_child(parent, "nope", status="completed")
    with pytest.raises(ms.MultisourceError, match="双语原因"):
        ms.mark_child(parent, "vA", status="failed", error_zh="失败", error_en="")
    with pytest.raises(ms.MultisourceError, match="status"):
        ms.mark_child(parent, "vA", status="mystery")
