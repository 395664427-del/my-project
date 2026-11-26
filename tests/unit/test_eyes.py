"""取证工具环（spec 022）：疑点 → 工具 → 证据。"""

from __future__ import annotations

import cv2
import numpy as np
import pytest

from panoptes.agent import eyes


def _video(tmp_path, frames: int = 60, w: int = 320, h: int = 180):
    path = tmp_path / "walk.mp4"
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (w, h))
    for i in range(frames):
        img = np.full((h, w, 3), 40, dtype=np.uint8)
        img[60:150, 20 + (i * 4) % 240: 60 + (i * 4) % 240] = 220
        writer.write(img)
    writer.release()
    return path


def test_choose_tool_routes_by_doubt() -> None:
    assert eyes.choose_tool(eyes.Doubt(kind="small_object")) == "zoom"
    assert eyes.choose_tool(eyes.Doubt(kind="fast")) == "dense_frames"
    assert eyes.choose_tool(eyes.Doubt(kind="pose")) == "pose"
    assert eyes.choose_tool(eyes.Doubt(kind="motion", bbox=None)) == "motion_map"
    assert eyes.choose_tool(eyes.Doubt(kind="motion", bbox=(1, 2, 3, 4))) == "zoom"


def test_zoom_returns_frames_and_meta(tmp_path) -> None:
    video = _video(tmp_path)
    ev = eyes.run(video, eyes.Doubt(kind="small_object", t_start=1.0, t_end=2.0,
                                    bbox=(40, 50, 80, 90)))
    assert ev.ok and ev.tool == "zoom"
    assert 2 <= len(ev.frames_b64) <= 12
    assert ev.meta["scale"] >= 1.0
    assert ev.timestamps == sorted(ev.timestamps)


def test_dense_frames_respects_interval(tmp_path) -> None:
    video = _video(tmp_path)
    ev = eyes.run(video, eyes.Doubt(kind="fast", t_start=0.5, t_end=1.5))
    assert ev.ok and ev.tool == "dense_frames"
    assert all(0.4 <= s <= 1.7 for s in ev.timestamps)


def test_motion_map_is_zero_token_and_finds_peak(tmp_path) -> None:
    video = _video(tmp_path)
    ev = eyes.run(video, eyes.Doubt(kind="motion", t_start=0.0, t_end=6.0))
    assert ev.tool == "motion_map"
    assert ev.frames_b64 == []          # 不产帧：纯本地
    assert ev.meta["peak_t"] >= 0.0
    assert 0.0 <= ev.meta["peak_ratio"] <= 1.0


def test_pose_degrades_when_model_missing() -> None:
    ev = eyes.run("/tmp/any.mp4", eyes.Doubt(kind="pose"))
    assert ev.tool == "pose"
    assert not ev.ok
    assert "姿态" in ev.unavailable or "pose" in ev.unavailable.lower()


def test_missing_video_degrades_not_raises(tmp_path) -> None:
    ev = eyes.run(tmp_path / "nope.mp4", eyes.Doubt(kind="small_object", bbox=(0, 0, 10, 10)))
    assert not ev.ok and ev.unavailable


def test_meta_line_mentions_tool_and_span(tmp_path) -> None:
    video = _video(tmp_path)
    ev = eyes.run(video, eyes.Doubt(kind="small_object", t_start=1.0, t_end=2.0,
                                    bbox=(40, 50, 80, 90)))
    line = eyes.meta_line(ev, "zh")
    assert "zoom" in line and "帧" in line
    assert "不可用" in eyes.meta_line(eyes.Evidence(tool="pose", unavailable="x"), "zh")


def test_describe_forbids_outside_inference() -> None:
    ev = eyes.Evidence(tool="zoom", frames_b64=["x"], timestamps=[1.0, 2.0])
    text = eyes.describe(ev, "zh")
    assert "禁止推断区域外" in text
    assert "zoom" in text


