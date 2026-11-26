"""043 T120-T124 multi-source investigation mechanism tests.

All media, model and topology inputs are synthetic.  These tests prove orchestration,
trace, provenance and failure semantics only; they are not real-camera quality evidence.
"""
from __future__ import annotations

import sys
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from panoptes.agent import run_events
from panoptes.agent.loop.camera_topology import CameraTopology
from panoptes.agent.session.multisource import (
    NextSourceRequest,
    SourceSpec,
    anonymous_associations,
    investigate_source_descriptor,
)
from panoptes.agent.session.service import InvestigationSession, SessionTurnResult
from panoptes.evidence.graph import (
    Conflict,
    EvidenceError,
    EvidenceGraph,
    LocalizedText as EvidenceLocalizedText,
    Scope,
)

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.integration import test_session_service as fixtures  # noqa: E402
from tests.unit.session import test_stop_policy as stop_fixtures  # noqa: E402

NOW = stop_fixtures.NOW
OWNER = fixtures.OWNER
INV = fixtures.INV


def _window(source_id: str, start: float = 0.0, end: float = 20.0):
    from panoptes.agent.session.contracts import Window

    return Window(
        t_start=start,
        t_end=end,
        timebase_id=f"tb_{source_id}",
        timebase_version="1",
    )


def _source(
    source_id: str,
    hash_letter: str,
    *,
    duplicate_of: str | None = None,
    independence_group_id: str | None = None,
    time_semantics: str = "camera_relative",
    clock_offset_s: float | None = 0.0,
    clock_uncertainty_s: float | None = 0.0,
    timezone: str = "UTC",
) -> SourceSpec:
    return SourceSpec(
        source_id=source_id,
        content_hash="sha256:" + hash_letter * 64,
        timebase_id=f"tb_{source_id}",
        timebase_version="1",
        media_kind="video",
        duplicate_of=duplicate_of,
        independence_group_id=independence_group_id or f"ig_{source_id}",
        camera_id=f"cam_{source_id}",
        timezone=timezone,
        time_semantics=time_semantics,
        clock_offset_s=clock_offset_s,
        clock_uncertainty_s=clock_uncertainty_s,
        topology_ref="topology/test@1",
        media_start_wall_time=datetime(2026, 11, 16, 12, 0, tzinfo=UTC),
    )


def _usage(*, model_calls: int = 0) -> dict[str, Any]:
    from panoptes.agent.session.budget import DIMENSIONS

    return {
        **{dimension: 0 for dimension in DIMENSIONS},
        "model_calls": model_calls,
        "input_tokens": 100 if model_calls else 0,
        "output_tokens": 20 if model_calls else 0,
        "unknown_dimensions": [],
    }


def _request(
    source: SourceSpec,
    key: str,
    *,
    start: float = 0.0,
    end: float = 20.0,
    modality: str = "visual",
    depends_on_evidence_ids: tuple[str, ...] = (),
    depends_on_hypothesis_revision: int | None = None,
    depends_on_invocation_id: str | None = None,
) -> NextSourceRequest:
    return NextSourceRequest(
        source_id=source.source_id,
        question_id="q_root",
        hypothesis_id=None,
        window=_window(source.source_id, start, end),
        modality=modality,
        target_entity_ids=(),
        target_tracklet_ids=(),
        depends_on_evidence_ids=depends_on_evidence_ids,
        depends_on_hypothesis_revision=depends_on_hypothesis_revision,
        depends_on_invocation_id=depends_on_invocation_id,
        why=fixtures._text(f"调查来源 {source.source_id}", f"Investigate {source.source_id}"),
        expected_evidence_gain=fixtures._text("取得该来源的新证据", "Gain source-specific evidence"),
        gap_kind="time",
        estimated_usage=_usage(model_calls=1),
        idempotency_key=key,
    )


def _cost(source_id: str) -> dict[str, Any]:
    return {
        "entry_id": f"cost_{source_id}",
        "kind": "direct_model",
        "capability_id": "investigate_source",
        "model_profile_id": "fake-vision",
        "prompt_version": "session.multisource.test@1",
        "usage": _usage(model_calls=1),
    }


