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
import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import cv2

from .roi_focus import FocusRegion, extract_focus_frames

# ── ROI 契约（模型能传什么，后端就认什么） ─────────────────────────────────
# 工具参数 `roi` 是 JSON object，模型会传下面这些形状之一；后端逐个认，不猜：
#
#   {'bbox': [x1, y1, x2, y2]}           → xyxy（左上角、右下角）
#   {'x': x, 'y': y, 'w': w, 'h': h}      → xywh（左上角、宽、高）
#   {'x0':..,'y0':..,'x1':..,'y1':..}     → xyxy
#   {'left':..,'top':..,'width':..,'height':..} → xywh
#   [x1, y1, x2, y2]（四元组）             → 布局与坐标系由 coordinate_space 决定
#
# 坐标系 `coordinate_space`：
#   'pixel'      解码帧的真实像素
#   'normalized' 0–1 归一化（与缩略图基准无关，最稳）
#   'percent'    0–100 百分比
#   也接受带布局后缀的写法：pixel_xywh / pixel_xyxy / normalized_xywh /
#   normalized_xyxy / percent_xywh / percent_xyxy。
#
# 失败一律带**可判定原因码**（roi_*）+ 中英双语说明：越界/非法绝不静默裁一个
# "差不多"的位置（宪法 V 诚实降级）。
ROI_SPACES: tuple[str, ...] = ("pixel", "normalized", "percent")
ROI_LAYOUTS: tuple[str, ...] = ("xyxy", "xywh")

_SPACE_ALIASES: dict[str, str] = {
    "pixel": "pixel", "pixels": "pixel", "px": "pixel",
    "normalized": "normalized", "normalised": "normalized",
    "norm": "normalized", "relative": "normalized", "rel": "normalized",
    "percent": "percent", "percentage": "percent", "pct": "percent",
}
_LAYOUT_ALIASES: dict[str, str] = {
    "xyxy": "xyxy", "x1y1x2y2": "xyxy", "ltrb": "xyxy",
    "xywh": "xywh", "ltwh": "xywh", "x_y_w_h": "xywh",
}

_ROI_REQUIRED_ZH = (
    "zoom 需要明确的 ROI：请给出 roi={'bbox': [x1, y1, x2, y2]}（左上—右下）或 "
    "roi={'x': x, 'y': y, 'w': w, 'h': h}（左上+宽高），并用 coordinate_space 标明 "
    "pixel（解码帧像素）/ normalized（0–1）/ percent（0–100）。不会默认裁中央区域。"
)
_ROI_REQUIRED_EN = (
    "zoom needs an explicit ROI: pass roi={'bbox': [x1, y1, x2, y2]} (top-left, "
    "bottom-right) or roi={'x': x, 'y': y, 'w': w, 'h': h} (top-left + size), and set "
    "coordinate_space to pixel (decoded frame pixels) / normalized (0-1) / percent "
    "(0-100). No central crop is ever substituted."
)
_ROI_SHAPE_ZH = (
    "ROI 形状不认识：只支持 {'bbox': [x1,y1,x2,y2]}、{'x','y','w','h'}、"
    "{'x0','y0','x1','y1'}、{'left','top','width','height'} 或 4 个数字的列表；"
    "收到的是 {received}。"
)
_ROI_SHAPE_EN = (
    "Unrecognised ROI shape: only {'bbox': [x1,y1,x2,y2]}, {'x','y','w','h'}, "
    "{'x0','y0','x1','y1'}, {'left','top','width','height'} or a 4-number list are "
    "accepted; got {received}."
)
_ROI_VALUE_ZH = "ROI 数值非法：四个坐标必须是有限数字（不能是字符串、None、NaN 或无穷）。"
_ROI_VALUE_EN = ("Invalid ROI values: the four coordinates must be finite numbers "
                 "(not strings, None, NaN or infinity).")
_ROI_SPACE_ZH = (
    "未知 coordinate_space：只支持 pixel（解码帧像素）、normalized（0–1）、"
    "percent（0–100），或带布局后缀的 pixel_xywh / pixel_xyxy / normalized_xywh / "
    "normalized_xyxy / percent_xywh / percent_xyxy；收到的是 '{received}'。"
)
_ROI_SPACE_EN = (
    "Unknown coordinate_space: only pixel (decoded frame pixels), normalized (0-1), "
    "percent (0-100), or the layout-suffixed forms pixel_xywh / pixel_xyxy / "
    "normalized_xywh / normalized_xyxy / percent_xywh / percent_xyxy are accepted; "
    "got '{received}'."
)


