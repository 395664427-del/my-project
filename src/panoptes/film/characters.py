"""角色聚类与命名（040 T020 / T021 / FR-011–FR-017 / FR-040 / SC-006）。

零 token：YOLOX 出 person 框 → 裁片外扩 → 外观嵌入（`omni_v1`）→ 增量余弦聚类。
**不做身份认定**：产出的是"外观上像同一批帧"的簇，命名只能来自可复核的确定性统计，
且 `naming_source` 恒为 `descriptive`。

三个关键约束
------------
1. **合并是双条件**（design §2.4）：外观余弦 ≥ `merge_similarity` **且**
   描述相容度 ≥ `desc_compat_min`。单条件达标一律保留两簇，并记进
   `possible_same_person`（FR-014）——把两个角色合成一个比留着两个更像违规。
2. **命名不读依赖未生成产物**：标签只用裁片本身的统计（主色/明度/宽高比/
   上下身分割色差），不读场景卡（卡片在 T022 才产出）。
3. **不产 `男N/女N`**：本仓没有性别判别实现，按 FR-013 例外条款一律不写。

样本不足（簇内 < `min_cluster_size`）的簇不建角色，只算 `low_evidence`（FR-012）。
"""

from __future__ import annotations

import colorsys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

import numpy as np

#: 裁片外扩比例（把人框到"人+一点上下文"，避免裁掉肩/帽）。
CROP_EXPAND = 0.2
#: 单人裁片最短边：太小嵌入无意义（远场糊成一团）。
MIN_CROP_SIDE = 24
#: 每场景最多保留几个主要人物（框面积 Top-k）。
MAX_PERSONS_PER_SCENE = 3
#: 描述相容度的属性权重（和为 1）。
_DESC_WEIGHTS = {"hue": 0.4, "low": 0.35, "bright": 0.25}


class CharacterError(RuntimeError):
    """角色聚类失败必须显式失败。"""


@dataclass
class PersonCrop:
    scene_id: str
    shot_index: int
    t_s: float
    bbox: tuple[float, float, float, float]
    crop_path: Path
    confidence: float
    descriptor: dict = field(default_factory=dict)
    vector: list[float] = field(default_factory=list)
    cluster_id: str = ""
    #: 检测器给出的 person 框（**原图坐标**，未外扩）。`bbox` 是外扩后的裁片框，
    #: 两者必须分开存：前端要画人物框，不是画裁片框。
    det_bbox: tuple[float, float, float, float] | None = None
    #: 该裁片来自哪张关键帧（绝对路径），落库时转成相对 `var/` 的路径。
    frame_path: Path | None = None
    frame_w: int | None = None
    frame_h: int | None = None


@dataclass
class Cluster:
    cluster_id: str
    members: list[PersonCrop] = field(default_factory=list)
    centroid: list[float] = field(default_factory=list)
    _sum: np.ndarray | None = None

    def add(self, crop: PersonCrop) -> None:
        vector = np.asarray(crop.vector, dtype=np.float32)
        norm = float(np.linalg.norm(vector)) or 1.0
        vector = vector / norm
        if self._sum is None:
            self._sum = vector.copy()
        else:
            self._sum = self._sum + vector
        centroid = self._sum / (float(np.linalg.norm(self._sum)) or 1.0)
        self.centroid = centroid.tolist()
        self.members.append(crop)
        crop.cluster_id = self.cluster_id

    @property
    def size(self) -> int:
        return len(self.members)


# --------------------------------------------------------------------- 描述子

def _hue_bucket(rgb: tuple[float, float, float]) -> int:
    r, g, b = (max(0.0, min(1.0, value)) for value in rgb)
    h, _l, s = colorsys.rgb_to_hls(r, g, b)
    if s < 0.12:                     # 近灰/白/黑：不按色相分
        return 12
    return int(h * 12) % 12


