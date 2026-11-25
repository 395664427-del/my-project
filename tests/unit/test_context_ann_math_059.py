"""Unit tests for Spec 059 US4 & US5 (T022 & T028):
- L0 SSIM static change channel, acoustic energy bursts & three-state audio availability
- Catalog autobuild RESUME_LEADER + distributed lock, SubagentRail non-geometric sharded leases
- segment_context mount/unmount real prompt removal + <=128K active target without cumulative cap
- Dual-backend ANN (>25,000 vectors untruncated, strict tenant+user isolation)
- Unknown clock alpha_cc_prime=0.0, split-screen & OSD clock extraction
"""
from __future__ import annotations

from datetime import UTC, datetime
import json
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np


def test_l0_static_ssim_abandoned_object_and_acoustic_three_state(tmp_path: Path) -> None:
    from panoptes.agent import eyes
    from panoptes.catalog.stages import AUDIO_AVAILABILITY_STATES, annotate_audio_availability
    from panoptes.signals.frame_diff import (
        acoustic_energy_spikes,
        ssim_frame_distance,
        static_background_change_channel,
    )

    # 1. SSIM static change channel catches persistent appearance relative to baseline B_0
    frames = np.full((10, 64, 64), 40.0, dtype=np.float32)
    frames[5:, 20:44, 20:44] = 220.0  # Static bright parcel left in frame
    res = static_background_change_channel(
        frames, timestamps=[float(i) for i in range(10)], delta_t_steps=3, top_n=4,
    )
    assert len(res["bg_diff_series"]) == 10
    assert res["static_change_scores"][0] < 0.05
    assert res["static_change_scores"][6] > 0.25
    assert ssim_frame_distance(frames[0], frames[0]) == 0.0
    assert any(c["signal_kind"] == "static_object_change" for c in res["static_candidate_windows"])

    # 2. Acoustic spike detection on 16kHz signal with sudden impulse at 1.5s
    sr = 16000
    wav = np.full(sr * 3, 0.002, dtype=np.float32)
    wav[int(1.4 * sr): int(1.6 * sr)] = 0.85
    spikes = acoustic_energy_spikes(wav, sample_rate=sr, window_s=0.25)
    assert spikes and 1.2 <= spikes[0]["t_s"] <= 1.8 and spikes[0]["signal_kind"] == "acoustic_spike"

    # 3. Audio three-state metadata enforcement
    assert AUDIO_AVAILABILITY_STATES == ("audio_present", "audio_absent", "asr_unavailable")
    assert annotate_audio_availability({}, has_audio=False, asr_available=False)["audio_state"] == "audio_absent"
    assert annotate_audio_availability({}, has_audio=True, asr_available=False)["audio_state"] == "asr_unavailable"
    assert annotate_audio_availability({}, has_audio=True, asr_available=True)["audio_state"] == "audio_present"

    # 4. Real tool_motion_map emits audio_state and static_change_candidates on silent video
    vid = tmp_path / "static_bag.mp4"
    writer = cv2.VideoWriter(str(vid), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (160, 96))
    for i in range(30):
        img = np.full((96, 160, 3), 30, dtype=np.uint8)
        if i >= 15:
            cv2.rectangle(img, (60, 35), (105, 75), (240, 240, 240), -1)
        writer.write(img)
    writer.release()
    ev = eyes.tool_motion_map(vid, eyes.Doubt(kind="what", t_start=0.0, t_end=3.0))
    assert (not ev.unavailable) and ev.tool == "motion_map"
    assert ev.meta.get("curve")
    assert ev.meta["audio_state"] == "audio_absent"
    assert isinstance(ev.meta["static_change_candidates"], list)


