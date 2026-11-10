"""040 T030/T033：角色簇的合并（同片）与候选（跨片）——**只做候选，不做认定**。

红线（写在最前面，改代码前先读）
-------------------------------
- `naming_source` 只允许 `descriptive` / `inferred`；本模块**不产出任何人名**，
  不做演员比对，也不输出"这是同一个人"的结论。
- 同片内的 `merged=true` 也不是身份认定：它只表示"这两簇在**外观向量 + 描述**两个
  条件下都过了阈值"，且**被并方不删除**——两行都还在，任何下游都必须能看见原簇。
- 跨片**永远不合并** `character_id`：不同影片、不同曝光、不同修复，可比性更弱。
  跨片只写候选，并标 `cross_video=true`。

阈值从哪来
----------
`similarity_min` / `desc_compat_min` **必须由调用方显式传入**（真实调用方从
`scenario/packs/film_index.py` 的 `FILM` 读）。本模块不设默认值——宪法 VII 要求
领域阈值只属于场景包，写死一个"差不多的 0.86"是最容易混进来的一类越界。

`desc_compat` 复用 `characters.py` 的同一实现（颜色/服饰/体型/配饰加权一致性），
不另起一套口径。

为什么要有"没有区分力"守卫（2026-11-10 两次实测）
--------------------------------------------------
**第一次（16 维截断，已修）**：`centroid` 曾只存前 16 维，余弦全在 0.97+；
**第二次（全维 768 维，仍退化）**：修成全维后重跑，结果依旧集中在高分区——

| 对比 | 配对数 | 相似度中位 | ≥0.86 | 双条件都过 |
|---|---:|---:|---:|---:|
| 小城之春 8 簇片内 | 28 | **0.919** | 26 | 14 |
| 青春之歌 20 簇片内 | 190 | **0.897** | 128 | 70 |
| 跨片 8×20 | 160 | **0.887** | 118 | 70 |

阈值 0.86 仍落在中位数之下。原因不是维度，而是 **embeddinggemma-2 的图像塔把人物裁片
映射进一个很窄的锥**：同一片子里不同人的余弦也 0.89–0.98，跨片 0.887 中位。也就是说，
"外观相似度 ≥0.86"在这两部长片上**无法区分同一个人与不同人**。

因此本模块在真实数据上触发 `similarity_not_discriminative` 守卫：**拒绝产出合并与候选**，
只把诊断写进 skipped。这是有意为之——用一个明知没有区分力的分数去标 `merged=true`，
就是"看起来做了其实没做"。守卫可以用 `allow_degenerate=True` 显式绕过（仅供排查或未来
换用更强的外观编码器后复验）。**绕过时必须同时看 `similarity_basis` 与 `centroid_dim`。**
"""

from __future__ import annotations

import math
from itertools import combinations
from typing import Any, Iterable

from .characters import desc_compat

#: 相似度用的是哪个量。落库与展示都要带这个字段。
#: 2026-11-10 之前质心只存前 16 维（`centroid_prefix16_cosine`）；行为已改为全维
#: （768），此处随之改名。**读到旧索引里的 prefix16 条目要当历史数据**，不能与全维条目混算。
SIMILARITY_BASIS = "centroid_cosine"

#: `centroid` 落库只保留前 N 维（与 `characters.character_rows` 的 `[:16]` 对齐）。
#: 低于这个维度就视为"截断代理"，仅作相对排序参考，不能当身份级证据。
CENTROID_STORED_DIM = 16

#: 判定相似度"没有区分力"的判据：**阈值 ≤ 全体配对的中位数** 时，过半配对都能通过，
#: 它就不是过滤器。这条判据只看分布，不依赖某个魔数。
DISCRIMINATION_MEDIAN_RULE = "similarity_min <= median(all_pair_similarity)"


def _cosine(left: Iterable[float], right: Iterable[float]) -> float:
    a = [float(x) for x in (left or [])]
    b = [float(x) for x in (right or [])]
    if not a or not b or len(a) != len(b):
        return 0.0
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(x * x for x in b))
    if na <= 0 or nb <= 0:
        return 0.0
    return round(sum(x * y for x, y in zip(a, b, strict=True)) / (na * nb), 6)


def _pair_score(a: dict, b: dict) -> tuple[float, float]:
    similarity = _cosine(a.get("centroid") or [], b.get("centroid") or [])
    compatibility = desc_compat(a.get("appearance_desc") or {}, b.get("appearance_desc") or {})
    return similarity, float(compatibility)