def describe_crop(bgr: np.ndarray) -> dict:
    """裁片的确定性外观描述。只用像素统计，不含任何模型输出。

    取"上 40%"与"下 60%"两块分别统计，是因为人物最容易区分的信号是
    **上衣颜色 vs 下装颜色**；整体平均色会被背景吃掉。
    """
    if bgr is None or bgr.size == 0:
        raise CharacterError("空裁片不能描述")
    h, w = bgr.shape[:2]
    rgb = bgr[:, :, ::-1].astype(np.float32) / 255.0
    top = rgb[: max(1, int(h * 0.4))]
    bottom = rgb[max(1, int(h * 0.4)):]
    top_mean = tuple(float(v) for v in top.reshape(-1, 3).mean(axis=0))
    bottom_mean = tuple(float(v) for v in bottom.reshape(-1, 3).mean(axis=0))
    overall = rgb.reshape(-1, 3).mean(axis=0)
    brightness = float(float(overall[0]) * 0.299 + float(overall[1]) * 0.587
                       + float(overall[2]) * 0.114)
    return {
        "hue": _hue_bucket(top_mean),
        "low": _hue_bucket(bottom_mean),
        "bright": 0 if brightness < 0.30 else (2 if brightness > 0.62 else 1),
        "aspect": round(h / max(1, w), 2),
        "brightness": round(brightness, 3),
    }


def desc_compat(a: dict, b: dict) -> float:
    """两个描述子的相容度（0–1，按 `_DESC_WEIGHTS` 加权）。"""
    if not a or not b:
        return 0.0
    score = 0.0
    for key, weight in _DESC_WEIGHTS.items():
        score += weight * (1.0 if a.get(key) == b.get(key) else 0.0)
    return round(score, 4)


def _median_descriptor(members: Iterable[PersonCrop]) -> dict:
    """簇的代表描述子：逐属性取众数（离散属性用众数比均值可解释）。"""
    items = [m.descriptor for m in members if m.descriptor]
    if not items:
        return {}
    out: dict[str, Any] = {}
    for key in _DESC_WEIGHTS:
        values = [item.get(key) for item in items]
        out[key] = max(set(values), key=values.count)
    return out


# --------------------------------------------------------------------- 聚类

def cluster_crops(
    crops: list[PersonCrop],
    *,
    merge_similarity: float,
    desc_compat_min: float,
    min_cluster_size: int,
    id_prefix: str = "ch",
) -> tuple[list[Cluster], list[dict]]:
    """增量余弦聚类 + 双条件合并。返回 (合格簇, 低证据簇摘要)。"""
    if not crops:
        raise CharacterError("没有人物裁片，无法聚类")
    clusters: list[Cluster] = []
    for crop in crops:
        if not crop.vector:
            continue
        vector = np.asarray(crop.vector, dtype=np.float32)
        vector = vector / (float(np.linalg.norm(vector)) or 1.0)
        best: tuple[float, Cluster] | None = None
        for cluster in clusters:
            if not cluster.centroid:
                continue
            centroid = np.asarray(cluster.centroid, dtype=np.float32)
            similarity = float(np.dot(vector, centroid))
            if similarity < merge_similarity:
                continue
            compat = desc_compat(crop.descriptor, _median_descriptor(cluster.members))
            if compat < desc_compat_min:
                # 单条件达标：不合并，但记下来供人工复核（FR-014）
                crop.descriptor = {**crop.descriptor,
                                   "_rejected_similarity": round(similarity, 4),
                                   "_rejected_compat": compat}
                continue
            if best is None or similarity > best[0]:
                best = (similarity, cluster)
        if best is None:
            cluster = Cluster(cluster_id=f"{id_prefix}{len(clusters):03d}")
            cluster.add(crop)
            clusters.append(cluster)
        else:
            best[1].add(crop)

    accepted: list[Cluster] = []
    low_evidence: list[dict] = []
    for cluster in clusters:
        if cluster.size >= int(min_cluster_size):
            accepted.append(cluster)
        else:
            low_evidence.append({
                "cluster_id": cluster.cluster_id,
                "size": cluster.size,
                "reason": "low_evidence",
                "sample_times": [round(m.t_s, 2) for m in cluster.members[:5]],
            })
    return accepted, low_evidence


# --------------------------------------------------------------------- 命名

_HUE_ZH = ("红", "橙", "黄", "黄绿", "绿", "青绿", "青", "蓝", "蓝紫", "紫", "紫红", "红紫")
_HUE_EN = ("red", "orange", "yellow", "yellow-green", "green", "teal",
           "cyan", "blue", "blue-violet", "violet", "magenta", "red-violet")
