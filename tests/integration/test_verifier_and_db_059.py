"""Integration tests for Spec 059 US1/US3/US6:
- T008: order="reverse" observations enter four-layer independent verifier with canonical forward frames
"""
from __future__ import annotations

import base64
from datetime import UTC, datetime

from panoptes.agent.loop.verifier_judge import _readable_content
from panoptes.agent.session.graph_builder import _TurnScopedEvidenceResolver
from panoptes.evidence.graph import (
    ArtifactRef,
    Claim,
    ClaimPolicy,
    CodecTimeBase,
    EvidenceGraph,
    LocalizedText,
    MethodRef,
    ModelQuote,
    Observation,
    ObservationPayload,
    ObservationValidity,
    ObservedInstant,
    ROI,
    Reason,
    Scope,
    SourceFrameLocator,
    SourceFrameReason,
    Window,
)


def _dummy_b64(tag: str) -> str:
    # Make >256 bytes so _looks_like_frame detects it as image payload
    return base64.b64encode((tag * 60).encode("ascii")).decode("ascii")


def _loc(idx: int, t: float) -> SourceFrameLocator:
    return SourceFrameLocator(
        source_id="vid_1",
        stream_index=0,
        timebase_id="tb_1",
        timebase_version="v1",
        presentation_index=idx,
        codec_time_base=CodecTimeBase(numerator=1, denominator=1000000),
        pts_ticks=None,
        source_start_pts_ticks=None,
        pts_time_s=None,
        normalized_t_s=t,
        frame_artifact_ref=ArtifactRef(artifact_id=f"art_f_{idx}", kind="frames", sha256="a" * 64),
        decode_status="decoded",
        clock_source="synthesized_unverified",
        calibration_ref=None,
        estimated=True,
        estimation_reason=SourceFrameReason(code="test", text={"zh": "测试", "en": "test"}),
        boundary_eligible=False,
    )


def test_reverse_observation_provides_canonical_forward_frames_to_verifier() -> None:
    fwd_0 = _dummy_b64("FRAME_FWD_0_")
    fwd_1 = _dummy_b64("FRAME_FWD_1_")
    rev_0 = _dummy_b64("FRAME_REV_0_")
    rev_1 = _dummy_b64("FRAME_REV_1_")
    art_ref = ArtifactRef(artifact_id="art_fwd_1", kind="frames", sha256="a" * 64)
    win = Window(t_start=10.0, t_end=12.0, timebase_id="tb_1", timebase_version="v1")
    obs = Observation(
        observation_id="obs_rev_1",
        investigation_id="inv_rev",
        tenant_id="t1",
        user_id="u1",
        tool_invocation_id="call_1",
        source_id="vid_1",
        timebase_id="tb_1",
        window=win,
        roi=ROI(kind="full_frame", coordinate_space="normalized_xyxy"),
        modality="visual",
        method=MethodRef(
            capability_id="eyes.dense_frames",
            capability_version="1.0",
            provider_id="panoptes.eyes",
            provider_version="1.0",
            parameters_hash="0123456789abcdef",
        ),
        timestamps=[
            ObservedInstant(t=10.2, observation_id="obs_rev_1", source_frame=_loc(102, 10.2)),
            ObservedInstant(t=11.4, observation_id="obs_rev_1", source_frame=_loc(114, 11.4)),
        ],
        raw_artifact_refs=[art_ref],
        observation_type="visual",
        semantic_status="succeeded",
        validity=ObservationValidity(state="valid"),
        created_at=datetime(2026, 11, 25, 3, 0, tzinfo=UTC),
        payload=ObservationPayload(
            summary=Reason(code="ok", text={"zh": "逆向回溯命中", "en": "Reverse trace hit"}),
            fields={"tool": "dense_frames", "order": "reverse", "observation": "Person enters frame at 10.2s"},
            quotes=[ModelQuote(text="t=10.20s", lang="en", model_profile_id="m_1", prompt_version="eyes.describe@reverse")],
        ),
        content_hash="b" * 64,
    )
    now = datetime(2026, 11, 25, 3, 0, tzinfo=UTC)
    graph = EvidenceGraph(
        evidence_graph_id="evg_rev",
        investigation_id="inv_rev",
        tenant_id="t1",
        user_id="u1",
        revision=1,
        as_of=now,
        status="active",
        policy_version="043.claim-policy@1",
        observations=[obs],
        claims=[
            Claim(
                claim_id="clm_1",
                claim_key="clk_1",
                revision=1,
                as_of=now,
                recorded_at=now,
                statement=LocalizedText(zh="10.2s出现", en="Appears at 10.2s"),
                claim_type="temporal_localization",
                status="suspected",
                lifecycle_state="active",
                scope=Scope(
                    source_ids=["vid_1"],
                    windows=[win],
                    rois=[ROI(kind="full_frame", coordinate_space="normalized_xyxy")],
                ),
                question_ids=["q_1"],
                evidence_ids=["obs_rev_1"],
                citation_ids=[],
                evidence_policy=ClaimPolicy(
                    claim_type="temporal_localization",
                    policy_ref="043.claim-policy@1",
                    measurement_requirement="not_applicable",
                    measurement_not_applicable_reason=Reason(
                        code="not_needed",
                        text=LocalizedText(zh="免测", en="n/a"),
                    ),
                    negative_assessment_ref=None,
                    triplet_required=False,
                ),
                correction=None,
                body_eligible=False,
            )
        ],
    )
    # _frame_coverage puts canonical ascending forward frames in review_payload["frames"] and frame_order="reverse"
    resolver = _TurnScopedEvidenceResolver(
        tenant_id="t1",
        user_id="u1",
        graph=graph,
        raw_payloads={
            "obs_rev_1": {
                "tool": "dense_frames",
                "parameters": {"start_s": 10.0, "end_s": 12.0, "frames": 2, "order": "reverse"},
                "frames": [fwd_0, fwd_1],
                "frame_order": "reverse",
                "canonical_order": "forward",
                "observation": "Person enters frame at 10.2s",
            }
        },
    )
    record = resolver.read_evidence(tenant_id="t1", user_id="u1", evidence_id="obs_rev_1")
    assert record is not None
    assert record["content"]["frame_order"] == "reverse"
    assert record["content"]["frames"] == [fwd_0, fwd_1]
    assert rev_0 not in record["content"]["frames"] and rev_1 not in record["content"]["frames"]

    frames, texts = _readable_content([{"content": record["content"]}])
    assert frames == [fwd_0, fwd_1]
    assert any("canonical forward chronological order" in t for t in texts)


