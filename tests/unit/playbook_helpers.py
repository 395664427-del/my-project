"""030 单测共用的最小合法 Playbook fixture。"""

from __future__ import annotations

import copy
from typing import Any

from panoptes.scenario.playbooks.schema import PackFlow


def payload() -> dict[str, Any]:
    return {
        "schema_version": "packflow@1",
        "flow_id": "demo.events",
        "version": "1.0.0",
        "pack_id": "demo_pack",
        "display_name": {"zh": "演示", "en": "Demo"},
        "description": {"zh": "演示流程", "en": "Demo flow"},
        "applicable_scenes": {
            "scene_types": ["road_traffic"],
            "camera_modes": ["fixed"],
            "day_night": ["any"],
            "negatives": [{"zh": "非道路场景不适用", "en": "Not applicable off-road"}],
            "example_questions": [{"zh": "有没有碰撞？", "en": "Any collision?"}],
        },
        "inputs": [{"name": "video", "type": "VideoRef", "required": True}],
        "outputs": [
            {"name": "events", "type": "EventSet", "required": True},
            {"name": "claims", "type": "ClaimSet", "required": True},
            {"name": "report", "type": "Report", "required": True},
        ],
        "evidence_contract": {
            "claim_kinds": ["collision"],
            "required_evidence": ["frame", "measurement", "model_quote"],
            "min_coverage": "fine",
            "fine_coverage_for_confirmed": True,
            "negative_findings": "required",
        },
        "budgets": {
            "max_cost_usd": 1.0,
            "max_wall_s": 60,
            "max_frames": 20,
            "max_calls": 4,
        },
        "claim_ceiling": "confirmed",
        "nodes": [
            {"id": "input", "type": "video.input", "operator": "tool", "layer": "free"},
            {
                "id": "scope",
                "type": "time.scope",
                "operator": "tool",
                "layer": "free",
                "needs": ["input"],
                "inputs": {"video": "$input.video"},
                "rationale": {"zh": "先定范围", "en": "Scope first"},
                "acceptance": {"zh": "窗口在时长内", "en": "Window within duration"},
            },
            {
                "id": "skill",
                "type": "skill.traffic",
                "operator": "tool",
                "layer": "measurement",
                "needs": ["scope"],
                "inputs": {"video": "$scope.video"},
                "rationale": {"zh": "先测量再定性", "en": "Measure before semantics"},
                "acceptance": {"zh": "事件有测量值", "en": "Events carry measurements"},
                "on_failure": {
                    "action": "degrade",
                    "fallback": "mark suspected",
                    "report_to": "report",
                },
            },
            {
                "id": "evidence",
                "type": "evidence.bind",
                "operator": "tool",
                "layer": "free",
                "needs": ["skill"],
                "inputs": {"events": "$skill.events"},
                "rationale": {"zh": "先绑证据", "en": "Bind evidence first"},
                "acceptance": {"zh": "Claim 有证据", "en": "Claims carry evidence"},
            },
            {
                "id": "claim",
                "type": "claim.emit",
                "operator": "tool",
                "layer": "free",
                "needs": ["evidence"],
                "inputs": {"events": "$skill.events", "evidence": "$evidence.evidence"},
                "rationale": {"zh": "证据之后才发 Claim", "en": "Emit claims after evidence"},
                "acceptance": {"zh": "结论不越级", "en": "Claim ceiling respected"},
                "on_failure": {"action": "stop", "report_to": "report"},
            },
            {
                "id": "report",
                "type": "report.compose",
                "operator": "tool",
                "layer": "free",
                "needs": ["claim"],
                "inputs": {"claims": "$claim.claims", "coverage": "$skill.coverage"},
                "rationale": {"zh": "最后出报告", "en": "Report last"},
                "acceptance": {"zh": "双语报告含覆盖", "en": "Bilingual report with coverage"},
            },
        ],
        "monitoring": {
            "progress": ["node.started", "node.finished"],
            "coverage": ["duration_ratio"],
            "conflicts": ["measurement_vs_model"],
            "stop_conditions": ["budget_exceeded"],
        },
        "provenance": {
            "source": "test",
            "confidence": "medium",
            "gt_ref": "",
            "known_limits": [{"zh": "单段视频", "en": "Single clip"}],
        },
    }


def flow(**overrides: Any) -> PackFlow:
    data = copy.deepcopy(payload())
    data.update(overrides)
    return PackFlow.model_validate(data)


def node(data: dict[str, Any], node_id: str) -> dict[str, Any]:
    for item in data["nodes"]:
        if item["id"] == node_id:
            return item
    raise KeyError(node_id)
