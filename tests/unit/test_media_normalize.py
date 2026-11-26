"""056 T008：入库归一化单测（确定性 fixture 门，零模型调用）。

覆盖决策树五分支（asis/remux/transcode/capability_gap/rejected）、provenance 合
media-provenance.schema.json、损坏音轨 -an + dropped_reason、原件哈希不变、
remux 后重探、cv2 经验门 mock、本地 CPU 成本记录。
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import jsonschema
import pytest

from panoptes.media import normalize as norm
from panoptes.media.probe import probe

pytestmark = pytest.mark.unit

REPO = Path(__file__).resolve().parents[2]
SCHEMA = json.loads(
    (REPO / "specs/056-huawei-cloud-readiness/contracts/media-provenance.schema.json")
    .read_text(encoding="utf-8")
)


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
def fast_mp4(tmp_path_factory) -> Path:
    return _gen(tmp_path_factory.mktemp("norm") / "fast.mp4",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
                "-movflags", "+faststart")


@pytest.fixture(scope="module")
def slow_mp4(tmp_path_factory) -> Path:
    return _gen(tmp_path_factory.mktemp("norm") / "slow.mp4",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac")


@pytest.fixture(scope="module")
def mkv(tmp_path_factory) -> Path:
    return _gen(tmp_path_factory.mktemp("norm") / "clip.mkv",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac")


@pytest.fixture(scope="module")
def mpg(tmp_path_factory) -> Path:
    """MPEG-PS + mp2 音轨（047 实测语料的合成等价物）。"""
    return _gen(tmp_path_factory.mktemp("norm") / "clip.mpg",
                "-c:v", "mpeg2video", "-b:v", "400k", "-c:a", "mp2")


@pytest.fixture()
def work(tmp_path) -> Path:
    return tmp_path / "work"


def _validate(prov: dict) -> None:
    jsonschema.validate(prov, SCHEMA)


# ---------------------------------------------------------------------------
# 决策树五分支
# ---------------------------------------------------------------------------
def test_branch_asis_faststart_mp4(fast_mp4, work):
    sha = norm.file_sha256(fast_mp4)
    res = norm.normalize_video(fast_mp4, work_dir=work)
    assert res.disposition == "accepted_asis"
    assert res.ingest_status == "ready"
    assert res.output_path == fast_mp4  # 原件即分析就绪文件
    assert res.provenance["remuxed"] is False
    assert res.provenance["remux_mode"] == "none"
    assert res.provenance["normalized_sha256"] is None
    assert res.provenance["origin_sha256"] == sha
    assert res.cpu_cost["ffmpeg_calls"] == 0  # asis 零 ffmpeg 调用
    _validate(res.provenance)


def test_branch_remux_nonfaststart_mp4(slow_mp4, work):
    res = norm.normalize_video(slow_mp4, work_dir=work)
    assert res.disposition == "remuxed"
    assert res.ingest_status == "ready"
    assert res.provenance["remuxed"] is True
    assert res.provenance["remux_mode"] == "stream_copy_faststart"
    assert res.output_path is not None and res.output_path != slow_mp4
    assert norm.is_faststart(res.output_path)
    assert res.provenance["normalized_sha256"] == norm.file_sha256(res.output_path)
    assert res.provenance["analysis_sha256"] is None
    _validate(res.provenance)


def test_branch_remux_mkv(mkv, work):
    res = norm.normalize_video(mkv, work_dir=work)
    assert res.disposition == "remuxed"
    assert res.provenance["source_container"] == "matroska,webm"
    assert norm.is_faststart(res.output_path)
    # 视频流无损：编码不变
    assert res.profile.codec == "h264"
    _validate(res.provenance)


def test_branch_remux_mpegps(mpg, work):
    res = norm.normalize_video(mpg, work_dir=work)
    assert res.disposition == "remuxed"
    assert res.provenance["source_container"] == "mpeg"  # 真实容器，非扩展名
    assert res.profile.codec == "mpeg2video"  # stream copy 无损
    assert res.provenance["audio_status"] in ("ok", "dropped_broken")
    if res.provenance["audio_status"] == "dropped_broken":
        assert res.provenance["dropped_reason"]
    _validate(res.provenance)


def test_branch_transcode_analysis_copy(mkv, work, monkeypatch):
    # cv2 经验门 mock：仅原件不兼容（模拟 wheel 解码缺口），产物兼容。
    monkeypatch.setattr(norm, "cv2_one_frame_gate",
                        lambda p: Path(p).resolve() != mkv.resolve())
    res = norm.normalize_video(mkv, work_dir=work)
    assert res.disposition == "transcoded_analysis_copy"
    assert res.ingest_status == "ready"
    assert res.provenance["remux_mode"] == "transcode_h264_analysis_copy"
    assert res.provenance["analysis_sha256"] == norm.file_sha256(res.output_path)
    assert res.provenance["normalized_sha256"] is None
    assert res.profile.codec == "h264"  # H.264 分析副本
    assert res.output_path.name.endswith(".analysis.mp4")
    assert mkv.exists()  # 原件保留
    _validate(res.provenance)


def test_branch_capability_gap(mkv, work, monkeypatch):
    monkeypatch.setattr(norm, "cv2_one_frame_gate", lambda p: False)
    orig = norm._ffmpeg

    def fail_transcode(cmd, *, timeout):
        if "libx264" in cmd:
            return False, "simulated encoder failure"
        return orig(cmd, timeout=timeout)

    monkeypatch.setattr(norm, "_ffmpeg", fail_transcode)
    res = norm.normalize_video(mkv, work_dir=work)
    assert res.disposition == "capability_gap"
    assert res.ingest_status == "capability_gap"  # 诚实终态，不是 failed
    # 056 H6：原件保留并提供播放——output_path 指向原件，平台可受理而非删原件拒绝。
    assert res.output_path == mkv
    assert res.profile is not None and res.profile.path == str(mkv)
    assert res.provenance["capability_gap"] == "analysis_codec_incompatible"
    assert res.provenance["remuxed"] is False
    assert res.provenance["origin_sha256"] == norm.file_sha256(mkv)  # sha256 恒原件
    assert res.reject_reason
    # 双语分析受限声明（同批 zh/en）。
    assert res.analysis_limit_zh and res.analysis_limit_en
    assert mkv.exists()  # 原件从未被修改/删除
    _validate(res.provenance)


def test_branch_rejected_undecodable(tmp_path, work):
    bad = tmp_path / "broken.mp4"
    bad.write_bytes(b"this is not a video file" * 64)
    res = norm.normalize_video(bad, work_dir=work)
    assert res.disposition == "rejected_undecodable"
    assert res.ingest_status == "failed"
    assert res.output_path is None and res.profile is None
    assert res.provenance["ingest_error"] == "cloud.upload.reason.undecodable"
    assert res.provenance["origin_sha256"] == norm.file_sha256(bad)
    _validate(res.provenance)


# ---------------------------------------------------------------------------
# 损坏音轨：-an + dropped_reason
# ---------------------------------------------------------------------------
def test_broken_audio_dropped_with_reason(mpg, work, monkeypatch):
    monkeypatch.setattr(norm, "audio_decode_ok", lambda *a, **k: False)
    calls: list[list[str]] = []
    orig = norm._ffmpeg

    def spy(cmd, *, timeout):
        calls.append(list(cmd))
        return orig(cmd, timeout=timeout)

    monkeypatch.setattr(norm, "_ffmpeg", spy)
    res = norm.normalize_video(mpg, work_dir=work)
    assert res.disposition == "remuxed"
    assert res.provenance["audio_status"] == "dropped_broken"
    assert res.provenance["dropped_reason"] == "broken_mp2_decode_error"
    remux_cmds = [c for c in calls if "+faststart" in c]
    assert remux_cmds, "必须发生 remux"
    assert "-an" in remux_cmds[0]
    assert "0:a:0" not in remux_cmds[0]  # 不映射损坏音轨
    assert res.profile.has_audio is False  # 重探确认产物无音轨
    _validate(res.provenance)


def test_healthy_audio_kept(mpg, work):
    res = norm.normalize_video(mpg, work_dir=work)
    assert res.provenance["audio_status"] == "ok"
    assert res.provenance["dropped_reason"] is None
    assert res.profile.has_audio is True


# ---------------------------------------------------------------------------
# 原件不可变 + remux 后重探
# ---------------------------------------------------------------------------
def test_origin_hash_immutable(slow_mp4, work):
    before = norm.file_sha256(slow_mp4)
    mtime = slow_mp4.stat().st_mtime_ns
    res = norm.normalize_video(slow_mp4, work_dir=work)
    assert norm.file_sha256(slow_mp4) == before
    assert slow_mp4.stat().st_mtime_ns == mtime  # 原件连写都没被写
    assert res.provenance["origin_sha256"] == before
    assert res.provenance["normalized_sha256"] != before


def test_remux_reprobes_output(slow_mp4, work):
    res = norm.normalize_video(slow_mp4, work_dir=work)
    assert res.disposition == "remuxed"
    # 重探档案必须指向产物（047 实测：remux 改变 avg_frame_rate，必须重探）
    assert res.profile is not None
    assert res.profile.path == str(res.output_path)
    assert "mp4" in res.profile.container
    fresh = probe(res.output_path, count_frames=False)
    assert res.profile.n_frames == fresh.n_frames


def test_same_dir_work_keeps_origin_immutable(tmp_path):
    # work_dir 与原件同目录也安全：产物命名不同，原件绝不覆盖。
    origin = _gen(tmp_path / "clip.mp4",
                  "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac")
    before = norm.file_sha256(origin)
    mtime = origin.stat().st_mtime_ns
    res = norm.normalize_video(origin, work_dir=tmp_path)
    assert res.disposition == "remuxed"
    assert res.output_path is not None
    assert res.output_path != origin and res.output_path.parent == tmp_path
    assert norm.file_sha256(origin) == before
    assert origin.stat().st_mtime_ns == mtime


# ---------------------------------------------------------------------------
# cv2 经验门是实测入口（可 mock）+ CPU 成本
# ---------------------------------------------------------------------------
def test_cv2_gate_is_called(fast_mp4, work, monkeypatch):
    seen: list[str] = []
    orig = norm.cv2_one_frame_gate

    def spy(p):
        seen.append(str(p))
        return orig(p)

    monkeypatch.setattr(norm, "cv2_one_frame_gate", spy)
    norm.normalize_video(fast_mp4, work_dir=work)
    assert str(fast_mp4) in seen  # 经验门必须真的被调用（非静态白名单）


def test_cpu_cost_recorded(slow_mp4, work):
    res = norm.normalize_video(slow_mp4, work_dir=work)
    cost = res.cpu_cost
    assert cost["model_calls"] == 0  # 确定性零模型调用
    assert cost["ffmpeg_calls"] >= 1
    assert cost["wall_s"] >= 0.0
    assert cost["cpu_s"] >= 0.0
    assert "probe" in cost["stages"] and "reprobe" in cost["stages"]
    assert cost["children_cpu_s"] is None or cost["children_cpu_s"] >= 0.0


def test_gate_real_measurement_on_mpegps(mpg):
    # 经验门实测值必须与 cv2 真实解码一致（不是推断）。
    import cv2
    cap = cv2.VideoCapture(str(mpg))
    ok, frame = cap.read()
    cap.release()
    assert norm.cv2_one_frame_gate(mpg) == bool(ok and frame is not None)
