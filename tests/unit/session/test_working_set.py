"""043 T011：WorkingSet 快照、引用、审批与 revision fencing 的离线测试。"""

from __future__ import annotations

from datetime import UTC, datetime
import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from pydantic import ValidationError

from panoptes.agent.session.contracts import (
    AcceptanceCriterion,
    LocalizedText,
    QuestionGraph,
    QuestionNode,
    RequiredEvidence,
    Reason,
)
from panoptes.agent.session.state import (
    ArtifactRef,
    Compression,
    CountSemantics,
    DeliveryItem,
    DeliveryState,
    DeliveryValidation,
    Entity,
    EntityGraph,
    EvidenceGraphRef,
    EvidenceUnitRef,
    Fingerprint,
    Hypothesis,
    HypothesisAction,
    HypothesisSet,
    HypothesisUnknown,
    LateMergeError,
    NegativeMemoryRef,
    TaskContractRef,
    TraceRef,
    Tracklet,
    UnapprovedMemoryError,
    WorkingSet,
    WorkingSetHistory,
)

pytestmark = pytest.mark.unit
NOW = datetime(2026, 11, 16, 12, 0, tzinfo=UTC)
INV = "inv_test"
SESSION_SCHEMA = json.loads(
    (
        Path(__file__).resolve().parents[3]
        / "specs/043-unified-investigation-session/contracts/investigation-session.schema.json"
    ).read_text(encoding="utf-8"),
)


def _assert_schema(definition: str, value: object) -> None:
    schema = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$ref": f"#/$defs/{definition}",
        "$defs": SESSION_SCHEMA["$defs"],
    }
    Draft202012Validator(schema).validate(value)


def _text(zh: str = "文本", en: str = "Text") -> LocalizedText:
    return LocalizedText(zh=zh, en=en)


def _reason(code: str = "reason", *evidence_ids: str) -> Reason:
    return Reason(code=code, text=_text("原因", "Reason"), evidence_ids=evidence_ids)


def _question_graph() -> QuestionGraph:
    criterion = AcceptanceCriterion(
        criterion_id="crit_answer",
        kind="answer",
        description=_text("回答判据", "Answer criterion"),
        evidence_policy_ref="policy/standard@1",
        expression_ref=None,
    )
    evidence = RequiredEvidence(
        claim_types=["other"],
        observation_kinds=["visual"],
        measurement_requirement="not_applicable",
        measurement_not_applicable_reason=_reason("measurement_not_needed"),
        control_policy_ref=None,
        min_independent_sources=1,
    )
    node = QuestionNode(
        question_id="q_root",
        parent_id=None,
        text=_text("根问题", "Root question"),
        requirement="required",
        dependencies=(),
        acceptance_criteria=(criterion,),
        required_evidence=evidence,
        delivery_ids=("del_report",),
        allowed_terminal_states=("satisfied", "falsified"),
        status="pending",
        status_reason=None,
        reopened_from_question_id=None,
        evidence_ids=(),
    )
    return QuestionGraph(
        question_graph_id="qg_test",
        investigation_id=INV,
        revision=1,
        as_of=NOW,
        supersedes_graph_id=None,
        root_question_ids=("q_root",),
        questions=(node,),
        status="open",
    )


def _entity_graph() -> EntityGraph:
    return EntityGraph(
        entity_graph_id="eg_test",
        investigation_id=INV,
        revision=1,
        as_of=NOW,
        status="building",
        entities=(),
        tracklets=(),
        regions=(),
        timelines=(),
        instances=(),
        relation_ids=(),
        count_semantics=CountSemantics(
            detection_count=None,
            unique_tracklet_count=None,
            candidate_entity_count=None,
            dedupe_policy="not_applied",
            fragmentation_policy="not_applied",
        ),
    )


