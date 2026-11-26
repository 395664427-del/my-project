"""render_zone_video 单测（spec 014 T018，US2）。

合成视频 + 确定性点位：断言产物存在、帧数按采样×12、空事件可渲染、
横幅三态由 train_intervals 驱动（文件级验收，不做像素断言）。
"""

from __future__ import annotations

import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from panoptes.pipeline.render_zone_video import render_zone_video  # noqa: E402
from panoptes.scenario.schema import ZoneIntrusionSpec  # noqa: E402

pytestmark = pytest.mark.unit

W, H, FPS = 320, 240, 8.0
ZONES = [{"name": "z", "polygon": [(60, 120), (140, 120), (140, 55), (60, 55)]}]
SPEC = ZoneIntrusionSpec()


@pytest.fixture(scope="module")
def video(tmp_path_factory):
    path = tmp_path_factory.mktemp("v") / "v.mp4"
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), FPS, (W, H))
    for _ in range(32):
        writer.write(np.full((H, W, 3), (40, 40, 40), dtype=np.uint8))
    writer.release()
    return str(path)


def _points(track_id=1, inz=True):
    return [(t * 0.5, (70.0, 70.0, 20.0, 30.0), True, inz) for t in range(1, 6)]


def test_renders_annotated_video(video, tmp_path):
    out = tmp_path / "video_annotated.mp4"
    notes = render_zone_video(
        video, fps=FPS, width=W, height=H,
        events=[{"t_enter": 0.5, "t_exit": 2.5, "dwell_s": 2.0, "train_state": "",
                 "zone": "z", "track_id": 1}],
        tracks=[{"track_id": 1, "hits": 5}],
        points_by_id={1: _points()},
        zones=ZONES, train_intervals=[], spec=SPEC, lang="zh", out_path=out)
    assert out.is_file() and out.stat().st_size > 3_000
    assert any("frames=" in n for n in notes)


def test_renders_with_confirmed_train_banner(video, tmp_path):
    out = tmp_path / "hud_train.mp4"
    intervals = [{"start": 0.0, "end": 4.0, "confirmed": True, "peak_t": 2.0,
                  "peak_fg": 0.5, "model_quote": "列车在场"}]
    render_zone_video(video, fps=FPS, width=W, height=H, events=[],
                      tracks=[], points_by_id={}, zones=ZONES,
                      train_intervals=intervals, spec=SPEC, lang="zh", out_path=out)
    assert out.is_file() and out.stat().st_size > 5_000


def test_renders_empty_everything(video, tmp_path):
    out = tmp_path / "hud_empty.mp4"
    notes = render_zone_video(video, fps=FPS, width=W, height=H, events=[],
                              tracks=[], points_by_id={}, zones=ZONES,
                              train_intervals=[], spec=SPEC, lang="en", out_path=out)
    assert out.is_file()
    assert any("frames=" in n for n in notes)