def _raw_outcome(request: NextSourceRequest) -> dict[str, Any]:
    source = request.source
    assert source is not None
    observation_id = f"obs_{source.source_id}"
    evidence = {"kind": "observation", "id": observation_id}
    descriptor = investigate_source_descriptor()
    observation = {
        "evidence": evidence,
        "observation_type": "visual" if request.modality == "visual" else "asr",
        "source_id": source.source_id,
        "content_hash": source.content_hash,
        "validity": "valid",
        "semantic_status": "succeeded",
        "typed_payload": {"summary": f"accepted:{source.source_id}"},
        "artifact_refs": [],
    }
    coverage = {
        "coverage_id": f"cov_{source.source_id}",
        "question_id": request.question_id,
        "partition": "sampled",
        "window": request.window.model_dump(mode="json"),
        "timestamps": [{
            "t": request.window.t_start,
            "frame_no": 1,
            "observation_id": observation_id,
        }],
        "max_gap_s": request.window.t_end - request.window.t_start,
        "roi": stop_fixtures._roi(),
        "modality": request.modality,
        "method": descriptor.method_ref,
        "semantic_status": "succeeded",
        "measurement_validity": "not_applicable",
        "evidence_refs": [evidence],
        "record_status": "committed",
        "supersedes": [],
        "derivation": "tool_result",
    }
    return {
        "observations": (observation,),
        "coverage_delta": (coverage,),
        "cost_entries": (_cost(source.source_id),),
        "result": {},
    }


def _child_graph(
    request: NextSourceRequest,
    status: str,
    *,
    conflict: bool = False,
    claim_type: str = "scene_attribute",
) -> EvidenceGraph:
    source = request.source
    assert source is not None
    sid = source.source_id
    child_inv = f"inv_child_{sid}"
    base = stop_fixtures._evidence_graph(claim_type=claim_type)
    window = base.observations[0].window.model_copy(update={
        "t_start": request.window.t_start,
        "t_end": request.window.t_end,
        "timebase_id": request.window.timebase_id,
        "timebase_version": request.window.timebase_version,
    })
    observation = base.observations[0].model_copy(update={
        "observation_id": f"obs_{sid}",
        "investigation_id": child_inv,
        "source_id": sid,
        "content_hash": source.content_hash,
        "timebase_id": request.window.timebase_id,
        "window": window,
        "timestamps": [base.observations[0].timestamps[0].model_copy(update={
            "t": request.window.t_start,
            "observation_id": f"obs_{sid}",
        })],
    })
    claim_id = f"clm_{sid}"
    citation_id = f"cit_{sid}"
    verification_id = f"ver_{sid}"
    citation = base.citations[0].model_copy(update={
        "citation_id": citation_id,
        "claim_id": claim_id,
        "evidence_refs": [base.citations[0].evidence_refs[0].model_copy(update={"id": f"obs_{sid}"})],
        "locators": [base.citations[0].locators[0].model_copy(update={
            "source_id": sid,
            "window": window,
        })],
        "verification_ids": [verification_id],
    })
    verifications = deepcopy(base.verifications)
    for verification in verifications:
        verification["verification_id"] = verification_id
        verification["claim_id"] = claim_id
        for layer_name in ("formal", "content", "reasoning", "independent"):
            verification[layer_name]["evidence_ids"] = [f"obs_{sid}"]
        for aspect in verification["aspects"]:
            aspect["required_evidence_ids"] = [f"obs_{sid}"]
            for layer_name in ("formal", "content", "reasoning"):
                aspect[layer_name]["evidence_ids"] = [f"obs_{sid}"]
    conflicts = []
    if conflict:
        conflicts = [Conflict(
            code="source_conflict",
            left_evidence_ids=[f"obs_{sid}"],
            right_evidence_ids=[f"obs_{sid}"],
            resolution_policy="preserve_conflict",
            reason=EvidenceLocalizedText(
                zh="来源冲突必须保留供复核。",
                en="The source conflict is preserved for review.",
            ),
        )]
    claim = base.claims[0].model_copy(update={
        "claim_id": claim_id,
        "claim_key": f"clk_{sid}",
        "statement": base.claims[0].statement.model_copy(update={
            "zh": f"来源 {sid} 的结论", "en": f"Claim from {sid}",
        }),
        "status": status,
        "scope": Scope(
            source_ids=[sid],
            windows=[window],
            rois=base.claims[0].scope.rois,
        ),
        "evidence_ids": [f"obs_{sid}"],
        "citation_ids": [citation_id],
        "verification_ids": [verification_id],
        "conflicts": conflicts,
        "body_eligible": status != "unreviewed" and not conflict,
    })
    graph = EvidenceGraph(
        evidence_graph_id=f"evg_child_{sid}",
        investigation_id=child_inv,
        tenant_id=base.tenant_id,
        user_id=base.user_id,
        revision=1,
        as_of=base.as_of,
        status="active",
        policy_version=base.policy_version,
    )
    graph.add_observation(observation)
    graph.add_citation(citation)
    graph.verifications.extend(verifications)
    graph.add_claim(claim)
    return graph


