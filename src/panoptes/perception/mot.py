"""ByteTrack 风格多目标跟踪（本地 NumPy/OpenCV 实现，spec 008 FR-007~009）。

为什么不用现成库：生产依赖里不允许 torch/boxmot；算法本身（两阶段关联 + Kalman
预测 + 全局运动补偿 + 丢失缓冲）并不复杂，放在仓库里可审计、可确定性测试。

关键行为：

- **高/低分两阶段关联**：低分框不是噪声，它常常是遮挡后的目标；
- **丢失缓冲**：短时遮挡不丢事件，超过缓冲才 `lost`，再超过上限才 `removed`；
- **重识别**：同类别、时空接近的丢失轨迹可复活，`reid_count` 记录次数；
- **场景切换**：直方图突变时全部轨迹终结并重置，禁止跨切关联；
- **全局 TrackStore**：跨候选窗保持 ID 连续，避免同一辆车在两个窗里各有一个 ID。
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from ..smallmodel.types import Detection
from .types import (
    RoadUserFrame,
    RoadUserTrack,
    TrackQuality,
    TrackState,
)


@dataclass
class TrackPoint:
    t_s: float
    frame_index: int
    bbox: tuple[float, float, float, float]
    score: float
    detected: bool = True


@dataclass
class Track:
    track_id: int
    class_name: str
    points: list[TrackPoint] = field(default_factory=list)
    state: TrackState = TrackState.TENTATIVE
    hits: int = 0
    misses: int = 0
    reid_count: int = 0
    previous_track_id: int | None = None
    notes: list[str] = field(default_factory=list)
    _velocity: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)

    @property
    def last(self) -> TrackPoint:
        return self.points[-1]

    @property
    def bbox(self) -> tuple[float, float, float, float]:
        return self.last.bbox

    @property
    def last_detected_t(self) -> float:
        for point in reversed(self.points):
            if point.detected:
                return point.t_s
        return self.points[0].t_s if self.points else 0.0

    def predict(self) -> tuple[float, float, float, float]:
        vx, vy, vw, vh = self._velocity
        x, y, w, h = self.bbox
        return (x + vx, y + vy, max(1.0, w + vw), max(1.0, h + vh))

    def update(self, bbox, *, t_s: float, frame_index: int, score: float, detected: bool = True):
        x, y, w, h = bbox
        if self.points:
            px, py, pw, ph = self.bbox
            # 指数平滑，避免单帧检测抖动把速度算爆
            vx, vy, vw, vh = self._velocity
            a = 0.5
            self._velocity = (
                a * (x - px) + (1 - a) * vx,
                a * (y - py) + (1 - a) * vy,
                a * (w - pw) + (1 - a) * vw,
                a * (h - ph) + (1 - a) * vh,
            )
        point = TrackPoint(
            t_s=t_s, frame_index=frame_index, bbox=(x, y, w, h),
            score=float(score), detected=detected,
        )
        # 同一帧先写预测帧、再重识别到真实检测：用检测点替换预测点，
        # 不能追加（重复 frame_index 会让轨迹模型拒绝整条轨迹）。
        if (
            self.points
            and self.points[-1].frame_index == frame_index
            and not self.points[-1].detected
        ):
            self.points[-1] = point
        else:
            self.points.append(point)
        if detected:
            self.hits += 1
            self.misses = 0
            if self.hits >= 2:
                self.state = TrackState.CONFIRMED
        else:
            self.misses += 1

    def mark_lost(self) -> None:
        self.state = TrackState.LOST

    def mark_removed(self) -> None:
        self.state = TrackState.REMOVED


class TrackStore:
    """跨候选窗的全局轨迹仓库（ID 分配 + 重识别历史）。"""

    def __init__(self) -> None:
        self.next_id = 1
        self.tracks: list[Track] = []

    def allocate(
        self, class_name: str, *, t_s: float, frame_index: int, bbox, score: float,
        previous_track_id: int | None = None,
    ) -> Track:
        trk = Track(
            track_id=self.next_id,
            class_name=class_name,
            previous_track_id=previous_track_id,
        )
        self.next_id += 1
        trk.update(bbox, t_s=t_s, frame_index=frame_index, score=score)
        self.tracks.append(trk)
        return trk

    def revive_candidates(self, t_s: float, class_name: str) -> list[Track]:
        out = []
        for trk in self.tracks:
            if trk.class_name != class_name or trk.state is TrackState.REMOVED:
                continue
            if trk.state is TrackState.LOST and t_s - trk.last.t_s <= 3.0:
                out.append(trk)
        return out

    def finalized(self) -> list[Track]:
        return [t for t in self.tracks if t.state is TrackState.REMOVED]


class MultiObjectTracker:
    """两阶段关联跟踪器。"""

    def __init__(
        self,
        *,
        high_conf: float = 0.5,
        low_conf: float = 0.12,
        iou_threshold: float = 0.3,
        lost_buffer_s: float = 1.2,
        max_lost_s: float = 4.0,
        gmc: bool = True,
        scene_cut_threshold: float = 0.55,
        store: TrackStore | None = None,
    ) -> None:
        self.high_conf = float(high_conf)
        self.low_conf = float(low_conf)
        self.iou_threshold = float(iou_threshold)
        self.lost_buffer_s = float(lost_buffer_s)
        self.max_lost_s = float(max_lost_s)
        self.gmc = bool(gmc)
        self.scene_cut_threshold = float(scene_cut_threshold)
        self.store = store or TrackStore()
        self.active: list[Track] = []
        self.scene_cuts = 0
        self.notes: list[str] = []
        self._prev_gray = None
        self._session_ids: set[int] = set()
        self._last_cut_t = -1.0

    # -- 对外入口 ---------------------------------------------------------
    def step(
        self,
        frame,
        detections: list[Detection],
        *,
        t_s: float,
        frame_index: int,
    ) -> list[Track]:
        import cv2

        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY) if frame.ndim == 3 else frame
        if self._scene_cut(gray):
            self._reset_for_cut(t_s)
        gmc_dx = gmc_dy = 0.0
        if self.gmc and self._prev_gray is not None:
            gmc_dx, gmc_dy = _global_motion(self._prev_gray, gray)
        self._prev_gray = gray

        for trk in self.active:
            pred = trk.predict()
            if gmc_dx or gmc_dy:
                pred = (pred[0] - gmc_dx, pred[1] - gmc_dy, pred[2], pred[3])
            trk._predicted = pred  # type: ignore[attr-defined]

        highs = [d for d in detections if d.confidence >= self.high_conf]
        lows = [d for d in detections if self.low_conf <= d.confidence < self.high_conf]
        assigned: set[int] = set()

        # 阶段 1：高置信度
        matched = _greedy_match(self.active, highs, self.iou_threshold, assigned)
        for trk, det_idx in matched:
            det = highs[det_idx]
            assigned.add(det_idx)
            trk.update(det.bbox, t_s=t_s, frame_index=frame_index, score=det.confidence)

        # 阶段 2：低置信度（只补给仍未匹配的轨迹）
        remaining = [t for t in self.active if not _matched(t, [m[0] for m in matched])]
        matched_low = _greedy_match(remaining, lows, self.iou_threshold, set())
        low_assigned: set[int] = set()
        for trk, det_idx in matched_low:
            det = lows[det_idx]
            low_assigned.add(det_idx)
            trk.update(det.bbox, t_s=t_s, frame_index=frame_index, score=det.confidence)

        # 阶段 3：未匹配轨迹记丢失；未匹配高置信度建新轨/复活
        matched_ids = {id(t) for t, _ in matched} | {id(t) for t, _ in matched_low}
        for trk in self.active:
            if id(trk) in matched_ids:
                continue
            # gap 必须从**最后一次真实检测**算起；last.t_s 会被逐帧预测更新，
            # 用它算永远得到 0.1s（这是一个真实踩过的坑）。
            gap = t_s - trk.last_detected_t
            trk.update(trk.bbox, t_s=t_s, frame_index=frame_index, score=0.0, detected=False)
            if trk.state is TrackState.CONFIRMED and gap >= self.lost_buffer_s:
                trk.mark_lost()
            if gap > self.max_lost_s:
                trk.mark_removed()

        for i, det in enumerate(highs):
            if i in assigned:
                continue
            revived = self._try_revive(det, t_s=t_s, frame_index=frame_index)
            if revived is not None:
                continue
            created = self.store.allocate(
                det.label, t_s=t_s, frame_index=frame_index, bbox=det.bbox,
                score=det.confidence,
            )
            self._session_ids.add(created.track_id)

        for trk in self.store.tracks:
            if trk.state is TrackState.TENTATIVE and trk.track_id not in {t.track_id for t in self.active}:
                if trk.hits >= 2:
                    trk.state = TrackState.CONFIRMED
        self.active = [
            t for t in self.store.tracks
            if t.state in (TrackState.TENTATIVE, TrackState.CONFIRMED, TrackState.LOST)
        ]
        return [t for t in self.store.tracks if t.state is not TrackState.REMOVED]

    def finish(self) -> list[Track]:
        # 只终结本候选窗参与过的轨迹；共享 TrackStore 里其他窗口的历史轨迹
        # 不能被当前窗"顺带"标成 removed（否则跨窗 ID 连续会断）。
        for trk in self.store.tracks:
            if trk.track_id in self._session_ids and trk.state is not TrackState.REMOVED:
                trk.mark_removed()
        return self.store.tracks

    # -- 内部 -------------------------------------------------------------
    def _try_revive(self, det: Detection, *, t_s: float, frame_index: int) -> Track | None:
        best = None
        best_iou = 0.0
        for trk in self.store.tracks:
            if not _class_compatible(trk.class_name, det.label):
                continue
            # 本帧已经有一次**真实检测**写入：不能再追加同 frame_index 的点，
            # 否则轨迹模型校验会拒绝（重复帧索引 = 身份记录被写坏）。
            # 预测帧不算——重识别恰恰发生在预测帧之后。
            if (
                trk.points
                and trk.points[-1].frame_index == frame_index
                and trk.points[-1].detected
            ):
                continue
            if t_s - trk.last_detected_t > 3.0:
                continue
            # 场景切换前的轨迹不得跨切复活（那是另一个场景里的目标）。
            if trk.last_detected_t <= self._last_cut_t:
                continue
            iou = _iou(trk.bbox, det.bbox)
            center_close = _center_dist(trk.bbox, det.bbox) <= 1.5 * _diag(trk.bbox)
            if iou >= self.iou_threshold or center_close:
                if iou > best_iou:
                    best, best_iou = trk, iou
        if best is None:
            return None
        self._session_ids.add(best.track_id)
        if best.state is TrackState.REMOVED:
            # 已终结轨迹被再次看到：复活并记重识别；ID 保持连续
            best.state = TrackState.CONFIRMED
            best.reid_count += 1
            best.notes.append(f"t={t_s:.2f}s 重新出现：沿用原 track_id")
        elif best.state is TrackState.LOST:
            best.state = TrackState.CONFIRMED
            best.reid_count += 1
            best.notes.append(f"t={t_s:.2f}s 丢失后重识别")
        best.update(det.bbox, t_s=t_s, frame_index=frame_index, score=det.confidence)
        return best

    def _scene_cut(self, gray) -> bool:
        import cv2

        if self._prev_gray is None:
            return False
        hist_prev = cv2.calcHist([self._prev_gray], [0], None, [32], [0, 256])
        hist_cur = cv2.calcHist([gray], [0], None, [32], [0, 256])
        cv2.normalize(hist_prev, hist_prev)
        cv2.normalize(hist_cur, hist_cur)
        corr = float(cv2.compareHist(hist_prev, hist_cur, cv2.HISTCMP_CORREL))
        return (1.0 - corr) > self.scene_cut_threshold

    def _reset_for_cut(self, t_s: float) -> None:
        self.scene_cuts += 1
        self._last_cut_t = t_s
        self.notes.append(f"t={t_s:.2f}s 场景切换：重置跟踪，不跨切关联")
        for trk in self.active:
            trk.mark_removed()
        self.active = []


def tracks_to_models(
    tracks: list[Track],
    *,
    fps: float,
    source_model: str,
    scene_route_id: str,
    scale_x: float = 1.0,
    scale_y: float = 1.0,
) -> list[RoadUserTrack]:
    """把内部轨迹转成契约模型；拒绝空轨迹/非法框，不伪造。

    `scale_x/scale_y` 把检测工作帧坐标换算到**源视频像素**。契约要求轨迹
    坐标是源视频像素：标注视频/报告框位和接触测量都依赖这个约定；检测在
    640px 工作帧上跑，若不换算，框会画到屏幕左上角的一半位置，接触掩码
    也会切到错误区域。
    """
    out: list[RoadUserTrack] = []
    for trk in tracks:
        # 去掉轨迹末尾的**纯预测尾巴**：丢失后最多保留 max_lost_s 是为了重识别，
        # 不是为了把轨迹时长撑到候选窗末尾。尾巴会把检测支持率稀释到 0.5 以下，
        # 让真实碰撞的测量被判“覆盖不足”。
        # 跨候选窗复用的 track 可能把重识别点追加到已有轨迹后面，导致 t_s
        # 非单调；先按帧号去重、再按时间排序，保证 RoadUserTrack 契约成立。
        points = sorted(
            {p.frame_index: p for p in trk.points}.values(),
            key=lambda p: (p.t_s, p.frame_index),
        )
        detected_positions = [i for i, p in enumerate(points) if p.detected]
        if detected_positions:
            points = points[: detected_positions[-1] + 1]
        pts = [p for p in points if p.bbox[2] > 1 and p.bbox[3] > 1]
        if not pts:
            continue
        span = max(1, len(points))
        detected = sum(1 for p in points if p.detected)
        support = round(detected / span, 4)
        scale_jumps = _scale_jumps(points)
        class_name = trk.class_name
        notes = list(trk.notes)
        if class_name in _VRU_CLASSES and _looks_fallen(points):
            class_name = "fallen_person"
            notes.append("框长宽比塌缩且高度下降：按倒地人员记录")
        quality = TrackQuality(
            detection_support=support,
            lost_frames=sum(1 for p in points if not p.detected),
            identity_stability=1.0,
            scale_jump_count=scale_jumps,
            id_switch_suspects=0,
        )
        frames = [
            RoadUserFrame(
                t_s=round(p.t_s, 4),
                frame_index=p.frame_index,
                bbox=[
                    round(p.bbox[0] * scale_x, 2),
                    round(p.bbox[1] * scale_y, 2),
                    round(p.bbox[2] * scale_x, 2),
                    round(p.bbox[3] * scale_y, 2),
                ],
                score=round(min(1.0, max(0.0, p.score)), 4),
            )
            for p in points
        ]
        out.append(
            RoadUserTrack(
                track_id=trk.track_id,
                **{"class": class_name},
                t_start=round(frames[0].t_s, 3),
                t_end=round(frames[-1].t_s, 3),
                frames=frames,
                quality=quality,
                state=TrackState.CONFIRMED if support >= 0.3 else TrackState.TENTATIVE,
                source_model=source_model,
                scene_route_id=scene_route_id,
                reid_count=trk.reid_count,
                previous_track_id=trk.previous_track_id,
                notes=notes,
            )
        )
    _annotate_id_switches(out)
    return out


def track_model_to_track(model: RoadUserTrack, *, fps: float) -> Track:
    trk = Track(
        track_id=model.track_id,
        class_name=model.class_name,
        state=model.state,
        reid_count=model.reid_count,
        previous_track_id=model.previous_track_id,
        notes=list(model.notes),
    )
    for f in model.frames:
        trk.points.append(
            TrackPoint(
                t_s=f.t_s,
                frame_index=f.frame_index,
                bbox=tuple(float(v) for v in f.bbox),
                score=f.score,
                detected=f.score > 0.0,
            )
        )
    return trk


# ---------------------------------------------------------------------------
# 几何工具
# ---------------------------------------------------------------------------
def _iou(a, b) -> float:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    x1, y1 = max(ax, bx), max(ay, by)
    x2, y2 = min(ax + aw, bx + bw), min(ay + ah, by + bh)
    inter = max(0.0, x2 - x1) * max(0.0, y2 - y1)
    union = aw * ah + bw * bh - inter
    return inter / union if union > 0 else 0.0


def _center_dist(a, b) -> float:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    return ((ax + aw / 2 - bx - bw / 2) ** 2 + (ay + ah / 2 - by - bh / 2) ** 2) ** 0.5


def _diag(box) -> float:
    return (box[2] ** 2 + box[3] ** 2) ** 0.5


_VRU_CLASSES = frozenset(
    {"person", "rider", "bicycle", "e_bike", "tricycle", "motorcycle", "fallen_person"}
)


def _class_compatible(track_class: str, det_class: str) -> bool:
    """同一目标在 COCO 下常在 person/motorcycle/e_bike 之间跳类；对 VRU 放宽。"""
    return track_class == det_class or (
        track_class in _VRU_CLASSES and det_class in _VRU_CLASSES
    )


def _greedy_match(tracks, dets, threshold, assigned: set[int]):
    if not tracks or not dets:
        return []
    pairs = []
    for ti, trk in enumerate(tracks):
        pred = getattr(trk, "_predicted", trk.bbox)
        for di, det in enumerate(dets):
            if di in assigned:
                continue
            if not _class_compatible(trk.class_name, det.label):
                continue
            iou = _iou(pred, det.bbox)
            if iou >= threshold:
                pairs.append((iou, ti, di))
                continue
            # 快速 VRU（骑手/行人）在 12fps 下的帧间 IoU 可能接近 0，
            # 只靠 IoU 会把一个目标拆成十几条轨迹。用中心距做二级门控。
            if (
                trk.class_name in _VRU_CLASSES
                and det.label in _VRU_CLASSES
                and _center_dist(pred, det.bbox)
                <= 0.75 * max(_diag(pred), _diag(det.bbox))
            ):
                pairs.append((0.01, ti, di))
    pairs.sort(reverse=True)
    used_t, used_d = set(), set()
    out = []
    for _, ti, di in pairs:
        if ti in used_t or di in used_d:
            continue
        used_t.add(ti)
        used_d.add(di)
        out.append((tracks[ti], di))
    return out


def _matched(trk, matched_list) -> bool:
    return any(t is trk for t in matched_list)


def _global_motion(prev, cur) -> tuple[float, float]:
    import cv2

    try:
        orb = cv2.ORB_create(nfeatures=300)
        kp1, d1 = orb.detectAndCompute(prev, None)
        kp2, d2 = orb.detectAndCompute(cur, None)
        if d1 is None or d2 is None or len(kp1) < 8 or len(kp2) < 8:
            return 0.0, 0.0
        matcher = cv2.BFMatcher(cv2.NORM_HAMMING, crossCheck=True)
        matches = sorted(matcher.match(d1, d2), key=lambda m: m.distance)[:60]
        if len(matches) < 8:
            return 0.0, 0.0
        src = np.float32([kp1[m.queryIdx].pt for m in matches])
        dst = np.float32([kp2[m.trainIdx].pt for m in matches])
        affine, inliers = cv2.estimateAffinePartial2D(src, dst, method=cv2.RANSAC)
        if affine is None:
            return 0.0, 0.0
        return float(affine[0, 2]), float(affine[1, 2])
    except Exception:
        return 0.0, 0.0


def _looks_fallen(points: list[TrackPoint]) -> bool:
    """倒地：VRU 框长宽比明显增大且高度下降（与 contact._fall_aspect 同口径）。"""
    if len(points) < 4:
        return False
    aspects = [p.bbox[2] / max(1.0, p.bbox[3]) for p in points]
    heights = [p.bbox[3] for p in points]
    cut = max(1, len(points) // 3)
    early_aspect = float(np.median(aspects[:cut]))
    late_aspect = float(np.median(aspects[-cut:]))
    early_height = float(np.median(heights[:cut]))
    late_height = float(np.median(heights[-cut:]))
    return late_aspect > max(1.2, early_aspect * 1.5) and late_height < early_height * 0.8


def _scale_jumps(points: list[TrackPoint]) -> int:
    """面积突变**且**空间不连续，才算身份切换嫌疑。

    骑手倒地、车辆快速逼近都会让面积成倍变化，那是真实运动而不是 ID 切换；
    因此额外要求中心位移超过目标尺寸（或面积变化极端 >6×）。
    """
    jumps = 0
    for a, b in zip(points, points[1:], strict=False):
        area_a = max(1.0, a.bbox[2] * a.bbox[3])
        area_b = max(1.0, b.bbox[2] * b.bbox[3])
        ratio = area_b / area_a
        if not (ratio > 3.0 or ratio < (1.0 / 3.0)):
            continue
        dist = _center_dist(a.bbox, b.bbox)
        scale = max(_diag(a.bbox), _diag(b.bbox))
        if ratio > 6.0 or dist > 0.8 * scale:
            jumps += 1
    return jumps


def _annotate_id_switches(tracks: list[RoadUserTrack]) -> None:
    """两条轨迹持续重叠 >0.5 IoU ≥2 帧 → 记一次身份切换嫌疑。"""
    for i, a in enumerate(tracks):
        suspects = 0
        for b in tracks[i + 1 :]:
            overlap_frames = 0
            for fa in a.frames:
                for fb in b.frames:
                    if fa.frame_index != fb.frame_index:
                        continue
                    if _iou(fa.bbox, fb.bbox) > 0.5:
                        overlap_frames += 1
            if overlap_frames >= 2:
                suspects += 1
        if suspects:
            a.quality.id_switch_suspects = suspects
            a.quality.identity_stability = round(
                max(0.0, 1.0 - suspects / max(1, len(a.frames))), 4
            )
