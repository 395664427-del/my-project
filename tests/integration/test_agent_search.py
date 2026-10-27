"""011 集成：A1 检索回答带引用与覆盖范围；不启动任务。"""

from __future__ import annotations

import pytest

from panoptes.agent import core, search_tools
from panoptes.platform import repo
from panoptes.platform.config import PlatformSettings
from panoptes.platform.db import Database

pytestmark = pytest.mark.integration

HIT = {
    "record_id": 7, "content_type": "frame", "video_id": "v1", "task_id": "t1",
    "event_id": "", "t_start": 2.0, "t_end": 2.0,
    "title": "白色面包车", "snippet": "画面右侧有一辆白色面包车",
    "score": 0.91, "band": "strong", "basis": ["lexical"],
    "thumb_url": "/api/media/t1/frames/f1.jpg", "actions": [],
}


def _platform(tmp_path):
    settings = PlatformSettings(var_dir=tmp_path / "var", repo_root=tmp_path,
                                embedded_worker=False)
    settings.agent_runtime = "off"
    db = Database(settings.db_path)
    repo.bootstrap_admin(db, username="jamespang", password="Nimei1234",
                         tenant_name="九问百目")
    user = repo.get_user_by_username(db, "jamespang")
    tenant = repo.get_tenant(db, user["tenant_id"])
    return settings, db, user, tenant


def test_a1_answer_has_citations_and_coverage(tmp_path, monkeypatch) -> None:
    settings, db, user, tenant = _platform(tmp_path)

    def hit(*args, **kwargs):
        return {"hits": [HIT], "groups": [], "degraded": False,
                "spaces": [{"space": "lexical", "status": "ok"}], "no_hit_reason": None}

    monkeypatch.setattr(search_tools.retrieval_service, "search", hit)
    result = core.handle_turn(
        db, settings, None, tenant_id=tenant["id"], user_id=user["id"],
        conversation_id="conv_test", text="找白色面包车", lang="zh",
        video_ids=["v1"],
    )
    assert result["ladder"]["level"] == "A1"
    assert result["task_id"] == ""
    answer = result["answer"]
    assert answer["citations"]
    assert answer["evidence_coverage"]["level"] == "A1"
    assert any("相似" in item for item in answer["limitations"])
    assert answer["citations"][0]["observation_id"].startswith("obs_")
    assert result["run"]["evidence_ids"]


def test_a1_unavailable_is_not_written_as_no_result(tmp_path, monkeypatch) -> None:
    settings, db, user, tenant = _platform(tmp_path)

    def down(*args, **kwargs):
        return {"hits": [], "groups": [], "degraded": True,
                "degraded_reason": "index_unavailable", "no_hit_reason": None,
                "spaces": []}

    monkeypatch.setattr(search_tools.retrieval_service, "search", down)
    result = core.handle_turn(
        db, settings, None, tenant_id=tenant["id"], user_id=user["id"],
        conversation_id="conv_test", text="找白色面包车", lang="zh",
        video_ids=["v1"],
    )
    text = result["answer"]["text"]["zh"]
    assert "不可用" in text
    assert "没有结果" in text
    assert result["status"] == "degraded"
    assert any(d["code"] == "index_unavailable" for d in result["degradations"])


def test_image_query_forwards_image_modality(tmp_path, monkeypatch) -> None:
    settings, db, user, tenant = _platform(tmp_path)
    captured = {}

    def capture(*args, **kwargs):
        captured["request"] = kwargs["request"]
        return {"hits": [], "groups": [], "degraded": False,
                "spaces": [{"space": "lexical", "status": "ok"}], "no_hit_reason": "no_match"}

    monkeypatch.setattr(search_tools.retrieval_service, "search", capture)
    result = core.handle_turn(
        db, settings, None, tenant_id=tenant["id"], user_id=user["id"],
        conversation_id="conv_img", text="找这个图里的白色面包车", lang="zh",
        image_base64="aGVsbG8=",
    )
    assert result["ladder"]["level"] == "A1"
    assert captured["request"].modality == "image"
    assert captured["request"].image_base64 == "aGVsbG8="


def test_video_query_forwards_asset_id(tmp_path, monkeypatch) -> None:
    settings, db, user, tenant = _platform(tmp_path)
    captured = {}

    def capture(*args, **kwargs):
        captured["request"] = kwargs["request"]
        return {"hits": [], "groups": [], "degraded": False,
                "spaces": [{"space": "visual", "status": "ok"}], "no_hit_reason": "no_match"}

    monkeypatch.setattr(search_tools.retrieval_service, "search", capture)
    search_tools.search(db, settings, tenant_id=tenant["id"], user_id=user["id"],
                        lang="zh", modality="video", asset_id="v1", top_k=5)
    assert captured["request"].modality == "video"
    assert captured["request"].asset_id == "v1"
