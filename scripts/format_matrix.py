#!/usr/bin/env python3
"""格式接收矩阵跑者（056 T017 / FR-002 / SC-001）。

逐格式**实测**台账：受理（服务端解码验证口径）/ 归一化处置 / cv2 分析兼容
（1 帧经验门，非静态白名单）/ 拒绝原因。台账 JSONL 合
contracts/format-matrix.schema.json，落 var/format_matrix/（gitignore，
**媒体不入 Git**，demo_corpus 先例）。

两种模式：
- 合成夹具（默认）：ffmpeg lavfi 确定性生成 ≥20 容器/编码组合（2s 小视频，
  许可干净、CI 友好）；结果一律 provisional=true（宪法 VI：合成不等于真实验收）。
- 真实语料：--real /path/to/videoTest（22 段 MPEG-PS/VFR 等）；provisional=false。
  媒体只登记引用（videoTest:<file>），本体不复制进仓库。

用法::

    .venv/bin/python scripts/format_matrix.py                 # 合成矩阵
    .venv/bin/python scripts/format_matrix.py --real /Users/jameswang/Desktop/videoTest --limit 5
    .venv/bin/python scripts/format_matrix.py --no-timebase   # 跳过三口径时基实测

诚实纪律：
- 未实测格式不落台账、不宣称支持；编码器/封装器缺失记 generation_failures。
- browser_playable 恒 null（本脚本不做浏览器实测，不得以 true 冒充）。
- timebase_agreement_ms 未测 = null；实测 = 三口径（帧数/fps、容器时长、
  视频流时长）最大差（毫秒）。
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from datetime import date, datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
if str(REPO / "src") not in sys.path:
    sys.path.insert(0, str(REPO / "src"))

import jsonschema  # noqa: E402

from panoptes.media import normalize as norm  # noqa: E402
from panoptes.media.probe import VideoProbeError, probe  # noqa: E402

SCHEMA_PATH = REPO / "specs/056-huawei-cloud-readiness/contracts/format-matrix.schema.json"
DEFAULT_OUT = REPO / "var/format_matrix/ledger.jsonl"
DEFAULT_FIXTURES = REPO / "var/format_matrix/fixtures"

#: 合成夹具种子（确定性：同参数同输出）。id/扩展名/编码器/编码选项/音轨/尺寸。
SYNTHETIC_MATRIX: list[dict] = [
    {"id": "mp4_h264_faststart", "ext": "mp4", "vcodec": "libx264",
     "opts": ["-pix_fmt", "yuv420p", "-profile:v", "baseline", "-movflags", "+faststart"],
     "audio": "aac"},
    {"id": "mp4_h264_moov_end", "ext": "mp4", "vcodec": "libx264",
     "opts": ["-pix_fmt", "yuv420p"], "audio": "aac"},
    {"id": "mp4_hevc", "ext": "mp4", "vcodec": "libx265",
     "opts": ["-preset", "ultrafast", "-pix_fmt", "yuv420p", "-tag:v", "hvc1"], "audio": None},
    {"id": "mp4_mpeg4", "ext": "mp4", "vcodec": "mpeg4", "opts": ["-q:v", "5"], "audio": None},
    {"id": "mov_h264", "ext": "mov", "vcodec": "libx264",
     "opts": ["-pix_fmt", "yuv420p"], "audio": None},
    {"id": "mov_mjpeg", "ext": "mov", "vcodec": "mjpeg", "opts": ["-q:v", "3"], "audio": None},
    {"id": "mkv_h264", "ext": "mkv", "vcodec": "libx264",
     "opts": ["-pix_fmt", "yuv420p"], "audio": None},
    {"id": "mkv_vp9", "ext": "mkv", "vcodec": "libvpx-vp9",
     "opts": ["-b:v", "200k", "-deadline", "realtime", "-cpu-used", "8"], "audio": None},
    {"id": "webm_vp8", "ext": "webm", "vcodec": "libvpx",
     "opts": ["-b:v", "200k", "-deadline", "realtime", "-cpu-used", "8"], "audio": None},
    {"id": "webm_vp9", "ext": "webm", "vcodec": "libvpx-vp9",
     "opts": ["-b:v", "200k", "-deadline", "realtime", "-cpu-used", "8"], "audio": None},
    {"id": "avi_mpeg4", "ext": "avi", "vcodec": "mpeg4", "opts": ["-q:v", "5"], "audio": None},
    {"id": "avi_mjpeg", "ext": "avi", "vcodec": "mjpeg", "opts": ["-q:v", "3"], "audio": None},
    {"id": "flv_flv1", "ext": "flv", "vcodec": "flv", "opts": ["-pix_fmt", "yuv420p"],
     "audio": None},
    {"id": "ts_mpeg2", "ext": "ts", "vcodec": "mpeg2video", "opts": ["-b:v", "400k"],
     "audio": "mp2"},
    {"id": "ts_h264", "ext": "ts", "vcodec": "libx264",
     "opts": ["-pix_fmt", "yuv420p"], "audio": None},
    {"id": "mpg_mpeg1", "ext": "mpg", "vcodec": "mpeg1video", "opts": ["-b:v", "400k"],
     "audio": None},
    {"id": "mpg_mpeg2", "ext": "mpg", "vcodec": "mpeg2video", "opts": ["-b:v", "400k"],
     "audio": "mp2"},
    {"id": "3gp_h264", "ext": "3gp", "vcodec": "libx264",
     "opts": ["-pix_fmt", "yuv420p", "-profile:v", "baseline", "-level", "3.0"],
     "audio": None, "size": "176x144"},
    {"id": "3gp_mpeg4", "ext": "3gp", "vcodec": "mpeg4", "opts": ["-q:v", "5"],
     "audio": None, "size": "176x144"},
    {"id": "asf_wmv2", "ext": "asf", "vcodec": "wmv2", "opts": [], "audio": None},
    {"id": "wmv_wmv1", "ext": "wmv", "vcodec": "wmv1", "opts": [], "audio": None},
    {"id": "ogv_theora", "ext": "ogv", "vcodec": "libtheora", "opts": ["-q:v", "5"],
     "audio": None},
    {"id": "rm_rv10", "ext": "rm", "vcodec": "rv10", "opts": [], "audio": None,
     "size": "160x128"},
    {"id": "m4v_h264", "ext": "m4v", "vcodec": "libx264",
     "opts": ["-pix_fmt", "yuv420p"], "audio": None},
    {"id": "vob_mpeg2", "ext": "vob", "vcodec": "mpeg2video",
     "opts": ["-b:v", "400k", "-f", "vob"], "audio": None},
]

VIDEO_EXTS = {
    ".mp4", ".mov", ".mkv", ".webm", ".avi", ".flv", ".ts", ".m2ts", ".mts",
    ".m4v", ".3gp", ".3g2", ".mpg", ".mpeg", ".vob", ".rm", ".rmvb", ".asf",
    ".wmv", ".f4v", ".ogv", ".ogm", ".divx", ".mxf",
}


def _run(cmd: list[str], timeout: float = 120.0) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)


def ffmpeg_build_fingerprint() -> str:
    try:
        out = _run(["ffmpeg", "-version"], timeout=15.0).stdout.splitlines()[0]
    except (OSError, subprocess.TimeoutExpired, IndexError):
        return "ffmpeg-missing"
    return out.strip()


def opencv_build_fingerprint() -> str | None:
    try:
        import cv2
    except ImportError:
        return None
    return f"opencv-python {cv2.__version__}"


def available_encoders() -> set[str]:
    try:
        out = _run(["ffmpeg", "-hide_banner", "-encoders"], timeout=30.0).stdout
    except (OSError, subprocess.TimeoutExpired):
        return set()
    names: set[str] = set()
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[0].startswith("V"):
            names.add(parts[1])
    return names


def generate_fixture(spec: dict, fixtures_dir: Path) -> tuple[Path | None, str]:
    """确定性合成一个夹具。失败返回 (None, 原因)——诚实记录，不冒充已测。"""
    out = fixtures_dir / f"{spec['id']}.{spec['ext']}"
    size = spec.get("size", "160x120")
    cmd = [
        "ffmpeg", "-y", "-v", "error",
        "-f", "lavfi", "-i", f"testsrc2=size={size}:rate=25:duration=2",
    ]
    if spec.get("audio"):
        cmd += ["-f", "lavfi", "-i", "sine=frequency=440:duration=2"]
    cmd += ["-c:v", spec["vcodec"], *spec.get("opts", [])]
    if spec.get("audio"):
        cmd += ["-c:a", spec["audio"]]
    cmd += [str(out)]
    try:
        proc = _run(cmd, timeout=180.0)
    except subprocess.TimeoutExpired:
        return None, "generation timeout (180s)"
    except FileNotFoundError:
        return None, "ffmpeg missing"
    if proc.returncode != 0:
        return None, (proc.stderr or "").strip()[:300]
    return out, ""


def measure_sample(
    path: Path,
    *,
    sample_ref: str,
    provisional: bool,
    work_dir: Path,
    ffmpeg_build: str,
    opencv_build: str | None,
    measure_timebase: bool,
) -> dict:
    """对一个真实样本走完整受理/归一化/经验门实测，产出台账条目。"""
    entry: dict = {
        "container": "",
        "codec": "",
        "sample_ref": sample_ref,
        "upload_accepted": False,
        "disposition": "rejected_undecodable",
        "analysis_compatible": False,
        "browser_playable": None,  # 本脚本不做浏览器实测——不得以 true 冒充
        "reject_reason": None,
        "timebase_agreement_ms": None,
        "ffmpeg_build": ffmpeg_build,
        "opencv_build": opencv_build,
        "tested_at": date.today().isoformat(),
        "provisional": provisional,
    }
    try:
        prof = probe(path, count_frames=False)
    except VideoProbeError as exc:
        entry["reject_reason"] = norm._probe_error_code(exc)  # noqa: SLF001
        entry["container"] = "unknown"
        entry["codec"] = "unknown"
        return entry
    entry["container"] = prof.container or "unknown"
    entry["codec"] = prof.codec or "unknown"
    entry["upload_accepted"] = True  # 服务端解码验证通过（FR-001 受理权威）

    res = norm.normalize_video(path, work_dir=work_dir)
    entry["disposition"] = res.disposition
    if res.disposition in ("capability_gap", "rejected_undecodable"):
        entry["reject_reason"] = (
            res.provenance.get("capability_gap") or res.provenance.get("ingest_error")
        )
    target = res.output_path if res.output_path is not None else path
    entry["analysis_compatible"] = norm.cv2_one_frame_gate(target)

    if measure_timebase:
        try:
            full = probe(target, count_frames=True)
            sources = [
                full.duration_s,  # 解码帧数 / fps
                full.container_duration_s,  # 容器时长
                full.stream_duration_s,  # 视频流时长
            ]
            vals = [float(v) for v in sources if v is not None and v > 0]
            if len(vals) >= 2:
                entry["timebase_agreement_ms"] = round((max(vals) - min(vals)) * 1000.0, 1)
        except VideoProbeError:
            pass  # 未测 = null（诚实）
    return entry


def write_ledger(entries: list[dict], out_path: Path, schema: dict) -> int:
    """校验 + 按 sample_ref 合并（同引用重测覆盖旧记录），写 JSONL。"""
    existing: dict[str, dict] = {}
    if out_path.exists():
        for line in out_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                old = json.loads(line)
                existing[str(old.get("sample_ref"))] = old
            except json.JSONDecodeError:
                continue
    for entry in entries:
        jsonschema.validate(entry, schema)
        existing[entry["sample_ref"]] = entry
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8") as f:
        for entry in existing.values():
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return len(existing)


def main() -> int:
    ap = argparse.ArgumentParser(description="格式接收矩阵实测台账（056 T017）")
    ap.add_argument("--real", type=Path, default=None,
                    help="真实语料目录（如 /Users/jameswang/Desktop/videoTest）")
    ap.add_argument("--limit", type=int, default=0, help="真实模式最多测 N 个文件")
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT, help="台账 JSONL 路径")
    ap.add_argument("--fixtures-dir", type=Path, default=DEFAULT_FIXTURES,
                    help="合成夹具目录（var/ 下，媒体不入 Git）")
    ap.add_argument("--timebase", dest="timebase", action="store_true", default=None,
                    help="强制实测三口径时基差（合成默认开）")
    ap.add_argument("--no-timebase", dest="timebase", action="store_false",
                    help="跳过三口径时基实测（真实长视频默认跳过）")
    args = ap.parse_args()

    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    ffbuild = ffmpeg_build_fingerprint()
    cvbuild = opencv_build_fingerprint()
    if ffbuild == "ffmpeg-missing":
        print("BLOCKED: ffmpeg 缺失，无法实测格式矩阵", file=sys.stderr)
        return 2

    entries: list[dict] = []
    failures: list[dict] = []
    real_mode = args.real is not None
    measure_tb = args.timebase if args.timebase is not None else not real_mode

    with tempfile.TemporaryDirectory(prefix="format_matrix_") as td:
        work = Path(td)
        if real_mode:
            corpus = args.real
            if not corpus.is_dir():
                print(f"BLOCKED: 语料目录不存在：{corpus}", file=sys.stderr)
                return 2
            files = sorted(
                p for p in corpus.iterdir()
                if p.is_file() and p.suffix.lower() in VIDEO_EXTS
            )
            if args.limit > 0:
                files = files[: args.limit]
            if not files:
                print(f"BLOCKED: 目录内无视频文件：{corpus}", file=sys.stderr)
                return 2
            for p in files:
                ref = f"{corpus.name}:{p.name}"
                print(f"[real] {p.name} …", flush=True)
                entry = measure_sample(
                    p, sample_ref=ref, provisional=False, work_dir=work,
                    ffmpeg_build=ffbuild, opencv_build=cvbuild,
                    measure_timebase=measure_tb,
                )
                entries.append(entry)
                print(f"    -> {entry['disposition']} "
                      f"analysis_compatible={entry['analysis_compatible']}")
        else:
            args.fixtures_dir.mkdir(parents=True, exist_ok=True)
            encoders = available_encoders()
            for spec in SYNTHETIC_MATRIX:
                if encoders and spec["vcodec"] not in encoders:
                    failures.append({"id": spec["id"],
                                     "reason": f"encoder {spec['vcodec']} not in ffmpeg build"})
                    print(f"[synthetic] {spec['id']}: SKIP（编码器缺失，如实记录）")
                    continue
                path, err = generate_fixture(spec, args.fixtures_dir)
                if path is None:
                    failures.append({"id": spec["id"], "reason": err})
                    print(f"[synthetic] {spec['id']}: GEN-FAIL {err[:120]}")
                    continue
                ref = f"synthetic:056s1:{spec['id']}"
                entry = measure_sample(
                    path, sample_ref=ref, provisional=True, work_dir=work,
                    ffmpeg_build=ffbuild, opencv_build=cvbuild,
                    measure_timebase=measure_tb,
                )
                entries.append(entry)
                print(f"[synthetic] {spec['id']}: {entry['container']} / {entry['codec']} "
                      f"-> {entry['disposition']} "
                      f"analysis_compatible={entry['analysis_compatible']}")

    if not entries:
        print("BLOCKED: 零条目实测——不得宣称任何格式支持", file=sys.stderr)
        return 2
    total = write_ledger(entries, args.out, schema)
    dispositions: dict[str, int] = {}
    for e in entries:
        dispositions[e["disposition"]] = dispositions.get(e["disposition"], 0) + 1
    summary = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "mode": "real" if real_mode else "synthetic",
        "ffmpeg_build": ffbuild,
        "opencv_build": cvbuild,
        "measured_this_run": len(entries),
        "ledger_total": total,
        "dispositions": dispositions,
        "analysis_compatible": sum(1 for e in entries if e["analysis_compatible"]),
        "generation_failures": failures,
        "provisional_note": "合成夹具结果 provisional=true；真实语料实测后方可 false",
    }
    summary_path = args.out.parent / "summary.json"
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
                            encoding="utf-8")
    print(f"\n台账：{args.out}（本次 {len(entries)} 条 / 累计 {total} 条，合 schema）")
    print(f"处置分布：{dispositions}")
    if failures:
        print(f"生成失败（如实记录，未实测不宣称支持）：{len(failures)} 项 → summary.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
