"""049 T014: Stratified context purification, folding deadlock fix, KV prefix stability & C0 recall."""
from __future__ import annotations

import asyncio
import json
import threading
from types import SimpleNamespace
from typing import Any

from panoptes.agent.harness.visual_working_memory import (
    VisualWorkingMemoryProcessor,
    _estimate_tokens,
)
from panoptes.agent.session.runtime import SessionRuntimeAdapter


def _fake_obs(idx: int) -> dict[str, Any]:
    return {
        "evidence": {"kind": "observation", "id": f"obs_{idx:03d}"},
        "observation_id": f"obs_{idx:03d}",
        "observation_type": "visual_inspection",
        "source_id": "v_demo",
        "validity": {"status": "valid"},
        "semantic_status": "fresh",
        "summary": {"code": "visual", "text": {"zh": "很长的重复描述" * 80, "en": "Long prose " * 80}},
        "quotes": [f"quote {idx}: " + ("detail " * 60)],
        "artifact_refs": [{"kind": "frame", "sha256": f"{idx:064x}", "t_s": float(i)} for i in range(32)],
        "typed_payload": {
            "tool": "dense_frames",
            "density_tier": "l2_dense",
            "window": {"t_start": float(idx * 20), "t_end": float(idx * 20 + 20)},
            "parameters": {"start_s": float(idx * 20), "end_s": float(idx * 20 + 20), "fps": 1.6},
            "observation": "Duplicated raw observation body " * 90,
            "truncated": idx % 2 == 0,
            "uncovered_tail": [float(idx * 20 + 20), float(idx * 20 + 30)] if idx % 2 == 0 else None,
        },
    }


def _fake_cov(idx: int) -> dict[str, Any]:
    return {
        "coverage_id": f"cov_{idx:03d}",
        "question_id": "q_main",
        "partition": "inspected",
        "window": {"t_start": float(idx * 20), "t_end": float(idx * 20 + 20)},
        "max_gap_s": 0.6,
        "modality": "visual",
        "semantic_status": "fresh",
        "timestamps": [float(idx * 20) + 0.5 * i for i in range(32)],
        "source_frames": [{"sha256": f"{i:064x}", "t_s": float(i)} for i in range(32)],
    }


def test_compact_observation_and_coverage_strip_heavy_blobs() -> None:
    obs = _fake_obs(1)
    compact_obs = SessionRuntimeAdapter._compact_observation_for_llm(obs)
    assert compact_obs["evidence"]["id"] == "obs_001"
    assert compact_obs["density_tier"] == "l2_dense"
    assert compact_obs["artifact_count"] == 32
    assert "artifact_refs" not in compact_obs
    assert "quotes" not in compact_obs
    assert "summary" not in compact_obs
    assert "observation" not in compact_obs["typed_payload"]
    assert compact_obs["typed_payload"]["truncated"] is False

    cov = _fake_cov(1)
    compact_cov = SessionRuntimeAdapter._compact_coverage_for_llm(cov)
    assert compact_cov["frame_count"] == 32
    assert "timestamps" not in compact_cov
    assert "source_frames" not in compact_cov

    raw_len = len(json.dumps(obs, ensure_ascii=False)) + len(json.dumps(cov, ensure_ascii=False))
    compact_len = len(json.dumps(compact_obs, ensure_ascii=False)) + len(json.dumps(compact_cov, ensure_ascii=False))
    assert compact_len < raw_len * 0.15


def test_purified_30_step_tool_responses_stay_under_50k_tokens() -> None:
    """Simulated 30-step session ToolMessage sequence stays well under 50K tokens."""
    adapter = object.__new__(SessionRuntimeAdapter)
    adapter._state_lock = threading.RLock()
    adapter._c0_observations = {}
    adapter._l0_candidate_windows = []
    adapter._ambiguity_hints = []
    adapter._zoom_call_count = 0

    total_tokens = 0
    for i in range(30):
        obs = _fake_obs(i)
        cov = _fake_cov(i)
        adapter._harvest_turn_signals(
            {"tool": "dense_frames", "observation": f"Window {i} summary: 4 cars waiting at stop line."},
            [obs],
        )
        purified = {
            "invocation_id": f"inv_{i:03d}",
            "status": "completed",
            "result": {
                "tool": "dense_frames",
                "density_tier": "l2_dense",
                "window": [float(i * 20), float(i * 20 + 20)],
                "observation": f"Window {i}: 4 vehicles queued at south approach.",
            },
            "observations": [SessionRuntimeAdapter._compact_observation_for_llm(obs)],
            "coverage_delta": [SessionRuntimeAdapter._compact_coverage_for_llm(cov)],
            "working_set": {"working_set_revision": i + 1, "active_source_ids": ["v_demo"]},
        }
        total_tokens += _estimate_tokens(json.dumps(purified, ensure_ascii=False))

    assert total_tokens < 50_000
    assert len(adapter._c0_observations) == 30


