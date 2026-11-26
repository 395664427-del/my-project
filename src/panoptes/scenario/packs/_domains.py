"""Declarative scene-domain compatibility for built-in packs.

Domain words, thresholds and fit policy belong to scenario packs, not the
investigation loop.  The scene guard consumes this mapping without adding
pack-specific branches to the generic executor.
"""
from __future__ import annotations

DOMAINS = ("road_traffic", "rail_transit", "indoor_public", "other")

DOMAIN_LABEL = {
    "road_traffic": ("道路交通（机动车/非机动车/行人混合路面）", "road traffic"),
    "rail_transit": ("铁路/轨道（铁轨、站台、列车）", "railway / rail transit"),
    "indoor_public": ("室内公共场所（站厅、商场、通道）", "indoor public space"),
    "other": ("其他场景（水域、工地、野外等）", "other"),
}

PACK_DOMAINS: dict[str, set[str]] = {
    "traffic": {"road_traffic"},
    "road_debris": {"road_traffic"},
    "wrong_way": {"road_traffic"},
    "flow_stats": {"road_traffic", "rail_transit", "indoor_public"},
    "zone_intrusion": set(DOMAINS),
    "rail_intrusion": {"rail_transit"},
}

__all__ = ["DOMAINS", "DOMAIN_LABEL", "PACK_DOMAINS"]
