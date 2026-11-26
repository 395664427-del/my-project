"""043 T136/T161: cost curves, reuse, memory and direct-VLM attribution stay honest."""
from __future__ import annotations

from panoptes.eval.investigation.cost_report import (
    build_cost_report,
    direct_vlm_attribution,
    duration_bucket,
    evaluate_performance_budget,
    memory_gain_summary,
    reuse_summary,
)
from panoptes.eval.investigation.run import honest_cost


def _cost(**usage):
    return honest_cost(usage, unknown_dimensions=[
        name for name in ("model_calls", "input_tokens", "output_tokens", "cpu_s",
                          "wall_s", "decoded_frames", "storage_bytes")
        if usage.get(name) is None
    ], media_decode_s=usage.pop("media_decode_s", None))


def test_duration_buckets_keep_unknown_separate() -> None:
    assert duration_bucket(0) == "0-60s"
    assert duration_bucket(59.9) == "0-60s"
    assert duration_bucket(60) == "60-300s"
    assert duration_bucket(1800) == "1800s+"
    assert duration_bucket(None) == "unknown"


def test_cost_report_keeps_media_kinds_and_unknown_dimensions_separate() -> None:
    attempts = [
        {"case_id": "case_short", "run_status": "completed", "media_kind": "video",
         "duration_s": 30.0, "cost": _cost(model_calls=1, input_tokens=100,
                                           output_tokens=10, wall_s=2.0, media_decode_s=0.5)},
        {"case_id": "case_long", "run_status": "completed", "media_kind": "long_video",
         "duration_s": 1800.0, "cost": _cost(model_calls=None, input_tokens=None,
                                              output_tokens=None, wall_s=60.0)},
        {"case_id": "case_audio", "run_status": "failed", "media_kind": "audio",
         "duration_s": 120.0, "cost": _cost(cpu_s=4.0, wall_s=8.0, media_decode_s=None),
         "recovery_wall_s": 3.0},
    ]
    report = build_cost_report(
        attempts,
        performance_budget={"video.wall_s": 10.0, "audio.wall_s": 7.0,
                            "long_video.input_tokens": 1000.0},
    )

    assert report["attempts"] == 3
    assert report["failed_attempts"] == 1
    assert set(report["by_media_kind"]) == {"video", "long_video", "audio"}
    assert report["by_media_kind"]["video"]["cost"]["usage"]["input_tokens"] == 100
    assert report["by_media_kind"]["long_video"]["cost"]["usage"]["model_calls"] is None
    assert "model_calls" in report["by_media_kind"]["long_video"]["cost"]["unknown_dimensions"]
    assert report["by_media_kind"]["audio"]["recovery_wall_s"] == 3.0
    assert report["total"]["usage"]["wall_s"] == 70.0
    assert report["total"]["usage"]["input_tokens"] is None

    curves = {(row["media_kind"], row["duration_bucket"]): row for row in report["curves"]}
    assert curves[("video", "0-60s")]["per_minute"]["input_tokens"] == 200.0
    assert curves[("long_video", "1800s+")]["per_minute"]["input_tokens"] is None
    assert curves[("long_video", "1800s+")]["cost"]["usage"]["wall_s"] == 60.0

    budget = report["performance_budget"]
    status = {item["name"]: item["status"] for item in budget["checks"]}
    assert status == {
        "video.wall_s": "PASS",
        "audio.wall_s": "FAIL",
        "long_video.input_tokens": "UNMEASURED",
    }
    assert budget["status"] == "UNMEASURED"
    assert budget["met"] is None


def test_missing_metadata_is_unknown_not_guessed() -> None:
    report = build_cost_report([
        {"case_id": "case_x", "run_status": "completed", "cost": _cost(wall_s=1.0)},
    ])
    assert set(report["by_media_kind"]) == {"unknown"}
    assert report["curves"][0]["duration_bucket"] == "unknown"
    assert report["curves"][0]["per_minute"]["wall_s"] is None


def test_reuse_summary_never_invents_monetary_saving() -> None:
    summary = reuse_summary([
        {"status": "match", "media_recomputed": False, "model_recomputed": False},
        {"status": "stale", "media_recomputed": True, "model_recomputed": True},
        {"status": "mismatch", "media_recomputed": True, "model_recomputed": False},
    ])
    assert summary["status_counts"] == {"match": 1, "mismatch": 1, "stale": 1, "unknown": 0}
    assert summary["match_rate"] == 1 / 3
    assert summary["known_zero_media_model_on_match"] == 1
    assert summary["cost_saving"] is None


def test_memory_gain_requires_a_real_comparison() -> None:
    assert memory_gain_summary(None)["status"] == "not_available"
    assert memory_gain_summary({})["comparison_totals"] is None
    got = memory_gain_summary({
        "schema_version": "043-longitudinal-memory-report@1",
        "rounds": [{}, {}, {}],
        "repeat_compute": {
            "comparison_totals": {"unified": {"media": 1.0}, "no_memory": {"media": 4.0}},
            "reduction": {"media": 0.75},
        },
    })
    assert got["status"] == "available"
    assert got["rounds"] == 3
    assert got["comparison_totals"]["no_memory"]["media"] == 4.0
    assert got["reduction"]["media"] == 0.75


def test_direct_vlm_separates_plugins_and_preserves_unknown_usage() -> None:
    got = direct_vlm_attribution([
        {"calls": [
            {"kind": "direct_vlm", "input_tokens": 100, "output_tokens": 10, "wall_ms": 20},
            {"kind": "plugin", "input_tokens": 50, "output_tokens": None, "wall_ms": 30},
        ]},
        {"calls": [{"kind": "vlm", "input_tokens": None, "output_tokens": 5, "wall_ms": 10}]},
    ])
    assert got["direct"]["calls"] == 2
    assert got["direct"]["input_tokens"] is None  # one direct call has unknown input
    assert got["direct"]["output_tokens"] == 15.0
    assert got["direct"]["wall_ms"] == 30.0
    assert got["direct"]["unknown_calls"] == 1
    assert got["indirect"]["calls"] == 1
    assert got["indirect"]["output_tokens"] is None
    assert got["status"] == "measured"


def test_empty_budget_is_not_a_pass() -> None:
    got = evaluate_performance_budget(by_media_kind={}, curves=[], total={}, budget={})
    assert got["status"] == "not_configured"
    assert got["met"] is None
