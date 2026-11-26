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
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Sequence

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


def parse_roi_request_with_meta(
    roi: Any,
    coordinate_space: str | None = None,
) -> tuple[tuple[float, float, float, float], str, bool, bool]:
    """Parse ROI into ``((v0,v1,v2,v3), '<space>_<layout>', explicit_space, inferred)``.

    When the caller omits ``coordinate_space`` (``None`` or ``""``) and all four
    finite values lie in ``[0, 1]`` with positive extents, ``normalized`` is inferred
    explicitly (``inferred=True``) instead of mis-cropping tiny top-left pixels.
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

    raw_space = str(coordinate_space or "").strip()
    explicit_space = bool(raw_space)
    space, space_layout = parse_coordinate_space(raw_space or "pixel_xywh")
    layout = space_layout
    if isinstance(roi, dict):
        data = {str(key).strip().lower(): value for key, value in roi.items()}
        inner = data.get("coordinate_space")
        inner_layout: str | None = None
        if inner is not None:
            explicit_space = True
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
    inferred = False
    if (
        not explicit_space
        and space == "pixel"
        and min(numbers) >= 0.0
        and max(numbers) <= 1.0
    ):
        bw = (numbers[2] - numbers[0]) if layout == "xyxy" else numbers[2]
        bh = (numbers[3] - numbers[1]) if layout == "xyxy" else numbers[3]
        if bw > 0 and bh > 0:
            space = "normalized"
            inferred = True
    return (numbers[0], numbers[1], numbers[2], numbers[3]), f"{space}_{layout}", explicit_space, inferred


def parse_roi_request(roi: Any, coordinate_space: str | None = "pixel_xywh") -> tuple[tuple[float, float, float, float], str]:
    """模型给的 ROI → (四个数值, 规范坐标系 "<space>_<layout>")。

    失败抛 `RoiError`：`code` 可判定，`detail_zh`/`detail_en` 给人看。
    """
    coords, space_layout, _, _ = parse_roi_request_with_meta(roi, coordinate_space)
    return coords, space_layout


@dataclass
class Doubt:
    """"我不确定什么" —— 工具选择的唯一输入。"""

    kind: str = "motion"          # motion | small_object | fast | pose
    t_start: float = 0.0
    t_end: float = 0.0
    bbox: tuple[int, int, int, int] | None = None
    coordinate_space: str = "pixel_xywh"
    coordinate_space_explicit: bool = True
    coordinate_space_inferred: bool = False
    note: str = ""
    #: 032：帧数不再由调用点写死 12。0 = 用工具默认；调用方按"时长 × fps"算。
    max_frames: int = 0
    #: 显式帧率（>0 时优先于按帧数反推）；用于"我就要 8fps 看这 3 秒"。
    fps: float = 0.0
    #: 049：可选布局（"" | "single" | "contact_sheet"）、投入度与 L0 候选数、自适应 SSIM 开关。
    layout: str = ""
    effort: str = ""
    top_k: int = 0
    adaptive_dedup: bool = False
    #: 059 T010/T011/T015/T034：物理帧步进、顺序（forward/reverse）、数字暗房、动态轨迹句柄与锚点。
    frame_step: int = 0
    order: str = "forward"
    enhance: str = "none"
    target_handle: str = ""
    roi_keyframes: tuple[dict[str, Any], ...] = ()
    secondary_roi_keyframes: tuple[dict[str, Any], ...] = ()
    anchor_t: float | None = None
    source_id: str = ""
    timebase_id: str = ""
    pts_us: tuple[int, ...] = ()
    bookmark_id: str = ""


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


_MAX_SAFE_PAYLOAD_BYTES = int(5.5 * 1024 * 1024)


def _estimate_b64_payload_bytes(b64_list: list[str]) -> int:
    return int(sum(len(s) for s in b64_list) * 3 / 4)


def _build_contact_sheets(
    path: Path,
    *,
    t0: float,
    t1: float,
    src_w: int,
    src_h: int,
    src_fps: float,
    n_sheets: int,
    quality: int = 74,
) -> tuple[list[str], list[float], int]:
    """Decode 4*n_sheets frames and tile 2x2 timestamped contact sheets under 5.5 MB."""
    import io

    from PIL import Image, ImageDraw

    from ..media import frames as frames_mod

    n_sheets = max(1, min(24, int(n_sheets)))
    n_points = n_sheets * 4
    span = max(0.4, t1 - t0)
    cell_w = max(240, min(480, int(src_w or 480))) & ~1
    cell_h = max(136, int(round(cell_w * max(1, src_h) / max(1, src_w)))) & ~1

    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        return [], [], 0
    raw_cells: list[tuple[float, Image.Image]] = []
    try:
        total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        eff_fps = max(1.0, float(src_fps or 25.0))
        targets: list[tuple[int, int, float]] = []
        for i in range(n_points):
            frac = i / max(1, n_points - 1)
            t_sec = t0 + span * frac
            f_idx = min(max(0, total - 1), int(round(t_sec * eff_fps))) if total > 0 else int(round(t_sec * eff_fps))
            targets.append((i, max(0, f_idx), t_sec))

        cur_pos = 0
        if targets and targets[0][1] > 32:
            cap.set(cv2.CAP_PROP_POS_FRAMES, targets[0][1])
            cur_pos = targets[0][1]

        last_decoded: tuple[int, Any] | None = None
        for i, f_idx, t_sec in targets:
            ok = False
            frame = None
            if last_decoded is not None and last_decoded[0] == f_idx:
                ok, frame = True, last_decoded[1]
            elif f_idx < cur_pos or (f_idx - cur_pos) > 32:
                cap.set(cv2.CAP_PROP_POS_FRAMES, f_idx)
                ok, frame = cap.read()
                cur_pos = f_idx + 1
            else:
                # Forward sequential grab()+retrieve() avoids random H.264 GOP re-seeks.
                while cur_pos < f_idx:
                    if not cap.grab():
                        break
                    cur_pos += 1
                if cur_pos == f_idx and cap.grab():
                    cur_pos += 1
                    ok, frame = cap.retrieve()
            if not ok or frame is None:
                continue
            last_decoded = (f_idx, frame)
            resized = cv2.resize(frame, (cell_w, cell_h), interpolation=cv2.INTER_AREA)
            img = Image.fromarray(resized[:, :, ::-1])
            frames_mod.stamp_timestamp(img, t_sec, max(0.5, n_points / span))
            # Compact cell ordinal in top-right so VLM can cross-reference grid slots
            draw = ImageDraw.Draw(img)
            tag = f"#{i + 1}"
            draw.rectangle([cell_w - 44, 4, cell_w - 4, 22], fill=(0, 0, 0))
            draw.text((cell_w - 40, 6), tag, fill=(255, 255, 255))
            raw_cells.append((round(t_sec, 3), img))
    finally:
        cap.release()

    if not raw_cells:
        return [], [], 0

    def _encode_sheets(cells: list[tuple[float, Image.Image]], q: int) -> tuple[list[str], list[float], int]:
        sheets_b64: list[str] = []
        stamps: list[float] = []
        for idx in range(0, len(cells), 4):
            group = cells[idx: idx + 4]
            canvas = Image.new("RGB", (cell_w * 2, cell_h * 2), (16, 16, 18))
            for slot, (ts, tile) in enumerate(group):
                cx = (slot % 2) * cell_w
                cy = (slot // 2) * cell_h
                canvas.paste(tile, (cx, cy))
                stamps.append(ts)
            buf = io.BytesIO()
            canvas.save(buf, "JPEG", quality=q)
            sheets_b64.append(base64.b64encode(buf.getvalue()).decode("ascii"))
        return sheets_b64, stamps, _estimate_b64_payload_bytes(sheets_b64)

    sheets_b64, stamps, pbytes = _encode_sheets(raw_cells, quality)
    if pbytes > _MAX_SAFE_PAYLOAD_BYTES:
        sheets_b64, stamps, pbytes = _encode_sheets(raw_cells, 60)
    while pbytes > _MAX_SAFE_PAYLOAD_BYTES and len(sheets_b64) > 4:
        keep_n = max(4, len(sheets_b64) - 2)
        idxs = [int(round(k * (len(sheets_b64) - 1) / max(1, keep_n - 1))) for k in range(keep_n)]
        kept_cells: list[tuple[float, Image.Image]] = []
        for si in sorted(set(idxs)):
            kept_cells.extend(raw_cells[si * 4: (si + 1) * 4])
        sheets_b64, stamps, pbytes = _encode_sheets(kept_cells, 58)
    return sheets_b64, stamps, pbytes


def tool_scan(video: str | Path, doubt: Doubt, *, max_frames: int = 12,
              fps: float = 0.0) -> Evidence:
    """粗看：区间内均匀取样或 2×2 接触表粗扫，先找"大概在哪"；不做定性结论。"""
    from ..media import frames as frames_mod

    path = Path(str(video))
    cap = cv2.VideoCapture(str(path))
    try:
        if not cap.isOpened():
            return Evidence(tool="scan", unavailable="视频无法解码")
        fps_src = float(cap.get(cv2.CAP_PROP_FPS) or 25.0)
        total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        src_w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
        src_h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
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

    req_layout = str(getattr(doubt, "layout", "") or "").strip().lower()
    use_sheet = (
        req_layout == "contact_sheet"
        or (req_layout == "" and span >= 90.0 and bool(getattr(doubt, "effort", "")) and int(max_frames or 0) >= 8)
    )
    if use_sheet:
        n_sheets = max(4, min(24, int(max_frames or 16)))
        sheets_b64, stamps, pbytes = _build_contact_sheets(
            path,
            t0=t0,
            t1=t1,
            src_w=src_w or 640,
            src_h=src_h or 360,
            src_fps=fps_src,
            n_sheets=n_sheets,
        )
        if not sheets_b64:
            return Evidence(tool="scan", unavailable="没有可用帧")
        eff_fps = len(stamps) / span
        return Evidence(
            tool="scan",
            frames_b64=sheets_b64,
            timestamps=stamps,
            note=f"2×2 接触表粗扫 {len(sheets_b64)} 张网格（覆盖 {len(stamps)} 个均匀时间点）",
            meta={
                "layout": "contact_sheet",
                "sheet_count": len(sheets_b64),
                "timepoint_count": len(stamps),
                "payload_bytes": pbytes,
                "fps": round(eff_fps, 3),
                "t0": t0,
                "t1": t1,
                "coverage_note": "2×2 网格接触表粗扫，仅用于宏观定位，不得单独作为事件定性或否证依据",
            },
        )

    # 049 FR-006：严禁放大超过视频源原生宽度（如 704px 标清不得强拉至 800px 白烧 33% 视觉 token）。
    target_w = (min(src_w, 800) if src_w > 0 else 800)
    frame_w = max(320, target_w) & ~1
    # 均匀取样：帧率按"帧数 / 区间"算，但不低于 0.5fps（长视频只取概览）。
    fps = float(fps) if float(fps or 0) > 0 else max(0.5, min(4.0, float(max_frames) / span))
    try:
        extracted = frames_mod.extract(path, t0, span, fps=fps, width=frame_w,
                                       dedup=False, max_frames=max_frames,
                                       stamp_offset_s=t0)
    except Exception as exc:  # noqa: BLE001 - 工具失败必须显式降级
        return Evidence(tool="scan", unavailable=f"{type(exc).__name__}")
    stamps = [round(t0 + float(t), 3) for t in (extracted.timestamps or [])]
    return Evidence(tool="scan", frames_b64=list(extracted.b64_jpegs),
                    timestamps=stamps, note=f"全段均匀 {len(stamps)} 帧",
                    meta={
                        "layout": "single", "fps": round(fps, 2), "width": frame_w,
                        "payload_bytes": _estimate_b64_payload_bytes(list(extracted.b64_jpegs)),
                        "t0": t0, "t1": t1,
                        **(_first_frame_topology_and_osd(path, timestamps=stamps)),
                        "coverage_note": "均匀取样，不代表没有漏掉短事件",
                    })


def detect_split_screen(frames_bgr: Sequence[Any]) -> dict[str, Any]:
    """059 T027: Detect multi-pane CCTV/quad-split layouts on the first 1-2 decoded frames."""
    import numpy as np

    if not frames_bgr:
        return {"is_split_screen": False, "layout": "single", "pane_count": 1}
    arr = np.asarray(frames_bgr[0])
    if arr.ndim < 2 or arr.shape[0] < 64 or arr.shape[1] < 64:
        return {"is_split_screen": False, "layout": "single", "pane_count": 1}
    gray = cv2.cvtColor(arr, cv2.COLOR_BGR2GRAY) if arr.ndim == 3 else arr.astype(np.float32)
    h, w = gray.shape[:2]
    mid_y, mid_x = h // 2, w // 2
    # Check thin 3px strip around center axes for low-variance divider bars or crisp gradient transitions
    horiz_band = gray[max(0, mid_y - 2): min(h, mid_y + 3), :]
    vert_band = gray[:, max(0, mid_x - 2): min(w, mid_x + 3)]
    horiz_var = float(np.std(horiz_band, axis=1).min()) if horiz_band.size else 999.0
    vert_var = float(np.std(vert_band, axis=0).min()) if vert_band.size else 999.0
    horiz_split = horiz_var < 6.5 and float(np.mean(horiz_band)) < 45.0
    vert_split = vert_var < 6.5 and float(np.mean(vert_band)) < 45.0
    if not horiz_split and float(np.mean(np.abs(gray[mid_y - 1: mid_y, :] - gray[mid_y: mid_y + 1, :]))) > 40.0 and len(frames_bgr) > 1:
        arr2 = np.asarray(frames_bgr[1])
        gray2 = cv2.cvtColor(arr2, cv2.COLOR_BGR2GRAY) if arr2.ndim == 3 else arr2
        if float(np.mean(np.abs(gray2[mid_y - 1: mid_y, :] - gray2[mid_y: mid_y + 1, :]))) > 40.0:
            horiz_split = True
    if not vert_split and float(np.mean(np.abs(gray[:, mid_x - 1: mid_x] - gray[:, mid_x: mid_x + 1]))) > 40.0 and len(frames_bgr) > 1:
        arr2 = np.asarray(frames_bgr[1])
        gray2 = cv2.cvtColor(arr2, cv2.COLOR_BGR2GRAY) if arr2.ndim == 3 else arr2
        if float(np.mean(np.abs(gray2[:, mid_x - 1: mid_x] - gray2[:, mid_x: mid_x + 1]))) > 40.0:
            vert_split = True

    if horiz_split and vert_split:
        return {"is_split_screen": True, "layout": "2x2", "pane_count": 4, "warning": "multi_pane_split_screen"}
    if vert_split:
        return {"is_split_screen": True, "layout": "1x2", "pane_count": 2, "warning": "multi_pane_split_screen"}
    if horiz_split:
        return {"is_split_screen": True, "layout": "2x1", "pane_count": 2, "warning": "multi_pane_split_screen"}
    return {"is_split_screen": False, "layout": "single", "pane_count": 1}


_OSD_CLOCK_RE = None


def parse_osd_clock_strings(texts: Sequence[str]) -> list[dict[str, Any]]:
    """059 T027: Extract normalized wall-clock OSD timestamps (YYYY-MM-DD HH:MM:SS or HH:MM:SS)."""
    import re

    global _OSD_CLOCK_RE
    if _OSD_CLOCK_RE is None:
        _OSD_CLOCK_RE = re.compile(
            r"\b((?:20\d{2}[-/]\d{1,2}[-/]\d{1,2}\s+)?\d{1,2}:\d{2}:\d{2})\b"
        )
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for raw in texts or ():
        for m in _OSD_CLOCK_RE.finditer(str(raw or "")):
            val = m.group(1)
            if val not in seen:
                seen.add(val)
                out.append({"wall_clock_text": val, "source": "osd_banner"})
    return out


def extract_osd_clock_meta(
    frames_bgr: Sequence[Any],
    *,
    ocr_texts: Sequence[str] = (),
) -> dict[str, Any]:
    """059 T027: Identify high-contrast corner OSD timestamp overlay zones + parsed clocks."""
    import numpy as np

    zones: list[str] = []
    if frames_bgr:
        arr = np.asarray(frames_bgr[0])
        if arr.ndim >= 2 and arr.shape[0] >= 48 and arr.shape[1] >= 48:
            gray = cv2.cvtColor(arr, cv2.COLOR_BGR2GRAY) if arr.ndim == 3 else arr
            h, w = gray.shape[:2]
            band_h = max(8, int(h * 0.14))
            band_w = max(24, int(w * 0.45))
            corners = {
                "top_left": gray[:band_h, :band_w],
                "top_right": gray[:band_h, w - band_w:],
                "bottom_left": gray[h - band_h:, :band_w],
                "bottom_right": gray[h - band_h:, w - band_w:],
            }
            for name, patch in corners.items():
                if patch.size and float(np.std(patch)) > 32.0 and float(patch.max() - patch.min()) > 140.0:
                    zones.append(name)
    parsed = parse_osd_clock_strings(ocr_texts)
    return {
        "osd_candidate_zones": zones,
        "osd_clocks": parsed,
        "has_osd_overlay": bool(zones or parsed),
    }


def _first_frame_topology_and_osd(
    path: Path,
    *,
    timestamps: Sequence[float] = (),
) -> dict[str, Any]:
    """Sample first 1-2 frames lightly for split-screen & OSD overlay metadata."""
    del timestamps
    cap = cv2.VideoCapture(str(path))
    sample_frames: list[Any] = []
    try:
        if cap.isOpened():
            for _ in range(2):
                ok, fr = cap.read()
                if not ok or fr is None:
                    break
                sample_frames.append(fr)
    finally:
        cap.release()
    return {
        "split_screen": detect_split_screen(sample_frames),
        "osd_clocks": extract_osd_clock_meta(sample_frames),
    }


def _resolve_roi_with_meta(doubt: Doubt, width: int, height: int) -> tuple[int, int, int, int, str, bool]:
    """Resolve an explicit ROI cleanly, returning ``(x0, y0, w, h, space_layout, inferred)``.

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
    raw_values = list(values)
    inferred = bool(getattr(doubt, "coordinate_space_inferred", False))
    explicit_space = bool(getattr(doubt, "coordinate_space_explicit", True))
    if (
        not explicit_space
        and space == "pixel"
        and width >= 32
        and height >= 32
        and min(raw_values) >= 0.0
        and max(raw_values) <= 1.0
    ):
        bw_raw = (raw_values[2] - raw_values[0]) if layout == "xyxy" else raw_values[2]
        bh_raw = (raw_values[3] - raw_values[1]) if layout == "xyxy" else raw_values[3]
        if bw_raw > 0 and bh_raw > 0:
            space = "normalized"
            inferred = True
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
    if (
        space == "pixel"
        and width >= 32
        and height >= 32
        and min(raw_values) >= 0.0
        and max(raw_values) <= 1.0
    ):
        raise RoiError(
            "roi_coordinate_space_mismatch",
            (f"ROI 四个值 {raw_values} 均位于 0–1 之间，但当前坐标系为 pixel"
             f"（会误裁为 {bw:.1f}×{bh:.1f}px 的左上黑角）；"
             "若传 0–1 比例请显式设置 coordinate_space='normalized'（全画幅请改用 dense_frames）。"),
            (f"All four ROI values {raw_values} lie in 0-1 while coordinate_space is 'pixel' "
             f"(which would crop only {bw:.1f}x{bh:.1f}px at the top-left corner); "
             "pass coordinate_space='normalized' for 0-1 ratios (or use dense_frames for full frames)."),
        )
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
    crop_w, crop_h = x1 - x0, y1 - y0
    if width >= 32 and height >= 32:
        if crop_w < 8 or crop_h < 8:
            raise RoiError(
                "roi_too_small",
                f"zoom ROI 过小（仅 {crop_w}×{crop_h}px < 8px，{where}），无法提供有效细节；请扩大选区或检查 coordinate_space。",
                f"zoom ROI is too small ({crop_w}x{crop_h}px < 8px, {where}) to resolve detail; enlarge the box or check coordinate_space.",
            )
        area_pct = 100.0 * (crop_w * crop_h) / float(max(1, width * height))
        if area_pct >= 92.0:
            raise RoiError(
                "roi_too_large",
                f"zoom ROI 覆盖了全画面 {area_pct:.0f}%（>=92%），未实现局部放大；请缩小到具体疑问区域或改用 dense_frames。",
                f"zoom ROI covers {area_pct:.0f}% (>=92%) of the frame and provides no local zoom; tighten the region or use dense_frames.",
            )
    return x0, y0, crop_w, crop_h, f"{space}_{layout}", inferred