def _evidence(char: dict, video_id: str) -> dict[str, Any]:
    """每条候选的可复核依据（两个簇各一份，字段够人工回看即可）。"""
    return {
        "video_id": str(video_id),
        "character_id": str(char.get("character_id") or ""),
        "label_zh": str(char.get("label_zh") or ""),
        "label_en": str(char.get("label_en") or ""),
        "naming_source": str(char.get("naming_source") or ""),
        "centroid": [float(x) for x in (char.get("centroid") or [])],
        "appearance_desc": dict(char.get("appearance_desc") or {}),
        "scene_count": int(char.get("scene_count") or 0),
        "first_seen_t": char.get("first_seen_t"),
        "centroid_dim": len(char.get("centroid") or []),
    }


def _median(values: list[float]) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[middle]
    return round((ordered[middle - 1] + ordered[middle]) / 2.0, 6)


def similarity_summary(
    chars_a: list[dict],
    chars_b: list[dict],
    *,
    similarity_min: float,
    desc_compat_min: float,
) -> dict[str, Any]:
    """同片 ×2 + 跨片的相似度分布诊断（供脚本打印与守卫判定使用）。"""
    same_a = [(a, b) for a, b in combinations(chars_a, 2)]
    same_b = [(a, b) for a, b in combinations(chars_b, 2)]
    cross = [(a, b) for a in chars_a for b in chars_b]

    def _stats(pairs: list[tuple[dict, dict]]) -> dict[str, Any]:
        scores = [_pair_score(a, b) for a, b in pairs]
        sims = [s for s, _ in scores]
        both = sum(1 for s, d in scores if s >= similarity_min and d >= desc_compat_min)
        sim_pass = sum(1 for s, _ in scores if s >= similarity_min)
        return {
            "pairs": len(pairs),
            "similarity_min_observed": round(min(sims), 6) if sims else 0.0,
            "similarity_median": _median(sims),
            "similarity_max_observed": round(max(sims), 6) if sims else 0.0,
            "pass_similarity": sim_pass,
            "pass_both": both,
            "median_rule_hit": bool(sims) and similarity_min <= _median(sims),
        }

    dims = sorted({len(c.get("centroid") or []) for c in [*chars_a, *chars_b]})
    summary = {
        "basis": SIMILARITY_BASIS,
        "centroid_stored_dim": _stored_dim(chars_a, chars_b),
        "centroid_dims": dims,
        # 维度不一致（例如旧 16 维行 + 新 768 维行）时，余弦对不齐维度会返回 0，
        # 这会让分布看起来"有区分力"——其实是算不了。直接判退化，不许产出。
        "mixed_dim": len(dims) > 1,
        "similarity_min": float(similarity_min),
        "desc_compat_min": float(desc_compat_min),
        "same_film_a": _stats(same_a),
        "same_film_b": _stats(same_b),
        "cross_video": _stats(cross),
    }
    summary["median_rule_hit"] = any(
        summary[key]["median_rule_hit"] for key in ("same_film_a", "same_film_b", "cross_video")
    )
    summary["degenerate"] = bool(summary["mixed_dim"] or summary["median_rule_hit"])
    summary["degenerate_rule"] = (
        "centroid_dim_mismatch" if summary["mixed_dim"] else DISCRIMINATION_MEDIAN_RULE)
    return summary


def _stored_dim(chars_a: list[dict], chars_b: list[dict]) -> int:
    dims = [len(c.get("centroid") or []) for c in [*chars_a, *chars_b]]
    return max(dims) if dims else 0


def _pair_entry(
    left: dict, left_video: str, right: dict, right_video: str, *,
    similarity: float, compatibility: float, merged: bool, cross_video: bool,
    canonical: bool | None,
) -> dict[str, Any]:
    """一条写入 `possible_same_person` 的记录（两簇各存一份、对称）。"""
    return {
        "candidate_id": str(right.get("character_id") or ""),
        "candidate_video_id": str(right_video),
        "similarity": float(similarity),
        "desc_compat": float(compatibility),
        "similarity_basis": SIMILARITY_BASIS,
        "merged": bool(merged),
        "cross_video": bool(cross_video),
        "canonical": canonical,
        "evidence": {
            "self": _evidence(left, left_video),
            "candidate": _evidence(right, right_video),
        },
    }


def _ordered_pair(a: dict, b: dict) -> tuple[dict, dict]:
    """稳定方向：先按 first_seen_t（None 排最后），再按 id。"""
    key_a = (a.get("first_seen_t") is None, a.get("first_seen_t") or 0.0,
             str(a.get("character_id") or ""))
    key_b = (b.get("first_seen_t") is None, b.get("first_seen_t") or 0.0,
             str(b.get("character_id") or ""))
    return (a, b) if key_a <= key_b else (b, a)


