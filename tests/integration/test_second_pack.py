"""011 集成：第二个领域包接入不改核心；dry-run/成熟度/计划路由。"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from support import H, client, login_admin, make_video, settings, upload_seed_video  # noqa: F401

pytestmark = pytest.mark.integration


def test_water_level_pack_is_listed_and_dry_run(client: TestClient) -> None:
    login_admin(client)
    packs = client.get("/api/agent/packs", headers=H).json()["packs"]
    water = next(p for p in packs if p["pack_id"] == "water_level")
    assert water["maturity"] == "draft"
    r = client.post("/api/agent/packs/water_level/dry-run", headers=H,
                    json={"recipe_id": "water_level.probe.v1"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] is True
    assert body["recipe"] == "water_level.probe.v1@0.1.0"
    assert body["note"]["zh"]


def test_water_level_question_selects_water_recipe(client: TestClient, tmp_path) -> None:
    login_admin(client)
    video = upload_seed_video(client, make_video(tmp_path / "water.mp4", 1.0))
    data = client.post("/api/agent/chat", headers=H, json={
        "text": "水位超限了吗", "video_ids": [video["id"]],
        "context": {"pack": "water_level"},
    }).json()
    result = data["result"]
    assert result["ladder"]["level"] == "A3"
    assert result["plan"]["pack_id"] == "water_level"
    assert result["plan"]["recipe_id"] == "water_level.probe.v1"
    assert [s["id"] for s in result["plan"]["steps"]] == ["probe", "measure", "report"]


def test_promote_and_rollback_endpoints_are_gated(client: TestClient) -> None:
    login_admin(client)
    r = client.post("/api/agent/packs/water_level/promote", headers=H,
                    json={"target": "shadow"})
    assert r.status_code == 422  # 未登记版本不能直接提升
    r = client.post("/api/agent/packs/water_level/promote", headers=H,
                    json={"target": "auto"})
    assert r.status_code == 422


def test_extension_registration_validates_bilingual_and_entrypoint(client: TestClient) -> None:
    login_admin(client)
    r = client.post("/api/agent/extensions", headers=H, json={
        "extension_id": "algo.example.v1", "kind": "algorithm",
        "name_zh": "示例算法", "name_en": "Example algorithm",
        "version": "1.0.0", "entrypoint": "panoptes.extensions.example",
        "maturity": "draft",
    })
    assert r.status_code == 201, r.text
    assert client.get("/api/agent/extensions?kind=algorithm", headers=H).json()["extensions"]
    r = client.post("/api/agent/extensions", headers=H, json={
        "extension_id": "algo.bad.v1", "kind": "algorithm",
        "name_zh": "只有中文", "name_en": "",
        "version": "1.0.0", "entrypoint": "panoptes.extensions.bad",
    })
    assert r.status_code == 422
    r = client.post("/api/agent/extensions", headers=H, json={
        "extension_id": "algo.bad2.v1", "kind": "algorithm",
        "name_zh": "算法", "name_en": "Algorithm",
        "version": "1.0.0", "entrypoint": "os.system",
    })
    assert r.status_code == 422


def test_benchmark_card_requires_sample_size(client: TestClient) -> None:
    login_admin(client)
    r = client.post("/api/agent/packs/water_level/benchmark", headers=H, json={
        "version": "0.1.0", "dataset": "water_level_golden_v0",
        "sample_size": 0, "metrics": {"recall": 0.0}})
    assert r.status_code == 422
    r = client.post("/api/agent/packs/water_level/benchmark", headers=H, json={
        "version": "0.1.0", "dataset": "water_level_golden_v0",
        "sample_size": 12, "metrics": {"recall": 0.5},
        "maturity": "draft", "known_limitations": ["synthetic only"]})
    assert r.status_code == 201, r.text
    cards = client.get("/api/agent/packs/water_level/benchmark", headers=H).json()["cards"]
    assert cards and cards[0]["sample_size"] == 12
