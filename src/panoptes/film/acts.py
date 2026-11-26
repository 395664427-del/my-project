"""幕聚类（040 T023 / FR-008 / FR-010 / Constitution II）。

**零 token**：numpy 自实现确定性 k-means，不依赖 sklearn（缺它也不会换结果）。
每片只有一次模型调用——给每幕写一句话标题，且必须在卡片之后（T023 第二步）。

为什么自己写 k-means
--------------------
sklearn 是可选依赖（`retrieval/space.py` 缺则退化）。若幕边界随"装没装 sklearn"
变化，FR-004「同配置重跑一致」和 SC-009 直接失效。所以：固定种子 + 固定初始化的
Lloyd 迭代，且收敛判据是**分配不再变化**而不是"损失小于某值"。
"""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass

import numpy as np

METHOD = "film_acts_kmeans_v1"


def act_segment_id(video_id: str, act_index: int) -> str:
    """幕段全局主键（**唯一真值**）。

    格式：`act_<视频令牌>_<4 位序号>`，例如 `act_vqczg_0000`。
    `act_segment_rows`、`parent_map`、数据回填脚本、`FilmStore.set_scene_act_ids`
    全部调这一个函数；**不允许**再在别处手拼（曾经写过 `v_qczg_act01` 这种第二套，
    结果是 `film_scenes.act_id` 永远在 `temporal_segments` 里找不到）。
    """
    return f"act_{_token(video_id)}_{int(act_index):04d}"


def parse_act_index(segment_id: str) -> int | None:
    """从 `act_<token>_<NNNN>` 里取序号；不合法返回 None（用于校验，不做猜测）。"""
    text = str(segment_id or "")
    if not text.startswith("act_") or "_" not in text[4:]:
        return None
    tail = text.rsplit("_", 1)[-1]
    return int(tail) if len(tail) == 4 and tail.isdigit() else None


def is_act_segment_id(video_id: str, segment_id: str) -> bool:
    """该 id 是否等于本片规范生成的值（跨片/手拼的 id 都会被判 False）。"""
    index = parse_act_index(segment_id)
    return index is not None and act_segment_id(video_id, index) == str(segment_id)


def version_tag(acts: list["ActAssignment"], *, video_id: str = "") -> str:
    """幕段的版本号：由"幕 → 场景集合"决定，同输入同输出（可复现，FR-004）。"""
    raw = "|".join(
        f"{int(act.act_index)}:{','.join(str(s) for s in act.scene_ids)}" for act in acts)
    token = hashlib.sha1(raw.encode("utf-8")).hexdigest()[:8]
    video = "".join(ch for ch in str(video_id or "") if ch.isalnum())[:8]
    return f"{METHOD}@{video}{token}" if video else f"{METHOD}@{token}"


class ActsError(RuntimeError):
    """幕聚类失败必须显式失败。"""


@dataclass
class ActAssignment:
    act_index: int
    scene_ids: list[str]
    t_start: float
    t_end: float
    duration_s: float


def scene_features(scenes: list[dict], *, character_counts: dict[str, int] | None = None) -> np.ndarray:
    """场景向量 = [归一化时间位置, log 时长, 在场角色数, 镜头数]。

    只用**可复核的结构量**，不含任何模型输出——幕是结构聚类，不该被卡片文本左右
    （否则卡片换一个说法，幕边界就变，违反 FR-004）。
    """
    if not scenes:
        raise ActsError("没有场景，无法聚类")
    counts = character_counts or {}
    total = max(1.0, max(float(s["t_end"]) for s in scenes))
    rows = []
    for scene in scenes:
        duration = max(0.1, float(scene["t_end"]) - float(scene["t_start"]))
        shots = len(scene.get("merge_reasons") or [])
        rows.append([
            float(scene["t_start"]) / total,
            math.log1p(duration),
            float(counts.get(scene["scene_id"], 0)),
            float(shots),
        ])
    matrix = np.asarray(rows, dtype=np.float64)
    # 逐列标准化：否则"时间位置 0–1"会被"镜头数 1–20"压死
    std = matrix.std(axis=0)
    std[std == 0] = 1.0
    return (matrix - matrix.mean(axis=0)) / std


