"""取证工具环（spec 022）：把"看"拆成 agent 可以反复调用的一组确定性工具。

人看视频不是一次性抽帧：**先扫全片 → 觉得哪儿不对 → 倒回去换一种看法**。
这里把"换一种看法"落成四个工具，全部本地计算、零 token；只有最后"看图说话"花 token。

| 工具 | 用途 |
|---|---|
| `scan` | 粗看：区间内均匀取样（≤12 帧），先找"大概在哪" |
| `zoom` | 小目标/细节：裁切 + 放大 + 连续帧 |
| `dense_frames` | 快速动作/接触：短区间高帧率连续帧 |
| `motion_map` | 哪里在动、动了多久：帧差曲线，**零模型调用** |
| `posture` | 疑似倒地：YOLOX 人框几何启发式（**不是关键点**） |
| `pose` | 摔倒/翻越/持械：人体关键点（缺模型时显式 unavailable） |

约束（写死在 spec）：一轮一个工具、≤12 帧、不可用时如实降级。
"""

from __future__ import annotations

import base64
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import cv2

from .roi_focus import FocusRegion, extract_focus_frames


@dataclass
class Doubt:
    """"我不确定什么" —— 工具选择的唯一输入。"""

    kind: str = "motion"          # motion | small_object | fast | pose
    t_start: float = 0.0
    t_end: float = 0.0
    bbox: tuple[int, int, int, int] | None = None
    coordinate_space: str = "pixel_xywh"
    note: str = ""
    #: 032：帧数不再由调用点写死 12。0 = 用工具默认；调用方按"时长 × fps"算。
    max_frames: int = 0
    #: 显式帧率（>0 时优先于按帧数反推）；用于"我就要 8fps 看这 3 秒"。
    fps: float = 0.0


@dataclass
class Evidence:
    """一次工具调用的产出：帧 + 可追溯的元信息。"""

    tool: str
    frames_b64: list[str] = field(default_factory=list)
    timestamps: list[float] = field(default_factory=list)
    note: str = ""
    unavailable: str = ""
    meta: dict[str, Any] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return bool(self.frames_b64) and not self.unavailable


def choose_tool(doubt: Doubt) -> str:
    """疑点 → 工具。规则的顺序就是"先本地、后视觉"的优先级。"""
    kind = str(doubt.kind or "motion")
    if kind == "scan":
        return "scan"
    if kind == "posture":
        return "posture"
    if kind == "pose":
        return "pose"
    if kind == "small_object":
        return "zoom"
    if kind == "fast":
        return "dense_frames"
    return "motion_map" if doubt.bbox is None else "zoom"


def _video_meta(path: Path) -> tuple[int, int, float]:
    cap = cv2.VideoCapture(str(path))
    try:
        w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
        h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 25.0)
        return w, h, fps
    finally:
        cap.release()


def tool_scan(video: str | Path, doubt: Doubt, *, max_frames: int = 12,
              fps: float = 0.0) -> Evidence:
    """粗看：区间内均匀取样，先找"大概在哪"；不做结论，只给帧与时间戳。"""
    from ..media import frames as frames_mod

    path = Path(str(video))
    cap = cv2.VideoCapture(str(path))
    try:
        if not cap.isOpened():
            return Evidence(tool="scan", unavailable="视频无法解码")
        fps_src = float(cap.get(cv2.CAP_PROP_FPS) or 25.0)
        total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        duration = total / max(1.0, fps_src)
    finally:
        cap.release()
    if duration <= 0:
        return Evidence(tool="scan", unavailable="视频没有可用帧")
    t0 = max(0.0, float(doubt.t_start or 0.0))
    t1 = min(duration, float(doubt.t_end or duration))
    if t1 <= t0:
        t0, t1 = 0.0, duration
    span = max(0.4, t1 - t0)
    # 均匀取样：帧率按"帧数 / 区间"算，但不低于 0.5fps（长视频只取概览）。
    fps = float(fps) if float(fps or 0) > 0 else max(0.5, min(4.0, float(max_frames) / span))
    try:
        extracted = frames_mod.extract(path, t0, span, fps=fps, width=640,
                                       dedup=False, max_frames=max_frames)
    except Exception as exc:  # noqa: BLE001 - 工具失败必须显式降级
        return Evidence(tool="scan", unavailable=f"{type(exc).__name__}")
    stamps = [round(t0 + float(t), 3) for t in (extracted.timestamps or [])]
    return Evidence(tool="scan", frames_b64=list(extracted.b64_jpegs),
                    timestamps=stamps, note=f"全段均匀 {len(stamps)} 帧",
                    meta={"fps": round(fps, 2), "t0": t0, "t1": t1,
                          "coverage_note": "均匀取样，不代表没有漏掉短事件"})


