"""入库归一化（056 US1 T011，承接 047 T007）：任意格式 → 分析就绪媒体。

**确定性、零模型调用**（宪法 II/III）：全部判定来自 ffprobe 实测 + cv2 实测
1 帧经验门（非静态编码白名单——opencv wheel 的 FFmpeg 构建与系统 ffmpeg 不同，
047 R1 已证 MPEG-PS H.264 过 ffprobe 却坏 cv2）。

决策树（056 data-model §3.3）::

    真实容器(format_name) + 编码(codec_name)
    ├─ 解码失败/无视频流 ────────────────▶ rejected_undecodable（诚实拒绝）
    ├─ cv2 1帧实测兼容
    │   ├─ mp4/mov 且 faststart ─────────▶ accepted_asis
    │   └─ 其他容器/非 faststart ────────▶ remuxed（-c:v copy -movflags +faststart；
    │                                      损坏音轨 -an 并声明 dropped_reason）
    └─ cv2 不兼容
        ├─ 转码 H.264 yuv420p 成功 ──────▶ transcoded_analysis_copy（原件保留）
        └─ 失败 ─────────────────────────▶ capability_gap（原件保留并提供播放，
                                           分析受限显式声明，诚实终态）

纪律：
- **原件不可变**：本模块从不写输入路径；`origin_sha256` 恒为原件全量内容哈希，
  归一化/分析副本哈希各自独立（落 storage_objects 由平台层负责）。
- **remux 后必须重探**（047 实测：remux 会改变 avg_frame_rate）。
- provenance blob 遵 contracts/media-provenance.schema.json（additionalProperties
  false，只写契约字段）；失败不得写成成功/未检出（宪法 V）。
- 记录本地 CPU 成本（墙钟 + 本进程 CPU + 子进程 CPU + ffmpeg 调用数），零 token。
"""

from __future__ import annotations

import hashlib
import subprocess
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator

from ..models.profile import VideoProfile
from .probe import VideoProbeError, probe

#: 决策树终态（与 format-matrix.schema.json disposition 枚举一致）。
DISPOSITIONS = (
    "accepted_asis",
    "remuxed",
    "transcoded_analysis_copy",
    "capability_gap",
    "rejected_undecodable",
)

#: mp4/mov 家族（可 stream-copy 进 MP4 的 ISO BMFF 容器）。
_MP4_FAMILY_TOKENS = {"mp4", "mov", "m4v", "3gp", "3g2", "mj2"}


@dataclass
class NormalizeResult:
    """一次归一化的完整事实。`output_path` 是分析就绪文件（asis 时即原件）。

    056 H6：`capability_gap` 终态 `output_path` **指向原件**（原件保留并提供播放，
    平台按"可播放·分析受限"受理，不得删原件拒绝）；`analysis_limit_zh/en` 给出
    双语分析受限声明（其它终态为空串）。provenance blob 仍遵契约 schema
    （additionalProperties false），声明不进 blob。
    """

    disposition: str
    ingest_status: str  # ready | capability_gap | failed
    output_path: Path | None
    profile: VideoProfile | None  # 输出文件的（重）探测档案；rejected 时 None
    provenance: dict[str, Any]
    cpu_cost: dict[str, Any]
    reject_reason: str | None = None
    analysis_limit_zh: str = ""
    analysis_limit_en: str = ""


def file_sha256(path: str | Path, chunk_mb: int = 4) -> str:
    """全量内容 SHA-256（64 hex）。原件哈希唯一口径——不用 probe.video_hash
    的头部截断哈希（那是缓存键，不是内容证明）。"""
    h = hashlib.sha256()
    chunk = max(1, chunk_mb) * 1024 * 1024
    with Path(path).open("rb") as f:
        while True:
            block = f.read(chunk)
            if not block:
                break
            h.update(block)
    return h.hexdigest()


def cv2_one_frame_gate(path: str | Path) -> bool:
    """分析解码器经验门：cv2 实测能否解出 1 帧。**实测，不是白名单推断。**"""
    try:
        import cv2
    except ImportError:
        return False
    cap = cv2.VideoCapture(str(path))
    try:
        if not cap.isOpened():
            return False
        ok, frame = cap.read()
        return bool(ok and frame is not None and getattr(frame, "size", 0) > 0)
    finally:
        cap.release()


