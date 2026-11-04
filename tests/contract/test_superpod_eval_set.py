"""sp_v1 评测集结构：≥6 视频（含 ≥30 分钟）、≥4 栅格（含无 CRS）、路径不绝对。"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]
SP_V1 = REPO / "eval" / "sp_v1.yaml"


@pytest.fixture(scope="module")
def data() -> dict:
    return yaml.safe_load(SP_V1.read_text(encoding="utf-8"))


def test_video_set_size_and_long_video(data):
    videos = data["videos"]
    assert len(videos) >= 6
    assert any(float(v["duration_s"]) >= 1800 for v in videos)
    for row in videos:
        assert row["question_type"]
        assert "negation_eligible" in row
        assert not Path(row["path"]).is_absolute()


def test_raster_set_size_and_no_crs(data):
    rasters = data["rasters"]
    assert len(rasters) >= 4
    assert any(r.get("crs") is None for r in rasters)
    for row in rasters:
        assert row["width"] > 0 and row["height"] > 0
        assert row["expected_error_px"] <= 1
        assert not Path(row["path"]).is_absolute()


def test_baselines_are_declared(data):
    kinds = {row["kind"] for row in data["baselines"]}
    assert {"serial_012", "single_pass_12f"} <= kinds
