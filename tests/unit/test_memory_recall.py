"""T104/T105：跨视频记忆检索（四类、租户隔离、撤回过滤）与出处/撤回。"""

from __future__ import annotations

import pytest

from panoptes.agent import memory_provenance as prov
from panoptes.agent import memory_recall as recall_mod
from panoptes.platform.db import Database


@pytest.fixture()
def db(tmp_path) -> Database:
    db = Database(tmp_path / "memory.db")
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO memory_summaries (summary_id, tenant_id, user_id, video_id,"
            " task_id, kind, t_start, t_end, content_zh, content_en, evidence_ids_json,"
            " method_json, version, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            ("sum_1", "t1", "u1", "v1", "task_1", "timeline", 1.0, 2.0,
             "白衣人离开画面", "a person in white leaves", '["obs_1"]', "{}", "v1", "now"))
        cur.execute(
            "INSERT INTO negative_findings (finding_id, tenant_id, user_id, video_id,"
            " task_id, subject, t_start, t_end, method, coverage_json, index_version,"
            " reason, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            ("neg_1", "t1", "u1", "v1", "task_1", "白衣人", 0.0, 5.0, "gap_scan", "{}",
             "idx_1", "未发现返回", "now"))
        cur.execute(
            "INSERT INTO investigation_entities (entity_id, video_id, tenant_id, user_id,"
            " cls, first_t, track_json, appearance_json, merged_into, created_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?)",
            ("ent_1", "v1", "t1", "u1", "person", 1.0, "[]", '["white shirt"]', None, "now"))
        cur.execute(
            "INSERT INTO investigation_events (event_id, video_id, tenant_id, user_id,"
            " investigation_id, t_start, t_end, action, confidence, evidence_json, status,"
            " index_version, retracted_at, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            ("evt_1", "v1", "t1", "u1", "inv_1", 1.0, 2.0, "person leaves frame",
             "medium", "[]", "promoted", "idx_1", None, "now"))
    return db


def test_recall_returns_four_kinds_with_reasons(db: Database) -> None:
    timeline = recall_mod.recall(db, tenant_id="t1", user_id="u1", query="白衣人",
                                 kinds=["timeline", "negative"])
    assert timeline["available"] is True
    kinds = {item["kind"] for item in timeline["results"]}
    assert kinds == {"timeline", "negative"}
    assert all(item["reason_zh"] for item in timeline["results"])
    assert "不等于不存在" in timeline["note_zh"]

    entity = recall_mod.recall(db, tenant_id="t1", user_id="u1", query="white shirt")
    assert any(item["kind"] == "entity" for item in entity["results"])

    event = recall_mod.recall(db, tenant_id="t1", user_id="u1", query="leaves")
    assert any(item["kind"] == "event" for item in event["results"])
    assert event["semantic_used"] is False
    assert event["degraded"]["reason_code"] == "lexical_only"


def test_recall_is_tenant_and_user_isolated(db: Database) -> None:
    other = recall_mod.recall(db, tenant_id="t1", user_id="u2", query="白衣人")
    assert other["available"] is True and other["count"] == 0
    assert "不等于不存在" in other["note_zh"]


def test_empty_query_does_not_claim_no_memory(db: Database) -> None:
    result = recall_mod.recall(db, tenant_id="t1", user_id="u1", query="")
    assert result["available"] is True and result["count"] == 0
    assert result["reason_code"] == "empty_query"


def test_withdraw_filters_recall_and_is_idempotent(db: Database) -> None:
    before = recall_mod.recall(db, tenant_id="t1", user_id="u1", query="白衣人",
                               kinds=["timeline"])
    assert before["count"] == 1
    first = prov.withdraw(db, tenant_id="t1", user_id="u1", kind="timeline",
                          record_id="sum_1", reason="标注错误")
    assert first["withdrawn"] is True and first["already"] is False
    assert first["propagation"]["report_rerender_required"] is True
    after = recall_mod.recall(db, tenant_id="t1", user_id="u1", query="白衣人",
                              kinds=["timeline"])
    assert after["count"] == 0
    again = prov.withdraw(db, tenant_id="t1", user_id="u1", kind="timeline",
                          record_id="sum_1")
    assert again["withdrawn"] is False and again["already"] is True
    assert prov.is_withdrawn(db, tenant_id="t1", user_id="u1", kind="timeline",
                             record_id="sum_1") is True


def test_provenance_requires_run_evidence_version(db: Database) -> None:
    ok, reason = prov.validate_source({"run_id": "inv_1", "evidence_ids": ["obs_1"],
                                       "version": "v1"})
    assert ok is True and reason == ""
    for bad in ({}, {"run_id": "inv_1", "evidence_ids": [], "version": "v1"},
                {"run_id": "inv_1", "evidence_ids": ["obs_1"]}):
        ok, reason = prov.validate_source(bad)
        assert ok is False and reason
    with pytest.raises(ValueError):
        prov.withdraw(db, tenant_id="t1", user_id="u1", kind="bogus", record_id="x")


def test_semantic_rerank_used_when_embedder_available(db: Database) -> None:
    class _Embedder:
        def embed_texts(self, texts):
            # 维度固定 2；让 negative 记录排到前面。
            return [[1.0, 0.0], [0.0, 1.0], [0.0, 1.0], [0.5, 0.5]][:len(texts)]

    result = recall_mod.recall(db, tenant_id="t1", user_id="u1", query="白衣人",
                               kinds=["timeline", "negative"], embedder=_Embedder())
    assert result["semantic_used"] is True
    assert result["degraded"] is None
    assert all(item["reason_zh"] == "语义余弦重排" for item in result["results"])


def test_semantic_embedder_failure_degrades_not_crash(db: Database) -> None:
    class _Boom:
        def embed_texts(self, texts):
            raise RuntimeError("model down")

    result = recall_mod.recall(db, tenant_id="t1", user_id="u1", query="白衣人",
                               kinds=["timeline"], embedder=_Boom())
    assert result["semantic_used"] is False
    assert result["degraded"]["reason_code"] == "lexical_only"