def _resolve_roi(doubt: Doubt, width: int, height: int) -> tuple[int, int, int, int, str]:
    """Resolve an explicit ROI; never substitute a central crop for a missing target."""
    if doubt.bbox is None:
        raise ValueError("roi_required")
    values = [float(value) for value in doubt.bbox]
    if len(values) != 4 or any(value != value for value in values):
        raise ValueError("roi_invalid")
    space = str(doubt.coordinate_space or "pixel_xywh").strip().lower()
    if space not in {"pixel_xywh", "pixel_xyxy", "normalized_xywh", "normalized_xyxy"}:
        raise ValueError("roi_coordinate_space_invalid")
    if space.startswith("normalized_"):
        values = [values[0] * width, values[1] * height, values[2] * width, values[3] * height]
    if space.endswith("_xyxy"):
        x0, y0, x1, y1 = values
        x, y, bw, bh = x0, y0, x1 - x0, y1 - y0
    else:
        x, y, bw, bh = values
    if bw <= 0 or bh <= 0:
        raise ValueError("roi_empty")
    x0, y0 = max(0, int(round(x))), max(0, int(round(y)))
    x1 = min(width, int(round(x + bw)))
    y1 = min(height, int(round(y + bh)))
    if x1 <= x0 or y1 <= y0:
        raise ValueError("roi_out_of_bounds")
    return x0, y0, x1 - x0, y1 - y0, space


def tool_zoom(video: str | Path, doubt: Doubt, *, max_frames: int = 12,
              fps: float = 0.0) -> Evidence:
    """裁切 + 放大 + 连续帧：回答"这块到底是啥"。"""
    path = Path(str(video))
    w, h, _fps = _video_meta(path)
    if w <= 0 or h <= 0:
        return Evidence(tool="zoom", unavailable="视频无法解码")
    try:
        x, y, bw, bh, space = _resolve_roi(doubt, w, h)
    except ValueError as exc:
        return Evidence(tool="zoom", unavailable=str(exc))
    note = "按明确 ROI/目标框裁切"
    region = FocusRegion(x=x, y=y, w=bw, h=bh,
                         t_start=float(doubt.t_start), t_end=float(doubt.t_end),
                         area_ratio=(bw * bh) / float(max(1, w * h)), reason="doubt")
    frames, stamps, scale = extract_focus_frames(
        path, region, frame_w=w, frame_h=h,
        fps=float(fps) if float(fps or 0) > 0 else 6.0, max_frames=max_frames)
    return Evidence(tool="zoom", frames_b64=frames, timestamps=stamps, note=note,
                    meta={"scale": scale, "region": [x, y, bw, bh],
                          "coordinate_space": space,
                          "t0": stamps[0] if stamps else None,
                          "t1": stamps[-1] if stamps else None})


def tool_dense_frames(video: str | Path, doubt: Doubt, *, max_frames: int = 12,
                      fps: float = 0.0) -> Evidence:
    """短区间高帧率连续帧：回答"那一瞬间到底发生了什么"。"""
    from ..media import frames as frames_mod

    path = Path(str(video))
    w, h, _fps = _video_meta(path)
    if w <= 0:
        return Evidence(tool="dense_frames", unavailable="视频无法解码")
    t0 = max(0.0, float(doubt.t_start))
    span = max(0.4, float(doubt.t_end) - t0)
    fps = float(fps) if float(fps or 0) > 0 else min(12.0, max(4.0, max_frames / span))
    try:
        extracted = frames_mod.extract(path, t0, span, fps=fps, width=640,
                                       dedup=False, max_frames=max_frames)
    except Exception as exc:  # noqa: BLE001 - 工具失败必须显式降级
        return Evidence(tool="dense_frames", unavailable=f"{type(exc).__name__}")
    stamps = [round(t0 + float(t), 3) for t in (extracted.timestamps or [])]
    return Evidence(tool="dense_frames", frames_b64=list(extracted.b64_jpegs),
                    timestamps=stamps, note=f"{fps:.1f}fps 连续帧",
                    meta={"fps": round(fps, 2), "t0": stamps[0] if stamps else t0,
                          "t1": stamps[-1] if stamps else t0})