def _hypothesis_revision(request: NextSourceRequest):
    current = stop_fixtures._hypothesis_set(
        stop_fixtures._hypothesis(status="supported"),
        status="settled",
    )
    hypothesis = current.hypotheses[0].model_copy(update={
        "status": "active",
        "support_evidence_ids": (f"obs_{request.source_id}",),
        "next_actions": (
            stop_fixtures._action().model_copy(update={
                "action_id": "action_follow_new_source_evidence",
                "capability_id": "investigate_source",
                "arguments": {"source_id": "src_b", "window": [12.0, 18.0], "modality": "audio"},
            }),
        ),
    })
    return current.model_copy(update={
        "hypothesis_set_id": "hs_test_r2",
        "investigation_id": INV,
        "revision": 2,
        "status": "open",
        "hypotheses": (hypothesis,),
        "supersedes_set_id": current.hypothesis_set_id,
    })


def _successful_child(
    context: Any,
    *,
    status: str = "confirmed",
    next_request: NextSourceRequest | None = None,
    parent_updates: dict[str, Any] | None = None,
    conflict: bool = False,
) -> SessionTurnResult:
    from panoptes.agent.session.invocation import ExecutionOutcome

    request = context.source_request
    raw = _raw_outcome(request)
    graph = _child_graph(request, status, conflict=conflict)
    result = {
        "source_id": request.source_id,
        "local_status": "completed",
        "evidence_graph": graph.model_dump(mode="json"),
        "next_requests": [next_request.model_dump(mode="json")] if next_request else [],
        "parent_updates": parent_updates or {},
    }
    return SessionTurnResult(execution_outcome=ExecutionOutcome(
        observations=raw["observations"],
        coverage_delta=raw["coverage_delta"],
        cost_entries=raw["cost_entries"],
        result=result,
    ))


def _parent(
    tmp_path: Path,
    sources: list[SourceSpec],
    child,
    scenario,
    *,
    topology: CameraTopology | None = None,
):
    db = fixtures.Database(tmp_path / "multisource.db")
    parent_graph = stop_fixtures._evidence_graph()
    holder: dict[str, Any] = {"contexts": [], "steps": []}

    def runner(context: Any) -> SessionTurnResult:
        holder["contexts"].append(context)
        if context.source_request is None:
            coordinator = holder["service"].multisource(context, sources, topology=topology)
            holder["coordinator"] = coordinator
            scenario(coordinator)
            return SessionTurnResult(stop_kwargs={"iteration_limit_reached": True})
        return child(context)

    service = fixtures._service(
        db,
        runner,
        tools=(investigate_source_descriptor(),),
        graph=parent_graph,
    )
    holder["service"] = service
    contract = fixtures._contract().model_copy(update={
        "scope": fixtures.Scope(
            source_ids=tuple(source.source_id for source in sources),
            windows=tuple(_window(source.source_id) for source in sources),
            rois=(stop_fixtures._roi(),),
            included_modalities=("visual", "audio", "asr"),
            excluded_modalities=(),
            target_entity_ids=(),
            target_tracklet_ids=(),
        ),
    })
    created = service.create(**fixtures._create_kwargs(
        task_contract=contract,
        source_refs=[source.as_ref() for source in sources],
    ))
    next_contract = fixtures._contract(revision=2).model_copy(update={
        "scope": contract.scope,
    })
    result = service.turn(
        INV,
        task_contract=next_contract,
        expected_working_set_revision=created.working_set_revision,
        idempotency_key="turn-multisource-0001",
    )
    holder.update(service=service, result=result, parent_graph=parent_graph, db=db)
    return holder