def _resolve_roi(doubt: Doubt, width: int, height: int) -> tuple[int, int, int, int, str]:
    """Resolve an explicit ROI; never substitute a central crop for a missing target."""
    x0, y0, crop_w, crop_h, space_layout, _ = _resolve_roi_with_meta(doubt, width, height)
    return x0, y0, crop_w, crop_h, space_layout


def _apply_darkroom_to_zoom(
    forward_frames: list[str],
    meta: dict[str, Any],
    *,
    enhance: str,
    quality: int = 84,
) -> list[str]:
    """059 T034: Decode native crop payloads, run darkroom if requested, and return frames to show."""
    mode = str(enhance or "none").strip().lower()
    if mode not in {"physical", "neural"} or not forward_frames:
        meta["enhance"] = "none"
        return list(forward_frames)
    from ..darkroom.pipeline import enhance_roi_burst
    import numpy as np

    bgr_crops: list[Any] = []
    for item in forward_frames:
        try:
            raw = base64.b64decode(item)
            arr = np.frombuffer(raw, dtype=np.uint8)
            img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
            if img is not None and img.size > 0:
                bgr_crops.append(img)
        except Exception:  # noqa: BLE001
            continue
    if not bgr_crops:
        meta["enhance"] = mode
        meta["evidence_role"] = "native_observation"
        meta["degradation"] = "darkroom_decode_failed"
        meta["reason_code"] = "darkroom_decode_failed"
        return list(forward_frames)

    res = enhance_roi_burst(bgr_crops, enhance=mode, quality=quality)
    meta["enhance"] = mode
    meta["evidence_role"] = res.evidence_role
    meta["darkroom_method"] = res.method
    meta["subpixel_parallax_px"] = res.subpixel_parallax_px
    meta["raw_frames_b64"] = list(forward_frames)
    if res.enhanced_frames_b64:
        meta["enhanced_frames_b64"] = list(res.enhanced_frames_b64)
    meta["darkroom"] = {
        "evidence_role": res.evidence_role,
        "method": res.method,
        "subpixel_parallax_px": res.subpixel_parallax_px,
        "short_circuit_lucky_clahe": res.short_circuit_lucky_clahe,
        "scale_factor": res.scale_factor,
        "timed_out": res.timed_out,
        "degradation_reason": res.degradation_reason,
        "gt_passed": res.gt_passed,
        "forbidden_model_rejected": res.forbidden_model_rejected,
        "diagnosis": res.diagnosis.to_dict(),
    }
    if res.degradation_reason:
        meta["degradation"] = res.degradation_reason
        meta["reason_code"] = res.degradation_reason
    return list(res.panel_frames_b64 or forward_frames)


