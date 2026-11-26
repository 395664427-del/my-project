"""011 单元：能力描述、真实健康状态与路由留痕。"""

from __future__ import annotations

import pytest

from fixtures.agent import model_snapshot
from panoptes.capabilities.registry import build_registry, list_routing, record_routing
from panoptes.platform.config import PlatformSettings
from panoptes.platform.db import Database

pytestmark = pytest.mark.unit


def _registry(tmp_path, **snapshot):
    settings = PlatformSettings(var_dir=tmp_path / "var", repo_root=tmp_path,
                                retrieval_embedder="stub")
    return build_registry(settings, model=model_snapshot(**snapshot)), settings


def test_health_is_honest_without_model_or_weights(tmp_path) -> None:
    registry, _settings = _registry(tmp_path)
    vlm = registry.get("vlm.gateway.frame_qa")
    detector = registry.get("detector.dfine.roaduser")
    assert vlm is not None and vlm.health == "unavailable"
    assert detector is not None and detector.health == "unavailable"
    assert vlm.quality.status == "unknown"
    assert detector.quality.status == "unknown"
    assert registry.get("retrieval.lexical.text").health == "ready"


def test_route_unavailable_capability_is_not_silently_substituted(tmp_path) -> None:
    registry, _settings = _registry(tmp_path)
    decision = registry.route(task="observe_frame", kind="vlm", modality="image")
    assert decision["selected"] == ""
    assert decision["failure_reason"] == "capability_unavailable"
    assert decision["candidates"]
    assert all(c["health"] == "unavailable" for c in decision["candidates"])


def test_route_records_candidates_and_versions(tmp_path) -> None:
    registry, _settings = _registry(tmp_path)
    decision = registry.route(task="search_text", kind="retrieval", modality="text")
    assert decision["selected"] == "retrieval.lexical.text"
    assert decision["candidates"]
    assert decision["versions"]
    db = Database(tmp_path / "route.db")
    record_routing(db, decision, tenant_id="t1", user_id="u1", run_id="run_1")
    rows = list_routing(db, "t1", "u1", run_id="run_1")
    assert len(rows) == 1
    assert rows[0]["selected"] == "retrieval.lexical.text"
    assert rows[0]["failure_reason"] == ""


def test_vision_requires_verified_profile(tmp_path) -> None:
    registry, _settings = _registry(tmp_path, configured=True, vision=True, vision_ok=False)
    assert registry.get("vlm.gateway.frame_qa").health == "unavailable"
    registry2, _settings2 = _registry(tmp_path, configured=True, vision=True, vision_ok=True,
                                     fast_model="vision-model")
    assert registry2.get("vlm.gateway.frame_qa").health == "ready"
    assert registry2.get("vlm.gateway.frame_qa").version == "vision-model"