def test_new_global_hypothesis_changes_next_source_window_and_modality(tmp_path: Path) -> None:
    a = _source("src_a", "a")
    b = _source("src_b", "b", time_semantics="shared")
    selected: list[NextSourceRequest] = []

    def child(context: Any) -> SessionTurnResult:
        request = context.source_request
        if request.source_id == "src_a":
            follow = _request(
                b,
                "source-b-after-a-0001",
                start=12.0,
                end=18.0,
                modality="audio",
                depends_on_evidence_ids=("obs_src_a",),
                depends_on_hypothesis_revision=2,
            )
            return _successful_child(
                context,
                status="confirmed",
                next_request=follow,
                parent_updates={"hypothesis_set": _hypothesis_revision(request).model_dump(mode="json")},
            )
        return _successful_child(context, status="suspected")

    def scenario(coordinator: Any) -> None:
        first = coordinator.investigate_source(_request(a, "source-a-initial-0001"))
        selected.append(first.request)
        second_request = coordinator.select_next()
        # The proposal is bound to the new global hypothesis and A's evidence, not a
        # preallocated for-each plan.  Replace only the parent invocation dependency.
        second_request = second_request.model_copy(update={
            "depends_on_invocation_id": first.invocation_id,
        })
        second = coordinator.investigate_source(second_request)
        selected.append(second.request)
        assert coordinator.investigate_source(first.request) == first
        assert first.execution_status == "succeeded"
        assert second.execution_status == "succeeded"
        assert second_request.window.t_start == 12.0
        assert second_request.window.t_end == 18.0
        assert second_request.modality == "audio"
        assert second_request.depends_on_evidence_ids == ("obs_src_a",)
        assert second_request.depends_on_hypothesis_revision == 2

    holder = _parent(tmp_path, [a, b], child, scenario)
    coordinator = holder["coordinator"]
    result = holder["result"]
    contexts = holder["contexts"]
    assert [context.source_request.source_id for context in contexts[1:]] == ["src_a", "src_b"]
    assert len({id(context.invocations) for context in contexts}) == 1
    assert len({context.invocations.trace_id for context in contexts}) == 1
    assert coordinator.question_graph.investigation_id == INV
    assert coordinator.hypothesis_set.revision == 2
    assert coordinator.working_set.hypothesis_set.revision == 2
    assert coordinator.budget_ledger["limits"]["model_calls"]["used"] == 2
    assert [claim.status for claim in coordinator.claims] == ["confirmed", "suspected"]
    assert result.multisource is not None
    assert result.multisource["selection_history"][1]["depends_on_evidence_ids"] == ["obs_src_a"]
    assert result.multisource["selection_history"][1]["depends_on_hypothesis_revision"] == 2
    assert result.multisource["sources"][1]["timezone"] == "UTC"

    events = run_events.read_trace(holder["db"], **OWNER, trace_id=result.trace_ref["trace_id"])
    capabilities = [
        event["payload"]["capability"]["capability_id"]
        for event in events
        if event["event_type"] == "planned" and event["payload"].get("capability")
    ]
    assert capabilities.count("investigate_source") == 2
    assert {event["trace_id"] for event in events} == {result.trace_ref["trace_id"]}
    assert len(coordinator.trace_refs) == 2
    assert coordinator.trace_refs[1].last_seq > coordinator.trace_refs[0].last_seq


def test_failed_source_and_duplicate_media_remain_visible_without_global_failure(tmp_path: Path) -> None:
    a = _source("src_a", "a")
    broken = _source("src_broken", "b")
    duplicate = _source(
        "src_copy",
        "a",
        duplicate_of="src_a",
        independence_group_id=a.independence_group_id,
    )
    # All three belong to one content/independence family except the failed source.
    a = a.model_copy(update={"independence_group_id": "ig_shared_media"})
    duplicate = duplicate.model_copy(update={"independence_group_id": "ig_shared_media"})

    def child(context: Any) -> SessionTurnResult:
        if context.source_request.source_id == "src_broken":
            raise TimeoutError("synthetic source timeout")
        return _successful_child(context, status="confirmed")

    def scenario(coordinator: Any) -> None:
        good = coordinator.investigate_source(_request(a, "source-a-success-0001"))
        failed = coordinator.investigate_source(_request(
            broken,
            "source-broken-timeout-0001",
            depends_on_evidence_ids=("obs_src_a",),
            depends_on_invocation_id=good.invocation_id,
        ))
        copy = coordinator.investigate_source(_request(
            duplicate,
            "source-duplicate-copy-0001",
            depends_on_evidence_ids=("obs_src_a",),
            depends_on_invocation_id=good.invocation_id,
        ))
        assert good.execution_status == "succeeded"
        assert failed.execution_status == "failed"
        assert failed.failure is not None
        assert failed.failure.code == "child_react_failed"
        assert failed.failure.local_only is True
        assert failed.failure.failed_ranges[0].t_end == 20.0
        assert copy.execution_status == "succeeded"

    holder = _parent(tmp_path, [a, broken, duplicate], child, scenario)
    coordinator = holder["coordinator"]
    assert coordinator.result.status == "partial"
    assert coordinator.result.global_failure is False
    assert [failure.source_id for failure in coordinator.state.failures] == ["src_broken"]
    assert coordinator.state.sources[1].status == "failed"
    assert coordinator.state.sources[2].status == "completed"
    assert coordinator.state.independent_evidence_count == 1
    assert coordinator.state.duplicate_evidence_ids == ("obs_src_copy",)
    assert coordinator.state.failures[0].impact.zh
    assert coordinator.state.failures[0].impact.en
    assert coordinator.result.status != "failed"
    failure_command = next(
        event
        for event in reversed(run_events.read_trace(
            holder["db"], **OWNER, trace_id=holder["result"].trace_ref["trace_id"],
        ))
        if event["event_type"] == "revised"
        and event["payload"]["changes"]["session_service"]["command"] == "multisource_update"
        and event["payload"]["changes"]["session_service"]["joint_state"]["failures"]
    )
    failure = failure_command["payload"]["changes"]["session_service"]["joint_state"]["failures"][0]
    assert failure["code"] == "child_react_failed"
    assert failure["reason"]["zh"] and failure["reason"]["en"]


