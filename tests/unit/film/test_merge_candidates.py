"""040 T030 / T033：同片合并 + 跨片候选（**只做候选，不做认定**）。

用合成向量构造可判定的小样本（真实片会被 16 维截断代理的守卫拦下，见 `merge.py` docstring）：

- 同片：外观余弦 ≥ `similarity_min` **且** 描述相容 ≥ `desc_compat_min` → 合并（保留较早者 id）；
- 单条件达标 → 只进候选，**不合并**；
- 跨片：**永远不合并** `character_id`，只写候选并标 `cross_video`；
- 每条候选必须带两个分数 + 双方可复核依据（centroid / 描述 / 场景数 / 首次出现）；
- 阈值不设默认值（少传参数必须报错）；
- 相似度没有区分力（阈值 ≤ 全配对中位数）时，守卫拒绝对外产出。
"""

from __future__ import annotations

import json

import pytest

from panoptes.film.characters import desc_compat
from panoptes.film.merge import (
    SIMILARITY_BASIS,
    merge_across_films,
    merge_entries,
    similarity_summary,
)
from panoptes.film.store import FilmStore
from panoptes.platform.db import Database

SIM_MIN = 0.86
DESC_MIN = 0.6


def _vector(x: float, y: float = 0.0) -> list[float]:
    """16 维向量（与落库维度一致），前两维有效。"""
    out = [0.0] * 16
    out[0], out[1] = float(x), float(y)
    return out


def _character(cid: str, *, first_seen: float, vector: list[float],
               desc: dict | None = None, scene_count: int = 1) -> dict:
    return {
        "character_id": cid,
        "label_zh": f"角色 · {cid}",
        "label_en": f"Character · {cid}",
        "ordinal_label": "",
        "appearance_desc": desc or {"hue": 1, "low": 1, "bright": 1},
        "first_seen_t": first_seen,
        "total_duration_s": None,
        "scene_count": scene_count,
        "naming_source": "descriptive",
        "centroid": vector,
        "possible_same_person": [],
    }


def _store(tmp_path, name: str) -> FilmStore:
    return FilmStore(Database(tmp_path / f"{name}.db"), tenant_id="t1", user_id="u1")


def _seed_a(store: FilmStore) -> None:
    """a1 与 a2 双条件达标（应合并）；a3 只满足描述（只进候选）。"""
    store.replace_characters("va", [
        _character("a1", first_seen=1.0, vector=_vector(1.0, 0.0)),
        _character("a2", first_seen=5.0, vector=_vector(1.0, 0.2)),
        _character("a3", first_seen=9.0, vector=_vector(0.0, 1.0)),
    ])


def _seed_b(store: FilmStore) -> None:
    """b1 与 a1/a2 外观相同（跨片候选）；b2 描述不同。"""
    store.replace_characters("vb", [
        _character("b1", first_seen=2.0, vector=_vector(1.0, 0.0)),
        _character("b2", first_seen=7.0, vector=_vector(0.0, 0.0),
                   desc={"hue": 2, "low": 2, "bright": 2}),
    ])


@pytest.fixture()
def pair(tmp_path):
    store_a = _store(tmp_path, "a")
    store_b = _store(tmp_path, "b")
    _seed_a(store_a)
    _seed_b(store_b)
    return store_a, store_b


def _run(store_a, store_b, **kwargs):
    return merge_across_films(store_a, "va", store_b, "vb",
                              similarity_min=SIM_MIN, desc_compat_min=DESC_MIN, **kwargs)


# ---------------------------------------------------------------------------
# 同片：双条件才合并，单条件只进候选
# ---------------------------------------------------------------------------
def test_same_film_merges_only_when_both_conditions_hold(pair):
    store_a, store_b = pair
    merged, candidates, _skipped = _run(store_a, store_b)

    same_film_merges = [m for m in merged if m["keeper_video"] == "va"]
    assert len(same_film_merges) == 1
    merge = same_film_merges[0]
    assert merge["keeper_id"] == "a1", "保留较早出现者的 id"
    assert merge["merged_id"] == "a2"
    assert merge["similarity"] >= SIM_MIN and merge["desc_compat"] >= DESC_MIN

    # 被并方不删除：两行都还在
    ids = {c["character_id"] for c in store_a.list_characters("va")}
    assert {"a1", "a2"} <= ids