def test_catalog_autobuild_leader_lock_and_subagent_rail_non_geometric_shards() -> None:
    from panoptes.agent.harness.rails.subagent_rail import SubagentRail
    from panoptes.catalog.long_video import schedule_catalog_autobuild
    from panoptes.platform.config import PlatformSettings

    disabled = schedule_catalog_autobuild(
        video_id="vid_c1",
        settings=PlatformSettings(catalog_auto_build=False, resume_leader=True),
    )
    assert disabled["scheduled"] is False and disabled["skipped_reason"] == "catalog_auto_build_disabled"

    non_leader = schedule_catalog_autobuild(
        video_id="vid_c1",
        settings=PlatformSettings(catalog_auto_build=True, resume_leader=False),
    )
    assert non_leader["scheduled"] is False and non_leader["skipped_reason"] == "not_resume_leader"

    locked = schedule_catalog_autobuild(
        video_id="vid_c1",
        settings=PlatformSettings(catalog_auto_build=True, resume_leader=True),
        distributed_lock_fn=lambda _key: False,
    )
    assert locked["scheduled"] is False and locked["skipped_reason"] == "distributed_lock_held"

    released: list[str] = []
    ran = schedule_catalog_autobuild(
        video_id="vid_c1",
        settings=PlatformSettings(catalog_auto_build=True, resume_leader=True),
        distributed_lock_fn=lambda _key: True,
        release_lock_fn=lambda key: released.append(key),
        build_runner=lambda: {"compiled": True},
        run_async=False,
    )
    assert ran["scheduled"] is True and ran["result"]["compiled"] is True
    assert released == ["catalog_build:vid_c1"]

    # SubagentRail equal & weighted shard partitioning (no 0.5^k geometric collapse)
    rail = SubagentRail(
        parent_investigation_id="inv_s1",
        parent_run_id="run_s1",
        tenant_id="t1",
        user_id="u1",
        authorized_source_ids=["cam_1", "cam_2", "cam_3", "cam_4"],
    )
    leases = rail.allocate_shard_leases(
        source_shards=[["cam_1"], ["cam_2"], ["cam_3"], ["cam_4"]],
        parent_remaining_budget={"max_model_calls": 40, "max_wall_s": 400.0, "max_input_tokens": 100_000},
    )
    assert len(leases) == 4
    assert [lease["budget_fraction"] for lease in leases] == [0.25, 0.25, 0.25, 0.25]
    assert [lease["allocated_budget"]["max_model_calls"] for lease in leases] == [10, 10, 10, 10]
    assert all(lease["quota_mode"] == "weighted_shard" for lease in leases)


