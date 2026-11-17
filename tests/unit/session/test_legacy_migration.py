"""043 T021: loss-preserving, deterministic legacy WorkingSet migration tests."""

from __future__ import annotations

import copy
from datetime import UTC, datetime
import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from panoptes.agent import run_events
from panoptes.agent.session.contracts import (
    AcceptanceCriterion,
    BudgetUsage,
    ClaimPolicy,
    DeliveryRequirement,
    EvidencePolicy,
    Goal,
    LocalizedText,
    Preferences,
    Reason,
    ROI,
    Scope,
    TaskContract,
    Window,
)
from panoptes.agent.session.migrate import (
    LegacyMigrationError,
    migrate_legacy_working_set,
    project_behavior_context,
)
from panoptes.agent.session.state import Fingerprint, TraceRef

pytestmark = pytest.mark.unit
NOW = datetime(2026, 11, 16, 12, 0, tzinfo=UTC)
INV = "inv_legacy"
SOURCE = "v_old"
SESSION_SCHEMA = json.loads(
    (
        Path(__file__).resolve().parents[3]
        / "specs/043-unified-investigation-session/contracts/investigation-session.schema.json"
    ).read_text(encoding="utf-8"),
)
OLD_FP = {
    "content_sha256": "a" * 64,
    "timebase": "decode_frames@1",
    "index": "index-generation-7",
    "criteria": "criteria@2",
    "model": "profile-old",
    "tools": "tools@3",
    "prompt": "prompt@4",
}
NEW_FP = {
    "source_id": SOURCE,
    "content_hash": OLD_FP["content_sha256"],
    "timebase_version": OLD_FP["timebase"],
    "index_version": OLD_FP["index"],
    "criteria_version": OLD_FP["criteria"],
    "model_profile_id": OLD_FP["model"],
    "tool_versions": {"legacy_tools": OLD_FP["tools"]},
    "prompt_version": OLD_FP["prompt"],
}


def _text(zh: str = "文本", en: str = "Text") -> LocalizedText:
    return LocalizedText(zh=zh, en=en)


def _reason(code: str = "reason") -> Reason:
    return Reason(code=code, text=_text("原因", "Reason"))


def _contract() -> TaskContract:
    return TaskContract(
        task_contract_id="tsc_legacy",
        investigation_id=INV,
        tenant_id="tenant_test",
        user_id="user_test",
        revision=3,
        supersedes=(),
        as_of=NOW,
        goal=Goal(original_text="调查旧视频", lang="zh", zh="调查旧视频", en="Investigate the legacy video"),
        scope=Scope(
            source_ids=(SOURCE,),
            windows=(Window(t_start=0, t_end=10, timebase_id="tb_old", timebase_version="decode_frames@1"),),
            rois=(ROI(kind="full_frame", coordinate_space="not_applicable"),),
            included_modalities=("visual", "metadata"),
            excluded_modalities=(),
            target_entity_ids=(),
            target_tracklet_ids=(),
        ),
        hard_constraints=(),
        preferences=Preferences(language="zh", model_profile_id="profile-old", budget_preset="standard"),
        evidence_policy=EvidencePolicy(
            policy_id="evidence_standard",
            version="1",
            strictness="standard",
            negative_policy_ref="policy/negative@1",
            claim_policies=(
                ClaimPolicy(
                    claim_type="other",
                    policy_ref="policy/other@1",
                    measurement_requirement="not_applicable",
                    measurement_not_applicable_reason=_reason("measurement_not_needed"),
                    content_verification_required=True,
                    independent_verification_required=False,
                ),
            ),
        ),
        delivery_requirements=(
            DeliveryRequirement(
                delivery_id="del_report",
                kind="report",
                requirement="required",
                title=_text("报告", "Report"),
                validation_policy_ref="delivery/report@1",
            ),
        ),
        budget_limits=BudgetUsage(wall_s=20, cpu_s=10, decoded_frames=100),
        status="active",
        created_by="user",
        created_at=NOW,
    )


def _pointer(observation_id: str = "obs_old") -> dict:
    return {
        "t_start": 1.0,
        "t_end": 2.0,
        "observation_id": observation_id,
        "source": {"kind": "vision", "ref": "legacy"},
        "frame_range": {"start": 24, "end": 48},
        "time_base_version": "decode_frames@1",
    }


