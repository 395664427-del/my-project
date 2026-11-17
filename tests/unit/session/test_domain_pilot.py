"""043 T145/T147/T148 offline-only candidate, certification and domain-pilot gates.

Every assertion in this module is a mechanism assertion.  It is deliberately not
real media/model quality evidence and cannot make a skill certified.
"""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator, FormatChecker

from panoptes.agent import run_events, skills
from panoptes.agent.session.budget import DIMENSIONS, BudgetLedger
from panoptes.agent.session.compound import (
    CompoundSkillExecutor,
    generic_compound_descriptors,
    traffic_report_candidate,
)
from panoptes.agent.session.invocation import (
    ExecutionOutcome,
    PlanRequest,
    ToolDescriptor,
    ToolInvocationWrapper,
)
from panoptes.capabilities.certification import (
    CERTIFICATION_REQUIREMENTS,
    evaluate_certification,
)
from panoptes.capabilities.registry import CapabilityDirectory
from panoptes.knowledge.packs import existing_capability_catalog, resolve_task, validate_manifest
from panoptes.platform.db import Database
from panoptes.providers.base import CapabilityGapError
from panoptes.providers.manifest import ProviderManifest

ROOT = Path(__file__).resolve().parents[3]
FEATURE = ROOT / "specs/043-unified-investigation-session"
TRAFFIC_DIR = ROOT / "skills/traffic_report"
PILOT_DIR = ROOT / "skills/temporal_relation_pilot"
PILOT_EVAL = FEATURE / "eval/domain-pilot/evaluation.json"
BASELINE_IDS = [
    "single_frame",
    "uniform_frames",
    "fixed_window_pipeline",
    "dense_full_clip",
    "no_memory",
    "no_index",
    "no_verifier",
]


def _json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _usage(**changes: float | None) -> dict:
    value: dict[str, float | None] = {dimension: 0 for dimension in DIMENSIONS}
    value.update(changes)
    value["unknown_dimensions"] = [key for key in DIMENSIONS if value[key] is None]
    return value


def _coverage_intent() -> dict:
    return {
        "question_id": "q_traffic",
        "partition": "sampled",
        "window": {
            "t_start": 0.0,
            "t_end": 2.0,
            "timebase_id": "tb_demo",
            "timebase_version": "decoded-v1",
        },
        "roi": {
            "kind": "full_frame",
            "coordinate_space": "not_applicable",
            "bbox": None,
            "polygon": None,
            "frame_width": 1280,
            "frame_height": 720,
            "srid": None,
            "target_entity_ids": [],
            "target_tracklet_ids": [],
        },
        "modality": "visual",
        "max_gap_target_s": 1.0,
        "semantic_required": True,
        "measurement_required": False,
    }


def _request(capability_id: str, key: str) -> PlanRequest:
    return PlanRequest(
        working_set_revision=1,
        question_id="q_traffic",
        hypothesis_id="hyp_traffic",
        capability_id=capability_id,
        arguments={},
        why={"zh": f"交通候选需要执行 {key}。", "en": f"The traffic candidate needs {key}."},
        expected_evidence_gain={
            "zh": f"由 {capability_id} 写入对应阶段的实际结果。",
            "en": f"Write the actual stage result through {capability_id}.",
        },
        gap_kind="delivery",
        estimated_usage=_usage(),
        estimated_budget_left=_usage(model_calls=10, input_tokens=1000),
        coverage_intent=_coverage_intent(),
        idempotency_key=key,
    )


def _tool(capability_id: str) -> ToolDescriptor:
    return ToolDescriptor(
        capability_id=capability_id,
        capability_version="1.0.0",
        provider_id="builtin.offline.test",
        provider_version="1.0.0",
        input_schema={"type": "object", "additionalProperties": False},
        handler=lambda _args: ExecutionOutcome(result={"status": "succeeded"}),
    )


def test_traffic_candidate_reuses_pipeline_family_without_adding_a_sixth_descriptor() -> None:
    candidate = traffic_report_candidate()
    descriptors = generic_compound_descriptors()
    by_id = {item.capability_id: item for item in descriptors}

    assert len(descriptors) == 5
    assert candidate.status == "candidate"
    assert candidate.certified is False
    assert candidate.descriptor == by_id["compound.pipeline.p0_p6"]
    assert candidate.descriptor.step_capability_ids == tuple(f"pipeline.p{index}" for index in range(7))
    manifest = _json(TRAFFIC_DIR / "manifest.json")
    assert manifest["maturity"] == "candidate"
    assert manifest["compound"]["capability_id"] == candidate.descriptor.capability_id
    assert manifest["compound"]["step_capability_ids"] == list(candidate.descriptor.step_capability_ids)
    assert manifest["certification"]["accepted_evidence_tasks"] == ["T147", "T159"]


