"""043 T092: exact EvidenceUnit reuse through DB, Session and core ReAct."""
from __future__ import annotations

import copy
from pathlib import Path
from types import SimpleNamespace

import pytest

from panoptes.agent import core
from panoptes.agent.assistant import Reply
from panoptes.agent.harness import HarnessResult
from panoptes.agent.loop import evidence_units
from panoptes.agent.session.service import SessionTurnResult
from panoptes.agent.session.reuse import (
    FINGERPRINT_ITEMS,
    evaluate_unit,
    reuse_evidence_unit,
    reuse_or_recompute,
)
from panoptes.platform import repo
from panoptes.platform.config import PlatformSettings
from panoptes.platform.db import Database

pytestmark = pytest.mark.unit

QUESTION = "第 0 到 4 秒有几个对象？"
POLICY = "policy/session-core@1"
BASE = {
    "source_id": "v_test",
    "content_hash": "a" * 64,
    "timebase_version": "decoded-pts@1",
    "index_version": "generation-7",
    "criteria_version": "criteria@2",
    "model_profile_id": "vision@3",
    "tool_versions": {"scan": "scan@4", "semantic": "semantic@2"},
    "prompt_version": "prompt@5",
}


def _unit(**changes) -> dict:
    fingerprint = (
        copy.deepcopy(changes.pop("fingerprint"))
        if "fingerprint" in changes else copy.deepcopy(BASE)
    )
    params = dict(
        unit_id="eu_t092_exact",
        question=QUESTION,
        lang="zh",
        t_start=0.0,
        t_end=4.0,
        parent_segment_id="seg_t092",
        method="agent_loop",
        valid=True,
        reason="",
        status="match",
        evidence_frames=[{"t": 1.0, "ref": "frame-artifact-1"}],
        answer_zh="两个对象",
        answer_en="two objects",
        answer_kind="count",
        investigation_id="inv_t092",
        evidence_ids=["obs_t092"],
        fingerprint=fingerprint,
        acceptance_policy_ref=POLICY,
        approval_status="approved",
    )
    params.update(changes)
    return evidence_units.build_unit(**params)


def _callbacks(calls: list):
    def media():
        calls.append("media")
        return {"frames": 1}

    def model(fresh_media):
        calls.append(("model", fresh_media))
        return "fresh answer"

    return media, model


def _withdraw(db: Database, unit_id: str) -> None:
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO memory_withdrawals (withdrawal_id, tenant_id, user_id,"
            " record_kind, record_id, reason, withdrawn_at) VALUES (?,?,?,?,?,?,?)",
            ("wdr_t092", "t1", "u1", "evidence_unit", unit_id,
             "review withdrawal", "2026-11-16T12:00:00Z"),
        )


def test_exact_db_match_skips_media_and_model_on_repeated_calls_with_zero_cost(tmp_path) -> None:
    db = Database(tmp_path / "exact.db")
    evidence_units.store(db, _unit(), tenant_id="t1", user_id="u1", video_id="v_test")
    calls = []
    media, model = _callbacks(calls)
    kwargs = dict(
        db=db,
        tenant_id="t1",
        user_id="u1",
        video_id="v_test",
        question=QUESTION,
        fingerprint=BASE,
        method="agent_loop",
        t_start=0.0,
        t_end=4.0,
        acceptance_policy_ref=POLICY,
        media=media,
        model=model,
    )

    first = reuse_evidence_unit(**kwargs)
    second = reuse_evidence_unit(**kwargs)

    assert first.status == second.status == "match"
    assert first.value == second.value == {
        "zh": "两个对象", "en": "two objects", "kind": "count",
    }
    assert calls == []
    assert first.media_recomputed is second.media_recomputed is False
    assert first.model_recomputed is second.model_recomputed is False
    for result in (first, second):
        assert result.unknown_cost["usage"]["model_calls"] == 0
        assert result.unknown_cost["usage"]["input_tokens"] == 0
        assert result.unknown_cost["usage"]["output_tokens"] == 0
        assert result.unknown_cost["usage"]["decoded_frames"] == 0
        assert result.unknown_cost["usage"]["cpu_s"] is None
        assert "cpu_s" in result.unknown_cost["unknown_dimensions"]

    hit = evidence_units.lookup(
        db,
        tenant_id="t1",
        user_id="u1",
        video_id="v_test",
        question=QUESTION,
        fingerprint=BASE,
        method="agent_loop",
        t_start=0.0,
        t_end=4.0,
        acceptance_policy_ref=POLICY,
    )
    assert hit is not None and hit["status"] == "match"


