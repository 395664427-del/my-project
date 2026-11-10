"""040 电影叙事的阈值 → 构建参数映射（唯一允许出现领域阈值名的地方之一）。

为什么要单独一层
----------------
宪法 Principle VII 要求领域阈值只属于场景包 `scenario/packs/film_index.py`。
`film_api.py`（平台层）如果直接写 `FILM.merge_similarity`，就把领域标识符带进了
`platform/`——`tests/unit/film/test_no_domain_constants.py` 会（并且已经）判失败。

所以映射放在 film 层：平台层只说"给我构建参数"，不点阈值名。
本模块**不设默认值**，全部从 `FILM` 读；改阈值只能改包（并随之换指纹）。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ..scenario.packs.film_index import FILM, PACK
from .shot_split import SplitParams


@dataclass(frozen=True)
class BuildParams:
    """一次 BUILD 需要的三组参数（镜头 / 场景 / 角色）。"""

    split: SplitParams
    scenes: dict[str, float]
    characters: dict[str, float | int]
    shot_split_k: int
    card_frames_per_scene: int

    def run_build_kwargs(self) -> dict[str, Any]:
        """`run_build` 的四个参数（键名是本模块的事，平台层不需要知道）。"""
        return {
            "params": self.split,
            "scene_params": self.scenes,
            "shot_split_k": self.shot_split_k,
            "character_params": self.characters,
        }


def build_params() -> BuildParams:
    """从场景包读出本次生效的全部阈值。"""
    return BuildParams(
        split=SplitParams.from_film_spec(FILM),
        scenes={
            "quantile": float(FILM.scene_merge_quantile),
            "floor": float(FILM.scene_similarity_floor),
            "ceiling": float(FILM.scene_similarity_ceiling),
            "max_scene_s": float(FILM.scene_max_s),
            "gap_break_s": float(FILM.scene_gap_break_s),
        },
        characters={
            "merge_similarity": float(FILM.merge_similarity),
            "desc_compat_min": float(FILM.desc_compat_min),
            "min_cluster_size": int(FILM.min_cluster_size),
        },
        shot_split_k=int(FILM.shot_split_k),
        card_frames_per_scene=int(FILM.frames_per_scene),
    )


def detector_pack():
    """给 `perception.detector.build_detector` 用的包对象（检测口径由包声明）。"""
    return PACK


def pack_fingerprint_fields() -> dict[str, Any]:
    """进入配置指纹的包字段（平台层只负责拼哈希，不解释字段）。"""
    return {
        "pack": {"id": PACK.id, "version": PACK.version},
        "film": FILM.model_dump(mode="json"),
    }
