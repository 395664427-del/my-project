"""检测 + 跟踪 stage（033 · T028）：全画幅 2fps 的零 token 本地产线。

**做什么**：按 `chunk_s` 把视频切成块，每块抽 2fps 帧 → 全画幅 YOLOX 检测 →
块内 `agent/tools/track.track_window`（复用 `perception/mot`）建轨 → 写
`tracks.json`。切片检测不在这里用：切片是给候选窗放大看的，全画幅才有完整上下文。

四条纪律：

1. **块边界必须显式**：轨道 ID 是块内分配的（`c<块号>:<局部ID>`），本 stage
   **不做跨块 stitching**；每一块在结束时刻记一条 `chunk_boundary` break，明确
   "这里不声明同一实体连续"，绝不静默拼成一条长轨。
2. **质量门不达标就不写 ready**：检测覆盖率必须 **100%**
   （`processed_frames / expected_frames == 1.0`），轨迹连续率
   `1 - breaks_count / max(1, detections_count)` 必须 ≥ 0.5。任一失败，
   `run_stage` 会把 stage 记 `failed` 并保留质量报告。
3. **0 轨迹不能算 100%**：没有检测框时不给连续率（`None`）——仓库的
   `check_track_continuity` 明确要求"空轨迹既不是 0% 也不是 100%"，因此这类视频
   的 detect stage 会是 failed；这是如实降级，不是漏写。
4. **缺能力就抛错**：没有检测权重（`PANOPTES_LOOP_DETECTOR`，默认
   `var/models/yolox_s.onnx`）、检测器不可用、抽帧失败、检测/跟踪抛异常，一律抛
   `DetectUnavailable`（中英双语原因），由 `run_stage` 落 `failed`——**不写 ready**。

已知局限（写进产物 `note_*`，别当能力）：

- 帧来自 `media.frames.extract`（dedup=False）：帧左上角带**烧录时间戳**（该模块给
  视觉调用用的证据帧契约），检测输入里会有这行小字；对 6 类路用户检测影响很小，
  但它是真实存在的像素污染；
- `track_window` 以 `gmc=False` 运行（2fps 下 ORB 全局运动补偿收益低、成本高），
  相机大幅平移会被记成断档或换 ID，属于**保守失败**而非静默合并；
- 2fps 意味着只采样，不覆盖连续帧；断档判定与接触级时序不适用于本产物。
"""

from __future__ import annotations

import base64
import os
from typing import Any, Callable, Mapping, Sequence

from . import quality as quality_mod
from .artifacts import ArtifactStore
from .stages import StageRun, stage_key
from .store import CatalogStore

STAGE_NAME = "detect"
STAGE_VERSION = "1"
ARTIFACT = "tracks"

#: 采样与分块默认值（与任务/规格一致）。
DEFAULT_FPS = 2.0
DEFAULT_CHUNK_S = 120.0
DEFAULT_WIDTH = 640

#: 默认检测权重与覆盖用的环境变量（与 `agent/loop/adapters` 的 T113 接线同口径）。
DEFAULT_DETECTOR = "var/models/yolox_s.onnx"
DETECTOR_ENV = "PANOPTES_LOOP_DETECTOR"

#: 轨迹连续率门槛（FR：≥0.5）。
MIN_TRACK_CONTINUITY = 0.5

class DetectUnavailable(RuntimeError):
    """检测/抽帧依赖缺失或运行失败。双语原因由 `run_stage` 落进 `record.error`。"""

    def __init__(self, code: str, zh: str, en: str) -> None:
        super().__init__(f"{code}: {zh} | {en}")
        self.code = str(code)
        self.zh = str(zh)
        self.en = str(en)


# ---------------------------------------------------------------------------
# 分块与幂等参数
# ---------------------------------------------------------------------------
def params_hash(*, fps: float = DEFAULT_FPS, chunk_s: float = DEFAULT_CHUNK_S,
                width: int = DEFAULT_WIDTH) -> str:
    """影响产物的参数指纹（进 `stage_key`：改 fps 就必然重跑）。"""
    return (f"fps={float(fps):g};chunk_s={float(chunk_s):g};"
            f"width={int(width)}")


