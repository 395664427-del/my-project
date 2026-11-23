"""046 US2 (T011): Claim-type policy routing, non-destructive QuestionGraph updates, strict IDs & DossierView."""

from __future__ import annotations

import copy
import json
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import jsonschema
import pytest

from panoptes.agent import core
from panoptes.agent.harness.rails.planning_rail import TaskPlanningRail
from panoptes.agent.session.invocation import InvocationError
from panoptes.agent.session.runtime import SessionRuntimeAdapter, build_dossier_view
from panoptes.agent.session.state import (
    CountSemantics,
    Entity,
    EntityGraph,
    Fingerprint,
    Hypothesis,
    HypothesisSet,
    Tracklet,
    TrackletPoint,
    TraceRef,
    WorkingSet,
)

REPO = Path(__file__).resolve().parents[3]
DOSSIER_SCHEMA = json.loads(
    (REPO / "specs/046-dossier-reducer-closure/contracts/dossier-view.schema.json").read_text(encoding="utf-8"),
)


def _fake_current(contract, graph, *, delivery_state=None):
    return SimpleNamespace(
        session={
            "task_contract": contract.model_dump(mode="python"),
            "working_set": {
                "question_graph": graph.model_dump(mode="python"),
                "delivery_state": (
                    delivery_state
                    or {
                        "delivery_state_id": "ds_test",
                        "investigation_id": contract.investigation_id,
                        "revision": 1,
                        "as_of": datetime.now(UTC).isoformat(),
                        "contract_revision": contract.revision,
                        "items": [],
                        "status": "pending",
                    }
                ),
            },
        },
    )


def _video(vid: str, duration_s: float = 20.0) -> dict:
    return {
        "id": vid,
        "duration_s": duration_s,
        "width": 1280,
        "height": 720,
        "timebase_id": f"tb_{vid}",
        "timebase_version": "v1",
    }


def test_infer_session_claim_types_covers_canonical_policies() -> None:
    assert "temporal_localization" in core._infer_session_claim_types("那个人是第几秒出现的？")
    assert "temporal_localization" in core._infer_session_claim_types("When did the truck enter the intersection?")
    assert "unique_entity_count" in core._infer_session_claim_types("视频里一共有多少个人？")
    assert "unique_entity_count" in core._infer_session_claim_types("How many pedestrians are visible?")
    assert "action_count_attribution" in core._infer_session_claim_types("谁拿走了桌上的包，拿了几次？")
    assert "holding_handover" in core._infer_session_claim_types("What is she holding or handing over?")
    assert "negative" in core._infer_session_claim_types("Is there any red car in the garage?")
    assert "mechanism" in core._infer_session_claim_types("Why did the collision occur?")
    assert core._infer_session_claim_types("对比两个画面", video_count=2) == ("cross_source_association",)
    assert core._infer_session_claim_types("画面总体是什么场景？") == ("scene_attribute",)


def test_turn_preserves_prior_question_branches_followup_and_isolates_deliveries() -> None:
    v1 = _video("vid_1")
    v2 = _video("vid_2")
    # Turn 1 (create + immediate turn with same text & video): must reuse q_turn_1 cleanly.
    c1 = core._session_contract(
        investigation_id="inv_046_turn",
        tenant_id="t1",
        user_id="u1",
        text="截图并看看他什么时候进门的？",
        lang="zh",
        profile_id="prof_1",
        context={},
        videos=[v1],
    )
    g1 = core._session_graph(c1)
    assert len(g1.questions) == 1
    assert g1.questions[0].question_id == "q_turn_1"
    assert [r.kind for r in c1.delivery_requirements] == ["screenshot"]

    current1 = _fake_current(c1, g1)
    c1_turn = core._session_contract(
        investigation_id="inv_046_turn",
        tenant_id="t1",
        user_id="u1",
        text="截图并看看他什么时候进门的？",
        lang="zh",
        profile_id="prof_1",
        context={},
        videos=[v1],
        current=current1,
    )
    g1_turn = core._session_graph(c1_turn, current=current1)
    assert [q.question_id for q in g1_turn.questions] == ["q_turn_1"]
    assert g1_turn.questions[0].text.zh == "截图并看看他什么时候进门的？"

    # Turn 2: follow-up on same video (no screenshot requested -> delivery must NOT stick!)
    current2 = _fake_current(
        c1_turn,
        g1_turn,
        delivery_state=core._turn_deliveries(c1_turn, current=current1).model_dump(mode="python"),
    )
    c2 = core._session_contract(
        investigation_id="inv_046_turn",
        tenant_id="t1",
        user_id="u1",
        text="接着刚才的时间段，他手里拿着什么东西？",
        lang="zh",
        profile_id="prof_1",
        context={"prior_scanned": True},
        videos=[v1],
        current=current2,
    )
    assert c2.delivery_requirements == ()
    d2 = core._turn_deliveries(c2, current=current2)
    assert d2 is not None
    assert all(item.status != "pending" for item in d2.items if item.requirement == "required")
    g2 = core._session_graph(c2, current=current2)
    assert len(g2.questions) == 2
    assert g2.questions[0].question_id == "q_turn_1"
    assert g2.questions[0].text.zh == "截图并看看他什么时候进门的？"
    assert g2.questions[1].parent_id == "q_turn_1"
    assert g2.questions[1].text.zh == "接着刚才的时间段，他手里拿着什么东西？"

    # Turn 3: switch video + new independent question -> scope updates, policy updates, old open root archived cancelled!
    current3 = _fake_current(c2, g2, delivery_state=d2.model_dump(mode="python"))
    c3 = core._session_contract(
        investigation_id="inv_046_turn",
        tenant_id="t1",
        user_id="u1",
        text="第二段视频里一共有多少个人？",
        lang="zh",
        profile_id="prof_1",
        context={},
        videos=[v2],
        current=current3,
    )
    assert c3.scope.source_ids == ("vid_2",)
    assert any(p.claim_type == "unique_entity_count" for p in c3.evidence_policy.claim_policies)
    g3 = core._session_graph(c3, current=current3)
    by_id = {q.question_id: q for q in g3.questions}
    assert by_id["q_turn_1"].text.zh == "截图并看看他什么时候进门的？"
    assert by_id["q_turn_1"].status == "cancelled"
    assert by_id["q_turn_1"].status_reason is not None
    assert by_id["q_turn_1"].status_reason.code == "superseded_by_new_goal"
    newest = g3.questions[-1]
    assert newest.status == "investigating"
    assert newest.parent_id is None
    assert g3.required_open_question_ids == (newest.question_id,)


