"""Pack hooks（011 T117）：pipeline 读取领域词表/措辞的唯一入口。

Pipeline 不再内联“碰撞/追尾/气囊/高速/车道”等词；这些词由交通包 manifest 的
`hooks` 声明。新增领域包可以不带 hooks（退化为通用措辞），但不得在 pipeline 里
新增领域常量。
"""

from __future__ import annotations

from functools import lru_cache

from . import loader
from .schema import PackHooks


@lru_cache(maxsize=4)
def hooks_for(pack_id: str) -> PackHooks:
    manifest = loader.load(pack_id)
    if manifest.hooks is None:
        return PackHooks()
    return manifest.hooks


def traffic_hooks() -> PackHooks:
    """当前交通管线的 hooks；缺失时返回空表（由调用方保持通用行为）。"""
    return hooks_for("traffic")
