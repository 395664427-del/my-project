"""011 契约：新增领域只加 pack+recipe，核心不写死领域词；成熟度/回滚门禁。"""

from __future__ import annotations

from pathlib import Path

import pytest

from panoptes.agent import planning
from panoptes.agent.recipes import builtin as recipes
from panoptes.packs import loader as packs
from panoptes.platform.db import Database

pytestmark = pytest.mark.contract


def test_water_level_pack_and_recipe_are_declarative() -> None:
    manifest = packs.load("water_level")
    assert manifest.pack_id == "water_level"
    assert manifest.maturity == "draft"
    assert manifest.evaluation.baseline == "none"
    assert {event.id for event in manifest.ontology.events} >= {
        "water_level_exceeded", "rapid_rise", "overflow"}
    pack_recipes = recipes.recipes_for("water_level")
    assert pack_recipes
    dry = packs.dry_run(manifest, pack_recipes[0])
    assert dry["ok"] is True
    assert dry["steps"]


def test_core_layers_do_not_hardcode_domain_packs() -> None:
    root = Path(__file__).resolve().parents[2] / "src/panoptes"
    forbidden = ("water_level", "traffic.deep_anomaly", "traffic.probe")
    for relative in ("agent/core.py", "agent/planning.py", "agent/intent.py",
                     "capabilities/registry.py", "evidence/binder.py"):
        text = (root / relative).read_text(encoding="utf-8")
        hits = [word for word in forbidden if word in text]
        assert not hits, f"{relative} 含领域包硬编码：{hits}"


def test_planning_selects_recipe_from_pack_not_if_else() -> None:
    from panoptes.agent import intent

    class Decision:
        level = "A3"

    record = intent.classify("水位超限了吗", context={"video_ids": ["v1"], "pack": "water_level"})
    recipe_id, _version, steps = planning._recipe_for(record, Decision(), "water_level")
    assert recipe_id == "water_level.probe.v1"
    assert [step["id"] for step in steps] == ["probe", "measure", "report"]


def test_maturity_cannot_skip_and_auto_needs_baseline(tmp_path) -> None:
    db = Database(tmp_path / "packs.db")
    manifest = packs.load("water_level")
    packs.publish(db, manifest, tenant_id="t1", created_by="test")
    with pytest.raises(packs.PackError) as exc:
        packs.promote(db, pack_id="water_level", tenant_id="t1", target="auto")
    assert exc.value.code == "maturity_skip"
    promoted = packs.promote(db, pack_id="water_level", tenant_id="t1", target="shadow")
    assert promoted["maturity"] == "shadow"
    with pytest.raises(packs.PackError) as exc:
        packs.promote(db, pack_id="water_level", tenant_id="t1", target="auto")
    assert exc.value.code == "maturity_skip"
    assert packs.promote(db, pack_id="water_level", tenant_id="t1",
                         target="assisted")["maturity"] == "assisted"


def test_publish_resolve_and_rollback(tmp_path) -> None:
    db = Database(tmp_path / "packs2.db")
    manifest = packs.load("water_level")
    packs.publish(db, manifest, tenant_id="t1")
    assert packs.resolve(db, "water_level", tenant_id="t1").version == manifest.version
    rolled = packs.rollback(db, pack_id="water_level", tenant_id="t1",
                            to_version=manifest.version)
    assert rolled["status"] == "published"


def test_tenant_override_filters_pack_events(tmp_path) -> None:
    from panoptes.platform import repo

    db = Database(tmp_path / "packs3.db")
    tenant_id = repo.create_tenant(db, "tenant one")["id"]
    manifest = packs.load("traffic")
    assert manifest.pack_id == "traffic"
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO pack_overrides (tenant_id, pack, enabled_types, updated_at, updated_by)"
            " VALUES (?,?,?,?,?)",
            (tenant_id, "traffic", '["collision"]', "2026-10-23", "test"))
    resolved = packs.resolve(db, "traffic", tenant_id=tenant_id)
    assert [event.id for event in resolved.ontology.events] == ["collision"]
    assert resolved.tenant_overrides == {"enabled_types": ["collision"]}


def test_auto_requires_benchmark_card(tmp_path) -> None:
    db = Database(tmp_path / "packs4.db")
    manifest = packs.load("water_level")
    evaluated = manifest.model_copy(update={
        "evaluation": manifest.evaluation.model_copy(update={"baseline": "water_v0"}),
    })
    packs.publish(db, evaluated, tenant_id="t1")
    packs.promote(db, pack_id="water_level", tenant_id="t1", target="shadow")
    packs.promote(db, pack_id="water_level", tenant_id="t1", target="assisted")
    with pytest.raises(packs.PackError) as exc:
        packs.promote(db, pack_id="water_level", tenant_id="t1", target="auto")
    assert exc.value.code == "pack_eval_required"
    packs.publish_benchmark_card(
        db, pack_id="water_level", version=manifest.version,
        dataset="water_v0", sample_size=12, metrics={"recall": 0.5})
    assert packs.promote(db, pack_id="water_level", tenant_id="t1",
                         target="auto")["maturity"] == "auto"


def test_canary_rollout_is_stable_and_percent_gated(tmp_path) -> None:
    from panoptes.platform import repo

    db = Database(tmp_path / "packs5.db")
    tenant_id = repo.create_tenant(db, "canary tenant")["id"]
    base = packs.load("water_level")
    newer = base.model_copy(update={"version": "0.1.1"})
    packs.publish(db, base, tenant_id=tenant_id)
    packs.publish(db, newer, tenant_id=tenant_id)
    packs.set_rollout(db, pack_id="water_level", tenant_id=tenant_id,
                      version="0.1.1", percent=100, channel="canary")
    assert packs.resolve(db, "water_level", tenant_id=tenant_id).version == "0.1.1"
    packs.set_rollout(db, pack_id="water_level", tenant_id=tenant_id,
                      version="0.1.1", percent=0, channel="canary")
    assert packs.resolve(db, "water_level", tenant_id=tenant_id).version == "0.1.0"