def is_faststart(path: str | Path) -> bool:
    """ISO BMFF 顶层 moov 是否在 mdat 之前（可拖拽点播的前提）。

    非 ISO 容器/解析不出 → False（诚实：不能声称 faststart）。
    """
    p = Path(path)
    try:
        size = p.stat().st_size
        moov: int | None = None
        mdat: int | None = None
        with p.open("rb") as f:
            pos = 0
            while pos + 8 <= size:
                f.seek(pos)
                header = f.read(8)
                if len(header) < 8:
                    break
                box_size = int.from_bytes(header[:4], "big")
                box_type = header[4:8]
                header_len = 8
                if box_size == 1:
                    ext = f.read(8)
                    if len(ext) < 8:
                        break
                    box_size = int.from_bytes(ext, "big")
                    header_len = 16
                elif box_size == 0:
                    box_size = size - pos
                if box_size < header_len:
                    break
                if box_type == b"moov" and moov is None:
                    moov = pos
                elif box_type == b"mdat" and mdat is None:
                    mdat = pos
                if moov is not None and mdat is not None:
                    break
                pos += box_size
        if moov is None or mdat is None:
            return False
        return moov < mdat
    except OSError:
        return False


def _ffmpeg(cmd: list[str], *, timeout: float) -> tuple[bool, str]:
    """有界 ffmpeg 调用：超时/依赖缺失/非零退出都归因为 (False, 原因)。"""
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return False, f"ffmpeg timeout after {timeout:.0f}s"
    except FileNotFoundError:
        return False, "ffmpeg missing or not executable"
    if proc.returncode != 0:
        return False, (proc.stderr or "").strip()[:400]
    return True, ""


def audio_decode_ok(path: str | Path, *, timeout: float = 30.0) -> bool:
    """音轨健康实测：解码前 1 秒音频。失败 = 损坏（remux 时安全丢弃并声明）。"""
    ok, _ = _ffmpeg(
        ["ffmpeg", "-v", "error", "-t", "1", "-i", str(path),
         "-map", "0:a:0", "-f", "null", "-"],
        timeout=timeout,
    )
    return ok


def _children_cpu_s() -> float | None:
    try:
        import resource
    except ImportError:  # pragma: no cover (non-POSIX)
        return None
    usage = resource.getrusage(resource.RUSAGE_CHILDREN)
    return usage.ru_utime + usage.ru_stime


class _Cost:
    """本地 CPU 成本账（零模型调用；子进程 CPU 经 RUSAGE_CHILDREN 计入）。"""

    def __init__(self) -> None:
        self.wall0 = time.monotonic()
        self.cpu0 = time.process_time()
        self.child0 = _children_cpu_s()
        self.ffmpeg_calls = 0
        self.stages: dict[str, float] = {}

    @contextmanager
    def stage(self, name: str) -> Iterator[None]:
        t0 = time.monotonic()
        try:
            yield
        finally:
            self.stages[name] = round(self.stages.get(name, 0.0) + time.monotonic() - t0, 4)

    def snapshot(self) -> dict[str, Any]:
        child_now = _children_cpu_s()
        child_delta = (
            round(child_now - self.child0, 4)
            if child_now is not None and self.child0 is not None
            else None
        )
        return {
            "wall_s": round(time.monotonic() - self.wall0, 4),
            "cpu_s": round(time.process_time() - self.cpu0, 4),
            "children_cpu_s": child_delta,
            "ffmpeg_calls": self.ffmpeg_calls,
            "model_calls": 0,
            "stages": dict(self.stages),
        }


def _probe_error_code(exc: VideoProbeError) -> str:
    """VideoProbeError → 既有双语 i18n 原因码（不新增用户可见字符串）。"""
    if getattr(exc, "dependency_missing", False):
        return "cloud.upload.probe_dependency_missing"
    text = str(exc)
    if "没有视频流" in text:
        return "cloud.upload.reason.no_video_stream"
    if "超时" in text:
        return "cloud.upload.reason.probe_timeout"
    if "缺失" in text:
        return "cloud.upload.probe_dependency_missing"
    return "cloud.upload.reason.undecodable"