def tool_zoom(video: str | Path, doubt: Doubt, *, max_frames: int = 12,
              fps: float = 0.0) -> Evidence:
    """裁切 + 放大 + 连续帧：支持静态框、1€ Filter 轨迹动态跟随、双目标并集与无句柄局部 SOT 兜底。"""
    from . import roi_focus, roi_tracker
    from ..media import frames as frames_mod

    path = Path(str(video))
    w, h, _fps = _video_meta(path)
    if w <= 0 or h <= 0:
        return Evidence(tool="zoom", unavailable="视频无法解码",
                        meta={"reason_code": "video_undecodable",
                              "reason_zh": "视频无法解码（拿不到真实帧尺寸，ROI 无法换算）。",
                              "reason_en": "The video cannot be decoded, so the ROI cannot be "
                                           "converted against real frame pixels."})
    eff_zoom_fps = (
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
    )
    req_order = str(getattr(doubt, "order", "forward") or "forward").strip().lower()
    if req_order not in ("forward", "reverse"):
        req_order = "forward"
    req_enhance = str(getattr(doubt, "enhance", "none") or "none").strip().lower()
    if req_enhance not in ("none", "physical", "neural"):
        req_enhance = "none"
    reverse_degraded = ""
    if req_order == "reverse" and not _reverse_inspect_enabled():
        req_order = "forward"
        reverse_degraded = "reverse_inspect_disabled"

    keyframes = tuple(getattr(doubt, "roi_keyframes", ()) or ())
    sec_keyframes = tuple(getattr(doubt, "secondary_roi_keyframes", ()) or ())
    anchor_t = getattr(doubt, "anchor_t", None)
    target_handle = str(getattr(doubt, "target_handle", "") or "").strip()

    # 分支 1：有关键帧轨迹（来自 target_handle 或调用方多锚点）→ 1€ Filter 动态跟随放大
    if keyframes:
        t0 = max(0.0, float(doubt.t_start or 0.0))
        t1 = max(t0 + 0.4, float(doubt.t_end or t0 + 2.0))
        step_res = frames_mod.decode_step_frames(
            path,
            t0,
            t1,
            frame_step=1 if (eff_zoom_fps >= 8.0 or int(getattr(doubt, "frame_step", 0) or 0) == 1) else max(1, int(round(25.0 / max(1.0, eff_zoom_fps)))),
            width=w,
            max_frames=min(24, max(4, int(max_frames or 12))),
            pts_us=list(getattr(doubt, "pts_us", ()) or ()) or None,
            source_id=str(getattr(doubt, "source_id", "") or path.name or "video"),
            timebase_id=str(getattr(doubt, "timebase_id", "") or "tb_video"),
        )
        if not step_res.frames_bgr:
            return Evidence(tool="zoom", unavailable="没有可用帧")
        crops = roi_tracker.smooth_keyframes(
            keyframes,
            step_res.timestamps,
            frame_w=w,
            frame_h=h,
            secondary_keyframes=sec_keyframes,
            pad=0.25,
        )
        forward_frames, stamps, scale, track_meta = roi_focus.extract_dynamic_focus_frames(
            path,
            crops,
            frames_bgr=step_res.frames_bgr,
            fps=eff_zoom_fps,
            target_label=target_handle,
        )
        if not forward_frames:
            return Evidence(tool="zoom", unavailable="没有可用帧")
        first_c = crops[0]
        dyn_meta: dict[str, Any] = {
            "scale": scale,
            "region": [first_c.x, first_c.y, first_c.w, first_c.h],
            "crop_region": [first_c.x, first_c.y, first_c.w, first_c.h],
            "coordinate_space": "pixel_xywh",
            "coordinate_space_inferred": False,
            "roi_layout": "xywh",
            "frame_size": [w, h],
            "order": req_order,
            "frame_order": req_order,
            "dynamic_tracking": True,
            "tracker_method": "one_euro_entity_graph",
            **track_meta,
            "source_frames": step_res.source_frames,
            "t0": stamps[0] if stamps else None,
            "t1": stamps[-1] if stamps else None,
        }
        out_frames = _apply_darkroom_to_zoom(list(forward_frames), dyn_meta, enhance=req_enhance, quality=84)
        rev_stamps = list(stamps)
        if req_order == "reverse":
            out_frames = _encode_b64_reverse_frames(out_frames, stamps, eff_zoom_fps, quality=84)
            rev_stamps = list(reversed(stamps))
            dyn_meta["canonical_forward_frames_b64"] = forward_frames
            dyn_meta["reverse_timestamps"] = rev_stamps
        if reverse_degraded:
            dyn_meta["degradation"] = reverse_degraded
            dyn_meta["reason_code"] = reverse_degraded
        return Evidence(
            tool="zoom",
            frames_b64=out_frames,
            timestamps=stamps,
            note="1€ Filter 动态轨迹跟随裁切放大",
            meta=dyn_meta,
        )

    try:
        x, y, bw, bh, space, inferred = _resolve_roi_with_meta(doubt, w, h)
    except RoiError as exc:
        return Evidence(tool="zoom", unavailable=exc.code,
                        meta={"reason_code": exc.code,
                              "reason_zh": exc.detail_zh,
                              "reason_en": exc.detail_en,
                              "frame_size": [w, h],
                              "coordinate_space": str(doubt.coordinate_space or "")})

    # 分支 2：无 target_handle 且传 roi + anchor_t → 零 Token 本地单目标跟踪双向兜底
    if not target_handle and anchor_t is not None and (doubt.t_end or 0.0) > (doubt.t_start or 0.0):
        sot = roi_tracker.run_local_sot_tracker(
            path,
            start_s=float(doubt.t_start),
            end_s=float(doubt.t_end),
            initial_xyxy=[x, y, x + bw, y + bh],
            anchor_t=float(anchor_t),
            fps=eff_zoom_fps,
            max_frames=max_frames,
            pad=0.25,
        )
        if sot.get("ok") and sot.get("crops"):
            forward_frames, stamps, scale, track_meta = roi_focus.extract_dynamic_focus_frames(
                path,
                sot["crops"],
                frames_bgr=sot["frames_bgr"],
                fps=eff_zoom_fps,
                target_label="sot",
            )
            if forward_frames:
                fw_sot, fh_sot = sot.get("frame_size", [w, h])
                sot_meta: dict[str, Any] = {
                    "scale": scale,
                    "region": [x, y, bw, bh],
                    "crop_region": [sot["crops"][0].x, sot["crops"][0].y, sot["crops"][0].w, sot["crops"][0].h],
                    "coordinate_space": space,
                    "coordinate_space_inferred": inferred,
                    "roi_layout": space.split("_", 1)[-1],
                    "frame_size": [fw_sot, fh_sot],
                    "order": req_order,
                    "frame_order": req_order,
                    "dynamic_tracking": True,
                    "tracker_method": sot["tracker_method"],
                    **track_meta,
                    "source_frames": sot.get("source_frames") or [],
                    "t0": stamps[0] if stamps else None,
                    "t1": stamps[-1] if stamps else None,
                }
                out_frames = _apply_darkroom_to_zoom(list(forward_frames), sot_meta, enhance=req_enhance, quality=84)
                rev_stamps = list(stamps)
                if req_order == "reverse":
                    out_frames = _encode_b64_reverse_frames(out_frames, stamps, eff_zoom_fps, quality=84)
                    rev_stamps = list(reversed(stamps))
                    sot_meta["canonical_forward_frames_b64"] = forward_frames
                    sot_meta["reverse_timestamps"] = rev_stamps
                if reverse_degraded:
                    sot_meta["degradation"] = reverse_degraded
                    sot_meta["reason_code"] = reverse_degraded
                return Evidence(
                    tool="zoom",
                    frames_b64=out_frames,
                    timestamps=stamps,
                    note=f"零 Token 本地 SOT 双向跟随裁切（{sot['tracker_method']}）",
                    meta=sot_meta,
                )

    note = "按明确 ROI/目标框裁切"
    region = FocusRegion(x=x, y=y, w=bw, h=bh,
                         t_start=float(doubt.t_start), t_end=float(doubt.t_end),
                         area_ratio=(bw * bh) / float(max(1, w * h)), reason="doubt")
    # 与 roi_focus.extract_focus_frames 的默认 pad 保持一致：报告真实裁切区。
    crop = region.padded(0.2, w, h)
    forward_frames, stamps, scale = extract_focus_frames(
        path, region, frame_w=w, frame_h=h,
        fps=eff_zoom_fps, max_frames=max_frames)
    z_meta: dict[str, Any] = {
        "scale": scale,
        "region": [x, y, bw, bh],
        "crop_region": [crop.x, crop.y, crop.w, crop.h],
        "coordinate_space": space,
        "coordinate_space_inferred": inferred,
        "roi_layout": space.split("_", 1)[-1],
        "frame_size": [w, h],
        "order": req_order,
        "frame_order": req_order,
        "t0": stamps[0] if stamps else None,
        "t1": stamps[-1] if stamps else None,
    }
    out_frames = _apply_darkroom_to_zoom(list(forward_frames), z_meta, enhance=req_enhance, quality=84)
    rev_stamps = list(stamps)
    if req_order == "reverse" and out_frames:
        out_frames = _encode_b64_reverse_frames(list(out_frames), list(stamps), eff_zoom_fps, quality=84)
        rev_stamps = list(reversed(stamps))
        z_meta["canonical_forward_frames_b64"] = list(forward_frames)
        z_meta["reverse_timestamps"] = rev_stamps
    if reverse_degraded:
        z_meta["degradation"] = reverse_degraded
        z_meta["reason_code"] = reverse_degraded
    return Evidence(tool="zoom", frames_b64=out_frames, timestamps=stamps, note=note, meta=z_meta)