def _make_minimal_ws(*, inv_id: str, tenant_id: str, user_id: str, source_id: str, now: datetime):
    from panoptes.agent.session.contracts import (
        AcceptanceCriterion,
        LocalizedText,
        QuestionGraph,
        QuestionNode,
        RequiredEvidence,
    )
    from panoptes.agent.session.state import (
        CountSemantics,
        DeliveryItem,
        DeliveryState,
        DeliveryValidation,
        EntityGraph,
        EvidenceGraphRef,
        Fingerprint,
        HypothesisSet,
        TaskContractRef,
        TraceRef,
        WorkingSet,
    )

    return WorkingSet(
        working_set_id=f"wrk_{inv_id.removeprefix('inv_')}",
        investigation_id=inv_id,
        tenant_id=tenant_id,
        user_id=user_id,
        revision=1,
        parent_revision=0,
        status="current",
        as_of=now,
        created_at=now,
        trace_cursor=TraceRef.after_planned(
            trace_id=f"trace_{inv_id}", run_id=f"run_{inv_id}", last_event_id=f"evt_{inv_id}", last_seq=1,
        ),
        task_contract_ref=TaskContractRef(task_contract_id=f"tsc_{inv_id}", revision=1),
        question_graph=QuestionGraph(
            question_graph_id=f"qg_{inv_id}", investigation_id=inv_id, revision=1, as_of=now, status="open",
            root_question_ids=("q_1",),
            questions=(QuestionNode(
                question_id="q_1", parent_id=None, text=LocalizedText(zh="q", en="q"),
                requirement="required", status="pending", allowed_terminal_states=("satisfied", "falsified"),
                required_evidence=RequiredEvidence(
                    claim_types=("scene_attribute",),
                    measurement_requirement="optional",
                    min_independent_sources=1,
                ),
                acceptance_criteria=(AcceptanceCriterion(
                    criterion_id="c_1",
                    kind="evidence",
                    description=LocalizedText(zh="ok", en="ok"),
                    evidence_policy_ref="investigation-session-claim-policy@1.0",
                ),),
            ),),
        ),
        entity_graph=EntityGraph(
            entity_graph_id=f"eg_{inv_id}", investigation_id=inv_id, revision=1, as_of=now,
            status="building", entities=(), tracklets=(), regions=(), timelines=(),
            instances=(), relation_ids=(),
            count_semantics=CountSemantics(
                detection_count=None, unique_tracklet_count=None, candidate_entity_count=None,
                dedupe_policy="not_applied", fragmentation_policy="not_applied",
            ),
        ),
        hypothesis_set=HypothesisSet(
            hypothesis_set_id=f"hs_{inv_id}", investigation_id=inv_id, revision=1,
            as_of=now, status="open", hypotheses=(), supersedes_set_id=None,
        ),
        evidence_graph_ref=EvidenceGraphRef(graph_id=f"eg_ref_{inv_id}", revision=1, head_claim_ids=()),
        coverage_cube={"investigation_id": inv_id, "revision": 1},
        budget_ledger={"investigation_id": inv_id, "revision": 1, "balance_state": "within_limit"},
        delivery_state=DeliveryState(
            delivery_state_id=f"ds_{inv_id}", investigation_id=inv_id, contract_revision=1, revision=1, as_of=now,
            status="pending",
            items=(DeliveryItem(
                delivery_id="del_1",
                kind="report",
                requirement="required",
                title=LocalizedText(zh="答复", en="Answer"),
                status="pending",
                validation=DeliveryValidation(
                    exists=False, schema_valid=False, content_valid=False, references_valid=False, bilingual_valid=False, checked_at=None,
                ),
                created_at=now,
                updated_at=now,
            ),),
        ),
        source_joint_state={"sources": (), "selection_reason": None, "conflict_ids": []},
        fingerprints=(Fingerprint(
            source_id=source_id, content_hash="abcdefgh", timebase_version="1",
            index_version="none", criteria_version="1", model_profile_id="p_test", prompt_version="1", tool_versions={"inspect_video_window": "1"},
        ),),
    )


