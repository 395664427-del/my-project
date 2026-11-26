"""角色聚类与命名单测（040 T020 / T021 / FR-011–FR-017 / FR-040）。

不需要模型：聚类吃的是"外观向量 + 描述子"，这两样都能手造。
真正要钉死的是三条纪律：

1. **合并是双条件**，单条件达标必须保留两簇（FR-014）；
2. **样本不足不建角色**，只记 `low_evidence`（FR-012）；
3. **命名不产 `男N/女N`**，且只用确定性统计（FR-013 / FR-017）。
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from panoptes.film.characters import (
    CharacterError,
    PersonCrop,
    character_rows,
    cluster_crops,
    desc_compat,
    describe_label,
)


def unit_vector(seed: int, dim: int = 32) -> list[float]:
    rng = np.random.default_rng(seed)
    vector = rng.normal(size=dim)
    return (vector / np.linalg.norm(vector)).tolist()


def near_vector(base: list[float], seed: int, noise: float = 0.02) -> list[float]:
    rng = np.random.default_rng(seed)
    vector = np.asarray(base) + rng.normal(scale=noise, size=len(base))
    return (vector / np.linalg.norm(vector)).tolist()


def crop(vector, *, scene="sc1", t=0.0, desc=None, conf=0.8) -> PersonCrop:
    return PersonCrop(
        scene_id=scene, shot_index=int(t), t_s=t,
        bbox=(0.0, 0.0, 10.0, 20.0), crop_path=Path("/tmp/none.jpg"),
        confidence=conf, descriptor=desc or {"hue": 3, "low": 5, "bright": 1},
        vector=vector,
    )


def test_desc_compat_is_full_when_all_attributes_agree():
    d = {"hue": 3, "low": 5, "bright": 1}
    assert desc_compat(d, dict(d)) == pytest.approx(1.0)


def test_desc_compat_does_not_drop_below_zero_or_exceed_one():
    a = {"hue": 1, "low": 1, "bright": 0}
    b = {"hue": 9, "low": 9, "bright": 2}
    value = desc_compat(a, b)
    assert 0.0 <= value <= 1.0
    assert value == pytest.approx(0.0)


def test_empty_descriptor_is_incompatible():
    assert desc_compat({}, {"hue": 1}) == 0.0


def test_similar_appearance_and_descriptor_merge():
    base = unit_vector(1)
    crops = [crop(near_vector(base, i), t=float(i)) for i in range(6)]
    accepted, low = cluster_crops(
        crops, merge_similarity=0.86, desc_compat_min=0.6, min_cluster_size=5)
    assert len(accepted) == 1
    assert accepted[0].size == 6
    assert low == []


def test_similar_appearance_but_incompatible_descriptor_stays_split():
    """外观很像但描述不相容 → 不合并（design §2.4 的双条件）。"""
    base = unit_vector(2)
    crops = []
    for i in range(4):
        crops.append(crop(near_vector(base, 100 + i), t=float(i),
                          desc={"hue": 1, "low": 1, "bright": 0}))
    for i in range(4, 8):
        crops.append(crop(near_vector(base, 200 + i), t=float(i),
                          desc={"hue": 9, "low": 9, "bright": 2}))
    accepted, low = cluster_crops(
        crops, merge_similarity=0.86, desc_compat_min=0.6, min_cluster_size=4)
    assert len(accepted) == 2, "描述不相容必须保留两簇"
    assert all(c.size == 4 for c in accepted)
    assert low == []


def test_small_clusters_go_to_low_evidence_not_characters():
    base = unit_vector(3)
    crops = [crop(near_vector(base, i), t=float(i)) for i in range(3)]
    accepted, low = cluster_crops(
        crops, merge_similarity=0.86, desc_compat_min=0.6, min_cluster_size=5)
    assert accepted == []
    assert len(low) == 1
    assert low[0]["reason"] == "low_evidence"
    assert low[0]["size"] == 3


def test_empty_input_is_an_error():
    with pytest.raises(CharacterError):
        cluster_crops([], merge_similarity=0.86, desc_compat_min=0.6, min_cluster_size=5)


def test_labels_never_contain_gender_tokens():
    """FR-013：本仓没有性别判别，一律不产 男N/女N。"""
    base = unit_vector(4)
    crops = [crop(near_vector(base, i), t=float(i)) for i in range(6)]
    accepted, _ = cluster_crops(
        crops, merge_similarity=0.86, desc_compat_min=0.6, min_cluster_size=5)
    label_zh, label_en, _ = describe_label(1, accepted[0])
    for banned in ("男", "女", "man", "woman", "male", "female"):
        assert banned not in label_zh and banned not in label_en.lower()
    assert label_zh.startswith("角色01")
    assert label_en.startswith("Character 01")


def test_character_rows_are_bilingual_and_descriptive():
    base = unit_vector(5)
    crops = [crop(near_vector(base, i), t=float(i), scene=f"sc{i}") for i in range(6)]
    accepted, _ = cluster_crops(
        crops, merge_similarity=0.86, desc_compat_min=0.6, min_cluster_size=5)
    characters, appearances = character_rows(accepted, video_id="v1")
    assert len(characters) == 1
    row = characters[0]
    assert row["label_zh"] and row["label_en"]
    assert row["naming_source"] == "descriptive"
    assert row["ordinal_label"] == ""
    # 每个 appearance 只是一个采样时刻，时长如实留空
    assert row["total_duration_s"] is None
    assert len(appearances) == 6
    assert all(a["character_id"] == row["character_id"] for a in appearances)