def _kmeanspp(x: np.ndarray, k: int, rng: np.random.Generator) -> np.ndarray:
    n = x.shape[0]
    centers = [x[int(rng.integers(0, n))]]
    for _ in range(1, k):
        distances = np.min(
            [np.sum((x - center) ** 2, axis=1) for center in centers], axis=0)
        total = float(distances.sum())
        if total <= 0:
            centers.append(x[int(rng.integers(0, n))])
            continue
        probs = distances / total
        centers.append(x[int(rng.choice(n, p=probs))])
    return np.asarray(centers)


def deterministic_kmeans(
    x: np.ndarray, k: int, *, seed: int = 20261110, max_iter: int = 60
) -> tuple[np.ndarray, np.ndarray]:
    """返回 (labels, centers)。同输入同输出：收敛判据是分配不再变化。"""
    if k < 1 or k > x.shape[0]:
        raise ActsError(f"k 非法：{k}（样本 {x.shape[0]}）")
    rng = np.random.default_rng(seed)
    centers = _kmeanspp(x, k, rng)
    labels = np.zeros(x.shape[0], dtype=int)
    for _ in range(max_iter):
        distances = np.linalg.norm(x[:, None, :] - centers[None, :, :], axis=2)
        new_labels = distances.argmin(axis=1)
        if np.array_equal(new_labels, labels):
            break
        labels = new_labels
        for index in range(k):
            members = x[labels == index]
            if len(members):
                centers[index] = members.mean(axis=0)
    return labels, centers


def _inertia(x: np.ndarray, labels: np.ndarray, k: int) -> float:
    total = 0.0
    for index in range(k):
        members = x[labels == index]
        if len(members):
            total += float(np.sum((members - members.mean(axis=0)) ** 2))
    return total


def choose_k(x: np.ndarray, *, low: int, high: int) -> int:
    """在 `[low, high]` 内按"肘部"（相邻 inertia 降幅最大处）选 k。

    **不宣称这是最优叙事结构**：它只是让 k 由数据范围决定，而不是写死一个数。
    """
    low = max(1, min(int(low), x.shape[0]))
    high = max(low, min(int(high), x.shape[0]))
    if low == high:
        return low
    scores = []
    for k in range(low, high + 1):
        labels, _ = deterministic_kmeans(x, k)
        scores.append((k, _inertia(x, labels, k)))
    best_k, best_gain = scores[0][0], -1.0
    for i in range(len(scores) - 1):
        gain = scores[i][1] - scores[i + 1][1]
        if gain > best_gain:
            best_gain, best_k = gain, scores[i + 1][0]
    return best_k


def segment_contiguous(
    x: np.ndarray, k: int, *, min_len: int = 1
) -> list[tuple[int, int]]:
    """把**按时间排好的**样本切成 k 个连续区间，最小化段内平方误差（DP）。

    为什么不用 k-means 定幕：2026-11-10 在小城之春上实测，直接对 4 维特征做
    k-means 得到 9 个**互相穿插**的簇（第 1 幕 0–2709s、第 2 幕 42–2605s、
    第 4 幕 848–2098s）。叙事幕必须是**连续时间段**，穿插的幕在结构上没有意义。
    因此幕用"连续性约束下的最优分段"，k-means 只在需要无约束聚类时使用。
    """
    n = x.shape[0]
    if k < 1 or k > n:
        raise ActsError(f"幕数非法：{k}（场景 {n}）")
    # 前缀和加速段内误差
    prefix = np.vstack([np.zeros((1, x.shape[1])), np.cumsum(x, axis=0)])
    prefix_sq = np.vstack([np.zeros((1, x.shape[1])), np.cumsum(x ** 2, axis=0)])

    def cost(i: int, j: int) -> float:  # [i, j)
        count = j - i
        if count <= 0:
            return 0.0
        total = prefix[j] - prefix[i]
        total_sq = prefix_sq[j] - prefix_sq[i]
        return float(total_sq.sum() - (total ** 2).sum() / count)

    inf = float("inf")
    best = [[inf] * (k + 1) for _ in range(n + 1)]
    cut = [[0] * (k + 1) for _ in range(n + 1)]
    best[0][0] = 0.0
    for j in range(1, n + 1):
        for parts in range(1, k + 1):
            for i in range(0, j):
                if best[i][parts - 1] == inf:
                    continue
                if j - i < max(1, int(min_len)):
                    continue
                value = best[i][parts - 1] + cost(i, j)
                if value < best[j][parts]:
                    best[j][parts] = value
                    cut[j][parts] = i
    if best[n][k] == inf:
        raise ActsError("无法完成分段")
    bounds = []
    end = n
    for parts in range(k, 0, -1):
        start = cut[end][parts]
        bounds.append((start, end))
        end = start
    bounds.reverse()
    return bounds