def test_traffic_internal_steps_are_actual_children_in_the_same_041_trace(tmp_path: Path) -> None:
    candidate = traffic_report_candidate()
    children = [_tool(capability_id) for capability_id in candidate.descriptor.step_capability_ids]
    db = Database(tmp_path / "traffic-candidate.db")
    wrapper = ToolInvocationWrapper(
        db,
        tenant_id="tenant_demo",
        user_id="user_demo",
        trace_id="trc_traffic_candidate",
        run_id="run_traffic_candidate",
        turn_id="turn_traffic_candidate",
        investigation_id="inv_traffic_candidate",
        tools=children,
        ledger=BudgetLedger(
            "inv_traffic_candidate",
            limits={dimension: 100_000 for dimension in DIMENSIONS},
            as_of="2026-11-17T00:00:00Z",
        ),
        config_hash="cfg_traffic_candidate",
    )
    executor = CompoundSkillExecutor(wrapper)
    wrapper.tools[candidate.descriptor.capability_id] = executor.as_tool_descriptor(candidate.descriptor)
    parent = wrapper.plan(_request(candidate.descriptor.capability_id, "traffic.parent"))
    terminal = executor.execute(
        parent["invocation_id"],
        steps=[
            _request(capability_id, f"traffic.child.{capability_id}")
            for capability_id in candidate.descriptor.step_capability_ids
        ],
    )

    assert terminal["execution_status"] == "succeeded"
    events = run_events.read_trace(db, "tenant_demo", "user_demo", "trc_traffic_candidate")
    child_planned = [
        event for event in events
        if event["event_type"] == "planned" and event["parent_invocation_id"] == parent["invocation_id"]
    ]
    child_executed = [
        event for event in events
        if event["event_type"] == "executed" and event["parent_invocation_id"] == parent["invocation_id"]
    ]
    assert len(child_planned) == len(child_executed) == 7
    assert {event["trace_id"] for event in [*child_planned, *child_executed]} == {"trc_traffic_candidate"}
    assert {event["run_id"] for event in [*child_planned, *child_executed]} == {"run_traffic_candidate"}
    parent_result = next(
        event["payload"]["result"] for event in events
        if event["event_type"] == "finished" and event["invocation_id"] == parent["invocation_id"]
    )
    assert [step["capability_id"] for step in parent_result["steps"]] == list(
        candidate.descriptor.step_capability_ids,
    )
    assert all(step["execution_status"] == "succeeded" for step in parent_result["steps"])


def _details(requirement: str, evidence_ids: list[str]) -> dict:
    common = {
        "independent_gt": {
            "dataset_ref": "datasets/domain-independent@1",
            "origin": "human_raw_media",
            "system_output_seen": False,
            "annotators": 2,
            "adjudication_ref": "reviews/domain-adjudication@1",
            "frozen": True,
            "source_group_leak_count": 0,
        },
        "simple_baselines": {
            "baseline_ids": BASELINE_IDS,
            "same_model": True,
            "same_budget": True,
            "fresh_protocol": True,
            "strongest_baseline_id": "dense_full_clip",
            "paired_report_ref": "var/eval/domain/report.json",
            "source_group_cluster_ci": True,
            "equivalent_gates": {"SC-003": "passed", "SC-008": "passed", "SC-009": "passed", "SC-020": "passed"},
        },
        "bilingual": {
            "zh_artifact_ref": "artifacts/report.zh.md",
            "en_artifact_ref": "artifacts/report.en.md",
            "coverage": 1.0,
            "review_status": "passed",
        },
        "human_review": {
            "reviewer_id": "reviewer-independent-01",
            "independent_reviewer": True,
            "content_reads": ["artifacts/frame-001.jpg", "artifacts/measurements.json"],
            "verdict": "passed",
            "review_record_ref": "reviews/content-001.json",
        },
        "canary": {
            "canary_ref": "var/eval/domain/canary.json",
            "cohort_ref": "tenant-cohort-canary-01",
            "status": "passed",
            "parity_status": "passed",
            "rollback_ready": True,
        },
        "rollback": {
            "rollback_plan_ref": "reviews/rollback-plan@1",
            "drill_ref": "var/eval/domain/rollback-drill.json",
            "evidence_preserved": True,
            "single_executor_restored": True,
            "status": "passed",
        },
        "evidence_inventory": {
            "entries": [
                {
                    "evidence_id": evidence_id,
                    "artifact_ref": f"var/eval/domain/{evidence_id.removeprefix('ev_')}/evidence.json",
                    "sha256": "a" * 64,
                }
                for evidence_id in evidence_ids
            ],
            "config_hash": "cfg-domain-real-001",
            "raw_results_ref": "var/eval/domain/predictions.jsonl",
            "complete": True,
        },
    }
    return common[requirement]


