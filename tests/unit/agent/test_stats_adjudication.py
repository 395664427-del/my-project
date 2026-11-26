"""大模型有界裁决单测（spec 013 T027）。

覆盖：可疑对经裁决合并并留痕；解析失败按 split 处理；model_fn 缺失时
如实"未经复核"——绝不伪造复核结论（FR-013 / 宪法 V）。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from panoptes.agent.stats_adjudication import (  # noqa: E402
    adjudicate,
    _parse_verdict,
)
from panoptes.perception.stats import TrackInput, build_ledger  # noqa: E402

pytestmark = pytest.mark.unit


def _pts(t0=0.0, n=6, step=0.5, x=100.0):
    return [(t0 + i * step, (x, 100.0, 60.0, 40.0), 0.9) for i in range(n)]


def _two_tracks_one_vehicle():
    tracks = [
        TrackInput(1, "car", _pts(t0=0.0, n=6)),
        TrackInput(2, "car", _pts(t0=4.0, n=6, x=120.0)),
    ]
    rows = build_ledger(tracks, sample_fps=2.0, min_stop_s=0.5, min_dets=3)
    for r in rows:
        r.crop = f"vehicle_{r.vehicle_id:04d}_car.jpg"
    return rows, tracks


def test_parse_verdict():
    assert _parse_verdict('{"verdict":"merge","reason":"same"}')["verdict"] == "merge"
    assert _parse_verdict('```json\n{"verdict":"split","reason":"two"}\n```')["verdict"] == "split"
    assert _parse_verdict("不是json") is None
    assert _parse_verdict('{"verdict":"unknown"}') is None


def _make_crops(tmp_path, rows):
    import cv2
    import numpy as np

    crop_dir = tmp_path / "frames"
    crop_dir.mkdir(parents=True, exist_ok=True)
    for r in rows:
        if r.crop:
            cv2.imwrite(str(crop_dir / Path(r.crop).name),
                        np.full((10, 10, 3), 128, dtype=np.uint8))
    return crop_dir


def test_adjudicate_merges_pair_with_audit_trail(tmp_path):
    rows, tracks = _two_tracks_one_vehicle()
    crop_dir = _make_crops(tmp_path, rows)

    def model_fn(images, prompt):
        if "两张截图" in prompt:
            assert len(images) == 2
            return json.dumps({"verdict": "merge", "reason": "同一辆白色轿车"})
        return json.dumps({"verdict": "yes", "reason": "single vehicle"})

    result = adjudicate(rows, tracks, model_fn=model_fn, crop_dir=crop_dir, lang="zh")
    assert result.merged_pairs == [(1, 2)]
    assert result.calls == 2          # 1 次配对裁决 + 1 次抽样质检
    assert result.sample_total == 1 and result.sample_passed == 1
    assert len(rows) == 1
    merged = rows[0]
    assert merged.vehicle_id == 1
    assert merged.reviewed_by == "vlm.adjudication.v1"
    assert "merged #2" in merged.review_note and "同一辆白色轿车" in merged.review_note
    # 合并后时间区间与检出数取并集
    assert merged.detections == 12
    assert merged.first_seen_s == 0.0 and merged.last_seen_s == 6.5


def test_adjudicate_parse_failure_treated_as_split(tmp_path):
    rows, tracks = _two_tracks_one_vehicle()
    crop_dir = _make_crops(tmp_path, rows)
    result = adjudicate(rows, tracks, model_fn=lambda images, prompt: "不是json",
                        crop_dir=crop_dir, lang="zh")
    assert result.merged_pairs == []
    assert result.rejected_pairs == 1
    assert len(rows) == 2
    assert all(not r.reviewed_by for r in rows)  # split 不写 reviewed_by


def test_adjudicate_without_model_fn_is_honest_unreviewed():
    rows, tracks = _two_tracks_one_vehicle()
    before = [r.as_dict() for r in rows]
    result = adjudicate(rows, tracks, model_fn=None, lang="zh")
    assert result.reviewed is False
    assert result.merged_pairs == []
    assert [r.as_dict() for r in rows] == before  # 台账不被改动
    assert any("未做模型复核" in n or "not model-reviewed" in n for n in result.notes)
