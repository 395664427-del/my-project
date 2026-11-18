"""内置包实现注册表（唯一来源）。

`scenario/loader.py` 与 `packs/loader.py` 共享**同一个 dict 对象**，避免两处别名表漂移。
这里只存"名字 → Python 实现路径"，不存任何声明字段（声明在 manifest 里）。
"""

from __future__ import annotations

#: extend, never rename（宪法 Principle VII）。
BUILTIN_MODULES: dict[str, str] = {
    "traffic": "panoptes.scenario.packs.traffic:PACK",
    "road_debris": "panoptes.scenario.packs.road_debris:PACK",
    "wrong_way": "panoptes.scenario.packs.wrong_way:PACK",
    "flow_stats": "panoptes.scenario.packs.flow_stats:PACK",
    "zone_intrusion": "panoptes.scenario.packs.zone_intrusion:PACK",
    "rail_intrusion": "panoptes.scenario.packs.rail_intrusion:PACK",
    "station_congestion": "panoptes.scenario.packs.station_congestion:PACK",
    "film_index": "panoptes.scenario.packs.film_index:PACK",
}

#: 展示顺序：碰撞包保持默认首位，新增 hazard 包排在其后。
ORDER = ("traffic", "road_debris", "wrong_way", "flow_stats", "zone_intrusion",
         "rail_intrusion", "station_congestion", "film_index")


def available() -> list[str]:
    ordered = [name for name in ORDER if name in BUILTIN_MODULES]
    return ordered + sorted(set(BUILTIN_MODULES) - set(ordered))


def module_for(pack_id: str) -> str:
    return BUILTIN_MODULES.get(str(pack_id or "").strip().lower(), "")
