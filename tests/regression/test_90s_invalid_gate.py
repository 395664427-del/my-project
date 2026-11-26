"""P0-4 红灯回归：90 秒真实失败样本（测量无效不得写成"未接触"）。

数据来源：``docs/upgrade-v2/evidence/90s/events.json`` 的脱敏副本？
—— 事件原文在 ``runs/`` 下不入库；这里用同目录 ``run_log.json`` + 仓库内已有的
事件 JSON 副本。为保持测试可离线、可复现，事件 JSON 也复制到证据目录。

断言（对应宪法 I/V 与计划 P0-4）：
1. 测量无效的疑似事件，摘要/时间线/标题不得写「未接触」；
2. 质量门禁必须能指出"已存储分类仍在断言未接触"的旧数据；
3. 三元组不全的事件不得进入正文（只能进「已知局限」）。
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from panoptes.models.budget import BudgetLedger
from panoptes.models.event import Event
from panoptes.models.evidence import Evidence
from panoptes.models.profile import AnalysisPlan, VideoProfile
from panoptes.models.report import Report
from panoptes.pipeline.orchestrator import _quality_gates
from panoptes.pipeline.p6_report import render_markdown

EVIDENCE = Path(__file__).resolve().parents[2] / "docs" / "upgrade-v2" / "evidence" / "90s"
EVENTS = EVIDENCE / "events.json"
RUN_LOG = EVIDENCE / "run_log.json"


def _load_events() -> list[Event]:
    assert EVENTS.is_file(), f"缺少 90 秒事件副本：{EVENTS}"
    payload = json.loads(EVENTS.read_text(encoding="utf-8"))
    return [Event.model_validate(item) for item in payload["events"]]


def _report(events: list[Event], lang: str = "zh") -> Report:
    return Report(
        lang=lang,
        profile=VideoProfile(
            video_id="xichengzhihun_90s", path="evidence", n_frames=2700,
            fps=30, width=1280, height=720,
        ),
        plan=AnalysisPlan(window_s=5.0, stride_s=2.0, fps=2, width=640),
        events=events,
        ledger=BudgetLedger(
            video_duration_s=90.0, max_calls_per_minute=40,
            max_input_tokens_per_minute=400_000,
        ),
    )


def _section(md: str, start: str, end: str) -> str:
    match = re.search(rf"^{re.escape(start)}(.*?)^{re.escape(end)}", md, flags=re.M | re.S)
    assert match, f"报告缺少 {start} 与 {end} 之间的小节"
    return match.group(1)


@pytest.fixture(scope="module")
def events() -> list[Event]:
    return _load_events()


def test_artifact_facts_are_five_invalid_zero_confirmed() -> None:
    log = json.loads(RUN_LOG.read_text(encoding="utf-8"))
    gates = log.get("quality_gates") or {}
    assert gates.get("measurement_invalid_events") == 5, gates
    assert gates.get("confirmed") == 0, gates


def test_all_events_have_invalid_measurement(events: list[Event]) -> None:
    assert len(events) == 5
    assert all(
        e.evidence.measurement is not None
        and e.evidence.measurement.validity.value == "invalid"
        for e in events
    )


def test_summary_and_timeline_never_claim_no_contact(events: list[Event]) -> None:
    md = render_markdown(_report(events), lang="zh")
    summary = _section(md, "## 一、执行摘要", "## 二、事件时间线")
    timeline = _section(md, "## 二、事件时间线", "## 三、逐事件证据链")
    assert "未接触" not in summary, "执行摘要把测量无效写成了「未接触」"
    assert "未接触" not in timeline, "事件时间线把测量无效写成了「未接触」"


def test_event_headings_never_claim_no_contact(events: list[Event]) -> None:
    md = render_markdown(_report(events), lang="zh")
    headings = [line for line in md.splitlines() if line.startswith("### evt_")]
    assert headings, "报告缺少逐事件小节"
    bad = [line for line in headings if "未接触" in line]
    assert not bad, f"测量无效的事件标题仍在断言未接触：{bad}"


def test_quality_gate_flags_stored_no_contact_claims(events: list[Event]) -> None:
    """旧产物/外部事件仍带「未接触」分类时，门禁必须可见并拒绝 body_ready。"""
    gates = _quality_gates(events)
    assert gates["invalid_measurement_no_contact_claims"] == 5, gates
    assert gates["body_ready"] is False, gates


def test_non_reportable_events_stay_out_of_body(events: list[Event]) -> None:
    """三元组不全的事件只能进「已知局限」，不得进入时间线/正文。"""
    stripped = []
    for event in events:
        evidence = event.evidence
        stripped.append(
            event.model_copy(
                update={
                    "evidence": Evidence(
                        frames=list(evidence.frames),
                        measurement=evidence.measurement,
                        model_quotes=[],
                    )
                }
            )
        )
    md = render_markdown(_report(stripped), lang="zh")
    timeline = _section(md, "## 二、事件时间线", "## 三、逐事件证据链")
    limitations = md.split("## 四、已知局限", 1)[1]
    for event in stripped:
        assert event.event_id not in timeline, f"{event.event_id} 不可报告却进入时间线"
        assert event.event_id in limitations, f"{event.event_id} 未登记进已知局限"
