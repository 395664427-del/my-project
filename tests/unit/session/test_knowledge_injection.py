"""043 US7：知识注入的生产/评测隔离、双语声明与撤回传播。"""

from __future__ import annotations

import copy

from panoptes.knowledge.packs import KnowledgePackRegistry


def bilingual(zh: str, en: str) -> dict[str, str]:
    return {"zh": zh, "en": en}


def valid_payload() -> dict:
    return {
        "manifest_version": "knowledge-pack@1",
        "pack_id": "object_handover",
        "version": "1.0.0",
        "requires_platform": ">=0.1.0,<0.2.0",
        "name": bilingual("对象交接知识", "Object handover knowledge"),
        "description": bilingual("声明式知识", "Declarative knowledge"),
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
                    "statement": bilingual("完成需要前中后证据", "Completion needs before/process/after evidence"),
                }
            ],
        },
        "capabilities": [
            {"capability_id": "scan", "schema_ref": "tool-card.inputs@1"},
            {"capability_id": "focus", "schema_ref": "tool-card.inputs@1"},
        ],
        "tasks": [
            {
                "task_id": "review_handover",
                "description": bilingual("交接复核", "Handover review"),
                "required_capabilities": ["scan", "focus"],
                "optional_capabilities": [],
            }
        ],
        "knowledge": [
            {
                "knowledge_id": "appearance-is-not-process",
                "title": bilingual("外观不等于过程", "Appearance is not process"),
                "body": bilingual("接触不能自动写成交接过程。", "Contact does not prove a handover process."),
                "criteria_refs": ["handover.complete"],
            }
        ],
        "sop": [],
        "templates": [],
        "examples": [
            {
                "example_id": "evaluation-example",
                "anonymous": True,
                "isolation": "evaluation_only",
                "contains_case_content": False,
                "entity_aliases": ["anon_actor", "anon_object"],
                "body": bilingual(
                    "anon_actor 与 anon_object 的匿名评测示例。",
                    "Anonymous evaluation example with anon_actor and anon_object.",
                ),
                "criteria_refs": ["handover.complete"],
            }
        ],
        "evaluation": {
            "isolation": "evaluation_only",
            "baseline_ref": "baselines/object-handover@1",
            "gt": {
                "dataset_ref": "datasets/independent-handover@1",
                "version": "1.0.0",
                "sha256": "b" * 64,
                "origin": "human_raw_media",
                "independent": True,
                "maturity": "certified",
                "annotators": 2,
                "adjudication_ref": "reviews/handover@1",
                "case_content_review": "passed",
                "contains_case_content": True,
            },
        },
    }


def test_production_injection_excludes_examples_and_gt_but_keeps_bilingual_trace() -> None:
    registry = KnowledgePackRegistry()
    registry.register(valid_payload())

    zh = registry.inject(context="production", lang="zh")
    en = registry.inject(context="production", lang="en")
    declaration = zh.declaration()

    assert "接触不能自动写成交接过程" in zh.text()
    assert "Contact does not prove a handover process" in en.text()
    assert "anon_actor" not in zh.text()
    assert "datasets/independent-handover" not in zh.text()
    assert declaration["schema_version"] == "knowledge-injection@1"
    assert declaration["context"] == "production"
    assert declaration["packs"][0]["pack_id"] == "object_handover"
    assert declaration["packs"][0]["version"] == "1.0.0"
    assert declaration["packs"][0]["rule_refs"] == ["criteria/handover.complete@1.0.0"]
    assert declaration["chars"] == len(zh.text())
    assert declaration["versions"]
    assert declaration["evaluation"]["content_injected"] is False
    assert declaration["evaluation"]["production_access"] == "forbidden"
    gt = declaration["evaluation"]["packs"][0]["gt"]
    assert gt["maturity"] == "certified"
    assert gt["independent"] is True
    assert gt["certification_eligible"] is True
    assert declaration["trace"]["declaration_zh"] == zh.note("zh")
    assert declaration["trace"]["declaration_en"] == zh.note("en")
    assert "object_handover@1.0.0" in zh.note("zh")
    assert "object_handover@1.0.0" in en.note("en")
    assert f"chars {en.chars}/4000" in en.note("en")


def test_evaluation_context_may_use_anonymous_examples_but_never_injects_gt_answers() -> None:
    registry = KnowledgePackRegistry()
    registry.register(valid_payload())

    injection = registry.inject(context="evaluation", lang="en")
    declaration = injection.declaration()

    assert "anon_actor" in injection.text()
    assert "datasets/independent-handover" not in injection.text()
    assert declaration["context"] == "evaluation"
    assert declaration["evaluation"]["packs"][0]["examples_injected"] is True
    assert declaration["evaluation"]["packs"][0]["gt"]["dataset_ref"] == "datasets/independent-handover@1"
    assert declaration["evaluation"]["content_injected"] is False


def test_withdrawal_removes_all_injection_and_preserves_bilingual_reason() -> None:
    registry = KnowledgePackRegistry()
    registry.register(valid_payload())
    before = registry.inject(context="evaluation")
    assert before.used_ids

    record = registry.withdraw(
        "object_handover",
        reason=bilingual("判据被独立复核否决", "The criterion was rejected by independent review"),
        actor="reviewer-1",
        withdrawal_id="withdrawal-1",
        at="2026-11-17T00:00:00+00:00",
    )
    after = registry.inject(context="evaluation")
    declaration = after.declaration()

    assert record["withdrawal_id"] == "withdrawal-1"
    assert after.text() == ""
    assert after.used_ids == ()
    assert set(before.used_ids) <= set(declaration["dropped_ids"])
    assert declaration["withdrawals"][0]["pack_id"] == "object_handover"
    assert declaration["withdrawals"][0]["version"] == "1.0.0"
    assert declaration["withdrawals"][0]["reason"]["zh"] == "判据被独立复核否决"
    assert declaration["withdrawals"][0]["reason"]["en"] == "The criterion was rejected by independent review"
    assert declaration["withdrawals"][0]["actor"] == "reviewer-1"
    assert declaration["withdrawals"][0]["at"] == "2026-11-17T00:00:00+00:00"
    assert "撤回" in after.note("zh")
    assert "withdrawn" in after.note("en").lower()
    assert "接触不能自动写成交接过程" not in after.text()


def test_non_independent_gt_is_explicitly_regression_only() -> None:
    payload = copy.deepcopy(valid_payload())
    payload["evaluation"]["gt"].update(
        origin="platform_regression",
        independent=False,
        maturity="regression_only",
        annotators=0,
        adjudication_ref="",
        case_content_review="passed",
    )
    registry = KnowledgePackRegistry()
    registry.register(payload)

    gt = registry.inject(context="evaluation").declaration()["evaluation"]["packs"][0]["gt"]
    assert gt["maturity"] == "regression_only"
    assert gt["independent"] is False
    assert gt["certification_eligible"] is False


def test_unreviewed_pack_is_evaluation_only_not_production_injected() -> None:
    payload = valid_payload()
    payload["production"] = {
        "enabled": False,
        "case_content_review": "pending",
        "contains_case_content": False,
    }
    registry = KnowledgePackRegistry()
    registry.register(payload)

    production = registry.inject(context="production")
    evaluation = registry.inject(context="evaluation")
    assert production.text() == ""
    assert "接触不能自动写成交接过程" in evaluation.text()
    assert production.declaration()["excluded"][0]["reason_code"] == "production_review_pending"
    assert production.declaration()["packs"] == []