def plan_chunks(duration_s: Any, *, fps: float = DEFAULT_FPS,
                chunk_s: float = DEFAULT_CHUNK_S) -> list[dict[str, Any]]:
    """把时长切成块，并给出每块**期望**采样帧数（覆盖率的分子/分母）。

    期望帧数按块四舍五入到整帧——默认抽帧按块向 ffmpeg 请求 `duration*fps` 帧，
    所以"期望"必须与请求一致，否则覆盖率会因取整口径不同而假失败。
    """
    duration = float(duration_s)
    step = float(chunk_s)
    rate = float(fps)
    if duration <= 0:
        raise DetectUnavailable(
            "duration_invalid", f"视频时长无效（{duration_s!r}），无法规划分块",
            f"invalid video duration ({duration_s!r}); cannot plan chunks")
    if step <= 0 or rate <= 0:
        raise ValueError("chunk_s 与 fps 必须为正")
    chunks: list[dict[str, Any]] = []
    index = 0
    start = 0.0
    while start < duration - quality_mod.EPS:
        end = min(duration, start + step)
        span = max(0.0, end - start)
        chunks.append({
            "index": index,
            "t_start": round(start, 6),
            "t_end": round(end, 6),
            "expected_frames": max(0, int(round(span * rate))),
        })
        index += 1
        start = end
    return chunks


# ---------------------------------------------------------------------------
# 默认抽帧 / 默认检测器
# ---------------------------------------------------------------------------
def _decode_b64_jpegs(payloads: Sequence[str]) -> list[Any]:
    """base64 JPEG → BGR ndarray（解不出的帧直接丢，不补假帧）。"""
    import cv2
    import numpy as np

    images: list[Any] = []
    for payload in payloads or []:
        try:
            raw = np.frombuffer(base64.b64decode(payload), dtype=np.uint8)
            image = cv2.imdecode(raw, cv2.IMREAD_COLOR)
        except Exception:  # noqa: BLE001 - 单帧坏数据不拖垮整块
            image = None
        if image is not None:
            images.append(image)
    return images


def default_frames_fn(chunk: Mapping[str, Any]) -> tuple[list[Any], list[float]]:
    """默认抽帧：`media.frames.extract`（2fps、dedup=False、max_frames=期望帧数）。

    返回 `(frames_bgr, 绝对时间戳)`。`extract` 抛错由调用方翻成双语失败原因。
    """
    from ..media import frames as frames_mod

    start = float(chunk.get("t_start") or 0.0)
    end = float(chunk.get("t_end") or 0.0)
    fps = float(chunk.get("fps") or DEFAULT_FPS)
    width = int(chunk.get("width") or DEFAULT_WIDTH)
    expected = max(1, int(chunk.get("expected_frames") or 1))
    duration = max(0.05, end - start)
    got = frames_mod.extract(
        str(chunk.get("path") or ""), start, duration,
        fps=fps, width=width, dedup=False, max_frames=expected,
    )
    images = _decode_b64_jpegs(list(getattr(got, "b64_jpegs", []) or []))
    times = [round(start + float(ts), 6)
             for ts in list(getattr(got, "timestamps", []) or [])]
    if len(times) != len(images):
        times = [round(start + index / fps, 6) for index in range(len(images))]
    return images, times


def load_detector(path: str | None = None) -> Any:
    """本机 YOLOX 检测器；权重缺失/加载失败抛 `DetectUnavailable`（双语）。"""
    from ..perception.detector import YoloXRoadUserDetector
    from ..smallmodel.detector import resolve_model_path

    raw = str(path or os.environ.get(DETECTOR_ENV, DEFAULT_DETECTOR)).strip()
    resolved = resolve_model_path(raw)
    if not resolved.exists():
        raise DetectUnavailable(
            "detector_missing",
            f"检测权重不存在：{resolved}（可用 {DETECTOR_ENV} 指定）",
            f"detector weights are missing: {resolved} (set {DETECTOR_ENV} to override)")
    detector = YoloXRoadUserDetector(str(resolved), conf_threshold=0.15,
                                     nms_threshold=0.45)
    if not bool(getattr(detector, "available", False)):
        notes = "; ".join(getattr(detector, "notes", []) or []) or "load failed"
        raise DetectUnavailable(
            "detector_unavailable", f"检测器不可用：{notes}",
            f"detector is unavailable: {notes}")
    return detector


# ---------------------------------------------------------------------------
# 产物
# ---------------------------------------------------------------------------
def _resolve_frames(raw: Any) -> tuple[list[Any], list[float] | None]:
    """`frames_fn` 可返回帧序列或 `(帧序列, 时间戳)`。"""
    if isinstance(raw, tuple) and len(raw) == 2:
        frames, times = raw
        frames = list(frames or [])
        times = [float(t) for t in list(times or [])]
        return frames, (times if len(times) == len(frames) else None)
    return list(raw or []), None