def test_explicit_unknown_question_and_hypothesis_id_raise_invocation_error() -> None:
    adapter = SessionRuntimeAdapter.__new__(SessionRuntimeAdapter)
    graph = SimpleNamespace(
        questions=[
            SimpleNamespace(
                question_id="q_turn_1",
                requirement="required",
                status="investigating",
                allowed_terminal_states=("satisfied", "falsified"),
            ),
        ],
    )
    hset = SimpleNamespace(
        hypotheses=[
            SimpleNamespace(hypothesis_id="hyp_1", question_id="q_turn_1", status="active"),
        ],
    )
    adapter.observations = SimpleNamespace(
        working_set=SimpleNamespace(
            revision=2,
            question_graph=graph,
            hypothesis_set=hset,
        ),
    )
    adapter.invocations = SimpleNamespace(turn_id="turn_1")
    adapter._tool_counter = 0

    # Omitted or empty question_id binds default active required question.
    assert adapter._question_id({}) == "q_turn_1"
    assert adapter._question_id({"question_id": ""}) == "q_turn_1"
    assert adapter._question_id({"question_id": "q_turn_1"}) == "q_turn_1"

    # Explicit unknown question_id raises InvocationError naming valid IDs.
    with pytest.raises(InvocationError, match="unknown_question_id"):
        adapter._question_id({"question_id": "q_made_up"})

    # Explicit unknown hypothesis_id raises InvocationError in _request.
    descriptor = SimpleNamespace(capability_id="inspect_video_window", status="active")
    bad_env = {
        "arguments": {"tool": "scan", "start_s": 0.0, "end_s": 2.0},
        "question_id": "q_turn_1",
        "hypothesis_id": "hyp_nonexistent",
        "why": {"zh": "原因", "en": "why"},
        "expected_evidence_gain": {"zh": "增益", "en": "gain"},
        "gap_kind": "unseen",
        "estimated_usage": {"calls": 1},
    }
    with pytest.raises(InvocationError, match="unknown_hypothesis_id"):
        adapter._request(descriptor, bad_env)