@pytest.mark.parametrize("lang", ["zh", "en"])
def test_describe_bilingual(lang: str) -> None:
    ev = eyes.Evidence(tool="zoom", frames_b64=["x"], timestamps=[0.0, 1.0])
    assert eyes.describe(ev, lang)


def test_scan_samples_the_window_evenly(tmp_path) -> None:
    video = _video(tmp_path, frames=60)
    ev = eyes.run(video, eyes.Doubt(kind="scan", t_start=0.0, t_end=4.0))
    assert ev.tool == "scan" and ev.ok
    assert 2 <= len(ev.frames_b64) <= 12
    assert ev.meta["t0"] == 0.0 and ev.meta["t1"] == 4.0
    assert "均匀" in ev.note


def test_posture_verdict_is_geometry_only() -> None:
    assert eyes._posture_verdict([2.0, 1.9, 2.1]) == "standing"
    assert eyes._posture_verdict([0.9, 1.0, 2.0]) == "possible_lying"
    assert eyes._posture_verdict([1.2, 1.3]) == "unknown"
    assert eyes._posture_verdict([]) == "unknown"


def test_posture_missing_video_degrades_without_keypoints(tmp_path) -> None:
    ev = eyes.tool_posture(tmp_path / "nope.mp4", eyes.Doubt(kind="posture"))
    assert ev.tool == "posture"
    assert ev.unavailable or ev.meta.get("method") == "bbox_geometry_heuristic"
    assert "keypoints" not in str(ev.meta)


def test_describe_guides_standstill_and_osd_alignment() -> None:
    ev = eyes.Evidence(tool="dense_frames", frames_b64=["x"], timestamps=[11.0, 12.0])
    zh = eyes.describe(ev, "zh", domain_hint="traffic_collision")
    en = eyes.describe(ev, "en", domain_hint="traffic_collision")
    assert "HH:MM:SS" in zh and "停驻" in zh and "斑马线" in zh and "禁止推断区域外" in zh
    assert "HH:MM:SS" in en and "stationary" in en and "crosswalk" in en and "never infer outside" in en


def test_dense_frames_short_window_respects_high_fps(tmp_path) -> None:
    video = _video(tmp_path, frames=60)
    ev = eyes.run(video, eyes.Doubt(kind="fast", t_start=0.5, t_end=2.5, max_frames=24))
    assert ev.ok and ev.tool == "dense_frames"
    assert ev.meta["fps"] >= 5.0
    assert len(ev.frames_b64) >= 10


def test_describe_separates_ego_and_third_party_vehicles() -> None:
    ev = eyes.Evidence(tool="dense_frames", frames_b64=["x"], timestamps=[10.0, 11.5])
    zh = eyes.describe(ev, "zh", domain_hint="traffic_collision")
    en = eyes.describe(ev, "en", domain_hint="traffic_collision")
    assert "本车引擎盖" in zh and "第三方车辆" in zh and "否定错误假设" in zh
    assert "bottom hood" in en and "third-party vehicles" in en and "correct the pair" in en

    zoom_ev = eyes.Evidence(tool="zoom", frames_b64=["x"], timestamps=[10.4, 13.8])
    zoom_zh = eyes.describe(zoom_ev, "zh", domain_hint="traffic_collision")
    zoom_en = eyes.describe(zoom_ev, "en", domain_hint="traffic_collision")
    assert "同深度地面接触" in zoom_zh and "确认发生物理接触" in zoom_zh
    assert "SAME road depth plane" in zoom_en and "CONFIRMED COLLISION" in zoom_en


def test_tool_zoom_spreads_default_fps_across_multi_second_window(tmp_path) -> None:
    video = _video(tmp_path, frames=60)
    ev = eyes.tool_zoom(
        video,
        eyes.Doubt(kind="small_object", t_start=1.0, t_end=5.0, bbox=(40, 50, 80, 90)),
        max_frames=8,
        fps=0.0,
    )
    assert ev.ok
    assert ev.timestamps[0] <= 1.2
    assert ev.timestamps[-1] >= 4.0