def test_single_condition_enters_candidates_not_merges(pair):
    store_a, _store_b = pair
    merged, candidates, _skipped = _run(store_a, _store_b)

    merged_ids = {m["merged_id"] for m in merged} | {m["keeper_id"] for m in merged}
    assert "a3" not in merged_ids, "只满足描述相容的簇不得被合并"

    same = [c for c in candidates if not c["cross_video"]]
    a3_pairs = [c for c in same
                if "a3" in {c["left"]["character_id"], c["right"]["character_id"]}]
    assert a3_pairs, "a3 与 a1/a2 只满足一个条件 → 必须进候选"
    for item in a3_pairs:
        assert item["merged"] is False
        assert item["desc_compat"] >= DESC_MIN
        assert item["similarity"] < SIM_MIN


def test_same_film_candidate_scores_use_shared_desc_compat(pair):
    store_a, store_b = pair
    _merged, candidates, _skipped = _run(store_a, store_b)
    chars = {c["character_id"]: c for c in store_a.list_characters("va")}
    item = next(c for c in candidates
                if {c["left"]["character_id"], c["right"]["character_id"]} == {"a1", "a3"})

    expected = desc_compat(chars["a1"]["appearance_desc"], chars["a3"]["appearance_desc"])
    assert item["desc_compat"] == expected, "desc_compat 必须复用 characters.py 的口径"


# ---------------------------------------------------------------------------
# 跨片：只候选，绝不合并
# ---------------------------------------------------------------------------
def test_cross_video_never_merges_and_ids_stay_unchanged(pair):
    store_a, store_b = pair
    before = ({c["character_id"] for c in store_a.list_characters("va")},
              {c["character_id"] for c in store_b.list_characters("vb")})
    merged, candidates, _skipped = _run(store_a, store_b)

    assert all(m["keeper_video"] == m["merged_video"] for m in merged), \
        "合并只允许发生在同一部片里"
    cross = [c for c in candidates if c["cross_video"]]
    assert cross, "a1/b1 外观相同 → 应有跨片候选"
    for item in cross:
        assert item["merged"] is False
        assert item["left_video"] != item["right_video"]

    by_a, by_b = merge_entries(merged_pairs=merged, candidates=candidates,
                               chars_a=store_a.list_characters("va"), video_a="va",
                               chars_b=store_b.list_characters("vb"), video_b="vb")
    for cid, items in by_a.items():
        store_a.set_possible_same_person(cid, items)
    for cid, items in by_b.items():
        store_b.set_possible_same_person(cid, items)

    after = ({c["character_id"] for c in store_a.list_characters("va")},
             {c["character_id"] for c in store_b.list_characters("vb")})
    assert after == before, "跨片候选不得新增/删除/改写 character_id"


def test_candidates_carry_scores_and_reviewable_evidence(pair):
    store_a, store_b = pair
    merged, candidates, _skipped = _run(store_a, store_b)
    by_a, by_b = merge_entries(merged_pairs=merged, candidates=candidates,
                               chars_a=store_a.list_characters("va"), video_a="va",
                               chars_b=store_b.list_characters("vb"), video_b="vb")

    entry = next(e for e in by_b["b1"] if e["cross_video"])
    for key in ("candidate_id", "candidate_video_id", "similarity", "desc_compat",
                "similarity_basis", "merged", "cross_video", "canonical", "evidence"):
        assert key in entry, f"候选缺字段 {key}"
    assert entry["candidate_video_id"] == "va"
    assert entry["similarity_basis"] == SIMILARITY_BASIS
    assert entry["merged"] is False and entry["cross_video"] is True
    for side in ("self", "candidate"):
        evidence = entry["evidence"][side]
        for key in ("video_id", "character_id", "centroid", "appearance_desc",
                    "scene_count", "first_seen_t", "centroid_dim"):
            assert key in evidence, f"依据缺字段 {side}.{key}"
        assert len(evidence["centroid"]) == 16

    # 对称写入：a1 侧也必须能查到 b1
    mirror = next(e for e in by_a["a1"] if e["candidate_id"] == "b1")
    assert mirror["cross_video"] is True and mirror["candidate_video_id"] == "vb"


# ---------------------------------------------------------------------------
# 阈值必须显式传
# ---------------------------------------------------------------------------
def test_thresholds_have_no_defaults(pair):
    store_a, store_b = pair
    with pytest.raises(TypeError):
        merge_across_films(store_a, "va", store_b, "vb")