def _state() -> dict:
    return {
        "schema_version": "investigation.state@1",
        "investigation_id": INV,
        "state_version": 7,
        "status": "running",
        "question": {
            "text": "调查旧视频",
            "lang": "zh",
            "sub_questions": [
                {
                    "sub_question_id": "subq_open",
                    "question_zh": "开放子问题",
                    "question_en": "Open child question",
                    "status": "open",
                    "answered_by_claim_ids": [],
                },
                {
                    "sub_question_id": "subq_answered",
                    "question_zh": "已答子问题",
                    "question_en": "Answered child question",
                    "status": "answered",
                    "answered_by_claim_ids": ["fnd_old"],
                },
            ],
        },
        "scope": {
            "video_id": SOURCE,
            "t_start": 0.0,
            "t_end": 10.0,
            "media_version": "media-v1",
            "catalog_version": "catalog-v1",
            "time_base": {
                "duration_s": 10.0,
                "fps_measured": 24.0,
                "vfr": False,
                "table_version": "decode_frames@1",
                "source": "decoded",
            },
        },
        "fingerprint": copy.deepcopy(OLD_FP),
        "observations": [
            {
                "observation_id": "obs_old",
                "op": "focus",
                "tool": "zoom",
                "span": {"t_start": 1.0, "t_end": 2.0},
                "timestamps": [{"t": 1.0, "frame_no": 24}, {"t": 1.5, "frame_no": 36}],
                "source": {"kind": "vision", "ref": "legacy"},
                "payload": {"fields": {"model": "profile-old", "prompt_version": "prompt@4"}},
                "degraded": None,
                "coverage_delta": {"inspected": [{"t_start": 1.0, "t_end": 2.0, "precision": "fine"}]},
            },
            {
                "observation_id": "obs_index",
                "op": "catalog",
                "tool": "catalog",
                "span": {"t_start": 4.0, "t_end": 5.0},
                "source": {"kind": "catalog", "ref": "legacy"},
                "payload": {"fields": {}},
                "degraded": None,
                "coverage_delta": {"indexed": [{"t_start": 4.0, "t_end": 5.0, "source": "catalog"}]},
            },
        ],
        "entities": [
            {
                "entity_id": "ent_old",
                "class": "person",
                "first_seen_s": 1.0,
                "track": [
                    {"t": 1.0, "frame": 24, "bbox": [1, 2, 3, 4], "observation_id": "obs_old"},
                    {"t": 2.0, "frame": 48, "bbox": [2, 3, 3, 4], "observation_id": "obs_old"},
                ],
                "track_version": 2,
                "consistency": "consistent",
                "appearance_zh": "匿名行人",
                "appearance_en": "Anonymous person",
            },
        ],
        "instance_ledger": {
            "revision": 2,
            "instances": [
                {
                    "instance_id": "inst_old",
                    "kind": "appearance",
                    "t_start": 1.0,
                    "t_end": 2.0,
                    "method": "appearance-criterion@1",
                    "measurement": {"value": 1.0, "unit": "count", "method": "manual-count@1", "validity": "valid"},
                    "evidence": ["obs_old"],
                    "merged_from": [],
                    "split_reason": "",
                    "boundary": {"t0_uncertainty_s": 0.25, "t1_uncertainty_s": 0.5},
                },
            ],
        },
        "findings": [
            {
                "finding_id": "fnd_old",
                "statement_zh": "旧结论",
                "statement_en": "Legacy conclusion",
                "kind": "conclusion",
                "t_start": 1.0,
                "t_end": 2.0,
                "status": "confirmed",
                "evidence": [_pointer()],
                "revision": 4,
                "deleted_at": None,
            },
        ],
        "falsified": [
            {
                "hypothesis_zh": "旧假设不成立",
                "hypothesis_en": "The legacy hypothesis is false",
                "t_start": 1.0,
                "t_end": 2.0,
                "reason_code": "contradicted",
                "evidence_ids": ["obs_old"],
                "at": "2026-11-15T12:00:00Z",
            },
        ],
        "open_questions": [
            {
                "sub_question_id": "subq_open",
                "question_zh": "开放子问题",
                "question_en": "Open child question",
                "status": "open",
                "answered_by_claim_ids": [],
            },
        ],
        "coverage": {
            "duration_s": 10.0,
            "accounted_s": 4.0,
            "inspected": [{"t_start": 1.0, "t_end": 2.0, "precision": "fine"}],
            "measured": [{"t_start": 2.0, "t_end": 3.0, "metric": "gap", "method": "m@1", "validity": "valid"}],
            "sampled": [],
            "indexed": [{"t_start": 4.0, "t_end": 5.0, "source": "catalog"}],
            "failed": [{"t_start": 6.0, "t_end": 7.0, "reason_code": "unavailable"}],
            "unknown": [
                {"t_start": 0.0, "t_end": 1.0},
                {"t_start": 3.0, "t_end": 4.0},
                {"t_start": 5.0, "t_end": 6.0},
                {"t_start": 7.0, "t_end": 10.0},
            ],
            "failed_history": [{"t_start": 6.0, "t_end": 7.0, "reason_code": "unavailable"}],
        },
        "budget": {
            "preset": "standard",
            "dims": {
                "tokens": {"total": 1000, "used": 50},
                "wall_s": {"total": 20, "used": 2},
                "cpu_s": {"total": 10, "used": 1},
                "frames": {"total": 100, "used": 5},
            },
            "stopped_by_budget": False,
            "expansions": [],
        },
        "cost_entries": [
            {
                "entry_id": "cost_old",
                "invocation_id": "call_old",
                "trace_event_id": "evt_old",
                "role": "vision",
                "status": "ok",
                "model": "profile-old",
                "prompt_version": "prompt@4",
                "input_tokens": None,
                "output_tokens": 2,
                "wall_ms": 500,
                "cpu_s": None,
                "frames": 5,
                "at": "2026-11-15T12:00:00Z",
            },
        ],
        "delivery_state": {
            "items": [
                {
                    "delivery_id": "del_report",
                    "status": "validating",
                    "artifact_refs": [
                        {
                            "artifact_id": "artifact_old",
                            "kind": "report",
                            "sha256": "b" * 64,
                            "content_type": "application/json",
                            "size_bytes": 128,
                            "download_ref": "artifacts/report.json",
                        },
                    ],
                    "validation": {
                        "exists": True,
                        "schema_valid": False,
                        "content_valid": False,
                        "references_valid": True,
                        "bilingual_valid": True,
                        "checked_at": None,
                        "error_codes": ["not_checked"],
                    },
                },
            ],
        },
    }


