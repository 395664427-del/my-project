"""043 T172：会话路径的类型化覆盖与四层内容复核集成测试。

验证：
1. 默认生产路径产出的 CoverageCube 带有真实类型化覆盖与源观测；
2. 生产 SessionRuntimeAdapter / build_turn_evidence_graph 真的运行四层复核裁决；
3. 经独立多模态裁判读取真实像素与 decoded 定位点后，Claim 晋升 body_eligible=True、
   四层均为 performed、citation.content_support="supported"，StopPolicy 才放行 answered；
4. 同模型同上下文或无像素读入时，裁决诚实降级并阻止 answered；
5. 真实 agent_runtime 工具（inspect_video_window）的像素字节与 Observation 顺着
   review_payloads 流到多模态 verifier_judge。
"""

from __future__ import annotations

import base64
from datetime import UTC, datetime
import hashlib
import json
import pathlib
from types import SimpleNamespace
from typing import Any

import pytest

from panoptes.agent import agent_runtime, core
from panoptes.agent.harness.runtime import HarnessRequest, HarnessResult, HarnessRuntime
from panoptes.agent.loop import runtime as loop_runtime
from panoptes.agent.session.invocation import ToolDescriptor, observation_envelope
from panoptes.agent.session.runtime import SessionRuntimeAdapter
from panoptes.agent.session.stop import StopPolicy
from panoptes.agent.session.store import InvestigationSessionStore
from panoptes.evidence.coverage import CoverageCube
from panoptes.evidence.graph import (
    ArtifactRef,
    CodecTimeBase,
    MethodRef,
    Observation,
    ObservationPayload,
    ObservationValidity,
    ROI,
    SourceFrameLocator,
    Window,
)

pytestmark = pytest.mark.integration

sys_path = str(pathlib.Path(__file__).resolve().parents[1])
import sys

if sys_path not in sys.path:
    sys.path.insert(0, sys_path)


def _session_and_cube(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch):
    import test_session_single_loop as fixtures

    settings, db, videos = fixtures._platform(tmp_path, monkeypatch)
    fake = fixtures.FakeObservationDrivenReAct()
    holder: dict[str, Any] = {"kind": "video_qa"}
    core.handle_turn(
        db, settings, None,
        tenant_id=videos[0]["tenant_id"], user_id=videos[0]["user_id"],
        conversation_id="probe_typed_coverage",
        text=fixtures.REQUEST_TEXT["video_qa"], lang="zh",
        video_ids=[videos[0]["id"]], run_id="run_probe_typed_coverage",
        session_turn_runner=fixtures._runner(fake, holder),
        session_tools=fixtures._descriptors(fake),
    )
    store = InvestigationSessionStore(
        db, tenant_id=videos[0]["tenant_id"], user_id=videos[0]["user_id"])
    sessions = store.list_sessions()
    working_set = store.current_working_set(sessions[0]["investigation_id"])
    return working_set