def test_cross_turn_db_recall_observation_and_tenant_isolation(tmp_path) -> None:
    import json
    from panoptes.agent.agent_runtime import HarnessRuntime
    from panoptes.agent.session.budget import BudgetLedger
    from panoptes.agent.session.invocation import ToolInvocationWrapper
    from panoptes.agent.session.runtime import SessionRuntimeAdapter
    from panoptes.evidence.store import EvidenceGraphStore
    from panoptes.platform import repo
    from panoptes.platform.config import PlatformSettings
    from panoptes.platform.db import Database

    db = Database(tmp_path / "recall.db")
    t_a = repo.create_tenant(db, "Tenant A")["id"]
    t_b = repo.create_tenant(db, "Tenant B")["id"]
    u_a1 = repo.create_user(db, tenant_id=t_a, username="alice1", password="x")["id"]
    u_a2 = repo.create_user(db, tenant_id=t_a, username="alice2", password="x")["id"]
    u_b1 = repo.create_user(db, tenant_id=t_b, username="bob1", password="x")["id"]

    now = datetime(2026, 11, 25, tzinfo=UTC)
    tb = CodecTimeBase(numerator=1, denominator=1000000)
    art = ArtifactRef(artifact_id="art_r1", kind="model_input_jpeg", sha256="c" * 64)
    sf = SourceFrameLocator(
        source_id="vid_r1", stream_index=0, timebase_id="tb_r1", timebase_version="v1",
        presentation_index=10, pts_ticks=1000000, codec_time_base=tb, source_start_pts_ticks=0,
        pts_time_s=1.0, normalized_t_s=1.0, frame_artifact_ref=art, decode_status="decoded",
        clock_source="decoded_pts", calibration_ref=None, estimated=False, estimation_reason=None, boundary_eligible=True,
    )
    obs = Observation(
        observation_id="obs_round1_prose",
        investigation_id="inv_r1",
        tenant_id=t_a,
        user_id=u_a1,
        observation_type="visual",
        tool_invocation_id="call_r1_1",
        source_id="vid_r1",
        content_hash="d" * 64,
        timebase_id="tb_r1",
        window=Window(t_start=1.0, t_end=3.0, timebase_id="tb_r1", timebase_version="v1"),
        timestamps=[ObservedInstant(t=1.0, frame_no=10, observation_id="obs_round1_prose", source_frame=sf)],
        roi=ROI(kind="full_frame", coordinate_space="not_applicable"),
        modality="visual",
        method=MethodRef(
            capability_id="inspect_video_window",
            capability_version="1",
            provider_id="mock",
            provider_version="1",
            parameters_hash="0123456789abcdef",
        ),
        raw_artifact_refs=[art],
        payload=ObservationPayload(
            summary=Reason(code="ok", text=LocalizedText(zh="第1轮发现", en="Round 1 finding")),
            fields={"tool": "dense_frames", "observation": "Detailed silver hatchback stopped in emergency lane at 1.4s"},
        ),
        validity=ObservationValidity(state="valid"),
        semantic_status="succeeded",
        created_at=now,
    )
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO investigations (investigation_id, tenant_id, user_id, video_id, status, created_at, updated_at)"
            " VALUES (?,?,?,?,?,?,?)",
            ("inv_r1", t_a, u_a1, "vid_r1", "active", now.isoformat(), now.isoformat()),
        )
        cur.execute(
            "INSERT INTO investigations (investigation_id, tenant_id, user_id, video_id, status, created_at, updated_at)"
            " VALUES (?,?,?,?,?,?,?)",
            ("inv_other", t_a, u_a1, "vid_r1", "active", now.isoformat(), now.isoformat()),
        )
    ev_store = EvidenceGraphStore(db, tenant_id=t_a, user_id=u_a1)
    graph_r1 = EvidenceGraph(
        evidence_graph_id="evg_r1",
        investigation_id="inv_r1",
        tenant_id=t_a,
        user_id=u_a1,
        revision=1,
        as_of=now,
        status="active",
        policy_version="043.claim-policy@1",
        observations=[obs],
    )
    ev_store.save_graph(graph_r1)

    def _adapter_for(tenant_id: str, user_id: str, inv_id: str) -> SessionRuntimeAdapter:
        settings = PlatformSettings(var_dir=str(tmp_path / "var"))
        harness = HarnessRuntime(settings)
        inv = ToolInvocationWrapper(
            db=db,
            tenant_id=tenant_id,
            user_id=user_id,
            investigation_id=inv_id,
            trace_id=f"trc_{inv_id}_{user_id}",
            run_id=f"run_{inv_id}_{user_id}",
            turn_id=f"turn_{inv_id}",
            tools=[],
            config_hash="cfg_test",
            ledger=BudgetLedger(inv_id, as_of=now.isoformat()),
        )
        ws = _make_minimal_ws(inv_id=inv_id, tenant_id=tenant_id, user_id=user_id, source_id="vid_r1", now=now)
        return SessionRuntimeAdapter(harness, invocations=inv, working_set=ws)

    # Round 2 same owner + same investigation -> empty _c0_observations recalls from DB
    same_owner = _adapter_for(t_a, u_a1, "inv_r1")
    assert "obs_round1_prose" not in same_owner._c0_observations
    fn_ok = same_owner._make_recall_tool()._func
    hit = json.loads(fn_ok("obs_round1_prose"))
    assert hit["found"] is True and hit["recalled_from"] == "db"
    assert "silver hatchback" in hit["observation"]

    # Same user, different investigation -> uniform observation_not_found
    wrong_inv = json.loads(_adapter_for(t_a, u_a1, "inv_other")._make_recall_tool()._func("obs_round1_prose"))
    assert wrong_inv["found"] is False and wrong_inv["error"] == "observation_not_found"

    # Different user in same tenant -> uniform observation_not_found
    wrong_user = json.loads(_adapter_for(t_a, u_a2, "inv_r1")._make_recall_tool()._func("obs_round1_prose"))
    assert wrong_user["found"] is False and wrong_user["error"] == "observation_not_found"

    # Different tenant -> uniform observation_not_found
    wrong_tenant = json.loads(_adapter_for(t_b, u_b1, "inv_r1")._make_recall_tool()._func("obs_round1_prose"))
    assert wrong_tenant["found"] is False and wrong_tenant["error"] == "observation_not_found"
    assert set(wrong_inv.keys()) == set(wrong_user.keys()) == set(wrong_tenant.keys())