def tool_motion_map(video: str | Path, doubt: Doubt, *, points: int = 24) -> Evidence:
    """帧差曲线 + 峰值时刻：**零模型调用**，用来决定"值不值得看图"。"""
    path = Path(str(video))
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        return Evidence(tool="motion_map", unavailable="视频无法解码")
    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 25.0)
        total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        duration = total / max(1.0, fps)
        t0 = max(0.0, float(doubt.t_start) if doubt.t_end else 0.0)
        t1 = min(duration, float(doubt.t_end) or duration)
        if t1 <= t0:
            t0, t1 = 0.0, duration
        step = max(1, int(round((t1 - t0) * fps / max(2, points))))
        prev = None
        curve: list[list[float]] = []
        idx = int(t0 * fps)
        end = int(t1 * fps)
        while idx < end:
            cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
            ok, frame = cap.read()
            if not ok:
                break
            small = cv2.cvtColor(cv2.resize(frame, (320, 180)), cv2.COLOR_BGR2GRAY)
            if prev is not None:
                diff = cv2.absdiff(small, prev)
                curve.append([round(idx / fps, 2), round(float((diff > 25).mean()), 4)])
            prev = small
            idx += step
        if not curve:
            return Evidence(tool="motion_map", unavailable="没有可用帧")
        peak = max(curve, key=lambda item: item[1])
        note = (f"运动峰值 {peak[1]:.1%} 出现在 {peak[0]:.2f}s（共 {len(curve)} 个采样点）")
        return Evidence(tool="motion_map", note=note,
                        meta={"curve": curve[:60], "peak_t": peak[0], "peak_ratio": peak[1],
                              "t0": t0, "t1": t1})
    finally:
        cap.release()


def _posture_verdict(ratios: list[float]) -> str:
    """框几何 → 粗判；只认"连续多帧明显变扁"，不做关键点推断。"""
    values = [r for r in ratios if r and r > 0]
    if len(values) < 2:
        return "unknown"
    flat = sum(1 for r in values if r < 1.10)
    tall = sum(1 for r in values if r >= 1.40)
    if flat >= 2 and flat >= tall:
        return "possible_lying"
    if tall >= max(2, len(values) // 2):
        return "standing"
    return "unknown"


def tool_posture(video: str | Path, doubt: Doubt, *, max_frames: int = 12) -> Evidence:
    """疑似倒地：YOLOX person 框的高宽比塌缩。**不是关键点姿态**，方法必须外显。"""
    try:
        from ..smallmodel.detector import YoloXDetector

        detector = YoloXDetector("var/models/yolox_s.onnx", conf_threshold=0.25,
                                 vehicles_only=False)
    except Exception as exc:  # noqa: BLE001
        return Evidence(tool="posture", unavailable=f"{type(exc).__name__}")
    if not detector.available:
        return Evidence(tool="posture",
                        unavailable=f"检测器不可用：{detector.error or 'yolox_s.onnx 缺失'}")

    path = Path(str(video))
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        return Evidence(tool="posture", unavailable="视频无法解码")
    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 25.0)
        total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        duration = total / max(1.0, fps)
        t0 = max(0.0, float(doubt.t_start or 0.0))
        t1 = min(duration, float(doubt.t_end or duration))
        if t1 <= t0:
            t0, t1 = 0.0, duration
        count = max(2, min(12, int(max_frames)))
        times = [t0 + (t1 - t0) * i / (count - 1) for i in range(count)]
        ratios: list[float] = []
        kept: list[tuple[float, object]] = []
        first_frame = None
        for index, t_s in enumerate(times):
            cap.set(cv2.CAP_PROP_POS_MSEC, t_s * 1000.0)
            ok, frame = cap.read()
            if not ok or frame is None:
                continue
            if first_frame is None:
                first_frame = frame
            persons = [d for d in detector.detect(frame, t_s=t_s, frame_index=index)
                       if d.label == "person" and float(d.confidence) >= 0.25]
            if not persons:
                continue
            best = max(persons, key=lambda d: float(d.bbox[2]) * float(d.bbox[3]))
            w = max(1.0, float(best.bbox[2]))
            h = max(1.0, float(best.bbox[3]))
            ratio = h / w
            ratios.append(ratio)
            if ratio < 1.10:
                kept.append((t_s, frame))
        if not ratios:
            frames: list[str] = []
            if first_frame is not None:
                ok, buf = cv2.imencode(".jpg", first_frame)
                if ok:
                    frames = [base64.b64encode(buf.tobytes()).decode("ascii")]
            return Evidence(tool="posture", frames_b64=frames,
                            note="未检测到人形，无法判断姿态",
                            meta={"method": "bbox_geometry_heuristic",
                                  "verdict": "unknown", "samples": 0})
        verdict = _posture_verdict(ratios)
        show = kept[:4] if kept else []
        if not show and first_frame is not None:
            show = [(times[0], first_frame)]
        frames_b64: list[str] = []
        for _t, frame in show:
            ok, buf = cv2.imencode(".jpg", frame)
            if ok:
                frames_b64.append(base64.b64encode(buf.tobytes()).decode("ascii"))
        return Evidence(
            tool="posture", frames_b64=frames_b64,
            note=("疑似倒地（框几何启发式）" if verdict == "possible_lying"
                  else "未见倒地迹象（框几何启发式）" if verdict == "standing"
                  else "框几何不足以判断"),
            meta={
                "method": "bbox_geometry_heuristic",
                "verdict": verdict,
                "samples": len(ratios),
                "ratios": [round(r, 2) for r in ratios[:12]],
                "note": "只用了检测框高宽比，不是人体关键点；不能据此判定摔倒",
            },
        )
    finally:
        cap.release()