@pytest.mark.parametrize(
    ("field", "new_value"),
    [
        ("content_hash", "b" * 64),
        ("timebase_version", "decoded-pts@2"),
        ("index_version", "generation-8"),
        ("criteria_version", "criteria@3"),
        ("model_profile_id", "vision@4"),
        ("tool_versions", {"scan": "scan@5", "semantic": "semantic@2"}),
        ("prompt_version", "prompt@6"),
    ],
)
def test_each_fingerprint_change_fully_reacquires_and_preserves_unknown_usage(
    field: str,
    new_value,
) -> None:
    assert field in FINGERPRINT_ITEMS
    current = {**BASE, field: new_value}
    calls = []
    media, model = _callbacks(calls)

    result = reuse_or_recompute(
        _unit(), current,
        method="agent_loop", t_start=0.0, t_end=4.0,
        acceptance_policy_ref=POLICY, media=media, model=model,
    )

    assert result.status == "stale"
    assert result.changed_items == (field,)
    assert result.value == "fresh answer"
    assert calls == ["media", ("model", {"frames": 1})]
    assert result.media_recomputed is True and result.model_recomputed is True
    assert result.cost_status == "reacquired_cost_unknown"
    assert set(result.unknown_cost["usage"].values()) == {None}
    assert set(result.unknown_cost["unknown_dimensions"]) == set(
        result.unknown_cost["usage"]
    )


@pytest.mark.parametrize(
    ("unit_changes", "query_changes", "expected"),
    [
        ({"t_start": 0.0, "t_end": 4.0}, {"t_start": 2.0, "t_end": 6.0}, "mismatch"),
        ({"method": "ocr"}, {}, "mismatch"),
        ({}, {"method": "ocr"}, "mismatch"),
        ({}, {"acceptance_policy_ref": "policy/other@2"}, "stale"),
        ({"acceptance_policy_ref": "policy/other@1"}, {}, "stale"),
        ({"approval_status": "pending_review"}, {}, "stale"),
        ({"approval_status": None}, {}, "stale"),
        ({"status": "stale"}, {}, "stale"),
        ({"fingerprint": {}}, {}, "stale"),
    ],
)
def test_scope_policy_approval_stale_and_legacy_records_never_reuse(
    unit_changes: dict,
    query_changes: dict,
    expected: str,
) -> None:
    calls = []
    media, model = _callbacks(calls)
    query = dict(
        method="agent_loop", t_start=0.0, t_end=4.0,
        acceptance_policy_ref=POLICY, media=media, model=model,
    )
    query.update(query_changes)

    result = reuse_or_recompute(_unit(**unit_changes), BASE, **query)

    assert result.status == expected
    assert result.value == "fresh answer"
    assert calls == ["media", ("model", {"frames": 1})]


def test_db_withdrawn_projection_is_also_fail_closed(tmp_path) -> None:
    db = Database(tmp_path / "withdrawn-projection.db")
    unit = _unit(withdrawn=True)
    evidence_units.store(db, unit, tenant_id="t1", user_id="u1", video_id="v_test")

    hit = evidence_units.lookup(
        db,
        tenant_id="t1", user_id="u1", video_id="v_test", question=QUESTION,
        fingerprint=BASE, method="agent_loop", t_start=0.0, t_end=4.0,
        acceptance_policy_ref=POLICY,
    )

    assert hit is not None and hit["status"] == "stale"
    assert hit["reason"] == "evidence_unit_withdrawn"


def test_db_and_in_memory_reuse_share_the_same_withdrawal_predicate(tmp_path) -> None:
    db = Database(tmp_path / "withdrawn.db")
    unit = _unit()
    evidence_units.store(db, unit, tenant_id="t1", user_id="u1", video_id="v_test")
    _withdraw(db, unit["unit_id"])

    hit = evidence_units.lookup(
        db,
        tenant_id="t1", user_id="u1", video_id="v_test", question=QUESTION,
        fingerprint=BASE, method="agent_loop", t_start=0.0, t_end=4.0,
        acceptance_policy_ref=POLICY,
    )
    assert hit is None or hit["status"] != "match"

    calls = []
    media, model = _callbacks(calls)
    result = reuse_evidence_unit(
        db=db,
        tenant_id="t1", user_id="u1", video_id="v_test", question=QUESTION,
        fingerprint=BASE, method="agent_loop", t_start=0.0, t_end=4.0,
        acceptance_policy_ref=POLICY, media=media, model=model,
    )
    assert result.reused is False
    assert calls == ["media", ("model", {"frames": 1})]

    in_memory_calls = []
    media, model = _callbacks(in_memory_calls)
    in_memory = reuse_or_recompute(
        unit,
        BASE,
        method="agent_loop", t_start=0.0, t_end=4.0,
        acceptance_policy_ref=POLICY,
        withdrawn=[{
            "record_kind": "evidence_unit",
            "record_id": unit["unit_id"],
            "withdrawn_at": "2026-11-16T12:00:00Z",
        }],
        media=media,
        model=model,
    )
    assert in_memory.status == "stale"
    assert in_memory.reason_code == "evidence_unit_withdrawn"
    assert in_memory_calls == ["media", ("model", {"frames": 1})]


