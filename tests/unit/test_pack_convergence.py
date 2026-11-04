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


def test_all_six_builtin_packs_convert():
    assert len(BUILTIN_PACK_IDS) == 6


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