def test_storage_archive_dedup_quota_and_ttl(tmp_path) -> None:
    from datetime import timedelta
    from panoptes.agent.session.storage_archive import (
        archive_evidence_keyframe,
        load_archived_keyframe,
        purge_expired_archives,
    )
    from panoptes.platform import repo
    from panoptes.platform.db import Database

    db = Database(tmp_path / "archive.db")
    t1 = repo.create_tenant(db, "T1")["id"]
    t2 = repo.create_tenant(db, "T2")["id"]
    u1 = repo.create_user(db, tenant_id=t1, username="user1", password="x", storage_quota_bytes=5000)["id"]
    u2 = repo.create_user(db, tenant_id=t2, username="user2", password="x", storage_quota_bytes=5000)["id"]
    var_dir = tmp_path / "var"

    # Unanchored frame is refused
    bad = archive_evidence_keyframe(
        db, var_dir=var_dir, tenant_id=t1, user_id=u1,
        anchor_kind="transient_scan", anchor_id="tmp_1", image_bytes=b"1234",
    )
    assert bad["archived"] is False and bad["error"] == "unanchored_frame_rejected"

    # Anchored bookmark frame is archived
    frame_bytes = b"\xff\xd8\xff\xe0" + (b"A" * 2000)
    res1 = archive_evidence_keyframe(
        db, var_dir=var_dir, tenant_id=t1, user_id=u1,
        anchor_kind="bookmark", anchor_id="bm_1", video_id="vid_1", image_bytes=frame_bytes,
    )
    assert res1["archived"] is True and res1["deduplicated"] is False

    # Same content SHA-256 for same owner deduplicates cleanly without extra quota consumption
    res2 = archive_evidence_keyframe(
        db, var_dir=var_dir, tenant_id=t1, user_id=u1,
        anchor_kind="claim", anchor_id="clm_1", video_id="vid_1", image_bytes=frame_bytes,
    )
    assert res2["archived"] is True and res2["deduplicated"] is True
    assert res2["object_key"] == res1["object_key"]
    assert repo.storage_usage_bytes(db, user_id=u1) == len(frame_bytes)

    # New distinct blob exceeding 5000-byte user quota is rejected BEFORE disk write
    big_bytes = b"\xff\xd8\xff\xe0" + (b"B" * 3500)
    over = archive_evidence_keyframe(
        db, var_dir=var_dir, tenant_id=t1, user_id=u1,
        anchor_kind="pinned_visual_card", anchor_id="obs_1", image_bytes=big_bytes,
    )
    assert over["archived"] is False and over["error"] == "storage_quota_exceeded"
    assert repo.storage_usage_bytes(db, user_id=u1) == len(frame_bytes)

    # Owner read succeeds; cross-tenant read returns None
    assert load_archived_keyframe(db, var_dir=var_dir, tenant_id=t1, user_id=u1, object_key=res1["object_key"]) == frame_bytes
    assert load_archived_keyframe(db, var_dir=var_dir, tenant_id=t2, user_id=u2, object_key=res1["object_key"]) is None

    # TTL cleanup soft-deletes expired records
    purged = purge_expired_archives(db, ttl_days=1, now=datetime.now(UTC) + timedelta(days=5))
    assert purged == 1
    assert load_archived_keyframe(db, var_dir=var_dir, tenant_id=t1, user_id=u1, object_key=res1["object_key"]) is None


