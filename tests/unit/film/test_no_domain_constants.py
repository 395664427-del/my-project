"""040 T001 / 宪法 Principle VII：领域阈值不许漏到平台层与管线层。

为什么这条要写成测试
--------------------
040 的 T001 第一版把 5 个电影阈值（合并相似度、描述相容度、簇大小、幕数、每场景帧数）
直接写进了 `platform/config.py`，被 `/speckit-analyze` 判为**违反宪法 VII**
（领域词汇/阈值/提示词只属于场景包）。修法是把它们搬回
`scenario/packs/film_index.py`，但"搬回去"这件事只有断言才守得住——
下一次"顺手在 config 加个默认值"会悄悄把边界再破一次。

判定口径
--------
扫 `platform/` 与 `pipeline/` 的**非注释行**，禁止出现电影领域标识符与专属数值。
允许平台层拥有的是开关与预算（`film_enabled` / `film_budget_calls` /
`film_budget_wall_min`），它们不是领域判断依据。
"""

from __future__ import annotations

import re
from pathlib import Path

SRC = Path(__file__).resolve().parents[3] / "src" / "panoptes"
GUARDED_DIRS = ("platform", "pipeline")

#: 只属于场景包资产的标识符（出现即越界）。
FORBIDDEN_IDENTIFIERS = (
    "merge_similarity",
    "desc_compat_min",
    "min_cluster_size",
    "act_range",
    "frames_per_scene",
    "shot_split_k",
)

#: 电影口径的专属数值。平台层不应"碰巧"出现这些常量赋值。
FORBIDDEN_LITERALS = ("0.86",)


def _code_lines(path: Path) -> list[tuple[int, str]]:
    """去掉整行注释与空行；够用即可，不必做真正的词法分析。"""
    out: list[tuple[int, str]] = []
    for no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        out.append((no, line))
    return out


def _scan() -> list[str]:
    hits: list[str] = []
    for directory in GUARDED_DIRS:
        for path in sorted((SRC / directory).rglob("*.py")):
            for no, line in _code_lines(path):
                for ident in FORBIDDEN_IDENTIFIERS:
                    if re.search(rf"\b{re.escape(ident)}\b", line):
                        hits.append(f"{path.relative_to(SRC)}:{no} 出现 {ident}")
                for literal in FORBIDDEN_LITERALS:
                    if literal in line:
                        hits.append(f"{path.relative_to(SRC)}:{no} 出现 {literal}")
    return hits


def test_no_film_domain_thresholds_in_platform_or_pipeline():
    hits = _scan()
    assert not hits, "电影领域阈值必须留在 scenario/packs/film_index.py：\n" + "\n".join(hits)


def test_film_pack_is_the_single_source_of_those_thresholds():
    from panoptes.scenario.packs.film_index import FILM

    assert FILM.merge_similarity == 0.86
    assert FILM.desc_compat_min == 0.6
    assert FILM.min_cluster_size == 5
    assert FILM.act_range == (8, 12)
    assert FILM.frames_per_scene == 4


def test_platform_keeps_only_switches_and_budget():
    """平台层允许有的是开关与预算；它们不构成领域判断。"""
    from panoptes.platform.config import PlatformSettings

    settings = PlatformSettings()
    assert isinstance(settings.film_enabled, bool)
    assert settings.film_budget_calls >= 0
    assert settings.film_budget_wall_min >= 1