def assign_acts(
    scenes: list[dict],
    *,
    video_id: str,
    act_range: tuple[int, int] = (8, 12),
    character_counts: dict[str, int] | None = None,
    seed: int = 20261110,
) -> tuple[list[ActAssignment], np.ndarray]:
    """场景 → **连续**幕。返回 (按时间排序的幕, 场景特征矩阵)。"""
    if len(scenes) < 2:
        raise ActsError("场景太少（<2），无法分幕")
    ordered = sorted(scenes, key=lambda s: float(s["t_start"]))
    x = scene_features(ordered, character_counts=character_counts)
    low, high = int(act_range[0]), int(act_range[1])
    low = max(1, min(low, len(ordered)))
    high = max(low, min(high, len(ordered)))
    # 幕数：在区间内取"段内误差下降开始变缓"的 k（连续性约束下的肘部）。
    # `min_len` 防止把 1–2 个孤立场景切成"独立一幕"——实测无约束时 9 幕里
    # 有 4 幕只有 1–2 个场景，那不是叙事结构，是离群点。
    min_len = max(2, len(ordered) // 25)
    costs = []
    for k in range(low, high + 1):
        if k * min_len > len(ordered):
            continue
        try:
            bounds = segment_contiguous(x, k, min_len=min_len)
        except ActsError:
            continue
        costs.append((k, sum(_seg_cost(x, a, b) for a, b in bounds)))
    if not costs:
        raise ActsError(f"场景数 {len(ordered)} 不足以分 {low}–{high} 幕")
    k = costs[0][0]
    best_gain = -1.0
    for i in range(len(costs) - 1):
        gain = costs[i][1] - costs[i + 1][1]
        if gain > best_gain:
            best_gain, k = gain, costs[i + 1][0]
    bounds = segment_contiguous(x, k, min_len=min_len)
    acts: list[ActAssignment] = []
    for position, (start, end) in enumerate(bounds):
        members = ordered[start:end]
        acts.append(ActAssignment(
            act_index=position,
            scene_ids=[m["scene_id"] for m in members],
            t_start=float(members[0]["t_start"]),
            t_end=float(max(float(m["t_end"]) for m in members)),
            duration_s=round(float(sum(float(m["t_end"]) - float(m["t_start"])
                                     for m in members)), 2),
        ))
    _ = seed
    return acts, x


def _seg_cost(x: np.ndarray, i: int, j: int) -> float:
    members = x[i:j]
    if len(members) == 0:
        return 0.0
    return float(np.sum((members - members.mean(axis=0)) ** 2))


def act_segment_rows(acts: list[ActAssignment], *, video_id: str, version: str) -> list[dict]:
    """幕 → `temporal_segments(level="act")` 行。

    幕的区间是"所含场景的并集边界"，因此**与场景段有重叠**——
    所以写入时用独立 version，不参与场景那层的覆盖校验。
    """
    rows = []
    for act in acts:
        rows.append({
            # segment_id 是 temporal_segments 的全局主键，必须带视频令牌，
            # 否则同一库里第二部片的幕会撞键（与 free_segment_v1 同一个坑）。
            "segment_id": act_segment_id(video_id, act.act_index),
            "level": "act",
            "parent_id": "",
            "t_start": round(act.t_start, 3),
            "t_end": round(act.t_end, 3),
            "method": METHOD,
            "version": version,
            "change_score": 0.0,
            "keyframe_count": len(act.scene_ids),
            "attributes": {"act_index": act.act_index, "scene_ids": act.scene_ids,
                           "video_id": video_id},
        })
    return rows


def _token(video_id: str) -> str:
    token = "".join(ch for ch in str(video_id or "") if ch.isalnum())
    return token[:16] or "unknown"


def parent_map(acts: list[ActAssignment], *, video_id: str) -> dict[str, str]:
    """场景 segment_id → 所属幕 segment_id（FR-010：场景先入树、幕随后补父指针）。"""
    mapping: dict[str, str] = {}
    for act in acts:
        act_segment = act_segment_id(video_id, act.act_index)
        for scene_id in act.scene_ids:
            mapping[scene_id] = act_segment
    return mapping