def test_segment_context_mount_unmount_prompt_removal_and_128k_target(tmp_path: Path) -> None:
    from openjiuwen.core.foundation.llm import UserMessage
    from panoptes.agent.agent_runtime import _Scope, _make_tools, _select_active_tool_names
    from panoptes.agent.harness.specs import TOOL_SPECS
    from panoptes.agent.harness.visual_working_memory import (
        SOFT_ACTIVE_CONTEXT_TARGET_TOKENS,
        VisualWorkingMemoryProcessor,
    )
    from panoptes.agent.session.runtime import _PARALLEL_READ_TOOLS
    from panoptes.platform.config import PlatformSettings
    from panoptes.platform.db import Database
    import types

    assert SOFT_ACTIVE_CONTEXT_TARGET_TOKENS == 128_000
    assert "segment_context" in TOOL_SPECS
    assert "segment_context" not in _PARALLEL_READ_TOOLS

    proc = VisualWorkingMemoryProcessor(investigation_id="inv_seg1", token_budget_target=128_000)
    proc.mount_segment(
        segment_id="seg_alpha", source_id="vid_long", t_start=0.0, t_end=60.0,
        summary_text="UNIQUE_SEG_ALPHA_TOKEN pedestrian waiting at platform",
    )
    proc.mount_segment(
        segment_id="seg_beta", source_id="vid_long", t_start=60.0, t_end=120.0,
        summary_text="UNIQUE_SEG_BETA_TOKEN train enters frame",
    )
    ctx_win = SimpleNamespace(system_messages=[], context_messages=[])
    r1 = proc.apply_to_context_window(ctx_win, lang="en")
    joined1 = "\n".join(str(m.content) for m in ctx_win.context_messages)
    assert "UNIQUE_SEG_ALPHA_TOKEN" in joined1 and "UNIQUE_SEG_BETA_TOKEN" in joined1
    assert set(r1["mounted_segment_ids"]) == {"seg_alpha", "seg_beta"}

    # Unmounting seg_alpha MUST physically strip it from subsequent model messages
    unm = proc.unmount_segment(segment_id="seg_alpha")
    assert unm["state"] == "unmounted" and unm["was_mounted"] is True
    r2 = proc.apply_to_context_window(ctx_win, lang="en")
    joined2 = "\n".join(str(m.content) for m in ctx_win.context_messages)
    assert "UNIQUE_SEG_ALPHA_TOKEN" not in joined2
    assert "UNIQUE_SEG_BETA_TOKEN" in joined2
    assert r2["mounted_segment_ids"] == ["seg_beta"]

    # Active prompt pressure >256K auto-unmounts oldest segments without cumulative cutoff
    big_msg = UserMessage(content="W" * 1_100_000)
    ctx_big = SimpleNamespace(system_messages=[], context_messages=[big_msg])
    r3 = proc.apply_to_context_window(ctx_big, lang="en")
    assert "seg_beta" in r3["unmounted_segment_ids"]

    # Conditional tool swap keeps single-video base set <= 15 when segment_context activates
    from panoptes.platform import repo as plat_repo

    var_dir = tmp_path / "var"
    var_dir.mkdir(parents=True, exist_ok=True)
    media_rel = "uploads/vid_long.mp4"
    (var_dir / "uploads").mkdir(parents=True, exist_ok=True)
    (var_dir / media_rel).write_bytes(b"\x00" * 64)
    db = Database(tmp_path / "seg.db")
    t1 = plat_repo.create_tenant(db, "T_seg")["id"]
    u1 = plat_repo.create_user(db, tenant_id=t1, username="u_seg", password="x")["id"]
    vid_row = plat_repo.create_video(
        db, tenant_id=t1, user_id=u1, name="vid_long.mp4", rel_path=media_rel,
        size_bytes=64, probe={"duration_s": 1800.0, "fps": 10.0, "width": 320, "height": 240, "n_frames": 18000},
    )
    scope = _Scope(
        db=db, tenant_id=t1, user_id=u1, lang="en",
        conversation_id="conv_seg",
        user_text="analyze full 30 minute video segments",
        context={"video_id": vid_row["id"], "video_ids": [vid_row["id"]], "video_duration_s": 1800.0, "macro_spine": {"segments": [1]}},
        settings=PlatformSettings(var_dir=str(var_dir)),
        session_context=lambda: {"memory_processor": proc},
    )
    resolved = types.SimpleNamespace(
        base_url="https://mock.local/v1", api_key="k", source="test",
        profile_id="prof_test", fast_model="mock-vlm", strong_model="mock-vlm", vision=True,
    )
    tools = _make_tools(scope, "run_seg", resolved=resolved, session_state=True, apply_scoping=False)
    active = _select_active_tool_names(scope, tools)
    assert "segment_context" in active
    assert "scan_video_segments" in active
    assert len(active) <= 15
    assert "segment_context" in tools
    out_m = json.loads(tools["segment_context"]._func(action="mount", segment_id="seg_gamma", start_s=120.0, end_s=180.0, text="gamma event"))
    assert out_m["ok"] is True and out_m["cumulative_token_cutoff"] is False
    out_u = json.loads(tools["segment_context"]._func(action="unmount", segment_id="seg_gamma"))
    assert out_u["ok"] is True and out_u["trace_preserved"] is True and out_u["db_preserved"] is True


