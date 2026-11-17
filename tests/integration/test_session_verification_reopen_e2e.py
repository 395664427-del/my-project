"""Phase C E2E closed-loop tests: proposition reopen back to the SAME ReActAgent + body reconciliation."""
from __future__ import annotations

import base64
from datetime import UTC, datetime
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sys
import threading
from types import SimpleNamespace
from typing import Any

import cv2
import numpy as np
import pytest

from panoptes.agent import agent_runtime, core
from panoptes.agent.harness import HarnessBudget, HarnessRuntime
from panoptes.agent.loop import runtime as loop_runtime
from panoptes.agent.session.invocation import ExecutionOutcome, ToolDescriptor, observation_envelope
from panoptes.agent.session.runtime import SessionRuntimeAdapter
from panoptes.agent.session.stop import StopPolicy
from panoptes.evidence.graph import ArtifactRef, CodecTimeBase, MethodRef, SourceFrameLocator, Window
from panoptes.platform.modelconfig import Resolved

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests" / "integration"))
import test_session_single_loop as fixtures  # noqa: E402

pytestmark = pytest.mark.integration


def _make_frame_b64(bgr: tuple[int, int, int], *, aid: str) -> tuple[str, ArtifactRef]:
    img = np.zeros((32, 32, 3), dtype=np.uint8)
    img[:, :] = bgr
    ok, buf = cv2.imencode(".png", img)
    assert ok
    raw = buf.tobytes()
    digest = hashlib.sha256(raw).hexdigest()
    return base64.b64encode(raw).decode("ascii"), ArtifactRef(
        artifact_id=aid,
        kind="model_input_jpeg",
        sha256=digest,
    )


