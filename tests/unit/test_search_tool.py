"""011 单元：检索工具区分不可用/无结果，并把命中落成可解析证据。"""

from __future__ import annotations

import pytest

from panoptes.agent import search_tools
from panoptes.evidence import store
from panoptes.platform.config import PlatformSettings
from panoptes.platform.db import Database
from panoptes.retrieval.errors import RetrievalError

pytestmark = pytest.mark.unit

HIT = {
    "record_id": 7, "content_type": "frame", "video_id": "v1", "task_id": "t1",
    "event_id": "", "t_start": 2.0, "t_end": 2.0,
    "title": "白色面包车", "snippet": "画面右侧有一辆白色面包车",
    "score": 0.91, "band": "strong", "basis": ["lexical"],
    "thumb_url": "/api/media/t1/frames/f1.jpg", "actions": [],
}


def _settings(tmp_path) -> PlatformSettings:
    return PlatformSettings(var_dir=tmp_path / "var", repo_root=tmp_path,
                            embedded_worker=False)


def test_unavailable_is_not_no_results(tmp_path, monkeypatch) -> None:
    settings = _settings(tmp_path)

    def boom(*args, **kwargs):
        raise RetrievalError("index_unavailable", 503, "index down")

    monkeypatch.setattr(search_tools.retrieval_service, "search", boom)
    result = search_tools.search(Database(tmp_path / "a.db"), settings,
                                 tenant_id="t1", user_id="u1", lang="zh", query="面包车")
    assert result["status"] == "unavailable"
    assert result["degraded_reason"] == "index_unavailable"
    assert result["no_hit_reason"] is None


def test_zero_hits_is_ok_with_reason(tmp_path, monkeypatch) -> None:
    settings = _settings(tmp_path)

    def empty(*args, **kwargs):
        return {"hits": [], "groups": [], "degraded": False,
                "spaces": [{"space": "lexical", "status": "ok"}],
                "no_hit_reason": "no_match"}

    monkeypatch.setattr(search_tools.retrieval_service, "search", empty)
    result = search_tools.search(Database(tmp_path / "b.db"), settings,
                                 tenant_id="t1", user_id="u1", lang="zh", query="不存在")
    assert result["status"] == "ok"
    assert result["no_hit_reason"] == "no_match"
    assert result["hits"] == []


def test_hits_become_resolvable_observations(tmp_path, monkeypatch) -> None:
    settings = _settings(tmp_path)
    db = Database(tmp_path / "c.db")

    def hit(*args, **kwargs):
        return {"hits": [HIT], "groups": [], "degraded": False,
                "spaces": [{"space": "lexical", "status": "ok"}],
                "no_hit_reason": None}

    monkeypatch.setattr(search_tools.retrieval_service, "search", hit)
    result = search_tools.search(db, settings, tenant_id="t1", user_id="u1",
                                 lang="zh", query="面包车")
    observations, citations = search_tools.persist_hits(
        db, result["hits"], tenant_id="t1", user_id="u1", run_id="run_1")
    assert len(observations) == 1
    assert observations[0].observation_id.startswith("obs_")
    resolved = store.validate_citations(db, "t1", "u1", citations)
    assert resolved[0].accessible is True
    # 重复检索不会重复写证据
    observations2, _ = search_tools.persist_hits(
        db, result["hits"], tenant_id="t1", user_id="u1", run_id="run_1")
    assert observations2[0].observation_id == observations[0].observation_id
    rows = db.query("SELECT observation_id FROM observations WHERE tenant_id = ?", ("t1",))
    assert len(rows) == 1


def test_scope_filters_are_forwarded(tmp_path, monkeypatch) -> None:
    settings = _settings(tmp_path)
    captured: dict = {}

    def capture(*args, **kwargs):
        captured["request"] = kwargs["request"]
        return {"hits": [], "groups": [], "degraded": False, "spaces": [],
                "no_hit_reason": "no_match"}

    monkeypatch.setattr(search_tools.retrieval_service, "search", capture)
    search_tools.search(
        Database(tmp_path / "d.db"), settings, tenant_id="t1", user_id="u1",
        lang="zh", query="白色面包车", modality="image", image_base64="aGVsbG8=",
        video_ids=["v1"], task_ids=["t1"], pack="traffic", top_k=5,
    )
    request = captured["request"]
    assert request.modality == "image"
    assert request.image_base64 == "aGVsbG8="
    assert request.filters.video_ids == ["v1"]
    assert request.filters.task_ids == ["t1"]
    assert request.filters.scenario_packs == ["traffic"]
    assert request.top_k == 5
