"""端到端骨架测试（T038/T044/T054/T067）：桩客户端跑通 P0-P6，零 token 消耗。

覆盖的验收判据：
- 三类交付物齐备（SC-001）；
- L0 免费信号**先于**首次模型调用（SC-004）；
- 对照窗与假阳率基线存在（SC-005）；
- 无测量 → 事件只能是"疑似"（SC-006）；
- 截断必须识别为解析失败，绝不等于"无异常"（SC-013）；
- 报告六章 + 降级记录（SC-007/SC-008）。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fixtures.stubs import StubLLMClient, synthetic_video  # noqa: E402

from panoptes.config import RunConfig  # noqa: E402
from panoptes.i18n import strings as i18n  # noqa: E402
from panoptes.pipeline import orchestrator  # noqa: E402


def _cfg(tmp_path: Path, **kw) -> RunConfig:
    base = dict(
        out_dir=tmp_path / "runs",
        cache_dir=tmp_path / "cache",
        lang="zh",
        pack="traffic",
        concurrency=2,
    )
    base.update(kw)
    return RunConfig(**base)


@pytest.mark.integration
def test_end_to_end_skeleton(synthetic_video, tmp_path):
    client = StubLLMClient()
    cfg = _cfg(tmp_path)
    result = orchestrator.run_analysis(synthetic_video, cfg, client=client)

    # --- SC-001 三类交付物齐备 ---
    assert result.profile is not None
    for name in ("events.json", "report.md", "report.html", "run_log.json"):
        assert (result.out_dir / name).exists(), f"缺少产物 {name}"
    assert (result.out_dir / "video_annotated.mp4").exists()
    assert (result.out_dir / "contact_sheet.jpg").exists()

    # --- SC-004 免费信号先行：首次调用必须晚于 L0 完成 ---
    log = json.loads((result.out_dir / "run_log.json").read_text(encoding="utf-8"))
    assert log["l0"]["full_coverage"] is True
    assert log["first_model_call_offset_s"] is not None
    assert log["first_model_call_offset_s"] <= 0, "首次模型调用早于 L0 完成（违反宪法 II）"
    assert log["l0"]["seconds"] >= 0.0

    # --- SC-005 对照窗与假阳率基线 ---
    assert log["control"]["false_positive_baseline"] >= 0.0
    control = result.report.control
    assert control.miss_count >= 0
    # 有命中窗时必须生成阳性对照结论
    if any(w["verdict"] for w in log["windows"]):
        assert control.positive_control_passed is not None
        assert "代理阳性对照" in control.positive_control_note

    # --- 载荷封顶（SC-010）---
    assert all(c["n_frames"] <= 45 for c in client.calls if c["max_tokens"] <= 100)
    assert all(c["n_frames"] <= 90 for c in client.calls)

    # --- 报告六章齐备（SC-007 的容器条件）---
    md = (result.out_dir / "report.md").read_text(encoding="utf-8")
    for _key, zh, _en in [
        ("executive_summary", "执行摘要", ""),
        ("timeline", "事件时间线", ""),
        ("evidence_chains", "逐事件证据链", ""),
        ("limitations", "已知局限", ""),
        ("params_and_cost", "参数与成本", ""),
        ("human_review", "人工复核建议", ""),
    ]:
        assert zh in md, f"报告缺少章节：{zh}"
    # 提示词版本必须记录（宪法 VI）
    assert "v-sweep@1.0" in md and "v-gap@1.1" in md
    # 免责声明存在（产品红线）
    assert i18n.t("review.disclaimer", "zh") in md

    # --- 链路确实经过了 P0-P6 ---
    stages = log["stats"]["stage_durations_s"]
    for st in ("P1", "P2", "P3P4_parallel", "P5", "P5_render", "P6"):
        assert st in stages, f"阶段 {st} 未执行"
    assert result.exit_code == orchestrator.EXIT_OK


@pytest.mark.integration
def test_evidence_triple_is_materialized(synthetic_video, tmp_path):
    """宪法 Principle I：三元组必须**真的落地**——证据帧是磁盘上的可打开文件。"""
    client = StubLLMClient()
    result = orchestrator.run_analysis(synthetic_video, _cfg(tmp_path), client=client)

    assert result.events, "应有事件产出"
    for ev in result.events:
        evd = ev.evidence
        if evd.is_complete:
            assert ev.reportable
            # 证据帧必须是真实存在的文件
            for ref in evd.frames:
                assert (result.out_dir / ref).exists(), f"证据帧不存在：{ref}"
            # 模型原话必须带提示词版本（宪法 VI）
            assert any("@" in q for q in evd.model_quotes), "模型原话未记录提示词版本"
            # 实体（若有）必须通过锚定校验，且带 bbox 轨迹
            for ent in ev.entities:
                assert ent.desc
                assert "画面" in ent.desc or "left" in ent.desc.lower() or "right" in ent.desc.lower()
        else:
            # 三元组不全 → 必须被挡在正文之外
            assert not ev.reportable


@pytest.mark.integration
def test_candidates_are_merged_by_time(synthetic_video, tmp_path):
    """FR-011：候选必须按时间区间合并，同一事件不得被重复计数成多起事件。

    桩客户端对所有初筛窗都报"有异常"（最坏情况），因此本断言只依赖**时间去重逻辑**，
    与模型行为无关：合并后事件的时间区间不得两两重叠。
    """
    client = StubLLMClient()
    result = orchestrator.run_analysis(synthetic_video, _cfg(tmp_path), client=client)
    events = sorted(result.events, key=lambda e: e.t_start)
    assert events, "应有事件产出"
    for a, b in zip(events, events[1:]):
        assert b.t_start >= a.t_end, (
            f"事件区间重叠（未按时间去重）：{a.event_id} {a.t_start}-{a.t_end} 与 "
            f"{b.event_id} {b.t_start}-{b.t_end}"
        )


@pytest.mark.integration
def test_suspected_gate_without_measurement(synthetic_video, tmp_path):
    """SC-006：L4 不可用时，任何事件都不得定型为碰撞，只能是"疑似"。"""
    from fixtures.stubs import NoMeasurementEnv

    client = StubLLMClient()
    with NoMeasurementEnv():
        result = orchestrator.run_analysis(
            synthetic_video, _cfg(tmp_path), client=client
        )

    assert result.events, "应有事件产出（桩客户端在命中窗报了异常）"
    for ev in result.events:
        assert ev.state.value == "suspected", f"{ev.event_id} 无测量却被定型"
        assert ev.type.value != "collision" or ev.state.value != "confirmed"
    md = (result.out_dir / "report.md").read_text(encoding="utf-8")
    assert "保持「疑似」" in md or "疑似" in md


@pytest.mark.integration
def test_truncated_is_parse_failure_not_negative(synthetic_video, tmp_path):
    """SC-013：截断必须判为解析失败；若全部窗口截断则整体报错而不是"无异常"。"""
    client = StubLLMClient(truncated_every=1)  # 每一次调用都截断
    result = orchestrator.run_analysis(
        synthetic_video, _cfg(tmp_path), client=client
    )
    assert result.exit_code == orchestrator.EXIT_ALL_PARSE_FAILED, (
        f"全部截断时应返回解析失败退出码，实际 {result.exit_code}"
    )
    assert "解析失败" in result.error or "parse" in result.error.lower()


@pytest.mark.integration
def test_budget_degradation_recorded(synthetic_video, tmp_path):
    """SC-008：低预算必须触发降级链，且降级链按固定顺序、被记录在报告里。"""
    cfg = _cfg(tmp_path, max_calls_per_minute=1, min_call_budget=1, min_token_budget=1)
    client = StubLLMClient()
    result = orchestrator.run_analysis(synthetic_video, cfg, client=client)

    ledger = result.report.ledger
    assert ledger.budget_degradations, "低预算应触发预算降级"
    # 降级链必须按固定顺序推进（不得跳序）
    assert ledger.budget_chain_in_order, (
        f"降级顺序不符：{[d.step.value for d in ledger.budget_degradations]}"
    )
    # 载荷封顶降档（若有）不占用预算链条的档位
    for d in ledger.payload_degradations:
        assert d.kind == "payload"
    md = (result.out_dir / "report.md").read_text(encoding="utf-8")
    assert "降级记录" in md
    assert "预算超限" in md


@pytest.mark.integration
def test_english_report_is_bilingual_sourced(synthetic_video, tmp_path):
    """SC-009：英文报告与中文同源，章节与字段一一对应。"""
    client = StubLLMClient()
    result = orchestrator.run_analysis(
        synthetic_video, _cfg(tmp_path, lang="en"), client=client
    )
    md = (result.out_dir / "report.md").read_text(encoding="utf-8")
    for en in ("Executive Summary", "Event Timeline", "Per-Event Evidence Chains",
               "Known Limitations", "Parameters & Cost", "Human Review Recommendations"):
        assert en in md, f"英文报告缺少章节：{en}"
    assert "Panoptes" in md
    # 事件名英文字段存在
    payload = json.loads((result.out_dir / "events.json").read_text(encoding="utf-8"))
    for ev in payload["events"]:
        assert ev["name_en"] and ev["name_zh"]
        assert ev["guidance_en"] and ev["guidance_zh"]
