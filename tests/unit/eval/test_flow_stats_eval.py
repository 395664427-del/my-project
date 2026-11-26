"""flow_stats 评测单测（spec 013 T032）。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from panoptes.eval.flow_stats import EvalError, evaluate, load_gt  # noqa: E402

pytestmark = pytest.mark.unit


def _gt():
    return {
        "version": "flow_stats_gt_v1",
        "video_sha256": "x",
        "counts": {"car": 10, "truck": 4, "bus": 0},
        "stop_segments": [
            {"class": "car", "start_s": 10.0, "end_s": 40.0},
            {"class": "truck", "start_s": 60.0, "end_s": 70.0},
        ],
    }


def _rows():
    return [
        {"class": "car", "stop_segments": [{"start_s": 10.3, "end_s": 40.2}]},
        {"class": "truck", "stop_segments": []},
        {"class": "motorcycle", "stop_segments": []},
    ]


def test_count_errors_per_class():
    out = evaluate(_rows(), _gt())
    assert out.count_errors["car"] == pytest.approx(-0.9)     # pred 1 vs gt 10
    assert out.count_errors["truck"] == pytest.approx(-0.75)  # pred 1 vs gt 4
    assert out.count_errors["bus"] == 0.0                     # gt0 pred0
    assert out.counts["motorcycle"]["pred"] == 1              # GT 未声明 → note
    assert any("motorcycle" in n for n in out.notes)


def test_stop_f1_alignment_tolerance():
    out = evaluate(_rows(), _gt())
    # car 段命中（±1s），truck 段漏检
    assert out.stop_precision == 1.0
    assert out.stop_recall == 0.5
    assert out.stop_f1 == pytest.approx(2 / 3, abs=1e-3)


def test_crop_attribution_rate(tmp_path):
    import cv2
    import numpy as np

    rows = _rows() + [{"class": "bus", "stop_segments": []}]
    rows[0]["crop"] = "vehicle_0001_car.jpg"
    rows[1]["crop"] = "vehicle_0002_truck_missing.jpg"
    crop_dir = tmp_path / "frames"
    crop_dir.mkdir()
    cv2.imwrite(str(crop_dir / "vehicle_0001_car.jpg"),
                np.zeros((8, 8, 3), dtype=np.uint8))
    out = evaluate(rows, _gt(), crop_dir=crop_dir)
    assert out.crop_attribution_rate == pytest.approx(1 / 4)


def test_load_gt_version_guard(tmp_path):
    bad = tmp_path / "gt.json"
    bad.write_text(json.dumps({"version": "other"}), encoding="utf-8")
    with pytest.raises(EvalError, match="版本"):
        load_gt(bad)
    good = tmp_path / "gt2.json"
    good.write_text(json.dumps(_gt()), encoding="utf-8")
    assert load_gt(good)["counts"]["car"] == 10
