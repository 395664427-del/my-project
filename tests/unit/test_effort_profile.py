"""049 T003: Unit tests for EffortLevel projection, compatibility mapping, and density ladder."""
from __future__ import annotations

import json
from pathlib import Path

from jsonschema import Draft202012Validator

from panoptes.agent.effort import (
    DEFAULT_EFFORT,
    classify_evidence_tier,
    is_sports_scoreboard_context,
    is_traffic_collision_context,
    project_effort_profile,
    resolve_effort,
    supersedes_lower_density,
)


def test_default_effort_is_high_and_legacy_aliases_map_deterministically():
    assert DEFAULT_EFFORT == "high"
    assert resolve_effort() == ("high", "default")
    assert resolve_effort(preset="fast")[0] == "medium"
    assert resolve_effort(preset="standard")[0] == "high"
    assert resolve_effort(preset="thorough")[0] == "high"
    assert resolve_effort(mode="deep")[0] == "high"
    assert resolve_effort(mode="analysis")[0] == "high"
    assert resolve_effort(effort="max")[0] == "max"
    # Explicit effort overrides legacy mode/preset
    assert resolve_effort(effort="medium", mode="deep", preset="thorough") == (
        "medium",
        "explicit_effort:medium",
    )


def test_effort_projection_scales_with_duration_and_lifts_legacy_caps():
    short_med = project_effort_profile("medium", 31.0)
    short_hi = project_effort_profile("high", 31.0)
    long_900 = project_effort_profile("high", 900.0)
    long_hi = project_effort_profile("high", 1800.0)
    long_max = project_effort_profile("max", 1800.0)

    assert short_med.duration_bucket == "short"
    assert short_hi.max_model_calls > short_med.max_model_calls
    # Lifted legacy 20-iter / 24-call ceiling for long (600-1799s) and long_30m (>=1800s) videos
    assert long_900.duration_bucket == "long"
    assert long_900.max_parallel_windows == 4
    assert long_hi.duration_bucket == "long_30m"
    assert long_hi.max_model_calls >= 48
    assert long_hi.max_iterations >= 32
    assert long_hi.max_parallel_windows == 6
    assert long_hi.l1_contact_sheet_enabled is True
    assert long_hi.l0_max_points >= 1800
    assert long_hi.context_token_budget <= 48000
    assert long_hi.keep_recent_tool_messages <= 10

    assert long_max.duration_bucket == "long_30m"
    assert long_max.max_model_calls >= 80
    assert long_max.max_iterations >= 40
    assert long_max.max_parallel_windows == 6
    assert long_max.allow_subagent_sharding is True
    assert long_max.max_steering_interceptions == 5


def test_effort_profile_matches_049_contract_schema():
    schema_path = Path("specs/049-adaptive-investigation-effort/contracts/effort-profile.schema.json")
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    validator = Draft202012Validator({
        "$schema": schema["$schema"],
        "definitions": schema["definitions"],
        "$ref": "#/definitions/EffortProfile",
    })
    for effort in ("medium", "high", "max"):
        for dur in (15.0, 300.0, 1800.0):
            prof = project_effort_profile(effort, dur).to_dict()
            errors = list(validator.iter_errors(prof))
            assert not errors, f"{effort}/{dur}: {errors}"


def test_evidence_density_tier_precedence_and_supersession():
    coarse = {
        "tool": "scan",
        "layout": "contact_sheet",
        "window": {"t_start": 200.0, "t_end": 900.0},
        "max_gap_s": 32.0,
    }
    dense = {
        "tool": "dense_frames",
        "window": {"t_start": 290.0, "t_end": 314.0},
        "fps": 1.33,
        "max_gap_s": 0.75,
    }
    zoom = {
        "tool": "zoom",
        "window": {"t_start": 295.0, "t_end": 302.0},
        "fps": 3.0,
    }
    assert classify_evidence_tier(tool="scan", layout="contact_sheet") == "l1_coarse"
    assert classify_evidence_tier(tool="dense_frames", fps=1.33, max_gap_s=0.75) == "l2_dense"
    assert classify_evidence_tier(tool="zoom") == "l3_zoom"
    assert classify_evidence_tier(tool="measure_gap_window") == "l4_measure"

    assert supersedes_lower_density(dense, coarse) is True
    assert supersedes_lower_density(coarse, dense) is False
    assert supersedes_lower_density(zoom, dense) is True
    # Non-overlapping dense window does NOT supersede an unrelated coarse window
    disjoint_dense = {
        "tool": "dense_frames",
        "window": {"t_start": 950.0, "t_end": 980.0},
        "fps": 1.33,
    }
    assert supersedes_lower_density(disjoint_dense, coarse) is False


def test_domain_context_classifiers_prevent_cross_domain_pollution():
    # Metro, medical ESD, overhead traffic-flow optimization MUST NOT trigger collision dashcam card
    assert is_traffic_collision_context(query="分析地铁站台屏蔽门上下车行为") is False
    assert is_traffic_collision_context(query="分析ESD内镜黏膜下剥离术活动性出血") is False
    assert is_traffic_collision_context(
        query="统计十字路口各流向车流指标、排队长度和信号优化建议",
        pack="traffic",
    ) is False
    assert is_traffic_collision_context(
        query="详细分析这个视频，是否有交通事故，谁全责",
    ) is True
    assert is_traffic_collision_context(
        query="Analyze whether a collision occurred and who is at fault",
    ) is True
    assert is_sports_scoreboard_context(query="分析地铁站台上下车") is False
    assert is_sports_scoreboard_context(query="最后哪支球队赢了？记分牌比分是多少") is True
