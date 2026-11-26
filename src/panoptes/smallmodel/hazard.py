"""小模型候选生成：抛洒物（静止前景）与逆行（方向/逼近异常）。

设计取舍（与报告口径直接相关）：

- **候选宁多勿漏**：小模型只负责把"值得让大模型看"的片段挑出来；它给出的
  confidence 不是事件结论，报告里必须把"小模型候选"和"大模型复核"分开写。
- **每条候选必须带证据帧**：没有截图的候选不进入报告正文；这也让大模型复核
  有真实像素可看，而不是只看一段文字摘要。
- **降级如实登记**：权重缺失、夜间车灯粘连、镜头切换都会写进 notes，并由
  报告"已知局限"章节原样展示。
"""

from __future__ import annotations

import math
import time
from pathlib import Path

import numpy as np

from ..media.frames import decode_frames
from ..models.profile import VideoProfile
from ..scenario.schema import ScenarioPack, SmallModelSpec
from .detector import (
    BrightBlobDetector,
    MotionBlobDetector,
    WhiteBlobDetector,
    YoloXDetector,
)
from .tracker import SimpleTracker
from .types import EvidenceFrame, SmallModelEvent, SmallModelResult, Track

# 小模型只输出这两类候选；具体事件名由场景包事件清单决定。
DEBRIS_EVENT = "debris_spill"
WRONG_WAY_EVENT = "wrong_way"


def _mean_brightness(frames: list[np.ndarray]) -> float:
    import cv2

    vals = []
    for f in frames[: min(12, len(frames))]:
        vals.append(float(cv2.cvtColor(f, cv2.COLOR_BGR2GRAY).mean()))
    return round(sum(vals) / len(vals), 1) if vals else 0.0


def _is_dashcam(frames: list[np.ndarray]) -> bool:
    """用稠密光流的中位幅值区分固定机位与车载。

    固定机位只有局部车辆在动，中位幅值接近 0；车载视角整幅画面都在动。
    """
    if len(frames) < 3:
        return False
    import cv2

    a = cv2.cvtColor(cv2.resize(frames[0], (320, 180)), cv2.COLOR_BGR2GRAY)
    b = cv2.cvtColor(cv2.resize(frames[min(6, len(frames) - 1)], (320, 180)), cv2.COLOR_BGR2GRAY)
    flow = cv2.calcOpticalFlowFarneback(a, b, None, 0.5, 3, 15, 3, 5, 1.2, 0)
    mag, _ = cv2.cartToPolar(flow[..., 0], flow[..., 1])
    return float(np.median(mag)) > 2.0


def _scene_cut(prev_small: np.ndarray | None, cur_small: np.ndarray) -> bool:
    if prev_small is None:
        return False
    import cv2

    h1 = cv2.calcHist([prev_small], [0], None, [32], [0, 256])
    h2 = cv2.calcHist([cur_small], [0], None, [32], [0, 256])
    cv2.normalize(h1, h1)
    cv2.normalize(h2, h2)
    return float(cv2.compareHist(h1, h2, cv2.HISTCMP_BHATTACHARYYA)) > 0.55


def _position_zh(x: float, y: float, w: int, h: int) -> tuple[str, str]:
    px, py = x / max(w, 1), y / max(h, 1)
    cx = "左" if px < 0.34 else ("右" if px > 0.66 else "中")
    cy = "上" if py < 0.34 else ("下" if py > 0.66 else "中")
    # 必须使用实体锚定词表里的词（方位 token），否则 Entity 校验会拒绝；
    # "画面中部"看似自然，但不含任何方位 token，会被判成裸指代。
    zh_map = {
        ("左", "上"): "画面左上", ("中", "上"): "画面中上", ("右", "上"): "画面右上",
        ("左", "中"): "画面左侧", ("中", "中"): "画面中央", ("右", "中"): "画面右侧",
        ("左", "下"): "画面左下", ("中", "下"): "画面中下", ("右", "下"): "画面右下",
    }
    en_map = {
        ("左", "上"): "top-left", ("中", "上"): "upper-middle", ("右", "上"): "top-right",
        ("左", "中"): "middle-left", ("中", "中"): "center", ("右", "中"): "middle-right",
        ("左", "下"): "bottom-left", ("中", "下"): "lower-middle", ("右", "下"): "bottom-right",
    }
    return zh_map[(cx, cy)], en_map[(cx, cy)]