def _evidence(
    requirement: str,
    *,
    source: str = "real_execution",
    task_id: str = "T159",
    evidence_ids: list[str] | None = None,
) -> dict:
    evidence_id = f"ev_{requirement}"
    return {
        "evidence_id": evidence_id,
        "requirement": requirement,
        "task_id": task_id,
        "source": source,
        "run_ref": f"var/eval/domain/{requirement}/run.json",
        "artifact_ref": f"var/eval/domain/{requirement}/evidence.json",
        "sha256": "a" * 64,
        "status": "passed",
        "details": _details(requirement, evidence_ids or []),
    }


def _full_evidence(*, source: str = "real_execution") -> list[dict]:
    ids = [f"ev_{requirement}" for requirement in CERTIFICATION_REQUIREMENTS if requirement != "evidence_inventory"]
    return [
        _evidence(requirement, source=source, evidence_ids=ids)
        for requirement in CERTIFICATION_REQUIREMENTS
    ]


def test_empty_or_partial_real_evidence_never_grants_certified() -> None:
    empty = evaluate_certification("traffic_report", [])
    assert empty.status == "candidate"
    assert empty.certified is False
    assert empty.gate_status == "BLOCKED"
    assert set(empty.missing_requirements) == set(CERTIFICATION_REQUIREMENTS)

    partial = evaluate_certification(
        "traffic_report",
        [item for item in _full_evidence() if item["requirement"] != "human_review"],
    )
    assert partial.certified is False
    assert partial.gate_status == "BLOCKED"
    assert list(partial.missing_requirements) == ["human_review", "evidence_inventory"]


def test_mechanism_tests_cannot_auto_certify_even_with_complete_shaped_inventory() -> None:
    decision = evaluate_certification("traffic_report", _full_evidence(source="mechanism_test"))
    assert decision.status == "candidate"
    assert decision.certified is False
    assert decision.gate_status == "BLOCKED"
    assert set(decision.missing_requirements) == set(CERTIFICATION_REQUIREMENTS)
    assert all(item.status == "rejected" for item in decision.checklist)
    assert all("real T147/T159" in reason["en"] for item in decision.checklist for reason in item.reasons)


def test_wrong_task_and_non_independent_gt_are_fail_closed() -> None:
    wrong_task = _evidence("independent_gt", task_id="T145")
    decision = evaluate_certification("traffic_report", [wrong_task])
    assert decision.certified is False
    assert decision.checklist[0].status == "rejected"

    self_generated = _evidence("independent_gt")
    self_generated["details"].update(origin="platform_output", system_output_seen=True, annotators=1)
    decision = evaluate_certification("traffic_report", [self_generated])
    assert decision.certified is False
    assert list(decision.missing_requirements) == list(CERTIFICATION_REQUIREMENTS)


def test_skill_directories_remain_declarative_and_loadable_by_existing_catalog() -> None:
    loaded, errors = skills.load_skills(ROOT / "skills", known_tools=skills.known_tool_names())
    assert errors == []
    names = {item.name for item in loaded}
    assert {"sports_count", "traffic_report", "temporal_relation_pilot"} <= names
    traffic = next(item for item in loaded if item.name == "traffic_report")
    assert traffic.report_template == "report_template.md"
    pilot = next(item for item in loaded if item.name == "temporal_relation_pilot")
    assert set(pilot.tools) <= {"scan", "focus", "track", "measure"}


