"""043 T054: retire the legacy ReasoningController from production.

The old implementation remains available only through an explicit offline replay
opt-in.  Production calls must either delegate to the one InvestigationSession or
return a bilingual capability gap before touching ports, planners or writers.
"""
from __future__ import annotations

from types import SimpleNamespace

from panoptes.agent import plan_tools
from panoptes.agent.reasoning import controller as controller_mod
from panoptes.agent.reasoning import link
from panoptes.agent.reasoning.question import build_question_plan
from panoptes.evidence import memory as memory_mod


class ForbiddenPorts:
    """Any production port/database access is a test failure, not a fallback."""

    def __init__(self) -> None:
        self.calls: list[str] = []

    def __getattr__(self, name: str):
        def forbidden(**_kwargs):
            self.calls.append(name)
            raise AssertionError(f"retired production path touched {name}")

        return forbidden


def _controller(**kwargs) -> controller_mod.ReasoningController:
    plan = build_question_plan("What happened?", question_type="T8", deep=True)
    return controller_mod.ReasoningController(
        db=kwargs.pop("db", None),
        tenant_id="tenant_a",
        user_id="user_a",
        video={"id": "video_a", "duration_s": 30.0},
        question="What happened?",
        plan=plan,
        run_id="run_retirement",
        **kwargs,
    )


def _negative(record_id: str, start: float, end: float, **approval) -> dict:
    scope = {
        "time": {"start_s": start, "end_s": end},
        "tenant_id": "tenant_a", "user_id": "user_a", "video_id": "video_a",
    }
    record = {
        "record_id": record_id,
        "kind": "negative",
        "scope": scope,
        "index_generation": "index_v1",
        "coverage": {"index_version": "index_v1"},
        "evidence_ids": ["obs_1"],
        "provenance": {"evidence_ids": ["obs_1"], "version": "v1"},
    }
    if approval:
        record.update({
            "status": "active",
            "validity": "active",
            "approval_scope": scope,
            "reviewer": approval.get("approved_by") or "reviewer_a",
            "approved_at": approval.get("approved_at") or "2026-11-16T00:00:00Z",
            **approval,
        })
    else:
        record["status"] = "pending_review"
    return record


def test_production_entry_returns_gap_before_any_legacy_execution(monkeypatch) -> None:
    ports = ForbiddenPorts()
    db = ForbiddenPorts()
    calls: list[str] = []

    def forbidden_writer(*_args, **_kwargs):
        calls.append("writer")
        raise AssertionError("retired production path used a writer")

    monkeypatch.setattr(controller_mod.observe_mod, "observe_windows", forbidden_writer)
    monkeypatch.setattr(controller_mod.planner, "build_task_graph", forbidden_writer)
    monkeypatch.setattr(memory_mod, "write_summary", forbidden_writer)
    monkeypatch.setattr(memory_mod, "write_negative", forbidden_writer)

    outcome = _controller(
        db=db,
        index=ports,
        vision=ports,
        memory=ports,
        interpreter=ports,
    ).run()

    assert ports.calls == []
    assert db.calls == []
    assert calls == []
    assert outcome.observations == []
    assert outcome.state.rounds == []
    assert outcome.answer["status"] == "capability_gap"
    assert outcome.answer["capability_gap"]["code"] == \
        controller_mod.RETIREMENT_CODE
    assert outcome.answer["capability_gap"]["required_capability"] == \
        "investigation_session"
    assert outcome.answer["execution_status"] == "not_executed"
    assert outcome.answer["planned_actions"] == []
    assert outcome.answer["executed_actions"] == []
    assert outcome.answer["text"]["zh"] and outcome.answer["text"]["en"]
    assert outcome.trace_v2["execution"] == {"planned": 0, "executed": 0}


def test_public_run_reasoning_entry_is_also_fail_closed() -> None:
    ports = ForbiddenPorts()
    outcome = controller_mod.run_reasoning(
        db=ports,
        tenant_id="tenant_a",
        user_id="user_a",
        video={"id": "video_a", "duration_s": 30.0},
        question="What happened?",
        run_id="run_public_legacy",
        index=ports,
        vision=ports,
        memory=ports,
        interpreter=ports,
        question_type="T8",
    )
    assert ports.calls == []
    assert outcome.answer["status"] == "capability_gap"
    assert outcome.answer["execution_status"] == "not_executed"
    assert outcome.state.rounds == []


def test_legacy_replay_requires_explicit_opt_in(monkeypatch) -> None:
    sentinel = object()
    monkeypatch.setattr(
        controller_mod.ReasoningController,
        "_replay_legacy",
        lambda self: sentinel,
        raising=False,
    )
    assert _controller(offline_replay=True).run() is sentinel