def _adaptive_motion_indices(
    frames_bgr: list[Any],
    timestamps: list[float],
    limit: int,
    max_gap_s: float,
) -> list[int]:
    """Keep first/last frames + gap guards, allocating remaining budget to highest motion change."""
    import numpy as np

    n = len(frames_bgr)
    if n <= limit:
        return list(range(n))
    selected: set[int] = {0, n - 1}
    # Step 1: enforce max_gap_s floor so static spans never create blind holes
    last_t = timestamps[0]
    for i in range(1, n - 1):
        if timestamps[i] - last_t >= max_gap_s:
            selected.add(i)
            last_t = timestamps[i]
    # Step 2: rank remaining frames by frame-to-frame luminance diff and fill up to limit
    scores: list[tuple[float, int]] = []
    prev_small = cv2.cvtColor(cv2.resize(frames_bgr[0], (160, 90)), cv2.COLOR_BGR2GRAY)
    for i in range(1, n):
        cur_small = cv2.cvtColor(cv2.resize(frames_bgr[i], (160, 90)), cv2.COLOR_BGR2GRAY)
        diff = float(np.mean(cv2.absdiff(cur_small, prev_small)))
        scores.append((diff, i))
        prev_small = cur_small
    scores.sort(key=lambda item: item[0], reverse=True)
    for _score, idx in scores:
        if len(selected) >= limit:
            break
        selected.add(idx)
    out = sorted(selected)
    if len(out) > limit:
        step_idxs = [int(round(k * (len(out) - 1) / max(1, limit - 1))) for k in range(limit)]
        out = sorted({out[j] for j in step_idxs} | {0, n - 1})
    return out


def _reverse_inspect_enabled() -> bool:
    raw = os.environ.get("PANOPTES_ENABLE_REVERSE_INSPECT", "1").strip().lower()
    return raw not in ("0", "false", "no", "off")


def _encode_bgr_jpeg(frame_bgr: Any, stamp_s: float, fps: float, *, quality: int = 80,
                     reverse_idx: int = 0, reverse_total: int = 0) -> str:
    import io

    from PIL import Image

    from ..media import frames as frames_mod

    img = Image.fromarray(frame_bgr[:, :, ::-1])
    if reverse_idx > 0 and reverse_total > 0:
        frames_mod.stamp_reverse_watermark(
            img, stamp_s, fps, rev_index=reverse_idx, rev_total=reverse_total,
        )
    else:
        frames_mod.stamp_timestamp(img, stamp_s, fps)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=quality)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def _encode_b64_reverse_frames(
    forward_b64: list[str],
    timestamps: list[float],
    fps: float,
    *,
    quality: int = 80,
) -> list[str]:
    """From forward raw frames build reverse-ordered frames carrying `[REV k/N]` watermark."""
    import io

    from PIL import Image

    from ..media import frames as frames_mod

    n = len(forward_b64)
    out: list[str] = []
    for k, rev_i in enumerate(range(n - 1, -1, -1)):
        raw_bytes = base64.b64decode(forward_b64[rev_i])
        img = Image.open(io.BytesIO(raw_bytes)).convert("RGB")
        ts = float(timestamps[rev_i]) if rev_i < len(timestamps) else 0.0
        frames_mod.stamp_reverse_watermark(
            img, ts, fps, rev_index=k + 1, rev_total=n,
        )
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=quality)
        out.append(base64.b64encode(buf.getvalue()).decode("ascii"))
    return out


def tool_dense_frames(video: str | Path, doubt: Doubt, *, max_frames: int = 12,
                      fps: float = 0.0) -> Evidence:
    """短区间高帧率连续帧：支持 TimeBase 对齐步进（frame_step>=1）、等弧长重采样与可控倒放溯因。"""
    import io

    from PIL import Image

    from ..media import frame_cache, frames as frames_mod

    path = Path(str(video))
    w, h, src_fps = _video_meta(path)
    if w <= 0:
        return Evidence(tool="dense_frames", unavailable="视频无法解码")
    t0 = max(0.0, float(doubt.t_start))
    t1 = max(t0 + 0.4, float(doubt.t_end))
    span = max(0.4, t1 - t0)
    cap_frames = min(45, max(2, int(max_frames or 12)))
    explicit_fps = float(fps or getattr(doubt, "fps", 0.0) or 0.0)
    req_step = max(0, int(getattr(doubt, "frame_step", 0) or 0))
    req_order = str(getattr(doubt, "order", "forward") or "forward").strip().lower()
    if req_order not in ("forward", "reverse"):
        req_order = "forward"
    reverse_degraded = ""
    if req_order == "reverse" and not _reverse_inspect_enabled():
        req_order = "forward"
        reverse_degraded = "reverse_inspect_disabled"

    min_fps = 5.0 if span <= 4.5 else (4.0 if span <= 6.5 else (2.5 if span <= 16.0 else 1.0))
    eff_fps = explicit_fps if explicit_fps > 0 else min(12.0, max(min_fps, cap_frames / span))
    target_w = 1280 if span <= 16.0 else 960
    frame_width = min(max(320, w), target_w) & ~1
    quality = 82 if span <= 16.0 else 78

    if req_step >= 1:
        cache_params = frame_cache.inspection_cache_params(
            order=req_order,
            frame_step=req_step,
            adaptive_dedup=bool(getattr(doubt, "adaptive_dedup", False)),
            target_handle=str(getattr(doubt, "target_handle", "") or ""),
            enhance=str(getattr(doubt, "enhance", "none") or "none"),
            extra={
                "t0": round(t0, 4),
                "t1": round(t1, 4),
                "max_frames": cap_frames,
                "width": frame_width,
            },
        )
        step_res = frames_mod.decode_step_frames(
            path,
            t0,
            t1,
            frame_step=req_step,
            width=frame_width,
            max_frames=cap_frames,
            pts_us=list(getattr(doubt, "pts_us", ()) or ()) or None,
            source_id=str(getattr(doubt, "source_id", "") or path.name or "video"),
            timebase_id=str(getattr(doubt, "timebase_id", "") or "tb_video"),
        )
        if not step_res.frames_bgr:
            return Evidence(tool="dense_frames", unavailable="没有可用帧")
        use_fps = max(eff_fps, float(src_fps or 25.0) / float(max(1, step_res.effective_step)))
        forward_b64 = [
            _encode_bgr_jpeg(frame, ts, use_fps, quality=quality)
            for frame, ts in zip(step_res.frames_bgr, step_res.timestamps, strict=True)
        ]
        pbytes = _estimate_b64_payload_bytes(forward_b64)
        if pbytes > _MAX_SAFE_PAYLOAD_BYTES:
            forward_b64 = [
                _encode_bgr_jpeg(frame, ts, use_fps, quality=64)
                for frame, ts in zip(step_res.frames_bgr, step_res.timestamps, strict=True)
            ]
            pbytes = _estimate_b64_payload_bytes(forward_b64)

        canonical_stamps = [round(float(t), 4) for t in step_res.timestamps]
        out_frames = forward_b64
        rev_stamps = list(canonical_stamps)
        if req_order == "reverse":
            n_rev = len(step_res.frames_bgr)
            out_frames = [
                _encode_bgr_jpeg(
                    step_res.frames_bgr[n_rev - 1 - k],
                    canonical_stamps[n_rev - 1 - k],
                    use_fps,
                    quality=64 if pbytes > _MAX_SAFE_PAYLOAD_BYTES else quality,
                    reverse_idx=k + 1,
                    reverse_total=n_rev,
                )
                for k in range(n_rev)
            ]
            rev_stamps = list(reversed(canonical_stamps))
            pbytes = _estimate_b64_payload_bytes(out_frames)

        meta: dict[str, Any] = {
            "fps": round(len(canonical_stamps) / span, 2),
            "width": step_res.width or frame_width,
            "frame_step": req_step,
            "effective_step": step_res.effective_step,
            "frame_indices": step_res.frame_indices,
            "source_frames": step_res.source_frames,
            "timebase_source": step_res.timebase_source,
            "boundary_eligible": step_res.boundary_eligible,
            "order": req_order,
            "frame_order": req_order,
            "payload_bytes": pbytes,
            "cache_key_preview": frame_cache.make_key(path, kind="frames.step", params=cache_params),
            "t0": canonical_stamps[0] if canonical_stamps else t0,
            "t1": canonical_stamps[-1] if canonical_stamps else t0,
        }
        if reverse_degraded:
            meta["degradation"] = reverse_degraded
            meta["reason_code"] = reverse_degraded
        if req_order == "reverse":
            meta["canonical_forward_frames_b64"] = forward_b64
            meta["reverse_timestamps"] = rev_stamps
        return Evidence(
            tool="dense_frames",
            frames_b64=out_frames,
            timestamps=canonical_stamps,
            note=f"frame_step={step_res.effective_step} ({req_order}) 物理帧步进",
            meta=meta,
        )

    if bool(getattr(doubt, "adaptive_dedup", False)) and span >= 6.0 and cap_frames >= 8:
        # 059 T009/T010：显式 fps>0 不被 min(4.0, ...) 暗降，至少保底 max(eff_fps, 4.0) 池密度
        pool_fps = max(eff_fps, 4.0) if explicit_fps > 0 else min(6.0, max(eff_fps * 1.6, 2.0))
        try:
            raw_frames = frames_mod.decode_frames(path, t0, span, fps=pool_fps, width=frame_width)
        except Exception as exc:  # noqa: BLE001
            return Evidence(tool="dense_frames", unavailable=f"{type(exc).__name__}")
        if not raw_frames:
            return Evidence(tool="dense_frames", unavailable="没有可用帧")
        raw_stamps = [round(t0 + i / max(0.1, pool_fps), 3) for i in range(len(raw_frames))]
        gap_floor = max(1.2, span / max(4.0, cap_frames * 0.45))
        keep = frames_mod.arc_length_subsample(raw_frames, raw_stamps, cap_frames, gap_floor)
        forward_payloads: list[str] = []
        stamps: list[float] = []
        for idx in keep:
            frame = raw_frames[idx]
            img = Image.fromarray(frame[:, :, ::-1])
            frames_mod.stamp_timestamp(img, raw_stamps[idx], pool_fps)
            buf = io.BytesIO()
            img.save(buf, "JPEG", quality=quality)
            forward_payloads.append(base64.b64encode(buf.getvalue()).decode("ascii"))
            stamps.append(raw_stamps[idx])
        pbytes = _estimate_b64_payload_bytes(forward_payloads)
        if pbytes > _MAX_SAFE_PAYLOAD_BYTES:
            forward_payloads = []
            for idx in keep:
                frame = raw_frames[idx]
                img = Image.fromarray(frame[:, :, ::-1])
                frames_mod.stamp_timestamp(img, raw_stamps[idx], pool_fps)
                buf = io.BytesIO()
                img.save(buf, "JPEG", quality=64)
                forward_payloads.append(base64.b64encode(buf.getvalue()).decode("ascii"))
            pbytes = _estimate_b64_payload_bytes(forward_payloads)

        out_frames = forward_payloads
        rev_stamps = list(stamps)
        if req_order == "reverse":
            n_rev = len(keep)
            out_frames = [
                _encode_bgr_jpeg(
                    raw_frames[keep[n_rev - 1 - k]],
                    stamps[n_rev - 1 - k],
                    pool_fps,
                    quality=64 if pbytes > _MAX_SAFE_PAYLOAD_BYTES else quality,
                    reverse_idx=k + 1,
                    reverse_total=n_rev,
                )
                for k in range(n_rev)
            ]
            rev_stamps = list(reversed(stamps))
            pbytes = _estimate_b64_payload_bytes(out_frames)

        actual_fps = len(stamps) / span
        meta = {
            "fps": round(actual_fps, 2),
            "width": frame_width,
            "adaptive_dedup": True,
            "arc_length_sampling": True,
            "candidate_frames": len(raw_frames),
            "payload_bytes": pbytes,
            "order": req_order,
            "frame_order": req_order,
            "t0": stamps[0] if stamps else t0,
            "t1": stamps[-1] if stamps else t0,
        }
        if reverse_degraded:
            meta["degradation"] = reverse_degraded
            meta["reason_code"] = reverse_degraded
        if req_order == "reverse":
            meta["canonical_forward_frames_b64"] = forward_payloads
            meta["reverse_timestamps"] = rev_stamps
        return Evidence(
            tool="dense_frames",
            frames_b64=out_frames,
            timestamps=stamps,
            note=f"{actual_fps:.1f}fps 等弧长自适应连续帧（从 {len(raw_frames)} 候选帧优选 {len(stamps)} 帧）",
            meta=meta,
        )

    try:
        extracted = frames_mod.extract(path, t0, span, fps=eff_fps, width=frame_width,
                                       dedup=False, max_frames=cap_frames,
                                       quality=quality, stamp_offset_s=t0)
    except Exception as exc:  # noqa: BLE001 - 工具失败必须显式降级
        return Evidence(tool="dense_frames", unavailable=f"{type(exc).__name__}")
    forward_b64 = list(extracted.b64_jpegs)
    stamps = [round(t0 + float(t), 3) for t in (extracted.timestamps or [])]
    out_frames = forward_b64
    rev_stamps = list(stamps)
    if req_order == "reverse" and forward_b64:
        out_frames = _encode_b64_reverse_frames(forward_b64, stamps, eff_fps, quality=quality)
        rev_stamps = list(reversed(stamps))
    pbytes = _estimate_b64_payload_bytes(out_frames)
    meta = {
        "fps": round(eff_fps, 2),
        "width": frame_width,
        "payload_bytes": pbytes,
        "order": req_order,
        "frame_order": req_order,
        "t0": stamps[0] if stamps else t0,
        "t1": stamps[-1] if stamps else t0,
    }
    if reverse_degraded:
        meta["degradation"] = reverse_degraded
        meta["reason_code"] = reverse_degraded
    if req_order == "reverse":
        meta["canonical_forward_frames_b64"] = forward_b64
        meta["reverse_timestamps"] = rev_stamps
    return Evidence(tool="dense_frames", frames_b64=out_frames,
                    timestamps=stamps, note=f"{eff_fps:.1f}fps 连续帧 ({req_order})",
                    meta=meta)