def _detector_name(detector: Any) -> str:
    return str(getattr(detector, "model_id", "") or type(detector).__name__)


def build_artifact(
    *,
    path: str,
    duration_s: float,
    detector: Any,
    fps: float = DEFAULT_FPS,
    chunk_s: float = DEFAULT_CHUNK_S,
    width: int = DEFAULT_WIDTH,
    frames_fn: Callable[[Mapping[str, Any]], Any] | None = None,
    content_hash: str = "",
) -> dict[str, Any]:
    """跑完所有块并组装 `tracks.json` payload。缺能力/异常都抛 `DetectUnavailable`。"""
    from ..agent.tools import track as track_tool

    plans = plan_chunks(duration_s, fps=fps, chunk_s=chunk_s)
    get_frames = frames_fn or default_frames_fn
    chunks: list[dict[str, Any]] = []
    detections_total = 0
    processed_total = 0

    for plan in plans:
        chunk_input = {
            **plan,
            "path": path,
            "fps": float(fps),
            "width": int(width),
        }
        try:
            raw = get_frames(chunk_input)
        except DetectUnavailable:
            raise
        except Exception as exc:  # noqa: BLE001 - 抽帧失败必须可归因，不写半份产物
            raise DetectUnavailable(
                "frames_unavailable",
                f"第 {plan['index']} 块抽帧失败（{plan['t_start']:.2f}-"
                f"{plan['t_end']:.2f}s）：{type(exc).__name__}: {exc}",
                f"frame extraction failed for chunk {plan['index']} "
                f"({plan['t_start']:.2f}-{plan['t_end']:.2f}s): "
                f"{type(exc).__name__}: {exc}") from exc
        frames, times = _resolve_frames(raw)
        chunk: dict[str, Any] = {
            "index": int(plan["index"]),
            "t_start": float(plan["t_start"]),
            "t_end": float(plan["t_end"]),
            "expected_frames": int(plan["expected_frames"]),
            "frames": len(frames),
            "tracks": [],
            "breaks": [],
        }
        if not frames:
            # 空块不硬建轨：如实记原因，交给覆盖率门判 failed。
            chunk["reason_code"] = "frames_unavailable"
            chunks.append(chunk)
            continue
        if times is None:
            times = [round(chunk["t_start"] + i / float(fps), 6)
                     for i in range(len(frames))]

        per_frame: list[list[Any]] = []
        for index, frame in enumerate(frames):
            t_s = float(times[index]) if index < len(times) else round(
                chunk["t_start"] + index / float(fps), 6)
            global_index = int(round(t_s * float(fps)))
            try:
                found = detector.detect(frame, t_s=t_s, frame_index=global_index) or []
            except Exception as exc:  # noqa: BLE001 - 检测器异常让 stage failed
                raise DetectUnavailable(
                    "detect_failed",
                    f"检测器在第 {global_index} 帧（{t_s:.2f}s）失败："
                    f"{type(exc).__name__}: {exc}",
                    f"the detector failed on frame {global_index} at {t_s:.2f}s: "
                    f"{type(exc).__name__}: {exc}") from exc
            per_frame.append(list(found))
            detections_total += len(per_frame[-1])

        try:
            tracked = track_tool.track_window(
                frames,
                span={"t_start": chunk["t_start"], "t_end": chunk["t_end"]},
                detections=per_frame, fps=float(fps), gmc=False)
        except Exception as exc:  # noqa: BLE001 - 跟踪异常同样让 stage failed
            raise DetectUnavailable(
                "track_failed",
                f"第 {chunk['index']} 块建轨失败：{type(exc).__name__}: {exc}",
                f"tracking failed for chunk {chunk['index']}: "
                f"{type(exc).__name__}: {exc}") from exc
        if not tracked.get("available"):
            raise DetectUnavailable(
                "track_unavailable",
                f"第 {chunk['index']} 块跟踪不可用："
                f"{tracked.get('reason') or tracked.get('reason_code') or 'unknown'}",
                f"tracking is unavailable for chunk {chunk['index']}: "
                f"{tracked.get('reason_en') or tracked.get('reason_code') or 'unknown'}")

        for local in tracked.get("tracks") or []:
            prefixed = f"c{chunk['index']}:{local.get('track_id')}"
            # 框的 frame_index 由 `track_window` 给的是**块内**下标；本产物对外
            # 只认全局时间轴（`t` 是绝对秒），所以按 t*fps 重算全局帧号，
            # 避免下游把块内第 3 帧当全片第 3 帧。
            boxes: list[dict[str, Any]] = []
            for box in local.get("boxes") or []:
                item = dict(box)
                try:
                    item["frame_index"] = int(round(
                        float(item.get("t") or 0.0) * float(fps)))
                except (TypeError, ValueError):
                    pass
                boxes.append(item)
            breaks = [
                dict(item, track_id=prefixed, scope="track")
                for item in (local.get("breaks") or [])
            ]
            chunk["breaks"].extend(breaks)
            chunk["tracks"].append({
                "track_id": prefixed,
                "local_id": local.get("track_id"),
                "class_name": str(local.get("class_name") or ""),
                "t_start": local.get("t_start"),
                "t_end": local.get("t_end"),
                "boxes": boxes,
                "breaks": breaks,
                "reid_count": int(local.get("reid_count") or 0),
                "support": local.get("support"),
                "state": local.get("state"),
            })
        for cut in tracked.get("scene_cuts") or []:
            chunk["breaks"].append({
                "at_s": cut.get("at_s"),
                "reason": "scene_cut",
                "scope": "window",
                "reason_zh": cut.get("reason_zh") or "场景切换：跟踪已重置",
                "reason_en": cut.get("reason_en") or "scene cut: the tracker was reset",
            })
        if int(plan["index"]) < len(plans) - 1:
            # T028 硬要求：块边界是"不声明连续"的显式断点，不是静默拼接点。
            chunk["breaks"].append({
                "at_s": round(float(plan["t_end"]), 6),
                "reason": "chunk_boundary",
                "scope": "chunk",
                "reason_zh": ("块边界：轨道 ID 按块分配，本块与下一块之间不声明"
                              "同一实体连续（未做跨块 stitching）"),
                "reason_en": ("chunk boundary: track ids are chunk-local; no "
                              "cross-chunk identity continuity is claimed here"),
            })
        chunks.append(chunk)
        processed_total += len(frames)

    breaks_total = sum(len(item["breaks"]) for item in chunks)
    tracks_total = sum(len(item["tracks"]) for item in chunks)
    expected_total = sum(int(item["expected_frames"]) for item in chunks)
    # 0 检测框 → 连续率无定义（空轨迹既不是 0% 也不是 100%），交给质量门判 failed。
    continuity: float | None = None
    if detections_total > 0:
        continuity = round(min(1.0, max(0.0, 1.0 - breaks_total / float(detections_total))), 6)
    return {
        "method": "detect_track.v1",
        "fps": round(float(fps), 6),
        "chunk_s": round(float(chunk_s), 6),
        "width": int(width),
        "detector": {"name": _detector_name(detector), "available": True},
        "tracker": {"engine": "perception.mot", "method": "perception.mot.v1",
                    "gmc": False},
        "chunks": chunks,
        "tracks_count": tracks_total,
        "detections_count": detections_total,
        "breaks_count": breaks_total,
        "track_continuity_rate": continuity,
        "coverage": {
            "expected_frames": expected_total,
            "processed_frames": processed_total,
            "fps": round(float(fps), 6),
        },
        "content_hash": str(content_hash or ""),
        "note_zh": ("2fps 全画幅采样；轨迹按块分配 ID，块边界与断档都记 break，"
                    "未做跨块 stitching；帧带烧录时间戳（media.frames 证据帧契约）"),
        "note_en": ("2fps full-frame sampling; track ids are chunk-local and breaks are "
                    "recorded at chunk boundaries and gaps; no cross-chunk stitching; "
                    "frames carry the burned-in timestamp from media.frames"),
    }


