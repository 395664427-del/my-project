"""043 T093: complete cross-turn WorkingSet inheritance and local revalidation."""
from __future__ import annotations

import copy
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from panoptes.agent import run_events
from panoptes.agent.loop.inherit import resume_working_set
from panoptes.agent.session import migrate as migrate_mod
from panoptes.agent.session.contracts import (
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
from panoptes.agent.session.migrate import inherit_working_set, migrate_legacy_working_set
from panoptes.agent.session.state import TraceRef
from panoptes.agent.session.store import InvestigationSessionStore
from panoptes.platform.db import Database

pytestmark = pytest.mark.unit
NOW = datetime(2026, 11, 16, 12, 0, tzinfo=UTC)
INV = "inv_inherit"
SOURCE = "v_inherit"
OWNER = {"tenant_id": "tenant_inherit", "user_id": "user_inherit"}
OLD_FP = {
    "content_sha256": "a" * 64,
    "timebase": "decoded-pts@1",
    "index": "generation-7",
    "criteria": "criteria@2",
    "model": "vision@3",
    "tools": "tools@4",
    "prompt": "prompt@5",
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
PLANNED = (
    Path(__file__).resolve().parents[3]
    / "specs/041-run-trace-single-source/contracts/examples/valid/001-planned.json"
)


def _text(zh: str, en: str) -> LocalizedText:
    return LocalizedText(zh=zh, en=en)


def _reason(code: str = "reason") -> Reason:
    return Reason(code=code, text=_text("原因", "Reason"))


def _contract() -> TaskContract:
    return TaskContract(
        task_contract_id="tsc_inherit",
        investigation_id=INV,
        **OWNER,
        revision=2,
        supersedes=(),
        as_of=NOW,
        goal=Goal(original_text="持续调查", lang="zh", zh="持续调查", en="Continue investigating"),
        scope=Scope(
            source_ids=(SOURCE,),
            windows=(Window(t_start=0, t_end=10, timebase_id="tb", timebase_version="decoded-pts@1"),),
            rois=(ROI(kind="full_frame", coordinate_space="not_applicable"),),
            included_modalities=("visual", "metadata"),
            excluded_modalities=(),
            target_entity_ids=(),
            target_tracklet_ids=(),
        ),
        hard_constraints=(),
        preferences=Preferences(language="zh", model_profile_id="vision@3", budget_preset="standard"),
        evidence_policy=EvidencePolicy(
            policy_id="evidence_standard",
            version="2",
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
            DeliveryRequirement(
                delivery_id="del_list",
                kind="list",
                requirement="optional",
                title=_text("清单", "List"),
                validation_policy_ref="delivery/list@1",
            ),
        ),
        budget_limits=BudgetUsage(wall_s=20, cpu_s=10, decoded_frames=100),
        status="active",
        created_by="user",
        created_at=NOW,
    )


def _pointer(observation_id: str) -> dict:
    return {
        "t_start": 1.0,
        "t_end": 2.0,
        "observation_id": observation_id,
        "source": {"kind": "vision", "ref": "legacy"},
        "frame_range": {"start": 24, "end": 48},
        "time_base_version": "decoded-pts@1",
    }


def _artifact(artifact_id: str) -> dict:
    return {
        "artifact_id": artifact_id,
        "kind": "report",
        "sha256": "b" * 64,
        "content_type": "application/json",
        "size_bytes": 128,
        "download_ref": f"artifacts/{artifact_id}.json",
    }


def _state() -> dict:
    return {
        "schema_version": "investigation.state@1",
        "investigation_id": INV,
        "state_version": 7,
        "status": "running",
        "question": {
            "text": "持续调查",
            "lang": "zh",
            "sub_questions": [
                {
                    "sub_question_id": "subq_open",
                    "question_zh": "开放子目标",
                    "question_en": "Open child goal",
                    "status": "open",
                    "answered_by_claim_ids": [],
                },
                {
                    "sub_question_id": "subq_answered",
                    "question_zh": "已答子目标",
                    "question_en": "Answered child goal",
                    "status": "answered",
                    "answered_by_claim_ids": ["fnd_old"],
                },
                {
                    "sub_question_id": "subq_other",
                    "question_zh": "另一已答子目标",
                    "question_en": "Another answered child goal",
                    "status": "answered",
                    "answered_by_claim_ids": ["fnd_other"],
                },
            ],
        },
        "scope": {
            "video_id": SOURCE,
            "t_start": 0.0,
            "t_end": 10.0,
            "time_base": {"duration_s": 10.0, "fps_measured": 24.0, "table_version": "decoded-pts@1"},
        },
        "fingerprint": copy.deepcopy(OLD_FP),
        "observations": [
            {
                "observation_id": "obs_old",
                "op": "focus",
                "tool": "zoom",
                "span": {"t_start": 1.0, "t_end": 2.0},
                "timestamps": [{"t": 1.0, "frame_no": 24}, {"t": 1.5, "frame_no": 36}],
                "payload": {"fields": {"model": "vision@3", "prompt_version": "prompt@5"}},
                "coverage_delta": {"inspected": [{"t_start": 1.0, "t_end": 2.0}]},
            },
            {
                "observation_id": "obs_index",
                "op": "catalog",
                "tool": "catalog",
                "span": {"t_start": 4.0, "t_end": 5.0},
                "timestamps": [{"t": 4.5, "frame_no": 108}],
                "payload": {"fields": {}},
                "coverage_delta": {"indexed": [{"t_start": 4.0, "t_end": 5.0, "source": "catalog"}]},
            },
        ],
        "entities": [
            {
                "entity_id": "ent_old",
                "class": "person",
                "track": [
                    {"t": 1.0, "frame": 24, "bbox": [1, 2, 3, 4], "observation_id": "obs_old"},
                    {"t": 2.0, "frame": 48, "bbox": [2, 3, 3, 4], "observation_id": "obs_old"},
                ],
                "consistency": "consistent",
                "appearance_zh": "匿名行人",
                "appearance_en": "Anonymous person",
            }
        ],
        "timelines": [
            {"entity_id": "ent_old", "state": "lost", "t": 2.5, "evidence_ids": ["obs_old"], "source": "inferred"}
        ],
        "instance_ledger": {
            "instances": [
                {
                    "instance_id": "inst_old",
                    "kind": "appearance",
                    "t_start": 1.0,
                    "t_end": 2.0,
                    "actor_entity_id": "ent_old",
                    "method": "appearance@1",
                    "evidence": ["obs_old"],
                }
            ]
        },
        "findings": [
            {
                "finding_id": "fnd_old",
                "statement_zh": "旧结论",
                "statement_en": "Legacy conclusion",
                "status": "confirmed",
                "evidence": [_pointer("obs_old")],
                "revision": 4,
            },
            {
                "finding_id": "fnd_other",
                "statement_zh": "索引结论",
                "statement_en": "Indexed conclusion",
                "status": "confirmed",
                "evidence": [_pointer("obs_index")],
                "revision": 2,
            },
        ],
        "falsified": [
            {
                "hypothesis_id": "hyp_false",
                "question_id": "subq_open",
                "hypothesis_zh": "旧假设不成立",
                "hypothesis_en": "The legacy hypothesis is false",
                "evidence_ids": ["obs_old"],
                "at": "2026-11-15T12:00:00Z",
            }
        ],
        "hypotheses": [
            {
                "hypothesis_id": "hyp_active",
                "question_id": "subq_open",
                "statement": {"zh": "待检验假设", "en": "Hypothesis under test"},
                "status": "active",
                "support_evidence_ids": ["obs_old"],
                "counter_evidence_ids": [],
                "created_at": "2026-11-15T12:00:00Z",
                "updated_at": "2026-11-15T12:00:00Z",
            }
        ],
        "open_questions": [
            {
                "sub_question_id": "subq_open",
                "question_zh": "开放子目标",
                "question_en": "Open child goal",
                "status": "open",
                "answered_by_claim_ids": [],
            }
        ],
        "coverage": {
            "duration_s": 10.0,
            "accounted_s": 4.0,
            "inspected": [{"t_start": 1.0, "t_end": 2.0}],
            "measured": [{"t_start": 2.0, "t_end": 3.0, "method": "m@1", "validity": "valid"}],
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
                "model": "vision@3",
                "input_tokens": None,
                "output_tokens": 2,
                "wall_ms": 500,
                "cpu_s": None,
                "frames": 5,
                "at": "2026-11-15T12:00:00Z",
            }
        ],
        "delivery_state": {
            "items": [
                {
                    "delivery_id": "del_report",
                    "status": "validating",
                    "requested_claim_ids": ["fnd_old"],
                    "artifact_refs": [_artifact("artifact_report")],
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
                {
                    "delivery_id": "del_list",
                    "status": "delivered",
                    "requested_claim_ids": ["fnd_other"],
                    "artifact_refs": [_artifact("artifact_list")],
                    "validation": {
                        "exists": True,
                        "schema_valid": True,
                        "content_valid": True,
                        "references_valid": True,
                        "bilingual_valid": True,
                        "checked_at": NOW.isoformat(),
                        "error_codes": [],
                    },
                },
            ]
        },
    }


def _slots() -> dict:
    return {"video_ids": [SOURCE], "query": "持续调查", "output": "report", "task_id": "task_old"}


def _migration(state: dict | None = None, **kwargs):
    return migrate_legacy_working_set(
        task_contract=_contract(),
        trace_cursor=TraceRef.after_planned(
            trace_id="trc_inherit", run_id="run_inherit", last_event_id="evt_planned", last_seq=1
        ),
        investigation_state=_state() if state is None else state,
        session_slots=_slots(),
        as_of=NOW,
        **kwargs,
    )


def _memory(unit_id: str, status: str, **changes) -> dict:
    return {
        "unit_id": unit_id,
        "approval_status": status,
        "acceptance_policy_ref": "policy/negative@1",
        "fingerprint": copy.deepcopy(OLD_FP),
        "provenance": {
            "run_id": "run_old",
            "investigation_id": INV,
            "evidence_ids": ["obs_old"],
            "version": "1",
        },
        **changes,
    }


def _coverage_ids(context: dict, lane: str) -> set[str]:
    return {
        coverage_id
        for segment in context["coverage_cube"]["partitions"][lane]
        for coverage_id in segment["coverage_ids"]
    }


def test_complete_working_set_inheritance_preserves_all_domains_and_slots_are_read_only() -> None:
    slots = _slots()
    before = copy.deepcopy(slots)
    previous = _migration(current_fingerprints={SOURCE: NEW_FP})
    inherited = inherit_working_set(
        previous,
        current_fingerprints={SOURCE: NEW_FP},
        session_slots=slots,
    )

    assert slots == before
    assert inherited.slots["query"] == slots["query"]
    assert inherited.slots["task_id"] == slots["task_id"]
    assert inherited.slots is not slots
    assert inherited.status == "restored"
    assert inherited.media_recomputed is False
    assert inherited.model_recomputed is False
    graph = inherited.working_set.entity_graph
    assert [item.entity_id for item in graph.entities] == ["ent_old"]
    assert len(graph.timelines) == 3
    assert graph.instances[0]["instance_id"] == "inst_old"
    assert {item.hypothesis_id for item in inherited.working_set.hypothesis_set.hypotheses} == {
        "hyp_false",
        "hyp_active",
    }
    assert inherited.migration.claims[0]["revision"] == 4
    assert inherited.working_set.evidence_graph_ref.head_claim_ids == ("fnd_old", "fnd_other")
    assert _coverage_ids(inherited.context, "inspected")
    assert _coverage_ids(inherited.context, "indexed")
    assert {item.question_id for item in inherited.working_set.question_graph.questions} == {
        "q_root",
        "q_subq_open",
        "q_subq_answered",
        "q_subq_other",
    }
    assert len(inherited.working_set.delivery_state.items) == 2
    assert inherited.working_set.budget_ledger["entries"][0]["entry_id"] == "cost_old"

    changed_slots = inherited.slots
    changed_slots["query"] = "新追问"
    assert inherited.working_set.working_set_id == previous.working_set.working_set_id
    assert previous.legacy["slots"]["query"] == "持续调查", "旧 slots 只能作只读投影"


@pytest.mark.parametrize(
    ("field", "new_value", "affected_lane", "unaffected_lane"),
    [
        ("content_hash", "c" * 64, "inspected", None),
        ("timebase_version", "decoded-pts@2", "inspected", None),
        ("index_version", "generation-8", "indexed", "inspected"),
        ("criteria_version", "criteria@3", "measured", "indexed"),
        ("model_profile_id", "vision@4", "inspected", "indexed"),
        ("tool_versions", {"zoom": "zoom@9"}, "inspected", "indexed"),
        ("prompt_version", "prompt@6", "inspected", "indexed"),
    ],
)
def test_each_fingerprint_change_invalidates_only_dependent_working_set_facts(
    field: str,
    new_value,
    affected_lane: str,
    unaffected_lane: str | None,
) -> None:
    previous = _migration(current_fingerprints={SOURCE: NEW_FP})
    before_coverage = _coverage_ids(previous.behavior_context(), affected_lane)
    current = dict(NEW_FP)
    current[field] = new_value

    inherited = inherit_working_set(previous, current_fingerprints={SOURCE: current})

    assert inherited.status == "partially_invalidated"
    assert field in inherited.changed_items
    matching = [item for item in inherited.working_set.invalidations if item.fingerprint_item == field]
    assert matching
    affected = {ref for item in matching for ref in item.affected_refs}
    assert affected & before_coverage
    assert not affected & _coverage_ids(inherited.context, affected_lane)
    assert inherited.context["budget_ledger"]["entries"], "局部失效绝不删除历史成本"
    if unaffected_lane is not None:
        assert _coverage_ids(inherited.context, unaffected_lane), (
            f"{field} 不得把无关 {unaffected_lane} 覆盖一并丢弃"
        )
        assert inherited.recompute_refs, "变化项必须给出显式重取清单，而非静默沿用"
    assert inherited.working_set.fingerprints == previous.working_set.fingerprints, (
        "重校验不得把旧指纹静默洗成新指纹"
    )


def test_withdrawal_propagates_through_dependencies_without_erasing_unrelated_delivery() -> None:
    previous = _migration(current_fingerprints={SOURCE: NEW_FP})
    inherited = inherit_working_set(
        previous,
        current_fingerprints={SOURCE: NEW_FP},
        withdrawn_refs=["obs_old", "fnd_old"],
    )

    context = inherited.context
    assert {item["claim_id"] for item in context["claims"]} == {"fnd_other"}
    assert context["entities"] == []
    assert context["tracklets"] == []
    assert context["timelines"] == []
    assert context["instances"] == []
    assert context["hypotheses"] == []
    assert _coverage_ids(context, "indexed")
    assert not _coverage_ids(context, "inspected")
    statuses = {item["question_id"]: item["status"] for item in context["question_graph"]["questions"]}
    assert statuses["q_subq_answered"] == "investigating"
    assert statuses["q_subq_other"] == "satisfied"
    deliveries = {item["delivery_id"]: item["status"] for item in context["delivery_state"]["items"]}
    assert deliveries == {"del_report": "superseded", "del_list": "delivered"}
    assert any(item.fingerprint_item == "withdrawal" for item in inherited.working_set.invalidations)


def test_unapproved_negative_memory_is_absent_from_planning_context_and_kept_only_for_review() -> None:
    memories = [
        _memory("eu_pending", "pending_review"),
        _memory("eu_rejected", "rejected"),
        _memory("eu_withdrawn", "approved", withdrawn=True),
        _memory("eu_stale", "approved", fingerprint={**OLD_FP, "index": "old-generation"}),
        _memory("eu_approved", "approved"),
    ]
    previous = _migration(
        negative_memories=memories,
        current_fingerprints={SOURCE: NEW_FP},
    )

    inherited = inherit_working_set(previous, current_fingerprints={SOURCE: NEW_FP})
    serialized_context = json.dumps(inherited.context, ensure_ascii=False, sort_keys=True)
    assert "pending_negative_memory" not in inherited.context
    for unit_id in ("eu_pending", "eu_rejected", "eu_withdrawn", "eu_stale"):
        assert unit_id not in serialized_context
    assert [item["unit_id"] for item in inherited.context["evidence_unit_refs"]] == ["eu_approved"]
    assert {item["unit_id"] for item in inherited.negative_memory_review} == {
        "eu_pending",
        "eu_rejected",
        "eu_withdrawn",
        "eu_stale",
        "eu_approved",
    }


def test_readiness_only_generation_cannot_be_restored_as_a_fingerprint_match() -> None:
    state = _state()
    state["fingerprint"]["index"] = "ready"
    previous = _migration(state)
    current = dict(NEW_FP)
    current["index_version"] = "ready"

    inherited = inherit_working_set(previous, current_fingerprints={SOURCE: current})

    assert inherited.status == "partially_invalidated"
    assert "index_version" in inherited.changed_items
    assert any(
        item.fingerprint_item == "index_version"
        for item in inherited.working_set.invalidations
    )
    assert not _coverage_ids(inherited.context, "indexed")
    assert _coverage_ids(inherited.context, "inspected")


def test_exact_legacy_restore_does_not_invent_a_new_generation_check() -> None:
    state = _state()
    state["fingerprint"]["tools"] = ""
    previous = _migration(state)

    inherited = inherit_working_set(previous)

    assert inherited.status == "restored"
    assert inherited.migration is previous
    assert inherited.working_set is previous.working_set


def test_unknown_historical_and_resume_costs_remain_null_not_zero() -> None:
    previous = _migration(current_fingerprints={SOURCE: NEW_FP})
    inherited = inherit_working_set(previous, current_fingerprints={SOURCE: NEW_FP})

    entry = inherited.working_set.budget_ledger["entries"][0]
    assert entry["usage"]["input_tokens"] is None
    assert entry["usage"]["cpu_s"] is None
    assert inherited.working_set.budget_ledger["limits"]["input_tokens"]["used"] is None
    assert inherited.working_set.budget_ledger["limits"]["input_tokens"]["remaining"] is None
    assert inherited.cost["status"] == "unknown"
    assert set(inherited.cost["usage"]) == set(inherited.cost["unknown_dimensions"])
    assert all(value is None for value in inherited.cost["usage"].values())


def _append_planned(db: Database, session: dict) -> dict:
    event = json.loads(PLANNED.read_text(encoding="utf-8"))
    for key in ("event_id", "seq", "recorded_at", "request_hash"):
        event.pop(key, None)
    event.update({
        "trace_id": session["trace_ref"]["trace_id"],
        **OWNER,
        "run_id": session["trace_ref"]["run_id"],
        "turn_id": "turn_inherit",
        "invocation_id": "call_inherit",
        "working_set_revision": 1,
        "idempotency_key": "session.inherit.test.planned",
    })
    return run_events.append_trace_event(db, **OWNER, event=event)


def test_same_session_restore_uses_t013_snapshot_without_migration_or_recompute(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db = Database(tmp_path / "inherit.db")
    store = InvestigationSessionStore(db, **OWNER)
    session = store.create_session(
        investigation_id=INV,
        trace_id="trc_inherit",
        run_id="run_inherit",
        video_id=SOURCE,
        conversation_id="conversation_inherit",
    )
    event = _append_planned(db, session)
    cursor = TraceRef.after_planned(
        trace_id=event["trace_id"],
        run_id=event["run_id"],
        last_event_id=event["event_id"],
        last_seq=event["seq"],
    )
    previous = _migration(current_fingerprints={SOURCE: NEW_FP})
    snapshot = previous.working_set.model_copy(update={"trace_cursor": cursor})
    store.append_working_set(snapshot, expected_parent_revision=0)

    def forbidden_migration(**_kwargs):
        raise AssertionError("native WorkingSet restore must not rerun legacy migration")

    monkeypatch.setattr(migrate_mod, "migrate_legacy_working_set", forbidden_migration)
    first = resume_working_set(
        store,
        investigation_id=INV,
        current_fingerprints={SOURCE: NEW_FP},
        session_slots=_slots(),
        migration=previous,
    )
    second = resume_working_set(
        store,
        investigation_id=INV,
        current_fingerprints={SOURCE: NEW_FP},
        session_slots=_slots(),
        migration=first.migration,
    )

    assert first.status == second.status == "restored"
    assert first.working_set.working_set_id == second.working_set.working_set_id == snapshot.working_set_id
    assert first.working_set.revision == second.working_set.revision == 1
    assert not first.media_recomputed and not first.model_recomputed
    assert not second.media_recomputed and not second.model_recomputed
    assert store.get_session(INV)["working_set_revision"] == 1
    assert len(store.list_working_sets(INV)) == 1, "恢复只读，不追加重复快照/成本/事件"
    assert second.migration is first.migration