def tool_pose(video: str | Path, doubt: Doubt, **_kw) -> Evidence:
    """人体关键点。当前 `perception/pose.py` 是空壳 → 必须显式 unavailable。"""
    try:
        from ..perception import pose as pose_mod

        estimator = getattr(pose_mod, "estimate", None)
        result = estimator(None) if callable(estimator) else None
    except Exception:  # noqa: BLE001
        result = None
    if not result:
        return Evidence(tool="pose", unavailable="姿态模型未配置（perception/pose 仍是空壳）")
    return Evidence(tool="pose", note="姿态可用")


TOOLS: dict[str, Callable[..., Evidence]] = {
    "scan": tool_scan,
    "zoom": tool_zoom,
    "dense_frames": tool_dense_frames,
    "motion_map": tool_motion_map,
    "posture": tool_posture,
    "pose": tool_pose,
}


def run(video: str | Path, doubt: Doubt) -> Evidence:
    """按疑点选工具并执行；工具异常一律转成 unavailable（不抛给上层）。"""
    name = choose_tool(doubt)
    fn = TOOLS.get(name)
    if fn is None:
        return Evidence(tool=name, unavailable=f"未注册的工具 {name}")
    wanted: dict[str, float] = {}
    if int(getattr(doubt, "max_frames", 0) or 0) > 0:
        wanted["max_frames"] = int(doubt.max_frames)
    if float(getattr(doubt, "fps", 0.0) or 0.0) > 0:
        wanted["fps"] = float(doubt.fps)
    # 只有工具真的接受这两个参数时才传（motion_map/posture 签名不同）。
    import inspect

    params = inspect.signature(fn).parameters
    accepts_kwargs = any(p.kind is p.VAR_KEYWORD for p in params.values())
    kwargs = {k: v for k, v in wanted.items() if accepts_kwargs or k in params}
    try:
        return fn(video, doubt, **kwargs)
    except Exception as exc:  # noqa: BLE001 - 工具失败不得打断分析
        return Evidence(tool=name, unavailable=f"{type(exc).__name__}: {str(exc)[:120]}")


def describe(evidence: Evidence, lang: str = "zh") -> str:
    """给视觉调用的前置说明：只描述这块，不要推断区域外。"""
    span = ""
    if evidence.timestamps:
        span = f"{evidence.timestamps[0]:.2f}–{evidence.timestamps[-1]:.2f}s"
    if lang == "en":
        return (f"These are {evidence.tool} evidence frames of one region ({span}, "
                f"{len(evidence.frames_b64)} frames). The timestamps are absolute seconds from "
                "the start of the video (e.g. 302.9–310.6s); quote them as given, never renumber "
                "from 0. Describe only what is visible inside; never infer outside the crop; "
                "say 'cannot tell' when unclear.")
    return (f"这是一组 `{evidence.tool}` 取证帧（{span}，{len(evidence.frames_b64)} 帧），"
            "时间戳是视频绝对时间（例如 302.9–310.6s），引用时必须沿用这些秒数，不要从 0 重新编号。"
            "只描述这块区域/这段区间里看得见的内容；禁止推断区域外；看不清就写'看不清'。")


def meta_line(evidence: Evidence, lang: str = "zh") -> str:
    """回答里那句"我看了什么"（FR-004 可追溯）。"""
    if evidence.unavailable:
        return (f"（{evidence.tool} 不可用：{evidence.unavailable}）" if lang == "zh"
                else f" ({evidence.tool} unavailable: {evidence.unavailable})")
    span = (f"{evidence.timestamps[0]:.1f}–{evidence.timestamps[-1]:.1f}s"
            if evidence.timestamps else "—")
    extra = ""
    if evidence.tool == "zoom" and evidence.meta.get("scale"):
        extra = f"，放大 {evidence.meta['scale']}×"
    if evidence.tool == "dense_frames" and evidence.meta.get("fps"):
        extra = f"，{evidence.meta['fps']}fps"
    return (f"（{evidence.tool}：{span}，{len(evidence.frames_b64)} 帧{extra}）" if lang == "zh"
            else f" ({evidence.tool}: {span}, {len(evidence.frames_b64)} frames{extra})")