def test_pure_decision_rejects_legacy_missing_fingerprint_as_read_only() -> None:
    legacy = _unit(fingerprint={})
    decision = evaluate_unit(
        legacy,
        BASE,
        method="agent_loop",
        t_start=0.0,
        t_end=4.0,
        acceptance_policy_ref=POLICY,
    )
    assert decision.status == "stale"
    assert decision.reusable is False
    assert decision.unit is not None
    assert decision.unit["answer"]["zh"] == "两个对象"


def test_db_legacy_missing_fingerprint_is_rejected_without_mutation(tmp_path) -> None:
    db = Database(tmp_path / "legacy-read-only.db")
    legacy = _unit(fingerprint={})
    evidence_units.store(db, legacy, tenant_id="t1", user_id="u1", video_id="v_test")

    hit = evidence_units.lookup(
        db,
        tenant_id="t1", user_id="u1", video_id="v_test", question=QUESTION,
        fingerprint=BASE, method="agent_loop", t_start=0.0, t_end=4.0,
        acceptance_policy_ref=POLICY,
    )

    assert hit is not None and hit["status"] == "stale"
    assert hit["reason"] == "fingerprint_incomplete"
    row = db.one(
        "SELECT status, validity_json FROM evidence_units WHERE unit_id = ?",
        (legacy["unit_id"],),
    )
    assert row["status"] == "match"
    assert row["validity_json"] == '{"valid": true, "reason": ""}'