def test_mark_moment_and_bookmark_revisit_m3_verify_flow(tmp_path) -> None:
    import json
    import types
    import numpy as np
    import cv2
    from panoptes.agent import agent_runtime
    from panoptes.agent.agent_runtime import _Scope
    from panoptes.platform import repo
    from panoptes.platform.config import PlatformSettings
    from panoptes.platform.db import Database

    var_dir = tmp_path / "var"
    vid_rel = "videos/bm_flow.mp4"
    vid_path = var_dir / vid_rel
    vid_path.parent.mkdir(parents=True, exist_ok=True)
    writer = cv2.VideoWriter(str(vid_path), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (320, 240))
    for i in range(40):
        fr = np.zeros((240, 320, 3), dtype=np.uint8)
        cv2.circle(fr, (40 + i * 5, 120), 18, (255, 255, 255), -1)
        writer.write(fr)
    writer.release()

    db = Database(tmp_path / "bm.db")
    t1 = repo.create_tenant(db, "T1")["id"]
    u1 = repo.create_user(db, tenant_id=t1, username="u1", password="x")["id"]
    repo.create_video(
        db,
        tenant_id=t1,
        user_id=u1,
        video_id="vid_flow",
        name="bm_flow.mp4",
        rel_path=vid_rel,
        size_bytes=vid_path.stat().st_size,
        probe={"duration_s": 4.0, "fps": 10.0, "width": 320, "height": 240, "n_frames": 40},
    )
    now = datetime(2026, 11, 25, tzinfo=UTC)
    ws_box = {"ws": _make_minimal_ws(inv_id="inv_flow", tenant_id=t1, user_id=u1, source_id="vid_flow", now=now)}

    scope = _Scope(
        db=db, tenant_id=t1, user_id=u1, lang="en",
        conversation_id="conv_flow",
        user_text="mark and verify suspect object",
        context={"video_id": "vid_flow"},
        settings=PlatformSettings(var_dir=str(var_dir)),
        session_context=lambda: {"working_set": ws_box["ws"], "bookmarks": ws_box["ws"].bookmarks},
    )
    resolved_model = types.SimpleNamespace(
        base_url="https://mock.local/v1", api_key="k", source="test",
        profile_id="prof_test", fast_model="mock-vlm", strong_model="mock-vlm",
        vision=True,
    )
    orig_invoke = agent_runtime._invoke_vision_frames
    agent_runtime._invoke_vision_frames = lambda *args, **kwargs: (
        types.SimpleNamespace(ok=True, text="Close-up confirms moving white circle at 1.5s.", error="", input_tokens=10, output_tokens=5, attempts=1, truncated=False),
        1,
    )
    try:
        tools = agent_runtime._make_tools(scope, "run_flow", resolved=resolved_model, session_state=True, apply_scoping=False)
        bm_res = json.loads(tools["mark_moment"]._func(
            t_start=1.0, t_end=2.0, note="White object passing", video_id="vid_flow", source_obs_id="obs_scan_seed",
        ))
        assert bm_res["ok"] is True
        bm_id = bm_res["bookmark_id"]
        from panoptes.agent.session.state import VisualBookmark
        ws_box["ws"] = ws_box["ws"].next_revision(bookmarks=(VisualBookmark.model_validate(bm_res["bookmark"]),))

        # Revisit via inspect_video_window(bookmark_id=...)
        rev_res = json.loads(tools["inspect_video_window"]._func(bookmark_id=bm_id, padding_s=0.5))
        assert rev_res["purpose"] == "verify"
        assert rev_res["bookmark_resolved"] is True
        assert rev_res["evidence_edge"]["kind"] == "refines"
        assert rev_res["evidence_edge"]["src"] == "obs_scan_seed"
        assert rev_res["session_state"]["bookmark_ops"][0]["op"] == "resolve"

        # Unknown bookmark_id fails closed
        missing = json.loads(tools["inspect_video_window"]._func(bookmark_id="bm_nonexistent"))
        assert missing["error"] == "bookmark_not_found"
    finally:
        agent_runtime._invoke_vision_frames = orig_invoke