# ---------------------------------------------------------------------------
# 退化守卫
# ---------------------------------------------------------------------------
def test_degenerate_similarity_suppresses_merges_and_candidates(tmp_path):
    store_a = _store(tmp_path, "da")
    store_b = _store(tmp_path, "db")
    same = _vector(1.0, 0.0)
    store_a.replace_characters("va", [
        _character("a1", first_seen=1.0, vector=same),
        _character("a2", first_seen=2.0, vector=same),
        _character("a3", first_seen=3.0, vector=same),
    ])
    store_b.replace_characters("vb", [
        _character("b1", first_seen=1.0, vector=same),
        _character("b2", first_seen=2.0, vector=same),
    ])

    summary = similarity_summary(store_a.list_characters("va"),
                                 store_b.list_characters("vb"),
                                 similarity_min=SIM_MIN, desc_compat_min=DESC_MIN)
    assert summary["degenerate"] is True, "全部配对相似度相同 → 阈值没有区分力"

    merged, candidates, skipped = merge_across_films(
        store_a, "va", store_b, "vb", similarity_min=SIM_MIN, desc_compat_min=DESC_MIN)
    assert merged == [] and candidates == []
    reasons = {item["reason"] for item in skipped}
    assert "similarity_not_discriminative" in reasons
    guard = next(item for item in skipped if item["reason"] == "similarity_not_discriminative")
    assert guard["count"] > 0
    assert guard["note_zh"] and guard["note_en"]


def test_allow_degenerate_bypasses_guard_but_marks_basis(tmp_path):
    store_a = _store(tmp_path, "ea")
    store_b = _store(tmp_path, "eb")
    same = _vector(1.0, 0.0)
    store_a.replace_characters("va", [
        _character("a1", first_seen=1.0, vector=same),
        _character("a2", first_seen=2.0, vector=same),
    ])
    store_b.replace_characters("vb", [_character("b1", first_seen=1.0, vector=same)])

    merged, candidates, _skipped = merge_across_films(
        store_a, "va", store_b, "vb", similarity_min=SIM_MIN,
        desc_compat_min=DESC_MIN, allow_degenerate=True)

    assert merged, "放行后同片双条件应合并"
    assert any(c["cross_video"] for c in candidates), "放行后跨片双条件应进候选"
    assert all(c["merged"] is False for c in candidates if c["cross_video"])


def test_mixed_centroid_dims_are_treated_as_degenerate(tmp_path):
    """旧 16 维行 + 新 768 维行混在一起：余弦算不了，必须判退化而不是"看起来有区分力"。"""
    store_a = _store(tmp_path, "ma")
    store_b = _store(tmp_path, "mb")
    store_a.replace_characters("va", [
        _character("a1", first_seen=1.0, vector=_vector(1.0, 0.0)),  # 16 维
        _character("a2", first_seen=2.0, vector=[1.0] * 768),        # 768 维
    ])
    store_b.replace_characters("vb", [_character("b1", first_seen=1.0, vector=_vector(1.0, 0.0))])

    summary = similarity_summary(store_a.list_characters("va"),
                                 store_b.list_characters("vb"),
                                 similarity_min=SIM_MIN, desc_compat_min=DESC_MIN)
    assert summary["mixed_dim"] is True
    assert summary["degenerate"] is True
    assert summary["degenerate_rule"] == "centroid_dim_mismatch"

    merged, candidates, skipped = merge_across_films(
        store_a, "va", store_b, "vb", similarity_min=SIM_MIN, desc_compat_min=DESC_MIN)
    assert merged == [] and candidates == []
    assert any(item["reason"] == "similarity_not_discriminative" for item in skipped)


# ---------------------------------------------------------------------------
# 写库幂等 + 空列表
# ---------------------------------------------------------------------------
def test_persisting_entries_is_idempotent(pair):
    store_a, store_b = pair
    merged, candidates, _skipped = _run(store_a, store_b)
    by_a, by_b = merge_entries(merged_pairs=merged, candidates=candidates,
                               chars_a=store_a.list_characters("va"), video_a="va",
                               chars_b=store_b.list_characters("vb"), video_b="vb")
    for _ in range(2):
        for cid, items in by_a.items():
            store_a.set_possible_same_person(cid, items)
        for cid, items in by_b.items():
            store_b.set_possible_same_person(cid, items)

    first = json.dumps(store_a.get_character("a1")["possible_same_person"],
                       ensure_ascii=False, sort_keys=True)
    store_a.set_possible_same_person("a1", by_a["a1"])
    second = json.dumps(store_a.get_character("a1")["possible_same_person"],
                        ensure_ascii=False, sort_keys=True)
    assert first == second, "重复写同一份候选必须幂等"


def test_empty_entries_clear_the_field(pair):
    store_a, _store_b = pair
    assert store_a.set_possible_same_person("a1", []) is True
    assert store_a.get_character("a1")["possible_same_person"] == []