_BRIGHT_ZH = ("偏暗", "中间调", "偏亮")
_BRIGHT_EN = ("dark", "mid-tone", "bright")


def describe_label(index: int, cluster: Cluster) -> tuple[str, str, str]:
    """生成 bilingual 标签 `角色NN · 深色/偏蓝上衣`。返回 (zh, en, appearance_json_str)。"""
    descriptor = _median_descriptor(cluster.members)
    hue = int(descriptor.get("hue", 12))
    bright = int(descriptor.get("bright", 1))
    if hue >= 12:
        color_zh, color_en = "中性色", "neutral"
    else:
        color_zh, color_en = _HUE_ZH[hue], _HUE_EN[hue]
    tone_zh = _BRIGHT_ZH[max(0, min(2, bright))]
    tone_en = _BRIGHT_EN[max(0, min(2, bright))]
    label_zh = f"角色{index:02d} · {tone_zh}{color_zh}上衣"
    label_en = f"Character {index:02d} · {tone_en} {color_en} top"
    return label_zh, label_en, ""


def _appearance_evidence(crop: PersonCrop, var_dir: Path | str | None) -> list[dict]:
    """一个 appearance 的标注框：**原图像素坐标** + 帧尺寸。

    为什么放 `evidence_frames`（V24 已有列）而不是新增迁移：
    这一列本来就是"这个出场对应哪张证据帧"，bbox 属于同一份证据；`candidate_ids`
    是给跨簇候选用的，语义不同。复用 `evidence_frames` 不改 schema，且旧数据
    （空数组）天然兼容。

    只存检测器给出的 `person` 框（`det_bbox`，未外扩）；没有帧/尺寸/框时存空数组，
    不写半成品坐标。
    """
    box = crop.det_bbox
    if box is None or not crop.frame_path or crop.frame_w is None or crop.frame_h is None:
        return []
    frame = str(crop.frame_path)
    if var_dir is not None:
        try:
            frame = Path(frame).resolve().relative_to(Path(var_dir).resolve()).as_posix()
        except ValueError:
            frame = str(crop.frame_path)  # 不在 var/ 下就如实存绝对路径
    x, y, width, height = (float(v) for v in box)
    if width <= 0 or height <= 0:
        return []
    return [{
        "frame": frame,
        "x": round(x, 2), "y": round(y, 2),
        "w": round(width, 2), "h": round(height, 2),
        "label": "person",
        "confidence": round(float(crop.confidence), 4),
        "frame_w": int(crop.frame_w), "frame_h": int(crop.frame_h),
    }]


def character_rows(
    clusters: list[Cluster],
    *,
    video_id: str,
    var_dir: Path | str | None = None,
) -> tuple[list[dict], list[dict]]:
    """簇 → (`film_characters` 行, `film_appearances` 行)。

    `var_dir`：传入时把 appearance 的证据帧路径转成**相对 `var/`**（换机可用）；
    不传则保留原路径。bbox 只在有 `det_bbox` 时落库（见 `_appearance_evidence`）。
    """
    characters: list[dict] = []
    appearances: list[dict] = []
    ordered = sorted(clusters, key=lambda c: min(m.t_s for m in c.members))
    for index, cluster in enumerate(ordered, start=1):
        label_zh, label_en, _ = describe_label(index, cluster)
        times = sorted(m.t_s for m in cluster.members)
        scene_ids = {m.scene_id for m in cluster.members if m.scene_id}
        descriptor = _median_descriptor(cluster.members)
        characters.append({
            "character_id": f"chr_{video_id}_{index:02d}",
            "label_zh": label_zh,
            "label_en": label_en,
            "ordinal_label": "",          # FR-013：不产 男N/女N
            "appearance_desc": descriptor,
            "first_seen_t": round(times[0], 3),
            # 每个 appearance 只是一个采样时刻，没有"持续时长"可言；
            # 这里如实留 None，而不是用采样数乘一个假的小数。
            "total_duration_s": None,
            "scene_count": len(scene_ids),
            "naming_source": "descriptive",
            # 存**全维**质心：2026-11-10 实测只存前 16 维会让余弦失去区分力
            # （片内中位 0.903–0.945、跨片中位 0.919，阈值 0.86 落在中位数之下），
            # 跨片合并因此无法判定。切片不是压缩，是把判据本身破坏了。
            "centroid": [round(float(v), 6) for v in cluster.centroid],
            "possible_same_person": [],
        })
        for i, crop in enumerate(cluster.members):
            appearances.append({
                "appearance_id": f"app_{video_id}_{index:02d}_{i:04d}",
                "scene_id": crop.scene_id,
                "character_id": f"chr_{video_id}_{index:02d}",
                "t_start": round(crop.t_s, 3),
                "t_end": round(crop.t_s + 0.1, 3),
                "visibility": "visible",
                "confidence": round(float(crop.confidence), 4),
                "candidate_ids": [],
                "evidence_frames": _appearance_evidence(crop, var_dir),
            })
    return characters, appearances


