"""029 US2 / T025–T028：旧机制委托与结构化 deprecated 响应。"""

from __future__ import annotations

import pytest

from panoptes.capabilities import extensions
from panoptes.packs import loader as pack_loader
from panoptes.packs import schema as pack_schema
from panoptes.platform.db import Database
from panoptes.scenario import loader as scenario_loader


def test_scenario_loader_delegates_to_unified_entry(monkeypatch):
    calls = []
    real = pack_loader.load_execution

    def spy(pack_id, **kwargs):
        calls.append(pack_id)
        return real(pack_id, **kwargs)

    monkeypatch.setattr(pack_loader, "load_execution", spy)
    pack = scenario_loader.load("traffic")
    assert pack.id == "traffic"
    assert calls == ["traffic"]


def test_unknown_pack_points_to_new_entry():
    with pytest.raises(scenario_loader.ScenarioPackError) as exc:
        scenario_loader.load("no_such_pack")
    assert "packs.loader.load_pack" in str(exc.value)


def test_builtin_aliases_are_shared_single_source():
    from panoptes.packs.builtin.registry import BUILTIN_MODULES

    assert scenario_loader._BUILTIN is BUILTIN_MODULES


def test_pack_loader_deprecated_response():
    info = pack_loader.deprecated_response("packs.loader.load")
    assert info["deprecated"] is True
    assert "load_pack" in info["replacement"]
    assert info["migration_zh"] and info["migration_en"]


def test_legacy_schema_deprecation_notice():
    info = pack_schema.deprecation_notice()
    assert info["deprecated"] is True
    assert info["replacement"].endswith("PackManifestV2")


def test_extensions_kind_targets_cover_all_kinds():
    assert set(extensions.KIND_TARGETS) == set(extensions.KINDS)


def test_extension_without_pack_link_warns_but_registers(tmp_path):
    db = Database(tmp_path / "t.db")
    item = extensions.register(
        db, tenant_id="t1", extension_id="alg_x", kind="algorithm",
        name_zh="算法", name_en="Algorithm", version="0.1.0",
        entrypoint="panoptes.perception.zone",
    )
    assert item["extension_id"] == "alg_x"
    assert item.get("warning") == "pack_link_required"


def test_extension_with_pack_link_has_no_warning(tmp_path):
    db = Database(tmp_path / "t.db")
    item = extensions.register(
        db, tenant_id="t1", extension_id="rule_x", kind="rule",
        name_zh="规则", name_en="Rule", version="0.1.0",
        entrypoint="panoptes.perception.zone", superseded_by="zone_intrusion@1.0.0",
    )
    assert "warning" not in item
    assert item["superseded_by"] == "zone_intrusion@1.0.0"


def test_ui_component_stays_out_of_pack_contract(tmp_path):
    db = Database(tmp_path / "t.db")
    item = extensions.register(
        db, tenant_id="t1", extension_id="ui_x", kind="ui_component",
        name_zh="组件", name_en="Widget", version="0.1.0",
        entrypoint="panoptes.web.widget",
    )
    assert "warning" not in item
    assert extensions.KIND_TARGETS["ui_component"] == ""
