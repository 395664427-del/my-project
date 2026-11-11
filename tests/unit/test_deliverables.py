"""033 v3 / 用户 2026-11-11：交付物（截图/报告/标注/HUD/片段）计划与门禁。"""

from __future__ import annotations

from panoptes.agent.loop import deliverables as d


def test_requested_detects_explicit_asks_in_order() -> None:
    assert d.requested("给我几张截图，再出一份报告") == ("answer", "screenshots", "report")
    assert d.requested("出一份完整报告") == ("answer", "report")
    assert d.requested("帮我画框标注一下，再给个 AR HUD") == (
        "answer", "bbox_overlay", "ar_hud")
    assert d.requested("画面里有什么？") == ("answer",)


def test_requested_is_case_insensitive_for_english() -> None:
    assert "report" in d.requested("Please WRITE a REPORT")
    assert "screenshots" in d.requested("give me Screenshots")


def test_observed_windows_are_not_screenshots() -> None:
    """观察窗口/时间点不算截图——这是最容易被糊弄过去的一步。"""
    answer = {"observed_windows": [{"start_s": 1.0, "end_s": 2.0, "frames": 8}],
              "citations": []}
    gate = d.enforce(answer, "给我截图")
    assert "screenshots" in [item["code"] for item in gate["missing"]]


def test_accessible_citation_counts_as_screenshot() -> None:
    answer = {"citations": [{"citation_id": "cit_1", "accessible": True}]}
    gate = d.enforce(answer, "给我截图")
    assert gate["missing"] == []
    assert "screenshots" in gate["delivered"]


def test_artifacts_satisfy_report_and_overlay_asks() -> None:
    answer = {}
    gate = d.enforce(answer, "生成报告并给标注视频",
                     artifacts=[{"kind": "report", "path": "/tmp/report.md"},
                                {"kind": "bbox_overlay", "path": "/tmp/overlay.mp4"},
                                {"kind": "ar_hud"}])
    assert gate["missing"] == []


def test_missing_deliverables_are_bilingual_with_alternatives() -> None:
    gate = d.enforce({}, "我要截图和报告")
    codes = [item["code"] for item in gate["missing"]]
    assert codes == ["screenshots", "report"]
    for item in gate["missing"]:
        assert item["zh"] and item["en"], item
    assert len(gate["limitations"]) == 2
    assert {item["action"] for item in gate["suggested_next"]} == {"run_pipeline"}


def test_apply_writes_gate_into_answer_without_duplicates() -> None:
    answer = {"limitations": ["已有局限"], "suggested_next": [{"zh": "已有建议", "en": "x"}]}
    gate = d.apply(answer, "出一份报告")
    assert gate["missing"][0]["code"] == "report"
    assert answer["deliverables"]["requested"] == ["answer", "report"]
    assert "已有局限" in answer["limitations"]
    assert any("报告" in line for line in answer["limitations"])
    assert answer["suggested_next"][0]["zh"] == "已有建议"
    assert any(item.get("action") == "run_pipeline" for item in answer["suggested_next"])
    # 幂等：再跑一次不重复追加
    before = list(answer["limitations"])
    d.apply(answer, "出一份报告")
    assert answer["limitations"] == before


def test_no_request_means_no_noise() -> None:
    answer = {}
    gate = d.apply(answer, "第 3 秒画面里有什么？")
    assert gate["missing"] == []
    assert answer["deliverables"]["requested"] == ["answer"]
    assert answer.get("limitations", []) == []
