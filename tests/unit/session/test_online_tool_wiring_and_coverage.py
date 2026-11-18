"""046 US1 (T006): Online Wing A + retrieval/evidence tool wiring, real ReID crops & coverage projection."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from panoptes.agent import agent_runtime, core, intent as intent_mod
from panoptes.agent.harness import ROLE_TOOLS, TOOL_SPECS
from panoptes.evidence import store as evidence_store
from panoptes.evidence.models import ClaimSubject, LocalizedText
from panoptes.platform.db import Database


def _write_video(tmp_path: Path, frames: int = 30, w: int = 320, h: int = 180) -> Path:
    path = tmp_path / "sample.mp4"
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (w, h))
    for i in range(frames):
        img = np.full((h, w, 3), 25, dtype=np.uint8)
        # Distinct bright subject A (left) and subject B (right) for non-trivial crops
        img[30:110, 20:90] = (40, 200, 40)
        img[40:130, 180:260] = (220, 60, 40)
        if i % 2 == 0:
            img[50:70, 35:55] = (255, 255, 255)
        writer.write(img)
    writer.release()
    return path


def _resolved(*, vision: bool = True):
    return SimpleNamespace(
        api_key="test-key",
        base_url="http://127.0.0.1:9/v1",
        source="",
        fast_model="vision-model",
        strong_model="vision-model",
        vision=vision,
    )


def _make_scope(tmp_path: Path, *, db=None, video_id: str = "v1", tenant_id: str = "t1", user_id: str = "u1"):
    settings = SimpleNamespace(var_dir=str(tmp_path), agent_timeout_s=30, retrieval_enabled=True)
    return agent_runtime._Scope(
        db=db if db is not None else object(),
        settings=settings,
        tenant_id=tenant_id,
        user_id=user_id,
        lang="zh",
        context={"video_ids": [video_id]} if video_id else {},
        conversation_id="conv_046_us1",
    )


def _invoke(tools: dict, name: str, **args) -> dict:
    out = asyncio.run(tools[name].invoke(args))
    return json.loads(out)


def test_wing_a_primitives_wired_into_make_tools(tmp_path: Path, monkeypatch) -> None:
    path = _write_video(tmp_path)
    video = {"id": "v1", "rel_path": path.name, "duration_s": 3.0}
    monkeypatch.setattr(agent_runtime.repo, "get_video", lambda *a, **k: dict(video))
    from panoptes.agent import scene_guard

    monkeypatch.setattr(scene_guard, "cached", lambda *a, **k: {"domain": "road_traffic"})
    scope = _make_scope(tmp_path)
    tools = agent_runtime._make_tools(scope, "run_046_wing_a", resolved=_resolved(), model="vision-model")
    for name in ("refer_window", "reid_compare", "interact_attribute", "segment_mask"):
        assert name in tools, f"{name} must be registered in _make_tools when eyes_video is present"


def test_reid_compare_extracts_real_crops_from_tracked_boxes(tmp_path: Path, monkeypatch) -> None:
    path = _write_video(tmp_path)
    video = {"id": "v1", "rel_path": path.name, "duration_s": 3.0}
    monkeypatch.setattr(agent_runtime.repo, "get_video", lambda *a, **k: dict(video))
    from panoptes.agent import scene_guard

    monkeypatch.setattr(scene_guard, "cached", lambda *a, **k: {"domain": "road_traffic"})

    scope = _make_scope(tmp_path)
    scope.visual_track_results["v1"] = {
        "tracks": [
            {
                "track_id": 1,
                "class_name": "person",
                "boxes": [{"t": 0.5, "x1": 20.0, "y1": 30.0, "x2": 90.0, "y2": 110.0}],
            },
            {
                "track_id": 2,
                "class_name": "person",
                "boxes": [{"t": 1.5, "x1": 180.0, "y1": 40.0, "x2": 260.0, "y2": 130.0}],
            },
        ],
    }

    captured_extracts: list[dict] = []
    captured_compare: list[tuple] = []

    from panoptes.agent.tools import reid as reid_tool

    def _fake_extract(crops, **kwargs):
        captured_extracts.append({"crops": list(crops), **kwargs})
        assert crops and isinstance(crops[0], np.ndarray) and crops[0].ndim == 3
        tid = str(kwargs.get("track_id") or "")
        vec = [1.0, 0.0, 0.0] if tid == "1" else [0.8, 0.6, 0.0]
        return {
            "available": True,
            "status": "ok",
            "track_id": tid,
            "source_id": kwargs.get("source_id"),
            "embedding": vec,
            "feature_space": {"model_id": "test.siglip2", "feature_space_version": "v1", "embedding_dim": 3},
        }

    orig_compare = reid_tool.reid_compare

    def _spy_compare(left_embedding, right_embedding, **kwargs):
        captured_compare.append((left_embedding, right_embedding, kwargs))
        assert left_embedding is not None and right_embedding is not None
        return orig_compare(
            left_embedding,
            right_embedding,
            provider=SimpleNamespace(
                available=True,
                feature_space=SimpleNamespace(to_dict=lambda: {
                    "model_id": "test.siglip2",
                    "feature_space_version": "v1",
                    "embedding_dim": 3,
                    "metric": "cosine",
                    "calibrated": False,
                }),
            ),
            **kwargs,
        )

    monkeypatch.setattr(reid_tool, "reid_extract", _fake_extract)
    monkeypatch.setattr(reid_tool, "reid_compare", _spy_compare)

    tools = agent_runtime._make_tools(scope, "run_046_reid", resolved=_resolved(), model="vision-model")
    payload = _invoke(tools, "reid_compare", subject_track_id="1", object_track_id="2", start_s=0.0, end_s=2.0)
    assert payload["available"] is True
    assert len(captured_extracts) == 2
    assert len(captured_compare) == 1
    assert captured_extracts[0]["crops"][0].shape[:2] == (80, 70)
    assert captured_extracts[1]["crops"][0].shape[:2] == (90, 80)

    # Missing tracklet must fail closed with explicit crop_unavailable, never fabricating embeddings.
    missing_payload = _invoke(tools, "reid_compare", subject_track_id="99", object_track_id="2", start_s=0.0, end_s=2.0)
    assert missing_payload["available"] is False
    assert missing_payload["error"] in {"crop_unavailable", "reid_provider_unavailable"}


def test_interact_attribute_and_segment_mask_record_coverage(tmp_path: Path, monkeypatch) -> None:
    path = _write_video(tmp_path)
    video = {"id": "v1", "rel_path": path.name, "duration_s": 3.0}
    monkeypatch.setattr(agent_runtime.repo, "get_video", lambda *a, **k: dict(video))
    from panoptes.agent import scene_guard

    monkeypatch.setattr(scene_guard, "cached", lambda *a, **k: {"domain": "road_traffic"})

    scope = _make_scope(tmp_path)
    scope.coverage_question_id = "q_turn_1"
    scope.visual_track_results["v1"] = {
        "tracks": [
            {"track_id": "1", "boxes": [{"t": 1.0, "x1": 20.0, "y1": 30.0, "x2": 90.0, "y2": 110.0}]},
            {"track_id": "2", "boxes": [{"t": 1.0, "x1": 85.0, "y1": 35.0, "x2": 155.0, "y2": 115.0}]},
        ],
    }

    tools = agent_runtime._make_tools(scope, "run_046_cov", resolved=_resolved(), model="vision-model")

    # Missing track pair fails closed and writes failed coverage delta (never silent).
    interact_fail = _invoke(
        tools, "interact_attribute",
        subject_track_id="missing_trk", object_track_id="2", predicate="contact", start_s=2.0, end_s=2.5,
    )
    assert interact_fail["available"] is False
    assert interact_fail["working_set"].get("session_coverage_delta")
    assert scope.coverage["v1"]["failed"]

    interact_res = _invoke(
        tools, "interact_attribute",
        subject_track_id="1", object_track_id="2", predicate="contact", start_s=0.5, end_s=1.5,
    )
    assert "working_set" in interact_res
    assert interact_res["working_set"].get("session_coverage_delta")

    mask_res = _invoke(
        tools, "segment_mask",
        t_s=1.0, prompts=[{"box_xyxy": [20.0, 30.0, 90.0, 110.0]}],
    )
    assert "working_set" in mask_res
    assert mask_res["working_set"].get("session_coverage_delta")

    # When succeed-path mask + interaction run, measured coverage is recorded.
    from panoptes.agent.tools import mask as mask_tool

    monkeypatch.setattr(
        mask_tool,
        "segment_mask",
        lambda frame, **kwargs: {
            "available": True,
            "status": "succeeded",
            "validity": "valid",
            "capability_id": "segment_mask",
            "frames": [{"object_id": "m1"}, {"object_id": "m2"}],
            "min_contour_gap_px": 0.0,
            "timestamp_s": float(kwargs.get("timestamp_s") or 1.0),
        },
    )
    ok_mask = _invoke(
        tools, "segment_mask",
        t_s=1.0, prompts=[{"box_xyxy": [20.0, 30.0, 90.0, 110.0]}, {"box_xyxy": [85.0, 35.0, 155.0, 115.0]}],
    )
    assert ok_mask["available"] is True
    assert scope.coverage["v1"]["measured"]


def test_readonly_retrieval_speech_evidence_and_claims_registered_with_tenant_isolation(
    tmp_path: Path, monkeypatch,
) -> None:
    expected = (
        "search_videos_by_text",
        "search_videos_by_image",
        "search_videos_by_video",
        "search_task_artifacts",
        "search_speech",
        "get_evidence",
        "get_claims",
    )
    for name in expected:
        assert name in TOOL_SPECS
        assert TOOL_SPECS[name].write is False
        assert name in ROLE_TOOLS["assistant"]

    db = Database(tmp_path / "tenant_tools.db")
    obs_u1 = evidence_store.make_observation(
        observation_id="obs_u1_only",
        tenant_id="t1",
        user_id="u1",
        source_type="video",
        source_id="vid_u1",
        modality="visual",
        summary=LocalizedText(zh="u1观察", en="u1 obs"),
        capability_id="scan",
        version="1.0.0",
        start_s=1.0,
        end_s=2.0,
    )
    obs_u2 = evidence_store.make_observation(
        observation_id="obs_u2_secret",
        tenant_id="t2",
        user_id="u2",
        source_type="video",
        source_id="vid_u2",
        modality="visual",
        summary=LocalizedText(zh="u2保密", en="u2 secret"),
        capability_id="scan",
        version="1.0.0",
        start_s=1.0,
        end_s=2.0,
    )
    evidence_store.create_observation(db, obs_u1, run_id="run_u1", video_id="vid_u1")
    evidence_store.create_observation(db, obs_u2, run_id="run_u2", video_id="vid_u2")
    claim_u1 = evidence_store.make_claim(
        claim_id="claim_u1_only",
        tenant_id="t1",
        user_id="u1",
        statement=LocalizedText(zh="u1命题", en="u1 claim"),
        subject=ClaimSubject(type="event", id="evt_1"),
        predicate="occurred",
        value=True,
        state="suspected",
        score=0.7,
        evidence_ids=["obs_u1_only"],
    )
    claim_u2 = evidence_store.make_claim(
        claim_id="claim_u2_secret",
        tenant_id="t2",
        user_id="u2",
        statement=LocalizedText(zh="u2秘密命题", en="u2 secret claim"),
        subject=ClaimSubject(type="event", id="evt_2"),
        predicate="occurred",
        value=True,
        state="suspected",
        score=0.9,
        evidence_ids=["obs_u2_secret"],
    )
    evidence_store.create_claim(
        db, claim_u1, run_id="run_u1", min_evidence=1,
        allow_single_evidence=True, single_evidence_reason="test",
    )
    evidence_store.create_claim(
        db, claim_u2, run_id="run_u2", min_evidence=1,
        allow_single_evidence=True, single_evidence_reason="test",
    )

    path = _write_video(tmp_path)
    video = {"id": "vid_u1", "rel_path": path.name, "duration_s": 3.0}
    monkeypatch.setattr(agent_runtime.repo, "get_video", lambda *a, **k: dict(video))
    from panoptes.agent import scene_guard, search_tools

    monkeypatch.setattr(scene_guard, "cached", lambda *a, **k: {"domain": "road_traffic"})
    search_calls: list[dict] = []

    def _fake_search(db_arg, settings_arg, *, tenant_id, user_id, **kwargs):
        search_calls.append({"tenant_id": tenant_id, "user_id": user_id, **kwargs})
        return {
            "status": "ok",
            "hits": [{"record_id": "r1", "content_type": "clip", "score": 0.9, "video_id": "vid_u1"}],
            "groups": [],
            "degraded": False,
            "degraded_reason": "",
            "no_hit_reason": None,
        }

    monkeypatch.setattr(search_tools, "search", _fake_search)
    monkeypatch.setenv("PANOPTES_SPEECH_CATALOG_ROOT", str(tmp_path / "empty_asr_catalog"))

    scope = _make_scope(tmp_path, db=db, video_id="vid_u1", tenant_id="t1", user_id="u1")
    tools = agent_runtime._make_tools(scope, "run_046_ro", resolved=_resolved(), model="vision-model")
    for name in expected:
        assert name in tools

    ev_res = _invoke(tools, "get_evidence")
    assert [row["observation_id"] for row in ev_res["observations"]] == ["obs_u1_only"]

    cl_res = _invoke(tools, "get_claims")
    assert [row["claim_id"] for row in cl_res["claims"]] == ["claim_u1_only"]

    srch_res = _invoke(tools, "search_videos_by_text", query="backpack", limit=5)
    assert srch_res["status"] == "ok"
    assert search_calls[-1]["tenant_id"] == "t1"
    assert search_calls[-1]["user_id"] == "u1"

    asr_res = _invoke(tools, "search_speech", query="hello", start_s=0.0, end_s=3.0)
    assert asr_res["status"] != "succeeded"
    assert asr_res.get("error") or asr_res.get("reason_code")


def test_coverage_projection_from_working_set_to_reply_and_a2_answer() -> None:
    ws_dict = {
        "working_set_id": "wrk_cov_test",
        "investigation_id": "inv_cov_test",
        "revision": 2,
        "coverage_cube": {
            "coverage_cube_id": "cc_test",
            "investigation_id": "inv_cov_test",
            "revision": 2,
            "records": [
                {
                    "coverage_id": "cov_001",
                    "question_id": "q_turn_1",
                    "partition": "inspected",
                    "record_status": "committed",
                    "source_id": "v1",
                    "modality": "visual",
                    "measurement_validity": "not_applicable",
                    "semantic_status": "succeeded",
                    "window": {"t_start": 0.0, "t_end": 10.0, "timebase_id": "tb_1", "timebase_version": "v1"},
                    "timestamps": [
                        {"t": 0.0, "observation_id": "obs_1"},
                        {"t": 2.0, "observation_id": "obs_1"},
                        {"t": 4.0, "observation_id": "obs_1"},
                        {"t": 6.0, "observation_id": "obs_1"},
                        {"t": 8.0, "observation_id": "obs_1"},
                        {"t": 10.0, "observation_id": "obs_1"},
                    ],
                },
            ],
            "partitions": {
                "inspected": [
                    {
                        "t_start": 0.0,
                        "t_end": 10.0,
                        "source_id": "v1",
                        "timestamps": [0.0, 2.0, 4.0, 6.0, 8.0, 10.0],
                    },
                ],
                "measured": [],
                "sampled": [],
                "indexed": [],
                "failed": [],
            },
        },
        "budget_ledger": {"revision": 2, "status": "active", "stopped_by_budget": False},
    }
    raw = SimpleNamespace(
        harness=SimpleNamespace(
            ok=True,
            text="在 0–10 秒可见一名行人经过。",
            usage={"input_tokens": 120, "output_tokens": 45},
            latency_ms=80,
            reason="",
            error="",
            engine_path="openjiuwen.ReActAgent",
            tool_trace=[{"tool": "inspect_video_window", "summary": "inspected first segment"}],
        ),
        working_set=ws_dict,
    )

    reply = core._reply_from_runtime(raw, model="test-model")
    assert reply is not None
    assert reply.coverage.get("duration_s", 0) >= 10.0
    assert reply.coverage.get("inspected")
    assert reply.evidence_budget.get("status") == "active"

    classified = intent_mod.classify("第 5 秒发生了什么？", context={"video_ids": ["v1"]}, allow_model=False)
    answer, _cost, _steps, _meta = core._a2_answer_from_react(
        reply,
        intent=classified,
        lang="zh",
        degraded=False,
        video={"id": "v1", "duration_s": 30.0},
    )
    ev_cov = answer["evidence_coverage"]
    assert ev_cov["watched_frames"] == 6
    assert len(ev_cov["observed_windows"]) == 1
    assert ev_cov["observed_windows"][0]["start_s"] == 0.0
    assert ev_cov["observed_windows"][0]["end_s"] == 10.0
    unseen = answer["unseen"]
    assert unseen
    # Must NOT falsely report 0-30s whole video unseen.
    assert not (unseen[0]["t_start"] == 0.0 and unseen[0]["t_end"] == 30.0)
    assert unseen[0]["t_start"] == 10.0 and unseen[0]["t_end"] == 30.0
