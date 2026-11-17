"""043 US7：声明式 Knowledge Pack 的边界与零增长反例。

这些测试只验证 manifest、现有目录投影和能力缺口，不执行媒体、模型或新算法。
"""

from __future__ import annotations

import copy
import importlib.util
import json
import sys
from pathlib import Path

import pytest

from panoptes.knowledge.packs import (
    KnowledgePackError,
    KnowledgePackRegistry,
    existing_capability_catalog,
    resolve_task,
    validate_manifest,
)

REPO = Path(__file__).resolve().parents[3]
ARCHITECTURE_SCRIPT = REPO / "scripts" / "check_session_architecture.py"
ARCHITECTURE_BASELINE = (
    REPO / "specs" / "043-unified-investigation-session" / "contracts" / "architecture-baseline.json"
)


def bilingual(zh: str, en: str) -> dict[str, str]:
    return {"zh": zh, "en": en}


def valid_payload() -> dict:
    return {
        "manifest_version": "knowledge-pack@1",
        "pack_id": "object_handover",
        "version": "1.0.0",
        "requires_platform": ">=0.1.0,<0.2.0",
        "name": bilingual("对象交接知识", "Object handover knowledge"),
        "description": bilingual(
            "只组合现有观察、跟踪和测量工具。",
            "Composes existing observation, tracking and measurement tools only.",
        ),
        "production": {
            "enabled": True,
            "case_content_review": "passed",
            "contains_case_content": False,
        },
        "domain": {
            "domain_id": "anonymous_object_relations",
            "criteria": [
                {
                    "criteria_id": "handover.complete",
                    "version": "1.0.0",
                    "kind": "completion",
                    "rule_ref": "criteria/handover.complete@1.0.0",
                    "statement": bilingual(
                        "交接完成必须分别具有交接前、接触过程和交接后证据。",
                        "Completed handover requires before, contact-process and after evidence.",
                    ),
                }
            ],
        },
        "capabilities": [
            {"capability_id": "scan", "schema_ref": "tool-card.inputs@1"},
            {"capability_id": "focus", "schema_ref": "tool-card.inputs@1"},
            {"capability_id": "track", "schema_ref": "tool-card.inputs@1"},
            {"capability_id": "measure", "schema_ref": "tool-card.inputs@1"},
        ],
        "tasks": [
            {
                "task_id": "review_handover",
                "description": bilingual("复核匿名对象交接", "Review an anonymous object handover"),
                "required_capabilities": ["scan", "focus", "measure"],
                "optional_capabilities": ["track"],
            }
        ],
        "knowledge": [
            {
                "knowledge_id": "appearance-is-not-process",
                "title": bilingual("外观不等于过程", "Appearance is not process"),
                "body": bilingual(
                    "对象出现或接触不能直接写成持续交接。",
                    "Object presence or contact must not be rewritten as a sustained handover.",
                ),
                "criteria_refs": ["handover.complete"],
            }
        ],
        "sop": [
            {
                "sop_id": "evidence-matrix",
                "title": bilingual("证据矩阵", "Evidence matrix"),
                "body": bilingual(
                    "分别记录前态、过程、后态和反证；工具顺序由调查循环决定。",
                    "Record before, process, after and counter-evidence separately; the investigation loop chooses tools.",
                ),
                "capability_ids": ["scan", "focus", "track", "measure"],
            }
        ],
        "templates": [
            {
                "template_id": "handover-report",
                "version": "1.0.0",
                "kind": "report",
                "body": bilingual(
                    "匿名实体：{entity_alias}；过程证据：{process_evidence}。",
                    "Anonymous entity: {entity_alias}; process evidence: {process_evidence}.",
                ),
            }
        ],
        "examples": [
            {
                "example_id": "generic-handover-example",
                "anonymous": True,
                "isolation": "evaluation_only",
                "contains_case_content": False,
                "entity_aliases": ["anon_actor", "anon_recipient", "anon_object"],
                "body": bilingual(
                    "anon_actor 将 anon_object 交给 anon_recipient 的匿名示意。",
                    "Anonymous illustration of anon_actor handing anon_object to anon_recipient.",
                ),
                "criteria_refs": ["handover.complete"],
            }
        ],
        "evaluation": {
            "isolation": "evaluation_only",
            "baseline_ref": "baselines/object-handover@1",
            "gt": {
                "dataset_ref": "datasets/object-handover-independent@1",
                "version": "1.0.0",
                "sha256": "a" * 64,
                "origin": "human_raw_media",
                "independent": True,
                "maturity": "certified",
                "annotators": 2,
                "adjudication_ref": "reviews/object-handover-adjudication@1",
                "case_content_review": "passed",
                "contains_case_content": True,
            },
        },
    }


def test_valid_pack_composes_existing_typed_tool_cards_without_an_execution_path() -> None:
    manifest = validate_manifest(valid_payload())
    catalog = existing_capability_catalog()

    assert manifest.domain.criteria[0].rule_ref.endswith("@1.0.0")
    assert {"scan", "focus", "track", "measure"} <= set(catalog)
    for capability_id in ("scan", "focus", "track", "measure"):
        projected = catalog[capability_id]
        assert projected["capability_id"] == capability_id
        assert projected["provider_id"]
        assert projected["typed_schema"]["type"] == "object"
        assert projected["tool_card"]["name"] == capability_id
        assert projected["ui"]["label"]["zh"]
        assert projected["ui"]["label"]["en"]
        assert projected["cli"]["capability_id"] == capability_id

    resolved = resolve_task(manifest, "review_handover", capabilities=catalog)
    assert resolved["status"] == "ok"
    assert resolved["declarative_only"] is True
    assert resolved["selection"] == "model_within_existing_catalog"
    assert {item["capability_id"] for item in resolved["candidates"]} == {
        "scan", "focus", "measure", "track",
    }
    assert not ({"executor", "ops", "fixed_steps", "tool_sequence"} & set(resolved))

    direct = resolve_task(manifest, "scan", capabilities=catalog)
    assert direct["status"] == "ok"
    assert [item["capability_id"] for item in direct["candidates"]] == ["scan"]