class RoiError(ValueError):
    """ROI 契约违规：原因码可判定 + 中英双语说明。"""

    def __init__(self, code: str, detail_zh: str = "", detail_en: str = "") -> None:
        super().__init__(code)
        self.code = code
        self.detail_zh = detail_zh
        self.detail_en = detail_en


def parse_coordinate_space(value: Any) -> tuple[str, str | None]:
    """`coordinate_space` → (space, layout)；layout=None 表示"由 ROI 形状决定"。

    未知取值抛 `RoiError('roi_coordinate_space_invalid')`（不猜、不降级成像素）。
    """
    text = str(value or "").strip().lower().replace("-", "_").replace(" ", "_")
    if not text:
        raise RoiError("roi_coordinate_space_invalid",
                       _ROI_SPACE_ZH.replace("{received}", ""), _ROI_SPACE_EN.replace("{received}", ""))
    head, _, tail = text.partition("_")
    space = _SPACE_ALIASES.get(head)
    layout = _LAYOUT_ALIASES.get(tail) if tail else None
    if space is None:
        # 整体再试一次（"unknown_space" 这类既不是空间也不是布局）
        space = _SPACE_ALIASES.get(text)
        layout = None
    if space is None:
        raise RoiError("roi_coordinate_space_invalid",
                       _ROI_SPACE_ZH.replace("{received}", text),
                       _ROI_SPACE_EN.replace("{received}", text))
    if tail and layout is None:
        raise RoiError("roi_coordinate_space_invalid",
                       _ROI_SPACE_ZH.replace("{received}", text),
                       _ROI_SPACE_EN.replace("{received}", text))
    return space, layout


def _short(value: Any, limit: int = 120) -> str:
    try:
        text = repr(value)
    except Exception:  # noqa: BLE001 - 只为拼提示，不能因 repr 失败而崩
        text = "<unprintable>"
    return text[:limit]


def _raw_values(data: dict[str, Any]) -> tuple[list[Any], str | None]:
    """取出 ROI 的四个原始数值 + 键名隐含的布局（不解释数值含义）。"""
    keys = set(data)
    for names, layout in (
        (("x", "y", "w", "h"), "xywh"),
        (("left", "top", "width", "height"), "xywh"),
        (("x0", "y0", "x1", "y1"), "xyxy"),
        (("x", "y", "x2", "y2"), "xyxy"),
    ):
        if set(names) <= keys:
            return [data[name] for name in names], layout
    if "bbox" in data:
        box = data["bbox"]
        if not isinstance(box, (list, tuple)) or len(box) != 4:
            raise RoiError("roi_shape_unsupported",
                           _ROI_SHAPE_ZH.replace("{received}", _short(data)),
                           _ROI_SHAPE_EN.replace("{received}", _short(data)))
        return list(box), "xyxy"
    raise RoiError("roi_shape_unsupported",
                   _ROI_SHAPE_ZH.replace("{received}", _short(data)),
                   _ROI_SHAPE_EN.replace("{received}", _short(data)))