def _compensate_camera_shift(prev_gray: Any, curr_gray: Any) -> tuple[Any, float]:
    """Estimate sub-pixel camera pan via phase correlation and align ``prev_gray``.

    Returns ``(aligned_prev, shift_px)``. Static/constant/uncertain frames keep
    ``prev_gray`` untouched with ``0.0`` shift so stationary-camera bursts never blur.
    """
    import numpy as np

    if prev_gray is None or curr_gray is None or prev_gray.shape != curr_gray.shape:
        return prev_gray, 0.0
    h, w = curr_gray.shape[:2]
    if h < 12 or w < 12:
        return prev_gray, 0.0
    pw, ph = 80, 48
    p_small = cv2.resize(prev_gray, (pw, ph), interpolation=cv2.INTER_AREA).astype(np.float32)
    c_small = cv2.resize(curr_gray, (pw, ph), interpolation=cv2.INTER_AREA).astype(np.float32)
    if float(p_small.std()) < 1.5 or float(c_small.std()) < 1.5:
        return prev_gray, 0.0
    p_small -= float(p_small.mean())
    c_small -= float(c_small.mean())
    hann = np.outer(np.hanning(ph), np.hanning(pw)).astype(np.float32)
    (dx_s, dy_s), resp = cv2.phaseCorrelate(p_small * hann, c_small * hann)
    if not (math.isfinite(dx_s) and math.isfinite(dy_s) and math.isfinite(resp)) or resp < 0.45:
        return prev_gray, 0.0
    dx = float(dx_s) * (float(w) / float(pw))
    dy = float(dy_s) * (float(h) / float(ph))
    mag = math.hypot(dx, dy)
    if mag < 1.0 or mag > 0.18 * float(min(w, h)):
        return prev_gray, 0.0
    mat = np.float32([[1.0, 0.0, dx], [0.0, 1.0, dy]])
    aligned = cv2.warpAffine(prev_gray, mat, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    return aligned, round(mag, 2)


def _refine_l0_anomaly_scores(samples: list[dict[str, Any]], grid_rows: int, grid_cols: int) -> bool:
    """Suppress chronic steady-flow baselines so crowded scenes surface true kinetic bursts.

    Returns True when the clip exhibits a chronically active background baseline.
    """
    import numpy as np

    n = len(samples)
    if n < 3:
        return False
    keys = [(r, c) for r in range(grid_rows) for c in range(grid_cols)]
    cell_mat = np.array(
        [[float((s.get("cell_scores") or {}).get(k, 0.0)) for k in keys] for s in samples],
        dtype=np.float32,
    )
    raw_arr = np.array([float(s.get("raw_motion", s.get("score", 0.0))) for s in samples], dtype=np.float32)
    steady_busy = float(np.median(raw_arr)) >= 0.12
    half_win = max(5, min(28, n // 4))
    for i, item in enumerate(samples):
        lo = max(0, i - half_win)
        hi = min(n, i + half_win + 1)
        # 30th-percentile baseline catches genuine multi-second clashes (e.g. 5–8s fights)
        # without self-canceling the cluster inside its own local window.
        local_base = np.percentile(cell_mat[lo:hi], 30, axis=0)
        excess = np.maximum(0.0, cell_mat[i] - 0.70 * local_base)
        item["burst_scores"] = {keys[idx]: float(excess[idx]) for idx in range(len(keys)) if excess[idx] > 0.0}
        max_burst = float(excess.max()) if excess.size else 0.0
        accel = float(item.get("accel", 0.0))
        cut_jump = float(item.get("cut_jump", 0.0))
        chroma_surge = float(item.get("chroma_surge", 0.0))
        raw_m = float(raw_arr[i])
        burst_mix = max(0.65 * max_burst + 0.30 * accel + 0.18 * cut_jump, 0.85 * chroma_surge)
        if steady_busy:
            refined = max(burst_mix, 0.45 * raw_m)
        else:
            refined = max(raw_m, burst_mix)
        item["score"] = round(min(1.0, float(refined)), 4)
    return steady_busy


def _cluster_l0_candidates(
    samples: list[dict[str, Any]],
    *,
    t0: float,
    t1: float,
    top_k: int = 10,
    grid_rows: int = 3,
    grid_cols: int = 4,
    steady_busy: bool = False,
) -> tuple[list[dict[str, Any]], list[list[float]]]:
    """Deterministically cluster 4x3 spatial grid activity bursts into ranked candidate windows."""
    if not samples:
        return [], []
    span = max(0.5, t1 - t0)
    merge_gap = min(1.5, max(1.0, span * 0.06)) if span <= 30.0 else max(2.0, min(12.0, span * 0.012))
    pad_s = min(0.8, max(0.4, span * 0.04)) if span <= 30.0 else max(1.0, min(6.0, span * 0.006))

    def _local_threshold(chunk: Sequence[dict[str, Any]]) -> float:
        vals = sorted(float(s["score"]) for s in chunk)
        med = vals[len(vals) // 2]
        devs = sorted(abs(v - med) for v in vals)
        mad = devs[len(devs) // 2]
        p80 = vals[min(len(vals) - 1, int(len(vals) * 0.80))]
        local_floor = med + max(0.004, 2.2 * mad)
        # Never let a flat baseline (p80 ~= med) pull threshold down onto stationary frames.
        thr = max(0.006, local_floor if p80 <= med + 0.002 else min(p80, local_floor))
        return thr if thr > med else (med + 0.004)

    n_strata = min(6, max(3, int(math.ceil(span / 300.0)))) if span > 300.0 else 1
    stratum_w = span / float(n_strata)
    if n_strata > 1:
        per_stratum: list[list[dict[str, Any]]] = [[] for _ in range(n_strata)]
        for item in samples:
            s_idx = min(n_strata - 1, max(0, int((float(item["t"]) - t0) / stratum_w)))
            per_stratum[s_idx].append(item)
        thresholds = [
            (_local_threshold(chunk) if chunk else 1.0)
            for chunk in per_stratum
        ]
        active = [
            item
            for item in samples
            if float(item["score"]) >= thresholds[min(n_strata - 1, max(0, int((float(item["t"]) - t0) / stratum_w)))]
        ]
    else:
        threshold = _local_threshold(samples)
        active = [s for s in samples if float(s["score"]) >= threshold]

    clusters: list[list[dict[str, Any]]] = []
    for item in active:
        if clusters and float(item["t"]) - float(clusters[-1][-1]["t"]) <= merge_gap:
            clusters[-1].append(item)
        else:
            clusters.append([item])

    candidates: list[dict[str, Any]] = []
    cand_strata: list[int] = []
    for cl in clusters:
        best = max(cl, key=lambda x: float(x["score"]))
        c_start = max(t0, round(float(cl[0]["t"]) - pad_s, 2))
        c_end = min(t1, round(float(cl[-1]["t"]) + pad_s, 2))
        if c_end - c_start < 2.0:
            mid = float(best["t"])
            half_min = 1.0 if span <= 30.0 else 2.0
            c_start = max(t0, round(mid - half_min, 2))
            c_end = min(t1, round(mid + half_min, 2))
        cell_totals: dict[tuple[int, int], float] = {}
        for item in cl:
            src_cells = item.get("burst_scores") if steady_busy and item.get("burst_scores") else (item.get("cell_scores") or {})
            for (r, c), val in src_cells.items():
                cell_totals[(r, c)] = cell_totals.get((r, c), 0.0) + float(val)
        hot = sorted(cell_totals.items(), key=lambda kv: kv[1], reverse=True)[:3]
        hot_labels = [f"r{r}c{c}" for (r, c), _v in hot]
        hotspot_roi = None
        if hot:
            rs = [r for (r, _c), _v in hot]
            cs = [c for (_r, c), _v in hot]
            x1 = max(0.0, round(min(cs) / float(grid_cols) - 0.05, 3))
            y1 = max(0.0, round(min(rs) / float(grid_rows) - 0.05, 3))
            x2 = min(1.0, round((max(cs) + 1) / float(grid_cols) + 0.05, 3))
            y2 = min(1.0, round((max(rs) + 1) / float(grid_rows) + 0.05, 3))
            hotspot_roi = {"bbox": [x1, y1, x2, y2], "coordinate_space": "normalized_xyxy"}
        peak_cut = max(float(item.get("cut_jump", 0.0)) for item in cl)
        peak_acc = max(float(item.get("accel", 0.0)) for item in cl)
        peak_shift = max(float(item.get("cam_shift_px", 0.0)) for item in cl)
        peak_chroma = max(float(item.get("chroma_surge", 0.0)) for item in cl)
        if peak_cut >= 0.45 and float(best.get("cut_jump", 0.0)) >= 0.35:
            sig_kind = "cut_or_exposure"
        elif peak_chroma >= 0.25 and peak_chroma >= peak_cut * 0.75:
            sig_kind = "chroma_surge"
        elif peak_cut >= 0.28:
            sig_kind = "cut_or_exposure"
        elif peak_acc >= 0.10:
            sig_kind = "kinetic_burst"
        elif peak_shift >= 2.0:
            sig_kind = "camera_shift"
        else:
            sig_kind = "local_surge"
        cand_strata.append(min(n_strata - 1, max(0, int((float(best["t"]) - t0) / stratum_w))))
        candidates.append({
            "t_start": c_start,
            "t_end": c_end,
            "peak_t": round(float(best["t"]), 2),
            "peak_score": round(float(best["score"]), 4),
            "hot_grid_cells": hot_labels,
            "hotspot_roi": hotspot_roi,
            "signal_kind": sig_kind,
            "cam_shift_px": round(peak_shift, 2),
        })

    cap_k = max(1, int(top_k))
    if n_strata > 1 and len(candidates) > cap_k:
        # 054 D8b: Guarantee top-1 slot per active time stratum before filling remaining global top-k.
        selected_idxs: set[int] = set()
        for s_idx in range(n_strata):
            in_stratum = [idx for idx, st in enumerate(cand_strata) if st == s_idx]
            if in_stratum:
                best_idx = max(in_stratum, key=lambda idx: float(candidates[idx]["peak_score"]))
                selected_idxs.add(best_idx)
                if len(selected_idxs) >= cap_k:
                    break
        if len(selected_idxs) < cap_k:
            by_score = sorted(
                range(len(candidates)),
                key=lambda idx: float(candidates[idx]["peak_score"]),
                reverse=True,
            )
            for idx in by_score:
                if idx not in selected_idxs:
                    selected_idxs.add(idx)
                    if len(selected_idxs) >= cap_k:
                        break
        ranked = [candidates[idx] for idx in sorted(selected_idxs)]
    else:
        ranked = sorted(candidates, key=lambda item: float(item["peak_score"]), reverse=True)[:cap_k]
    ranked.sort(key=lambda item: float(item["t_start"]))

    # Compute static baseline intervals (gaps between active windows >= 15s)
    static_spans: list[list[float]] = []
    cursor = t0
    for cw in ranked:
        if cw["t_start"] - cursor >= 15.0:
            static_spans.append([round(cursor, 1), round(cw["t_start"], 1)])
        cursor = max(cursor, float(cw["t_end"]))
    if t1 - cursor >= 15.0:
        static_spans.append([round(cursor, 1), round(t1, 1)])
    return ranked, static_spans


def _probe_audio_channel_and_spikes(
    path: Path,
    *,
    t0: float = 0.0,
    t1: float = 0.0,
    asr_available: bool = False,
) -> tuple[str, list[dict[str, Any]]]:
    """059 T023: Probe audio track state (`audio_present|audio_absent|asr_unavailable`) + acoustic spikes."""
    import numpy as np
    import subprocess
    from ..signals.frame_diff import acoustic_energy_spikes

    has_audio = False
    try:
        from ..media.audio import probe_audio_media

        info = probe_audio_media(path)
        has_audio = bool(getattr(info, "has_audio", False))
    except Exception:
        has_audio = False

    if not has_audio:
        return "audio_absent", []

    state = "audio_present" if asr_available else "asr_unavailable"
    spikes: list[dict[str, Any]] = []
    try:
        cmd = ["ffmpeg", "-v", "error"]
        if t0 > 0:
            cmd.extend(["-ss", f"{t0:.3f}"])
        if t1 > t0:
            cmd.extend(["-t", f"{max(0.5, t1 - t0):.3f}"])
        cmd.extend(["-i", str(path), "-vn", "-ac", "1", "-ar", "16000", "-f", "f32le", "pipe:1"])
        proc = subprocess.run(cmd, capture_output=True, timeout=8.0, check=False)
        if proc.returncode == 0 and proc.stdout:
            pcm = np.frombuffer(proc.stdout, dtype=np.float32)
            raw_spikes = acoustic_energy_spikes(pcm, sample_rate=16000)
            for sp in raw_spikes:
                spikes.append({**sp, "t_s": round(float(t0) + float(sp["t_s"]), 3)})
    except Exception:
        pass
    return state, spikes


def tool_motion_map(video: str | Path, doubt: Doubt, *, points: int = 0,
                    max_frames: int = 0) -> Evidence:
    """L0 免费空间网格发现雷达（4×3 网格帧差 + 切变 + SSIM 静态变化 + 声学三态）：**零模型调用**。"""
    import numpy as np

    from .effort import project_effort_profile
    from ..signals.frame_diff import (
        cusum_and_bocpd_changepoints,
        inject_control_windows,
        partitioned_matroid_select,
        static_background_change_channel,
    )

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
        span = max(0.5, t1 - t0)
        effort = str(getattr(doubt, "effort", "") or "high")
        prof = project_effort_profile(effort, span)
        requested_pts = int(points or 0) or int(max_frames or 0)
        if requested_pts > 0:
            # Never under-sample long videos just because caller passed a small max_frames like 40
            adaptive_floor = min(prof.l0_max_points, max(prof.l0_min_points, int(span * prof.l0_target_fps))) if span > 60.0 else requested_pts
            target_points = max(requested_pts, adaptive_floor)
        else:
            target_points = min(prof.l0_max_points, max(24 if span <= 60.0 else prof.l0_min_points, int(round(span * prof.l0_target_fps))))
        target_points = max(12, min(max(2400, int(prof.l0_max_points)), int(target_points)))

        grid_rows, grid_cols = 3, 4
        w_small, h_small = 160, 96  # divisible by 4 and 3
        cell_w, cell_h = w_small // grid_cols, h_small // grid_rows

        step = max(1, int(round(span * fps / max(2, target_points))))
        prev = None
        prev_hist = None
        prev_diff = None
        prev_bright_red = None
        prev_red_frac = 0.0
        decoded_count = 0
        samples: list[dict[str, Any]] = []
        gray_history: list[Any] = []
        gray_times: list[float] = []
        first_bgr: list[Any] = []
        idx = int(t0 * fps)
        end = int(t1 * fps)
        use_sequential = step <= 30  # Sequential grab() is ~5-10x faster than random seek on H.264!
        if use_sequential and idx > 0:
            cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
        while idx < end:
            if use_sequential:
                ok, frame = cap.read()
                if not ok:
                    break
                cur_idx = idx
                for _ in range(step - 1):
                    idx += 1
                    if idx >= end or not cap.grab():
                        break
                idx += 1
            else:
                cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
                ok, frame = cap.read()
                if not ok:
                    break
                cur_idx = idx
                idx += step
            decoded_count += 1
            if len(first_bgr) < 2:
                first_bgr.append(frame)
            small_bgr = cv2.resize(frame, (w_small, h_small), interpolation=cv2.INTER_AREA)
            small = cv2.cvtColor(small_bgr, cv2.COLOR_BGR2GRAY)
            if len(gray_history) < 300:
                gray_history.append(small)
                gray_times.append(round(cur_idx / fps, 2))
            b_ch = small_bgr[:, :, 0].astype(np.float32)
            g_ch = small_bgr[:, :, 1].astype(np.float32)
            r_ch = small_bgr[:, :, 2].astype(np.float32)
            bright_red = (r_ch > 135.0) & (r_ch > 1.55 * np.maximum(g_ch, b_ch)) & ((r_ch - 0.5 * (g_ch + b_ch)) > 40.0)
            cur_red_frac = float(bright_red.mean())
            lap_var = float(cv2.Laplacian(small, cv2.CV_64F).var())
            hist = cv2.calcHist([small], [0], None, [16], [0, 256]).ravel().astype(np.float32)
            hist_sum = float(hist.sum())
            if hist_sum > 0.0:
                hist /= hist_sum
            if prev is not None:
                aligned_prev, shift_px = _compensate_camera_shift(prev, small)
                diff = cv2.absdiff(small, aligned_prev)
                # Mask outer border strip introduced by camera shift compensation
                if shift_px >= 1.0:
                    pad_m = min(8, max(2, int(math.ceil(shift_px))))
                    diff[:pad_m, :] = 0
                    diff[-pad_m:, :] = 0
                    diff[:, :pad_m] = 0
                    diff[:, -pad_m:] = 0
                global_ratio = float((diff > 22).mean())
                accel_score = (
                    min(1.0, float((cv2.absdiff(diff, prev_diff) > 18).mean()) * 2.5)
                    if prev_diff is not None and prev_diff.shape == diff.shape
                    else 0.0
                )
                cut_jump = (
                    min(1.0, float(np.abs(hist - prev_hist).sum()) / 1.5)
                    if prev_hist is not None
                    else 0.0
                )
                new_red_frac = (
                    float((bright_red & (~prev_bright_red)).mean())
                    if prev_bright_red is not None
                    else 0.0
                )
                red_gain = max(0.0, cur_red_frac - prev_red_frac)
                # Suppress defocused/scene-cut flashes so chroma_surge highlights focused emergence inside a continuous view
                focus_weight = 1.0 if (lap_var >= 35.0 and cut_jump < 0.35) else 0.0
                chroma_surge = min(1.0, focus_weight * (red_gain * 4.0 + new_red_frac * 4.5))
                # 4x3 spatial grid activity so localized events (doors, crosswalks, falls) are never drowned out
                cell_scores: dict[tuple[int, int], float] = {}
                max_cell = 0.0
                for r in range(grid_rows):
                    for c in range(grid_cols):
                        patch = diff[r * cell_h: (r + 1) * cell_h, c * cell_w: (c + 1) * cell_w]
                        c_score = float((patch > 22).mean())
                        cell_scores[(r, c)] = c_score
                        if c_score > max_cell:
                            max_cell = c_score
                luma_jump = abs(float(np.mean(small)) - float(np.mean(prev))) / 255.0
                raw_motion = round(min(1.0, max(global_ratio, 0.72 * max_cell + 0.28 * global_ratio, luma_jump * 1.5)), 4)
                samples.append({
                    "t": round(cur_idx / fps, 2),
                    "global": round(global_ratio, 4),
                    "raw_motion": raw_motion,
                    "score": raw_motion,
                    "accel": round(accel_score, 4),
                    "cut_jump": round(cut_jump, 4),
                    "chroma_surge": round(chroma_surge, 4),
                    "cam_shift_px": shift_px,
                    "cell_scores": cell_scores,
                })
                prev_diff = diff
            prev = small
            prev_hist = hist
            prev_bright_red = bright_red
            prev_red_frac = cur_red_frac
        if not samples:
            return Evidence(tool="motion_map", unavailable="没有可用帧", meta={"decoded_frames": decoded_count})
        steady_busy = _refine_l0_anomaly_scores(samples, grid_rows, grid_cols)
        top_k = int(getattr(doubt, "top_k", 0) or prof.l0_top_k)
        candidates, static_spans = _cluster_l0_candidates(
            samples,
            t0=t0,
            t1=t1,
            top_k=top_k,
            grid_rows=grid_rows,
            grid_cols=grid_cols,
            steady_busy=steady_busy,
        )
        cp_res = cusum_and_bocpd_changepoints(
            [float(s["score"]) for s in samples],
            [float(s["t"]) for s in samples],
        )
        if span >= 6.0 and len(candidates) > 1:
            candidates = partitioned_matroid_select(
                candidates,
                t_start=t0,
                t_end=t1,
                total_budget=max(top_k, 6),
                min_per_bucket=1,
            )
        control_windows = inject_control_windows(
            candidates,
            t_start=t0,
            t_end=t1,
            samples=samples,
        )
        static_res = (
            static_background_change_channel(np.stack(gray_history), timestamps=gray_times, top_n=4)
            if len(gray_history) >= 2
            else {"static_candidate_windows": []}
        )
        static_cands = list(static_res.get("static_candidate_windows") or ())
        top_kinetic = max((float(cw.get("peak_score", 0.0)) for cw in candidates), default=0.0)
        for sc in static_cands:
            if not any(
                float(cw.get("t_start", 0.0)) <= float(sc["peak_t"]) <= float(cw.get("t_end", 0.0))
                for cw in candidates
            ):
                sc_entry = dict(sc)
                if steady_busy and top_kinetic > 0.0:
                    sc_entry["peak_score"] = round(min(float(sc_entry.get("peak_score", 0.0)), 0.45 * top_kinetic), 4)
                candidates.append(sc_entry)
        audio_state, audio_spikes = _probe_audio_channel_and_spikes(path, t0=t0, t1=t1)
        for sp in audio_spikes[:3]:
            ts_sp = float(sp["t_s"])
            if not any(float(cw.get("t_start", 0.0)) <= ts_sp <= float(cw.get("t_end", 0.0)) for cw in candidates):
                candidates.append({
                    "t_start": max(t0, round(ts_sp - 1.0, 2)),
                    "t_end": min(t1, round(ts_sp + 1.0, 2)),
                    "peak_t": ts_sp,
                    "peak_score": min(1.0, round(float(sp["strength"]) / 6.0, 4)),
                    "signal_kind": "acoustic_spike",
                })
        split_meta = detect_split_screen(first_bgr)
        osd_meta = extract_osd_clock_meta(first_bgr)
        peak = max(samples, key=lambda item: float(item["score"]))
        # Compact curve (<= 80 points) for lightweight LLM context
        stride = max(1, len(samples) // 80)
        compact_curve = [[s["t"], s["score"]] for s in samples[::stride]][:80]
        kind_labels_zh = {
            "chroma_surge": "色彩/饱和红域突增",
            "cut_or_exposure": "切镜/光照突变",
            "kinetic_burst": "局部加速突变",
            "camera_shift": "运镜对齐残差",
            "local_surge": "局部突增",
        }
        cand_brief = "、".join(
            f"{cw['t_start']:.0f}–{cw['t_end']:.0f}s({kind_labels_zh.get(str(cw.get('signal_kind') or ''), '突变')}·峰@{cw['peak_t']:.0f}s,{cw['peak_score']:.2f})"
            for cw in candidates[:8]
        )
        baseline_note = "已扣稳态背景" if steady_busy else "稀疏静态基线"
        note = (
            f"L0 空间网格+运镜对齐雷达完成（共 {len(samples)} 点，{grid_rows}×{grid_cols} 网格，{baseline_note}）："
            f"最高突变 {peak['score']:.1%} 在 {peak['t']:.2f}s；"
            f"发现 {len(candidates)} 个重点候选窗"
            + (f"：{cand_brief}" if cand_brief else "（全片呈低动态基线）")
        )
        return Evidence(
            tool="motion_map",
            note=note,
            meta={
                "curve": compact_curve,
                "peak_t": peak["t"],
                "peak_ratio": peak["score"],
                "steady_busy_baseline": steady_busy,
                "decoded_frames": decoded_count,
                "samples_evaluated": len(samples),
                "grid_shape": [grid_rows, grid_cols],
                "candidate_windows": candidates,
                "changepoints": cp_res["changepoints"],
                "changepoint_probabilities": cp_res["changepoint_probabilities"],
                "control_windows": control_windows,
                "static_baseline_spans": static_spans,
                "static_change_candidates": static_cands,
                "audio_state": audio_state,
                "audio_spikes": audio_spikes,
                "split_screen": split_meta,
                "osd_clocks": osd_meta,
                "t0": t0,
                "t1": t1,
            },
        )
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
        decoded_count = 0
        for index, t_s in enumerate(times):
            cap.set(cv2.CAP_PROP_POS_MSEC, t_s * 1000.0)
            ok, frame = cap.read()
            if not ok or frame is None:
                continue
            decoded_count += 1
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
                                  "verdict": "unknown", "samples": 0,
                                  "decoded_frames": decoded_count})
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
                "decoded_frames": decoded_count,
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


def describe(evidence: Evidence, lang: str = "zh", *, domain_hint: str = "generic") -> str:
    """给视觉调用的前置说明：领域中立核心 + 按需场景核验卡（宪法 VII / 049 FR-013）。"""
    span = ""
    if evidence.timestamps:
        span = f"{evidence.timestamps[0]:.2f}–{evidence.timestamps[-1]:.2f}s"
    is_zoom = evidence.tool == "zoom"
    is_sheet = str((evidence.meta or {}).get("layout") or "") == "contact_sheet"
    is_reverse = str((evidence.meta or {}).get("frame_order") or (evidence.meta or {}).get("order") or "forward") == "reverse"
    domain = str(domain_hint or "generic").strip().lower()

    if lang == "en":
        reverse_clause = (
            "[REVERSE CAUSAL MODE (`eyes.describe@reverse`)]: Frames are ordered BACKWARD in time (`[REV 1/N]` latest -> `[REV N/N]` earliest). "
            "Trace backward from the aftermath (`[REV 1/N]`) to localize when the object/person/anomaly originated or changed state, then present your final answer in CANONICAL FORWARD chronological timestamps (`t=XX.XXs`). "
            if is_reverse else ""
        )
        sheet_clause = (
            "Each image is a 2x2 contact sheet of 4 chronological frames (top-left -> top-right -> bottom-left -> bottom-right), "
            "each stamped with its absolute timestamp t=XX.Xs. Use this coarse grid as a high-recall STATE-TRANSITION LOCATOR: "
            "(a) collapse unchanged/idle baseline spans into one brief range line; "
            "(b) for EVERY interval where any task-relevant gating state changes or activity appears (even if visible in only 1-2 panels!), "
            "explicitly list `[first_panel_t - last_panel_t]`, what changed, and the spatial region so the caller can target tight `dense_frames` / `zoom` windows. "
            "Never declare final fine-action counts or verdicts from thumbnails alone. "
            if is_sheet else ""
        )
        zoom_clause = (
            "This is a magnified native-pixel ROI crop—inspect the exact detail cleanly and state clearly what is confirmed vs obstructed. "
            if is_zoom else
            "If any target critical to the question (distant door gap, small sign/countdown, hand-object contact, posture, or seam) "
            "is too small, blurry, or occluded in wide view, explicitly write `[needs_zoom: <approx region e.g. upper-right>]` instead of guessing. "
        )
        core = (
            f"These are `{evidence.tool}` evidence frames ({span}, {len(evidence.frames_b64)} images"
            + (f", {len(evidence.timestamps)} timepoints" if is_sheet else "")
            + "). Quote the burned-in absolute timestamps `t=XX.Xs` verbatim—never renumber from 0. "
            + reverse_clause
            + sheet_clause
            + "Report concisely in structured chronological ranges (merge unchanged consecutive frames, <=600 words): "
            "(1) Note camera view (fixed/moving) and flag any visible OSD clock jump, scene cut, or split-screen replay; "
            "(2) Describe directly visible subjects, locations, counts, movement vs standstill relative to fixed scene landmarks, "
            "and exact transition timestamps relevant to the question; "
            f"(3) {zoom_clause}"
            "Say 'cannot tell' when unclear, describe only visible content, and never infer outside the region."
        )
        if domain == "traffic_collision":
            contact_rule = (
                "In these magnified ROI seam frames: (a) check both subjects' bottom tyre-to-asphalt / ground-contact Y height to verify whether they lie on the SAME road depth plane (ruling out foreground/background perspective overlap); "
                "(b) trace the gap across consecutive timestamps from pre-contact approach -> closest moment -> post-contact hold. Note that low-speed urban scrapes/impacts (~10-25 km/h) in compressed dashcam video rarely show flying debris or severe body crumpling; "
                "therefore, if the zoomed seam directly shows an open road gap closing to ZERO asphalt gap with bumpers/fenders/tyres pressed flush together at the same ground depth plane AND an abrupt synchronized stop/wedged lock in an active lane or intersection (not ordinary red-light queuing), explicitly conclude CONFIRMED COLLISION / PHYSICAL CONTACT (naming exact touching parts, timestamps, and pre-contact lane/heading violation). "
                "Declare NO CONTACT only if open asphalt clearance persists between tyres/bumpers or vehicles continue past each other; declare UNRESOLVED only if blur, glare, or occlusion completely hides the touching boundary."
                if is_zoom else
                "In a wide full-frame view, NEVER declare 'no contact' merely from apparent clearance when two non-ego vehicles stop adjacent/tightly beside each other over a crosswalk/lane line—explicitly flag it as SUSPECTED COLLISION / NEEDS ROI ZOOM + GAP MEASUREMENT."
            )
            core += (
                "\n[Traffic Collision Verification Card]: Check OSD clock/speed (HH:MM:SS, km/h), crosswalk/lane markings, and split-screen replays (Front/Left/Right/Rear). "
                "Judge vehicle motion ONLY against fixed road landmarks (crosswalk stripes, stop line, curbs, poles) and split moving vs stationary sub-ranges explicitly. "
                "Separate the ego dashcam car (bottom hood margin) from ALL third-party vehicles; check brake/high-mount lights, recoil, or side-by-side post-meeting stops >=1s. "
                f"{contact_rule} "
                "If a question presupposes the wrong colliding pair, explicitly correct the pair and seconds."
            )
        elif domain == "medical_endoscopy":
            zoom_note = (
                "Even in a tight crop, align blood boundaries to mucosal folds/defects—do NOT ascribe new bright-red flooding over previously clean mucosa to scope motion alone."
                if is_zoom else
                "When requesting `[needs_zoom: ...]`, include adjacent clean mucosal folds/defects as anatomical reference (avoid cropping solely the red puddle without margin contrast)."
            )
            core += (
                "\n[Medical Endoscopy Verification Card]: Endoscopic scopes constantly advance, tilt, and rotate inside a deformable lumen. "
                "(1) Separate **active bleeding** vs **static clot/stain** vs **defocused lens blur**: trace contour and area relative to the SAME anatomical mucosal fold/ulcer margin across consecutive sharp frames—if bright red fluid newly emerges over previously pale/clean mucosa, extends into a fresh glossy streak, or swells to flood the lumen over 0.25–1.5s, report exact `before -> onset -> flood` timestamps as **dynamic active bleeding** even when the scope moves slightly. Only call it a static stain when dark red contours stay fixed against the exact same mucosal landmarks across clear frames. Label featureless defocused red/glare/magenta washes as **unidentifiable**. "
                "(2) Separate **sheath/cap proximity** from actual **incision** (visible cutting tip/wire/injection + progressive tissue separation, groove, smoke, or fresh cautery whitening) and **hemostasis** (direct coagulation tip/clip/injection visibly reducing active flow). "
                f"{zoom_note}"
            )
        elif domain == "sports":
            core += "\n[Sports Readout Card]: Read visible scoreboard numbers, game clocks, banners, and jersey colors/numbers with exact timestamps."
        return core

    reverse_clause_zh = (
        "【倒放因果溯因模式（`eyes.describe@reverse`）】：下列图像按**时间倒序**排列（左上角带 `[REV 1/N]` 为最晚时刻 → `[REV N/N]` 为最早时刻）。"
        "请从结果状态 `[REV 1/N]` 逆向回溯，准确定位目标从哪里出现、何时介入或脱离接触，**最终按正向时间顺序（t=XX.XXs）客观陈述起止经过**。"
        if is_reverse else ""
    )
    sheet_clause_zh = (
        "每张图是 4 帧按时间顺序拼接的 2×2 接触表（左上→右上→左下→右下），每格左上角均烧录视频绝对时间 t=XX.Xs。"
        "本接触表仅用于宏观定位并作为**全时段状态切换定位器**：① 对画面状态未变/前置条件未触发的静止或常规时段，合并为简短一行概括；"
        "② 对**每一个**出现与问题相关的前置状态切换、目标进出或关键变化的时段（哪怕只在 1–2 个格子里出现！），"
        "必须逐条显式列出精确起止格时间 `[首次出现 t=..s – 最后可见 t=..s]`、具体变化与大致画面方位，便于主代理直接跳去这些窄窗口做 `dense_frames` 或 `zoom` 精看；"
        "切勿仅凭缩略图下精细计数或最终定性结论。"
        if is_sheet else ""
    )
    zoom_clause_zh = (
        "当前已是局部原生像素放大画面，请直接给出清晰可见的细节结论，仅在遮挡/反光/模糊完全看不清时写“看不清”。"
        if is_zoom else
        "若广角画面中与问题相关的关键细节（如远景车门缝/人物进出方向、远端信号灯倒计时、手部接触/持物、微小异常点或接缝）因像素太小或遮挡难以确认，"
        "严禁猜测，必须明确标注`【建议局部zoom：大致方位如右上/中右】`。"
    )
    core_zh = (
        f"这是一组 `{evidence.tool}` 取证帧（{span}，共 {len(evidence.frames_b64)} 张图"
        + (f" / {len(evidence.timestamps)} 个时间点" if is_sheet else "")
        + "），每帧左上角已标注视频绝对秒数（如 t=12.4s），引用时必须沿用这些秒数，不要从 0 重新编号。"
        + reverse_clause_zh
        + sheet_clause_zh
        + "请简明、结构化地按时间段作答（合并连续相同状态，严禁逐帧刷屏，控制总字数 ≤800 字；不要强行讨论画面中不存在的无关元素）："
        "① 简要确认视角（固定/移动）及可见叠加时钟（HH:MM:SS），仅在确实出现时钟回跳、切镜或分屏回放时明示边界；"
        "② 紧扣用户问题，对照画面固定参照物，分段客观描述可见主体、位置、数量、运动/静止状态转换与精确秒数；"
        f"③ {zoom_clause_zh}"
        "看不清写“看不清”，只描述区域内可见内容，禁止推断区域外。"
    )
    if domain == "traffic_collision":
        zh_contact_rule = (
            "【局部放大接触 seam 核验准则】：当前已是放大裁切画面，勿再推诿“需再放大”。请重点核对两点："
            "（a）**同深度地面接触校验**：对比双方最近轮胎/接地底部在路面上的垂直位置（y 高度），确认处于同一地面深度而非远近景透视错觉；"
            "（b）**间隙收敛与抵死锁停**：行车记录仪压缩画面中的低速剐蹭/角碰极少出现碎片飞溅或严重变形，绝不能因“无碎片/无明显凹陷”就否认碰撞；"
            "只要放大接缝处清楚拍到“原有路面间隙归零、保险杠/翼子板/前轮在同一地面深度紧贴相抵（无可见路面缝隙）+ 交汇瞬间突发急停或焊死停驻在路口/斑马线中（非红灯正常排队）”，"
            "**必须直接判定为「确认发生物理接触／交通事故」**，写明接触部位、具体秒数与撞前各车来向/压线或斜穿轨迹；仅在路面空隙持续可见或错车未停时判「无接触」，仅在反光/遮挡/模糊完全遮蔽交界区时才写「无法确认」。"
            if is_zoom else
            "**广角防漏判**：在未做局部放大与间隙测量前，若两辆第三方车辆在斑马线或路口处突然紧贴并排停驻（尤其前车斜占斑马线、旁车车头抵近其侧面），**绝不能仅凭广角小图就断定“无碰撞/只是并排停车”**，必须明确标注为**「疑似接触并撞后驻停，需对该时段及两车交界区放大+测量复核」**；"
        )
        core_zh += (
            "\n【道路交通事故专项核验卡】：核对车速（km/h）、路牌/车牌、四路分屏（左/后/右/前）与地面固定参照物（斑马线、停止线、护栏），"
            "明确拆分车辆移动时段与停驻时段；严格区分画面下缘**本车引擎盖**前方是否保有空隙未参撞，与左右/前方全部**第三方车辆**之间是否发生间隙归零、角度突变、刹车灯突发亮起或交汇后在斑马线/路口并排紧贴停驻 ≥1s。"
            f"{zh_contact_rule}"
            "若提问假设的双方与实际不符，必须直接否定错误假设并指明真实碰撞双方、部位、来向与秒数。"
        )
    elif domain == "medical_endoscopy":
        zh_endo_zoom = (
            "即使当前是局部放大，也请紧扣黏膜皱襞/溃疡边缘判断边界扩展，切勿因内镜伴随轻微晃动就把“原本苍白干净的黏膜突现鲜红积血铺开”轻率归因于镜头移动。"
            if is_zoom else
            "如建议`【建议局部zoom：...】`，方框必须保留周围清洁黏膜皱襞/缺损缘作解剖参照（切忌只框纯红血池中心导致丧失对比边界）。"
        )
        core_zh += (
            "\n【消化内镜手术专项核验卡】：内镜镜身在腔道内会持续进退与偏转，禁止套用刚体固定相机逻辑。"
            "（1）严格区分**活动性出血**、**静止陈旧血迹**与**失焦糊屏**：对照同一解剖标志（黏膜皱襞、溃疡凹陷缘、白色烧灼点）追踪前后连续清晰帧——"
            "若 `0.25–1.5s` 内出现**原本干净/苍白黏膜被新生鲜亮红色液体覆盖、沿裂隙向下流淌成束、或积血迅速漫淹大半视野**，必须明确标出 `前态干净时刻 -> 起涌时刻 -> 漫淹高峰时刻` 并认定可见动态出血表现（不要因为镜头轻微推进就否认真实扩散）；"
            "仅当清晰帧中暗红血迹相对同一黏膜皱襞/缺损轮廓与面积全程固定时判为静止陈旧血迹/血痂；对完全失去黏膜纹理的高饱和红/紫失焦反光或NBI切镜帧写“看不清”。"
            "（2）区分**套管/透明帽伴随贴近**与**真实黏膜切开**（需见刀头/电凝丝/注射针直接作用且产生裂口加深、分层挑起、烟雾或新发凝固白变）及**止血操作**（电凝接触出血点/止血夹/喷洒冲洗并见血流受控）。"
            f"{zh_endo_zoom}"
        )
    elif domain == "sports":
        core_zh += "\n【体育赛事专项核验卡】：如可见记分牌、比赛时钟、队名/横幅或球衣号码，请按绝对秒数准确读出变化。"
    return core_zh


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
