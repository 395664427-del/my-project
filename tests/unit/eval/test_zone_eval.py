"""zone_intrusion 评测单测（spec 014 T032，US5）。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from panoptes.eval.zone_intrusion import (  # noqa: E402
    evaluate,
    evaluate_train_adjudication,
    load_gt,
)

pytestmark = pytest.mark.unit

GT = {
    "version": "zone_intrusion_gt_v1",
    "video_sha256": "x",
    "zones": [{"name": "corridor", "polygon": [[0, 0]]}],
    "intrusions": [
        {"zone": "corridor", "person_id": "p1", "interval_s": [10.0, 20.0]},
        {"zone": "corridor", "person_id": "p2", "interval_s": [30.0, 35.0]},
    ],
    "trains": [{"interval_s": [2.5, 15.0], "present": True},
               {"interval_s": [18.0, 22.0], "present": False}],
}


def test_load_gt_version_guard(tmp_path: Path):
    p = tmp_path / "gt.json"
    p.write_text(json.dumps(GT), encoding="utf-8")
    assert load_gt(p)["version"] == "zone_intrusion_gt_v1"
    bad = dict(GT, version="gt_v999")
    p2 = tmp_path / "bad.json"
    p2.write_text(json.dumps(bad), encoding="utf-8")
    with pytest.raises(ValueError, match="版本"):
        load_gt(p2)
    missing = {k: v for k, v in GT.items() if k != "trains"}
    p3 = tmp_path / "missing.json"
    p3.write_text(json.dumps(missing), encoding="utf-8")
    with pytest.raises(ValueError, match="trains"):
        load_gt(p3)


def test_perfect_match():
    events = [
        {"zone": "corridor", "t_enter": 10.2, "t_exit": 19.8, "train_state": ""},
        {"zone": "corridor", "t_enter": 30.5, "t_exit": 35.0, "train_state": ""},
    ]
    r = evaluate(events, GT)
    assert (r["tp"], r["fp"], r["fn"]) == (2, 0, 0)
    assert r["precision"] == 1.0 and r["recall"] == 1.0


def test_tolerance_alignment_and_fp_fn():
    events = [
        {"zone": "corridor", "t_enter": 20.8, "t_exit": 21.5, "train_state": ""},  # 命中 GT1（尾容差）
        {"zone": "corridor", "t_enter": 50.0, "t_exit": 55.0, "train_state": ""},  # 误报
    ]
    r = evaluate(events, GT)
    assert (r["tp"], r["fp"], r["fn"]) == (1, 1, 1)
    assert r["false_positives_by_zone"] == {"corridor": 1}
    assert r["precision"] == 0.5 and r["recall"] == 0.5


def test_zone_mismatch_counts_fp():
    events = [{"zone": "yard", "t_enter": 10.0, "t_exit": 20.0, "train_state": ""}]
    r = evaluate(events, GT)
    assert (r["tp"], r["fp"]) == (0, 1)


def test_train_adjudication_accuracy():
    intervals = [
        {"start": 2.5, "end": 15.0, "confirmed": True},    # GT present=True ✔
        {"start": 18.0, "end": 22.0, "confirmed": False},  # GT present=False ✔
    ]
    r = evaluate_train_adjudication(intervals, GT)
    assert r["accuracy"] == 1.0 and r["total"] == 2
    # 未复核按不正确计（诚实口径）
    intervals2 = [{"start": 2.5, "end": 15.0, "confirmed": None},
                  {"start": 18.0, "end": 22.0, "confirmed": False}]
    r2 = evaluate_train_adjudication(intervals2, GT)
    assert r2["accuracy"] == 0.5


def test_render_report_bilingual():
    r = evaluate([], GT)
    text = __import__("panoptes.eval.zone_intrusion", fromlist=["render_report"]) \
        .render_report(r, {"total": 0}, "zh")
    assert "区域闯入监测评测" in text