def _same_film(
    chars: list[dict], video_id: str, *,
    similarity_min: float, desc_compat_min: float,
) -> tuple[list[dict], list[dict], list[dict]]:
    """同片：双条件 → 合并（贪心、不传递）；单条件 → 候选；其余 → skipped 计数。

    写入形状不在这里定：`merge_entries()` 是唯一出口，避免两处各拼一份 JSON。
    """
    merges: list[dict] = []
    candidates: list[dict] = []
    skipped: list[dict] = []

    scored: list[tuple[float, float, dict, dict]] = []
    below = 0
    for first, second in combinations(chars, 2):
        similarity, compatibility = _pair_score(first, second)
        left, right = _ordered_pair(first, second)
        both = similarity >= similarity_min and compatibility >= desc_compat_min
        single = (similarity >= similarity_min) != (compatibility >= desc_compat_min)
        if both:
            scored.append((similarity, compatibility, left, right))
        elif single:
            candidates.append({
                "left": left, "right": right, "left_video": video_id,
                "right_video": video_id, "similarity": similarity,
                "desc_compat": compatibility, "cross_video": False, "merged": False,
            })
        else:
            below += 1

    consumed: set[str] = set()
    already = 0
    for similarity, compatibility, left, right in sorted(
            scored, key=lambda row: (-row[0], -row[1], str(row[2].get("character_id")))):
        left_id = str(left.get("character_id") or "")
        right_id = str(right.get("character_id") or "")
        if left_id in consumed or right_id in consumed:
            already += 1
            continue
        consumed.add(left_id)
        consumed.add(right_id)
        merges.append({
            "keeper_id": left_id, "keeper_video": video_id,
            "merged_id": right_id, "merged_video": video_id,
            "similarity": similarity, "desc_compat": compatibility,
        })

    skipped.append({"reason": "below_threshold", "scope": f"same_film:{video_id}",
                    "count": below})
    if already:
        skipped.append({"reason": "already_merged", "scope": f"same_film:{video_id}",
                        "count": already})
    return merges, candidates, skipped


def _cross_film(
    chars_a: list[dict], video_a: str, chars_b: list[dict], video_b: str, *,
    similarity_min: float, desc_compat_min: float,
) -> tuple[list[dict], list[dict]]:
    """跨片：**只产候选**。入口比同片更严（双条件），出口永不写 merged。"""
    candidates: list[dict] = []
    skipped: list[dict] = []
    below = 0
    for left in chars_a:
        for right in chars_b:
            similarity, compatibility = _pair_score(left, right)
            if not (similarity >= similarity_min and compatibility >= desc_compat_min):
                below += 1
                continue
            candidates.append({
                "left": left, "right": right, "left_video": video_a,
                "right_video": video_b, "similarity": similarity,
                "desc_compat": compatibility, "cross_video": True, "merged": False,
            })
    skipped.append({"reason": "below_threshold", "scope": "cross_video", "count": below})
    skipped.append({"reason": "cross_video_never_merged", "scope": "cross_video",
                    "count": len(candidates)})
    return candidates, skipped


def merge_across_films(
    store_a,
    video_a: str,
    store_b,
    video_b: str,
    *,
    similarity_min: float,
    desc_compat_min: float,
    allow_degenerate: bool = False,
) -> tuple[list[dict], list[dict], list[dict]]:
    """同片合并 + 跨片候选，返回 `(merged_pairs, candidates, skipped)`。

    参数（**必须显式传**，本模块不设默认阈值）
    -----------------------------------------
    - `similarity_min`：外观余弦阈值（调用方从 `FILM.merge_similarity` 读）；
    - `desc_compat_min`：描述相容度阈值（`FILM.desc_compat_min`）；
    - `allow_degenerate`：默认 False。当相似度阈值落在分布中位数之下（没有区分力）时，
      拒绝对外产出合并与候选，只返回诊断；显式置 True 才放行（见模块 docstring 的
      实测数字与原因）。

    返回结构
    --------
    - `merged_pairs`: `{keeper_id, keeper_video, merged_id, merged_video, similarity, desc_compat}`，
      只在同片发生；`keeper` 取**较早**出现的簇，被并方**不删除**。
    - `candidates`: `{left, right, left_video, right_video, similarity, desc_compat,
      cross_video, merged}`；跨片条目一定 `cross_video=True` 且 `merged=False`。
    - `skipped`: 聚合计数与原因（`below_threshold` / `already_merged` /
      `similarity_not_discriminative` / `cross_video_never_merged`），**不静默丢弃**。

    本函数**不写库**：写入由调用方决定（脚本/API），便于 `--dry-run` 与测试。
    写入用的 `possible_same_person` 条目由 `merge_entries()` 生成。
    """
    chars_a = list(store_a.list_characters(video_a))
    chars_b = list(store_b.list_characters(video_b))
    summary = similarity_summary(chars_a, chars_b, similarity_min=similarity_min,
                                 desc_compat_min=desc_compat_min)
    skipped: list[dict] = []
    if summary["degenerate"] and not allow_degenerate:
        skipped.append({
            "reason": "similarity_not_discriminative",
            "scope": "all",
            "rule": summary["degenerate_rule"],
            "similarity_min": summary["similarity_min"],
            "centroid_dims": summary["centroid_dims"],
            "similarity_median": summary["cross_video"]["similarity_median"],
            "count": (summary["same_film_a"]["pass_both"]
                      + summary["same_film_b"]["pass_both"]
                      + summary["cross_video"]["pass_both"]),
            "pass_both_by_scope": {
                "same_film_a": summary["same_film_a"]["pass_both"],
                "same_film_b": summary["same_film_b"]["pass_both"],
                "cross_video": summary["cross_video"]["pass_both"],
            },
            "note_zh": ("外观余弦在全部配对上集中在阈值以上（或质心维度不一致），"
                        "阈值没有区分力；本批不产出合并与候选。"),
            "note_en": ("Stored centroids keep only the first 16 dims; cosine over all pairs "
                        "concentrates above 0.9, so the threshold does not discriminate. "
                        "No merges and no candidates are produced in this run."),
        })
        return [], [], skipped

    merged_a, cand_a, skip_a = _same_film(
        chars_a, video_a, similarity_min=similarity_min,
        desc_compat_min=desc_compat_min)
    merged_b, cand_b, skip_b = _same_film(
        chars_b, video_b, similarity_min=similarity_min,
        desc_compat_min=desc_compat_min)
    cross, skip_cross = _cross_film(
        chars_a, video_a, chars_b, video_b, similarity_min=similarity_min,
        desc_compat_min=desc_compat_min)

    candidates = cand_a + cand_b + cross
    skipped = skip_a + skip_b + skip_cross
    candidates.sort(key=lambda item: (
        bool(item.get("cross_video")), str(item["left"].get("character_id")),
        str(item["right"].get("character_id")),
    ))
    return merged_a + merged_b, candidates, skipped


