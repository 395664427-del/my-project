"""043 T014: typed evidence, mechanism bindings and append-only Claim revisions.

All fixtures are synthetic and offline.  The tests intentionally cover both JSON
Schema shape failures and cross-reference failures that a schema cannot prove.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator, FormatChecker
from pydantic import ValidationError

from panoptes.evidence.graph import (
    Claim,
    Citation,
    EvidenceError,
    EvidenceGraph,
    Measurement,
    Observation,
    Relation,
)

ROOT = Path(__file__).parents[3]
SCHEMA_PATH = ROOT / "specs/043-unified-investigation-session/contracts/evidence-graph.schema.json"
SCHEMA = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
VALIDATOR = Draft202012Validator(SCHEMA, format_checker=FormatChecker())
T0 = "2026-11-16T00:00:00+00:00"
T1 = "2026-11-16T00:01:00+00:00"
T2 = "2026-11-16T00:02:00+00:00"


def localized(zh: str = "结论", en: str = "Claim") -> dict:
    return {"zh": zh, "en": en}


def window(start: float = 0.0, end: float = 4.0) -> dict:
    return {
        "t_start": start,
        "t_end": end,
        "timebase_id": "tb_video",
        "timebase_version": "1",
    }


def roi() -> dict:
    return {
        "kind": "full_frame",
        "coordinate_space": "not_applicable",
        "bbox": None,
        "polygon": None,
        "frame_width": 640,
        "frame_height": 360,
        "srid": None,
        "target_entity_ids": ["ent_a", "ent_b"],
        "target_tracklet_ids": ["trk_a", "trk_b"],
    }


def method() -> dict:
    return {
        "capability_id": "vision.inspect",
        "capability_version": "1.0.0",
        "provider_id": "offline-fixture",
        "provider_version": "1",
        "parameters_hash": "abcdef123456",
    }


def artifact() -> dict:
    return {"artifact_id": "art_frame", "kind": "frame", "sha256": "a" * 64}


def source_frame(t: float) -> dict:
    return {
        "source_id": "video",
        "stream_index": 0,
        "timebase_id": "tb_video",
        "timebase_version": "1",
        "presentation_index": int(t * 1000),
        "decode_index": int(t * 1000),
        "pts_ticks": int(t * 1000),
        "codec_time_base": {"numerator": 1, "denominator": 1000},
        "source_start_pts_ticks": 0,
        "pts_time_s": t,
        "normalized_t_s": t,
        "frame_artifact_ref": artifact(),
        "decode_status": "decoded",
        "seek_measurement_id": None,
        "clock_source": "decoded_pts",
        "calibration_ref": None,
        "estimated": False,
        "estimation_reason": None,
        "boundary_eligible": True,
    }


def instant(t: float, observation_id: str = "obs_1") -> dict:
    return {
        "t": t,
        "frame_no": int(t * 1000),
        "observation_id": observation_id,
        "source_frame": source_frame(t),
    }


def observation_dict(
    observation_id: str = "obs_1",
    *,
    quotes: bool = True,
    targets: bool = False,
) -> dict:
    fields: dict = {"kind": "synthetic"}
    if targets:
        fields["targets"] = [
            {"entity_id": "ent_a", "tracklet_id": "trk_a", "role": "subject"},
            {"entity_id": "ent_b", "tracklet_id": "trk_b", "role": "object"},
        ]
    return {
        "observation_id": observation_id,
        "investigation_id": "inv_case",
        "tenant_id": "tenant",
        "user_id": "user",
        "observation_type": "visual",
        "tool_invocation_id": "call_1",
        "source_id": "video",
        "content_hash": "content-hash",
        "timebase_id": "tb_video",
        "window": window(),
        "timestamps": [instant(0.0, observation_id), instant(2.0, observation_id)],
        "roi": roi(),
        "modality": "visual",
        "method": method(),
        "raw_artifact_refs": [artifact()],
        "payload": {
            "summary": None,
            "quotes": [
                {
                    "text": "synthetic observation",
                    "lang": "en",
                    "model_profile_id": "offline",
                    "prompt_version": "1",
                }
            ]
            if quotes
            else [],
            "fields": fields,
        },
        "validity": {"state": "valid", "reason_code": None},
        "semantic_status": "succeeded",
        "created_at": T0,
        "supersedes": [],
    }


def measurement_dict(
    measurement_id: str = "mea_1",
    *,
    entity_id: str = "ent_b",
    tracklet_id: str = "trk_b",
    measurement_window: dict | None = None,
) -> dict:
    measurement_window = measurement_window or window()
    value_start = measurement_window["t_start"]
    value_end = min(measurement_window["t_end"], value_start + 2.0)
    return {
        "measurement_id": measurement_id,
        "observation_id": "obs_1",
        "question_id": "q_mechanism",
        "targets": [
            {"entity_id": "ent_a", "tracklet_id": "trk_a", "role": "subject"},
            {"entity_id": entity_id, "tracklet_id": tracklet_id, "role": "object"},
        ],
        "quantity": "gap",
        "values": [
            {
                "name": "minimum_gap",
                "value": 0.0,
                "unit": "px",
                "t_start": value_start,
                "t_end": value_end,
            }
        ],
        "unit": "px",
        "method": method(),
        "window": measurement_window,
        "validity": "valid",
        "invalid_reason_code": None,
        "limitations": [],
        "calibration_ref": None,
        "evidence_ids": ["obs_1"],
        "revision": 1,
        "as_of": T0,
        "supersedes": [],
    }


def alternative_search() -> dict:
    return {
        "status": "none_identified",
        "query": {
            "description": localized("检索替代解释", "Search alternative explanations"),
            "windows": [window()],
            "rois": [roi()],
            "methods": [method()],
        },
        "evidence_ids": ["obs_1"],
        "unknowns": [],
        "evaluated_at": T0,
    }


def mechanism_dict(relation_id: str = "rel_mechanism") -> dict:
    return {
        "relation_id": relation_id,
        "relation_type": "mechanism",
        "subject": {"entity_id": "ent_a", "tracklet_id": "trk_a"},
        "object": {"entity_id": "ent_b", "tracklet_id": "trk_b"},
        "predicate": "transfers_momentum",
        "window": window(),
        "time_order": {
            "subject_window": window(0.0, 2.0),
            "object_window": window(2.0, 4.0),
            "order": "before",
            "tolerance_s": 0.0,
            "evidence_ids": ["obs_1"],
        },
        "evidence_ids": ["obs_1", "mea_1"],
        "mechanism_evidence_ids": ["mea_1"],
        "alternative_explanations": [],
        "alternative_search": alternative_search(),
        "validity": "valid",
        "method": method(),
        "revision": 1,
        "as_of": T0,
        "supersedes": [],
    }


def empty_graph() -> EvidenceGraph:
    return EvidenceGraph(
        evidence_graph_id="evg_case",
        investigation_id="inv_case",
        tenant_id="tenant",
        user_id="user",
        revision=1,
        as_of=T0,
        status="building",
        policy_version="1",
        observations=[],
        measurements=[],
        relations=[],
        claims=[],
        citations=[],
        verifications=[],
        head_claim_ids=[],
        supersedes_graph_id=None,
    )


def graph_with_measurement() -> EvidenceGraph:
    graph = empty_graph()
    graph.add_observation(Observation(**observation_dict()))
    graph.add_measurement(Measurement(**measurement_dict()))
    return graph


def claim_policy(claim_type: str = "scene_attribute") -> dict:
    required = claim_type in {
        "unique_entity_count",
        "action_count_attribution",
        "holding_handover",
        "mechanism",
        "high_risk_event",
    }
    return {
        "claim_type": claim_type,
        "policy_ref": f"policy.{claim_type}@1",
        "measurement_requirement": "required" if required else "optional",
        "measurement_not_applicable_reason": None,
        "negative_assessment_ref": "negative.q_mechanism@1" if claim_type == "negative" else None,
        "triplet_required": claim_type == "high_risk_event",
    }


def claim_dict(
    claim_id: str = "clm_v1",
    *,
    claim_type: str = "scene_attribute",
    body_eligible: bool = False,
) -> dict:
    return {
        "claim_id": claim_id,
        "claim_key": "clk_case",
        "revision": 1,
        "supersedes": [],
        "as_of": T1,
        "recorded_at": T1,
        "statement": localized(),
        "claim_type": claim_type,
        "status": "suspected",
        "lifecycle_state": "active",
        "scope": {"source_ids": ["video"], "windows": [window()], "rois": [roi()]},
        "question_ids": ["q_mechanism"],
        "evidence_ids": ["obs_1"],
        "citation_ids": ["cit_v1"] if body_eligible else [],
        "evidence_policy": claim_policy(claim_type),
        "verification_ids": [],
        "alternative_hypothesis_ids": [],
        "conflicts": [],
        "body_eligible": body_eligible,
        "correction": None,
    }


def citation_dict(claim_id: str = "clm_v1", content_support: str = "supported") -> dict:
    return {
        "citation_id": "cit_v1",
        "claim_id": claim_id,
        "evidence_refs": [{"kind": "observation", "id": "obs_1"}],
        "locators": [
            {
                "source_id": "video",
                "window": window(),
                "frame_refs": [
                    {"t": 0.0, "frame_no": 0, "source_frame": source_frame(0.0)}
                ],
                "roi": roi(),
                "artifact_ref": artifact(),
                "access_state": "accessible",
            }
        ],
        "content_support": content_support,
        "verification_ids": [],
    }


def assert_valid(instance: dict) -> None:
    errors = sorted(VALIDATOR.iter_errors(instance), key=lambda item: list(item.absolute_path))
    assert not errors, [f"{list(item.absolute_path)}: {item.message}" for item in errors]


def test_typed_graph_and_schema_level_counterexamples() -> None:
    graph = graph_with_measurement()
    graph.add_relation(Relation(**mechanism_dict()))
    assert_valid(graph.model_dump(mode="json"))

    bad_observation = observation_dict()
    bad_observation["observation_id"] = "not-an-observation-id"
    assert not VALIDATOR.is_valid(bad_observation)
    with pytest.raises(ValidationError):
        Observation(**bad_observation)

    bad_measurement = measurement_dict()
    bad_measurement["validity"] = "invalid"
    bad_measurement["invalid_reason_code"] = None
    assert not VALIDATOR.is_valid(bad_measurement)
    with pytest.raises(ValidationError):
        Measurement(**bad_measurement)


def test_measurement_relation_requires_explicit_subject_object_pair() -> None:
    raw = measurement_dict()
    raw["targets"] = raw["targets"][:1]
    with pytest.raises(ValidationError, match="subject and one object"):
        Measurement(**raw)

    raw = measurement_dict()
    raw["validity"] = "valid"
    raw["values"][0]["value"] = None
    with pytest.raises(ValidationError, match="real numeric value"):
        Measurement(**raw)


def test_time_order_before_is_checked_not_merely_labelled() -> None:
    raw = mechanism_dict()
    raw["time_order"]["subject_window"] = window(0.0, 3.0)
    raw["time_order"]["object_window"] = window(2.0, 4.0)
    with pytest.raises(ValidationError, match="does not precede"):
        Relation(**raw)


def test_mechanism_structural_hard_gates() -> None:
    mutations = []
    for name, update in [
        ("subject", {"subject": None}),
        ("object", {"object": None}),
        ("predicate", {"predicate": "related_to"}),
        ("mechanism evidence", {"mechanism_evidence_ids": []}),
        ("alternative search", {"alternative_search": None}),
    ]:
        raw = mechanism_dict()
        raw.update(update)
        mutations.append((name, raw))
    raw = mechanism_dict()
    raw["time_order"]["order"] = "after"
    mutations.append(("time order", raw))

    for _name, raw in mutations:
        with pytest.raises(ValidationError):
            Relation(**raw)


def test_mechanism_cross_reference_hard_gates_and_no_global_measurement_backfill() -> None:
    valid = Relation(**mechanism_dict())
    graph_with_measurement().add_relation(valid)

    wrong_target = graph_with_measurement()
    wrong_target.add_measurement(
        Measurement(**measurement_dict("mea_other", entity_id="ent_other", tracklet_id="trk_other"))
    )
    with pytest.raises(EvidenceError, match="mechanism_evidence_target_mismatch"):
        wrong_target.add_relation(
            valid.model_copy(update={"mechanism_evidence_ids": ["mea_other"]})
        )

    wrong_window = empty_graph()
    wrong_window.add_observation(Observation(**observation_dict()))
    wrong_window.add_measurement(Measurement(**measurement_dict(measurement_window=window(10.0, 14.0))))
    # Keep the observation reference valid while making only the evidence window unrelated.
    with pytest.raises(EvidenceError, match="mechanism_evidence_window_mismatch"):
        wrong_window.add_relation(valid)

    missing_evidence = empty_graph()
    missing_evidence.add_observation(Observation(**observation_dict()))
    with pytest.raises(EvidenceError, match="unknown_evidence_id:mea_1"):
        missing_evidence.add_relation(valid)


def test_observation_mechanism_evidence_must_also_bind_same_pair() -> None:
    graph = empty_graph()
    graph.add_observation(Observation(**observation_dict(targets=True)))
    graph.add_measurement(Measurement(**measurement_dict()))
    raw = mechanism_dict()
    raw["mechanism_evidence_ids"] = ["obs_1"]
    graph.add_relation(Relation(**raw))

    unbound = empty_graph()
    unbound.add_observation(Observation(**observation_dict(targets=False)))
    unbound.add_measurement(Measurement(**measurement_dict()))
    with pytest.raises(EvidenceError, match="mechanism_evidence_target_mismatch"):
        unbound.add_relation(Relation(**raw))


def test_mechanism_claim_needs_typed_mechanism_relation_not_global_measurement() -> None:
    raw = claim_dict(claim_type="mechanism", body_eligible=True)
    raw["evidence_ids"] = ["obs_1", "mea_1"]
    claim = Claim(**raw)

    graph = graph_with_measurement()
    graph.add_citation(Citation(**citation_dict()))
    with pytest.raises(EvidenceError, match="mechanism_relation_required"):
        graph.add_claim(claim)

    graph.add_relation(Relation(**mechanism_dict()))
    raw["evidence_ids"].append("rel_mechanism")
    graph.add_claim(Claim(**raw))
    assert graph.head_claim_ids == ["clm_v1"]
    assert_valid(graph.model_dump(mode="json"))


def test_body_claim_requires_accessible_and_content_supporting_citation() -> None:
    graph = graph_with_measurement()
    graph.add_citation(Citation(**citation_dict(content_support="not_checked")))
    with pytest.raises(EvidenceError, match="citation_content_not_supporting"):
        graph.add_claim(Claim(**claim_dict(body_eligible=True)))


def test_not_applicable_reason_and_high_risk_triplet_are_not_optional() -> None:
    raw = claim_dict()
    raw["evidence_policy"]["measurement_requirement"] = "not_applicable"
    with pytest.raises(ValidationError, match="bilingual reason"):
        Claim(**raw)

    raw = claim_dict(claim_type="high_risk_event", body_eligible=True)
    raw["evidence_policy"]["triplet_required"] = False
    with pytest.raises(ValidationError, match="triplet"):
        Claim(**raw)

    graph = empty_graph()
    graph.add_observation(Observation(**observation_dict(quotes=False)))
    graph.add_citation(Citation(**citation_dict()))
    with pytest.raises(EvidenceError, match="triplet_measurement_required"):
        graph.add_claim(Claim(**claim_dict(claim_type="high_risk_event", body_eligible=True)))


def test_claim_append_revision_supersedes_and_as_of_history() -> None:
    graph = graph_with_measurement()
    first = Claim(**claim_dict())
    original = first.model_dump(mode="json")
    graph.add_claim(first)

    correction = {
        "from_claim_ids": ["clm_v1"],
        "to_claim_id": "clm_v2",
        "reason": localized("新证据改判", "Correction from new evidence"),
        "basis_evidence_ids": ["obs_1"],
        "reviewer": {
            "kind": "human",
            "reviewer_id": "reviewer",
            "version": "1",
            "context_hash": None,
        },
    }
    second_raw = claim_dict("clm_v2")
    second_raw.update(revision=2, supersedes=["clm_v1"], as_of=T2, recorded_at=T2, correction=correction)
    second = Claim(**second_raw)
    graph.add_claim(second)

    assert first.model_dump(mode="json") == original, "the old immutable Claim was modified"
    assert [item.claim_id for item in graph.claims_as_of(T1)] == ["clm_v1"]
    assert [item.claim_id for item in graph.claims_as_of(T2)] == ["clm_v2"]
    assert graph.head_claim_ids == ["clm_v2"]

    bad = copy.deepcopy(second_raw)
    bad["claim_id"] = "clm_v3"
    bad["correction"]["to_claim_id"] = "clm_v3"
    with pytest.raises(EvidenceError, match="claim_revision_not_incremental"):
        graph.add_claim(Claim(**bad))


def test_claim_policy_type_must_match_and_conflicts_are_preserved() -> None:
    raw = claim_dict()
    raw["evidence_policy"]["claim_type"] = "mechanism"
    with pytest.raises(ValidationError, match="policy claim_type mismatch"):
        Claim(**raw)

    graph = graph_with_measurement()
    raw = claim_dict()
    raw["conflicts"] = [
        {
            "code": "measurement_quote_conflict",
            "left_evidence_ids": ["mea_1"],
            "right_evidence_ids": ["obs_1"],
            "resolution_policy": "measurement_first",
            "reason": localized("测量与原话冲突", "Measurement and quote conflict"),
        }
    ]
    graph.add_claim(Claim(**raw))
    assert graph.claims[0].conflicts[0].left_evidence_ids == ["mea_1"]
    assert graph.claims[0].conflicts[0].right_evidence_ids == ["obs_1"]