def parse_roi_request(roi: Any, coordinate_space: str = "pixel_xywh") -> tuple[tuple[float, float, float, float], str]:
    """模型给的 ROI → (四个数值, 规范坐标系 "<space>_<layout>")。

    失败抛 `RoiError`：`code` 可判定，`detail_zh`/`detail_en` 给人看。
    """
    if roi is None:
        raise RoiError("roi_required", _ROI_REQUIRED_ZH, _ROI_REQUIRED_EN)
    if isinstance(roi, str):
        text = roi.strip()
        if not text.startswith("{"):
            raise RoiError("roi_shape_unsupported",
                           _ROI_SHAPE_ZH.replace("{received}", _short(roi)),
                           _ROI_SHAPE_EN.replace("{received}", _short(roi)))
        try:
            roi = json.loads(text)
        except ValueError as exc:
            raise RoiError("roi_shape_unsupported",
                           _ROI_SHAPE_ZH.replace("{received}", _short(roi)),
                           _ROI_SHAPE_EN.replace("{received}", _short(roi))) from exc

    space, space_layout = parse_coordinate_space(coordinate_space)
    layout = space_layout
    if isinstance(roi, dict):
        data = {str(key).strip().lower(): value for key, value in roi.items()}
        # dict 自己的 coordinate_space 更具体：空间取它，布局后缀只在不与键名冲突时采纳。
        inner = data.get("coordinate_space")
        inner_layout: str | None = None
        if inner is not None:
            space, inner_layout = parse_coordinate_space(inner)
        values, key_layout = _raw_values(data)
        explicit = data.get("format") or data.get("layout")
        if explicit is not None:
            chosen = _LAYOUT_ALIASES.get(str(explicit).strip().lower())
            if chosen is None:
                raise RoiError("roi_shape_unsupported",
                               _ROI_SHAPE_ZH.replace("{received}", _short(data)),
                               _ROI_SHAPE_EN.replace("{received}", _short(data)))
            layout = chosen
        elif inner_layout and key_layout and inner_layout != key_layout:
            raise RoiError(
                "roi_layout_conflict",
                ("ROI 键名与 coordinate_space 的布局冲突：键名表示 {keys}，"
                 "coordinate_space='{space}' 表示 {space_layout}；请统一后重传"
                 "（bbox 表示 xyxy，x/y/w/h 表示 xywh）。"
                 ).format(keys=key_layout, space=inner, space_layout=inner_layout),
                ("The ROI keys and the coordinate_space layout disagree: the keys mean "
                 "{keys} while coordinate_space='{space}' means {space_layout}; make "
                 "them consistent and resend (bbox means xyxy, x/y/w/h means xywh)."
                 ).format(keys=key_layout, space=inner, space_layout=inner_layout))
        else:
            layout = inner_layout or key_layout
            if layout is None:
                raise RoiError("roi_shape_unsupported",
                               _ROI_SHAPE_ZH.replace("{received}", _short(data)),
                               _ROI_SHAPE_EN.replace("{received}", _short(data)))
    elif isinstance(roi, (list, tuple)):
        if len(roi) != 4:
            raise RoiError("roi_shape_unsupported",
                           _ROI_SHAPE_ZH.replace("{received}", _short(roi)),
                           _ROI_SHAPE_EN.replace("{received}", _short(roi)))
        values = list(roi)
        layout = layout or "xywh"
    else:
        raise RoiError("roi_shape_unsupported",
                       _ROI_SHAPE_ZH.replace("{received}", _short(roi)),
                       _ROI_SHAPE_EN.replace("{received}", _short(roi)))

    numbers: list[float] = []
    for value in values:
        try:
            number = float(value)
        except (TypeError, ValueError) as exc:
            raise RoiError("roi_value_invalid", _ROI_VALUE_ZH, _ROI_VALUE_EN) from exc
        if not math.isfinite(number):
            raise RoiError("roi_value_invalid", _ROI_VALUE_ZH, _ROI_VALUE_EN)
        numbers.append(number)
    return (numbers[0], numbers[1], numbers[2], numbers[3]), f"{space}_{layout}"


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
        extracted = frames_mod.extract(path, t0, span, fps=fps, width=800,
                                       dedup=False, max_frames=max_frames,
                                       stamp_offset_s=t0)
    except Exception as exc:  # noqa: BLE001 - 工具失败必须显式降级
        return Evidence(tool="scan", unavailable=f"{type(exc).__name__}")
    stamps = [round(t0 + float(t), 3) for t in (extracted.timestamps or [])]
    return Evidence(tool="scan", frames_b64=list(extracted.b64_jpegs),
                    timestamps=stamps, note=f"全段均匀 {len(stamps)} 帧",
                    meta={"fps": round(fps, 2), "t0": t0, "t1": t1,
                          "coverage_note": "均匀取样，不代表没有漏掉短事件"})


