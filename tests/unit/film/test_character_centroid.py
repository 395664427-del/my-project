"""040 T030 前置：`character_rows` 必须落**全维**质心（防再次被切一刀）。

2026-11-10：`character_rows` 曾把质心写成 `cluster.centroid[:16]`，导致跨片候选的余弦
在 16 维切片上全部集中在 0.9+、阈值失去区分力。行为修复后补一条断言：
**落库质心长度必须等于输入向量长度**，任何"为了省空间再截断"的改动都会在这里红。
"""

from __future__ import annotations

from panoptes.film.characters import Cluster, PersonCrop, character_rows


def _crop(vector: list[float], *, scene_id: str = "sc1", shot: int = 0,
          t_s: float = 1.0) -> PersonCrop:
    return PersonCrop(
        scene_id=scene_id,
        shot_index=shot,
        t_s=t_s,
        bbox=(0.0, 0.0, 10.0, 20.0),
        crop_path=None,
        confidence=0.9,
        descriptor={"hue": 1, "low": 1, "bright": 1},
        vector=vector,
    )


def test_centroid_keeps_full_dimension() -> None:
    dim = 768
    cluster = Cluster(cluster_id="ch00")
    for i in range(5):
        vector = [0.0] * dim
        vector[i] = 1.0
        cluster.add(_crop(vector, t_s=float(i)))

    characters, appearances = character_rows([cluster], video_id="v1")

    assert len(characters) == 1
    stored = characters[0]["centroid"]
    assert len(stored) == dim, f"质心必须保留全维（{dim}），实际 {len(stored)}"
    assert len(appearances) == 5
    # 不是全零也不是 16 维截断：至少首尾都有值
    assert any(abs(value) > 0 for value in stored)


def test_centroid_dimension_follows_input_vector() -> None:
    cluster = Cluster(cluster_id="ch01")
    for _ in range(5):
        cluster.add(_crop([0.5, 0.5, 0.5, 0.5]))

    characters, _ = character_rows([cluster], video_id="v1")

    assert len(characters[0]["centroid"]) == 4