def test_session_delegate_preserves_observations_and_evidence_ids(monkeypatch) -> None:
    ports = ForbiddenPorts()
    delegated: list[dict] = []
    observations = [SimpleNamespace(observation_id="obs_keep")]
    evidence_ids = ["obs_keep", "measurement_keep"]
    citations = [{"citation_id": "cit_keep", "observation_id": "obs_keep"}]

    def delegate(request: dict) -> dict:
        delegated.append(request)
        return {
            "answer": {
                "text": {"zh": "唯一 Session 的回答", "en": "Only Session answer"},
                "observations": [{"observation_id": "obs_keep"}],
                "evidence_ids": list(evidence_ids),
                "citations": citations,
            },
            "observations": observations,
            "claim_id": "claim_keep",
            "trace": {"executed_actions": [{"tool": "scan", "status": "succeeded"}]},
        }

    def forbidden_planner(*_args, **_kwargs):
        raise AssertionError("a second Planner ran")

    monkeypatch.setattr(plan_tools, "heuristic_plan", forbidden_planner)
    outcome = _controller(
        index=ports,
        vision=ports,
        memory=ports,
        interpreter=ports,
        session_delegate=delegate,
    ).run()

    assert len(delegated) == 1
    assert delegated[0]["run_id"] == "run_retirement"
    assert ports.calls == []
    assert outcome.observations is observations
    assert outcome.answer["observations"] == [{"observation_id": "obs_keep"}]
    assert outcome.answer["evidence_ids"] == evidence_ids
    assert outcome.answer["citations"] is citations
    assert outcome.claim_id == "claim_keep"
    assert outcome.trace_v2["executed_actions"][0]["status"] == "succeeded"
    assert not hasattr(controller_mod.ReasoningController, "_call_plan_tools")


def test_unapproved_negative_memory_cannot_skip_or_enter_planning_context() -> None:
    pending = _negative("neg_pending", 0, 5, status="pending_review")
    approved = _negative(
        "neg_approved",
        10,
        15,
        approval_status="approved",
        approved_by="reviewer_a",
        approved_at="2026-11-16T00:00:00Z",
    )
    semantic = {"record_id": "summary_keep", "kind": "semantic", "scope": {}}

    class Memory:
        def recall(self, **_kwargs) -> list[dict]:
            return [pending, approved, semantic]

        def negative_findings(self, **_kwargs) -> list[dict]:
            return [pending, approved]

    controller = _controller(memory=Memory(), offline_replay=True)
    controller._index_version = "index_v1"
    controller._load_memory()
    windows = [
        {"start_s": 0, "end_s": 5},
        {"start_s": 10, "end_s": 15},
        {"start_s": 20, "end_s": 25},
    ]
    kept = controller._drop_negative_windows(windows)

    assert kept == [windows[0], windows[2]]
    assert [item["record_id"] for item in controller._negative_skips] == ["neg_approved"]
    assert [item["record_id"] for item in controller._negatives] == ["neg_approved"]
    assert [item["record_id"] for item in controller._pending_negatives] == ["neg_pending"]
    assert pending not in controller.memory_records
    assert semantic in controller.memory_records


def test_legacy_memory_writer_is_retired_not_renamed() -> None:
    assert not hasattr(controller_mod.ReasoningController, "_write_memory")
    assert not hasattr(controller_mod, "memory_mod")


def test_historical_trace_projection_does_not_promote_plan_to_execution() -> None:
    historical = {
        "plan_history": [
            {"plan": {"steps": [{"tool": "zoom", "t0": 1, "t1": 2}]}, "executed": []},
        ],
        "observations": [{"observation_id": "obs_keep"}],
        "evidence_ids": ["obs_keep"],
        "rounds": [],
    }

    projected = controller_mod.project_historical_trace(historical)

    assert projected is not historical
    assert projected["replay"] == {
        "read_only": True,
        "planned_actions": 1,
        "executed_actions": 0,
        "execution_inferred_from_plan": False,
    }
    assert projected["observations"] == historical["observations"]
    assert projected["evidence_ids"] == ["obs_keep"]
    assert "replay" not in historical


def test_link_replay_keeps_time_order_without_measurement_trigger_backfill() -> None:
    nodes = [
        {"t_s": 2.0, "label_zh": "后", "label_en": "after", "kind": "observed"},
        {"t_s": 1.0, "label_zh": "先", "label_en": "before", "kind": "observed"},
    ]
    chain = link.build_chain(nodes, measurement_available=True)
    assert [node.t_s for node in chain.nodes] == [1.0, 2.0]
    assert [edge.relation for edge in chain.edges] == ["before"]
    assert chain.mechanism_observed is False