class _ReopenFlowHttpServer:
    """OpenAI-compatible server hosting both model-fast (ReAct) and model-strong (verifier)."""

    def __init__(self, *, fix_on_reentry: bool = True) -> None:
        self.fix_on_reentry = fix_on_reentry
        self.lock = threading.Lock()
        self.producer_requests: list[dict[str, Any]] = []
        self.verifier_requests: list[dict[str, Any]] = []
        self.reentry_prompts: list[str] = []
        self.reentry_steering_seen: list[bool] = []
        self.tool_seq = 0

        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                return

            def do_POST(self) -> None:  # noqa: N802
                length = int(self.headers.get("content-length") or 0)
                body = json.loads(self.rfile.read(length) or b"{}")
                model = str(body.get("model") or "")
                msgs = list(body.get("messages") or [])

                if model == "model-strong":
                    with outer.lock:
                        outer.verifier_requests.append(body)
                    prompt_blob = json.dumps(msgs, ensure_ascii=False)
                    if "白色救护车" in prompt_blob:
                        verdict = {
                            "aspects": {
                                "occurrence": {"content": "unsupported", "reasoning": "unsupported"},
                            },
                            "reason": {
                                "zh": "现有观察窗口未证实白色救护车，请补充 5.0-10.0s 窗口的直接视觉观察。",
                                "en": "White ambulance is unsupported by current frames; inspect 5.0-10.0s directly.",
                            },
                        }
                    else:
                        verdict = {
                            "aspects": {
                                "occurrence": {"content": "supported", "reasoning": "supported"},
                            },
                            "reason": {
                                "zh": "已核对原始解码帧，画面内容支持该命题。",
                                "en": "Checked decoded pixel frames; visual evidence supports the claim.",
                            },
                        }
                    resp = {
                        "id": f"chatcmpl-ver-{len(outer.verifier_requests)}",
                        "object": "chat.completion",
                        "created": 0,
                        "model": "model-strong",
                        "choices": [{
                            "index": 0,
                            "message": {"role": "assistant", "content": json.dumps(verdict, ensure_ascii=False)},
                            "finish_reason": "stop",
                        }],
                        "usage": {"prompt_tokens": 30, "completion_tokens": 18, "total_tokens": 48},
                    }
                else:
                    with outer.lock:
                        outer.producer_requests.append(body)
                        call_no = len(outer.producer_requests)
                    user_texts = [str(m.get("content") or "") for m in msgs if m.get("role") == "user"]
                    all_text = "\n".join(str(m.get("content") or "") for m in msgs)
                    tool_msgs = [m for m in msgs if m.get("role") == "tool"]
                    is_reentry = any("[VERIFICATION_REOPEN]" in t for t in user_texts)
                    has_steering = "[STEERING]" in all_text
                    if is_reentry:
                        with outer.lock:
                            outer.reentry_prompts.append(user_texts[-1])
                            outer.reentry_steering_seen.append(has_steering)

                    if not is_reentry:
                        if not tool_msgs:
                            with outer.lock:
                                outer.tool_seq += 1
                                tid = f"call_reopen_{outer.tool_seq}"
                            cov_intent = fixtures._coverage_intent("q_turn_1")
                            cov_intent["window"]["t_start"] = 0.0
                            cov_intent["window"]["t_end"] = 5.0
                            msg = {
                                "role": "assistant",
                                "content": "",
                                "tool_calls": [{
                                    "id": tid,
                                    "type": "function",
                                    "function": {
                                        "name": "inspect_video_window",
                                        "arguments": json.dumps({
                                            "arguments": {"tool": "scan", "start_s": 0.0, "end_s": 5.0},
                                            "question_id": "q_turn_1",
                                            "why": {"zh": "先检查前 5 秒", "en": "Inspect first 5s"},
                                            "expected_evidence_gain": {"zh": "取得 0-5s 观测", "en": "Obtain 0-5s observation"},
                                            "gap_kind": "time",
                                            "estimated_usage": fixtures._usage(model_calls=1, decoded_frames=5),
                                            "coverage_intent": cov_intent,
                                        }, ensure_ascii=False),
                                    },
                                }],
                            }
                            finish = "tool_calls"
                        else:
                            msg = {
                                "role": "assistant",
                                "content": "在 0.0-4.0s 出现红色卡车。在 6.0-9.0s 出现白色救护车。",
                            }
                            finish = "stop"
                    else:
                        # Reentry pass: attempt answering before new tool call so CompletionRail enforces re-observation!
                        if not tool_msgs and not has_steering:
                            msg = {
                                "role": "assistant",
                                "content": "在 0.0-4.0s 出现红色卡车。在 6.0-9.0s 出现黄色工程车。",
                            }
                            finish = "stop"
                        elif not tool_msgs:
                            with outer.lock:
                                outer.tool_seq += 1
                                tid = f"call_reopen_{outer.tool_seq}"
                            cov_intent = fixtures._coverage_intent("q_turn_1")
                            cov_intent["window"]["t_start"] = 5.0
                            cov_intent["window"]["t_end"] = 10.0
                            msg = {
                                "role": "assistant",
                                "content": "",
                                "tool_calls": [{
                                    "id": tid,
                                    "type": "function",
                                    "function": {
                                        "name": "inspect_video_window",
                                        "arguments": json.dumps({
                                            "arguments": {"tool": "scan", "start_s": 5.0, "end_s": 10.0},
                                            "question_id": "q_turn_1",
                                            "why": {"zh": "按复核意见补看 5-10 秒", "en": "Inspect 5-10s per verification reopen"},
                                            "expected_evidence_gain": {"zh": "获取 5-10s 像素帧", "en": "Obtain 5-10s pixel frames"},
                                            "gap_kind": "time",
                                            "estimated_usage": fixtures._usage(model_calls=1, decoded_frames=2),
                                            "coverage_intent": cov_intent,
                                        }, ensure_ascii=False),
                                    },
                                }],
                            }
                            finish = "tool_calls"
                        else:
                            text = (
                                "在 0.0-4.0s 出现红色卡车。在 6.0-9.0s 实际出现黄色工程车。"
                                if outer.fix_on_reentry else
                                "在 0.0-4.0s 出现红色卡车。在 6.0-9.0s 出现白色救护车。"
                            )
                            msg = {"role": "assistant", "content": text}
                            finish = "stop"

                    resp = {
                        "id": f"chatcmpl-prod-{call_no}",
                        "object": "chat.completion",
                        "created": 0,
                        "model": "model-fast",
                        "choices": [{"index": 0, "message": msg, "finish_reason": finish}],
                        "usage": {"prompt_tokens": 25, "completion_tokens": 12, "total_tokens": 37},
                    }

                raw = json.dumps(resp).encode("utf-8")
                self.send_response(200)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.base_url = f"http://127.0.0.1:{self.server.server_address[1]}/v1"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)