def test_camera_relative_shared_time_timezone_topology_and_anonymous_candidates() -> None:
    a = _source("src_a", "a", clock_offset_s=5.0, clock_uncertainty_s=0.5, timezone="Asia/Shanghai")
    b = _source("src_b", "b", time_semantics="shared")
    unknown = _source("src_unknown", "c", clock_offset_s=None, clock_uncertainty_s=30.0)
    duplicate = _source("src_copy", "a", duplicate_of="src_a", independence_group_id="ig_src_a")
    a = a.model_copy(update={"independence_group_id": "ig_src_a"})

    mapped = a.to_shared_window(_window("src_a", 10.0, 12.0))
    assert mapped.t_start == 15.0
    assert mapped.t_end == 17.0
    assert mapped.alignment == "measured"
    assert mapped.uncertainty_s == 0.5
    assert mapped.wall_start is not None and mapped.wall_start.utcoffset() == UTC.utcoffset(None)
    shared = b.to_shared_window(_window("src_b", 10.0, 12.0))
    assert (shared.t_start, shared.t_end) == (10.0, 12.0)
    assert shared.timebase_id == "tb_src_b"
    missing = unknown.to_shared_window(_window("src_unknown", 10.0, 12.0))
    assert missing.t_start is None and missing.t_end is None
    assert missing.alignment == "unknown"
    assert missing.lower_t_start == -20.0
    assert missing.upper_t_end == 42.0

    topology = CameraTopology(
        cameras=["cam_src_a", "cam_src_b"],
        edges=[{
            "from_camera": "cam_src_a",
            "to_camera": "cam_src_b",
            "min_pass_s": 0.5,
            "max_pass_s": 3.0,
            "confidence": 0.9,
        }],
    )
    appearances = [
        {
            "source_id": "src_a",
            "track_id": "trk_a",
            "t_start": 9.5,
            "t_end": 10.0,
            "embedding": [1.0, 0.0],
            "evidence": ["obs_src_a"],
        },
        {
            "source_id": "src_b",
            "track_id": "trk_b",
            "t_start": 16.0,
            "t_end": 16.5,
            "embedding": [0.99, 0.01],
            "evidence": ["obs_src_b"],
        },
        {
            "source_id": "src_copy",
            "track_id": "trk_copy",
            "t_start": 9.5,
            "t_end": 10.0,
            "embedding": [1.0, 0.0],
            "evidence": ["obs_src_copy"],
        },
    ]
    result = anonymous_associations([a, b, duplicate], appearances, topology=topology)
    assert result["candidate_only"] is True
    assert result["identity_claim"] is False
    assert result["candidates"]
    assert all(item["identity_claim"] is False for item in result["candidates"])
    assert all(item["requires_human_review"] for item in result["candidates"])
    assert result["non_independent"][0]["source_id"] == "src_copy"
    assert result["independent_evidence_count"] == 2

    with pytest.raises(ValueError, match="timezone"):
        _source("src_bad_tz", "d", timezone="Mars/Olympus")


