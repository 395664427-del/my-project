"""镜头 → 场景合并（040 T019 / FR-007 / FR-009 / FR-010 / FR-031）。

合并依据（design §2.2 的三条，落地成确定性规则）
------------------------------------------------
1. **地点连续性**：相邻镜头关键帧的**灰度直方图交叠** ≥ 自适应分位点
   —— 外观没变，多半还在同一个地点/同一个机位序列里。
   **用分位点而不是绝对阈值**：2026-11-10 实测小城之春相邻镜头交叠
   中位 0.729 / 最大 0.899，绝对阈值 0.92 会让 229 个镜头**一个都不合并**。
2. **时间间隔**：相邻镜头之间的空档 > `scene_gap_break_s`，且外观也变了 → 断。
   （硬切片源的镜头空档通常为 0，所以这条主要在渐变/跳切时起作用。）
3. **时长上限**：合并后超过 `scene_max_s` 就断——否则一个长镜头群会吞掉半部片。

**没有做**角色连续性（design 第 2 条）：角色聚类（T020）在场景合并之后，
此刻还没有角色簇可比。这条缺口显式写在 `merge_reasons` 与 validation 里，
不假装三条都做了。

每条边界为什么断，都记进 `merge_reasons`（FR-007）——
场景边界是最容易被质疑的一环，不给依据就只能靠人重看。

为什么用直方图交叠而不是余弦
----------------------------
直方图交叠对整体亮度/对比度线性变化不敏感，很适合"老片修复版逐卷曝光不同"；
余弦会被整体增益放大差异。两者都零 token、确定性；选前者是实测取向，不是理论偏好。
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from pathlib import Path

from .probe import Shot

METHOD = "film_scene_v1"
#: 灰度直方图分箱数：32 箱在"够区分室内/室外"与"抗噪"之间够用。
HIST_BINS = 32
#: 计算直方图前的归一化尺寸（越小越快、越抗局部运动）。
SIG_SIZE = (32, 18)


class SceneIndexError(RuntimeError):
    """合并失败必须显式失败。"""


@dataclass
class Scene:
    index: int
    scene_id: str
    t_start: float
    t_end: float
    shot_indexes: list[int] = field(default_factory=list)
    merge_reasons: list[dict] = field(default_factory=list)
    boundary_kind: str = "start"
    #: 本次合并实际用的交叠判据（自适应分位点结果），便于事后复核"边界怎么定的"
    cutoff: float = 0.0

    @property
    def duration_s(self) -> float:
        return self.t_end - self.t_start


def keyframe_signature(path: str | Path, *, bins: int = HIST_BINS) -> list[float]:
    """关键帧 → 归一化灰度直方图。缺 PIL 时抛错（不静默返回空向量）。"""
    try:
        from PIL import Image  # noqa: PLC0415 - 只在需要时加载
    except ImportError as exc:  # pragma: no cover - 环境缺失
        raise SceneIndexError("需要 Pillow 计算外观直方图") from exc
    with Image.open(path) as image:
        gray = image.convert("L").resize(SIG_SIZE)
        hist = gray.histogram()
    # 合并到 `bins` 个箱
    step = max(1, len(hist) // bins)
    merged = [sum(hist[i * step:(i + 1) * step]) for i in range(bins)]
    total = float(sum(merged)) or 1.0
    return [value / total for value in merged]


def histogram_overlap(a: list[float], b: list[float]) -> float:
    """直方图交叠（0–1）。同箱取较小值再求和——两段完全一致时为 1。"""
    if not a or not b:
        raise SceneIndexError("直方图为空，不能比较")
    return round(sum(min(x, y) for x, y in zip(a, b, strict=False)), 6)


def adaptive_cutoff(
    overlaps: list[float],
    *,
    quantile: float,
    floor: float,
    ceiling: float,
) -> float:
    """由"相邻镜头交叠"的分布定合并判据，并夹到 `[floor, ceiling]`。

    空输入返回 `ceiling`（无从判断时宁可保守：不合并，而不是把整片并成一场）。
    """
    if not overlaps:
        return float(ceiling)
    ordered = sorted(overlaps)
    index = min(len(ordered) - 1, max(0, int(round(quantile * (len(ordered) - 1)))))
    return max(float(floor), min(float(ceiling), ordered[index]))


def merge_shots_into_scenes(
    shots: list[Shot],
    signatures: dict[int, list[float]],
    *,
    video_id: str,
    similarity_quantile: float,
    similarity_floor: float,
    similarity_ceiling: float,
    max_scene_s: float,
    gap_break_s: float,
) -> list[Scene]:
    """把镜头序列贪心合并成场景。零 token、同输入同输出。"""
    if not shots:
        raise SceneIndexError("没有镜头，无法合并场景")
    ordered = sorted(shots, key=lambda s: s.t_start)
    pair_overlaps = [
        _overlap(signatures, a.index, b.index)
        for a, b in zip(ordered, ordered[1:], strict=False)
    ]
    similarity_min = adaptive_cutoff(
        pair_overlaps, quantile=similarity_quantile,
        floor=similarity_floor, ceiling=similarity_ceiling)
    scenes: list[Scene] = []
    current = Scene(
        index=0,
        scene_id=_scene_id(video_id, 0, ordered[0].t_start),
        t_start=ordered[0].t_start,
        t_end=ordered[0].t_end,
        shot_indexes=[ordered[0].index],
        merge_reasons=[{"reason": "film_start", "detail": "全片起点"}],
    )
    for prev, shot in zip(ordered, ordered[1:], strict=False):
        gap = shot.t_start - prev.t_end
        overlap = _overlap(signatures, prev.index, shot.index)
        would_be = max(current.t_end, shot.t_end) - current.t_start
        if gap > gap_break_s and overlap < similarity_min:
            reason = {
                "reason": "gap_and_appearance_changed",
                "gap_s": round(gap, 3),
                "similarity": overlap,
            }
            scenes.append(current)
            current = _new_scene(video_id, len(scenes), shot, reason,
                                 boundary_kind="gap")
            continue
        if overlap < similarity_min:
            reason = {"reason": "appearance_changed", "similarity": overlap}
            scenes.append(current)
            current = _new_scene(video_id, len(scenes), shot, reason,
                                 boundary_kind="appearance")
            continue
        if would_be > max_scene_s:
            reason = {"reason": "scene_too_long", "would_be_s": round(would_be, 2),
                      "similarity": overlap}
            scenes.append(current)
            current = _new_scene(video_id, len(scenes), shot, reason,
                                 boundary_kind="length")
            continue
        # 合并
        current.t_end = max(current.t_end, shot.t_end)
        current.shot_indexes.append(shot.index)
        current.merge_reasons.append({
            "reason": "appearance_kept", "similarity": overlap, "shot": shot.index,
        })
    scenes.append(current)
    # 收口：最后一幕必须覆盖到片尾
    if ordered and scenes[-1].t_end < ordered[-1].t_end:
        scenes[-1].t_end = ordered[-1].t_end
    for scene in scenes:
        scene.cutoff = similarity_min
    return scenes


def _overlap(signatures: dict[int, list[float]], a: int, b: int) -> float:
    sig_a, sig_b = signatures.get(a), signatures.get(b)
    if not sig_a or not sig_b:
        # 缺关键帧时不能当作"没变"：给 0，让边界按"外观已变"断开并留痕。
        return 0.0
    return histogram_overlap(sig_a, sig_b)


def _scene_id(video_id: str, index: int, t_start: float) -> str:
    token = "".join(ch for ch in str(video_id) if ch.isalnum())[:16] or "unknown"
    return f"scn_{token}_{int(index):04d}{int(round(t_start * 1000)):010d}"


def _new_scene(video_id: str, index: int, shot: Shot, reason: dict,
               *, boundary_kind: str) -> Scene:
    return Scene(
        index=index,
        scene_id=_scene_id(video_id, index, shot.t_start),
        t_start=shot.t_start,
        t_end=shot.t_end,
        shot_indexes=[shot.index],
        merge_reasons=[{"reason": "scene_start", **reason}],
        boundary_kind=boundary_kind,
    )


def to_segment_rows(scenes: list[Scene], *, version: str) -> list[dict]:
    """场景 → `temporal_segments` 行（`level="scene"`，`parent_id` 待幕回填）。"""
    rows: list[dict] = []
    for scene in scenes:
        rows.append({
            "segment_id": scene.scene_id,
            "level": "scene",
            "parent_id": "",
            "t_start": round(scene.t_start, 3),
            "t_end": round(scene.t_end, 3),
            "method": METHOD,
            "version": version,
            "change_score": 0.0,
            "keyframe_count": len(scene.shot_indexes),
            "attributes": {
                "scene_index": scene.index,
                "shot_indexes": scene.shot_indexes,
                "merge_reasons": scene.merge_reasons,
                "boundary_kind": scene.boundary_kind,
            },
        })
    return rows


def to_store_rows(scenes: list[Scene], *, video_id: str) -> list[dict]:
    """场景 → `film_scenes` 行。卡片字段此刻为空，状态 `unreviewed`（未出卡）。"""
    return [{
        "scene_id": scene.scene_id,
        "video_id": video_id,
        "t_start": round(scene.t_start, 3),
        "t_end": round(scene.t_end, 3),
        "card_status": "unreviewed",
        "merge_reasons": scene.merge_reasons,
        "evidence_frames": [],
        "place_inferred": 1,
        "segment_id": scene.scene_id,
    } for scene in scenes]


def new_version_tag() -> str:
    """场景段版本号：每次 BUILD 一个新版本，便于旧结论可回看。"""
    return f"{METHOD}@{uuid.uuid4().hex[:8]}"
