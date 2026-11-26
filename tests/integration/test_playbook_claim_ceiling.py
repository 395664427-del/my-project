"""030 T035：Claim 上限在运行时被强制（SC-011）。

三个面用同一份 IR 语义、不同 `claim_ceiling` 与不同 fake handler 构造：

1. **pipeline 面**（`claim_ceiling=confirmed`）：测量给出 `confirmed` → 允许通过；
2. **agent 面**（`claim_ceiling=suspected`）：即便事件自称 `confirmed`，运行时也拒绝，
   越级 Claim 一条都不入 trace，并留下可定位的 `claim_rejections`；
3. **测量 vs 语义冲突**：两边原话**并列保留**，不做“谁对谁错”的裁决，也不因冲突改级别。

handler 是假的（这里测的是执行器与真实 `claim.emit` 适配器的语义），不涉及真实视频或模型。
"""

from __future__ import annotations

from typing import Any

from panoptes.agent.playbook.execute import execute_flow
from panoptes.scenario.playbooks.schema import PackFlow

MEASURED_EVENT: dict[str, Any] = {
    "event_id": "e1",
    "t_start": 1.0,
    "t_end": 2.5,
    "state": "confirmed",
    "type": "collision",
    "evidence": {
        "frames": ["frame_0001.jpg"],
        "measurement": {
            "verdict": "collision",
            "impact_detected": True,
            "validity": "valid",
            "gap_px_end": 0.0,
        },
        "model_quotes": ["两车在 17.5s 发生接触"],
    },
}


def flow_payload(*, claim_ceiling: str) -> dict[str, Any]:
    return {
        "schema_version": "packflow@1",
        "flow_id": "demo.events",
        "version": "1.0.0",
        "pack_id": "demo_pack",
        "display_name": {"zh": "演示", "en": "Demo"},
        "description": {"zh": "Claim 上限演示", "en": "Claim ceiling demo"},
        "applicable_scenes": {
            "scene_types": ["road_traffic"],
            "camera_modes": ["fixed"],
            "day_night": ["any"],
            "negatives": [{"zh": "非道路场景不适用", "en": "Not applicable off-road"}],
            "example_questions": [{"zh": "有没有碰撞？", "en": "Any collision?"}],
        },
        "inputs": [{"name": "video", "type": "VideoRef", "required": True}],
        "outputs": [{"name": "claims", "type": "ClaimSet", "required": True}],
        "evidence_contract": {
            "claim_kinds": ["collision"],
            "required_evidence": ["frame", "measurement", "model_quote"],
            "min_coverage": "fine",
            "fine_coverage_for_confirmed": True,
            "negative_findings": "required",
        },
        "budgets": {"max_cost_usd": 1.0, "max_wall_s": 60, "max_frames": 20, "max_calls": 4},
        "claim_ceiling": claim_ceiling,
        "nodes": [
            {
                "id": "skill",
                "type": "skill.traffic",
                "operator": "tool",
                "layer": "measurement",
                "rationale": {"zh": "先测量再定性", "en": "Measure before semantics"},
                "acceptance": {"zh": "事件带测量", "en": "Events carry measurement"},
                "on_failure": {"action": "degrade", "report_to": "claims"},
            },
            {
                "id": "claim",
                "type": "claim.emit",
                "operator": "tool",
                "layer": "free",
                "needs": ["skill"],
                "inputs": {"events": "$skill.events"},
                "rationale": {"zh": "证据之后才发 Claim", "en": "Emit claims after evidence"},
                "acceptance": {"zh": "结论不越级", "en": "Claim ceiling respected"},
                "on_failure": {"action": "stop", "report_to": "claims"},
            },
        ],
        "monitoring": {
            "progress": ["node.started", "node.finished"],
            "coverage": ["duration_ratio"],
            "conflicts": ["measurement_vs_model"],
            "stop_conditions": ["budget_exceeded"],
        },
        "provenance": {"source": "test", "confidence": "medium"},
    }


def measured_handlers(event: dict[str, Any]) -> dict[str, Any]:
    """确定性管线面的 fake handler：事件带真实测量三元组。"""

    def skill(_node, _inputs):
        return {"events": [event], "coverage": {"duration_ratio": 1.0, "fine_ratio": 1.0}}

    return {"skill.traffic": skill}