def _slots() -> dict:
    return {
        "video_ids": [SOURCE],
        "query": "调查旧视频",
        "output": "report",
        "time_range": {"start_s": 0, "end_s": 10},
        "task_id": "task_old",
    }


def _migration(state: dict | None = None, **kwargs):
    return migrate_legacy_working_set(
        task_contract=_contract(),
        trace_cursor=TraceRef.after_planned(
            trace_id="trc_legacy",
            run_id="run_legacy",
            last_event_id="evt_planned",
            last_seq=4,
        ),
        investigation_state=_state() if state is None else state,
        session_slots=_slots(),
        as_of=NOW,
        **kwargs,
    )


def _assert_working_set_schema(result) -> None:
    schema = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$ref": "#/$defs/WorkingSet",
        "$defs": SESSION_SCHEMA["$defs"],
    }
    Draft202012Validator(schema).validate(result.working_set.model_dump(mode="json"))


def test_full_state_slots_and_react_coverage_migrate_deterministically_without_second_ledger() -> None:
    state = _state()
    before = copy.deepcopy(state)
    react = {"coverage": copy.deepcopy(state["coverage"]), "video_id": SOURCE}
    first = _migration(state, react_coverage=react)
    second = _migration(state, react_coverage=react)

    assert state == before, "legacy input is read-only"
    assert first.to_dict() == second.to_dict(), "same legacy facts must produce byte-identical projections"
    assert first.working_set.revision == 1
    assert first.origin["source_revision"] == 7
    assert first.origin["snapshot_revision_basis"] == "new_projection_not_legacy_revision"
    assert "events" not in first.working_set.model_dump(mode="python")
    assert first.trace_summary == {
        "planned": 0,
        "revised": 0,
        "executed": 0,
        "observed": 0,
        "finished": 0,
        "rejected": 0,
    }

    graph = first.working_set.entity_graph
    assert [item.entity_id for item in graph.entities] == ["ent_old"]
    assert len(graph.tracklets[0].points) == 2
    assert [item.t for item in graph.timelines] == [1.0, 2.0]
    assert graph.instances[0]["instance_id"] == "inst_old"
    assert graph.instances[0]["activity_status"] == "candidate"
    assert graph.instances[0]["evidence_ids"] == ["obs_old"]
    assert first.working_set.hypothesis_set.hypotheses[0].status == "falsified"
    assert first.claims[0]["revision"] == 4
    assert first.claims[0]["body_eligible"] is False
    assert first.working_set.evidence_graph_ref.head_claim_ids == ("fnd_old",)
    assert {item.question_id for item in first.working_set.question_graph.questions} == {
        "q_root",
        "q_subq_open",
        "q_subq_answered",
    }
    statuses = {item.question_id: item.status for item in first.working_set.question_graph.questions}
    assert statuses["q_subq_open"] == "investigating"
    assert statuses["q_subq_answered"] == "satisfied"
    assert first.working_set.delivery_state.items[0].status == "validating"
    assert first.working_set.budget_ledger["entries"][0]["trace_event_id"] == "evt_old"
    assert first.legacy["slots"]["task_id"] == "task_old"
    assert first.legacy["budget"]["dims"]["tokens"]["used"] == 50
    _assert_working_set_schema(first)