def test_bounded_dossier_view_tool_response_and_planning_rail_projection() -> None:
    now = datetime.now(UTC)
    contract = core._session_contract(
        investigation_id="inv_046_view",
        tenant_id="t1",
        user_id="u1",
        text="是谁拿了背包？",
        lang="zh",
        profile_id="prof_1",
        context={},
        videos=[_video("v1")],
    )
    graph = core._session_graph(contract)
    hyps = HypothesisSet(
        hypothesis_set_id="hs_046",
        investigation_id="inv_046_view",
        revision=1,
        as_of=now,
        status="open",
        hypotheses=(
            Hypothesis(
                hypothesis_id="hyp_a",
                question_id="q_turn_1",
                statement={"zh": "黑衣行人拿了背包", "en": "Person in black took the bag"},
                status="active",
                created_at=now,
                updated_at=now,
            ),
            Hypothesis(
                hypothesis_id="hyp_b",
                question_id="q_turn_1",
                statement={"zh": "车主自己放回后备箱", "en": "Owner returned bag to trunk"},
                status="falsified",
                counter_evidence_ids=("obs_counter_1",),
                created_at=now,
                updated_at=now,
            ),
        ),
    )
    trks = tuple(
        Tracklet(
            tracklet_id=f"trk_{i}",
            entity_id=f"ent_{i}" if i < 2 else None,
            video_id="v1",
            points=(
                TrackletPoint(
                    t=float(i + 1),
                    bbox=(10.0, 20.0, 60.0, 90.0),
                    coordinate_space="pixel_xyxy",
                ),
            ),
            observation_ids=("obs_det_1",),
            status="active",
        )
        for i in range(15)
    )
    ents = tuple(
        Entity(
            entity_id=f"ent_{i}",
            video_id="v1",
            cls="person",
            anonymous_label={"zh": f"对象 {i}", "en": f"Entity {i}"},
            first_t=float(i + 1),
            last_t=float(i + 1),
            tracklet_ids=(f"trk_{i}",),
            continuity="continuous",
            evidence_ids=("obs_det_1",),
        )
        for i in range(2)
    )
    eg = EntityGraph(
        entity_graph_id="eg_046",
        investigation_id="inv_046_view",
        revision=2,
        as_of=now,
        status="active",
        entities=ents,
        tracklets=trks,
        count_semantics=CountSemantics(
            detection_count=20,
            unique_tracklet_count=15,
            candidate_entity_count=15,
            dedupe_policy="tracklets_not_entities.v1",
            fragmentation_policy="breaks_not_merged.v1",
        ),
    )
    ws = WorkingSet(
        working_set_id="wrk_046_view",
        investigation_id="inv_046_view",
        tenant_id="t1",
        user_id="u1",
        revision=3,
        parent_revision=2,
        as_of=now,
        created_at=now,
        trace_cursor=TraceRef.after_planned(
            trace_id="trc_046",
            run_id="run_046",
            last_event_id="evt_046_3",
            last_seq=3,
        ),
        task_contract_ref={"task_contract_id": contract.task_contract_id, "revision": 1},
        question_graph=graph,
        entity_graph=eg,
        hypothesis_set=hyps,
        evidence_graph_ref={"graph_id": "eg_claims_1", "revision": 1, "head_claim_ids": ("clm_1",)},
        coverage_cube={
            "coverage_cube_id": "cc_046",
            "investigation_id": "inv_046_view",
            "revision": 2,
            "partitions": {
                "sampled": [{"source_id": "v1", "t_start": 0.0, "t_end": 8.0}],
                "inspected": [],
                "measured": [],
                "indexed": [],
                "failed": [],
                "unknown": [{"source_id": "v1", "t_start": 8.0, "t_end": 20.0}],
            },
        },
        budget_ledger={"revision": 2, "status": "active", "stopped_by_budget": False},
        delivery_state={
            "delivery_state_id": "ds_046",
            "investigation_id": "inv_046_view",
            "revision": 1,
            "as_of": now,
            "contract_revision": 1,
            "items": [],
            "status": "pending",
        },
        source_joint_state={},
        fingerprints=(
            Fingerprint(
                source_id="v1",
                content_hash="a" * 64,
                timebase_version="v1",
                index_version="idx1",
                criteria_version="crit1",
                model_profile_id="prof1",
                tool_versions={"scan": "1.0"},
                prompt_version="p1",
            ),
        ),
        status="current",
    )

    view = build_dossier_view(
        ws,
        reopen_feedback=[
            {
                "claim_id": "clm_rej_1",
                "question_ids": ["q_turn_1"],
                "reopen_code": "insufficient_coverage",
                "missing_evidence_ids": ["obs_m1"],
            },
        ],
    )
    jsonschema.validate(view, copy.deepcopy(DOSSIER_SCHEMA))
    assert view["working_set_revision"] == 3
    assert len(view["entity_summary"]["handles"]) <= 12
    assert view["entity_summary"]["unique_tracklet_count"] == 15
    assert view["entity_summary"]["unique_entity_count"] == 2
    assert view["falsified_hypothesis_ids"] == ["hyp_b"]

    adapter = SessionRuntimeAdapter.__new__(SessionRuntimeAdapter)
    adapter.observations = SimpleNamespace(
        working_set=ws,
        projection=lambda: {
            "invocations": {
                "inv_call_1": {
                    "plan_status": "committed",
                    "execution_status": "succeeded",
                    "planned": {"payload": {"confirmation": {"confirmed": True}}},
                    "finished": {"payload": {"actual_cost": {}, "result": {"ok": True}}},
                    "observations": [],
                    "coverage_delta": [],
                },
            },
        },
    )
    adapter._reopen_feedback = ()
    adapter._evidence_graph = None
    adapter._proposed_claims = ()
    tool_resp = adapter._tool_response("inv_call_1", merged=True)
    assert "dossier_view" not in tool_resp
    jsonschema.validate(build_dossier_view(ws), copy.deepcopy(DOSSIER_SCHEMA))

    rail = TaskPlanningRail(working_set_provider=lambda: ws, lang="zh")
    pkt = rail.build_hint_packet()
    rendered = rail.render_prompt_section(pkt)
    assert "q_turn_1" in rendered
    assert "hyp_a" in rendered
    assert "ent_0" in rendered or "15" in rendered
