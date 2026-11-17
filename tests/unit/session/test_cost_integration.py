"""043 T059 production-tool costs projected through the sole 041 ledger.

All model calls are faked at the provider boundary.  The invocation, late/failure
semantics, trace events and BudgetLedger aggregation are real; no second planner,
executor, trace table or local zero-cost summary is involved.
"""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from panoptes.agent import agent_runtime, eyes_tools, run_events, scene_guard
from panoptes.agent.loop import governor, platform_tools
from panoptes.agent.session.budget import DIMENSIONS, BudgetLedger
from panoptes.agent.session.compound import CompoundSkillExecutor
from panoptes.agent.session.invocation import (
    PlanRequest,
    ToolDescriptor,
    ToolInvocationWrapper,
)
from panoptes.catalog.stages import StageRecord, StageRun, StageStatus
from panoptes.platform.config import PlatformSettings
from panoptes.platform.db import Database


def _usage(**changes: float | None) -> dict[str, Any]:
    values: dict[str, float | None] = {dimension: 0 for dimension in DIMENSIONS}
    values.update(changes)
    unknown = [dimension for dimension in DIMENSIONS if values[dimension] is None]
    return {**values, "unknown_dimensions": unknown}


def _coverage_intent() -> dict[str, Any]:
    return {
        "question_id": "q_cost",
        "partition": "sampled",
        "window": {
            "t_start": 0.0,
            "t_end": 1.0,
            "timebase_id": "tb_cost",
            "timebase_version": "decoded-v1",
        },
        "roi": {
            "kind": "full_frame",
            "coordinate_space": "not_applicable",
            "bbox": None,
            "polygon": None,
            "frame_width": 1280,
            "frame_height": 720,
            "srid": None,
            "target_entity_ids": [],
            "target_tracklet_ids": [],
        },
        "modality": "visual",
        "max_gap_target_s": 1.0,
        "semantic_required": True,
        "measurement_required": False,
    }


def _request(
    capability_id: str,
    key: str,
    arguments: dict[str, Any] | None = None,
    *,
    parent_invocation_id: str | None = None,
) -> PlanRequest:
    return PlanRequest(
        working_set_revision=1,
        question_id="q_cost",
        capability_id=capability_id,
        arguments=dict(arguments or {}),
        why={"zh": f"需要执行 {capability_id}。", "en": f"Execute {capability_id}."},
        expected_evidence_gain={
            "zh": "取得当前子问题的实际结果与真实成本。",
            "en": "Obtain the current sub-question result and its actual cost.",
        },
        gap_kind="time",
        estimated_usage=_usage(),
        estimated_budget_left=_usage(model_calls=20, input_tokens=10_000),
        coverage_intent=_coverage_intent(),
        idempotency_key=key,
        parent_invocation_id=parent_invocation_id,
    )


def _runtime(
    tmp_path: Path,
    tools: list[ToolDescriptor],
    *,
    tag: str,
    revision_provider=None,
) -> tuple[ToolInvocationWrapper, Database, BudgetLedger]:
    db = Database(tmp_path / f"{tag}.db")
    ledger = BudgetLedger(
        "inv_cost",
        limits={dimension: 100_000 for dimension in DIMENSIONS},
        as_of="2026-11-16T03:00:00Z",
    )
    wrapper = ToolInvocationWrapper(
        db,
        tenant_id="tenant_cost",
        user_id="user_cost",
        trace_id=f"trc_{tag}",
        run_id=f"run_{tag}",
        turn_id=f"turn_{tag}",
        investigation_id="inv_cost",
        tools=tools,
        ledger=ledger,
        config_hash=f"cfg_{tag}",
        revision_provider=revision_provider,
    )
    return wrapper, db, ledger


def _events(db: Database, tag: str) -> list[dict[str, Any]]:
    return run_events.read_trace(db, "tenant_cost", "user_cost", f"trc_{tag}")