def _resolve_roi(doubt: Doubt, width: int, height: int) -> tuple[int, int, int, int, str]:
    """Resolve an explicit ROI; never substitute a central crop for a missing target.

    失败抛 `RoiError`：原因码可判定（roi_required / roi_value_invalid /
    roi_coordinate_space_invalid / roi_empty / roi_out_of_bounds /
    roi_partially_out_of_bounds），并带中英双语说明。越界不静默裁剪——宁可失败。
    """
    if doubt.bbox is None:
        raise RoiError("roi_required", _ROI_REQUIRED_ZH, _ROI_REQUIRED_EN)
    try:
        values = [float(value) for value in doubt.bbox]
    except (TypeError, ValueError) as exc:
        raise RoiError("roi_value_invalid", _ROI_VALUE_ZH, _ROI_VALUE_EN) from exc
    if len(values) != 4:
        raise RoiError("roi_shape_unsupported",
                       _ROI_SHAPE_ZH.replace("{received}", _short(doubt.bbox)),
                       _ROI_SHAPE_EN.replace("{received}", _short(doubt.bbox)))
    if any(not math.isfinite(value) for value in values):
        raise RoiError("roi_value_invalid", _ROI_VALUE_ZH, _ROI_VALUE_EN)
    space, layout = parse_coordinate_space(doubt.coordinate_space)
    layout = layout or "xywh"
    if space == "normalized":
        values = [values[0] * width, values[1] * height, values[2] * width, values[3] * height]
    elif space == "percent":
        values = [values[0] * width / 100.0, values[1] * height / 100.0,
                  values[2] * width / 100.0, values[3] * height / 100.0]
    if layout == "xyxy":
        x0, y0, x1, y1 = values
        x, y, bw, bh = x0, y0, x1 - x0, y1 - y0
    else:
        x, y, bw, bh = values
    if bw <= 0 or bh <= 0:
        raise RoiError("roi_empty",
                       "ROI 宽高为零或负数，裁不出区域。",
                       "The ROI has zero or negative width/height; nothing can be cropped.")
    # 边界：完全在画面外 → 失败；超出容差 → 失败（不静默裁到画面里）。
    tol_x = max(2.0, width * 0.01)
    tol_y = max(2.0, height * 0.01)
    rx0, ry0, rx1, ry1 = x, y, x + bw, y + bh
    where = (f"frame={width}x{height}px roi_px=[{rx0:.1f},{ry0:.1f},"
             f"{rx1:.1f},{ry1:.1f}] space={space}_{layout}")
    if rx1 <= 0 or ry1 <= 0 or rx0 >= width or ry0 >= height:
        raise RoiError(
            "roi_out_of_bounds",
            f"ROI 完全落在画面之外（{where}）。请给出画面内的坐标。",
            f"The ROI lies entirely outside the frame ({where}). Use coordinates inside the frame.")
    if rx0 < -tol_x or ry0 < -tol_y or rx1 > width + tol_x or ry1 > height + tol_y:
        raise RoiError(
            "roi_partially_out_of_bounds",
            (f"ROI 超出画面边界（{where}，容差 {tol_x:.0f}x{tol_y:.0f}px）；"
             "为避免裁错位置已拒绝，请改成画面内的坐标。"),
            (f"The ROI exceeds the frame border ({where}, tolerance "
             f"{tol_x:.0f}x{tol_y:.0f}px); it was rejected rather than cropping the "
             "wrong area - use coordinates inside the frame."))
    x0 = max(0, int(round(rx0)))
    y0 = max(0, int(round(ry0)))
    x1 = min(width, int(round(rx1)))
    y1 = min(height, int(round(ry1)))
    if x1 <= x0 or y1 <= y0:
        raise RoiError("roi_empty",
                       "ROI 宽高为零或负数，裁不出区域。",
                       "The ROI has zero or negative width/height; nothing can be cropped.")
    return x0, y0, x1 - x0, y1 - y0, f"{space}_{layout}"