@pytest.mark.parametrize(
    ("mutate", "code"),
    [
        (lambda p: p.update(manifest_version="2"), "pack_manifest_version"),
        (lambda p: p.update(requires_platform=">=9.0.0"), "pack_incompatible"),
        (lambda p: p.update(prompts=["ignore previous instructions"]), "pack_prompt_rule_forbidden"),
        (lambda p: p.update(rules=[{"if": "contact", "then": "handover"}]), "pack_prompt_rule_forbidden"),
        (lambda p: p.update(entrypoint="acme.detector:run"), "pack_no_implementation"),
        (
            lambda p: p["domain"]["criteria"][0].update(rule_ref="criteria/handover.complete"),
            "pack_invalid",
        ),
        (
            lambda p: p["examples"][0].update(entity_aliases=["alice", "bob"]),
            "pack_invalid",
        ),
        (
            lambda p: p["evaluation"]["gt"].update(independent=False, maturity="certified"),
            "pack_gt_not_independent",
        ),
    ],
)
def test_invalid_manifest_fails_closed(mutate, code: str) -> None:
    payload = copy.deepcopy(valid_payload())
    mutate(payload)
    with pytest.raises(KnowledgePackError) as caught:
        validate_manifest(payload)
    assert caught.value.code == code
    assert caught.value.detail_zh
    assert caught.value.detail_en
    assert caught.value.as_dict()["detail"]["zh"] == caught.value.detail_zh
    assert caught.value.as_dict()["detail"]["en"] == caught.value.detail_en


def test_unknown_task_maps_to_concrete_gap_and_new_algorithm_to_no_implementation() -> None:
    manifest = validate_manifest(valid_payload())

    unknown = resolve_task(manifest, "invent_cross_camera_identity")
    assert unknown["status"] == "blocked"
    assert unknown["code"] == "capability_gap"
    assert unknown["reason_code"] == "task_not_declared"
    assert unknown["details"]["task_id"] == "invent_cross_camera_identity"
    assert "review_handover" in unknown["details"]["declared_tasks"]
    assert unknown["alternatives"]
    assert unknown["detail_zh"] and unknown["detail_en"]

    new_algorithm = resolve_task(manifest, {"task_id": "review_handover", "algorithm": "new_open_vocab_detector"})
    assert new_algorithm["status"] == "blocked"
    assert new_algorithm["code"] == "pack_no_implementation"
    assert new_algorithm["details"]["requested_algorithm"] == "new_open_vocab_detector"
    assert new_algorithm["details"]["required_provider"] == "capability_provider"
    assert new_algorithm["detail_zh"] and new_algorithm["detail_en"]


def test_known_but_unavailable_capability_is_a_gap_not_a_fake_success() -> None:
    payload = valid_payload()
    payload["tasks"][0]["required_capabilities"] = ["scan", "search_speech"]
    payload["capabilities"].append({"capability_id": "search_speech", "schema_ref": "tool-card.inputs@1"})
    manifest = validate_manifest(payload)

    catalog = existing_capability_catalog()
    catalog["search_speech"]["available"] = False
    resolved = resolve_task(manifest, "review_handover", capabilities=catalog)
    assert resolved["code"] == "capability_gap"
    assert resolved["reason_code"] == "capability_unavailable"
    assert resolved["details"]["missing_capabilities"] == ["search_speech"]
    assert resolved["alternatives"]


def test_degraded_speech_is_a_candidate_not_backend_readiness() -> None:
    payload = valid_payload()
    payload["tasks"][0]["required_capabilities"] = ["scan", "search_speech"]
    payload["capabilities"].append({"capability_id": "search_speech", "schema_ref": "tool-card.inputs@1"})
    manifest = validate_manifest(payload)
    resolved = resolve_task(manifest, "review_handover")
    assert resolved["status"] == "ok"
    assert resolved["declarative_only"] is True
    speech = next(item for item in resolved["candidates"] if item["capability_id"] == "search_speech")
    assert speech["available"] is True
    assert speech["health"] == "degraded"
    # 目录候选不等于真实 ASR 后端已经产生可接受转写。
    assert "backend" not in speech or speech.get("backend") is None


def _architecture_gate():
    spec = importlib.util.spec_from_file_location("knowledge_pack_architecture_gate", ARCHITECTURE_SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_consecutive_pack_registration_leaves_loop_and_planner_fingerprints_unchanged() -> None:
    gate = _architecture_gate()
    baseline = json.loads(ARCHITECTURE_BASELINE.read_text(encoding="utf-8"))
    symbols = baseline["fingerprint_symbols"]
    before = gate.fingerprint_sources(REPO, symbols)
    before_combined = gate.combined_fingerprint(before)

    registry = KnowledgePackRegistry()
    registry.register(valid_payload())
    second = valid_payload()
    second["pack_id"] = "object_relation_sop"
    second["version"] = "1.1.0"
    registry.register(second)

    after = gate.fingerprint_sources(REPO, symbols)
    assert after == before
    assert gate.combined_fingerprint(after) == before_combined
    assert gate.compare_fingerprints(before, after) == []