def test_pending_and_plan_executed_reuse_041_projection_without_inventing_execution_or_revision(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def forbidden_writer(*args, **kwargs):
        raise AssertionError("043 migration must not append a second trace")

    monkeypatch.setattr(run_events, "append_trace_event", forbidden_writer)
    records = [
        {
            "event_id": "evt_pending",
            "run_id": "run_legacy",
            "seq": 1,
            "type": "plan_recorded",
            "payload": {"plan_version": 3},
            "created_at": "2026-11-15T12:00:00Z",
        },
        {
            "event_id": "evt_plan_executed",
            "run_id": "run_legacy",
            "seq": 2,
            "type": "plan_executed",
            "payload": {"planned": [{"tool": "zoom"}], "actual": [{"summary": "ambiguous"}]},
            "created_at": "2026-11-15T12:01:00Z",
        },
    ]
    result = migrate_legacy_working_set(
        task_contract=_contract(),
        investigation_state=None,
        legacy_run_events=records,
        session_slots=_slots(),
        as_of=NOW,
    )

    assert result.trace_summary["planned"] == 1
    assert result.trace_summary["revised"] == 1
    assert result.trace_summary["executed"] == 0
    assert (
        result.working_set.trace_cursor.last_event_id
        == "evt_legacy_" + result.working_set.trace_cursor.last_event_id.removeprefix("evt_legacy_")
    )
    assert result.working_set.trace_cursor.last_seq == 2
    assert "plan_execution_ambiguous" in result.loss_codes
    assert "working_set_revision_unavailable" in result.loss_codes
    assert result.origin["source_revision"] is None
    assert result.legacy["execution"]["high_fidelity_recovery"] is False
    assert result.working_set.budget_ledger["entries"] == []


def test_unknown_cost_dimensions_propagate_as_null_not_zero_and_explicit_zero_stays_zero() -> None:
    result = _migration()
    entry = result.working_set.budget_ledger["entries"][0]
    assert entry["usage"]["input_tokens"] is None
    assert entry["usage"]["cpu_s"] is None
    assert entry["usage"]["output_tokens"] == 2
    assert entry["usage"]["wall_s"] == 0.5
    assert entry["usage"]["decoded_frames"] == 5
    assert "input_tokens" in entry["unknown_dimensions"]
    assert result.working_set.budget_ledger["limits"]["input_tokens"]["used"] is None
    assert result.working_set.budget_ledger["limits"]["input_tokens"]["remaining"] is None
    assert result.working_set.budget_ledger["limits"]["wall_s"]["used"] == 0.5
    assert result.working_set.budget_ledger["limits"]["wall_s"]["remaining"] == 19.5
    assert result.working_set.budget_ledger["balance_state"] == "unknown"
    assert "legacy_token_budget_split_unavailable" in result.loss_codes

    state = _state()
    state["cost_entries"][0]["input_tokens"] = 0
    state["cost_entries"][0]["cpu_s"] = 0
    explicit_zero = _migration(state)
    usage = explicit_zero.working_set.budget_ledger["entries"][0]["usage"]
    assert usage["input_tokens"] == 0
    assert usage["cpu_s"] == 0
    assert "input_tokens" not in explicit_zero.working_set.budget_ledger["entries"][0]["unknown_dimensions"]


@pytest.mark.parametrize(
    ("field", "new_value", "expected_lane"),
    [
        ("content_hash", "c" * 64, "inspected"),
        ("timebase_version", "decode_frames@2", "inspected"),
        ("index_version", "index-generation-8", "indexed"),
        ("criteria_version", "criteria@3", "measured"),
        ("model_profile_id", "profile-new", "inspected"),
        ("tool_versions", {"zoom": "zoom@9"}, "inspected"),
        ("prompt_version", "prompt@5", "inspected"),
    ],
)
def test_each_fingerprint_mismatch_invalidates_only_dependent_coverage(
    field: str, new_value, expected_lane: str
) -> None:
    current = dict(NEW_FP)
    current[field] = new_value
    result = _migration(current_fingerprints={SOURCE: current})

    matching = [item for item in result.working_set.invalidations if item.fingerprint_item == field]
    assert matching, field
    affected = {ref for item in matching for ref in item.affected_refs}
    lane_ids = {
        coverage_id
        for lane, segments in result.coverage_sources.items()
        for coverage_id, metadata in segments.items()
        if metadata["lane"] == expected_lane
    }
    assert affected & lane_ids, (field, affected, lane_ids)
    if field not in {"content_hash", "timebase_version"}:
        other_lane = "indexed" if expected_lane != "indexed" else "inspected"
        other_ids = {
            coverage_id
            for segments in result.coverage_sources.values()
            for coverage_id, metadata in segments.items()
            if metadata["lane"] == other_lane
        }
        assert not affected & other_ids, (field, affected, other_ids)
    context = result.behavior_context()
    remaining = {
        coverage_id
        for lane, segments in context["coverage_cube"]["partitions"].items()
        for segment in segments
        for coverage_id in segment["coverage_ids"]
    }
    assert not affected & remaining
    assert context["budget_ledger"]["entries"], "local invalidation must not erase budget history"
    question_status = {item["question_id"]: item["status"] for item in context["question_graph"]["questions"]}
    if field == "index_version":
        assert question_status["q_subq_answered"] == "satisfied"
    else:
        assert question_status["q_subq_answered"] == "investigating", (
            "a changed tool/model/prompt/criteria/source must reopen dependent terminal questions"
        )


def test_unapproved_withdrawn_and_stale_negative_memory_never_enters_behavior_context() -> None:
    base = {
        "acceptance_policy_ref": "policy/negative@1",
        "reason": "legacy reviewed negative",
        "fingerprint": copy.deepcopy(OLD_FP),
        "provenance": {
            "run_id": "run_old",
            "investigation_id": INV,
            "evidence_ids": ["obs_old"],
            "version": "1",
        },
    }
    memories = [
        {"unit_id": "eu_pending", "approval_status": "pending_review", **base},
        {"unit_id": "eu_rejected", "approval_status": "rejected", **base},
        {"unit_id": "eu_withdrawn", "approval_status": "approved", "withdrawn": True, **base},
        {"unit_id": "eu_stale", "approval_status": "approved", **base, "fingerprint": {**OLD_FP, "index": "old-index"}},
        {"unit_id": "eu_approved", "approval_status": "approved", **base},
    ]
    result = _migration(negative_memories=memories, current_fingerprints={SOURCE: NEW_FP})

    refs = {item.unit_id: item.lookup_status for item in result.working_set.evidence_unit_refs}
    assert refs == {"eu_stale": "stale", "eu_approved": "match"}
    assert {item["unit_id"] for item in result.negative_memory_review} == {
        "eu_pending",
        "eu_rejected",
        "eu_withdrawn",
        "eu_stale",
        "eu_approved",
    }
    context = result.behavior_context()
    assert [item["unit_id"] for item in context["evidence_unit_refs"]] == ["eu_approved"]
    assert {item["unit_id"] for item in context["pending_negative_memory"]} == {
        "eu_pending",
        "eu_rejected",
        "eu_withdrawn",
        "eu_stale",
    }


def test_withdrawal_is_retained_as_history_but_removed_from_all_behavior_projections() -> None:
    state = _state()
    state["findings"][0]["deleted_at"] = "2026-11-16T00:00:00Z"
    state["findings"][0]["deleted_reason_zh"] = "撤回"
    state["findings"][0]["deleted_reason_en"] = "Withdrawn"
    withdrawn = ["ent_old", "fnd_old", "obs_old", "inst_old", "eu_approved"]
    memory = {
        "unit_id": "eu_approved",
        "approval_status": "approved",
        "acceptance_policy_ref": "policy/negative@1",
        "reason": "reviewed",
        "fingerprint": copy.deepcopy(OLD_FP),
        "provenance": {"run_id": "run_old", "investigation_id": INV, "evidence_ids": ["obs_old"], "version": "1"},
    }
    result = _migration(
        state,
        negative_memories=[memory],
        withdrawn_refs=withdrawn,
        current_fingerprints={SOURCE: NEW_FP},
    )

    assert result.claims[0]["lifecycle_state"] == "withdrawn"
    assert result.working_set.evidence_graph_ref.head_claim_ids == ()
    assert result.working_set.entity_graph.tracklets[0].status == "withdrawn"
    assert any(item.fingerprint_item == "withdrawal" for item in result.working_set.invalidations)
    context = result.behavior_context()
    assert context["claims"] == []
    assert context["entities"] == []
    assert context["tracklets"] == []
    assert context["timelines"] == []
    assert context["instances"] == []
    assert context["evidence_unit_refs"] == []
    assert context["delivery_state"]["items"][0]["status"] == "superseded"
    remaining_coverage = {
        coverage_id
        for segments in context["coverage_cube"]["partitions"].values()
        for segment in segments
        for coverage_id in segment["coverage_ids"]
    }
    assert not any(
        metadata["observation_ids"] == ["obs_old"]
        for segments in result.coverage_sources.values()
        for coverage_id, metadata in segments.items()
        if coverage_id in remaining_coverage and metadata["observation_ids"] == ["obs_old"]
    )


def test_react_coverage_and_slots_only_keep_losses_and_do_not_fabricate_frame_points() -> None:
    state = _state()
    result = migrate_legacy_working_set(
        task_contract=_contract(),
        trace_cursor=TraceRef.after_planned(
            trace_id="trc_react",
            run_id="run_react",
            last_event_id="evt_react",
            last_seq=1,
        ),
        investigation_state=None,
        react_coverage={SOURCE: state["coverage"]},
        session_slots=_slots(),
        as_of=NOW,
    )

    assert result.origin["source_revision"] is None
    assert result.working_set.entity_graph.entities == ()
    assert result.claims == ()
    segments = [
        segment
        for lane in ("inspected", "measured", "sampled", "indexed")
        for segment in result.working_set.coverage_cube["partitions"][lane]
    ]
    assert segments
    assert all(segment["timestamps"] == [] for segment in segments)
    assert all(segment["max_gap_s"] is None for segment in segments)
    assert all(segment["semantic_status"] == "unknown" for segment in segments)
    assert "coverage_observation_provenance_unavailable" in result.loss_codes
    assert "coverage_frame_points_unavailable" in result.loss_codes
    assert result.legacy["slots"]["output"] == "report"


def test_multi_source_react_coverage_is_not_copied_between_sources() -> None:
    contract = _contract()
    contract = contract.model_copy(
        update={
            "scope": contract.scope.model_copy(update={"source_ids": (SOURCE, "v_other")}),
        }
    )
    other_coverage = {
        "duration_s": 10.0,
        "accounted_s": 1.0,
        "inspected": [],
        "measured": [],
        "sampled": [],
        "indexed": [{"t_start": 7.0, "t_end": 8.0, "source": "catalog"}],
        "failed": [],
        "unknown": [],
        "failed_history": [],
    }
    result = migrate_legacy_working_set(
        task_contract=contract,
        trace_cursor=TraceRef.after_planned(
            trace_id="trc_multi",
            run_id="run_multi",
            last_event_id="evt_multi",
            last_seq=1,
        ),
        investigation_state=_state(),
        react_coverage={SOURCE: _state()["coverage"], "v_other": other_coverage},
        session_slots=_slots() | {"video_ids": [SOURCE, "v_other"]},
        as_of=NOW,
    )

    assert set(result.coverage_sources) == {SOURCE, "v_other"}
    other_indexed = [
        coverage_id
        for coverage_id, metadata in result.coverage_sources["v_other"].items()
        if metadata["lane"] == "indexed"
    ]
    assert len(other_indexed) == 1
    assert result.coverage_sources["v_other"][other_indexed[0]]["t_start"] == 7.0
    assert all(metadata["t_start"] != 7.0 for metadata in result.coverage_sources[SOURCE].values())
    assert len(result.working_set.source_joint_state["sources"]) == 2
    assert len(result.working_set.fingerprints) == 2


def test_missing_claim_revision_and_provenance_are_unknown_not_revision_one() -> None:
    state = _state()
    finding = state["findings"][0]
    finding.pop("revision")
    finding["finding_id"] = "fnd_unversioned"
    state["cost_entries"][0].pop("trace_event_id")
    result = _migration(state)

    assert result.claims[0]["revision"] is None
    assert result.claims[0]["provenance"]["revision_status"] == "unknown"
    assert result.working_set.evidence_graph_ref.revision == 1, (
        "new graph projection revision is not legacy Claim revision"
    )
    assert result.working_set.budget_ledger["entries"][0]["trace_event_id"] == "unknown"
    assert "claim_revision_unavailable" in result.loss_codes
    assert "cost_trace_event_unavailable" in result.loss_codes


def test_delivered_requires_real_complete_validation_not_legacy_ready_label() -> None:
    state = _state()
    item = state["delivery_state"]["items"][0]
    item["status"] = "delivered"
    result = _migration(state)
    assert result.working_set.delivery_state.items[0].status == "validating"
    assert "delivery_validation_incomplete" in result.loss_codes

    item["validation"] = {
        "exists": True,
        "schema_valid": True,
        "content_valid": True,
        "references_valid": True,
        "bilingual_valid": True,
        "checked_at": NOW.isoformat(),
        "error_codes": [],
    }
    delivered = _migration(state)
    assert delivered.working_set.delivery_state.items[0].status == "delivered"
    assert delivered.working_set.delivery_state.status == "complete"

    changed = dict(NEW_FP)
    changed["content_hash"] = "d" * 64
    invalidated = _migration(state, current_fingerprints={SOURCE: changed})
    context = invalidated.behavior_context()
    assert context["delivery_state"]["items"][0]["status"] == "superseded"
    assert context["delivery_state"]["status"] == "partial", (
        "a required superseded delivery can never leave the collection complete"
    )


def test_legacy_without_committed_planned_cursor_fails_closed() -> None:
    with pytest.raises(LegacyMigrationError, match="trace_upstream_unavailable"):
        migrate_legacy_working_set(task_contract=_contract(), investigation_state=_state(), as_of=NOW)

    with pytest.raises(LegacyMigrationError, match="planned_trace_event_required"):
        migrate_legacy_working_set(
            task_contract=_contract(),
            investigation_state=None,
            legacy_run_events=[
                {
                    "event_id": "evt_only_plan_executed",
                    "run_id": "run_legacy",
                    "seq": 1,
                    "type": "plan_executed",
                    "payload": {},
                    "created_at": "2026-11-15T12:00:00Z",
                }
            ],
            as_of=NOW,
        )


def test_behavior_context_api_is_repeatable_and_does_not_mutate_snapshot() -> None:
    result = _migration(current_fingerprints={SOURCE: Fingerprint.model_validate(NEW_FP)})
    before = result.working_set.model_dump(mode="json")
    first = project_behavior_context(result)
    second = project_behavior_context(result)
    assert first == second
    assert result.working_set.model_dump(mode="json") == before
    assert first["claims"][0]["body_eligible"] is False

    changed = dict(NEW_FP)
    changed["index_version"] = "index-generation-8"
    invalidated = _migration(current_fingerprints={SOURCE: changed})
    assert invalidated.working_set.working_set_id != result.working_set.working_set_id, (
        "different inheritance/revalidation inputs must not reuse one revision-1 snapshot identity"
    )

    direct = _migration(current_fingerprints=Fingerprint.model_validate(NEW_FP))
    assert direct.working_set.invalidations == ()