def _hypothesis_set() -> HypothesisSet:
    return HypothesisSet(
        hypothesis_set_id="hs_test",
        investigation_id=INV,
        revision=1,
        as_of=NOW,
        status="open",
        hypotheses=(),
        supersedes_set_id=None,
    )


def _validation(valid: bool = False) -> DeliveryValidation:
    return DeliveryValidation(
        exists=valid,
        schema_valid=valid,
        content_valid=valid,
        references_valid=valid,
        bilingual_valid=valid,
        checked_at=NOW if valid else None,
        error_codes=() if valid else ("not_checked",),
    )


def _delivery_item(status: str = "pending", requirement: str = "required") -> DeliveryItem:
    delivered = status == "delivered"
    return DeliveryItem(
        delivery_id="del_report",
        kind="report",
        requirement=requirement,
        title=_text("报告", "Report"),
        status=status,
        requested_claim_ids=(),
        artifact_refs=(
            ArtifactRef(
                artifact_id="artifact_report",
                kind="report",
                sha256="a" * 64,
                content_type="application/json",
                size_bytes=128,
                download_ref="artifacts/report.json",
            ),
        ) if delivered else (),
        validation=_validation(delivered),
        missing_reason=_reason("capability_missing") if status == "missing" else None,
        alternatives=(),
        created_at=NOW,
        updated_at=NOW,
    )


def _delivery_state(status: str = "pending", item: DeliveryItem | None = None) -> DeliveryState:
    return DeliveryState(
        delivery_state_id="ds_test",
        investigation_id=INV,
        revision=1,
        as_of=NOW,
        contract_revision=1,
        items=(item or _delivery_item(),),
        status=status,
    )


def _trace(seq: int = 1) -> TraceRef:
    return TraceRef.after_planned(
        trace_id="trace_test",
        run_id="run_test",
        last_event_id=f"evt_{seq}",
        last_seq=seq,
    )


def _working_set(*, trace_cursor: TraceRef | None = None) -> WorkingSet:
    return WorkingSet(
        working_set_id="wrk_test_r1",
        investigation_id=INV,
        tenant_id="tenant_test",
        user_id="user_test",
        revision=1,
        parent_revision=0,
        as_of=NOW,
        created_at=NOW,
        trace_cursor=trace_cursor or _trace(),
        task_contract_ref=TaskContractRef(task_contract_id="tsc_test", revision=1),
        question_graph=_question_graph(),
        entity_graph=_entity_graph(),
        hypothesis_set=_hypothesis_set(),
        evidence_graph_ref=EvidenceGraphRef(graph_id="evidence_test", revision=1, head_claim_ids=()),
        coverage_cube={
            "coverage_cube_id": "cc_test",
            "investigation_id": INV,
            "revision": 1,
            "as_of": NOW.isoformat(),
            "observation_ids": [],
            "partitions": {
                "inspected": [],
                "measured": [],
                "sampled": [],
                "indexed": [],
                "failed": [],
                "unknown": [],
            },
            "failed_history": [],
            "negative_assessments": [],
        },
        budget_ledger={
            "budget_ledger_id": "bl_test",
            "investigation_id": INV,
            "revision": 1,
            "as_of": NOW.isoformat(),
            "limits": {
                "model_calls": {"limit": None, "used": None, "remaining": None, "unit": "calls"},
                "input_tokens": {"limit": None, "used": None, "remaining": None, "unit": "tokens"},
                "output_tokens": {"limit": None, "used": None, "remaining": None, "unit": "tokens"},
                "cpu_s": {"limit": None, "used": None, "remaining": None, "unit": "seconds"},
                "wall_s": {"limit": None, "used": None, "remaining": None, "unit": "seconds"},
                "decoded_frames": {"limit": None, "used": None, "remaining": None, "unit": "frames"},
                "storage_bytes": {"limit": None, "used": None, "remaining": None, "unit": "bytes"},
            },
            "entries": [],
            "expansions": [],
            "degradations": [],
            "balance_state": "unknown",
            "stopped_by_budget": False,
            "status": "active",
        },
        delivery_state=_delivery_state(),
        source_joint_state={
            "sources": ({
                "source_id": "src_test",
                "child_investigation_id": None,
                "status": "pending",
                "clock_offset_s": None,
                "clock_uncertainty_s": None,
                "topology_ref": None,
                "evidence_ids": [],
                "failed_ranges": [],
            },),
            "selection_reason": None,
            "conflict_ids": [],
        },
        evidence_unit_refs=(),
        fingerprints=(
            Fingerprint(
                source_id="src_test",
                content_hash="abcdefgh",
                timebase_version="1",
                index_version="none",
                criteria_version="1",
                model_profile_id="profile_test",
                tool_versions={"scan": "1"},
                prompt_version="1",
            ),
        ),
        invalidations=(),
        compression=Compression(),
        status="current",
    )


