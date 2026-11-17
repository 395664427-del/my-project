"""043 T051/T052: core turns share one Session and one observation-driven ReAct.

All model behavior is fake and offline.  The production objects under test are
``core.handle_turn``, ``InvestigationSession``, ``SessionRuntimeAdapter``, the 041
trace and the legacy response/run-record projections.  A fake ReAct may choose its
next tool only from the preceding real tool response; no request-family router or
second answer executor exists in these tests.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from panoptes.agent import core, run_events
from panoptes.agent.assistant import Reply
from panoptes.agent.harness import HarnessRequest, HarnessResult, HarnessRuntime
from panoptes.agent.session.budget import DIMENSIONS
from panoptes.agent.session.invocation import ExecutionOutcome, ToolDescriptor
from panoptes.agent.session.runtime import SessionRuntimeAdapter
from panoptes.agent.session.service import SessionTurnResult
from panoptes.platform import repo
from panoptes.platform.config import PlatformSettings
from panoptes.platform.db import Database

pytestmark = pytest.mark.integration

CONVERSATION = "conversation_single_facade"
TOOLS = (
    "inspect_video_window",
    "detect_window",
    "measure_gap_window",
    "get_task_events",
    "get_task_report",
    "list_my_videos",
)
REQUEST_ORDER = (
    "multi_source",
    "video_qa",
    "open_investigation",
    "follow_up",
    "delivery",
)
REQUEST_SEQUENCES = {
    "video_qa": ("inspect_video_window", "detect_window"),
    "open_investigation": ("detect_window", "measure_gap_window", "inspect_video_window"),
    "follow_up": ("get_task_events", "inspect_video_window"),
    "multi_source": ("inspect_video_window", "measure_gap_window", "detect_window"),
    "delivery": ("get_task_events", "get_task_report"),
    "metadata": ("list_my_videos",),
}
REQUEST_TEXT = {
    "multi_source": "联合检查两段视频的对象关系",
    "video_qa": "第一段视频里发生了什么？",
    "open_investigation": "继续开放调查，核对接触与测量",
    "follow_up": "接着刚才的证据追问，并读取已有事件",
    "delivery": "基于同一调查交付已有报告和证据",
    "metadata": "这段视频的时长和分辨率是多少？",
}


def _usage(**changes: float) -> dict[str, Any]:
    return {
        **{dimension: 0 for dimension in DIMENSIONS},
        **changes,
        "unknown_dimensions": [],
    }


def _coverage_intent(question_id: str) -> dict[str, Any]:
    return {
        "question_id": question_id,
        "partition": "sampled",
        "window": {
            "t_start": 0.0,
            "t_end": 4.0,
            "timebase_id": "tb_test",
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


def _arguments(tool_name: str, request_kind: str, index: int) -> dict[str, Any]:
    source = "src_b" if request_kind == "multi_source" and index else "src_a"
    if tool_name == "inspect_video_window":
        return {
            "tool": "zoom" if index else "scan",
            "start_s": float(index),
            "end_s": float(index + 2),
            "video_id": source,
            "question": f"observe:{request_kind}:{index}",
        }
    if tool_name == "detect_window":
        return {"start_s": 1.0, "end_s": 3.0, "video_id": source}
    if tool_name == "measure_gap_window":
        return {
            "start_s": 2.0,
            "end_s": 4.0,
            "video_id": source,
            "entity_pair": ["entity_left", "entity_right"],
        }
    if tool_name == "list_my_videos":
        return {"video_id": source}
    return {"task_id": f"task_{request_kind}"}


def _input_schema(tool_name: str) -> dict[str, Any]:
    if tool_name == "inspect_video_window":
        properties = {
            "tool": {"type": "string", "minLength": 1},
            "start_s": {"type": "number", "minimum": 0},
            "end_s": {"type": "number", "exclusiveMinimum": 0},
            "video_id": {"type": "string", "minLength": 1},
            "question": {"type": "string", "minLength": 1},
        }
    elif tool_name == "detect_window":
        properties = {
            "start_s": {"type": "number", "minimum": 0},
            "end_s": {"type": "number", "exclusiveMinimum": 0},
            "video_id": {"type": "string", "minLength": 1},
        }
    elif tool_name == "measure_gap_window":
        properties = {
            "start_s": {"type": "number", "minimum": 0},
            "end_s": {"type": "number", "exclusiveMinimum": 0},
            "video_id": {"type": "string", "minLength": 1},
            "entity_pair": {
                "type": "array",
                "minItems": 2,
                "maxItems": 2,
                "items": {"type": "string", "minLength": 1},
            },
        }
    elif tool_name == "list_my_videos":
        properties = {"video_id": {"type": "string", "minLength": 1}}
    else:
        properties = {"task_id": {"type": "string", "minLength": 1}}
    return {
        "type": "object",
        "required": list(properties),
        "properties": properties,
        "additionalProperties": False,
    }


def _envelope(tool_name: str, request_kind: str, index: int, question_id: str) -> dict[str, Any]:
    return {
        "arguments": _arguments(tool_name, request_kind, index),
        "question_id": question_id,
        "why": {
            "zh": f"{request_kind} 的第 {index + 1} 步需要 {tool_name}。",
            "en": f"Step {index + 1} of {request_kind} needs {tool_name}.",
        },
        "expected_evidence_gain": {
            "zh": f"取得 {request_kind} 在 {tool_name} 后的新证据。",
            "en": f"Gain new evidence for {request_kind} from {tool_name}.",
        },
        "gap_kind": "delivery" if request_kind == "delivery" else "time",
        "estimated_usage": _usage(
            model_calls=1 if tool_name == "inspect_video_window" else 0,
            input_tokens=100 if tool_name == "inspect_video_window" else 0,
            output_tokens=20 if tool_name == "inspect_video_window" else 0,
            cpu_s=0.1,
            wall_s=0.2,
            decoded_frames=2,
        ),
        "coverage_intent": _coverage_intent(question_id),
        "idempotency_key": f"{request_kind}.tool.{index + 1}.{tool_name}",
    }


def _outcome(
    descriptor: ToolDescriptor,
    *,
    request_kind: str,
    arguments: dict[str, Any],
    suggested_next_tool: str | None,
    question_id: str,
) -> ExecutionOutcome:
    """Build a real typed Observation + CoverageObservation (T172 contract).

    The fake must use the *production* builders: a delta that only the test can
    produce proves a contract that does not exist in production.
    """
    from datetime import UTC, datetime

    from panoptes.agent.session.invocation import observation_envelope
    from panoptes.evidence.graph import (
        Observation,
        ObservationPayload,
        ObservationValidity,
        ROI,
        Window,
    )

    name = descriptor.capability_id
    observation_id = f"obs_{request_kind}_{name}"
    evidence = {"kind": "observation", "id": observation_id}
    result = {
        "summary": f"observed:{request_kind}:{name}",
        "suggested_next_tool": suggested_next_tool,
        "arguments": arguments,
    }
    if name == "measure_gap_window":
        result["measurements"] = [{
            "measurement_id": f"msr_{request_kind}_{name}",
            "entity_pair": arguments["entity_pair"],
            "gap_px": 0.0,
            "validity": "valid",
        }]
    if name == "inspect_video_window":
        result["citations"] = [{
            "citation_id": f"cit_{request_kind}_{name}",
            "observation_id": observation_id,
            "accessible": True,
            "locator": {"time": 0.5, "ref": "frame-1"},
        }]
    intent = _coverage_intent(question_id)
    window = Window.model_validate(intent["window"])
    observation = Observation(
        observation_id=observation_id,
        investigation_id="inv_session_test",
        tenant_id="tenant_session_test",
        user_id="user_session_test",
        observation_type="visual" if name == "inspect_video_window" else "tool_output",
        tool_invocation_id=None,
        source_id=str(arguments.get("video_id") or arguments.get("task_id") or "src_test"),
        content_hash="sha256:" + "a" * 64,
        timebase_id=window.timebase_id,
        window=window,
        timestamps=[{"t": 0.5, "frame_no": 1, "observation_id": observation_id,
                     "source_frame": None}],
        roi=ROI.model_validate(intent["roi"]),
        modality="visual",
        method=descriptor.method_ref,
        payload=ObservationPayload(summary=None, quotes=[], fields=dict(result)),
        validity=ObservationValidity(state="valid"),
        semantic_status="succeeded",
        created_at=datetime.now(UTC),
    )
    # 041 的 coverage_delta 是封闭 schema：只带"覆盖了什么"，不带归属身份
    # 与源观测（归属由会话绑定，源观测走 observations 通道）。
    coverage = {
        "coverage_id": f"cov_{request_kind}_{name}",
        "question_id": question_id,
        "partition": "sampled",
        "window": intent["window"],
        "timestamps": [{"t": 0.5, "frame_no": 1, "observation_id": observation_id}],
        "max_gap_s": 3.5,
        "roi": observation.roi.model_dump(mode="json"),
        "modality": "visual",
        "method": (descriptor.method_ref.model_dump(mode="json")
                   if hasattr(descriptor.method_ref, "model_dump") else dict(descriptor.method_ref)),
        "semantic_status": "succeeded",
        "measurement_validity": "not_applicable",
        "evidence_refs": [{"kind": "observation", "id": observation_id}],
        "record_status": "committed",
        "supersedes": [],
        "derivation": "tool_result",
    }
    direct_model = name == "inspect_video_window"
    cost = {
        "entry_id": f"cost_{request_kind}_{name}",
        "kind": "direct_model" if direct_model else "local_compute",
        "capability_id": name,
        "model_profile_id": "fake-model" if direct_model else None,
        "prompt_version": "session-tool@1" if direct_model else None,
        "usage": _usage(
            model_calls=1 if direct_model else 0,
            input_tokens=100 if direct_model else 0,
            output_tokens=20 if direct_model else 0,
            cpu_s=0.1,
            wall_s=0.2,
            decoded_frames=2,
        ),
    }
    return ExecutionOutcome(
        observations=(observation_envelope(observation),),
        coverage_delta=(coverage,),
        cost_entries=(cost,),
        budget_left=_usage(),
        result=result,
    )


class FakeObservationDrivenReAct(HarnessRuntime):
    """The next action is illegal unless the previous observation suggested it."""

    def __init__(self):
        super().__init__(SimpleNamespace(
            agent_runtime="openjiuwen",
            agent_concurrency=1,
            agent_verify_ssl=False,
        ))
        self.active_request = ""
        self.question_id = "q_turn_1"
        self.run_calls: list[HarnessRequest] = []
        self.selected: dict[str, list[str]] = {}
        self.catalogues: list[set[str]] = []
        self.observation_driven: list[dict[str, str]] = []
        self.fail_answer = False

    def run(self, request: HarnessRequest) -> HarnessResult:
        self.run_calls.append(request)
        self.catalogues.append(set(request.tools))
        kind = request.query
        self.active_request = kind
        sequence = REQUEST_SEQUENCES[kind]
        self.selected[kind] = []
        previous: dict[str, Any] | None = None
        for index, expected_name in enumerate(sequence):
            if previous is not None:
                selected = previous["result"]["suggested_next_tool"]
                assert selected == expected_name
                assert previous["execution_status"] == "succeeded"
                self.observation_driven.append({
                    "request": kind,
                    "observed": previous["result"]["summary"],
                    "selected": selected,
                })
            envelope = _envelope(expected_name, kind, index, self.question_id)
            raw = request.tools[expected_name]._func(**envelope)
            previous = json.loads(raw)
            assert not previous.get("error"), previous
            self.selected[kind].append(expected_name)
        return HarnessResult(
            ok=not self.fail_answer,
            text="" if self.fail_answer else f"answered:{kind}:{previous['result']['summary']}",
            reason="timeout" if self.fail_answer else "",
            error="injected final-answer failure" if self.fail_answer else "",
            engine_path="openjiuwen.ReActAgent",
            tool_trace=[{
                "tool": name,
                "ok": True,
                "summary": f"{name} {index}.0-{index + 2}.0s 2 frames",
            } for index, name in enumerate(sequence)],
            run_id=request.run_id,
            usage={"input_tokens": 10, "output_tokens": 5},
        )


def _platform(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[PlatformSettings, Database, list[dict]]:
    settings = PlatformSettings(
        var_dir=tmp_path / "var",
        repo_root=tmp_path,
        embedded_worker=False,
        agent_runtime="off",
    )
    db = Database(settings.db_path)
    repo.bootstrap_admin(db, username="jamespang", password="Nimei1234", tenant_name="九问百目")
    user = repo.get_user_by_username(db, "jamespang")
    tenant = repo.get_tenant(db, user["tenant_id"])
    videos = []
    for name, digest in (("a.mp4", "a" * 64), ("b.mp4", "b" * 64)):
        videos.append(repo.create_video(
            db,
            tenant_id=tenant["id"],
            user_id=user["id"],
            name=name,
            rel_path=f"uploads/{name}",
            size_bytes=1024,
            sha256=digest,
            probe={"duration_s": 4.0, "fps": 24, "width": 1280, "height": 720, "n_frames": 96},
        ))
    resolved = SimpleNamespace(
        configured=True,
        vision=True,
        vision_ok=True,
        fast_model="fake-model",
        strong_model="fake-model",
        source="test",
        base_url="http://127.0.0.1:9/v1",
        api_key="test-key",
    )
    monkeypatch.setattr(core, "_resolve_model", lambda *args, **kwargs: (resolved, ""))
    return settings, db, videos


def _descriptors(fake: FakeObservationDrivenReAct) -> tuple[ToolDescriptor, ...]:
    descriptors = []
    for name in TOOLS:
        descriptor = ToolDescriptor(
            capability_id=name,
            capability_version="1.0.0",
            provider_id="builtin.test",
            provider_version="1.0.0",
            input_schema=_input_schema(name),
        )

        def handler(args, *, _descriptor=descriptor):
            sequence = REQUEST_SEQUENCES[fake.active_request]
            index = sequence.index(_descriptor.capability_id)
            suggested = sequence[index + 1] if index + 1 < len(sequence) else None
            return _outcome(
                _descriptor,
                request_kind=fake.active_request,
                arguments=args,
                suggested_next_tool=suggested,
                question_id=fake.question_id,
            )

        descriptors.append(ToolDescriptor(
            capability_id=name,
            capability_version="1.0.0",
            provider_id="builtin.test",
            provider_version="1.0.0",
            input_schema=_input_schema(name),
            handler=handler,
        ))
    return tuple(descriptors)


def _runner(fake: FakeObservationDrivenReAct, holder: dict[str, Any]):
    def run(context):
        fake.active_request = holder["kind"]
        fake.question_id = context.working_set.question_graph.questions[-1].question_id
        adapter = SessionRuntimeAdapter(
            fake,
            invocations=context.invocations,
            working_set=context.working_set,
            working_set_writer=context.working_set_writer,
        )
        result = adapter.run(
            query=holder["kind"],
            system_prompt="Read each observation; choose the next typed tool yourself.",
            model="fake-model",
            resolved=SimpleNamespace(api_key="test-key", base_url="http://fake.test/v1"),
        )
        if holder.get("crash_after_tools"):
            raise RuntimeError("injected crash after accepted tool facts")
        return result

    return run


def _turn(
    settings: PlatformSettings,
    db: Database,
    videos: list[dict],
    fake: FakeObservationDrivenReAct,
    holder: dict[str, Any],
    *,
    kind: str,
    run_id: str,
    video_count: int = 2,
) -> dict:
    holder["kind"] = kind
    return core.handle_turn(
        db,
        settings,
        None,
        tenant_id=videos[0]["tenant_id"],
        user_id=videos[0]["user_id"],
        conversation_id=CONVERSATION,
        text=REQUEST_TEXT[kind],
        lang="zh",
        video_ids=[video["id"] for video in videos[:video_count]],
        run_id=run_id,
        session_turn_runner=_runner(fake, holder),
        session_tools=_descriptors(fake),
    )


def test_core_five_families_follow_up_and_delivery_share_one_session(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pytest.importorskip("openjiuwen")
    settings, db, videos = _platform(tmp_path, monkeypatch)
    fake = FakeObservationDrivenReAct()
    holder: dict[str, Any] = {}
    results = {}
    try:
        for kind in REQUEST_ORDER:
            count = 2 if kind in {"multi_source", "follow_up", "delivery"} else 1
            results[kind] = _turn(
                settings,
                db,
                videos,
                fake,
                holder,
                kind=kind,
                run_id=f"run_{kind}",
                video_count=count,
            )
        session_ids = {result["investigation_id"] for result in results.values()}
        assert len(session_ids) == 1
        assert len({result["session_run_id"] for result in results.values()}) == len(REQUEST_ORDER)
        assert len({tuple(fake.selected[kind]) for kind in REQUEST_ORDER}) == len(REQUEST_ORDER)
        assert len(fake.observation_driven) == sum(
            len(sequence) - 1 for sequence in REQUEST_SEQUENCES.values()
        )
        expected_catalogue = set(TOOLS)
        assert all(catalogue == expected_catalogue for catalogue in fake.catalogues)
        assert dict(db.one("SELECT COUNT(*) AS n FROM investigations"))["n"] == 1

        multi = results["multi_source"]["session"]["session"]
        assert {item["source_id"] for item in multi["source_refs"]} == {
            videos[0]["id"], videos[1]["id"],
        }
        for result in results.values():
            working_set = result["session"]["session"]["working_set"]
            assert working_set["question_graph"]["status"] == "open"
            assert any(
                question["status"] == "investigating"
                for question in working_set["question_graph"]["questions"]
            ), "core must not pre-bind task completion"
            assert result["routing"]["executed"] == "investigation_session"
            assert result["routing"]["dispatch"]["tools"]
            assert result["plan"] is None and not result["requires_confirmation"]

        final = results["delivery"]
        trace_id = final["session"]["session"]["trace_ref"]["trace_id"]
        projection = run_events.trace_projection(
            db, videos[0]["tenant_id"], videos[0]["user_id"], trace_id,
        )
        event_types = [event["event_type"] for event in projection["events"]]
        actual_count = sum(len(REQUEST_SEQUENCES[kind]) for kind in REQUEST_ORDER)
        assert event_types.count("executed") == actual_count
        assert event_types.count("observed") == actual_count
        assert event_types.count("finished") >= actual_count
        assert event_types.count("planned") > actual_count  # bootstrap + turn/run projections
        assert final["observations"], "typed Observations must reach the core response"
        assert any(result["citations"] for result in results.values()), (
            "typed Citations must survive the shared Session turns"
        )
        evidence_ids = set().union(*(set(result["run"]["evidence_ids"]) for result in results.values()))
        assert any(value.startswith("obs_") for value in evidence_ids)
        assert any(value.startswith("msr_") for value in evidence_ids)
        assert final["session"]["session"]["working_set"]["budget_ledger"]["entries"]
    finally:
        fake.shutdown()


def test_success_and_degraded_writers_both_keep_actual_evidence(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pytest.importorskip("openjiuwen")
    settings, db, videos = _platform(tmp_path, monkeypatch)
    fake = FakeObservationDrivenReAct()
    holder: dict[str, Any] = {}
    try:
        success = _turn(
            settings, db, videos, fake, holder,
            kind="video_qa", run_id="run_writer_success", video_count=1,
        )
        success_ids = set(success["run"]["evidence_ids"])
        assert any(value.startswith("obs_") for value in success_ids)
        assert success["observations"]
        assert success["citations"]

        fake.fail_answer = True
        degraded = _turn(
            settings, db, videos, fake, holder,
            kind="open_investigation", run_id="run_writer_degraded", video_count=1,
        )
        assert degraded["status"] == "degraded"
        degraded_ids = set(degraded["run"]["evidence_ids"])
        assert any(value.startswith("obs_open_investigation") for value in degraded_ids)
        assert any(value.startswith("msr_open_investigation") for value in degraded_ids)
        assert degraded["observations"]
        assert degraded["measurements"]
        assert degraded["investigation_id"] == success["investigation_id"]
    finally:
        fake.shutdown()


def test_cross_turn_rebuild_replays_no_side_effect_and_keeps_session(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pytest.importorskip("openjiuwen")
    settings, db, videos = _platform(tmp_path, monkeypatch)
    first = FakeObservationDrivenReAct()
    holder: dict[str, Any] = {"crash_after_tools": True}
    with pytest.raises(RuntimeError, match="injected crash"):
        _turn(
            settings, db, videos, first, holder,
            kind="video_qa", run_id="run_recovery", video_count=1,
        )
    first_calls = len(first.run_calls)
    first.shutdown()

    # A new facade/runtime reads the same Session.  Rebuild is public T020 API and
    # replays only 041 projections; it never invokes the fake model or tool again.
    from panoptes.agent.session.service import InvestigationSession

    recovered = InvestigationSession(
        db,
        tenant_id=videos[0]["tenant_id"],
        user_id=videos[0]["user_id"],
    )
    investigation_id = core._session_id_for(
        videos[0]["tenant_id"], videos[0]["user_id"], CONVERSATION, "run_recovery",
    )
    rebuilt = recovered.rebuild(investigation_id)
    assert rebuilt.side_effect_replays == 0
    assert rebuilt.session["working_set"]["coverage_cube"]["observation_ids"]
    assert len(first.run_calls) == first_calls

    second = FakeObservationDrivenReAct()
    holder = {}
    try:
        resumed = _turn(
            settings, db, videos, second, holder,
            kind="follow_up", run_id="run_after_recovery", video_count=1,
        )
        assert resumed["investigation_id"] == investigation_id
        assert resumed["observations"]
        assert len(second.run_calls) == 1
        assert dict(db.one("SELECT COUNT(*) AS n FROM investigations"))["n"] == 1
    finally:
        second.shutdown()


def test_zero_legacy_router_calls_counterexample(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pytest.importorskip("openjiuwen")
    settings, db, videos = _platform(tmp_path, monkeypatch)

    def forbidden(*args, **kwargs):
        raise AssertionError("legacy static router/executor was called")

    monkeypatch.setattr(core.dispatch_mod, "dispatch", forbidden)
    monkeypatch.setattr(core.planning, "persist_plan", forbidden)
    monkeypatch.setattr(core.planning, "issue_confirmation", forbidden)
    monkeypatch.setattr(core, "_deep_reasoning", forbidden)
    monkeypatch.setattr(core, "_vision_observations", forbidden)
    monkeypatch.setattr(core, "_run_multi_video_loop", forbidden)
    fake = FakeObservationDrivenReAct()
    holder: dict[str, Any] = {}
    try:
        result = _turn(
            settings, db, videos, fake, holder,
            kind="video_qa", run_id="run_zero_static_calls", video_count=1,
        )
        assert result["observations"]
        assert len(fake.run_calls) == 1
    finally:
        fake.shutdown()


def test_metadata_and_report_labels_come_from_actual_tool_facts(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pytest.importorskip("openjiuwen")
    settings, db, videos = _platform(tmp_path, monkeypatch)
    fake = FakeObservationDrivenReAct()
    holder: dict[str, Any] = {}
    try:
        metadata = _turn(
            settings, db, videos, fake, holder,
            kind="metadata", run_id="run_metadata_projection", video_count=1,
        )
        delivery = _turn(
            settings, db, videos, fake, holder,
            kind="delivery", run_id="run_report_projection", video_count=1,
        )
        assert metadata["ladder"]["level"] == "A0"
        assert delivery["ladder"]["level"] == "A1"
        assert metadata["investigation_id"] == delivery["investigation_id"]
        assert metadata["routing"]["executed"] == "investigation_session"
        assert delivery["routing"]["executed"] == "investigation_session"
    finally:
        fake.shutdown()


def test_non_video_assistant_does_not_create_an_investigation_session(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings, db, _videos = _platform(tmp_path, monkeypatch)
    forbidden = MockSessionRunner()
    reply = Reply(ok=True, text="ordinary answer", engine="openjiuwen.ReActAgent")
    result = core.handle_turn(
        db,
        settings,
        None,
        tenant_id="tenant_test",
        user_id="user_test",
        conversation_id="ordinary_conversation",
        text="请解释这个平台怎么使用",
        observe_agent=lambda **kwargs: reply,
        session_turn_runner=forbidden,
    )
    assert result["answer"]["text"]["zh"].startswith("你好。我可以回答视频内容")
    assert result["ladder"]["level"] == "A0"
    assert "session" not in result
    assert forbidden.calls == 0
    assert dict(db.one("SELECT COUNT(*) AS n FROM investigations"))["n"] == 0


def _typed_observation_runner(observation: dict[str, Any]):
    """T170：一个只回写 typed observation 的 session runner。

    生产执行器是 SessionRuntimeAdapter；core 从 runner 返回值的 ``harness``
    投影用户可见答案，从 ``working_set`` 投影 typed 证据。
    """

    def run(context):
        working_set = context.working_set
        cube = dict(working_set.coverage_cube or {})
        previous_revision = int(cube.get("revision") or 0)
        cube.setdefault("source_observations", {})["cov_compat"] = observation
        cube["revision"] = previous_revision + 1
        working_set = working_set.next_revision(
            trace_cursor=working_set.trace_cursor,
            as_of=working_set.as_of,
            new_working_set_id=f"wrk_compat_r{working_set.revision + 1}",
            coverage_cube=cube,
        )
        harness = HarnessResult(
            ok=True,
            text="兼容 ReAct 回答",
            reason="",
            error="",
            engine_path="openjiuwen.ReActAgent",
            tool_trace=[{
                "tool": "inspect_video_window",
                "ok": True,
                "summary": "scan 0.0-2.0s 2 frames",
            }],
            run_id=context.run_id,
            usage={"input_tokens": 1, "output_tokens": 1},
        )
        return SessionTurnResult(working_set=working_set, harness=harness)

    return run


def test_observe_agent_compatibility_writer_preserves_typed_observation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings, db, videos = _platform(tmp_path, monkeypatch)
    descriptor = ToolDescriptor(
        capability_id="inspect_video_window",
        capability_version="1.0.0",
        provider_id="builtin.test",
        provider_version="1.0.0",
        input_schema=_input_schema("inspect_video_window"),
    )
    outcome = _outcome(
        descriptor,
        request_kind="video_qa",
        arguments=_arguments("inspect_video_window", "video_qa", 0),
        suggested_next_tool=None,
        question_id="q_turn_1",
    )
    observation = outcome.observations[0]
    result = core.handle_turn(
        db,
        settings,
        None,
        tenant_id=videos[0]["tenant_id"],
        user_id=videos[0]["user_id"],
        conversation_id="compat_observe_agent",
        text="观察视频",
        video_ids=[videos[0]["id"]],
        run_id="run_compat_observe_agent",
        # T170：生产执行器是 SessionRuntimeAdapter；这条断言保护的是"typed 证据
        # 不得被 writer 清空"，与用哪个执行器无关，因此按新的 runner 契约注入。
        session_turn_runner=_typed_observation_runner(observation),
        session_tools=(),
    )
    evidence_id = observation["evidence"]["id"]
    assert evidence_id in result["run"]["evidence_ids"]
    assert result["observations"][0]["evidence"]["id"] == evidence_id
    assert result["citations"]
    assert result["routing"]["dispatch"]["tools"] == ["inspect_video_window"]


class MockSessionRunner:
    def __init__(self):
        self.calls = 0

    def __call__(self, context):
        self.calls += 1
        raise AssertionError("a non-video assistant turn must not enter the video Session facade")
