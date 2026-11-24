"""056 T010/T012 聚焦单测：probe 升级（容器/编码表面化、超时归因、真实 MIME、
PTS 三源校准）与 decode_frames 超时守卫。"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from panoptes.media import frames, probe
from panoptes.media.probe import (
    VideoProbeError,
    calibrate_timebase,
    classify_timebase_source,
    container_mime,
    is_vfr_pts,
    measure_packet_pts,
)
from panoptes.timebase import TimeBase

pytestmark = pytest.mark.unit


def _gen(path: Path, *extra: str) -> Path:
    cmd = [
        "ffmpeg", "-y", "-v", "error",
        "-f", "lavfi", "-i", "testsrc2=size=160x120:rate=25:duration=2",
        "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
        *extra, str(path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    assert proc.returncode == 0, proc.stderr
    return path


@pytest.fixture(scope="module")
def mp4(tmp_path_factory) -> Path:
    return _gen(tmp_path_factory.mktemp("probe056") / "clip.mp4",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
                "-movflags", "+faststart")


@pytest.fixture(scope="module")
def ts(tmp_path_factory) -> Path:
    return _gen(tmp_path_factory.mktemp("probe056") / "clip.ts",
                "-c:v", "mpeg2video", "-b:v", "400k", "-c:a", "mp2")


# ---------------------------------------------------------------------------
# T010：container/codec 表面化（零额外子进程）
# ---------------------------------------------------------------------------
def test_container_codec_surfaced_zero_extra_subprocess(mp4, monkeypatch):
    calls: list[list[str]] = []
    orig = subprocess.run

    def counting(cmd, *a, **k):
        calls.append(list(cmd))
        return orig(cmd, *a, **k)

    monkeypatch.setattr(probe.subprocess, "run", counting)
    prof = probe.probe(mp4, count_frames=False)
    assert len(calls) == 1  # 快探只走既有的一次 ffprobe，零额外子进程
    assert prof.container == "mov,mp4,m4a,3gp,3g2,mj2"
    assert prof.codec == "h264"
    assert prof.audio_codec == "aac"
    assert prof.stream_duration_s is not None and prof.stream_duration_s > 1.5
    assert prof.container_duration_s is not None


def test_quick_probe_fallback_chain_preserved(ts):
    # mpegts 无 nb_frames 声明 → 回退链 duration×fps 仍给出正帧数（既有口径保留）。
    prof = probe.probe(ts, count_frames=False)
    assert prof.n_frames > 0
    assert prof.container == "mpegts"
    assert prof.codec == "mpeg2video"


def test_old_profile_defaults_backward_compatible():
    from panoptes.models.profile import VideoProfile
    p = VideoProfile(video_id="v", path="/x.mp4", n_frames=10, fps=25.0,
                     width=320, height=240)
    assert p.container == "" and p.codec == "" and p.audio_codec == ""
    assert p.stream_duration_s is None


# ---------------------------------------------------------------------------
# T010：真实 MIME 映射（禁写死 video/mp4）
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(("format_name", "expected"), [
    ("mov,mp4,m4a,3gp,3g2,mj2", "video/mp4"),
    ("matroska,webm", "video/x-matroska"),
    ("webm", "video/webm"),
    ("mpeg", "video/mpeg"),
    ("mpegts", "video/mp2t"),
    ("avi", "video/x-msvideo"),
    ("flv", "video/x-flv"),
    ("asf", "video/x-ms-asf"),
    ("wmv", "video/x-ms-asf"),
    ("ogg", "video/ogg"),
    ("rm", "application/vnd.rn-realmedia"),
    ("", "application/octet-stream"),
    ("totally_unknown_container", "application/octet-stream"),
])
def test_container_mime_mapping(format_name, expected):
    assert container_mime(format_name) == expected


def test_container_mime_webm_disambiguation():
    # matroska/webm 同家族：仅凭探测无法区分，.webm 后缀消歧（家族已实测确认）。
    assert container_mime("matroska,webm", filename="a.webm") == "video/webm"
    assert container_mime("matroska,webm", filename="a.mkv") == "video/x-matroska"
    assert container_mime("matroska,webm") == "video/x-matroska"


# ---------------------------------------------------------------------------
# T010：TimeoutExpired / 依赖缺失 → VideoProbeError（修裸 500）
# ---------------------------------------------------------------------------
def test_probe_timeout_becomes_video_probe_error(mp4, monkeypatch):
    def raise_timeout(cmd, *a, **k):
        raise subprocess.TimeoutExpired(cmd, k.get("timeout", 180.0))

    monkeypatch.setattr(probe.subprocess, "run", raise_timeout)
    with pytest.raises(VideoProbeError, match="超时"):
        probe.probe(mp4, count_frames=False)


def test_probe_missing_dependency_becomes_video_probe_error(mp4, monkeypatch):
    def raise_missing(cmd, *a, **k):
        raise FileNotFoundError(cmd[0])

    monkeypatch.setattr(probe.subprocess, "run", raise_missing)
    with pytest.raises(VideoProbeError, match="缺失"):
        probe.probe(mp4, count_frames=False)


def test_run_nonzero_still_video_probe_error(monkeypatch):
    class Proc:
        returncode = 1
        stderr = "moov atom not found"
        stdout = ""

    monkeypatch.setattr(probe.subprocess, "run", lambda *a, **k: Proc())
    with pytest.raises(VideoProbeError, match="moov atom not found"):
        probe._run(["ffprobe", "x"])  # noqa: SLF001


# ---------------------------------------------------------------------------
# T010：PTS 三源校准（VFR/偏差>2% 禁线性估算）
# ---------------------------------------------------------------------------
def test_measure_packet_pts_cfr(mp4):
    pts = measure_packet_pts(mp4)
    assert len(pts) == 50  # 2s × 25fps
    assert pts[0] == 0
    assert all(b > a for a, b in zip(pts, pts[1:], strict=False))
    assert classify_timebase_source(25.0, pts) == "verified_cfr"
    assert is_vfr_pts(pts) is False


def test_classify_vfr_pts():
    vfr = [0, 40_000, 80_000, 200_000, 240_000, 400_000]
    assert is_vfr_pts(vfr) is True
    assert classify_timebase_source(25.0, vfr) == "measured_packet_pts"


def test_classify_header_deviation_over_2pct():
    # 均匀 ~8.5fps PTS 但流声明 25fps（047 MPEG-PS 虚标场景）→ 必须实测 PTS。
    pts = [i * 117_647 for i in range(30)]
    assert is_vfr_pts(pts) is False
    assert classify_timebase_source(25.0, pts) == "measured_packet_pts"


def test_classify_no_pts_is_synthesized_fallback():
    assert classify_timebase_source(25.0, []) == "synthesized_fallback"
    assert classify_timebase_source(25.0, [0]) == "synthesized_fallback"


def test_calibrate_timebase_uses_pts(mp4):
    prof = probe.probe(mp4, count_frames=False)
    pts = measure_packet_pts(mp4)
    tb, source = calibrate_timebase(prof, pts)
    assert isinstance(tb, TimeBase)
    assert tb.pts_us == tuple(pts)
    assert source == "verified_cfr"
    tb2, source2 = calibrate_timebase(prof, None)
    assert source2 == "synthesized_fallback"
    # 完全相同的 CFR 内容 → 指纹一致（正确）；VFR 实测表必须产生新指纹 → 旧缓存失效。
    assert tb2.version == tb.version
    vfr = [0, 40_000, 80_000, 200_000, 240_000, 400_000]
    tb3, source3 = calibrate_timebase(prof, vfr)
    assert source3 == "measured_packet_pts"
    assert tb3.version != tb2.version


# ---------------------------------------------------------------------------
# T012：decode_frames 超时守卫 + 诚实错误归因
# ---------------------------------------------------------------------------
def test_decode_frames_timeout_attribution(mp4, monkeypatch):
    def raise_timeout(cmd, *a, **k):
        raise subprocess.TimeoutExpired(cmd, k.get("timeout", 120.0))

    monkeypatch.setattr(frames.subprocess, "run", raise_timeout)
    with pytest.raises(RuntimeError, match="超时"):
        frames.decode_frames(mp4, 0.0, 1.0, fps=2.0, width=320)


def test_decode_frames_missing_ffmpeg_attribution(mp4, monkeypatch):
    def raise_missing(cmd, *a, **k):
        raise FileNotFoundError(cmd[0])

    monkeypatch.setattr(frames.subprocess, "run", raise_missing)
    with pytest.raises(RuntimeError, match="缺失"):
        frames.decode_frames(mp4, 0.0, 1.0, fps=2.0, width=320)


def test_decode_frames_real(mp4):
    out = frames.decode_frames(mp4, 0.0, 1.0, fps=2.0, width=320)
    assert len(out) == 2
    assert out[0].shape[1] == 320