def _core_platform(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    settings = PlatformSettings(
        var_dir=tmp_path / "var",
        repo_root=tmp_path,
        embedded_worker=False,
        agent_runtime="off",
    )
    db = Database(settings.db_path)
    repo.bootstrap_admin(
        db, username="t092-admin", password="test-only-password", tenant_name="T092"
    )
    user = repo.get_user_by_username(db, "t092-admin")
    video = repo.create_video(
        db,
        tenant_id=user["tenant_id"],
        user_id=user["id"],
        name="t092.mp4",
        rel_path="uploads/t092.mp4",
        size_bytes=1024,
        sha256="a" * 64,
        probe={"duration_s": 4.0, "fps": 24, "width": 1280, "height": 720, "n_frames": 96},
    )
    resolved = SimpleNamespace(
        configured=True, vision=True, vision_ok=True,
        fast_model="fake-model", strong_model="fake-model", source="test",
        base_url="http://127.0.0.1:9/v1", api_key="test-key",
    )
    monkeypatch.setattr(core, "_resolve_model", lambda *args, **kwargs: (resolved, ""))
    monkeypatch.setattr(core, "_assistant_prompt_version", lambda: "test-prompt@1")
    return settings, db, video


def _seed_core_unit(db: Database, video: dict, **changes) -> dict:
    fingerprint = {
        "source_id": video["id"],
        "content_hash": video["sha256"],
        "timebase_version": "legacy-unverified:4.000@24.000",
        "index_version": "none",
        "criteria_version": "1",
        "model_profile_id": "fake-model",
        "tool_versions": {"session.react": "1.0.0"},
        "prompt_version": "test-prompt@1",
    }
    params = dict(
        unit_id="eu_core_t092",
        question=QUESTION,
        t_start=0.0,
        t_end=4.0,
        fingerprint=fingerprint,
        acceptance_policy_ref=POLICY,
        approval_status="approved",
        investigation_id="inv_core_seed",
        evidence_ids=["obs_core_seed"],
    )
    params.update(changes)
    unit = _unit(**params)
    evidence_units.store(
        db, unit, tenant_id=video["tenant_id"], user_id=video["user_id"],
        video_id=video["id"],
    )
    return unit


def _session_runner(double):
    """T170：把 Reply 形态的替身适配成新的 session runner 契约。

    生产执行器现在是 SessionRuntimeAdapter：core 从 runner 返回值的 ``harness``
    投影用户可见答案，从 ``working_set`` 投影 typed 证据与覆盖率。测试替身必须
    遵守同一条契约，否则它证明的是一条已经不存在的执行路径。
    """

    def run(context):
        reply = double()
        working_set = context.working_set
        legacy = dict(getattr(reply, "working_set", {}) or {})
        if legacy.get("coverage_cube"):
            cube = dict(working_set.coverage_cube or {})
            previous_revision = int(cube.get("revision") or 0)
            cube.update(legacy["coverage_cube"])
            # 快照合并要求覆盖立方体的代际严格递增（宪法：同一事实只前进不回退）。
            cube["revision"] = previous_revision + 1
            working_set = working_set.next_revision(
                trace_cursor=working_set.trace_cursor,
                as_of=working_set.as_of,
                new_working_set_id=f"wrk_reuse_test_r{working_set.revision + 1}",
                coverage_cube=cube,
            )
        harness = HarnessResult(
            ok=reply.ok, text=reply.text, reason=reply.reason, error=reply.error,
            engine_path=reply.engine or "openjiuwen.ReActAgent",
            tool_trace=list(reply.tool_trace or []),
            run_id=context.run_id,
            usage={"input_tokens": 1, "output_tokens": 1},
        )
        return SessionTurnResult(working_set=working_set, harness=harness)

    return run


def _core_turn(settings, db: Database, video: dict, executor, run_id: str) -> dict:
    return core.handle_turn(
        db,
        settings,
        None,
        tenant_id=video["tenant_id"],
        user_id=video["user_id"],
        conversation_id="conversation_t092",
        text=QUESTION,
        lang="zh",
        video_ids=[video["id"]],
        run_id=run_id,
        session_turn_runner=_session_runner(executor),
        session_tools=(),
    )


def test_core_repeated_match_never_enters_react_and_reports_zero_new_cost(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings, db, video = _core_platform(tmp_path, monkeypatch)
    unit = _seed_core_unit(db, video)
    calls = []

    def forbidden_react(**_kwargs):
        calls.append("react")
        return Reply(ok=True, text="must not run", engine="openjiuwen.ReActAgent")

    first = _core_turn(settings, db, video, forbidden_react, "run_t092_match_1")
    second = _core_turn(settings, db, video, forbidden_react, "run_t092_match_2")

    assert calls == [], first["answer"].get("evidence_reuse")
    for result in (first, second):
        reuse = result["answer"]["evidence_reuse"]
        assert reuse["unit_id"] == unit["unit_id"]
        assert reuse["status"] == "match"
        assert reuse["media_recomputed"] is False
        assert reuse["model_recomputed"] is False
        assert result["run"]["cost"]["calls"] == 0
        assert result["run"]["cost"]["input_tokens"] == 0
        assert result["run"]["cost"]["output_tokens"] == 0


def test_core_first_react_write_is_reused_by_the_next_identical_turn(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings, db, video = _core_platform(tmp_path, monkeypatch)
    calls = []
    citation = {
        "citation_id": "cit_core_live",
        "observation_id": "obs_core_live",
        "accessible": True,
        "locator": {"time": 1.0, "ref": "frame-core-live"},
    }
    observation = {
        "evidence": {"kind": "observation", "id": "obs_core_live"},
        "observation_type": "visual",
        "source_id": video["id"],
        "content_hash": "sha256:" + "a" * 64,
        "validity": "valid",
        "semantic_status": "succeeded",
        "typed_payload": {"citations": [citation]},
        "artifact_refs": [],
    }

    def same_react(**_kwargs):
        calls.append("react")
        return Reply(
            ok=True,
            text="fresh answer to be remembered",
            engine="openjiuwen.ReActAgent",
            working_set={"coverage_cube": {"source_observations": {
                "cov_core_live": observation,
            }}},
        )

    first = _core_turn(settings, db, video, same_react, "run_t092_live_write")
    second = _core_turn(settings, db, video, same_react, "run_t092_live_reuse")

    assert calls == ["react"]
    assert first["answer"]["evidence_unit_id"].startswith("eu_")
    assert first["run"]["cost"]["calls"] == 1
    assert second["answer"]["evidence_reuse"]["status"] == "match"
    assert second["answer"]["evidence_reuse"]["media_recomputed"] is False
    assert second["answer"]["evidence_reuse"]["model_recomputed"] is False
    assert second["answer"]["text"]["zh"].startswith("fresh answer to be remembered")
    assert second["answer"]["text"]["zh"] == second["answer"]["text"]["en"]
    assert second["answer"]["text"]["zh"].count("未看/未细看区间") == 1
    assert second["run"]["cost"]["calls"] == 0
    assert db.one("SELECT COUNT(*) AS n FROM evidence_units")["n"] == 1


def test_core_stale_unit_calls_the_same_react_instead_of_a_direct_executor(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings, db, video = _core_platform(tmp_path, monkeypatch)
    _seed_core_unit(db, video, fingerprint={})
    calls = []

    def same_react(**_kwargs):
        calls.append("react")
        return Reply(ok=True, text="fresh from the same ReAct", engine="openjiuwen.ReActAgent")

    monkeypatch.setattr(core, "_vision_observations", lambda *args, **kwargs: (_ for _ in ()).throw(
        AssertionError("a second direct vision executor was called")
    ))
    result = _core_turn(settings, db, video, same_react, "run_t092_stale")

    assert calls == ["react"]
    assert result["answer"]["evidence_reuse"]["status"] == "stale"
    assert result["answer"]["text"]["zh"].startswith("fresh from the same ReAct")
