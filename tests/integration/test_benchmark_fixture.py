"""US6：零 token fixture 评测与门禁（不冒充真实质量结论）。

fixture 的预测由 GT 构造，只验证**评测器/门禁/报告**的形状与算术；
真实分层评测必须用独立 60 段语料 + `--allow-cost`，结果见 validation-benchmark.md。
"""

from __future__ import annotations

import json
from pathlib import Path

from panoptes.cli import EXIT_BENCH_GATE, main
from panoptes.eval import bench

REPO = Path(__file__).resolve().parents[2]
MANIFEST = REPO / "eval" / "bench" / "traffic_quality_v1" / "manifest.yaml"
GT = REPO / "eval" / "seed" / "gt_v3.yaml"


def _write_run(root: Path, case_id: str, events: list[dict]) -> None:
    d = root / case_id
    d.mkdir(parents=True, exist_ok=True)
    (d / "events.json").write_text(
        json.dumps({"schema_version": "3.0", "video_id": case_id, "events": events}),
        encoding="utf-8",
    )
    (d / "perception.json").write_text(
        json.dumps({
            "schema_version": "1.0", "run_id": case_id, "video_id": case_id,
            "generated_at": "2026-10-21T00:00:00+00:00", "degraded": False,
            "scene": {
                "route_id": "fixed_intersection", "camera_mode": "fixed",
                "scene_type": "intersection", "day_night": "day", "lens": "pinhole",
                "width": 1280, "height": 720, "calibration_status": "uncalibrated",
                "confidence": 0.6, "degraded": False, "source": "auto", "notes": [],
            },
            "calibration": {"method": "none", "metric_valid": False, "notes": []},
            "tracks": [], "measurements": [], "model_refs": [], "notes": [],
        }),
        encoding="utf-8",
    )


def _event(center: float, *, validity="valid", state="confirmed") -> dict:
    return {
        "event_id": "evt_001", "video_id": "fixture", "type": "collision",
        "severity": "high", "label": "event", "t_start": center - 1.0,
        "t_end": center + 1.0, "t_contact_est": center, "entities": [],
        "evidence": {
            "frames": ["frames/f.jpg"],
            "measurement": {
                "method": "pixel_scan", "verdict": "collision",
                "gap_series": [10.0, 0.0], "gap_px_min": 0.0, "gap_px_end": 0.0,
                "impact_detected": True, "confidence": 0.8, "validity": validity,
                "track_ids": [1, 2], "post_impact_cue": ["deceleration"],
                "metric_valid": False, "track_coverage": 0.9, "identity_distinct": True,
            },
            "model_quotes": ["fixture quote"],
        },
        "confidence": 0.8, "rationale": "", "human_review": True, "state": state,
        "name_zh": "碰撞", "name_en": "Collision", "guidance_zh": "复核", "guidance_en": "Review",
        "limitations": [], "contradictions": [],
    }


def test_fixture_benchmark_with_perfect_predictions(tmp_path):
    # 两个正样本（摩托车、货车追尾）+ 一个硬负样本
    _write_run(tmp_path, "motorcycle_into_van_c01", [_event(2.25)])
    _write_run(tmp_path, "car_into_truck_hood_c01", [_event(21.25)])
    _write_run(tmp_path, "van_lane_change_rear_end_c01", [])
    result = bench.run(
        manifest_path=MANIFEST, gt_path=GT, predictions_dir=tmp_path,
        out_dir=tmp_path / "out",
        case_filter=[
            "motorcycle_into_van_c01",
            "car_into_truck_hood_c01",
            "van_lane_change_rear_end_c01",
        ],
    )
    assert result.metrics["overall"]["true_positives"] == 2
    assert result.metrics["overall"]["hard_negative_confirmed"] == 0
    assert result.failures == []
    assert (result.out_dir / "report.md").exists()
    assert (result.out_dir / "metrics.json").exists()


def test_gate_fails_on_confirmed_with_invalid_measurement(tmp_path):
    _write_run(tmp_path, "motorcycle_into_van_c01", [_event(2.25, validity="invalid")])
    result = bench.run(
        manifest_path=MANIFEST, gt_path=GT, predictions_dir=tmp_path,
        out_dir=tmp_path / "out2", case_filter=["motorcycle_into_van_c01"],
    )
    assert "confirmed_with_invalid_measurement > 0" in result.failures
    code = main([
        "eval", "bench",
        "--manifest", str(MANIFEST), "--gt", str(GT),
        "--predictions-dir", str(tmp_path), "--out", str(tmp_path / "out3"),
        "--case", "motorcycle_into_van_c01", "--quiet",
    ])
    assert code == EXIT_BENCH_GATE