def test_darkroom_verifier_requires_raw_anchor_and_emits_event_and_payload(tmp_path) -> None:
    import json
    import types
    import cv2
    import numpy as np
    from panoptes.agent import agent_runtime
    from panoptes.agent.session.verify import (
        ProducerIdentity,
        ReviewerIdentity,
        verify_claim,
    )
    from panoptes.evidence.graph import Citation
    from panoptes.platform import repo
    from panoptes.platform.config import PlatformSettings
    from panoptes.platform.db import Database

    now = datetime(2026, 11, 25, tzinfo=UTC)
    tb = CodecTimeBase(numerator=1, denominator=1000000)
    art_enh = ArtifactRef(artifact_id="art_dr1", kind="model_input_jpeg", sha256="e" * 64)
    sf = SourceFrameLocator(
        source_id="vid_dr", stream_index=0, timebase_id="tb_dr", timebase_version="v1",
        presentation_index=5, pts_ticks=500000, codec_time_base=tb, source_start_pts_ticks=0,
        pts_time_s=0.5, normalized_t_s=0.5, frame_artifact_ref=art_enh, decode_status="decoded",
        clock_source="decoded_pts", calibration_ref=None, estimated=False, estimation_reason=None, boundary_eligible=True,
    )
    win = Window(t_start=0.0, t_end=2.0, timebase_id="tb_dr", timebase_version="v1")
    claim = Claim(
        claim_id="clm_dr_1",
        claim_key="clk_dr_1",
        revision=1,
        as_of=now,
        recorded_at=now,
        claim_type="temporal_localization",
        status="suspected",
        lifecycle_state="active",
        body_eligible=False,
        statement=LocalizedText(zh="画面局部可见标识", en="Local sign visible"),
        scope=Scope(
            source_ids=["vid_dr"],
            windows=[win],
            rois=[ROI(kind="full_frame", coordinate_space="not_applicable")],
        ),
        question_ids=["q_1"],
        evidence_ids=["obs_dr_1"],
        citation_ids=["cit_dr_1"],
        evidence_policy=ClaimPolicy(
            claim_type="temporal_localization",
            policy_ref="043.claim-policy@1",
            measurement_requirement="not_applicable",
            measurement_not_applicable_reason=Reason(
                code="not_needed", text=LocalizedText(zh="免测", en="n/a"),
            ),
            negative_assessment_ref=None,
            triplet_required=False,
        ),
        correction=None,
    )
    citation = Citation.model_validate({
        "citation_id": "cit_dr_1",
        "claim_id": "clm_dr_1",
        "evidence_refs": [{"kind": "observation", "id": "obs_dr_1"}],
        "locators": [{
            "source_id": "vid_dr",
            "window": win.model_dump(mode="json"),
            "frame_refs": [{
                "t": 0.5,
                "frame_no": 5,
                "source_frame": sf.model_dump(mode="json"),
            }],
            "roi": {"kind": "full_frame", "coordinate_space": "not_applicable"},
            "artifact_ref": None,
            "access_state": "not_checked",
        }],
        "content_support": "not_checked",
        "verification_ids": [],
    })
    citation_result = {
        "citation_id": "cit_dr_1",
        "claim_id": "clm_dr_1",
        "accessible": True,
        "status": "accessible",
        "http_status": 200,
        "violation_codes": [],
        "resolved_locators": [],
        "media_hashes": {"vid_dr": "a" * 64},
        "content_support": "not_checked",
        "error_code": None,
    }
    producer = ProducerIdentity(
        provider_id="prv_prod", model_id="mock-prod", prompt_id="p1", context_hash="f" * 64, method_id="inspect@1",
    )
    reviewer = ReviewerIdentity(
        kind="model", reviewer_id="rev_1", provider_id="prv_rev", model_id="mock-rev",
        prompt_id="r1", context_hash="0" * 64, method_id="independent_v1", basis="different_model",
    )

    class _MapResolver:
        def __init__(self, payload: dict) -> None:
            self._payload = payload

        def read_evidence(self, *, tenant_id: str, user_id: str, evidence_id: str):
            return {
                "evidence_id": evidence_id,
                "tenant_id": tenant_id,
                "user_id": user_id,
                "source_id": "vid_dr",
                "media_content_sha256": "a" * 64,
                "artifact_ref": art_enh.model_dump(mode="json"),
                "timestamps": [0.5],
                "read_status": "ok",
                "content": self._payload,
            }

    # 1. Missing raw_frames anchor on physical_visual_aid MUST fail formal with missing_raw_native_anchor
    res_missing = verify_claim(
        claim,
        tenant_id="t1",
        user_id="u1",
        evidence_resolver=_MapResolver({
            "evidence_role": "physical_visual_aid",
            "frames": ["ENH_ONLY_B64"],
            "enhanced_frames": ["ENH_ONLY_B64"],
            "source_frames": [sf.model_dump(mode="json")],
        }),
        producer=producer,
        reviewer=reviewer,
        judge=lambda _ctx: None,
        citations=[citation],
        citation_results=[citation_result],
        checked_at=now,
    )
    assert any(item.code == "missing_raw_native_anchor" for item in res_missing.reopens)

    # 2. Valid raw_frames + enhanced_frames -> judge receives ONLY raw_frames in reads[0].content["frames"]
    captured_judge_ctx: list[dict] = []

    def _judge(ctx: dict) -> dict:
        captured_judge_ctx.append(ctx)
        return {
            "aspects": {
                item["aspect"]: {"content": "supported", "reasoning": "supported"}
                for item in ctx["aspects"]
            },
            "resolution": {"content": "supported", "reasoning": "supported"},
            "reason": {"zh": "ok", "en": "ok"},
        }

    res_ok = verify_claim(
        claim,
        tenant_id="t1",
        user_id="u1",
        evidence_resolver=_MapResolver({
            "evidence_role": "physical_visual_aid",
            "frames": ["PAIR_PANEL_B64"],
            "raw_frames": ["RAW_NATIVE_B64"],
            "enhanced_frames": ["ENH_ONLY_B64"],
            "source_frames": [sf.model_dump(mode="json")],
        }),
        producer=producer,
        reviewer=reviewer,
        judge=_judge,
        citations=[citation],
        citation_results=[citation_result],
        aspect_questions={"occurrence": "q_1"},
        checked_at=now,
    )
    assert res_ok.evaluation.formal.verdict == "supported"
    assert captured_judge_ctx
    judge_content = captured_judge_ctx[0]["reads"][0].content
    assert judge_content["frames"] == ["RAW_NATIVE_B64"]
    assert "enhanced_frames" not in judge_content

    # 3. Runtime inspect_video_window(mode="zoom", enhance="physical") emits darkroom_enhanced + review_payload
    var_dir = tmp_path / "var"
    (var_dir / "uploads").mkdir(parents=True, exist_ok=True)
    vid_rel = "uploads/dr_int.mp4"
    vid_path = var_dir / vid_rel
    writer = cv2.VideoWriter(str(vid_path), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (160, 120))
    for _ in range(15):
        img = np.full((120, 160, 3), 40, dtype=np.uint8)
        cv2.rectangle(img, (40, 40), (90, 90), (230, 230, 230), -1)
        writer.write(img)
    writer.release()

    db = Database(tmp_path / "dr_int.db")
    t1 = repo.create_tenant(db, "T1")["id"]
    u1 = repo.create_user(db, tenant_id=t1, username="u1", password="x")["id"]
    repo.create_video(
        db, tenant_id=t1, user_id=u1, video_id="vid_dr_int", name="dr_int.mp4", rel_path=vid_rel,
        size_bytes=vid_path.stat().st_size, probe={"duration_s": 1.5, "fps": 10.0, "width": 160, "height": 120, "n_frames": 15},
    )
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO agent_runs (id, tenant_id, user_id, conversation_id, role, engine_path, status, started_at)"
            " VALUES (?,?,?,?,?,?,?,?)",
            ("run_dr_int", t1, u1, "conv_dr_int", "assistant", "agent", "running", now.isoformat()),
        )
    scope = agent_runtime._Scope(
        db=db, tenant_id=t1, user_id=u1, lang="en",
        conversation_id="conv_dr_int", user_text="zoom and enhance",
        context={"video_id": "vid_dr_int"},
        settings=PlatformSettings(var_dir=str(var_dir)),
    )
    resolved_model = types.SimpleNamespace(
        base_url="https://mock.local/v1", api_key="k", source="test",
        profile_id="prof_test", fast_model="mock-vlm", strong_model="mock-vlm", vision=True,
    )
    orig_invoke = agent_runtime._invoke_vision_frames
    agent_runtime._invoke_vision_frames = lambda *args, **kwargs: (
        types.SimpleNamespace(ok=True, text="RAW vs ENHANCED shows clean edge.", error="", input_tokens=10, output_tokens=5, attempts=1, truncated=False),
        1,
    )
    try:
        tools = agent_runtime._make_tools(scope, "run_dr_int", resolved=resolved_model, session_state=True, apply_scoping=False)
        z_out = json.loads(tools["inspect_video_window"]._func(
            tool="zoom", start_s=0.1, end_s=1.0, roi=[30, 30, 80, 80],
            coordinate_space="pixel_xywh", enhance="physical",
        ))
        assert z_out["tool"] == "zoom"
        ev_rows = db.query("SELECT type, payload_json FROM agent_run_events WHERE run_id = ?", ("run_dr_int",))
        assert any(
            r["type"] == "darkroom_enhanced"
            or json.loads(r["payload_json"]).get("event_type") == "darkroom_enhanced"
            for r in ev_rows
        )
        assert scope.review_payloads
        last_rp = next(reversed(scope.review_payloads.values()))
        assert last_rp.get("raw_frames") and last_rp.get("enhanced_frames")
        assert last_rp.get("evidence_role") == "physical_visual_aid"
    finally:
        agent_runtime._invoke_vision_frames = orig_invoke