def _dominant_color(frame: np.ndarray, bbox: tuple[float, float, float, float]) -> tuple[str, str]:
    import cv2

    h, w = frame.shape[:2]
    x, y, bw, bh = bbox
    x1 = max(0, min(w - 1, int(x)))
    y1 = max(0, min(h - 1, int(y)))
    x2 = max(x1 + 1, min(w, int(x + bw)))
    y2 = max(y1 + 1, min(h, int(y + bh)))
    crop = frame[y1:y2, x1:x2]
    if crop.size == 0:
        return "深色", "dark"
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    hh, ss, vv = (float(np.median(hsv[..., i])) for i in range(3))
    if vv < 55:
        return "黑色", "black"
    if ss < 35 and vv > 165:
        return "白色", "white"
    if ss < 55:
        return "灰色", "gray"
    if hh < 8 or hh >= 170:
        return "红色", "red"
    if hh < 24:
        return "橙色", "orange"
    if hh < 36:
        return "黄色", "yellow"
    if hh < 85:
        return "绿色", "green"
    if hh < 130:
        return "蓝色", "blue"
    return "深色", "dark"


def _label_name(label: str) -> tuple[str, str]:
    mapping = {
        "car": ("轿车", "sedan"),
        "truck": ("货车", "truck"),
        "bus": ("客车", "bus"),
        "motorcycle": ("摩托车", "motorcycle"),
        "bicycle": ("自行车", "bicycle"),
        "headlight": ("车辆", "vehicle"),
        "foreground": ("物体", "object"),
    }
    return mapping.get(label, ("物体", "object"))


def _overlaps_vehicle(
    track: Track, vehicle_boxes: list[tuple[float, float, float, float]]
) -> bool:
    if not vehicle_boxes:
        return False
    px, py = track.last.center
    for x, y, w, h in vehicle_boxes:
        if x <= px <= x + w and y <= py <= y + h:
            return True
    return False


def _merge_events(
    events: list[SmallModelEvent], *, gap_s: float = 1.2, same_metric: bool = False
) -> list[SmallModelEvent]:
    if not events:
        return []
    events = sorted(events, key=lambda e: e.t_start)
    merged: list[SmallModelEvent] = [events[0]]
    for ev in events[1:]:
        last = merged[-1]
        if (
            ev.t_start <= last.t_end + gap_s
            and ev.type_id == last.type_id
            and (not same_metric or ev.metric == last.metric)
        ):
            last.t_end = max(last.t_end, ev.t_end)
            last.t_start = min(last.t_start, ev.t_start)
            if ev.confidence > last.confidence:
                last.tracks = ev.tracks
                last.evidence = ev.evidence
                last.metric = ev.metric
                last.metrics = ev.metrics
                last.description_zh = ev.description_zh
                last.description_en = ev.description_en
            last.confidence = max(last.confidence, ev.confidence)
        else:
            merged.append(ev)
    return merged


def evidence_times(t_start: float, t_end: float) -> list[float]:
    """证据帧采样时刻；短事件取首/中/尾三点，长事件取窗口内四个点。"""
    duration = max(0.1, t_end - t_start)
    if duration <= 1.2:
        return [round(t_start, 2), round((t_start + t_end) / 2, 2), round(t_end, 2)]
    return [round(t_start + duration * r, 2) for r in (0.1, 0.4, 0.7, 0.95)]


def evidence_frame_name(type_id: str, index: int, t_s: float) -> str:
    """平台媒体面只认 `frames/<单段文件名>`，且文件名要带时刻供前端逐帧显示。

    形如 `debris_spill_00_f_0004_12s.jpg`，与碰撞链路的 `f_0004_12s.jpg`
    共用 `f_(\\d+)_(\\d+)s` 解析规则。
    """
    stamp = f"{t_s:07.2f}".replace(".", "_")
    return f"{type_id}_{index:02d}_f_{stamp}s.jpg"