def test_dual_backend_ann_no_20k_truncation_and_tenant_isolation(tmp_path: Path) -> None:
    from panoptes.platform import repo as plat_repo
    from panoptes.platform.config import PlatformSettings
    from panoptes.platform.db import Database
    from panoptes.retrieval import repo as ret_repo
    from panoptes.retrieval.vector_backend import resolve_ann_backend, score_visual_candidates

    db = Database(tmp_path / "ann25k.db")
    t1 = plat_repo.create_tenant(db, "T1")["id"]
    t2 = plat_repo.create_tenant(db, "T2")["id"]
    u1 = plat_repo.create_user(db, tenant_id=t1, username="u1", password="x")["id"]
    u2 = plat_repo.create_user(db, tenant_id=t2, username="u2", password="x")["id"]

    profile = ret_repo.ensure_profile(db, {"id": "prof_ann_test", "model_id": "test", "dimension": 4, "semantic": True})
    gen1 = ret_repo.ensure_generation(db, tenant_id=t1, user_id=u1, profile_id=profile["id"])
    gen2 = ret_repo.ensure_generation(db, tenant_id=t2, user_id=u2, profile_id=profile["id"])
    # Activate generations for both owners
    with db.tx() as cur:
        cur.execute("UPDATE index_generations SET status = 'active' WHERE id IN (?, ?)", (gen1["id"], gen2["id"]))

    total_rows = 25_050
    target_idx = 24_800  # Strictly past legacy 20,000 scan_limit!
    now_s = datetime.now(UTC).isoformat()
    with db.tx() as cur:
        # Insert 25,050 owner-1 records + vectors cleanly in SQLite transaction
        rec_sql = (
            "INSERT INTO index_records ("
            " generation_id, tenant_id, user_id, video_id, task_id, event_id, report_id, source_id,"
            " content_type, source_type, doc_group_id, scenario_pack, language, title_zh, title_en,"
            " snippet_zh, snippet_en, text_norm, t_start, t_end, thumb_key, camera_id, site_id,"
            " geo_json, confidence, status, attributes_json, evidence_json, created_at, updated_at, segment_id"
            ") VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)"
        )
        vec_sql = "INSERT INTO index_vectors (record_id, profile_id, vector_json, created_at) VALUES (?,?,?,?)"
        rec_ids_t1: list[int] = []
        for idx in range(total_rows):
            cur.execute(
                rec_sql,
                (
                    gen1["id"], t1, u1, f"vid_{idx % 50}", "", "", "", f"src_{idx}",
                    "frame", "ingest", f"dg_{idx}", "", "en", "", "", "", "", "",
                    float(idx), float(idx + 1), "", "", "", "{}", 1.0, "active", "{}", "{}", now_s, now_s, "",
                ),
            )
            rec_ids_t1.append(int(cur.lastrowid))
        vec_rows = []
        for pos, rid in enumerate(rec_ids_t1):
            vec = [1.0, 0.0, 0.0, 0.0] if pos == target_idx else [0.0, 1.0, 0.0, 0.0]
            vec_rows.append((rid, profile["id"], json.dumps(vec), now_s))
        cur.executemany(vec_sql, vec_rows)

        # Foreign tenant record with exact match vector [1,0,0,0] must NEVER appear in t1 search
        cur.execute(
            rec_sql,
            (
                gen2["id"], t2, u2, "vid_foreign", "", "", "", "src_foreign",
                "frame", "ingest", "dg_foreign", "", "en", "", "", "", "", "",
                1.0, 2.0, "", "", "", "{}", 1.0, "active", "{}", "{}", now_s, now_s, "",
            ),
        )
        foreign_id = int(cur.lastrowid)
        cur.execute(vec_sql, (foreign_id, profile["id"], json.dumps([1.0, 0.0, 0.0, 0.0]), now_s))

    settings = PlatformSettings(ann_backend="auto", retrieval_visual_scan_limit=20000)
    scored, evaluated, below, backend = score_visual_candidates(
        db,
        settings=settings,
        profile_id=profile["id"],
        tenant_id=t1,
        user_id=u1,
        filters={"content_types": ["frame"]},
        qvectors=[[1.0, 0.0, 0.0, 0.0]],
        weak_threshold=0.8,
        batch_size=4096,
    )
    assert evaluated == total_rows  # No 20,000 cap!
    assert below == total_rows - 1
    assert len(scored) == 1
    assert scored[0]["row"]["source_id"] == f"src_{target_idx}"
    assert scored[0]["row"]["tenant_id"] == t1
    assert backend in {"faiss", "linear"}

    # PG pgvector detection
    fake_pg = SimpleNamespace(
        dialect="postgresql",
        one=lambda sql: {"ok": 1} if "pg_extension" in sql else None,
    )
    assert resolve_ann_backend(fake_pg, settings=settings) == "pgvector"


def test_unknown_clock_forces_alpha_zero_and_split_screen_osd() -> None:
    from panoptes.agent.eyes import detect_split_screen, extract_osd_clock_meta, parse_osd_clock_strings
    from panoptes.agent.loop.camera_topology import cross_camera_kernel_alpha

    assert cross_camera_kernel_alpha(alignment="unknown", dt_s=0.0) == 0.0
    assert cross_camera_kernel_alpha(alignment="measured", dt_s=0.0) > 0.0

    # Synthetic 2x2 quad-split frame with dark center crossbars
    quad = np.full((120, 160, 3), 160, dtype=np.uint8)
    quad[58:62, :, :] = 0
    quad[:, 78:82, :] = 0
    split_res = detect_split_screen([quad, quad])
    assert split_res["is_split_screen"] is True and split_res["layout"] == "2x2" and split_res["pane_count"] == 4

    # High-contrast top-left OSD region + parsed wall clock string
    osd_frame = np.full((120, 160, 3), 30, dtype=np.uint8)
    cv2.rectangle(osd_frame, (4, 4), (60, 14), (255, 255, 255), -1)
    osd_meta = extract_osd_clock_meta([osd_frame], ocr_texts=["CAM-02 2026-11-25 14:22:08 REC"])
    assert "top_left" in osd_meta["osd_candidate_zones"]
    assert osd_meta["osd_clocks"] == [{"wall_clock_text": "2026-11-25 14:22:08", "source": "osd_banner"}]
    assert parse_osd_clock_strings(["OSD 08:15:30"])[0]["wall_clock_text"] == "08:15:30"