def _run_closed_loop(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    fix_on_reentry: bool,
    run_id: str,
) -> tuple[dict[str, Any], _ReopenFlowHttpServer]:
    settings, db, videos = fixtures._platform(tmp_path, monkeypatch)
    video = videos[0]
    red_b64, red_art = _make_frame_b64((20, 20, 220), aid="art_reopen_red")
    yellow_b64, yellow_art = _make_frame_b64((20, 220, 220), aid="art_reopen_yellow")
    http = _ReopenFlowHttpServer(fix_on_reentry=fix_on_reentry)
    resolved = Resolved(
        source="test",
        base_url=http.base_url,
        api_key="test-key",
        fast_model="model-fast",
        strong_model="model-strong",
        models=["model-fast", "model-strong"],
        vision=True,
    )
    review_payloads: dict[str, dict[str, Any]] = {}
    tool_calls_made: list[tuple[float, float]] = []

    def _inspect_handler(args: dict[str, Any]) -> ExecutionOutcome:
        start_s = float(args.get("start_s", 0.0))
        end_s = float(args.get("end_s", 5.0))
        tool_calls_made.append((start_s, end_s))
        is_second = start_s >= 5.0
        obs_id = "obs_win_5_10" if is_second else "obs_win_0_5"
        cov_id = "cov_win_5_10" if is_second else "cov_win_0_5"
        frame_b64 = yellow_b64 if is_second else red_b64
        frame_art = yellow_art if is_second else red_art
        note = "yellow engineering vehicle seen in 5-10s" if is_second else "red truck seen in 0-5s"
        window = Window(t_start=start_s, t_end=end_s, timebase_id="tb_test", timebase_version="decoded-v1")
        steps = [
            round(start_s + 0.5 + step * 1.0, 3)
            for step in range(max(1, int(end_s - start_s)))
            if start_s + 0.5 + step * 1.0 < end_s
        ]
        src_frames = []
        frame_arts = []
        for idx, t_mid in enumerate(steps):
            p_idx = (6 if is_second else 1) + idx
            art_i = frame_art.model_copy(update={"artifact_id": f"{frame_art.artifact_id}_{idx}"})
            frame_arts.append(art_i)
            src_frames.append(SourceFrameLocator(
                source_id=video["id"],
                stream_index=0,
                timebase_id="tb_test",
                timebase_version="decoded-v1",
                presentation_index=p_idx,
                decode_index=p_idx,
                pts_ticks=int(t_mid * 1000),
                codec_time_base=CodecTimeBase(numerator=1, denominator=1000),
                source_start_pts_ticks=0,
                pts_time_s=t_mid,
                normalized_t_s=t_mid,
                frame_artifact_ref=art_i,
                decode_status="decoded",
                seek_measurement_id=None,
                clock_source="decoded_pts",
                calibration_ref=None,
                estimated=False,
                estimation_reason=None,
                boundary_eligible=True,
            ))
        obs = loop_runtime.observation_from_frames(
            investigation_id="inv_placeholder",
            tenant_id=video["tenant_id"],
            user_id=video["user_id"],
            observation_id=obs_id,
            tool_invocation_id=f"call_{obs_id}",
            source_id=video["id"],
            timebase_id="tb_test",
            timebase_version="decoded-v1",
            window=window,
            roi=loop_runtime.full_frame_roi(),
            modality="visual",
            method=MethodRef(
                capability_id="inspect_video_window",
                capability_version="1.0.0",
                provider_id="builtin.test",
                provider_version="1.0.0",
                parameters_hash="sha256:" + ("2" if is_second else "1") * 64,
            ),
            timestamps=steps,
            decoded_frame_count=len(steps),
            model_input_frame_count=len(steps),
            semantic_success_frame_count=len(steps),
            source_frames=src_frames,
            frame_artifact_refs=frame_arts,
            observation_type="visual",
            semantic_status="succeeded",
            validity="valid",
            payload_fields={"tool": "scan", "observation": note},
            content_hash=str(video.get("content_hash") or ("sha256:" + "d" * 64)),
        )
        review_payloads[obs_id] = {"frames": [frame_b64], "observation": note}
        delta = {
            "coverage_id": cov_id,
            "question_id": "q_turn_1",
            "partition": "sampled",
            "window": window.model_dump(mode="json"),
            "timestamps": [
                {"t": t_mid, "frame_no": sf.presentation_index, "observation_id": obs_id}
                for t_mid, sf in zip(steps, src_frames, strict=True)
            ],
            "max_gap_s": 1.0,
            "roi": loop_runtime.full_frame_roi().model_dump(mode="json"),
            "modality": "visual",
            "method": obs.method.model_dump(mode="json"),
            "semantic_status": "succeeded",
            "measurement_validity": "not_applicable",
            "evidence_refs": [{"kind": "observation", "id": obs_id}],
            "record_status": "committed",
            "supersedes": [],
            "derivation": "tool_result",
        }
        return ExecutionOutcome(
            observations=(observation_envelope(obs),),
            coverage_delta=(delta,),
            cost_entries=({
                "entry_id": f"cost_{obs_id}",
                "kind": "tool",
                "capability_id": "inspect_video_window",
                "model_profile_id": None,
                "prompt_version": None,
                "usage": fixtures._usage(model_calls=1, decoded_frames=len(steps)),
            },),
            budget_left=fixtures._usage(),
            result={"observation": note},
        )

    descriptor = ToolDescriptor(
        capability_id="inspect_video_window",
        capability_version="1.0.0",
        provider_id="builtin.test",
        provider_version="1.0.0",
        input_schema={
            "type": "object",
            "required": ["tool", "start_s", "end_s"],
            "properties": {
                "tool": {"type": "string"},
                "start_s": {"type": "number"},
                "end_s": {"type": "number"},
            },
            "additionalProperties": False,
        },
        handler=_inspect_handler,
    )
    harness = HarnessRuntime(SimpleNamespace(
        agent_runtime="openjiuwen",
        agent_concurrency=1,
        agent_verify_ssl=False,
    ))
    shared_budget = HarnessBudget(max_iterations=8, max_tool_calls=6, timeout_s=30.0)

    def _runner(turn_context: Any) -> Any:
        reentry = int(getattr(turn_context, "reentry", 0) or 0)
        budget = shared_budget if reentry == 0 else HarnessBudget(
            max_iterations=max(4, shared_budget.max_iterations - shared_budget.iterations),
            max_tool_calls=max(4, shared_budget.max_tool_calls - shared_budget.tool_calls),
            timeout_s=shared_budget.timeout_s,
            started_at=shared_budget.started_at,
        )
        adapter = SessionRuntimeAdapter(
            harness,
            invocations=turn_context.invocations,
            working_set=turn_context.working_set,
            stop_policy=StopPolicy(),
            working_set_writer=turn_context.working_set_writer,
            resolved=resolved,
            review_payloads=review_payloads,
        )
        return adapter.run(
            query="视频里不同时间段出现了什么车辆？",
            system_prompt="Use inspect_video_window before answering.",
            model="model-fast",
            resolved=resolved,
            budget=budget,
            lang="zh",
            evidence_policy=getattr(getattr(turn_context, "task_contract", None), "evidence_policy", None),
            reopen_feedback=getattr(turn_context, "reopen_feedback", ()),
            prior_evidence_graph=getattr(turn_context, "prior_evidence_graph", None),
        )

    try:
        response = core.handle_turn(
            db,
            settings,
            None,
            tenant_id=video["tenant_id"],
            user_id=video["user_id"],
            conversation_id=f"conv_{run_id}",
            text="视频里不同时间段出现了什么车辆？",
            lang="zh",
            video_ids=[video["id"]],
            run_id=run_id,
            session_turn_runner=_runner,
            session_tools=(descriptor,),
        )
        return response, http
    finally:
        pass