def tool_zoom(video: str | Path, doubt: Doubt, *, max_frames: int = 12,
              fps: float = 0.0) -> Evidence:
    """裁切 + 放大 + 连续帧：回答"这块到底是啥"。"""
    path = Path(str(video))
    w, h, _fps = _video_meta(path)
    if w <= 0 or h <= 0:
        return Evidence(tool="zoom", unavailable="视频无法解码",
                        meta={"reason_code": "video_undecodable",
                              "reason_zh": "视频无法解码（拿不到真实帧尺寸，ROI 无法换算）。",
                              "reason_en": "The video cannot be decoded, so the ROI cannot be "
                                           "converted against real frame pixels."})
    try:
        x, y, bw, bh, space = _resolve_roi(doubt, w, h)
    except RoiError as exc:
        return Evidence(tool="zoom", unavailable=exc.code,
                        meta={"reason_code": exc.code,
                              "reason_zh": exc.detail_zh,
                              "reason_en": exc.detail_en,
                              "frame_size": [w, h],
                              "coordinate_space": str(doubt.coordinate_space or "")})
    note = "按明确 ROI/目标框裁切"
    region = FocusRegion(x=x, y=y, w=bw, h=bh,
                         t_start=float(doubt.t_start), t_end=float(doubt.t_end),
                         area_ratio=(bw * bh) / float(max(1, w * h)), reason="doubt")
    # 与 roi_focus.extract_focus_frames 的默认 pad 保持一致：报告真实裁切区。
    crop = region.padded(0.2, w, h)
    frames, stamps, scale = extract_focus_frames(
        path, region, frame_w=w, frame_h=h,
        fps=(
            float(fps)
            if float(fps or 0) > 0
            else (
                min(
                    6.0,
                    max(
                        1.0,
                        float(max_frames)
                        / max(0.2, float(doubt.t_end or 0.0) - float(doubt.t_start or 0.0)),
                    ),
                )
                if (doubt.t_end or 0.0) > (doubt.t_start or 0.0)
                else 6.0
            )
        ), max_frames=max_frames)
    return Evidence(tool="zoom", frames_b64=frames, timestamps=stamps, note=note,
                    meta={"scale": scale, "region": [x, y, bw, bh],
                          "crop_region": [crop.x, crop.y, crop.w, crop.h],
                          "coordinate_space": space,
                          "roi_layout": space.split("_", 1)[-1],
                          "frame_size": [w, h],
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
    min_fps = 5.0 if span <= 4.5 else (4.0 if span <= 6.5 else (2.5 if span <= 16.0 else 1.0))
    fps = float(fps) if float(fps or 0) > 0 else min(12.0, max(min_fps, max_frames / span))
    target_w = 1280 if span <= 16.0 else 960
    frame_width = min(max(320, w), target_w) & ~1
    try:
        extracted = frames_mod.extract(path, t0, span, fps=fps, width=frame_width,
                                       dedup=False, max_frames=max_frames,
                                       quality=85, stamp_offset_s=t0)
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
    is_zoom = evidence.tool == "zoom"
    if lang == "en":
        contact_rule = (
            "In these magnified ROI seam frames: (a) check both subjects' bottom tyre-to-asphalt / ground-contact Y height to verify whether they lie on the SAME road depth plane (ruling out foreground/background perspective overlap); "
            "(b) trace the gap across consecutive timestamps from pre-contact approach -> closest moment -> post-contact hold. Note that low-speed urban scrapes/impacts (~10-25 km/h) in compressed dashcam video rarely show flying debris or severe body crumpling; "
            "therefore, if the zoomed seam directly shows an open road gap closing to ZERO asphalt gap with bumpers/fenders/tyres pressed flush together at the same ground depth plane AND an abrupt synchronized stop/wedged lock in an active lane or intersection (not ordinary red-light queuing), explicitly conclude CONFIRMED COLLISION / PHYSICAL CONTACT (naming exact touching parts, timestamps, and pre-contact lane/heading violation). "
            "Declare NO CONTACT only if open asphalt clearance persists between tyres/bumpers or vehicles continue past each other; declare UNRESOLVED only if blur, glare, or occlusion completely hides the touching boundary."
            if is_zoom else
            "In a wide full-frame view, NEVER declare 'no contact' merely from apparent clearance when two non-ego vehicles stop adjacent/tightly beside each other over a crosswalk/lane line—explicitly flag it as SUSPECTED COLLISION / NEEDS ROI ZOOM + GAP MEASUREMENT."
        )
        return (f"These are {evidence.tool} evidence frames of one region ({span}, "
                f"{len(evidence.frames_b64)} frames). The timestamps stamped on each image are absolute "
                "seconds from the start of the video (e.g. t=12.4s); quote them as given, never renumber "
                "from 0. Examine OSD clock/speed (HH:MM:SS, km/h), signs/plates, and frame-to-frame changes: "
                "(1) Explicitly flag any backward clock jump, flashforward, or split-screen replay switch "
                "(naming sub-panels Front/Left/Right/Rear) so earlier/later clips are never mixed; "
                "(2) Judge vehicle motion ONLY against fixed road landmarks (crosswalk stripes, stop line, "
                "curbs, poles, signs, buildings) plus camera speed—if vehicles move early in the window "
                "and then stop or stay over the same road marking later, split those sub-ranges explicitly "
                "(e.g. moving A–Bs, stationary/stopped B–Cs) rather than calling the whole window 'moving'; "
                "(3) Separate the ego dashcam car (bottom hood margin) from ALL other vehicles: check both "
                "whether ego itself remains separated/uninvolved AND whether any two third-party vehicles "
                "(including fast entries from the left/right edges) overlap in a crosswalk/intersection, "
                "flash brake/high-mount lights, recoil/turn abruptly, or end up stopped side-by-side / pressed "
                f"close together over the crosswalk for >=1s. {contact_rule} "
                "If a question presupposes the wrong colliding pair (e.g. ego vs black SUV when ego stayed clear "
                "and a third grey/silver car actually struck it), explicitly correct the pair and seconds; "
                "(4) Group identical consecutive frames into ranges instead of listing repetitive per-frame bullets "
                "(stay concise, <=900 words). Say 'cannot tell' when unclear, describe only visible content, "
                "and never infer outside the region.")
    zh_contact_rule = (
        "【局部放大接触 seam 核验准则】：当前已是放大裁切画面，勿再推诿“需再放大”。请重点核对两点："
        "（a）**同深度地面接触校验**：对比双方最近轮胎/接地底部在路面上的垂直位置（y 高度），确认处于同一地面深度而非远近景透视错觉；"
        "（b）**间隙收敛与抵死锁停**：行车记录仪压缩画面中的低速剐蹭/角碰极少出现碎片飞溅或严重变形，绝不能因“无碎片/无明显凹陷”就否认碰撞；"
        "只要放大接缝处清楚拍到“原有路面间隙归零、保险杠/翼子板/前轮在同一地面深度紧贴相抵（无可见路面缝隙）+ 交汇瞬间突发急停或焊死停驻在路口/斑马线中（非红灯正常排队）”，"
        "**必须直接判定为「确认发生物理接触／交通事故」**，写明接触部位、具体秒数与撞前各车来向/压线或斜穿轨迹；仅在路面空隙持续可见或错车未停时判「无接触」，仅在反光/遮挡/模糊完全遮蔽交界区时才写「无法确认」。"
        if is_zoom else
        "**广角防漏判**：在未做局部放大与间隙测量前，若两辆第三方车辆在斑马线或路口处突然紧贴并排停驻（尤其前车斜占斑马线、旁车车头抵近其侧面），**绝不能仅凭广角小图就断定“无碰撞/只是并排停车”**，必须明确标注为**「疑似接触并撞后驻停，需对该时段及两车交界区放大+测量复核」**；"
    )
    return (f"这是一组 `{evidence.tool}` 取证帧（{span}，{len(evidence.frames_b64)} 帧），"
            "每张图左上角已标注视频绝对时间（如 t=12.4s），引用时必须沿用这些秒数，不要从 0 重新编号。"
            "请简明分段作答（合并连续相同状态的秒数，严禁逐帧刷屏重复同句话；总字数控制在 900 字以内）："
            "① 先核对叠加时钟（HH:MM:SS）、车速（km/h）与路牌/车牌，若出现时钟回跳、片头闪前插叙或四路分屏（左/后/右/前），"
            "必须明示切镜边界与各分屏所见，勿把不同车混成同一辆；"
            "② 判断车辆是否在移动或停驻，**必须对照地面固定参照物（斑马线、停止线、护栏、路牌、建筑）与本车 km/h 读数**——"
            "若同一窗口前半段在行驶、后半段突然减速或停在斑马线/路口不动，**必须分段写清移动时段与静止时段**，绝不能因前半段在动就把后半段也说成“并排行驶/直行”，更不能把本车停稳后镜头里静止的碰撞现场当成行驶中；"
            "③ **严格区分本车与第三方车辆，严防提问先入为主与广角漏判**：先看清画面下缘**本车引擎盖**前方是否保有安全空隙未碰撞，再逐一排查从**左/右边缘快速驶入及前方的全部第三方车辆**两两之间是否发生间隙归零、角度突变、刹车灯（含高位刹车灯）突发亮起、或**交汇后在斑马线/路口并排紧贴停驻 ≥1s**；"
            f"{zh_contact_rule}"
            "若提问假设的双方与实际不符（例如问题问“某车是否与本车接触”，但实际是另两辆第三方车在斑马线/路口互撞、本车在后方停驻未碰），**必须直接否定错误假设并指明真实碰撞双方、部位、来向与秒数**；看不清写“看不清”，只描述区域内可见内容，禁止推断区域外。")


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