def test_pipeline_face_confirmed_is_allowed():
    source = PackFlow.model_validate(flow_payload(claim_ceiling="confirmed"))
    trace = execute_flow(source, measured_handlers(MEASURED_EVENT), {"video": "v1"})
    assert trace.status == "ok", trace.as_dict()
    assert trace.claim_ceiling == "confirmed"
    # 真实 claim.emit 适配器沿用事件状态；上限允许，所以 confirmed 通过
    assert [claim["status"] for claim in trace.claims] == ["confirmed"]
    assert trace.claim_rejections == []
    claim_node = next(item for item in trace.results if item.node_id == "claim")
    assert claim_node.output["claims"][0]["evidence_complete"] is False  # 未绑证据节点，如实


def test_agent_face_confirmed_is_rejected_at_runtime():
    source = PackFlow.model_validate(flow_payload(claim_ceiling="suspected"))
    trace = execute_flow(source, measured_handlers(MEASURED_EVENT), {"video": "v1"})
    assert trace.status == "failed"
    # 越级 Claim 一条都不入 trace（原子拒绝），且能定位到节点/Claim/上限
    assert trace.claims == []
    assert len(trace.claim_rejections) == 1
    rejection = trace.claim_rejections[0]
    assert rejection["node_id"] == "claim"
    assert rejection["claim_id"] == "claim_e1"
    assert rejection["code"] == "claim_ceiling_exceeded"
    assert rejection["claim_ceiling"] == "suspected"
    claim_node = next(item for item in trace.results if item.node_id == "claim")
    assert claim_node.status == "failed"
    assert claim_node.code == "claim_ceiling_exceeded"
    assert "claim_ceiling_exceeded" in claim_node.error


def test_measurement_and_model_conflict_are_kept_side_by_side():
    conflict_event = {
        **MEASURED_EVENT,
        # 事件在 agent 面按 suspected 发出（上限不是 confirmed），但测量与模型原话冲突。
        "state": "suspected",
        # 同一事件：测量说接触，模型原话说不接触。两边都必须进 trace，不得互相覆盖。
        "evidence": {
            **MEASURED_EVENT["evidence"],
            "model_quotes": ["画面中两车未见接触"],
        },
    }
    source = PackFlow.model_validate(flow_payload(claim_ceiling="suspected"))
    trace = execute_flow(source, measured_handlers(conflict_event), {"video": "v1"})

    assert trace.status == "ok"  # 冲突本身不构成执行失败
    assert len(trace.conflicts) == 1
    conflict = trace.conflicts[0]
    assert conflict["kind"] == "measurement_vs_model"
    assert conflict["measurement"]["verdict"] == "collision"
    assert conflict["measurement"]["impact_detected"] is True
    assert conflict["model_quotes"] == ["画面中两车未见接触"]
    assert "不自动判定" in conflict["resolution"]
    assert conflict["method"] == "negation_keyword_heuristic"
    # 冲突不改变 Claim 级别：仍是 suspected（不是 confirmed，也不是被抹掉）
    assert [claim["status"] for claim in trace.claims] == ["suspected"]


def test_confirmed_event_on_agent_face_never_leaks_into_report_claims():
    """agent 面被拒后，report 类下游拿不到任何 confirmed Claim。"""
    payload = flow_payload(claim_ceiling="suspected")
    payload["nodes"].append({
        "id": "report",
        "type": "report.compose",
        "operator": "tool",
        "layer": "free",
        "needs": ["claim"],
        "inputs": {"claims": "$claim.claims", "coverage": "$skill.coverage"},
        "rationale": {"zh": "最后出报告", "en": "Report last"},
        "acceptance": {"zh": "双语报告", "en": "Bilingual report"},
        "on_failure": {"action": "degrade", "report_to": "report"},
    })
    source = PackFlow.model_validate(payload)
    trace = execute_flow(source, measured_handlers(MEASURED_EVENT), {"video": "v1"})
    report = next(item for item in trace.results if item.node_id == "report")
    assert report.status == "skipped"
    assert trace.claims == []