def test_verification_failure_reenters_same_agent_with_targeted_reopen_feedback_and_answers(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pytest.importorskip("openjiuwen")
    res, http = _run_closed_loop(tmp_path, monkeypatch, fix_on_reentry=True, run_id="run_reopen_pass")
    try:
        assert res["status"] == "answered", {
            "status": res["status"],
            "degradations": res.get("degradations"),
            "session": res.get("session"),
            "prod_reqs": len(http.producer_requests),
            "ver_reqs": len(http.verifier_requests),
            "tool_msgs": [
                m.get("content")
                for r in http.producer_requests
                for m in (r.get("messages") or [])
                if m.get("role") == "tool"
            ],
            "steering_msgs": [
                m.get("content")
                for r in http.producer_requests
                for m in (r.get("messages") or [])
                if "[STEERING]" in str(m.get("content") or "")
            ],
            "reentry_prompts": http.reentry_prompts,
            "answer": res.get("answer"),
        }
        assert res["session"]["stop_status"] == "answered"
        assert len(http.reentry_prompts) >= 1
        assert "[VERIFICATION_REOPEN]" in http.reentry_prompts[0]
        assert "白色救护车" in http.reentry_prompts[0]
        assert any(http.reentry_steering_seen), "CompletionRail must block quitting before new re-observation"

        ans = res["answer"]
        assert ans["body_reconciled"] is True
        assert len(ans["verified_claims"]) == 2
        assert ans["unverified_claims"] == []
        assert "红色卡车" in ans["text"]["zh"]
        assert "黄色工程车" in ans["text"]["zh"]
        assert "白色救护车" not in ans["text"]["zh"]
        assert len(res["run"]["claim_ids"]) == 2
    finally:
        http.close()


def test_exhausted_reentries_isolates_still_failed_proposition_from_verified_body(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pytest.importorskip("openjiuwen")
    res, http = _run_closed_loop(tmp_path, monkeypatch, fix_on_reentry=False, run_id="run_reopen_fail")
    try:
        assert res["status"] == "degraded"
        assert res["session"]["stop_status"] == "partial", {
            "degradations": res.get("degradations"),
            "session": res.get("session"),
            "prod_reqs": len(http.producer_requests),
            "ver_reqs": len(http.verifier_requests),
            "answer": res.get("answer"),
        }
        assert len(http.reentry_prompts) >= 1

        ans = res["answer"]
        assert ans["body_reconciled"] is True
        assert len(ans["verified_claims"]) == 1
        assert len(ans["unverified_claims"]) == 1
        assert "红色卡车" in ans["verified_claims"][0]["statement"]["zh"]
        assert "白色救护车" in ans["unverified_claims"][0]["statement"]["zh"]
        verified_part, sep, blocked_part = ans["text"]["zh"].partition(
            "【未通过独立复核／待补证项（不作已验证结论）】"
        )
        assert sep
        assert "红色卡车" in verified_part
        assert "白色救护车" not in verified_part
        assert "白色救护车" in blocked_part
    finally:
        http.close()