def test_visual_working_memory_folds_over_budget_without_deadlock_and_preserves_kv_prefix() -> None:
    """Over-budget context triggers folding even with < keep_recent_tool_messages, and system[0] stays static."""
    static_prefix = "SYSTEM_STATIC_PROMPT_PREFIX_FOR_KV_CACHE"
    proc = VisualWorkingMemoryProcessor(
        investigation_id="inv_kv_test",
        token_budget_target=1200,
        keep_recent_tool_messages=8,
    )

    # Only 4 tool messages (< keep_recent_tool_messages=8!), but each is ~600+ tokens -> > 1200 budget.
    base_msgs = [
        SimpleNamespace(role="user", content="请分析这段 15 分钟路口车流。"),
    ]
    for i in range(4):
        payload = {
            "tool": "dense_frames",
            "window": [i * 20.0, i * 20.0 + 20.0],
            "observation": f"第{i}段观察结果：" + ("南进口直行三车道排队等待红灯放行 " * 55),
        }
        base_msgs.append(
            SimpleNamespace(
                role="tool",
                tool_call_id=f"tc_{i}",
                content=json.dumps(payload, ensure_ascii=False),
            )
        )

    ctx_win = SimpleNamespace(
        system_messages=[SimpleNamespace(role="system", content=static_prefix)],
        context_messages=list(base_msgs),
    )

    out1 = proc.apply_to_context_window(ctx_win, lang="zh")

    # 1. Static prefix system_messages[0] MUST remain untouched (KV cache stability)
    assert ctx_win.system_messages[0].content == static_prefix
    assert len(ctx_win.system_messages) == 1
    assert "[VisualWorkingMemory" in ctx_win.context_messages[-1].content

    # 2. Folding MUST have triggered despite len(tool_msgs)=4 < keep_recent=8
    assert out1["applied"] is True
    assert len(out1["folded_messages"]) >= 2
    assert out1["tokens_after"] < out1["tokens_before"]
    folded_count = sum(
        1 for m in ctx_win.context_messages
        if getattr(m, "role", "") == "tool" and "[FOLDED_TOOL" in str(getattr(m, "content", ""))
    )
    assert folded_count >= 2

    # 3. Calling apply_to_context_window again with unchanged memory keeps tail [VisualWorkingMemory] byte-identical
    mem_snapshot = ctx_win.context_messages[-1].content
    proc.apply_to_context_window(ctx_win, lang="zh")
    assert len(ctx_win.system_messages) == 1
    assert ctx_win.system_messages[0].content == static_prefix
    assert ctx_win.context_messages[-1].content == mem_snapshot


def test_recall_observation_retrieves_full_c0_text_and_handles_missing_id() -> None:
    adapter = object.__new__(SessionRuntimeAdapter)
    adapter._state_lock = threading.RLock()
    adapter._c0_observations = {}
    adapter._l0_candidate_windows = []
    adapter._ambiguity_hints = []
    adapter._zoom_call_count = 0

    adapter._harvest_turn_signals(
        {"tool": "dense_frames", "observation": "Full raw C0 detail: white van stops at 62.4s."},
        [_fake_obs(7)],
    )
    recall_tool = adapter._make_recall_tool()
    found_raw = asyncio.run(recall_tool.invoke({"observation_id": "obs_007"}))
    found = json.loads(found_raw) if isinstance(found_raw, str) else found_raw
    assert found["found"] is True
    assert found["observation_id"] == "obs_007"
    assert "white van stops" in found["observation"] or "Duplicated raw observation body" in found["observation"]

    missing_raw = asyncio.run(recall_tool.invoke({"observation_id": "obs_999"}))
    missing = json.loads(missing_raw) if isinstance(missing_raw, str) else missing_raw
    assert missing["found"] is False
    assert missing["error"] == "observation_not_found"
    assert "obs_007" in missing["available_observation_ids"]