# ---------------------------------------------------------------------------
# 质量门
# ---------------------------------------------------------------------------
def _as_int(value: Any) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number


def detect_coverage(processed_frames: Any, expected_frames: Any) -> quality_mod.QualityCheck:
    """检测覆盖率门：`processed / expected == 1.0`（T028 自定义门）。"""
    expected = _as_int(expected_frames)
    processed = _as_int(processed_frames)
    if expected is None or expected <= 0:
        return quality_mod.QualityCheck(
            name="detect_coverage", ok=False, value=None, threshold=1.0, unit="ratio",
            note_zh=f"期望帧数无效（{expected_frames!r}），无法判定检测覆盖",
            note_en=(f"expected frame count is invalid ({expected_frames!r}); cannot "
                     "judge detection coverage"))
    if processed is None or processed < 0:
        return quality_mod.QualityCheck(
            name="detect_coverage", ok=False, value=None, threshold=1.0, unit="ratio",
            note_zh=f"已处理帧数无效（{processed_frames!r}），不能当成 100%",
            note_en=(f"processed frame count is invalid ({processed_frames!r}); that "
                     "is not 100%"))
    ratio = processed / expected
    ok = abs(ratio - 1.0) <= quality_mod.EPS
    warning_zh = ("；处理帧数超过期望，疑似重复抽帧"
                  if ratio > 1.0 + quality_mod.EPS else "")
    warning_en = ("; more frames were processed than expected, possibly double sampling"
                  if ratio > 1.0 + quality_mod.EPS else "")
    return quality_mod.QualityCheck(
        name="detect_coverage", ok=ok, value=round(ratio, 6), threshold=1.0,
        unit="ratio",
        note_zh=(f"检测覆盖 {ratio * 100:.3f}%（{processed}/{expected} 帧，门槛 100%）"
                 f"{warning_zh}"),
        note_en=(f"detection coverage {ratio * 100:.3f}% ({processed}/{expected} frames, "
                 f"threshold 100%){warning_en}"),
    )