class _EvidenceBudget:
    evidence_budget = {"calls": 4}
    dims = {"calls": SimpleNamespace(total=4)}

    def can_afford(self, **_kwargs):
        return True, None

    def charge(self, **_kwargs):
        return None

    def used(self, _name):
        return 0

    def snapshot(self):
        return dict(self.evidence_budget)

    def hint(self, _lang):
        return "synthetic-budget"


def _resolved() -> SimpleNamespace:
    return SimpleNamespace(
        configured=True,
        vision=True,
        vision_ok=True,
        api_key="synthetic-not-a-secret",
        profile_id="visual-demo",
        fast_model="synthetic-vision",
        strong_model="synthetic-vision",
        base_url="https://example.invalid/v1",
        source="synthetic",
    )


def _direct_tool(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    result: Any,
) -> tuple[agent_runtime._Scope, list[ToolDescriptor]]:
    pytest.importorskip("openjiuwen.core.foundation.tool.tool")
    scope = agent_runtime._Scope(
        db=object(),
        settings=PlatformSettings(var_dir=tmp_path),
        tenant_id="tenant_cost",
        user_id="user_cost",
        lang="zh",
        context={"video_id": "v_cost", "video_ids": ["v_cost"]},
        conversation_id="conversation_cost",
    )
    scope.settings.agent_general_tools = False
    scope.settings.agent_web_search = False
    scope.settings.agent_web_fetch = False
    video = {"id": "v_cost", "rel_path": "synthetic.mp4", "duration_s": 2.0}
    (tmp_path / "synthetic.mp4").write_bytes(b"synthetic")
    monkeypatch.setattr(agent_runtime.repo, "get_video", lambda *args: dict(video))
    monkeypatch.setattr(scene_guard, "cached", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        governor.Governor,
        "for_evidence",
        lambda *args, **kwargs: _EvidenceBudget(),
    )
    evidence = SimpleNamespace(
        tool="scan",
        frames_b64=["ZmFrZQ=="],
        timestamps=[0.25],
        source_frames=None,
        meta={},
    )

    def fake_window(*_args, **_kwargs):
        return {
            "tool": "scan",
            "video_id": "v_cost",
            "scene": "unknown",
            "coverage": {"scope": "window_only"},
            "window": [0.0, 1.0],
        }, evidence

    monkeypatch.setattr(eyes_tools, "inspect_window", fake_window)
    # T065/T069 own the typed evidence construction; this test exercises only cost.
    monkeypatch.setattr(agent_runtime, "_frame_coverage", lambda *args, **kwargs: {})

    import panoptes.llm.client as llm_client

    class FakeClient:
        def __init__(self, *_args, **_kwargs):
            pass

        def call_vision(self, *_args, **_kwargs):
            if callable(result):
                return result()
            return result

    monkeypatch.setattr(llm_client, "LLMClient", FakeClient)
    descriptors = agent_runtime.session_tool_descriptors(
        scope,
        "run_cost",
        resolved=_resolved(),
        model="synthetic-vision",
        tool_names=("inspect_video_window",),
    )
    assert [item.capability_id for item in descriptors] == ["inspect_video_window"]
    return scope, descriptors


def _vision_result(
    *,
    ok: bool = True,
    input_tokens: int | None = 120,
    output_tokens: int | None = 30,
) -> SimpleNamespace:
    return SimpleNamespace(
        ok=ok,
        text="two objects visible" if ok else "",
        error="" if ok else "provider_failed",
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        attempts=1,
        truncated=False,
        latency_s=0.2,
    )


def _execute_direct(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    result: Any,
    *,
    tag: str,
    revision_provider=None,
) -> tuple[dict[str, Any], Database, BudgetLedger]:
    _scope, descriptors = _direct_tool(monkeypatch, tmp_path, result)
    wrapper, db, ledger = _runtime(
        tmp_path, descriptors, tag=tag, revision_provider=revision_provider,
    )
    planned = wrapper.plan(_request(
        "inspect_video_window",
        f"{tag}.direct",
        {"tool": "scan", "start_s": 0.0, "end_s": 1.0, "question": "what is visible"},
    ))
    terminal = wrapper.execute(planned["invocation_id"])
    return terminal, db, ledger