def _base_provenance(origin_sha256: str) -> dict[str, Any]:
    return {
        "source_container": "",
        "remuxed": False,
        "remux_mode": "none",
        "audio_status": "none",
        "dropped_reason": None,
        "origin_sha256": origin_sha256,
        "normalized_sha256": None,
        "analysis_sha256": None,
        "capability_gap": None,
        "ingest_error": None,
    }


def normalize_video(
    path: str | Path,
    *,
    work_dir: str | Path,
    origin_sha256: str | None = None,
    remux_timeout_s: float = 300.0,
    transcode_timeout_s: float = 900.0,
) -> NormalizeResult:
    """按决策树把任意输入归一化为分析就绪媒体。**原件从不被修改。**

    Args:
        work_dir: 归一化/分析副本输出目录（必须与原件不同目录）。
        origin_sha256: 原件全量哈希（平台已算则透传；否则本函数全量读盘计算）。
        remux_timeout_s / transcode_timeout_s: 子进程硬超时（诚实归因，不挂死）。
    """
    origin = Path(path)
    work = Path(work_dir)
    work.mkdir(parents=True, exist_ok=True)
    cost = _Cost()
    sha = origin_sha256 or file_sha256(origin)
    prov = _base_provenance(sha)

    def _result(disposition: str, ingest_status: str, output: Path | None,
                profile: VideoProfile | None, reason: str | None = None, *,
                analysis_limit_zh: str = "", analysis_limit_en: str = "") -> NormalizeResult:
        return NormalizeResult(
            disposition=disposition, ingest_status=ingest_status,
            output_path=output, profile=profile, provenance=prov,
            cpu_cost=cost.snapshot(), reject_reason=reason,
            analysis_limit_zh=analysis_limit_zh, analysis_limit_en=analysis_limit_en,
        )

    # 1) 快探：真实容器/编码（零额外子进程的表面化字段）。
    with cost.stage("probe"):
        try:
            prof = probe(origin, count_frames=False)
        except VideoProbeError as exc:
            code = _probe_error_code(exc)
            prov["ingest_error"] = code
            return _result("rejected_undecodable", "failed", None, None, str(exc))
    prov["source_container"] = prof.container

    # 2) 音轨健康实测（损坏 → 后续 -an 安全丢弃并声明）。
    audio_status = "none"
    dropped_reason: str | None = None
    if prof.has_audio:
        with cost.stage("audio_check"):
            if audio_decode_ok(origin):
                audio_status = "ok"
            else:
                audio_status = "dropped_broken"
                dropped_reason = f"broken_{prof.audio_codec or 'audio'}_decode_error"
    prov["audio_status"] = audio_status
    prov["dropped_reason"] = dropped_reason

    # 3) cv2 经验门（实测 1 帧）。
    with cost.stage("cv2_gate"):
        compatible = cv2_one_frame_gate(origin)

    tokens = {t.strip() for t in prof.container.split(",")}
    mp4_family = bool(tokens & _MP4_FAMILY_TOKENS)

    # 4) 决策树。
    if compatible and mp4_family and ("mp4" in tokens or "mov" in tokens):
        with cost.stage("faststart_check"):
            faststart = is_faststart(origin)
        if faststart:
            return _result("accepted_asis", "ready", origin, prof)

    if compatible:
        remux_out = work / f"{origin.stem}.normalized.mp4"
        if remux_out.resolve() == origin.resolve():
            raise ValueError("work_dir 不得与原件同路径（原件不可变）")
        ok, used_an, remux_err = _remux(
            origin, remux_out, audio_status=audio_status, cost=cost,
            timeout=remux_timeout_s,
        )
        if ok:
            if used_an and audio_status == "ok":
                # 健康音轨但 MP4 封装不收（copy/aac 均失败）→ 诚实声明丢弃。
                prov["audio_status"] = "dropped_broken"
                prov["dropped_reason"] = f"audio_remux_failed: {remux_err[:160]}"
            with cost.stage("reprobe"):
                try:
                    prof2 = probe(remux_out, count_frames=False)
                except VideoProbeError as exc:
                    prof2 = None
                    remux_err = str(exc)
            if prof2 is not None and cv2_one_frame_gate(remux_out):
                prov["remuxed"] = True
                prov["remux_mode"] = "stream_copy_faststart"
                prov["normalized_sha256"] = file_sha256(remux_out)
                return _result("remuxed", "ready", remux_out, prof2)
        # remux 失败/重探失败/产物仍不兼容 → 落到转码分析副本分支（原件保留）。

    # 5) cv2 不兼容（或 remux 不可行）→ H.264 yuv420p 分析副本。
    analysis_out = work / f"{origin.stem}.analysis.mp4"
    if analysis_out.resolve() == origin.resolve():
        raise ValueError("work_dir 不得与原件同路径（原件不可变）")
    with cost.stage("transcode"):
        ok, err = _transcode(
            origin, analysis_out, audio_status=audio_status, cost=cost,
            timeout=transcode_timeout_s,
        )
    if ok and cv2_one_frame_gate(analysis_out):
        with cost.stage("reprobe"):
            try:
                prof3 = probe(analysis_out, count_frames=False)
            except VideoProbeError:
                prof3 = None
        if prof3 is not None:
            prov["remuxed"] = True
            prov["remux_mode"] = "transcode_h264_analysis_copy"
            prov["analysis_sha256"] = file_sha256(analysis_out)
            if audio_status == "ok":
                prov["audio_status"] = "ok"  # 转码副本音轨转 AAC 保留
            return _result("transcoded_analysis_copy", "ready", analysis_out, prof3)
        ok, err = False, "analysis copy re-probe failed"

    # 6) 转码失败/不可行 → capability_gap（诚实终态：原件保留并提供播放，分析受限）。
    #    output_path 指向原件：平台按"可播放·分析受限"受理（i18n cloud.ingest.capability_gap），
    #    不得当成 failed 删原件 + 422。原件 sha256 恒原件（prov["origin_sha256"]）。
    prov["capability_gap"] = "analysis_codec_incompatible"
    return _result(
        "capability_gap", "capability_gap", origin, prof,
        err or "analysis transcode failed",
        analysis_limit_zh="原件保留并提供播放；分析解码器不兼容且未产出分析副本，帧级分析受限。",
        analysis_limit_en=("Original kept and offered for playback; the analysis decoder is "
                           "incompatible and no analysis copy was produced, so frame-level "
                           "analysis is limited."),
    )