def quality_checks(artifact: Mapping[str, Any]) -> list[quality_mod.QualityCheck]:
    """T028 的两道门：检测覆盖 100% + 轨迹连续率 ≥0.5。"""
    coverage = artifact.get("coverage") or {}
    return [
        detect_coverage(coverage.get("processed_frames"),
                        coverage.get("expected_frames")),
        quality_mod.check_track_continuity(
            artifact.get("track_continuity_rate"), MIN_TRACK_CONTINUITY),
    ]


# ---------------------------------------------------------------------------
# stage 入口
# ---------------------------------------------------------------------------
def run_detect(
    store: CatalogStore,
    artifacts: ArtifactStore,
    *,
    path: str,
    content_hash: str = "",
    profile: Any = None,
    fps: float = DEFAULT_FPS,
    chunk_s: float = DEFAULT_CHUNK_S,
    detector: Any = None,
    frames_fn: Callable[[Mapping[str, Any]], Any] | None = None,
    width: int = DEFAULT_WIDTH,
) -> StageRun:
    """执行/跳过检测+跟踪 stage；返回 `StageRun`（失败/跳过都不写 ready）。"""
    if profile is None:
        from ..film import probe as film_probe

        profile = film_probe.probe_film(path)
    sha = str(content_hash or getattr(profile, "content_hash", "") or "")
    key = stage_key(sha, STAGE_NAME, STAGE_VERSION,
                    params_hash=params_hash(fps=fps, chunk_s=chunk_s, width=width))

    def _build() -> dict[str, Any]:
        duration = float(getattr(profile, "duration_s", 0.0) or 0.0)
        if duration <= 0:
            raise DetectUnavailable(
                "duration_invalid",
                f"视频时长无效（{getattr(profile, 'duration_s', None)!r}），无法检测",
                f"invalid video duration ({getattr(profile, 'duration_s', None)!r}); "
                "cannot run detection")
        made = detector if detector is not None else load_detector()
        if not bool(getattr(made, "available", False)):
            notes = "; ".join(getattr(made, "notes", []) or []) or "not available"
            raise DetectUnavailable(
                "detector_unavailable", f"检测器不可用：{notes}",
                f"detector is unavailable: {notes}")
        artifact = build_artifact(
            path=path, duration_s=duration, detector=made,
            fps=fps, chunk_s=chunk_s, width=width,
            frames_fn=frames_fn, content_hash=sha,
        )
        artifacts.write(ARTIFACT, artifact)
        return artifact

    return store.run_stage(STAGE_NAME, key, _build, version=STAGE_VERSION,
                           gate=quality_checks)


__all__ = [
    "ARTIFACT",
    "DEFAULT_CHUNK_S",
    "DEFAULT_DETECTOR",
    "DEFAULT_FPS",
    "DEFAULT_WIDTH",
    "DETECTOR_ENV",
    "DetectUnavailable",
    "MIN_TRACK_CONTINUITY",
    "STAGE_NAME",
    "STAGE_VERSION",
    "build_artifact",
    "default_frames_fn",
    "detect_coverage",
    "load_detector",
    "params_hash",
    "plan_chunks",
    "quality_checks",
    "run_detect",
]