def test_revision_zero_empty_cursor_and_first_planned_cursor_are_distinct() -> None:
    empty = TraceRef.empty(trace_id="trace_test", run_id="run_test")
    assert empty.last_event_id is None
    assert empty.last_seq == 0

    with pytest.raises(ValidationError, match="空游标|empty"):
        TraceRef(trace_id="trace_test", run_id="run_test", last_event_id=None, last_seq=1)
    with pytest.raises(ValidationError, match="planned|last_seq"):
        TraceRef.after_planned(
            trace_id="trace_test", run_id="run_test", last_event_id="evt_0", last_seq=0,
        )

    payload = _working_set().model_dump(mode="json")
    payload["revision"] = 0
    payload["parent_revision"] = None
    payload["trace_cursor"] = empty.model_dump(mode="json")
    with pytest.raises(ValidationError):
        WorkingSet.model_validate(payload)

    payload = _working_set().model_dump(mode="json")
    payload["trace_cursor"] = empty.model_dump(mode="json")
    with pytest.raises(ValidationError, match="planned|空游标"):
        WorkingSet.model_validate(payload)


def test_working_set_matches_authoritative_json_schema() -> None:
    _assert_schema("WorkingSet", _working_set().model_dump(mode="json"))


def test_next_revision_is_strict_and_never_allocates_trace_sequence() -> None:
    first = _working_set()
    second = first.next_revision(as_of=NOW)

    assert second.revision == 2
    assert second.parent_revision == 1
    assert second.trace_cursor.last_seq == 1, "快照推进不得替 041 分配 seq"
    assert second.trace_cursor.last_event_id == "evt_1"

    supplied = _trace(7)
    third = second.next_revision(trace_cursor=supplied, as_of=NOW)
    assert third.trace_cursor == supplied


def test_history_rejects_multiple_current_and_non_incremental_revisions() -> None:
    first = _working_set()
    second = first.next_revision(as_of=NOW)
    with pytest.raises(ValueError, match="current"):
        WorkingSetHistory(snapshots=(first, second))

    third = second.next_revision(as_of=NOW)
    with pytest.raises(ValueError, match="revision|parent_revision"):
        WorkingSetHistory(snapshots=(first.as_superseded(), third))

    history = WorkingSetHistory(snapshots=(first,)).append(second)
    assert history.current == second
    assert [item.status for item in history.snapshots] == ["superseded", "current"]
    assert first.status == "current", "原快照对象未被就地改写"


def test_history_rejects_decreasing_trace_cursor() -> None:
    first = _working_set(trace_cursor=_trace(5))
    with pytest.raises(ValueError, match="last_seq|游标"):
        first.next_revision(trace_cursor=_trace(4), as_of=NOW)

    second_payload = first.next_revision(as_of=NOW).model_dump(mode="json")
    second_payload["trace_cursor"] = _trace(4).model_dump(mode="json")
    second = WorkingSet.model_validate(second_payload)
    with pytest.raises(ValueError, match="last_seq|游标"):
        WorkingSetHistory(snapshots=(first.as_superseded(), second))


