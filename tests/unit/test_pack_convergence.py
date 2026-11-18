"""029 SC-002：6 个内置包迁移后逐字段等价（可观测数据字段口径）。"""

from __future__ import annotations

from panoptes.packs.builtin.manifests import BUILTIN_PACK_IDS, from_scenario_pack
from panoptes.scenario.loader import load as load_scenario


def _observable_events(pack: dict) -> list[tuple]:
    return sorted(
        (
            item["id"],
            item["name_zh"],
            item["name_en"],
            item.get("severity") or "medium",
            item["guidance_zh"],
            item["guidance_en"],
        )
        for item in pack.get("event_types") or []
    )


def test_all_builtin_packs_convert():
    # 029 首版是 6 个；040 增加 film_index（叙事索引型，无事件清单）后为 7 个；
    # 站台拥挤包（station_congestion，监测型，无事件清单）后为 8 个。
    # 这条断言的价值在于"新增内置包必须同时补进 BUILTIN_PACK_IDS"，
    # 不是把数量钉死在某个历史值上——所以同时断言注册表与声明表**完全一致**。
    from panoptes.packs.builtin.registry import BUILTIN_MODULES

    assert len(BUILTIN_PACK_IDS) == 8
    assert "film_index" in BUILTIN_PACK_IDS
    assert "station_congestion" in BUILTIN_PACK_IDS
    # 注册表（执行实现）与声明表（契约声明）必须一一对应：漏一个就是"装了包但没声明"
    assert set(BUILTIN_PACK_IDS) == set(BUILTIN_MODULES)


def test_each_builtin_pack_matches_scenario_observable_fields():
    for name in BUILTIN_PACK_IDS:
        scenario = load_scenario(name).model_dump()
        manifest = from_scenario_pack(name)

        assert manifest.pack_id == scenario["id"]
        assert manifest.name.zh == scenario["name_zh"]
        assert manifest.name.en == scenario["name_en"]

        expected = _observable_events(scenario)
        actual = sorted(
            (e.id, e.name.zh, e.name.en, e.severity, e.guidance.zh, e.guidance.en)
            for e in manifest.event_types
        )
        assert actual == expected, f"{name}: 事件类型不等价"

        for key, value in (scenario.get("thresholds") or {}).items():
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                assert manifest.thresholds[str(key)] == float(value)


def test_statistics_and_monitoring_packs_have_no_event_types():
    for name in ("flow_stats", "zone_intrusion", "rail_intrusion"):
        manifest = from_scenario_pack(name)
        assert manifest.event_types == []
        assert manifest.analysis_mode in ("statistics", "monitoring")