def test_tool_internal_vlm_and_decode_enter_same_041_budget_ledger(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    terminal, db, ledger = _execute_direct(
        monkeypatch, tmp_path, _vision_result(), tag="direct_success",
    )
    assert terminal["execution_status"] == "succeeded"
    ledger.consume_trace_events(_events(db, "direct_success"))
    snapshot = ledger.snapshot()
    kinds = {entry["kind"] for entry in snapshot["entries"]}
    assert kinds == {"direct_model", "media_decode"}
    model = next(entry for entry in snapshot["entries"] if entry["kind"] == "direct_model")
    decode = next(entry for entry in snapshot["entries"] if entry["kind"] == "media_decode")
    assert model["capability_id"] == "inspect_video_window"
    assert model["model_profile_id"] == "visual-demo"
    assert model["prompt_version"]
    assert model["usage"]["model_calls"] == 1
    assert model["usage"]["input_tokens"] == 120
    assert model["usage"]["output_tokens"] == 30
    assert model["usage"]["decoded_frames"] == 0  # decode is charged exactly once below
    assert decode["usage"]["model_calls"] == 0
    assert decode["usage"]["input_tokens"] == 0
    assert decode["usage"]["output_tokens"] == 0
    assert decode["usage"]["decoded_frames"] == 1
    assert snapshot["limits"]["model_calls"]["used"] == 1
    assert snapshot["limits"]["decoded_frames"]["used"] == 1


def test_failed_vlm_preserves_actual_call_and_unknown_usage_not_zero(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    terminal, db, ledger = _execute_direct(
        monkeypatch,
        tmp_path,
        _vision_result(ok=False, input_tokens=0, output_tokens=0),
        tag="direct_failed_unknown",
    )
    assert terminal["execution_status"] == "failed"
    ledger.consume_trace_events(_events(db, "direct_failed_unknown"))
    model = next(entry for entry in ledger.entries if entry["kind"] == "direct_model")
    assert model["usage"]["model_calls"] == 1
    assert model["usage"]["input_tokens"] is None
    assert model["usage"]["output_tokens"] is None
    assert {"input_tokens", "output_tokens"} <= set(model["unknown_dimensions"])
    assert ledger.snapshot()["limits"]["input_tokens"]["used"] is None
    assert ledger.snapshot()["balance_state"] == "unknown"


def test_late_vlm_result_keeps_audit_cost_without_accepting_result(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    revision = {"value": 1}

    def late_result():
        revision["value"] = 2
        return _vision_result(input_tokens=None, output_tokens=None)

    terminal, db, ledger = _execute_direct(
        monkeypatch,
        tmp_path,
        late_result,
        tag="direct_late",
        revision_provider=lambda: revision["value"],
    )
    assert terminal["execution_status"] == "late_rejected"
    events = _events(db, "direct_late")
    projection = run_events.project_trace(events)
    assert projection["cost_entries"] == []
    assert projection["audit_only_cost_entries"]
    ledger.consume_trace_events(events)
    model = next(entry for entry in ledger.entries if entry["kind"] == "direct_model")
    assert model["usage"]["model_calls"] == 1
    assert model["usage"]["input_tokens"] is None
    assert model["usage"]["output_tokens"] is None
    assert terminal["execution"]["error"]["code"] == "stale_working_set_revision"


def _compound_parent(
    child: ToolDescriptor,
    executor: CompoundSkillExecutor,
    holder: dict[str, Any],
    *,
    child_key: str,
    parent_capability_id: str = "compound.pipeline.p0_p6",
) -> ToolDescriptor:
    def parent_handler(_args):
        return executor.run(
            parent_invocation_id=holder["parent"]["invocation_id"],
            steps=[_request(child.capability_id, child_key, {"video_id": "v_cost"})],
        )

    return ToolDescriptor(
        capability_id=parent_capability_id,
        capability_version="1.0.0",
        provider_id="builtin.test",
        provider_version="1.0.0",
        input_schema={"type": "object", "additionalProperties": False},
        handler=parent_handler,
    )


@pytest.mark.parametrize(("parent_capability_id", "child_capability_id", "family"), [
    ("compound.pipeline.p0_p6", "pipeline.p2", "pipeline"),
    ("compound.statistics", "statistics.adjudication", "statistics"),
    ("compound.monitoring", "monitoring.train_verdict", "monitoring"),
    ("compound.superpod", "superpod.window", "superpod"),
    ("compound.film_index", "film.cards", "film"),
])
def test_compound_indirect_model_has_parent_invocation_and_unknown_is_retained(
    tmp_path: Path,
    parent_capability_id: str,
    child_capability_id: str,
    family: str,
) -> None:
    def provider(_args):
        return {
            "ok": True,
            "model_calls": 1,
            "input_tokens": None,
            "output_tokens": None,
            "model_profile_id": "visual-demo",
            "prompt_version": f"{child_capability_id}@1",
            "decoded_frames": 2,
            "storage_bytes": 64,
        }

    child = platform_tools.compound_step_descriptor(child_capability_id, provider)
    tag = f"compound_unknown_{family}"
    wrapper, db, ledger = _runtime(tmp_path, [], tag=tag)
    executor = CompoundSkillExecutor(wrapper)
    holder: dict[str, Any] = {}
    parent = _compound_parent(
        child,
        executor,
        holder,
        child_key=f"compound.unknown.{family}.child",
        parent_capability_id=parent_capability_id,
    )
    wrapper.tools[parent.capability_id] = parent
    wrapper.tools[child.capability_id] = child
    holder["parent"] = wrapper.plan(_request(
        parent.capability_id, f"compound.unknown.{family}.parent",
    ))
    terminal = wrapper.execute(holder["parent"]["invocation_id"])
    assert terminal["execution_status"] == "succeeded"

    events = _events(db, tag)
    child_finished = next(
        event for event in events
        if event["event_type"] == "finished"
        and event["invocation_id"] != holder["parent"]["invocation_id"]
        and event["payload"].get("scope") == "invocation"
    )
    assert child_finished["parent_invocation_id"] == holder["parent"]["invocation_id"]
    indirect = next(
        entry for entry in child_finished["payload"]["actual_cost"]["entries"]
        if entry["kind"] == "indirect_model"
    )
    assert indirect["usage"]["model_calls"] == 1
    assert indirect["usage"]["input_tokens"] is None
    assert indirect["usage"]["output_tokens"] is None
    assert indirect["usage"]["decoded_frames"] == 2
    assert indirect["usage"]["storage_bytes"] == 64

    ledger.consume_trace_events(events)
    snapshot = ledger.snapshot()
    assert snapshot["limits"]["model_calls"]["used"] == 1
    assert snapshot["limits"]["input_tokens"]["used"] is None
    assert snapshot["limits"]["decoded_frames"]["used"] == 2
    assert snapshot["limits"]["storage_bytes"]["used"] == 64


def test_compound_failure_and_late_child_keep_costs_and_parent_links(tmp_path: Path) -> None:
    for mode in ("failed", "late"):
        revision = {"value": 1}

        def provider(_args, *, _mode=mode, _revision=revision):
            if _mode == "late":
                _revision["value"] = 2
            return {
                "ok": _mode != "failed",
                "reason": "provider_failed" if _mode == "failed" else "",
                "model_calls": 1,
                "input_tokens": 0,
                "output_tokens": 0,
                "model_profile_id": "visual-demo",
                "prompt_version": "pipeline.p2@1",
            }

        child = platform_tools.compound_step_descriptor("pipeline.p2", provider)
        wrapper, db, ledger = _runtime(
            tmp_path,
            [],
            tag=f"compound_{mode}",
            revision_provider=lambda _revision=revision: _revision["value"],
        )
        executor = CompoundSkillExecutor(wrapper)
        holder: dict[str, Any] = {}
        parent = _compound_parent(child, executor, holder, child_key=f"compound.{mode}.child")
        wrapper.tools[parent.capability_id] = parent
        wrapper.tools[child.capability_id] = child
        holder["parent"] = wrapper.plan(_request(parent.capability_id, f"compound.{mode}.parent"))
        terminal = wrapper.execute(holder["parent"]["invocation_id"])
        assert terminal["execution_status"] == ("failed" if mode == "failed" else "late_rejected")

        events = _events(db, f"compound_{mode}")
        projection = run_events.project_trace(events)
        if mode == "late":
            assert projection["audit_only_cost_entries"]
        else:
            assert projection["cost_entries"]
        ledger.consume_trace_events(events)
        indirect = next(entry for entry in ledger.entries if entry["kind"] == "indirect_model")
        assert indirect["tool_invocation_id"] != holder["parent"]["invocation_id"]
        assert indirect["usage"]["model_calls"] == 1
        assert indirect["usage"]["input_tokens"] is None
        assert indirect["usage"]["output_tokens"] is None
        child_event = next(
            event for event in events
            if event.get("invocation_id") == indirect["tool_invocation_id"]
            and event["event_id"] == indirect["trace_event_id"]
        )
        assert child_event["parent_invocation_id"] == holder["parent"]["invocation_id"]


def test_real_zero_model_stage_records_measured_local_cost_only(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    settings = SimpleNamespace(var_dir=str(tmp_path))
    media = tmp_path / "video.mp4"
    media.write_bytes(b"synthetic")
    video = {"id": "v_cost", "rel_path": "video.mp4", "duration_s": 1.0, "sha256": "abc"}

    import panoptes.catalog.timebase_stage as timebase_stage

    def fake_timebase(store, artifacts, **_kwargs):
        payload = artifacts.write("timebase", {
            "n_frames": 3,
            "fps": 3.0,
            "duration_s": 1.0,
        })["payload"]
        record = StageRecord(
            stage="timebase",
            key="timebase-key",
            version="1",
            status=StageStatus.READY,
            attempts=1,
        )
        return StageRun(record=record, value=payload)

    monkeypatch.setattr(timebase_stage, "run_timebase", fake_timebase)

    def provider(_args):
        return platform_tools.run_stage(
            None,
            settings,
            tenant_id="tenant_cost",
            user_id="user_cost",
            video=video,
            stage="timebase",
        )

    descriptor = platform_tools.compound_step_descriptor("pipeline.p0", provider)
    wrapper, db, ledger = _runtime(tmp_path, [descriptor], tag="zero_stage")
    planned = wrapper.plan(_request("pipeline.p0", "zero.stage"))
    terminal = wrapper.execute(planned["invocation_id"])
    assert terminal["execution_status"] == "succeeded"
    # The actual tool result remains available in the invocation's finished payload.
    finished = next(
        event for event in _events(db, "zero_stage")
        if event["event_type"] == "finished"
    )
    assert finished["payload"]["result"]["ok"] is True
    ledger.consume_trace_events(_events(db, "zero_stage"))
    snapshot = ledger.snapshot()
    assert snapshot["limits"]["model_calls"]["used"] == 0
    assert snapshot["limits"]["input_tokens"]["used"] == 0
    assert snapshot["limits"]["output_tokens"]["used"] == 0
    assert snapshot["limits"]["cpu_s"]["used"] is not None
    assert snapshot["limits"]["wall_s"]["used"] is not None
    assert snapshot["limits"]["decoded_frames"]["used"] == 3
    assert snapshot["limits"]["storage_bytes"]["used"] > 0
    assert {entry["kind"] for entry in snapshot["entries"]} == {"local_compute"}