def test_late_child_is_audit_only_and_cannot_change_parent_evidence_or_hypothesis(tmp_path: Path) -> None:
    a = _source("src_a", "a")
    b = _source("src_b", "b")

    def child(context: Any) -> SessionTurnResult:
        if context.source_request.source_id == "src_a":
            current = context.working_set
            # Simulate another accepted parent revision while A's provider is running.
            context.working_set_writer(
                current,
                current.next_revision(as_of=current.as_of),
            )
            return _successful_child(
                context,
                status="confirmed",
                next_request=_request(b, "must-not-be-proposed-late-0001"),
                parent_updates={"hypothesis_set": _hypothesis_revision(context.source_request).model_dump(mode="json")},
            )
        return _successful_child(context, status="suspected")

    def scenario(coordinator: Any) -> None:
        late = coordinator.investigate_source(_request(a, "source-a-late-0001"))
        assert late.execution_status == "late_rejected"
        assert late.failure is not None and late.failure.code == "late_rejected"
        assert late.audit_only_cost_entry_ids == ("cost_src_a",)
        assert coordinator.hypothesis_set.revision == 1
        assert not coordinator.pending_selections
        good = coordinator.investigate_source(_request(b, "source-b-after-late-0001"))
        assert good.execution_status == "succeeded"

    holder = _parent(tmp_path, [a, b], child, scenario)
    coordinator = holder["coordinator"]
    assert coordinator.hypothesis_set.revision == 1
    assert [claim.claim_id for claim in coordinator.claims] == ["clm_src_b"]
    coverage_ids = coordinator.working_set.coverage_cube["observation_ids"]
    assert "cov_src_a" not in coverage_ids
    assert "cov_src_b" in coverage_ids
    entries = coordinator.working_set.budget_ledger["entries"]
    assert [entry["entry_id"] for entry in entries] == ["cost_src_b"]
    projection = run_events.trace_projection(
        holder["db"], **OWNER, trace_id=holder["result"].trace_ref["trace_id"],
    )
    assert [entry["entry_id"] for entry in projection["audit_only_cost_entries"]] == ["cost_src_a"]
    assert projection["quarantined_evidence_refs"]
    assert coordinator.state.failures[0].source_id == "src_a"
    assert coordinator.result.global_failure is False


def test_preterminal_source_rejection_is_local_and_has_no_fake_cost(tmp_path: Path) -> None:
    a = _source("src_a", "a")
    b = _source("src_b", "b")
    child_calls: list[str] = []

    def child(context: Any) -> SessionTurnResult:
        child_calls.append(context.source_request.source_id)
        return _successful_child(context, status="confirmed")

    def scenario(coordinator: Any) -> None:
        good = coordinator.investigate_source(_request(a, "source-a-before-lease-0001"))
        coordinator.context.invocations.leases.acquire = lambda **_kwargs: None
        failed = coordinator.investigate_source(_request(
            b,
            "source-b-lease-rejected-0001",
            depends_on_evidence_ids=("obs_src_a",),
            depends_on_invocation_id=good.invocation_id,
        ))
        assert failed.execution_status == "failed"
        assert failed.failure is not None
        assert failed.failure.code == "execution_lease_unavailable"
        assert failed.cost_entry_ids == ()
        assert failed.audit_only_cost_entry_ids == ()
        assert coordinator.budget_ledger["limits"]["model_calls"]["used"] == 1

    holder = _parent(tmp_path, [a, b], child, scenario)
    coordinator = holder["coordinator"]
    assert child_calls == ["src_a"]
    assert coordinator.state.sources[0].status == "completed"
    assert coordinator.state.sources[1].status == "failed"
    assert coordinator.result.global_failure is False
    assert coordinator.state.failures[0].reason.en
    assert coordinator.state.failures[0].impact.zh


def test_parent_preserves_conflict_and_never_confirms_cross_source_identity(tmp_path: Path) -> None:
    source = _source("src_a", "a")
    request = _request(source, "source-conflict-0001").model_copy(update={"source": source})
    child = _child_graph(request, "suspected", conflict=True)
    parent = stop_fixtures._evidence_graph()
    before = len(parent.claims)
    summary = parent.merge_source_graph(child)
    assert summary["claim_statuses"] == ["suspected"]
    merged = next(claim for claim in parent.claims if claim.claim_id == "clm_src_a")
    assert merged.conflicts[0].resolution_policy == "preserve_conflict"
    assert merged.body_eligible is False
    assert summary["conflict_ids"] == ["clm_src_a:source_conflict:0"]

    identity = _child_graph(request, "suspected", claim_type="cross_source_association")
    identity.claims[0] = identity.claims[0].model_copy(update={"status": "confirmed"})
    with pytest.raises(EvidenceError, match="identity_confirmation_prohibited"):
        parent.merge_source_graph(identity)
    assert len(parent.claims) == before + 1, "a rejected child merge must be atomic"