def test_cusum_bocpd_partitioned_matroid_and_p1_control_windows() -> None:
    from panoptes.signals.frame_diff import (
        cusum_and_bocpd_changepoints,
        inject_control_windows,
        partitioned_matroid_select,
    )

    # Flat low baseline then abrupt sustained shift at idx=12
    scores = [0.02] * 12 + [0.42] * 8
    times = [float(i) for i in range(20)]
    cp = cusum_and_bocpd_changepoints(scores, times)
    assert cp["signal_kind"] == "cusum_bocpd"
    assert len(cp["changepoint_probabilities"]) == 20
    assert any(11 <= idx <= 14 for idx in cp["changepoint_indices"])
    assert max(cp["changepoint_probabilities"][11:15]) >= 0.3

    # Partitioned matroid guarantees front/middle/back quota floor even if front dominates score
    cands = [
        {"t_start": 1.0, "t_end": 3.0, "peak_t": 2.0, "peak_score": 0.99},
        {"t_start": 4.0, "t_end": 6.0, "peak_t": 5.0, "peak_score": 0.98},
        {"t_start": 7.0, "t_end": 9.0, "peak_t": 8.0, "peak_score": 0.97},
        {"t_start": 15.0, "t_end": 17.0, "peak_t": 16.0, "peak_score": 0.40},  # middle
        {"t_start": 25.0, "t_end": 27.0, "peak_t": 26.0, "peak_score": 0.35},  # back
    ]
    sel = partitioned_matroid_select(cands, t_start=0.0, t_end=30.0, total_budget=4, min_per_bucket=1)
    parts = {item["temporal_partition"] for item in sel}
    assert parts == {"front", "middle", "back"}
    assert len(sel) == 4

    ctrls = inject_control_windows(
        sel, t_start=0.0, t_end=30.0, samples=[{"t": t, "score": s} for t, s in zip(times, scores, strict=True)],
    )
    hits = [c for c in ctrls if c["control_kind"] == "positive_control"]
    misses = [c for c in ctrls if c["control_kind"] == "negative_control"]
    assert len(hits) == 1 and len(misses) >= 1
    assert all(c["control_window"] is True for c in ctrls)


