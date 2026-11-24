"""T056（055 US6 / FR-025/028）：记忆会话工具 + 跨源候选工具契约 + 撤回传播到融合结论。

三组断言：

1. ``memory_recall`` 会话工具（此前仅 GET API）：真实 index_version 代际门 fail-closed、
   ``not_withdrawn_sql`` 撤回过滤、租户+属主双收窄、记忆出处（哪次勘查/证据指针/版本）。
2. ``reid_compare`` 跨源会话工具：恒 ``candidate_only/identity_claim=False/calibrated=False``，
   缺向量进 skipped（不当"不像"），租户+属主双收窄（非属主源剔除）。
3. T055 撤回传播：``withdraw_and_propagate`` 按引用把区域融合结论标 stale，
   不改写历史审计；不同勘查/属主不受影响。

工具经 ``agent_runtime._make_tools`` 真实装配后调用（与线上同一注册路径）。
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from panoptes.agent import agent_runtime
from panoptes.evidence import memory as memory_mod
from panoptes.platform import memory_withdraw, repo
from panoptes.platform.config import PlatformSettings
from panoptes.platform.db import Database
from panoptes.retrieval import segment_repo

pytestmark = pytest.mark.contract

COVERAGE = {"scanned_ranges": [[0.0, 5.0]], "unscanned_ranges": [],
            "sampling": {"fps": 2.0}, "index_version": "idx_v1"}


def _db(tmp_path: Path, name: str) -> Database:
    """建库并落真实属主行（videos 外键要求 tenants/users 存在）。"""
    db = Database(tmp_path / f"{name}.db")
    with db.tx() as cur:
        for tid in ("t1", "t2"):
            cur.execute(
                "INSERT INTO tenants (id, name, created_at, default_lang, call_quota,"
                " calls_used, enabled) VALUES (?,?,?,?,0,0,1)",
                (tid, f"tenant_{tid}", "2026-11-16T00:00:00Z", "zh"))
        for uid, tid in (("u1", "t1"), ("u2", "t1"), ("u3", "t2")):
            cur.execute(
                "INSERT INTO users (id, tenant_id, username, display_name, password_hash,"
                " role, lang, enabled, created_at, token_epoch) VALUES (?,?,?,?,?,?,?,?,?,0)",
                (uid, tid, f"user_{uid}", f"user_{uid}", "x", "member", "zh", 1,
                 "2026-11-16T00:00:00Z"))
    return db


def _index(db: Database, video_id: str, generation: str, *, tenant_id: str = "t1",
           user_id: str = "u1", created_at: str = "2026-11-16T10:00:00Z") -> None:
    segment_repo.create_segments(
        db, tenant_id=tenant_id, user_id=user_id, video_id=video_id,
        segments=[{"segment_id": f"seg_{tenant_id}_{user_id}_{video_id}_{generation}",
                   "level": "segment", "t_start": 0.0, "t_end": 10.0,
                   "method": "free_segment_v1", "version": generation,
                   "created_at": created_at}])


def _event(db: Database, record_id: str, video_id: str, generation: str, *,
           tenant_id: str = "t1", user_id: str = "u1",
           investigation_id: str = "inv_source", action: str = "white van leaves") -> None:
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO investigation_events (event_id, video_id, tenant_id, user_id,"
            " investigation_id, t_start, t_end, action, confidence, evidence_json, status,"
            " index_version, retracted_at, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (record_id, video_id, tenant_id, user_id, investigation_id, 1.0, 2.0,
             action, "medium", "[]", "promoted", generation, None, "2026-11-16T10:00:00Z"))


def _negative(db: Database, record_id: str, video_id: str, *, tenant_id: str = "t1",
              user_id: str = "u1") -> dict:
    finding = memory_mod.make_record(
        tenant_id=tenant_id, user_id=user_id, kind="negative", video_id=video_id,
        summary_zh="白色面包车没有返回", summary_en="white van did not return",
        evidence_ids=["obs_1"], scope_time={"start_s": 0.0, "end_s": 5.0},
        coverage=COVERAGE, record_id=record_id)
    memory_mod.write_negative(db, finding)
    return finding


def _scope(db: Database, tmp_path: Path, *, tenant_id: str = "t1", user_id: str = "u1",
           video_id: str = "v1") -> agent_runtime._Scope:
    settings = SimpleNamespace(var_dir=str(tmp_path), repo_root=str(tmp_path),
                               agent_timeout_s=30, retrieval_enabled=True)
    return agent_runtime._Scope(
        db=db, settings=settings, tenant_id=tenant_id, user_id=user_id, lang="zh",
        context={"video_ids": [video_id], "video_id": video_id},
        conversation_id="conv_055_us6")


def _tools(scope, monkeypatch, *, run_id: str = "run_055_us6") -> dict:
    from panoptes.agent import scene_guard

    monkeypatch.setattr(scene_guard, "cached", lambda *a, **k: {"domain": "road_traffic"})
    return agent_runtime._make_tools(scope, run_id, resolved=None, model="",
                                     session_state=True)


def _invoke(tools: dict, name: str, **args) -> dict:
    return json.loads(asyncio.run(tools[name].invoke(args)))


def _video(db: Database, video_id: str, *, tenant_id: str = "t1", user_id: str = "u1") -> dict:
    return repo.create_video(db, tenant_id=tenant_id, user_id=user_id, name=f"{video_id}.mp4",
                             rel_path=f"uploads/{video_id}.mp4", size_bytes=1, probe={},
                             video_id=video_id)


# ---------------------------------------------------------------------------
# 1. memory_recall 会话工具
# ---------------------------------------------------------------------------

def test_memory_recall_tool_registered_with_spec(tmp_path: Path, monkeypatch) -> None:
    db = _db(tmp_path, "reg")
    _video(db, "v1")
    tools = _tools(_scope(db, tmp_path), monkeypatch)
    assert "memory_recall" in tools
    from panoptes.agent.harness.specs import TOOL_SPECS

    spec = TOOL_SPECS["memory_recall"]
    assert spec.cost == "zero_token" and spec.idempotent is True and spec.write is False
    assert spec.boundary  # 必须声明不能做什么


def test_memory_recall_tool_generation_gate_fail_closed(tmp_path: Path, monkeypatch) -> None:
    db = _db(tmp_path, "gen")
    _video(db, "v1")
    _index(db, "v1", "idx_v1")
    _event(db, "evt_old", "v1", "idx_v1")
    _event(db, "evt_new", "v1", "idx_v2")
    tools = _tools(_scope(db, tmp_path), monkeypatch)

    before = _invoke(tools, "memory_recall", query="white van", kinds=["event"], limit=20)
    assert before["available"] is True
    assert {r["record_id"] for r in before["results"]} == {"evt_old"}

    # 换编码器/重建索引 → 当前代际 idx_v2，旧代际 evt_old 必须被排除（fail-closed）。
    _index(db, "v1", "idx_v2", created_at="2026-11-16T11:00:00Z")
    after = _invoke(tools, "memory_recall", query="white van", kinds=["event"], limit=20)
    assert {r["record_id"] for r in after["results"]} == {"evt_new"}


def test_memory_recall_tool_readiness_label_is_not_a_generation(tmp_path: Path, monkeypatch) -> None:
    db = _db(tmp_path, "ready")
    _video(db, "v1")
    _index(db, "v1", "ready")
    _event(db, "evt_ready", "v1", "ready")
    tools = _tools(_scope(db, tmp_path), monkeypatch)
    out = _invoke(tools, "memory_recall", query="white van", kinds=["event"], limit=20)
    assert out["results"] == []


def test_memory_recall_tool_withdrawal_filter(tmp_path: Path, monkeypatch) -> None:
    db = _db(tmp_path, "wd")
    _video(db, "v1")
    _index(db, "v1", "idx_v1")
    finding = _negative(db, "nf_1", "v1")
    tools = _tools(_scope(db, tmp_path), monkeypatch)

    before = _invoke(tools, "memory_recall", query="白色面包车", kinds=["negative"], limit=20)
    assert {r["record_id"] for r in before["results"]} == {"nf_1"}

    memory_withdraw.withdraw_and_propagate(
        db, PlatformSettings(var_dir=tmp_path / "var", repo_root=tmp_path),
        tenant_id="t1", user_id="u1", kind="negative", record_id=finding["record_id"])
    after = _invoke(tools, "memory_recall", query="白色面包车", kinds=["negative"], limit=20)
    assert after["results"] == []
    assert "不等于不存在" in after["note_zh"]


def test_memory_recall_tool_double_narrowing_and_provenance(tmp_path: Path, monkeypatch) -> None:
    db = _db(tmp_path, "iso")
    _video(db, "v1")
    _video(db, "v2", user_id="u2")  # 同租户另一属主
    _index(db, "v1", "idx_v1")
    _index(db, "v2", "idx_v2", user_id="u2")
    _event(db, "evt_mine", "v1", "idx_v1", investigation_id="inv_mine")
    _event(db, "evt_theirs", "v2", "idx_v2", tenant_id="t1", user_id="u2",
           investigation_id="inv_theirs")
    tools = _tools(_scope(db, tmp_path), monkeypatch)

    out = _invoke(tools, "memory_recall", query="white van", kinds=["event"], limit=20)
    assert {r["record_id"] for r in out["results"]} == {"evt_mine"}
    mine = out["results"][0]
    # 记忆出处：哪次勘查 / 证据指针 / 版本。
    assert mine["investigation_id"] == "inv_mine"
    assert mine["record_id"] == "evt_mine"
    assert mine["evidence"]["index_version"] == "idx_v1"
    assert mine["candidate_only"] is True and mine["is_evidence"] is False

    # 显式指定非属主视频 → 不检索（同形拒绝），不泄露他人记忆。
    foreign = _invoke(tools, "memory_recall", query="white van", video_id="v2")
    assert foreign["available"] is False and foreign["results"] == []


# ---------------------------------------------------------------------------
# 2. reid_compare 跨源会话工具
# ---------------------------------------------------------------------------

def _appearances(v1: str, v2: str) -> list:
    return [
        {"video_id": v1, "camera_id": "camA", "track_id": "a1", "t_start": 10.0,
         "t_end": 12.0, "embedding": [1.0, 0.0, 0.0], "evidence": ["frame:a10"]},
        {"video_id": v2, "camera_id": "camB", "track_id": "b1", "t_start": 20.0,
         "t_end": 22.0, "embedding": [0.9, 0.1, 0.0], "evidence": ["frame:b20"]},
    ]


def test_reid_compare_cross_source_candidate_only(tmp_path: Path, monkeypatch) -> None:
    db = _db(tmp_path, "reid")
    _video(db, "v1")
    _video(db, "v2")
    tools = _tools(_scope(db, tmp_path), monkeypatch)
    assert "reid_compare" in tools

    out = _invoke(tools, "reid_compare", appearances=_appearances("v1", "v2"))
    assert out["mode"] == "cross_source"
    assert out["available"] is True
    assert out["candidate_only"] is True and out["identity_claim"] is False
    assert out["calibrated"] is False and out["requires_human_review"] is True
    assert out["count"] == 1
    cand = out["candidates"][0]
    assert cand["candidate_only"] is True and cand["identity_claim"] is False
    assert cand["calibrated"] is False and cand["score_kind"] == "cosine_similarity"
    assert out["declaration_zh"] and out["declaration_en"]


def test_reid_compare_missing_embedding_skipped_not_dissimilar(tmp_path: Path, monkeypatch) -> None:
    db = _db(tmp_path, "reid_missing")
    _video(db, "v1")
    _video(db, "v2")
    tools = _tools(_scope(db, tmp_path), monkeypatch)
    apps = _appearances("v1", "v2")
    apps[1]["embedding"] = None  # 缺向量
    out = _invoke(tools, "reid_compare", appearances=apps)
    assert out["candidate_only"] is True and out["identity_claim"] is False
    assert out["calibrated"] is False
    assert out["count"] == 0
    assert out["skipped"] and all(s["reason_code"] == "missing_embedding" for s in out["skipped"])


def test_reid_compare_double_narrowing_drops_foreign_source(tmp_path: Path, monkeypatch) -> None:
    db = _db(tmp_path, "reid_iso")
    _video(db, "v1")
    _video(db, "v2")
    # v_foreign 不建库 → 非属主/不存在，必须剔除。
    tools = _tools(_scope(db, tmp_path), monkeypatch)
    apps = _appearances("v1", "v_foreign")
    out = _invoke(tools, "reid_compare", appearances=apps)
    assert "v_foreign" in out["dropped_sources"]
    assert out["owned_sources"] == ["v1"]
    # 只剩一条属主外观 → 无法产生跨源候选，如实声明。
    assert out["count"] == 0
    assert out["candidate_only"] is True and out["identity_claim"] is False


def test_reid_compare_single_video_crop_mode_preserved(tmp_path: Path, monkeypatch) -> None:
    # 不传 appearances 时仍走既有单路裁片路径（缺轨迹 → crop_unavailable，不伪造）。
    db = _db(tmp_path, "reid_crop")
    _video(db, "v1")
    tools = _tools(_scope(db, tmp_path), monkeypatch)
    out = _invoke(tools, "reid_compare", subject_track_id="1", object_track_id="2",
                  start_s=0.0, end_s=2.0)
    assert out.get("mode") != "cross_source"
    assert out["candidate_only"] is True and out["identity_claim"] is False
    assert out["available"] is False
    assert out["error"] in {"crop_unavailable", "reid_provider_unavailable"}


# ---------------------------------------------------------------------------
# 3. T055 撤回传播到区域融合结论
# ---------------------------------------------------------------------------

def _fused(db: Database, *, investigation_id: str, ref_event: str,
           tenant_id: str = "t1", user_id: str = "u1") -> dict:
    return repo.create_fused_event(
        db, tenant_id=tenant_id, user_id=user_id, investigation_id=investigation_id,
        subject_key="white_van", subject_key_kind="track_local", event_type="intrusion",
        camera_ids=["camA", "camB"], name_zh="白色面包车闯入", name_en="white van intrusion",
        evidence_frames=[{"event_id": ref_event, "t": 1.0}],
        evidence_quotes=[f"引用 {ref_event}"])


def test_withdrawal_marks_referencing_fused_events_stale(tmp_path: Path) -> None:
    db = _db(tmp_path, "fused")
    _video(db, "v1")
    _index(db, "v1", "idx_v1")
    _event(db, "evt_target", "v1", "idx_v1", investigation_id="inv_A")
    hit = _fused(db, investigation_id="inv_A", ref_event="evt_target")
    clean = _fused(db, investigation_id="inv_B", ref_event="evt_other")

    out = memory_withdraw.withdraw_and_propagate(
        db, PlatformSettings(var_dir=tmp_path / "var", repo_root=tmp_path),
        tenant_id="t1", user_id="u1", kind="event", record_id="evt_target")

    assert out["propagation"]["fused_events_marked"] >= 1
    assert out["propagation"]["rerun_required"] is True
    hit_row = repo.get_fused_event(db, "t1", hit["fused_event_id"], "u1")
    clean_row = repo.get_fused_event(db, "t1", clean["fused_event_id"], "u1")
    assert hit_row["stale"] == 1
    assert clean_row["stale"] == 0  # 不同勘查、未引用 → 不受影响
    # 历史审计正文不被改写（仅 stale 标记 + version 递增）。
    assert hit_row["version"] > hit["version"]
    assert json.loads(hit_row["evidence_frames_json"])[0]["event_id"] == "evt_target"


def test_fused_propagation_is_owner_scoped_and_idempotent(tmp_path: Path) -> None:
    db = _db(tmp_path, "fused_iso")
    _video(db, "v1")
    _video(db, "v2", tenant_id="t2", user_id="u3")
    _index(db, "v1", "idx_v1")
    _index(db, "v2", "idx_v2", tenant_id="t2", user_id="u3")
    _event(db, "evt_mine", "v1", "idx_v1", investigation_id="inv_A")
    _event(db, "evt_theirs", "v2", "idx_v2", tenant_id="t2", user_id="u3",
           investigation_id="inv_A")
    mine = _fused(db, investigation_id="inv_A", ref_event="evt_mine")
    theirs = _fused(db, investigation_id="inv_A", ref_event="evt_theirs",
                    tenant_id="t2", user_id="u3")
    cfg = PlatformSettings(var_dir=tmp_path / "var", repo_root=tmp_path)

    first = memory_withdraw.withdraw_and_propagate(
        db, cfg, tenant_id="t1", user_id="u1", kind="event", record_id="evt_mine")
    assert first["propagation"]["fused_events_marked"] >= 1
    assert repo.get_fused_event(db, "t1", mine["fused_event_id"], "u1")["stale"] == 1
    # 跨租户同形勘查不受影响。
    assert repo.get_fused_event(db, "t2", theirs["fused_event_id"], "u3")["stale"] == 0

    second = memory_withdraw.withdraw_and_propagate(
        db, cfg, tenant_id="t1", user_id="u1", kind="event", record_id="evt_mine")
    assert second["already"] is True
    # 幂等：已 stale 的不再重复计数。
    assert second["propagation"]["fused_events_marked"] == 0


def test_mark_fused_events_no_reference_no_mark(tmp_path: Path) -> None:
    db = _db(tmp_path, "fused_none")
    _video(db, "v1")
    fused = _fused(db, investigation_id="inv_A", ref_event="evt_unrelated")
    out = memory_withdraw.mark_fused_events_for_record(
        db, tenant_id="t1", user_id="u1", record_id="evt_missing", kind="event")
    assert out["fused_events_marked"] == 0
    assert repo.get_fused_event(db, "t1", fused["fused_event_id"], "u1")["stale"] == 0