def test_domain_pack_composes_existing_tools_but_real_relation_task_has_capability_gap() -> None:
    manifest = validate_manifest(_json(PILOT_DIR / "pack.json"))
    catalog = existing_capability_catalog()
    observed = resolve_task(manifest, "observe_temporal_window", capabilities=catalog)
    assert observed["status"] == "ok"
    assert observed["declarative_only"] is True
    assert observed["selection"] == "model_within_existing_catalog"
    assert {item["capability_id"] for item in observed["candidates"]} == {"scan", "focus", "track", "measure"}

    relation = resolve_task(manifest, "review_temporal_relation", capabilities=catalog)
    assert relation["status"] == "blocked"
    assert relation["code"] == "capability_gap"
    assert relation["reason_code"] == "capability_unavailable"
    assert relation["details"]["missing_capabilities"] == ["video.interaction.measure"]
    assert relation["details"]["required_provider"] == "capability_provider"
    assert not ({"executor", "ops", "fixed_steps", "tool_sequence"} & set(relation))


def test_provider_manifest_is_real_schema_but_undeployed_draft_and_capability_gap() -> None:
    payload = _json(PILOT_DIR / "provider.json")
    provider = ProviderManifest.model_validate(payload)
    schema = _json(FEATURE / "contracts/provider-manifest.schema.json")
    errors = list(Draft202012Validator(schema, format_checker=FormatChecker()).iter_errors(provider.to_dict()))
    assert not errors, "; ".join(error.message for error in errors)
    assert provider.status == "draft"
    assert provider.quality_gate.status == "pending"
    assert provider.invocation.health.status == "unavailable"
    assert provider.implementation.artifact_ref.startswith("not-deployed://")
    assert provider.tool_card()["certified_eligible"] is False

    directory = CapabilityDirectory(tenant_id="tenant_demo", user_id="user_demo")
    projected = directory.register_provider(provider)
    assert projected["status"] == "draft"
    assert projected["availability"] == "capability_gap"
    assert projected["available"] is False
    assert projected["executable"] is False
    with pytest.raises(CapabilityGapError) as caught:
        directory.resolve_provider(provider.capability_id)
    assert caught.value.gap.code == "provider_not_active"


def test_independent_evaluation_config_is_blocked_and_has_no_fake_gt_or_results() -> None:
    config = _json(PILOT_EVAL)
    assert config["status"] == "BLOCKED"
    assert config["certification_eligible"] is False
    assert config["independent_gt"]["status"] == "MISSING"
    assert config["independent_gt"]["cases"] == []
    assert config["independent_gt"]["case_count"] == 0
    assert config["results"]["status"] == "NOT_RUN"
    assert config["results"]["predictions"] == []
    assert config["provider"]["status"] == "draft"
    assert config["provider"]["availability"] == "capability_gap"
    assert set(config["baselines"]["registered"]) == set(BASELINE_IDS)
    assert config["baselines"]["fresh_valid"] == [
        "single_frame", "uniform_frames", "fixed_window_pipeline", "dense_full_clip", "no_index", "no_verifier",
    ]


def _architecture_gate():
    path = ROOT / "scripts/check_session_architecture.py"
    spec = importlib.util.spec_from_file_location("domain_pilot_architecture_gate", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_candidate_pack_and_draft_provider_change_no_loop_or_planner_fingerprint() -> None:
    gate = _architecture_gate()
    baseline = _json(FEATURE / "contracts/architecture-baseline.json")
    symbols = baseline["fingerprint_symbols"]
    before = gate.fingerprint_sources(ROOT, symbols)
    combined = gate.combined_fingerprint(before)

    candidate = traffic_report_candidate()
    pack = validate_manifest(_json(PILOT_DIR / "pack.json"))
    ProviderManifest.model_validate(_json(PILOT_DIR / "provider.json"))
    resolve_task(pack, "observe_temporal_window")
    evaluate_certification(candidate.skill_id, [])

    after = gate.fingerprint_sources(ROOT, symbols)
    assert after == before
    assert gate.combined_fingerprint(after) == combined
    assert gate.compare_fingerprints(before, after) == []
    compound_findings = gate.scan_source(
        (ROOT / "src/panoptes/agent/session/compound.py").read_text(encoding="utf-8"),
        "src/panoptes/agent/session/compound.py",
    )
    assert not {
        "planner_unit", "react_pre_planner", "run_store_declaration", "run_store_writer",
        "second_authoritative_writer", "state_writer", "cost_writer",
    } & {finding.rule for finding in compound_findings}


pytestmark = pytest.mark.unit