def test_changed_nested_state_must_advance_its_own_revision() -> None:
    snapshot = _working_set()
    with pytest.raises(ValueError, match="evidence_graph_ref.revision|递增"):
        snapshot.next_revision(evidence_graph_ref=snapshot.evidence_graph_ref, as_of=NOW)

    revised = snapshot.next_revision(
        evidence_graph_ref=EvidenceGraphRef(graph_id="evidence_test", revision=2, head_claim_ids=()),
        as_of=NOW,
    )
    assert revised.evidence_graph_ref.revision == 2


def test_late_invocation_result_cannot_merge_but_current_revision_can() -> None:
    current = _working_set().next_revision(as_of=NOW)
    with pytest.raises(LateMergeError, match="revision"):
        current.merge_invocation_result(
            invocation_working_set_revision=1,
            updates={"evidence_graph_ref": EvidenceGraphRef(
                graph_id="evidence_test", revision=2, head_claim_ids=("claim_1",),
            )},
            as_of=NOW,
        )

    merged = current.merge_invocation_result(
        invocation_working_set_revision=2,
        updates={"evidence_graph_ref": EvidenceGraphRef(
            graph_id="evidence_test", revision=2, head_claim_ids=("claim_1",),
        )},
        trace_cursor=_trace(2),
        as_of=NOW,
    )
    assert merged.revision == 3
    assert merged.evidence_graph_ref.revision == 2
    assert merged.trace_cursor.last_event_id == "evt_2"


def test_unapproved_or_withdrawn_negative_memory_cannot_influence_snapshot() -> None:
    snapshot = _working_set()
    pending = NegativeMemoryRef(
        unit_id="eu_negative",
        approval_status="pending_review",
        acceptance_policy_ref="policy/standard@1",
        reason="awaiting reviewer",
    )
    with pytest.raises(UnapprovedMemoryError, match="approved|审批"):
        snapshot.include_negative_memory(pending, as_of=NOW)

    withdrawn = pending.model_copy(update={"approval_status": "approved", "withdrawn": True})
    with pytest.raises(UnapprovedMemoryError, match="withdrawn|撤回"):
        snapshot.include_negative_memory(withdrawn, as_of=NOW)

    approved = pending.model_copy(update={"approval_status": "approved"})
    revised = snapshot.include_negative_memory(approved, as_of=NOW)
    assert revised.evidence_unit_refs == (
        EvidenceUnitRef(
            unit_id="eu_negative",
            lookup_status="match",
            reason="awaiting reviewer",
            acceptance_policy_ref="policy/standard@1",
        ),
    )


def test_delivery_requires_real_validated_artifacts_and_required_completion() -> None:
    delivered_payload = _delivery_item("delivered").model_dump(mode="json")
    delivered_payload["artifact_refs"] = []
    with pytest.raises(ValidationError, match="artifact|产物"):
        DeliveryItem.model_validate(delivered_payload)

    with pytest.raises(ValidationError, match="complete|required|交付"):
        _delivery_state("complete", _delivery_item("pending"))

    delivered = _delivery_state("complete", _delivery_item("delivered"))
    assert delivered.required_deliveries_complete

    optional_missing = _delivery_state(
        "complete", _delivery_item("missing", requirement="optional"),
    )
    assert optional_missing.required_deliveries_complete