def _remux(
    origin: Path, out: Path, *, audio_status: str, cost: _Cost, timeout: float
) -> tuple[bool, bool, str]:
    """无损 stream-copy + faststart。返回 (成功, 是否弃音轨, 最后错误)。

    音轨阶梯（确定性、有界）：损坏 → 直接 -an；健康 → copy → aac → -an。
    视频流恒 `-c:v copy`（无损）。
    """
    if audio_status == "ok":
        attempts: list[list[str]] = [
            ["-map", "0:a:0", "-c:a", "copy"],
            ["-map", "0:a:0", "-c:a", "aac", "-b:a", "128k"],
            ["-an"],
        ]
    else:
        attempts = [["-an"]]
    last_err = ""
    for audio_opts in attempts:
        cmd = [
            "ffmpeg", "-y", "-v", "error", "-i", str(origin),
            "-map", "0:v:0", *audio_opts,
            "-c:v", "copy", "-movflags", "+faststart", str(out),
        ]
        cost.ffmpeg_calls += 1
        ok, err = _ffmpeg(cmd, timeout=timeout)
        if ok:
            return True, audio_opts == ["-an"], ""
        last_err = err
    return False, False, last_err


def _transcode(
    origin: Path, out: Path, *, audio_status: str, cost: _Cost, timeout: float
) -> tuple[bool, str]:
    """H.264 yuv420p 分析副本（cv2/浏览器通用）。原件保留，音轨损坏则 -an。"""
    audio_opts = (
        ["-map", "0:a:0", "-c:a", "aac", "-b:a", "128k"]
        if audio_status == "ok"
        else ["-an"]
    )
    cmd = [
        "ffmpeg", "-y", "-v", "error", "-i", str(origin),
        "-map", "0:v:0", *audio_opts,
        "-c:v", "libx264", "-pix_fmt", "yuv420p",
        "-preset", "veryfast", "-crf", "20",
        "-movflags", "+faststart", str(out),
    ]
    cost.ffmpeg_calls += 1
    return _ffmpeg(cmd, timeout=timeout)


__all__ = [
    "DISPOSITIONS",
    "NormalizeResult",
    "audio_decode_ok",
    "cv2_one_frame_gate",
    "file_sha256",
    "is_faststart",
    "normalize_video",
]
