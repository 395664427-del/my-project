"""011 契约：Observation/Claim/Capability/Pack/Recipe/RunRecord/UISpec 形状与门槛。"""

from __future__ import annotations

import copy

import pytest

from conftest import expect_bilingual, expect_contract
from fixtures.agent import claim, event, model_snapshot, observation
from panoptes.agent import run_record
from panoptes.agent.recipes import builtin as recipes
from panoptes.capabilities.registry import build_registry
from panoptes.evidence.models import EvidenceRuleError, LocalizedText
from panoptes.packs import loader as packs
from panoptes.platform.config import PlatformSettings

pytestmark = pytest.mark.contract


def test_observation_contract_roundtrip() -> None:
    obs = observation()
    payload = obs.model_dump(mode="json", exclude_none=True)
    expect_contract("observation", payload)
    expect_bilingual(payload)


def test_observation_rejects_missing_bilingual() -> None:
    with pytest.raises(ValueError):
        LocalizedText(zh="只有中文", en="")


def test_claim_contract_and_confirmed_threshold(tmp_path) -> None:
    one = claim(state="confirmed", evidence_ids=["obs_aaaaaaaaaaaaaaaa"])
    with pytest.raises(EvidenceRuleError) as exc:
        one.validate_publishable()
    assert exc.value.code == "confirmed_requires_two_evidence"

    two = claim(state="confirmed", evidence_ids=[
        "obs_aaaaaaaaaaaaaaaa", "obs_bbbbbbbbbbbbbbbb"],
        citations=[])
    with pytest.raises(EvidenceRuleError) as exc:
        two.validate_publishable()
    assert exc.value.code == "confirmed_requires_citation"

    payload = one.model_dump(mode="json", exclude_none=True)
    expect_contract("claim", payload)


def test_high_risk_confirmed_requires_review() -> None:
    from panoptes.evidence.models import Citation

    citations = [
        Citation(citation_id="cit_1", observation_id="obs_aaaaaaaaaaaaaaaa", accessible=True),
        Citation(citation_id="cit_2", observation_id="obs_bbbbbbbbbbbbbbbb", accessible=True),
    ]
    two = claim(state="confirmed", evidence_ids=[
        "obs_aaaaaaaaaaaaaaaa", "obs_bbbbbbbbbbbbbbbb"], high_risk=True, citations=citations)
    with pytest.raises(EvidenceRuleError) as exc:
        two.validate_publishable(high_risk=True)
    assert exc.value.code == "high_risk_review_required"


def test_capability_descriptors_match_contract(tmp_path) -> None:
    settings = PlatformSettings(var_dir=tmp_path / "var", repo_root=tmp_path)
    registry = build_registry(settings, model=model_snapshot())
    payload = registry.capabilities_payload(deployment="on_prem")
    assert payload["capabilities"]
    for cap in payload["capabilities"]:
        expect_contract("capability", copy.deepcopy(cap))
    # 未配置模型时不得把视觉能力写成 ready（FR-082/024）。
    vlm = next(c for c in payload["capabilities"] if c["capability_id"] == "vlm.gateway.frame_qa")
    assert vlm["health"] == "unavailable"
    assert vlm["quality"]["status"] == "unknown"


def test_pack_manifests_match_contract() -> None:
    for pack_id in packs.available():
        manifest = packs.load(pack_id)
        payload = manifest.model_dump(mode="json", exclude_none=True)
        expect_contract("pack-manifest", payload)
        expect_bilingual(payload)
        assert manifest.ontology.events


def test_recipe_specs_match_contract() -> None:
    for recipe in recipes.all_recipes():
        payload = recipe.model_dump(mode="json", exclude_none=True)
        expect_contract("recipe", payload)
        expect_bilingual(payload)


def test_run_record_matches_contract(tmp_path) -> None:
    record = run_record.build_record(
        run_id="run_abcdef0123456789", tenant_id="t1", user_id="u1",
        intent={"intent": "analyze", "slots": {"video_ids": ["v1"]}},
        plan={"plan_id": "plan_1", "level": "A3", "status": "completed"},
        steps=[{"step_id": "l0", "use": "signal.free.l0", "status": "succeeded",
                "observation_ids": []}],
        versions={"pack": "traffic@1.0.0", "recipe": "traffic.deep_anomaly.v1@1.0.0",
                  "model": "none", "prompt": "pack-default", "capability": "registry@1"},
        evidence_ids=[], claim_ids=[], cost={"calls": 0},
        degradations=[{"code": "degraded", "reason": "test"}],
        input_hashes=[run_record.hash_bytes(b"x")],
    )
    expect_contract("run-record", record)
    expect_bilingual(record)


def test_ui_spec_contract_minimal() -> None:
    payload = {
        "ui_spec_version": "1.0",
        "components": [
            {"component_id": "answer", "type": "answer_card",
             "data_refs": ["answer:ans_1"], "actions": [],
             "props": {"level": "A0", "text": {"zh": "未查看视频", "en": "No video viewed"}}},
            {"component_id": "confirm_plan", "type": "confirmation",
             "data_refs": ["plan:plan_1"], "actions": [
                 {"action_id": "confirm", "label": {"zh": "确认", "en": "Confirm"},
                  "kind": "confirm", "requires_confirmation": True,
                  "payload": {"plan_id": "plan_1"}},
             ]},
        ],
        "fallback_text": {"zh": "纯文本回退", "en": "Plain-text fallback"},
    }
    expect_contract("ui-spec", payload)
    expect_bilingual(payload)