def test_hypothesis_evidence_unknowns_and_falsification_actions_are_deterministic() -> None:
    base = {
        "hypothesis_id": "hyp_test",
        "question_id": "q_root",
        "statement": _text("假设", "Hypothesis"),
        "support_evidence_ids": (),
        "counter_evidence_ids": (),
        "unknowns": (),
        "alternative_hypothesis_ids": (),
        "next_actions": (),
        "mechanism_candidate": None,
        "created_at": NOW,
        "updated_at": NOW,
    }
    with pytest.raises(ValidationError, match="support|支持"):
        Hypothesis(status="supported", **base)
    with pytest.raises(ValidationError, match="unknown|未知|next_actions|动作"):
        Hypothesis(status="undetermined", **base)

    action = HypothesisAction(
        action_id="action_review",
        capability_id="video.review",
        arguments={"window": [0, 1]},
        expected_evidence_gain=_text("取得反证", "Obtain counter-evidence"),
        why=_text("检验假设", "Test the hypothesis"),
    )
    hypothesis = Hypothesis(
        status="undetermined",
        **base
        | {
            "unknowns": (HypothesisUnknown(code="process_unseen", text=_text("未见过程", "Process unseen")),),
            "next_actions": (action,),
        },
    )
    assert hypothesis.next_actions == (action,)


def test_entity_graph_rejects_identity_claims_and_dangling_tracklet_links() -> None:
    entity = Entity(
        entity_id="entity_1",
        video_id="src_test",
        cls="object",
        anonymous_label=_text("匿名对象", "Anonymous object"),
        first_t=0,
        last_t=1,
        tracklet_ids=("trk_1",),
        appearance_candidate_ids=(),
        merged_into=None,
        continuity="continuous",
        evidence_ids=("obs_1",),
        identity_claim_prohibited=True,
    )
    payload = _entity_graph().model_dump(mode="json")
    invalid_entity = entity.model_dump(mode="json") | {"identity_claim_prohibited": False}
    payload["entities"] = [invalid_entity]
    with pytest.raises(ValidationError):
        EntityGraph.model_validate(payload)

    payload = _entity_graph().model_dump(mode="json")
    payload["entities"] = [entity.model_dump(mode="json")]
    with pytest.raises(ValidationError, match="tracklet|轨迹"):
        EntityGraph.model_validate(payload)

    tracklet = Tracklet(
        tracklet_id="trk_1",
        entity_id="entity_1",
        video_id="src_test",
        points=({"t": 0, "frame_no": 0, "bbox": [0, 0, 1, 1], "coordinate_space": "normalized_xyxy"},),
        observation_ids=("obs_1",),
        status="active",
        continuity_candidates=(),
    )
    payload["tracklets"] = [tracklet.model_dump(mode="json")]
    assert len(EntityGraph.model_validate(payload).tracklets) == 1


def test_compression_must_declare_drops_and_recovery() -> None:
    with pytest.raises(ValidationError, match="declaration|声明"):
        Compression(
            applied=True,
            dropped_counts={"hypotheses": 2},
            declaration=None,
            recovery_refs=("artifact_recovery",),
        )
    with pytest.raises(ValidationError, match="recovery|恢复"):
        Compression(
            applied=True,
            dropped_counts={"hypotheses": 2},
            declaration=_reason("working_set_compressed"),
            recovery_refs=(),
        )

    compression = Compression(
        applied=True,
        dropped_counts={"hypotheses": 2},
        declaration=_reason("working_set_compressed"),
        recovery_refs=("artifact_recovery",),
    )
    revised = _working_set().next_revision(compression=compression, as_of=NOW)
    assert revised.compression.declaration is not None
    assert _working_set().compression.applied is False


def test_working_set_is_snapshot_not_an_event_ledger_and_checks_owner_links() -> None:
    snapshot = _working_set()
    payload = snapshot.model_dump(mode="json")
    payload["events"] = []
    with pytest.raises(ValidationError, match="events"):
        WorkingSet.model_validate(payload)

    payload = snapshot.model_dump(mode="json")
    payload["question_graph"]["investigation_id"] = "inv_other"
    with pytest.raises(ValidationError, match="investigation_id|会话"):
        WorkingSet.model_validate(payload)

    payload = snapshot.model_dump(mode="json")
    payload["delivery_state"]["contract_revision"] = 2
    with pytest.raises(ValidationError, match="contract_revision|任务约定"):
        WorkingSet.model_validate(payload)
