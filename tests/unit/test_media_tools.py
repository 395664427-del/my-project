"""T150 第二批：媒体生产工具（裁切 / 快看 / 标注 / HUD）。

只依赖 ffmpeg 与 cv2；环境里没有 ffmpeg 时跳过（不把环境缺失说成代码失败）。
"""

from __future__ import annotations

import json
import shutil
import subprocess

import pytest

from panoptes.agent.loop import media_tools as m

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None,
                                reason="ffmpeg 不在 PATH，跳过本地转码用例")


@pytest.fixture()
def clip(tmp_path):
    """2 秒 320x180 的合成视频（确定性，不依赖外部素材）。"""
    path = tmp_path / "src.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
         "-i", "testsrc=size=320x180:rate=10:duration=2",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", str(path)],
        check=True)
    return path


def test_probe_media_reads_size_and_duration(clip) -> None:
    got = m.probe_media(clip)
    assert got["ok"] is True
    assert (got["width"], got["height"]) == (320, 180)
    assert got["duration_s"] == pytest.approx(2.0, abs=0.2)


def test_probe_media_honest_when_missing(tmp_path) -> None:
    got = m.probe_media(tmp_path / "nope.mp4")
    assert got["ok"] is False and got["reason"] == "media_missing"
    assert got["message"]["zh"] and got["message"]["en"]


def test_crop_window_writes_a_playable_clip(tmp_path, clip) -> None:
    out = tmp_path / "out"
    got = m.crop_window(clip, 0.5, 1.5, out_dir=out)
    assert got["ok"] is True, got
    assert (out / f"crop_0.5-1.5.mp4").is_file()
    assert got["duration_s"] == pytest.approx(1.0, abs=0.05)
    assert got["width"] == 320 and got["height"] == 180


def test_crop_window_applies_region_and_even_alignment(tmp_path, clip) -> None:
    got = m.crop_window(clip, 0.2, 1.2, region=[10, 10, 101, 71], out_dir=tmp_path / "r")
    assert got["ok"] is True, got
    # 奇数宽高被对齐到偶数，H.264 才能编码。
    assert got["width"] % 2 == 0 and got["height"] % 2 == 0
    assert (got["width"], got["height"]) != (320, 180)


def test_crop_window_rejects_bad_region(tmp_path, clip) -> None:
    got = m.crop_window(clip, 0, 1, region=[1, 2, 3], out_dir=tmp_path / "bad")
    assert got["ok"] is False and got["reason"] == "region_invalid"


def test_skim_fast_writes_clip_and_sheet(tmp_path, clip) -> None:
    got = m.skim_fast(clip, 0.0, 2.0, out_dir=tmp_path / "skim", speed=4, frames=6)
    assert got["ok"] is True, got
    assert (tmp_path / "skim" / "sheet_src_0.0-2.0.jpg").is_file()
    assert (tmp_path / "skim" / "skim_src_0.0-2.0_x4.mp4").is_file()
    assert got["speed"] == 4 and got["frames"] == 6
    assert len(got["timestamps"]) == 6


def test_bbox_overlay_draws_existing_boxes(tmp_path, clip) -> None:
    detections = [
        {"t": 0.5, "label": "car", "bbox": [40, 40, 80, 60], "confidence": 0.8},
        {"t": 1.0, "label": "person", "bbox": [100, 30, 40, 80], "confidence": 0.6},
    ]
    out = tmp_path / "bbox"
    got = m.bbox_overlay(clip, detections, out_dir=out)
    assert got["ok"] is True, got
    assert got["count"] == 2 and got["detections"] == 2
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["count"] == 2
    assert all(item["path"].endswith(".jpg") for item in manifest["items"])


def test_bbox_overlay_refuses_without_detections(tmp_path, clip) -> None:
    got = m.bbox_overlay(clip, [], out_dir=tmp_path / "none")
    assert got["ok"] is False and got["reason"] == "no_detections"
    assert got["message"]["zh"] and got["message"]["en"]


def test_bbox_overlay_filters_by_window(tmp_path, clip) -> None:
    got = m.bbox_overlay(clip, [{"t": 1.5, "label": "car", "bbox": [1, 1, 10, 10]}],
                         out_dir=tmp_path / "win", t0=0.0, t1=0.3)
    assert got["ok"] is False and got["reason"] == "no_detections"


def test_render_hud_is_honest_without_events(tmp_path, clip) -> None:
    got = m.render_hud(clip, [], out_dir=tmp_path / "hud")
    assert got["ok"] is False and got["reason"] == "no_events"
    assert got["message"]["zh"] and got["message"]["en"]


def test_render_hud_caps_the_window(tmp_path, clip) -> None:
    events = [{"event_id": "e1", "video_id": "v1", "type": "collision",
               "severity": "high", "label": "event", "t_start": 0.5, "t_end": 1.0,
               "name_zh": "合成测试事件", "name_en": "synthetic test event",
               "guidance_zh": "测试用，不构成结论", "guidance_en": "test only"}]
    got = m.render_hud(clip, events, out_dir=tmp_path / "hud", t0=0, t1=2, render_fps=2)
    # 2 秒片段远低于上限，应真的渲染成功（不是只返回计划）。
    assert got["ok"] is True, got
    assert got["time_base"] in ("source_absolute", "window_relative")
