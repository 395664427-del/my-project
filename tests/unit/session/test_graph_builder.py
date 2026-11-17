"""043 T171：证据图构建器的契约测试。

纯函数测试：不触网、不读库、不调用模型。
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from panoptes.agent.session.graph_builder import (
    build_turn_evidence_graph,
    observation_from_envelope,
)
from panoptes.agent.session.invocation import observation_envelope
from panoptes.evidence.graph import (
    MethodRef,
    Observation,
    ObservationPayload,
    ObservationValidity,
    ROI,
    Window,
)

pytestmark = pytest.mark.unit

INVESTIGATION = "inv_graph_builder"
TENANT = "tenant_graph_builder"
USER = "user_graph_builder"


class _Question:
    def __init__(self, question_id: str = "q_turn_1") -> None:
        self.question_id = question_id
        self.requirement = "required"
        self.status = "investigating"

        class _Required:
            claim_types = ("scene_attribute",)
            observation_kinds = ("visual", "tool_output")
            measurement_requirement = "not_applicable"

        self.required_evidence = _Required()


class _Graph:
    def __init__(self, questions) -> None:
        self.questions = questions


def _typed_observation() -> Observation:
    window = Window(t_start=0.0, t_end=2.0, timebase_id="tb_1", timebase_version="1")
    return Observation(
        observation_id="obs_graph_builder_1",
        investigation_id=INVESTIGATION,
        tenant_id=TENANT,
        user_id=USER,
        observation_type="visual",
        tool_invocation_id="call_graph_builder_1",
        source_id="video_1",
        content_hash="a" * 64,
        timebase_id="tb_1",
        window=window,
        timestamps=[{"t": 0.5, "frame_no": 12, "observation_id": "obs_graph_builder_1",
                     "source_frame": None}],
        roi=ROI(kind="full_frame", coordinate_space="not_applicable"),
        modality="visual",
        method=MethodRef(
            capability_id="video.zoom",
            capability_version="1.0.0",
            provider_id="builtin.eyes",
            provider_version="1.0.0",
            parameters_hash="sha256:" + "b" * 64,
        ),
        payload=ObservationPayload(summary=None, quotes=[], fields={"frames": 12}),
        validity=ObservationValidity(state="valid"),
        semantic_status="succeeded",
        created_at=datetime.now(UTC),
    )


def test_envelope_round_trip_rebuilds_the_typed_observation() -> None:
    envelope = observation_envelope(_typed_observation())
    rebuilt = observation_from_envelope(
        envelope, investigation_id=INVESTIGATION, tenant_id=TENANT, user_id=USER)
    assert rebuilt is not None
    assert rebuilt.observation_id == "obs_graph_builder_1"
    assert rebuilt.window.t_start == 0.0
    assert rebuilt.window.t_end == 2.0
    assert rebuilt.method.capability_id == "video.zoom"
    assert rebuilt.semantic_status == "succeeded"


def test_graph_carries_observations_claim_citation_and_honest_verification() -> None:
    envelope = observation_envelope(_typed_observation())
    graph = build_turn_evidence_graph(
        investigation_id=INVESTIGATION, tenant_id=TENANT, user_id=USER,
        policy_version="session.policy@1",
        question_graph=_Graph([_Question()]),
        envelopes=[envelope],
        answer_text="画面里有一辆车经过。",
    )
    assert graph.status == "active"
    assert [item.observation_id for item in graph.observations] == ["obs_graph_builder_1"]
    assert len(graph.claims) == 1
    claim = graph.claims[0]
    assert claim.evidence_ids == ["obs_graph_builder_1"]
    assert claim.citation_ids
    # 没有内容复核，Claim 就不能进正文（EvidenceGraph 的契约如此要求）。
    assert claim.body_eligible is False
    assert claim.status == "suspected"
    assert graph.citations[0].content_support == "not_checked"
    assert graph.verifications and graph.verifications[0]["layers"]
    for layer in graph.verifications[0]["layers"].values():
        assert layer["execution_status"] == "not_performed"
    assert graph.head_claim_ids == [claim.claim_id]


def test_graph_without_evidence_has_no_claim() -> None:
    graph = build_turn_evidence_graph(
        investigation_id=INVESTIGATION, tenant_id=TENANT, user_id=USER,
        policy_version="session.policy@1",
        question_graph=_Graph([_Question()]),
        envelopes=[],
        answer_text="没有看到任何东西。",
    )
    assert graph.claims == []
    assert graph.head_claim_ids == []
    assert graph.status == "active"


def test_non_observation_envelope_is_ignored() -> None:
    assert observation_from_envelope(
        {"evidence": {"kind": "measurement", "id": "msr_1"}},
        investigation_id=INVESTIGATION, tenant_id=TENANT, user_id=USER) is None
