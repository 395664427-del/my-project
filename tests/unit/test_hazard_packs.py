"""hazard 场景包：注册顺序、双语、模式约束。"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from panoptes.scenario import loader
from panoptes.scenario.schema import ScenarioPack


def test_hazard_packs_registered_and_traffic_stays_default():
    names = loader.available()
    assert names[0] == "traffic", "新增包不能改变默认包（否则提交页默认行为漂移）"
    assert "road_debris" in names and "wrong_way" in names


@pytest.mark.parametrize("pack_id", ["road_debris", "wrong_way"])
def test_hazard_pack_is_bilingual_and_enables_smallmodel(pack_id: str):
    pack = loader.load(pack_id)
    assert pack.analysis_mode == "hazard"
    assert pack.smallmodel is not None and pack.smallmodel.enabled
    assert pack.name_zh and pack.name_en
    for event in pack.event_types:
        assert event.name_zh and event.name_en
        assert event.guidance_zh and event.guidance_en
    assert pack.prompts["P2"] == "v-hazard@1.0"


def test_hazard_mode_without_smallmodel_is_rejected():
    data = loader.load("road_debris").model_dump()
    data["smallmodel"]["enabled"] = False
    with pytest.raises(ValidationError, match="没有启用小模型"):
        ScenarioPack.model_validate(data)


def test_wrong_way_pack_maps_to_near_miss_transport_type():
    pack = loader.load("wrong_way")
    spec = pack.spec_of("wrong_way")
    assert spec is not None
    assert spec.resolved_core_type == "near_miss"
    assert spec.label == "near_miss"