def merge_entries(
    *,
    merged_pairs: list[dict],
    candidates: list[dict],
    chars_a: list[dict],
    video_a: str,
    chars_b: list[dict],
    video_b: str,
) -> tuple[dict[str, list[dict]], dict[str, list[dict]]]:
    """把结果整理成"每个角色该写哪些 `possible_same_person` 条目"（对称写入）。

    单独一个函数，是为了让脚本与测试都用同一份整理逻辑——写库前的形状只在这里定义。
    """
    by_a: dict[str, list[dict]] = {str(c.get("character_id") or ""): [] for c in chars_a}
    by_b: dict[str, list[dict]] = {str(c.get("character_id") or ""): [] for c in chars_b}
    lookup_a = {str(c.get("character_id") or ""): c for c in chars_a}
    lookup_b = {str(c.get("character_id") or ""): c for c in chars_b}

    for pair in merged_pairs:
        keeper_video = str(pair["keeper_video"])
        keeper_id = str(pair["keeper_id"])
        merged_video = str(pair["merged_video"])
        merged_id = str(pair["merged_id"])
        left = lookup_a.get(keeper_id) if keeper_video == video_a else lookup_b.get(keeper_id)
        right = lookup_a.get(merged_id) if merged_video == video_a else lookup_b.get(merged_id)
        if left is None or right is None:
            continue
        left_bucket = by_a if keeper_video == video_a else by_b
        right_bucket = by_a if merged_video == video_a else by_b
        left_bucket[keeper_id].append(_pair_entry(
            left, keeper_video, right, merged_video, similarity=pair["similarity"],
            compatibility=pair["desc_compat"], merged=True, cross_video=False,
            canonical=True))
        right_bucket[merged_id].append(_pair_entry(
            right, merged_video, left, keeper_video, similarity=pair["similarity"],
            compatibility=pair["desc_compat"], merged=True, cross_video=False,
            canonical=False))

    for item in candidates:
        left = item["left"]
        right = item["right"]
        left_video = str(item["left_video"])
        right_video = str(item["right_video"])
        left_bucket = by_a if left_video == video_a else by_b
        right_bucket = by_a if right_video == video_a else by_b
        left_id = str(left.get("character_id") or "")
        right_id = str(right.get("character_id") or "")
        left_bucket.setdefault(left_id, []).append(_pair_entry(
            left, left_video, right, right_video, similarity=item["similarity"],
            compatibility=item["desc_compat"], merged=False,
            cross_video=bool(item.get("cross_video")), canonical=None))
        right_bucket.setdefault(right_id, []).append(_pair_entry(
            right, right_video, left, left_video, similarity=item["similarity"],
            compatibility=item["desc_compat"], merged=False,
            cross_video=bool(item.get("cross_video")), canonical=None))

    for bucket in (by_a, by_b):
        for items in bucket.values():
            items.sort(key=lambda entry: (
                bool(entry["cross_video"]), bool(entry["merged"]),
                str(entry["candidate_video_id"]), str(entry["candidate_id"])))
    return by_a, by_b
