"""046 US4 (T026): Tests-first for in-loop propose_claim and priority consumption in graph_builder."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import jsonschema
import pytest

from panoptes.agent.harness import ROLE_TOOLS, TOOL_SPECS
from panoptes.agent.session.contracts import (
    AcceptanceCriterion,
    QuestionGraph,
    QuestionNode,
    Reason,
    RequiredEvidence,
)
from panoptes.agent.session.graph_builder import build_turn_evidence_graph
from panoptes.agent.session.object_tools import ObjectToolError, apply_claim_proposal

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[3]
PROPOSAL_SCHEMA = json.loads(
    (ROOT / "specs" / "046-dossier-reducer-closure" / "contracts" / "claim-proposal.schema.json").read_text(
        encoding="utf-8",
    ),
)


def _question_graph(claim_type: str = "temporal_localization") -> QuestionGraph:
    node = QuestionNode(
        question_id="q_turn_1",
        parent_id=None,
        text={"zh": "哪一秒发生交接？", "en": "At which second did handover occur?"},
        requirement="required",
        acceptance_criteria=(
            AcceptanceCriterion(
                criterion_id="c_1",
                kind="evidence",
                description={"zh": "需直接视觉证据", "en": "Need direct visual evidence"},
                evidence_policy_ref="043.claim-policy@1",
            ),
        ),
        required_evidence=RequiredEvidence(
            claim_types=(claim_type,),
            observation_kinds=("visual", "tool_output"),
            measurement_requirement="not_applicable",
            measurement_not_applicable_reason=Reason(code="test", text={"zh": "测试", "en": "test"}),
            min_independent_sources=1,
        ),
        status="investigating",
    )
    now = datetime.now(UTC)
    return QuestionGraph(
        question_graph_id="qg_prop_1",
        investigation_id="inv_prop_1",
        revision=1,
        as_of=now,
        root_question_ids=("q_turn_1",),
        questions=(node,),
        status="open",
    )


def _obs_envelope(obs_id: str, t_start: float = 4.0, t_end: float = 6.0) -> dict:
    return {
        "evidence": {"kind": "observation", "id": obs_id},
        "observation_type": "visual",
        "source_id": "v_1",
        "content_hash": "sha256:" + "a" * 64,
        "validity": "valid",
        "semantic_status": "succeeded",
        "artifact_refs": [{"artifact_id": f"art_{obs_id}", "kind": "frame_jpeg", "sha256": "b" * 64}],
        "typed_payload": {
            "tool": "dense_frames",
            "window": {"t_start": t_start, "t_end": t_end, "timebase_id": "tb_1", "timebase_version": "pts-v1"},
            "timestamps": [{"t": t_start + 0.5, "frame_no": 12}],
            "method": {"capability_id": "inspect_video_window", "capability_version": "1.0.0", "provider_id": "test", "provider_version": "1.0.0", "parameters_hash": "ph_test_1"},
            "observation": f"observed {obs_id}",
        },
    }


def test_propose_claim_registered_and_validates_evidence_and_schema() -> None:
    assert "propose_claim" in TOOL_SPECS
    assert "propose_claim" in ROLE_TOOLS["assistant"]

    qg = _question_graph()

    # Unknown observation id fails closed.
    with pytest.raises(ObjectToolError) as exc_info:
        apply_claim_proposal(
            qg,
            question_id="q_turn_1",
            claim_type="temporal_localization",
            polarity="affirmative",
            statement_zh="背包在 4.2 秒交接。",
            statement_en="The bag changed hands at 4.2s.",
            evidence_ids=["obs_never_seen"],
            known_evidence_ids={"obs_seen_1"},
        )
    assert exc_info.value.code == "unknown_evidence_id"

    # Missing bilingual text fails closed.
    with pytest.raises(ObjectToolError) as exc_bilingual:
        apply_claim_proposal(
            qg,
            question_id="q_turn_1",
            claim_type="temporal_localization",
            polarity="affirmative",
            statement_zh="仅中文",
            statement_en="",
            evidence_ids=["obs_seen_1"],
            known_evidence_ids={"obs_seen_1"},
        )
    assert exc_bilingual.value.code == "missing_bilingual_text"

    proposal = apply_claim_proposal(
        qg,
        question_id="q_turn_1",
        claim_type="temporal_localization",
        polarity="affirmative",
        statement_zh="背包在 4.2 秒交接。",
        statement_en="The bag changed hands at 4.2s.",
        evidence_ids=["obs_seen_1"],
        target_handles=["trk_p1"],
        model_quote="4.2s handoff seen in dense_frames",
        known_evidence_ids={"obs_seen_1"},
    )
    jsonschema.validate(instance=proposal, schema=PROPOSAL_SCHEMA)
    assert proposal["status"] == "suspected"
    assert proposal["body_eligible"] is False
    assert proposal["question_id"] == "q_turn_1"


def test_graph_builder_consumes_proposed_claims_first() -> None:
    qg = _question_graph("holding_handover")
    proposal = apply_claim_proposal(
        qg,
        question_id="q_turn_1",
        claim_type="holding_handover",
        polarity="affirmative",
        statement_zh="穿黑衣人员在 5.0s 接过蓝色背包。",
        statement_en="The person in black took the blue backpack at 5.0s.",
        evidence_ids=["obs_dense_5s"],
        known_evidence_ids={"obs_scan_0s", "obs_dense_5s"},
    )
    graph = build_turn_evidence_graph(
        investigation_id="inv_prop_1",
        tenant_id="t1",
        user_id="u1",
        policy_version="session.policy@1",
        question_graph=qg,
        envelopes=[_obs_envelope("obs_scan_0s", 0.0, 4.0), _obs_envelope("obs_dense_5s", 4.5, 6.0)],
        answer_text="综合来看是一段很长的总结性话语。无关尾巴。",
        proposed_claims=[proposal],
    )
    assert len(graph.claims) == 1
    claim = graph.claims[0]
    assert claim.claim_type == "holding_handover"
    assert claim.status == "suspected"
    assert claim.body_eligible is False
    assert claim.statement.zh == "穿黑衣人员在 5.0s 接过蓝色背包。"
    assert claim.statement.en == "The person in black took the blue backpack at 5.0s."
    assert claim.evidence_ids == ["obs_dense_5s"]
    assert claim.question_ids == ["q_turn_1"]


def test_graph_builder_attaches_turn_claims_to_active_question_not_cancelled() -> None:
    qg = SimpleNamespace(
        questions=[
            SimpleNamespace(
                question_id="q_turn_1",
                requirement="required",
                status="cancelled",
                required_evidence=SimpleNamespace(claim_types=("scene_attribute",)),
            ),
            SimpleNamespace(
                question_id="q_turn_3",
                requirement="required",
                status="investigating",
                required_evidence=SimpleNamespace(claim_types=("scene_attribute",)),
            ),
        ]
    )
    graph = build_turn_evidence_graph(
        investigation_id="inv_prop_2",
        tenant_id="t1",
        user_id="u1",
        policy_version="session.policy@1",
        question_graph=qg,
        envelopes=[_obs_envelope("obs_dense_1", 3.2, 8.0)],
        answer_text="深色 MPV 在 5.0 秒发生碰撞并侧翻阻断车道。",
    )
    assert graph.claims
    assert all(claim.question_ids == ["q_turn_3"] for claim in graph.claims)
