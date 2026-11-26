"""P5 渲染回归：奇数高度源视频不能让 libx264 整段失败。"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from panoptes.models.profile import VideoProfile
from panoptes.pipeline.p5_annotate import render_annotated_video

pytestmark = pytest.mark.integration


def test_render_odd_height_video_succeeds(tmp_path: Path):
    video = tmp_path / "odd.mkv"
    # libx264 不能编码奇数高度，所以源视频用 FFV1 生成；被测的是 P5 的输出编码。
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
         "testsrc=size=320x241:rate=10", "-t", "1", "-c:v", "ffv1",
         "-pix_fmt", "yuv444p", str(video)],
        check=True,
    )
    profile = VideoProfile(
        video_id="odd", path=str(video), n_frames=10, fps=10.0, width=320, height=241,
    )
    out = tmp_path / "annotated.mp4"
    ok, notes = render_annotated_video(str(video), out, [], profile=profile, width=320)
    assert ok, notes
    assert out.is_file() and out.stat().st_size > 0
    # 奇数 241 → 偶数 240；输出必须可解码。
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0",
         "-show_entries", "stream=width,height", "-of", "csv=p=0", str(out)],
        capture_output=True, text=True, check=True,
    )
    assert probe.stdout.strip() == "320,240"