class _EvidenceWriter:
    def __init__(self, out_dir: Path) -> None:
        import cv2

        self.cv2 = cv2
        self.out_dir = out_dir
        # 证据帧必须进 `frames/`：平台媒体路由、产物清单和证据包只收集这个目录。
        self.dir = out_dir / "frames"
        self.aux_dir = out_dir / "smallmodel"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.aux_dir.mkdir(parents=True, exist_ok=True)

    def write(
        self,
        event: SmallModelEvent,
        frames: list[np.ndarray],
        sample_fps: float,
        *,
        index: int,
        primary: Track | None,
    ) -> list[EvidenceFrame]:
        cv2 = self.cv2
        if not frames:
            return []
        times = evidence_times(event.t_start, event.t_end)
        out: list[EvidenceFrame] = []
        thumbs: list[np.ndarray] = []
        for k, t in enumerate(times):
            idx = max(0, min(len(frames) - 1, int(round(t * sample_fps))))
            frame = frames[idx].copy()
            boxes: list[list[float]] = []
            if primary is not None:
                point = primary.point_at(t)
                boxes.append([float(v) for v in point.bbox])
            h, w = frame.shape[:2]
            for x, y, bw, bh in boxes:
                cv2.rectangle(
                    frame, (int(x), int(y)), (int(x + bw), int(y + bh)), (0, 0, 255), 3
                )
                cv2.putText(
                    frame, "SMALL MODEL", (int(x), max(18, int(y) - 8)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 255), 2,
                )
            cv2.putText(
                frame, f"t={t:.1f}s", (12, 30),
                cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 255, 255), 2,
            )
            name = evidence_frame_name(event.type_id, index, t)
            path = self.dir / name
            cv2.imwrite(str(path), frame, [int(cv2.IMWRITE_JPEG_QUALITY), 90])
            crop_rel = ""
            if boxes:
                x, y, bw, bh = boxes[0]
                pad = 0.18
                x1 = max(0, int(x - bw * pad))
                y1 = max(0, int(y - bh * pad))
                x2 = min(w, int(x + bw * (1 + pad)))
                y2 = min(h, int(y + bh * (1 + pad)))
                crop = frames[idx][y1:y2, x1:x2]
                if crop.size:
                    crop_name = f"{event.type_id}_{index:02d}_{k}_crop.jpg"
                    cv2.imwrite(
                        str(self.aux_dir / crop_name), crop,
                        [int(cv2.IMWRITE_JPEG_QUALITY), 92],
                    )
                    crop_rel = f"smallmodel/{crop_name}"
            out.append(
                EvidenceFrame(
                    t_s=round(t, 2),
                    image=f"frames/{name}",
                    crop=crop_rel,
                    boxes=boxes,
                )
            )
            thumb = cv2.resize(frame, (360, int(360 * h / max(w, 1))))
            thumbs.append(thumb)
        if thumbs:
            while len(thumbs) % 2:
                thumbs.append(np.zeros_like(thumbs[0]))
            rows = [
                np.hstack(thumbs[i : i + 2]) for i in range(0, len(thumbs), 2)
            ]
            sheet = np.vstack(rows)
            cv2.imwrite(
                str(self.aux_dir / f"{event.type_id}_{index:02d}_sheet.jpg"), sheet,
                [int(cv2.IMWRITE_JPEG_QUALITY), 90],
            )
        return out