def test_live_session_cube_carries_typed_coverage_records(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """T172：会话路径必须产出类型化覆盖（工具 → 会话的覆盖契约）。

    这条断言原本是一条 strict xfail 的缺口钉子；接通后 XPASS 强制把它转成
    真断言——否则"缺口已修"这件事本身没有留下任何证据。
    """
    working_set = _session_and_cube(tmp_path, monkeypatch)
    cube = dict(working_set.coverage_cube or {})
    assert cube.get("records"), "会话路径的类型化覆盖记录为空"
    assert cube.get("source_observations"), "会话路径没有覆盖记录的源观测"
    restored = CoverageCube.from_snapshot(cube)
    assert restored.records, "还原后的权威立方体没有任何 CoverageObservation"


def test_production_path_actually_runs_the_content_review(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """T172：SessionRuntimeAdapter 必须在每轮产出真实 Claim 时调用四层复核裁决。"""
    from panoptes.agent.session import review_adjudication

    calls: list[str] = []
    original = review_adjudication.adjudicate_candidate

    def _tracked(*args: Any, **kwargs: Any):
        calls.append("adjudicate_candidate")
        return original(*args, **kwargs)

    monkeypatch.setattr(review_adjudication, "adjudicate_candidate", _tracked)
    working_set = _session_and_cube(tmp_path, monkeypatch)
    assert working_set is not None
    assert calls, "生产路径没有调用四层复核裁决"


def _sample_pixel_frame_b64() -> tuple[str, ArtifactRef]:
    raw = b"\x89PNG\r\n\x1a\n" + (b"panoptes_t172_pixel_" * 20)
    b64 = base64.b64encode(raw).decode("ascii")
    digest = hashlib.sha256(raw).hexdigest()
    art = ArtifactRef(artifact_id="art_t172_frame_1", kind="model_input_jpeg", sha256=digest)
    return b64, art


def _run_adapter_with_decoded_visual_evidence(
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    fast_model: str,
    strong_model: str,
    include_review_payloads: bool = True,
):
    import test_session_single_loop as fixtures

    settings, db, videos = fixtures._platform(tmp_path, monkeypatch)
    video = videos[0]
    frame_b64, frame_art = _sample_pixel_frame_b64()
    vision_calls: list[tuple[list[str], str, str]] = []

    class _VisionResp:
        ok = True
        text = json.dumps({
            "aspects": {
                "occurrence": {"content": "supported", "reasoning": "supported"},
            },
            "reason": {"zh": "原始解码帧直接支持该描述。", "en": "Decoded frames directly support the claim."},
        }, ensure_ascii=False)
        input_tokens = 12
        output_tokens = 9
        latency_s = 0.02

    def _fake_vision(self, frames, prompt, **kwargs):
        vision_calls.append((list(frames), prompt, str(kwargs.get("model") or "")))
        return _VisionResp()

    monkeypatch.setattr("panoptes.llm.client.LLMClient.call_vision", _fake_vision, raising=False)

    from panoptes.agent.session.invocation import ExecutionOutcome

    scope_holder: dict[str, Any] = {}
    turn_outcome: dict[str, Any] = {}
    method_ref = MethodRef(
        capability_id="inspect_video_window",
        capability_version="1.0.0",
        provider_id="builtin.test",
        provider_version="1.0.0",
        parameters_hash="sha256:" + "1" * 64,
    )
    cost_entry = {
        "entry_id": "cost_t172_inspect_1",
        "kind": "direct_model",
        "capability_id": "inspect_video_window",
        "model_profile_id": fast_model,
        "prompt_version": "session-tool@1",
        "usage": fixtures._usage(
            model_calls=1,
            input_tokens=20,
            output_tokens=10,
            cpu_s=0.01,
            wall_s=0.02,
            decoded_frames=1,
            storage_bytes=128,
        ),
    }
    descriptor = ToolDescriptor(
        capability_id="inspect_video_window",
        capability_version="1.0.0",
        provider_id="builtin.test",
        provider_version="1.0.0",
        input_schema=fixtures._input_schema("inspect_video_window"),
        handler=lambda _args: ExecutionOutcome(
            observations=(observation_envelope(turn_outcome["obs"]),),
            coverage_delta=(turn_outcome["delta"],),
            cost_entries=(cost_entry,),
            result={"observation": "画面 0.5s 可见蓝色背包。"},
        ),
    )

    resolved = SimpleNamespace(
        configured=True,
        vision=True,
        fast_model=fast_model,
        strong_model=strong_model,
        base_url="http://127.0.0.1:9/v1",
        api_key="test-key",
        source="test",
    )

    def runner(context):
        question_id = context.working_set.question_graph.questions[-1].question_id
        inv_id = context.working_set.investigation_id
        tenant_id = video["tenant_id"]
        user_id = video["user_id"]
        obs_id = "obs_t172_decoded_1"
        window = Window(
            t_start=0.0, t_end=2.0,
            timebase_id="tb_legacy_video", timebase_version="legacy",
        )
        source_frame = SourceFrameLocator(
            source_id=video["id"],
            stream_index=0,
            timebase_id="tb_legacy_video",
            timebase_version="legacy",
            presentation_index=1,
            decode_index=1,
            pts_ticks=500,
            codec_time_base=CodecTimeBase(numerator=1, denominator=1000),
            source_start_pts_ticks=0,
            pts_time_s=0.5,
            normalized_t_s=0.5,
            frame_artifact_ref=frame_art,
            decode_status="decoded",
            seek_measurement_id=None,
            clock_source="decoded_pts",
            calibration_ref=None,
            estimated=False,
            estimation_reason=None,
            boundary_eligible=True,
        )
        obs = loop_runtime.observation_from_frames(
            investigation_id=inv_id,
            tenant_id=tenant_id,
            user_id=user_id,
            observation_id=obs_id,
            tool_invocation_id="call_t172_1",
            source_id=video["id"],
            timebase_id="tb_legacy_video",
            timebase_version="legacy",
            window=window,
            roi=loop_runtime.full_frame_roi(),
            modality="visual",
            method=method_ref,
            timestamps=[0.5],
            decoded_frame_count=1,
            model_input_frame_count=1,
            semantic_success_frame_count=1,
            source_frames=[source_frame.model_copy(update={"presentation_index": 0, "decode_index": 0})],
            frame_artifact_refs=[frame_art],
            observation_type="visual",
            semantic_status="succeeded",
            validity="valid",
            question_text="画面里有什么背包？",
            payload_fields={"tool": "inspect_video_window", "observation": "画面 0.5s 可见蓝色背包。"},
            content_hash=str(video.get("content_hash") or ("sha256:" + "b" * 64)),
        )
        cube = CoverageCube(
            coverage_cube_id=f"cube_{inv_id.removeprefix('inv_')}",
            investigation_id=inv_id,
        )
        record = loop_runtime.commit_observation(
            cube, obs,
            coverage_id="cov_t172_decoded_1",
            question_id=question_id,
            question_text="画面里有什么背包？",
            partition="inspected",
        )
        delta = {
            "coverage_id": record.coverage_id,
            "question_id": question_id,
            "partition": record.partition,
            "window": record.window.model_dump(mode="json"),
            "timestamps": [
                {"t": pt.t, "frame_no": pt.frame_no, "observation_id": pt.observation_id}
                for pt in record.timestamps
            ],
            "max_gap_s": float(record.max_gap_s),
            "roi": record.roi.model_dump(mode="json"),
            "modality": record.modality,
            "method": record.method.model_dump(mode="json"),
            "semantic_status": record.semantic_status,
            "measurement_validity": record.measurement_validity,
            "evidence_refs": [{"kind": "observation", "id": obs_id}],
            "record_status": "committed",
            "supersedes": [],
            "derivation": record.derivation,
        }
        turn_outcome["obs"] = obs
        turn_outcome["delta"] = delta
        review_payloads = {obs_id: {"frames": [frame_b64]}} if include_review_payloads else {}

        class _FakeHarness(HarnessRuntime):
            def __init__(self) -> None:
                super().__init__(SimpleNamespace(
                    agent_runtime="openjiuwen",
                    agent_concurrency=1,
                    agent_verify_ssl=False,
                ))

            def run(self, request: HarnessRequest) -> HarnessResult:
                env = fixtures._envelope("inspect_video_window", "video_qa", 0, question_id)
                env["arguments"]["video_id"] = video["id"]
                env["coverage_intent"]["window"] = window.model_dump(mode="json")
                raw = request.tools["inspect_video_window"]._func(**env)
                parsed = json.loads(raw)
                assert not parsed.get("error"), parsed
                return HarnessResult(
                    ok=True,
                    text="在 0.5 秒处看到一只蓝色背包。",
                    engine_path="openjiuwen.ReActAgent",
                    usage={"input_tokens": 20, "output_tokens": 10},
                )

        prev_ws = context.working_set
        ws_graph = prev_ws.question_graph
        updated_questions = ws_graph.questions[:-1] + (
            ws_graph.questions[-1].model_copy(update={"status": "satisfied"}),
        )
        ws_graph = ws_graph.model_copy(update={"questions": updated_questions})
        base_id = prev_ws.working_set_id.rsplit("_r", 1)[0]
        next_rev = prev_ws.revision + 1
        candidate_ws = prev_ws.model_copy(update={
            "working_set_id": f"{base_id}_r{next_rev}",
            "revision": next_rev,
            "parent_revision": prev_ws.revision,
            "question_graph": ws_graph,
        })
        updated_ws = context.working_set_writer(prev_ws, candidate_ws)
        adapter = SessionRuntimeAdapter(
            _FakeHarness(),
            invocations=context.invocations,
            working_set=updated_ws,
            stop_policy=StopPolicy(),
            working_set_writer=context.working_set_writer,
            resolved=resolved,
            review_payloads=review_payloads,
        )
        session_result = adapter.run(
            query="画面里有什么背包？",
            system_prompt="Inspect video evidence.",
            model=fast_model,
            resolved=resolved,
        )
        # Run StopPolicy over the reviewed EvidenceGraph and updated working_set
        decision = adapter.propose_stop(
            evidence_graph=session_result.evidence_graph,
            coverage_cube=adapter.working_set.coverage_cube,
        )
        scope_holder["session_result"] = session_result
        scope_holder["stop_decision"] = decision
        return session_result

    core.handle_turn(
        db,
        settings,
        None,
        tenant_id=video["tenant_id"],
        user_id=video["user_id"],
        conversation_id=f"conv_t172_{fast_model}_{strong_model}_{include_review_payloads}",
        text="画面里有什么背包？",
        lang="zh",
        video_ids=[video["id"]],
        run_id=f"run_t172_{fast_model}_{strong_model}_{include_review_payloads}",
        session_turn_runner=runner,
        session_tools=(descriptor,),
    )
    return scope_holder["session_result"], scope_holder["stop_decision"], vision_calls, frame_b64


def test_independent_multimodal_review_unlocks_body_and_answered_stop(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """T172：独立多模态裁判读取原始像素并核验 decoded citation 后，才允许 answered。"""
    session_result, decision, vision_calls, frame_b64 = _run_adapter_with_decoded_visual_evidence(
        tmp_path, monkeypatch, fast_model="model-fast", strong_model="model-strong",
    )
    assert vision_calls, "内容复核未调用多模态模型看真实像素"
    assert vision_calls[0][0] == [frame_b64]
    assert vision_calls[0][2] == "model-strong"

    graph = session_result.evidence_graph
    assert graph is not None
    eligible_claims = [claim for claim in graph.claims if claim.body_eligible]
    assert eligible_claims, f"独立多模态复核通过后应晋升 body_eligible=True，当前 claims={graph.claims}"
    promoted = eligible_claims[-1]
    assert any(cit.citation_id in promoted.citation_ids and cit.content_support == "supported"
               for cit in graph.citations)

    ver_records = [v for v in graph.verifications if v.get("claim_id") == promoted.claim_id]
    assert ver_records, "修订后的正文 Claim 必须关联对应的四层核验记录"
    for layer_name in ("formal", "content", "reasoning", "independent"):
        layer = ver_records[0][layer_name]
        assert layer["execution_status"] == "performed", f"{layer_name} 未执行: {layer}"
        assert layer["verdict"] == "supported", f"{layer_name} 未支持: {layer}"

    assert decision is not None
    assert decision.status == "answered", f"期望 answered，实际为 {decision.status}: {decision.reasons}"
    assert any(
        entry.get("role") == "verifier" and entry.get("model") == "model-strong"
        for entry in session_result.audit_only_cost_entries
    )


def test_same_model_or_missing_pixels_keeps_claim_unpromoted_and_blocks_answered(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """T172 反例：同模型复核或缺失像素载荷时不得晋升正文、不得 answered。"""
    same_result, same_decision, _calls, _frame = _run_adapter_with_decoded_visual_evidence(
        tmp_path / "same", monkeypatch, fast_model="same-model", strong_model="same-model",
    )
    assert same_result.evidence_graph is not None
    assert not any(c.body_eligible for c in same_result.evidence_graph.claims), (
        "同模型复核不得满足独立性门并晋升正文 Claim"
    )
    assert same_decision is not None
    assert same_decision.status != "answered"

    no_px_result, no_px_decision, px_calls, _frame = _run_adapter_with_decoded_visual_evidence(
        tmp_path / "nopx", monkeypatch,
        fast_model="model-fast", strong_model="model-strong", include_review_payloads=False,
    )
    assert px_calls == [], "没有像素载荷时不得靠纯文本冒充视觉内容复核"
    assert no_px_result.evidence_graph is not None
    assert not any(c.body_eligible for c in no_px_result.evidence_graph.claims)
    assert no_px_decision is not None
    assert no_px_decision.status != "answered"


def test_agent_runtime_inspect_tool_pipes_pixels_through_scope_review_payloads(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """T172：agent_runtime.inspect_video_window 真实经 _Scope.review_payloads 把像素送到 verifier_judge。"""
    import test_session_single_loop as fixtures
    from panoptes.agent import eyes_tools
    from panoptes.agent.session import review_adjudication

    settings, db, videos = fixtures._platform(tmp_path, monkeypatch)
    video = videos[0]
    media_file = pathlib.Path(settings.var_dir) / str(video["rel_path"])
    media_file.parent.mkdir(parents=True, exist_ok=True)
    media_file.write_bytes(b"dummy_mp4_header")

    frame_b64, frame_art = _sample_pixel_frame_b64()
    vision_calls: list[tuple[list[str], str]] = []
    wire_source_frame = SourceFrameLocator(
        source_id=video["id"],
        stream_index=0,
        timebase_id="tb_legacy_video",
        timebase_version="legacy",
        presentation_index=0,
        decode_index=0,
        pts_ticks=500,
        codec_time_base=CodecTimeBase(numerator=1, denominator=1000),
        source_start_pts_ticks=0,
        pts_time_s=0.5,
        normalized_t_s=0.5,
        frame_artifact_ref=frame_art,
        decode_status="decoded",
        seek_measurement_id=None,
        clock_source="decoded_pts",
        calibration_ref=None,
        estimated=False,
        estimation_reason=None,
        boundary_eligible=True,
    )

    class _FakeResp:
        def __init__(self, text: str) -> None:
            self.ok = True
            self.text = text
            self.input_tokens = 10
            self.output_tokens = 5
            self.latency_s = 0.01

    def _fake_vision(self, frames, prompt, **kwargs):
        vision_calls.append((list(frames), str(kwargs.get("model") or "")))
        model_name = str(kwargs.get("model") or "")
        if model_name == "model-strong":
            return _FakeResp(json.dumps({
                "aspects": {
                    "occurrence": {"content": "supported", "reasoning": "supported"},
                },
                "reason": {"zh": "帧与描述一致。", "en": "Frames match the description."},
            }))
        return _FakeResp("看见路边有一只蓝色背包。")

    monkeypatch.setattr("panoptes.llm.client.LLMClient.call_vision", _fake_vision, raising=False)
    monkeypatch.setattr(
        eyes_tools,
        "inspect_window",
        lambda *args, tool="scan", **kwargs: (
            {"timestamps": [0.5]},
            SimpleNamespace(
                tool=str(tool),
                timestamps=[0.5],
                frames_b64=[frame_b64],
                source_frames=[wire_source_frame],
                meta={},
            ),
        ),
    )

    resolved = SimpleNamespace(
        configured=True,
        vision=True,
        fast_model="model-fast",
        strong_model="model-strong",
        base_url="http://127.0.0.1:9/v1",
        api_key="test-key",
        source="test",
    )
    scope = agent_runtime._Scope(  # noqa: SLF001
        db=db, settings=settings, tenant_id=video["tenant_id"], user_id=video["user_id"],
        lang="zh", context={"video_id": video["id"], "video_ids": [video["id"]]},
        conversation_id="conv_wire_t172", user_text="背包在哪里？",
    )
    descriptors = agent_runtime.session_tool_descriptors(
        scope, "run_wire_t172", resolved=resolved, model="model-fast",
        tool_names=("inspect_video_window",),
    )

    adjudications: list[Any] = []
    orig_adj = review_adjudication.adjudicate_candidate

    def _track_adj(*args: Any, **kwargs: Any):
        res = orig_adj(*args, **kwargs)
        adjudications.append(res)
        return res

    monkeypatch.setattr(review_adjudication, "adjudicate_candidate", _track_adj)

    def _run_wire(turn_context):
        scope.coverage_investigation_id = turn_context.working_set.investigation_id
        scope.coverage_question_id = turn_context.working_set.question_graph.questions[-1].question_id
        scope.session_context = turn_context

        class _FakeHarness(HarnessRuntime):
            def __init__(self) -> None:
                super().__init__(SimpleNamespace(
                    agent_runtime="openjiuwen",
                    agent_concurrency=1,
                    agent_verify_ssl=False,
                ))

            def run(self, request: HarnessRequest) -> HarnessResult:
                env = fixtures._envelope("inspect_video_window", "video_qa", 0, scope.coverage_question_id)
                env["arguments"] = {
                    "tool": "scan", "start_s": 0.0, "end_s": 2.0,
                    "question": "背包在哪里？",
                }
                raw = request.tools["inspect_video_window"]._func(**env)
                parsed = json.loads(raw)
                assert not parsed.get("error"), parsed
                return HarnessResult(
                    ok=True,
                    text="在 0.5 秒发现蓝色背包。",
                    engine_path="openjiuwen.ReActAgent",
                    usage={"input_tokens": 10, "output_tokens": 5},
                )

        adapter = SessionRuntimeAdapter(
            _FakeHarness(),
            invocations=turn_context.invocations,
            working_set=turn_context.working_set,
            working_set_writer=turn_context.working_set_writer,
            resolved=resolved,
            review_payloads=scope.review_payloads,
        )
        return adapter.run(
            query="背包在哪里？",
            system_prompt="Inspect window.",
            model="model-fast",
            resolved=resolved,
        )

    core.handle_turn(
        db, settings, None,
        tenant_id=video["tenant_id"], user_id=video["user_id"],
        conversation_id="conv_wire_t172",
        text="背包在哪里？", lang="zh",
        video_ids=[video["id"]],
        run_id="run_wire_t172",
        session_turn_runner=_run_wire,
        session_tools=descriptors,
    )

    assert scope.review_payloads, "_Scope.review_payloads 必须收到 inspect_video_window 的真实帧"
    stored_obs_payload = next(iter(scope.review_payloads.values()))
    assert stored_obs_payload.get("frames") == [frame_b64]
    assert adjudications, "inspect_video_window 的 Observation 必须进入 adjudicate_candidate"
    # First vision call is inspect_video_window (model-fast), second is verifier_judge (model-strong)
    assert ("model-fast" in [c[1] for c in vision_calls]) and ("model-strong" in [c[1] for c in vision_calls])
    reviewer_call = [c for c in vision_calls if c[1] == "model-strong"][-1]
    assert reviewer_call[0] == [frame_b64], "内容复核必须收到 inspect_video_window 解出的同一帧像素"


def test_multi_window_legacy_observations_do_not_collide_in_citation_review(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Multiple legacy_unverified windows must preserve unique presentation_index values so formal review succeeds."""
    import test_session_single_loop as fixtures
    from panoptes.agent import eyes_tools

    settings, db, videos = fixtures._platform(tmp_path, monkeypatch)
    video = videos[0]
    media_file = pathlib.Path(settings.var_dir) / str(video["rel_path"])
    media_file.parent.mkdir(parents=True, exist_ok=True)
    media_file.write_bytes(b"dummy_mp4_header")

    frame_w1, _ = _sample_pixel_frame_b64()
    frame_w2_bytes = base64.b64encode(b"\x89PNG\r\n\x1a\nwindow2_pixels").decode("ascii")
    vision_calls: list[tuple[list[str], str]] = []

    class _FakeResp:
        def __init__(self, text: str) -> None:
            self.ok = True
            self.text = text
            self.input_tokens = 12
            self.output_tokens = 8
            self.attempts = 1
            self.latency_s = 0.01

    def _fake_vision(self, frames, prompt, **kwargs):
        vision_calls.append((list(frames), str(kwargs.get("model") or "")))
        if str(kwargs.get("model") or "") == "model-strong":
            return _FakeResp('```json\n{"aspects":{"occurrence":{"content":"supported","reasoning":"supported"}},"reason":{"zh":"一致","en":"Aligned"}}\n```')
        return _FakeResp("observed vehicles")

    monkeypatch.setattr("panoptes.llm.client.LLMClient.call_vision", _fake_vision, raising=False)

    def _fake_inspect(*args, tool="scan", start_s=0.0, end_s=6.0, **kwargs):
        if float(start_s or 0.0) < 5.0:
            stamps = [0.0, 2.0]
            frames = [frame_w1, frame_w1]
        else:
            stamps = [6.0, 8.0]
            frames = [frame_w2_bytes, frame_w2_bytes]
        return (
            {"timestamps": stamps},
            SimpleNamespace(tool=str(tool), timestamps=stamps, frames_b64=frames, source_frames=None, meta={}),
        )

    monkeypatch.setattr(eyes_tools, "inspect_window", _fake_inspect)
    resolved = SimpleNamespace(
        configured=True, vision=True, fast_model="model-fast", strong_model="model-strong",
        base_url="http://127.0.0.1:9/v1", api_key="test-key", source="test",
    )
    scope = agent_runtime._Scope(  # noqa: SLF001
        db=db, settings=settings, tenant_id=video["tenant_id"], user_id=video["user_id"],
        lang="zh", context={"video_id": video["id"], "video_ids": [video["id"]]},
        conversation_id="conv_multi_legacy", user_text="前10秒有什么车辆？",
    )
    descriptors = agent_runtime.session_tool_descriptors(
        scope, "run_multi_legacy", resolved=resolved, model="model-fast",
        tool_names=("inspect_video_window", "update_question_graph"),
    )
    holder: dict[str, Any] = {}

    def _run_multi(turn_context):
        from panoptes.agent.session.stop import StopPolicy

        scope.coverage_investigation_id = turn_context.working_set.investigation_id
        scope.coverage_question_id = turn_context.working_set.question_graph.questions[-1].question_id
        scope.session_context = turn_context

        class _FakeHarness(HarnessRuntime):
            def __init__(self) -> None:
                super().__init__(SimpleNamespace(agent_runtime="openjiuwen", agent_concurrency=1, agent_verify_ssl=False))

            def run(self, request: HarnessRequest) -> HarnessResult:
                obs_ids: list[str] = []
                for idx, (t0, t1) in enumerate(((0.0, 6.0), (6.0, 10.0))):
                    env = fixtures._envelope("inspect_video_window", "video_qa", idx, scope.coverage_question_id)
                    env["arguments"] = {"tool": "dense_frames", "start_s": t0, "end_s": t1, "question": "有什么车辆？"}
                    parsed = json.loads(request.tools["inspect_video_window"]._func(**env))
                    assert not parsed.get("error"), parsed
                    for ob in parsed.get("session_observations") or []:
                        oid = (ob.get("evidence") or {}).get("id")
                        if oid:
                            obs_ids.append(oid)
                close_env = fixtures._envelope("update_question_graph", "video_qa", 2, scope.coverage_question_id)
                close_env["arguments"] = {
                    "action": "transition",
                    "question_id": scope.coverage_question_id,
                    "status": "satisfied",
                    "reason_zh": "已查看 0-10 秒多窗口画面。",
                    "reason_en": "Inspected 0-10s multi-window frames.",
                    "evidence_ids": obs_ids,
                }
                closed = json.loads(request.tools["update_question_graph"]._func(**close_env))
                assert not closed.get("error"), closed
                return HarnessResult(
                    ok=True, text="0到10秒画面均可见车辆。", engine_path="openjiuwen.ReActAgent",
                    usage={"input_tokens": 20, "output_tokens": 10},
                )

        adapter = SessionRuntimeAdapter(
            _FakeHarness(),
            invocations=turn_context.invocations,
            working_set=turn_context.working_set,
            stop_policy=StopPolicy(),
            working_set_writer=turn_context.working_set_writer,
            resolved=resolved,
            review_payloads=scope.review_payloads,
        )
        scope.session_context = adapter.session_context
        res = adapter.run(query="前10秒有什么车辆？", system_prompt="Inspect.", model="model-fast", resolved=resolved)
        holder["res"] = res
        return res

    out = core.handle_turn(
        db, settings, None,
        tenant_id=video["tenant_id"], user_id=video["user_id"],
        conversation_id="conv_multi_legacy", text="前10秒有什么车辆？", lang="zh",
        video_ids=[video["id"]], run_id="run_multi_legacy",
        session_turn_runner=_run_multi, session_tools=descriptors,
    )
    reviewer_calls = [c for c in vision_calls if c[1] == "model-strong"]
    assert reviewer_calls, "多窗口 legacy 观察不得因 presentation_index 碰撞而阻断多模态内容复核"
    assert len(reviewer_calls[0][0]) == 4
    ver = holder["res"].evidence_graph.verifications[-1]
    assert ver["formal"]["verdict"] == "supported"
    assert ver["content"]["verdict"] == "supported"
    assert ver["independent"]["verdict"] == "supported"
    session_out = out.get("session") or {}
    assert out.get("status") == "answered", (
        f"degradations={out.get('degradations')} session_stop={session_out.get('stop_decision')}"
    )
    assert session_out.get("stop_status") == "answered"


def test_failed_intermediate_observation_does_not_poison_valid_claim_citations() -> None:
    """Failed observations remain in EvidenceGraph.observations without blocking valid citations."""
    from datetime import UTC, datetime
    from panoptes.agent.loop import runtime as loop_runtime
    from panoptes.agent.session.contracts import QuestionGraph
    from panoptes.agent.session.graph_builder import build_turn_evidence_graph, review_turn_evidence_graph
    from panoptes.agent.session.invocation import observation_envelope
    from panoptes.agent.session.verify import ProducerIdentity, ReviewerIdentity

    now = datetime.now(UTC)
    frame_b64, frame_art = _sample_pixel_frame_b64()
    valid_obs = loop_runtime.observation_from_frames(
        investigation_id="inv_mix", tenant_id="t1", user_id="u1",
        observation_id="obs_valid_1", tool_invocation_id="call_valid_1",
        source_id="v_demo", timebase_id="tb_legacy_video", timebase_version="legacy",
        window=Window(t_start=0.0, t_end=2.0, timebase_id="tb_legacy_video", timebase_version="legacy"),
        roi=loop_runtime.full_frame_roi(), modality="visual",
        method=loop_runtime.method_for_tool("scan", {"start_s": 0.0, "end_s": 2.0}),
        timestamps=[0.5], decoded_frame_count=1, model_input_frame_count=1, semantic_success_frame_count=1,
        frame_artifact_refs=[frame_art], observation_type="visual",
        semantic_status="succeeded", validity="valid",
        payload_fields={"tool": "scan", "observation": "vehicle present"},
        content_hash="sha256:" + "b" * 64,
    )
    failed_obs = loop_runtime.observation_from_frames(
        investigation_id="inv_mix", tenant_id="t1", user_id="u1",
        observation_id="obs_failed_1", tool_invocation_id="call_failed_1",
        source_id="v_demo", timebase_id="tb_legacy_video", timebase_version="legacy",
        window=Window(t_start=2.0, t_end=4.0, timebase_id="tb_legacy_video", timebase_version="legacy"),
        roi=loop_runtime.full_frame_roi(), modality="visual",
        method=loop_runtime.method_for_tool("dense_frames", {"start_s": 2.0, "end_s": 4.0}),
        timestamps=[2.5], decoded_frame_count=1, model_input_frame_count=1, semantic_success_frame_count=0,
        frame_artifact_refs=[frame_art], observation_type="visual",
        semantic_status="failed", validity="unknown", validity_reason_code="vision_failed",
        payload_fields={"tool": "dense_frames", "error": "vision_failed"},
        content_hash="sha256:" + "b" * 64,
    )
    qg = QuestionGraph.model_validate({
        "question_graph_id": "qg_mix", "investigation_id": "inv_mix", "revision": 1, "as_of": now,
        "root_question_ids": ["q_1"], "status": "open",
        "questions": [{
            "question_id": "q_1", "parent_id": None, "requirement": "required", "status": "satisfied",
            "text": {"zh": "画面里有什么", "en": "What is in the video"},
            "acceptance_criteria": [{
                "criterion_id": "crit_1", "kind": "evidence",
                "description": {"zh": "需证据", "en": "Need evidence"},
                "evidence_policy_ref": "policy/session-core@1",
            }],
            "required_evidence": {
                "claim_types": ["scene_attribute"],
                "observation_kinds": ["visual"],
                "measurement_requirement": "not_applicable",
                "measurement_not_applicable_reason": {
                    "code": "measurement_not_needed",
                    "text": {"zh": "无需测量", "en": "No measurement required"},
                    "evidence_ids": [],
                },
                "min_independent_sources": 1,
            },
        }],
    })
    cube = CoverageCube(coverage_cube_id="cc_mix", investigation_id="inv_mix")
    cube.commit(valid_obs, coverage_id="cov_mix_ok", question_id="q_1", partition="sampled")
    cube.commit(failed_obs, coverage_id="cov_mix_fail", question_id="q_1", partition="failed", semantic_failure_code="vision_failed")
    graph = build_turn_evidence_graph(
        investigation_id="inv_mix", tenant_id="t1", user_id="u1", policy_version="1",
        question_graph=qg,
        envelopes=[observation_envelope(valid_obs), observation_envelope(failed_obs)],
        answer_text="Visible car.", model="model-fast",
    )
    assert len(graph.observations) == 2
    assert graph.claims[0].evidence_ids == ["obs_valid_1"]
    judge_calls: list[Any] = []
    reviewed, _ = review_turn_evidence_graph(
        graph, tenant_id="t1", user_id="u1",
        producer=ProducerIdentity(provider_id="p", model_id="model-fast", prompt_id="a@1", context_hash="sha256:" + "a" * 64, method_id="react"),
        reviewer=ReviewerIdentity(kind="model", reviewer_id="verifier:model-strong", provider_id="p", model_id="model-strong", prompt_id="v@1", context_hash="sha256:" + "c" * 64, method_id="mm", basis="different_model"),
        judge=lambda req: (judge_calls.append(req), {"aspects": {"occurrence": {"content": "supported", "reasoning": "supported"}}, "reason": {"zh": "ok", "en": "ok"}})[1],
        coverage_cube=cube,
        raw_payloads={"obs_valid_1": {"frames": [frame_b64], "observation": "vehicle present"}},
    )
    assert len(judge_calls) == 1
    assert reviewed.verifications[-1]["formal"]["verdict"] == "supported"
    assert reviewed.verifications[-1]["content"]["verdict"] == "supported"
    assert reviewed.claims[-1].body_eligible is True
