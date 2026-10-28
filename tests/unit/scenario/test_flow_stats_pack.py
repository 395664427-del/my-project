"""flow_stats 场景包契约（spec 013 T006）。

校验：包可加载、statistics 模式合法、StatisticsSpec 默认值与 spec 一致、
无事件清单（统计不做事件定性）、计数/行人类别无交集。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from panoptes.i18n import strings as i18n  # noqa: E402
from panoptes.scenario import loader  # noqa: E402
from panoptes.scenario.schema import ScenarioPack, StatisticsSpec  # noqa: E402

pytestmark = pytest.mark.unit


def test_flow_stats_pack_loads_with_statistics_mode():
    pack = loader.load("flow_stats")
    assert isinstance(pack, ScenarioPack)
    assert pack.id == "flow_stats"
    assert pack.analysis_mode == "statistics"
    assert pack.stats is not None
    assert pack.event_types == []  # 统计不做事件定性


def test_statistics_spec_defaults_match_spec():
    s = StatisticsSpec()
    assert s.sample_fps == 2.0
    assert s.tiled_grid == 3
    assert s.speed_ratio == 0.10
    assert s.min_stop_s == 3.0
    assert s.merge_gap_s == 2.0
    assert s.min_hits == 2 and s.min_dets == 3
    assert s.count_classes == ["car", "bus", "truck", "motorcycle", "bicycle"]
    assert s.person_classes == ["person"]
    assert s.rider_policy == "merge_with_vehicle"
    assert s.max_duration_min == 30.0


def test_statistics_mode_requires_stats_and_forbids_events():
    base = dict(
        id="x", version="1.0", name_zh="包", name_en="pack",
        analysis_mode="statistics", event_types=[],
    )
    # 缺 stats 声明 → 拒绝
    with pytest.raises(ValueError, match="stats 统计口径"):
        ScenarioPack(**base)
    # 声明了事件清单 → 拒绝（统计不做事件定性）
    from panoptes.scenario.schema import EventTypeSpec
    with pytest.raises(ValueError, match="事件清单"):
        ScenarioPack(**{**base, "event_types": [
            EventTypeSpec(id="e1", name_zh="事件", name_en="event",
                          guidance_zh="指引", guidance_en="guidance",
                          core_type="collision")]}, stats=StatisticsSpec())


def test_event_packs_still_require_event_types_and_prompts():
    with pytest.raises(ValueError, match="事件清单为空"):
        ScenarioPack(id="y", version="1.0", name_zh="包", name_en="pack",
                     analysis_mode="collision", event_types=[],
                     prompts={"P1": "v@1", "P2": "v@1"})


def test_count_and_person_classes_must_not_overlap():
    with pytest.raises(ValueError, match="交集"):
        StatisticsSpec(count_classes=["car", "person"], person_classes=["person"])


def test_stats_strings_are_bilingual():
    # 宪法 IV：统计域可见字符串必须双语齐全（t() 对缺翻显式报错）
    keys = [k for k in i18n.STRINGS if k.startswith("stats.")]
    assert len(keys) >= 30
    for key in keys:
        zh, en = i18n.STRINGS[key]
        assert zh.strip() and en.strip(), f"缺翻：{key}"
    assert i18n.t("stats.class.motorcycle", "zh") == "摩托车"
    assert i18n.t("stats.class.motorcycle", "en") == "motorcycle"