def analyze_hazards(
    video_path: str,
    profile: VideoProfile,
    pack: ScenarioPack,
    out_dir: Path,
    *,
    lang: str = "zh",
) -> SmallModelResult:
    spec: SmallModelSpec | None = pack.smallmodel
    if spec is None or not spec.enabled:
        return SmallModelResult(
            available=False, engine="none", elapsed_s=0.0, frames_analyzed=0,
            notes=["场景包未启用小模型；本次没有 L1 免费候选，报告不得声称已做小模型筛查"],
            notes_en=[
                "The scenario pack did not enable a small model; there is no L1 candidate "
                "and the report must not claim small-model screening."
            ],
        )

    t0 = time.time()
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    frames = decode_frames(
        video_path, 0.0, profile.duration_s, fps=spec.sample_fps, width=spec.width
    )
    if not frames:
        return SmallModelResult(
            available=False, engine="none", elapsed_s=round(time.time() - t0, 2),
            frames_analyzed=0, notes=["小模型抽帧为空，无法产生候选"],
            notes_en=["Small-model frame extraction returned no frames; no candidate can be produced."],
        )

    import cv2

    brightness = _mean_brightness(frames)
    camera_mode = spec.camera_mode
    if camera_mode == "auto":
        camera_mode = "dashcam" if _is_dashcam(frames) else "fixed"

    want_debris = any(
        e.id in ("debris_spill", "road_obstacle") or "debris" in e.id or "obstacle" in e.id
        for e in pack.event_types
    )
    want_wrong_way = any("wrong" in e.id or "逆" in e.name_zh for e in pack.event_types)

    yolo: YoloXDetector | None = None
    if spec.engine in ("auto", "yolox"):
        yolo = YoloXDetector(
            spec.model_path,
            conf_threshold=spec.conf_threshold,
            nms_threshold=spec.nms_threshold,
            input_size=spec.width,
            vehicles_only=True,
        )
    motion: MotionBlobDetector | None = None
    white: WhiteBlobDetector | None = None
    if want_debris and spec.engine in ("auto", "motion") and camera_mode != "dashcam":
        motion = MotionBlobDetector()
        white = WhiteBlobDetector()
    bright: BrightBlobDetector | None = None
    if want_wrong_way and spec.engine in ("auto", "bright") and (
        brightness < 95.0 or spec.engine == "bright"
    ):
        bright = BrightBlobDetector(spec.bright_threshold)

    notes: list[str] = [
        f"小模型采样 {spec.sample_fps:g}fps / {spec.width}px，分析 {len(frames)} 帧；"
        f"画面平均亮度 {brightness:.0f}，机位判定 {camera_mode}"
    ]
    notes_en: list[str] = [
        f"Small model sampled {spec.sample_fps:g}fps at {spec.width}px over "
        f"{len(frames)} frames; mean brightness {brightness:.0f}; camera mode {camera_mode}"
    ]
    if yolo is not None and not yolo.available:
        notes.append(f"YOLOX 不可用（{yolo.error}），已如实降级为 CV 规则")
        notes_en.append(f"YOLOX unavailable ({yolo.error}); degraded to CV rules.")
    if camera_mode == "dashcam" and want_debris:
        notes.append("车载视角下背景差分不可靠，抛洒物候选本次未启用（不冒充已筛查）")
        notes_en.append(
            "Background subtraction is unreliable in a dashcam view; debris candidates "
            "were not enabled (not claimed as screened)."
        )

    vehicle_tracker = SimpleTracker(max_gap_s=0.9, frame_width=spec.width)
    blob_tracker = SimpleTracker(max_gap_s=1.2, frame_width=spec.width)
    white_tracker = SimpleTracker(max_gap_s=0.9, frame_width=spec.width)
    bright_tracker = SimpleTracker(max_gap_s=0.7, frame_width=spec.width)
    vehicle_by_frame: dict[int, list[tuple[float, float, float, float]]] = {}
    scene_cuts = 0
    prev_small: np.ndarray | None = None

    for i, frame in enumerate(frames):
        t_s = i / spec.sample_fps
        small = cv2.resize(
            cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), (160, 90),
            interpolation=cv2.INTER_AREA,
        )
        if _scene_cut(prev_small, small):
            scene_cuts += 1
            if motion is not None:
                motion.reset()
        prev_small = small

        if yolo is not None and yolo.available:
            dets = yolo.detect(frame, t_s=t_s, frame_index=i)
            vehicle_tracker.update(dets, t_s=t_s)
            vehicle_by_frame[i] = [d.bbox for d in dets]
        if motion is not None:
            dets = motion.detect(
                frame, t_s=t_s, frame_index=i, roi=spec.roi,
                min_area_ratio=spec.min_area_ratio,
                max_area_ratio=min(spec.max_area_ratio, 0.02),
            )
            blob_tracker.update(dets, t_s=t_s)
        if white is not None:
            dets = white.detect(
                frame, t_s=t_s, frame_index=i, roi=spec.roi,
                min_area_ratio=0.00025, max_area_ratio=0.03,
            )
            white_tracker.update(dets, t_s=t_s)
        if bright is not None:
            dets = bright.detect(
                frame, t_s=t_s, frame_index=i, roi=spec.roi,
                min_area_ratio=min(spec.min_area_ratio, 0.00002),
                max_area_ratio=min(spec.max_area_ratio, 0.03),
            )
            bright_tracker.update(dets, t_s=t_s)

    events: list[SmallModelEvent] = []
    writer = _EvidenceWriter(out_dir)
    frame_h, frame_w = frames[0].shape[:2]

    # ---- 抛洒物：新出现、随后静止、最后不落在车辆框内 ----
    if want_debris and (motion is not None or white is not None):
        candidates = []
        type_id = next(
            (e.id for e in pack.event_types if "debris" in e.id),
            pack.event_types[0].id,
        )
        sources = []
        if motion is not None:
            sources.append((blob_tracker.tracks, "static_foreground", 1.0, 0.18, 0.82, 24.0, 0.02))
        if white is not None:
            sources.append((white_tracker.tracks, "white_static", 0.5, 0.08, 0.92, 40.0, 0.03))
        for tracks, metric, min_start, x_lo, x_hi, max_recent_move, max_area in sources:
            for track in tracks:
                if len(track.points) < max(3, int(spec.persist_s * spec.sample_fps * 0.7)):
                    continue
                min_persist = max(spec.persist_s, 1.0) if metric == "white_static" else spec.persist_s
                if track.duration_s < min_persist or track.first.t_s < min_start:
                    continue
                cx_norm = track.last.center[0] / max(frame_w, 1)
                cy_norm = track.last.center[1] / max(frame_h, 1)
                # 贴边的墙面/护栏反光与画面顶部灯光都不是路面抛洒物
                if not (x_lo <= cx_norm <= x_hi) or cy_norm < 0.42:
                    continue
                recent = [p for p in track.points if p.t_s >= track.last.t_s - 1.0]
                if len(recent) >= 2:
                    rx = recent[-1].center[0] - recent[0].center[0]
                    ry = recent[-1].center[1] - recent[0].center[1]
                    if (rx * rx + ry * ry) ** 0.5 > max(max_recent_move, frame_w * 0.04):
                        continue  # 仍在移动：更像车辆/行人，不是已落地的抛洒物
                if _overlaps_vehicle(track, vehicle_by_frame.get(track.last.frame_index, [])):
                    continue
                area_ratio = track.last.area / float(frame_w * frame_h)
                if area_ratio > max_area:
                    continue
                score = min(
                    0.92,
                    0.42
                    + 0.16 * min(1.0, track.duration_s / 2.0)
                    + 0.22 * min(1.0, area_ratio / 0.012)
                    + 0.12 * min(1.0, track.last.confidence)
                    + (0.04 if metric == "white_static" else 0.0),
                )
                color_zh, color_en = _dominant_color(
                    frames[track.last.frame_index], track.last.bbox
                )
                pos_zh, pos_en = _position_zh(
                    track.last.center[0], track.last.center[1], frame_w, frame_h
                )
                zh = (
                    f"{pos_zh}的路面上出现{color_zh}面状物，自 t={track.first.t_s:.1f}s 起"
                    f"持续约 {track.duration_s:.1f}s；小模型按静止前景标记为抛洒物候选，"
                    f"尚需大模型复核其类别与来源。"
                )
                en = (
                    f"A {color_en} object appeared on the roadway at {pos_en}, persisting "
                    f"for about {track.duration_s:.1f}s from t={track.first.t_s:.1f}s; the "
                    f"small model flagged it as a debris candidate and the large model "
                    f"must review its class and source."
                )
                candidates.append(
                    SmallModelEvent(
                        type_id=type_id,
                        t_start=round(track.first.t_s, 2),
                        t_end=round(min(profile.duration_s, track.last.t_s + 1.0), 2),
                        confidence=round(score, 3),
                        metric=metric,
                        tracks=[track],
                        metrics={
                            "persist_s": round(track.duration_s, 2),
                            "area_ratio": round(area_ratio, 5),
                            "frames": len(track.points),
                            "color_zh": color_zh,
                            "color_en": color_en,
                            "type_zh": "物体",
                            "type_en": "object",
                            "label": track.label,
                            "pos_zh": pos_zh,
                            "pos_en": pos_en,
                            "frame_w": frame_w,
                            "frame_h": frame_h,
                        },
                        description_zh=zh,
                        description_en=en,
                        source_engine=track.source,
                    )
                )
        # 白色面状物是比"任意前景"更强的抛洒物证据：有白块时不再让墙面/反光
        # 的 motion 候选把时间区间拉长（这会把"4.1s 出现"写成"1.4s 出现"）。
        white_candidates = [c for c in candidates if c.metric == "white_static"]
        chosen = white_candidates or candidates
        events.extend(
            _merge_events(chosen, gap_s=0.5, same_metric=True)[: spec.max_events]
        )

    # ---- 逆行：方向相反（固定机位）或快速逼近（车载/夜间车灯） ----
    if want_wrong_way:
        candidates = []
        for tracker_mode, tracks in (
            ("vehicle", vehicle_tracker.tracks),
            ("bright", bright_tracker.tracks),
        ):
            usable = [t for t in tracks if len(t.points) >= 3 and t.duration_s >= 0.45]
            if not usable:
                continue

            # 固定机位/方向规则：主车流方向由所有可用轨迹的加权圆均值估计
            if camera_mode == "fixed" and len(usable) >= 3:
                angles = []
                for tr in usable:
                    dx, dy = tr.displacement
                    if tr.speed_px_s >= spec.wrong_way_min_speed_px_s * 0.5:
                        angles.append((math.atan2(dy, dx), tr.speed_px_s))
                if angles:
                    sx = sum(math.sin(a) * s for a, s in angles)
                    cx = sum(math.cos(a) * s for a, s in angles)
                    dominant = math.atan2(sx, cx)
                    for tr in usable:
                        dx, dy = tr.displacement
                        if tr.speed_px_s < spec.wrong_way_min_speed_px_s:
                            continue
                        cx_norm = tr.last.center[0] / max(frame_w, 1)
                        # 画面边缘的车灯多是正常对向车流/路侧光源；逆行候选应在行车道内
                        if tracker_mode == "bright" and not (0.12 <= cx_norm <= 0.88):
                            continue
                        angle = math.atan2(dy, dx)
                        diff = abs(math.degrees(math.atan2(
                            math.sin(angle - dominant), math.cos(angle - dominant)
                        )))
                        if diff < spec.wrong_way_angle_deg:
                            continue
                        score = min(
                            0.93,
                            0.55 + 0.2 * min(1.0, tr.speed_px_s / 60.0)
                            + 0.18 * min(1.0, (diff - 90.0) / 70.0),
                        )
                        candidates.append(
                            _wrong_way_event(
                                tr, frames, frame_w, frame_h, profile, spec,
                                score=score, metric="direction_opposite",
                                extra={"angle_deg": round(diff, 1),
                                       "speed_px_s": round(tr.speed_px_s, 1),
                                       "dominant_angle_deg": round(math.degrees(dominant), 1),
                                       "tracker": tracker_mode},
                            )
                        )

            # 车载/逼近规则：面积在短窗内快速增大 + 质心向画面下方移动
            for tr in usable:
                window_start = max(tr.first.t_s, tr.last.t_s - spec.approach_window_s)
                early = tr.point_at(window_start)
                if early.t_s >= tr.last.t_s - 0.25:
                    continue
                growth = tr.last.area / max(early.area, 1e-6)
                dy = tr.last.center[1] - early.center[1]
                cx_norm = tr.last.center[0] / max(frame_w, 1)
                min_area = 1200.0 if tracker_mode == "bright" else 400.0
                if (
                    growth >= spec.approach_growth
                    and dy > 8.0
                    and 0.18 <= cx_norm <= 0.82
                    and tr.last.area >= min_area
                ):
                    centered = 1.0 - abs(cx_norm - 0.5) * 1.4
                    score = min(
                        0.93,
                        0.48
                        + 0.22 * min(1.0, (growth - 1.0) / 3.0)
                        + 0.15 * min(1.0, tr.duration_s / 2.0)
                        + 0.10 * max(0.0, centered),
                    )
                    candidates.append(
                        _wrong_way_event(
                            tr, frames, frame_w, frame_h, profile, spec,
                            score=score, metric="rapid_approach",
                            extra={"area_growth": round(growth, 2),
                                   "dy_px": round(dy, 1),
                                   "tracker": tracker_mode},
                        )
                    )

        events.extend(
            _merge_events(candidates, gap_s=0.8, same_metric=True)[: spec.max_events]
        )

    events = events[: spec.max_events]
    for idx, ev in enumerate(events):
        primary = ev.tracks[0] if ev.tracks else None
        ev.evidence = writer.write(
            ev, frames, spec.sample_fps, index=idx, primary=primary
        )

    engine_parts = []
    if yolo is not None and yolo.available:
        engine_parts.append("yolox_s")
    if motion is not None:
        engine_parts.append("mog2")
    if white is not None:
        engine_parts.append("white_blob")
    if bright is not None:
        engine_parts.append("bright_blob")
    engine = "+".join(engine_parts) or "none"
    if not engine_parts:
        notes.append("没有任何小模型可用：本次结果不含 L1 候选，不得描述为「小模型未发现异常」")
        notes_en.append(
            "No small model was available: this run has no L1 candidate and must not "
            "be described as 'the small model found nothing'."
        )
    notes.append(f"小模型产出 {len(events)} 个候选；场景切换 {scene_cuts} 次")
    notes_en.append(
        f"Small model produced {len(events)} candidate(s); {scene_cuts} scene cut(s) detected."
    )
    if scene_cuts:
        notes.append("检测到镜头切换：背景模型已重置，切换前后的轨迹不连续")
        notes_en.append(
            "Scene cuts detected: the background model was reset and tracks are "
            "discontinuous across cuts."
        )
    return SmallModelResult(
        available=bool(engine_parts),
        engine=engine,
        elapsed_s=round(time.time() - t0, 2),
        frames_analyzed=len(frames),
        events=events,
        notes=notes,
        notes_en=notes_en,
        scene_cuts=scene_cuts,
        mean_brightness=brightness,
        candidates_seen=len(events),
    )