def test_belief_map_eig_sprt_coverage_guard_and_reentry_entropy_reset() -> None:
    from panoptes.agent.harness.belief_math import (
        BeliefMap,
        binary_entropy_bits,
        compute_eig_per_token,
        correlation_adjusted_sprt,
    )
    from panoptes.agent.harness.rails.planning_rail import TaskPlanningRail
    from panoptes.agent.harness.visual_working_memory import VisualWorkingMemoryProcessor

    bmap = BeliefMap(default_prior=0.5)
    bmap.ensure_cell("c_p1", camera_id="cam_a", t_start=10.0, t_end=14.0, hypothesis_id="hyp_1")
    bmap.ensure_cell("c_p2", camera_id="cam_a", t_start=12.0, t_end=16.0, hypothesis_id="hyp_1")
    bmap.ensure_cell("c_other_cam", camera_id="cam_b", t_start=10.0, t_end=14.0, hypothesis_id="hyp_1")

    upd = bmap.update_cell("c_p1", likelihood_ratio=8.0, correlation_rho=0.25, alignment="unknown")
    assert bmap.cells["c_p1"].posterior_p > 0.7
    # Same-camera neighbor spreads smoothly; unknown-clock other camera stays isolated at 0.5 prior!
    assert bmap.cells["c_p2"].posterior_p > 0.5
    assert bmap.cells["c_other_cam"].posterior_p == 0.5
    assert upd["provisional"] is True

    # EIG/token prioritizes uncertain informative window over extreme high-confidence window
    eig_list = compute_eig_per_token([
        {"t_start": 0.0, "t_end": 5.0, "prior_p": 0.50, "peak_score": 0.8},
        {"t_start": 5.0, "t_end": 10.0, "prior_p": 0.94, "peak_score": 0.1},
    ])
    assert eig_list[0]["t_start"] == 0.0
    assert all(item["provisional"] is True for item in eig_list)

    # Correlation-adjusted SPRT never allows early stop while CoverageCube still has gaps
    sprt_incomplete = correlation_adjusted_sprt(
        log_likelihood_ratio=10.0, n_effective_samples=4.0, rho_corr=0.4, coverage_complete=False,
    )
    assert sprt_incomplete["raw_decision"] == "accept_h1"
    assert sprt_incomplete["allow_early_stop"] is False
    assert sprt_incomplete["blocked_by_coverage"] is True
    assert sprt_incomplete["provisional"] is True

    sprt_complete = correlation_adjusted_sprt(
        log_likelihood_ratio=10.0, n_effective_samples=4.0, rho_corr=0.4, coverage_complete=True,
    )
    assert sprt_complete["allow_early_stop"] is True

    # Retracted hypothesis / claim during WorkingSet sync resets BeliefMap entropy back to 1.0 bit
    vwm = VisualWorkingMemoryProcessor(investigation_id="inv_belief", belief_map=bmap)
    ws_mock = SimpleNamespace(
        revision=3,
        invalidations=[],
        hypothesis_set=SimpleNamespace(hypotheses=[
            SimpleNamespace(hypothesis_id="hyp_1", status="withdrawn", statement=SimpleNamespace(zh="w", en="w")),
        ]),
        claim_ledger=SimpleNamespace(claims=[]),
        question_graph=SimpleNamespace(questions=[]),
        coverage_cube={"partitions": {"sampled": [{"source_id": "cam_a", "t_start": 0.0, "t_end": 20.0}], "inspected": [], "failed": []}},
        entity_registry=SimpleNamespace(tracklets=[], entities=[]),
        bookmarks=(),
    )
    vwm.sync_working_set(ws_mock)
    assert bmap.cells["c_p1"].posterior_p == 0.5
    assert bmap.cells["c_p1"].entropy_bits == round(binary_entropy_bits(0.5), 6)
    assert bmap.reset_events and bmap.reset_events[-1]["ref_id"] == "hyp_1"

    rail = TaskPlanningRail(
        working_set_provider=lambda: ws_mock,
        lang="en",
        belief_map=bmap,
        eig_hints_enabled=True,
    )
    pkt = rail.build_hint_packet(ws_mock)
    rendered = rail.render_prompt_section(pkt)
    assert rail.last_eig_hints["enabled"] is True
    assert "provisional" in rendered and "EIG/token" in rendered

    rail_off = TaskPlanningRail(
        working_set_provider=lambda: ws_mock,
        lang="en",
        belief_map=bmap,
        eig_hints_enabled=False,
    )
    rendered_off = rail_off.render_prompt_section(rail_off.build_hint_packet(ws_mock))
    assert "EIG/token" not in rendered_off


def test_local_resource_pool_lpt_prefix_batching_and_work_stealing() -> None:
    import time
    from panoptes.agent.harness.local_scheduler import (
        LocalCVJob,
        LocalResourcePool,
        schedule_lpt_same_prefix,
    )

    jobs = [
        LocalCVJob("j_short_b", "vid_short.mp4", 0.0, 2.0, 1.0),
        LocalCVJob("j_long_2", "vid_long.mp4", 10.0, 20.0, 5.0),
        LocalCVJob("j_long_1", "vid_long.mp4", 0.0, 10.0, 5.0),
        LocalCVJob("j_med_1", "vid_med.mp4", 0.0, 6.0, 3.0),
    ]
    ordered = schedule_lpt_same_prefix(jobs)
    # Longest group (vid_long, total=10s) goes first, sorted chronologically inside group
    assert [j.job_id for j in ordered] == ["j_long_1", "j_long_2", "j_med_1", "j_short_b"]

    def _run_job(job: LocalCVJob) -> str:
        # Skew cost on first job so another worker finishes early and steals tail work
        if job.job_id == "j_long_1":
            time.sleep(0.03)
        return f"ok:{job.job_id}"

    pool = LocalResourcePool(max_workers=2)
    results, stats = pool.run_batch(jobs, _run_job)
    assert len(results) == 4
    assert [val for _, val in results] == ["ok:j_long_1", "ok:j_long_2", "ok:j_med_1", "ok:j_short_b"]
    assert stats["lpt_ordered"] is True
    assert stats["same_prefix_groups"] == 3