# ------------------------------------------------------- 从帧到裁片（模型侧）

def collect_crops(
    frames_by_shot: dict[int, Path],
    shot_scene: dict[int, str],
    *,
    shot_times: dict[int, float],
    detector: object,
    out_dir: Path | str,
    max_per_frame: int = MAX_PERSONS_PER_SCENE,
    expand: float = CROP_EXPAND,
    min_side: int = MIN_CROP_SIDE,
) -> list[PersonCrop]:
    """对给定关键帧跑 person 检测，裁片落盘。检测器不可用则返回空列表并由上层记账。"""
    import cv2  # noqa: PLC0415 - 只在真正检测时加载

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    crops: list[PersonCrop] = []
    for shot_index, frame_path in sorted(frames_by_shot.items()):
        image = cv2.imread(str(frame_path))
        if image is None:
            continue
        h, w = image.shape[:2]
        detections = [d for d in detector.detect(image, t_s=0.0, frame_index=shot_index)
                      if str(getattr(d, "label", "")) in ("person", "pedestrian")]
        # 主要人物筛选：框面积大 + 靠近画面中心（舞台中央更可能是主角）
        width, height = float(w), float(h)

        def _score(det: object, *, width: float = width, height: float = height) -> float:
            x, y, bw, bh = det.bbox
            area = float(bw) * float(bh) / max(1.0, width * height)
            cx = (float(x) + float(bw) / 2.0) / max(1.0, width)
            offset = abs(cx - 0.5) * 2.0
            return area * (1.0 - 0.3 * min(1.0, offset))

        picked = sorted(detections, key=_score, reverse=True)[:max_per_frame]
        for i, det in enumerate(picked):
            x, y, bw, bh = (float(v) for v in det.bbox)
            ex, ey = bw * expand, bh * expand
            x1 = max(0, int(x - ex))
            y1 = max(0, int(y - ey))
            x2 = min(w, int(x + bw + ex))
            y2 = min(h, int(y + bh + ey))
            if x2 - x1 < min_side or y2 - y1 < min_side:
                continue
            crop = image[y1:y2, x1:x2]
            path = out_dir / f"p_{shot_index:05d}_{i:02d}.jpg"
            if not cv2.imwrite(str(path), crop):
                continue
            crops.append(PersonCrop(
                scene_id=shot_scene.get(shot_index, ""),
                shot_index=shot_index,
                t_s=float(shot_times.get(shot_index, 0.0)),
                bbox=(x1, y1, float(x2 - x1), float(y2 - y1)),
                crop_path=path,
                confidence=float(det.confidence),
                descriptor=describe_crop(crop),
                det_bbox=(x, y, bw, bh),        # 原图坐标的人物框（未外扩）
                frame_path=frame_path,
                frame_w=w,
                frame_h=h,
            ))
    return crops


def embed_crops(crops: list[PersonCrop], *, embedder: object) -> None:
    """批量算外观向量（本地模型，零 token）。"""
    if not crops:
        return
    vectors = embedder.embed_images([crop.crop_path for crop in crops])
    if len(vectors) != len(crops):
        raise CharacterError(f"嵌入数量不匹配：{len(vectors)} vs {len(crops)}")
    for crop, vector in zip(crops, vectors, strict=False):
        crop.vector = list(vector)