def _wrong_way_event(
    track: Track,
    frames: list[np.ndarray],
    frame_w: int,
    frame_h: int,
    profile: VideoProfile,
    spec: SmallModelSpec,
    *,
    score: float,
    metric: str,
    extra: dict,
) -> SmallModelEvent:
    color_zh, color_en = _dominant_color(frames[track.last.frame_index], track.last.bbox)
    type_zh, type_en = _label_name(track.label)
    pos_zh, pos_en = _position_zh(
        track.last.center[0], track.last.center[1], frame_w, frame_h
    )
    detail_zh = (
        f"相对主车流反向（夹角 {extra['angle_deg']:.0f}°）"
        if metric == "direction_opposite"
        else f"在约 {spec.approach_window_s:g}s 内快速逼近（面积增长 {extra['area_growth']:.1f} 倍）"
    )
    detail_en = (
        f"opposing the dominant flow by {extra['angle_deg']:.0f}°"
        if metric == "direction_opposite"
        else f"looming rapidly ({extra['area_growth']:.1f}x area growth in "
             f"{spec.approach_window_s:g}s)"
    )
    zh = (
        f"{pos_zh}的{color_zh}{type_zh}在约 {track.duration_s:.1f}s 内{detail_zh}；"
        f"小模型标记为逆行候选，尚需大模型结合连续帧复核行驶方向与车道。"
    )
    en = (
        f"A {color_en} {type_en} at {pos_en} is {detail_en} over about "
        f"{track.duration_s:.1f}s; the small model flagged a wrong-way candidate and "
        f"the large model must review the heading and lane across consecutive frames."
    )
    return SmallModelEvent(
        type_id=WRONG_WAY_EVENT,
        t_start=round(track.first.t_s, 2),
        t_end=round(min(profile.duration_s, track.last.t_s + 0.8), 2),
        confidence=round(score, 3),
        metric=metric,
        tracks=[track],
        metrics={**extra, "duration_s": round(track.duration_s, 2),
                 "color_zh": color_zh, "color_en": color_en,
                 "type_zh": type_zh, "type_en": type_en,
                 "label": track.label, "pos_zh": pos_zh, "pos_en": pos_en,
                 "frame_w": frame_w, "frame_h": frame_h},
        description_zh=zh,
        description_en=en,
        source_engine=track.source,
    )
