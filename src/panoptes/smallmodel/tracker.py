"""轻量跟踪器：小模型候选需要"跨帧持续"这一证据，单帧框不足以定性。

不引入 Kalman/ReID：抛洒物与逆行的时间尺度是秒级，IOU + 质心距离足够；
复杂遮挡/换道造成的断轨会以"多个短轨迹"出现，由规则层按时间合并，
并在报告里如实标注"轨迹可能断裂"。
"""

from __future__ import annotations

from .types import Detection, Track, TrackPoint


def _iou(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> float:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    x1, y1 = max(ax, bx), max(ay, by)
    x2, y2 = min(ax + aw, bx + bw), min(ay + ah, by + bh)
    iw, ih = max(0.0, x2 - x1), max(0.0, y2 - y1)
    inter = iw * ih
    union = aw * ah + bw * bh - inter
    return inter / union if union > 0 else 0.0


class SimpleTracker:
    """按帧更新的贪心匹配跟踪器。"""

    def __init__(
        self,
        *,
        max_gap_s: float = 0.75,
        iou_threshold: float = 0.12,
        center_dist_ratio: float = 0.10,
        frame_width: int = 640,
    ) -> None:
        self.max_gap_s = float(max_gap_s)
        self.iou_threshold = float(iou_threshold)
        self.center_dist_ratio = float(center_dist_ratio)
        self.frame_width = max(1, int(frame_width))
        self._next_id = 1
        self.tracks: list[Track] = []

    def update(self, detections: list[Detection], *, t_s: float) -> list[Track]:
        # 只保留最近仍在活跃的轨迹；更早的保留在 self.tracks 里作为历史证据
        active = [t for t in self.tracks if t_s - t.last.t_s <= self.max_gap_s]
        used_tracks: set[int] = set()
        used_dets: set[int] = set()

        # 先按 IOU 匹，再按质心距离补；排序保证高分检测优先
        order = sorted(range(len(detections)), key=lambda i: -detections[i].confidence)
        for di in order:
            det = detections[di]
            dx, dy = det.bbox[0] + det.bbox[2] / 2, det.bbox[1] + det.bbox[3] / 2
            best_ti = -1
            best_key = (0.0, 0.0)
            for ti, track in enumerate(active):
                if ti in used_tracks:
                    continue
                last = track.last
                iou = _iou(det.bbox, last.bbox)
                lx, ly = last.center
                dist = ((dx - lx) ** 2 + (dy - ly) ** 2) ** 0.5
                # 目标越大允许位移越大（近处车辆一帧可移动几十像素）
                allowed = max(
                    24.0, self.frame_width * self.center_dist_ratio, last.bbox[3] * 0.6
                )
                key = (iou, 1.0 - min(1.0, dist / allowed))
                match = iou >= self.iou_threshold or dist <= allowed
                if match and key > best_key:
                    best_key, best_ti = key, ti
            if best_ti >= 0:
                track = active[best_ti]
                used_tracks.add(best_ti)
                used_dets.add(di)
                track.points.append(
                    TrackPoint(
                        t_s=t_s,
                        frame_index=det.frame_index,
                        bbox=det.bbox,
                        confidence=det.confidence,
                    )
                )
            else:
                used_dets.add(di)
                self.tracks.append(
                    Track(
                        track_id=self._next_id,
                        label=det.label,
                        source=det.source,
                        points=[
                            TrackPoint(
                                t_s=t_s,
                                frame_index=det.frame_index,
                                bbox=det.bbox,
                                confidence=det.confidence,
                            )
                        ],
                    )
                )
                self._next_id += 1

        return [t for t in self.tracks if t_s - t.last.t_s <= self.max_gap_s]
