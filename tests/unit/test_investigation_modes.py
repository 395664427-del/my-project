"""P0-5（T093）聊天层三态 + T097 账本接续与指纹。

只测**机制**：模式映射、失败是否被静默回退、指纹是否允许接续。
不测真实模型效果——那需要网关回归，见 `specs/033-*/validation.md`。
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from panoptes.agent import core
from panoptes.agent.loop import fingerprint as fp
from panoptes.agent.loop import store as inv_store
from panoptes.agent.loop.state import InvestigationState
from panoptes.platform import agent_api
from panoptes.platform.config import PlatformSettings
from panoptes.platform.db import Database


def _p() -> SimpleNamespace:
    return SimpleNamespace(tenant_id="t1", user_id="u1")


def _intent() -> SimpleNamespace:
    return SimpleNamespace(slots=SimpleNamespace(
        video_ids=["v1"], task_id="", scope="video", time_range=None,
        camera_id="", site_id="", targets=[], query=""))


# ---------------------------------------------------------------------------
# 三态开关
# ---------------------------------------------------------------------------

def test_mode_legacy_by_default(monkeypatch) -> None:
    monkeypatch.delenv("PANOPTES_INVESTIGATION_MODE", raising=False)
    monkeypatch.delenv("PANOPTES_INVESTIGATION_DEFAULT", raising=False)
    assert PlatformSettings().investigation_mode == "legacy"


def test_boolean_flag_maps_to_shadow_not_investigation_only(monkeypatch) -> None:
    # 旧 true 的语义是"内核先试、失败回退"——必须映射到 shadow；映射成
    # investigation_only 会在升级瞬间把回退能力关掉。
    monkeypatch.delenv("PANOPTES_INVESTIGATION_MODE", raising=False)
    monkeypatch.setenv("PANOPTES_INVESTIGATION_DEFAULT", "1")
    assert PlatformSettings().investigation_mode == "shadow"


def test_mode_env_wins_and_invalid_falls_back(monkeypatch) -> None:
    monkeypatch.setenv("PANOPTES_INVESTIGATION_DEFAULT", "1")
    monkeypatch.setenv("PANOPTES_INVESTIGATION_MODE", "investigation_only")
    assert PlatformSettings().investigation_mode == "investigation_only"
    monkeypatch.setenv("PANOPTES_INVESTIGATION_MODE", "bogus")
    assert PlatformSettings().investigation_mode == "shadow"


def test_shadow_sample_is_stable_and_bounded() -> None:
    first = agent_api._shadow_sample("c1", "看看第 3 秒")
    assert first == agent_api._shadow_sample("c1", "看看第 3 秒")
    assert 0.0 <= first <= 1.0
    assert first != agent_api._shadow_sample("c2", "看看第 3 秒")


# ---------------------------------------------------------------------------
# T093：失败时 shadow 可回退、investigation_only 必须显式降级
# ---------------------------------------------------------------------------

def test_shadow_failure_returns_none_with_reason(monkeypatch) -> None:
    monkeypatch.setattr("panoptes.platform.repo.get_video", lambda *a, **k: None)
    trace: dict = {}
    reply = agent_api._investigation_reply(
        None, PlatformSettings(), None, p=_p(), video_id="v1", text="看看第 3 秒",
        lang="zh", conversation_id="c1", mode="shadow", trace=trace)
    assert reply is None                      # 允许回退旧路径
    assert trace["reason_code"] == "media_missing"
    assert trace["actual_engine"] == "legacy"  # 如实写"最终走的是旧路径"


def test_investigation_only_failure_is_explicit_degraded(monkeypatch) -> None:
    monkeypatch.setattr("panoptes.platform.repo.get_video", lambda *a, **k: None)
    trace: dict = {}
    reply = agent_api._investigation_reply(
        None, PlatformSettings(), None, p=_p(), video_id="v1", text="看看第 3 秒",
        lang="zh", conversation_id="c1", mode="investigation_only", trace=trace)
    assert reply is not None
    assert reply.ok is False
    assert reply.engine == "panoptes.InvestigationLoop"
    assert reply.reason == "media_missing"
    assert "没有完成取证" in reply.text       # 不是"没有异常"
    assert reply.plan["actual_engine"] == "investigation_degraded"
    assert trace["actual_engine"] == "investigation_degraded"


def test_observe_route_accepts_both_engines() -> None:
    for engine in ("openjiuwen.ReActAgent", "panoptes.InvestigationLoop"):
        reply = SimpleNamespace(ok=True, engine=engine, text="看到一人")
        assert core._observe_reply_route(reply, investigation_only=False) == "accept"


def test_observe_route_never_falls_back_in_investigation_only() -> None:
    reply = SimpleNamespace(ok=False, engine="panoptes.InvestigationLoop",
                            text="本次没有完成取证", reason="internal_error")
    # 这是"禁静默回退"的机械断言：同样的失败，在 shadow 允许回退，在
    # investigation_only 必须显式降级。
    assert core._observe_reply_route(reply, investigation_only=True) == "investigation_degraded"
    assert core._observe_reply_route(reply, investigation_only=False) == "legacy_fallback"


def test_observe_route_rejects_unregistered_engine() -> None:
    reply = SimpleNamespace(ok=True, engine="someone.else", text="看到一人")
    assert core._observe_reply_route(reply, investigation_only=True) == "legacy_fallback"


def test_core_accepts_investigation_engine_answer() -> None:
    reply = SimpleNamespace(
        ok=True, text="第 3 秒有一人经过。", engine="panoptes.InvestigationLoop",
        model="m", reason="", input_tokens=12, output_tokens=0, latency_ms=9.0,
        tool_trace=[{"tool": "focus", "summary": "focus 2.0-3.0s 4 frames", "ok": True}],
        meta=lambda: {"engine": "panoptes.InvestigationLoop"},
    )
    answer, cost, steps, meta = core._a2_answer_from_react(reply, intent=_intent(), lang="zh")
    assert answer["engine"] == "panoptes.InvestigationLoop"
    assert answer["text"]["zh"] == "第 3 秒有一人经过。"
    assert "勘查内核" in " ".join(answer["limitations"])
    assert steps[0]["status"] == "succeeded"
    assert cost["calls"] == 2
    assert meta["engine"] == "panoptes.InvestigationLoop"


def test_core_degraded_answer_does_not_claim_absence() -> None:
    reply = SimpleNamespace(
        ok=False, text="勘查内核执行异常，本次没有完成取证（不是“没有异常”）。",
        engine="panoptes.InvestigationLoop", model="m", reason="internal_error",
        input_tokens=0, output_tokens=0, latency_ms=0.0, tool_trace=[],
        meta=lambda: {"engine": "panoptes.InvestigationLoop"},
    )
    answer, _cost, steps, _meta = core._a2_answer_from_react(
        reply, intent=_intent(), lang="zh", degraded=True)
    joined = " ".join(answer["limitations"])
    assert "没有完成取证" in joined
    assert "internal_error" in joined
    assert steps[0]["status"] == "failed"
    assert "没有异常" in answer["text"]["zh"]  # 明说是"没有完成"，不是"没有异常"


# ---------------------------------------------------------------------------
# T097：指纹判定与账本接续
# ---------------------------------------------------------------------------

def _video() -> dict:
    return {"id": "v1", "duration_s": 42.0, "fps": 25.0, "sha256": "01" * 32}


def _cur(**over) -> dict:
    base = fp.build(video=_video(), has_index=True, model="fast@1",
                    index_generation="gen_test_v1", timebase_version="pts-v1")
    base.update(over)
    return base


def test_fingerprint_match_and_content_change() -> None:
    same = fp.compare(_cur(), _cur())
    assert same["ok"] is True and same["reason_code"] == "match"

    changed = fp.compare(_cur(), _cur(content_sha256="other"))
    assert changed["ok"] is False
    assert changed["reason_code"] == "content_changed"
    assert changed["invalidated"] == ["content"]

    assert fp.compare(None, _cur())["reason_code"] == "no_fingerprint"


def test_fingerprint_index_change_invalidates_and_model_change_also_stales() -> None:
    index = fp.compare(_cur(), _cur(index="missing"))
    assert index["ok"] is False
    assert "index" in index["invalidated"]

    model = fp.compare(_cur(), _cur(model="fast@2"))
    assert model["ok"] is False
    assert model["invalidated"] == ["model"]
    assert model["reason_code"].startswith("invalidated:")


def test_fingerprint_missing_content_hash_is_degraded_not_match() -> None:
    cur = _cur(content_sha256="")
    result = fp.compare(_cur(), cur)
    assert result["ok"] is False
    assert result["reason_code"] == "content_changed"
    assert "content" in result["invalidated"]


@pytest.fixture()
def db(tmp_path) -> Database:
    return Database(tmp_path / "t097.db")


def _state(question: str = "第 3 秒发生了什么") -> InvestigationState:
    return InvestigationState.new(question=question, lang="zh", video_id="v1",
                                  duration_s=42.0, fps_measured=25.0)


def test_conversation_id_column_and_resume(db: Database) -> None:
    state = _state().evolve(
        scope={**_state()["scope"], "conversation_id": "c1"},
        fingerprint=_cur(),
        coverage={"inspected_s": 4.0},
        observations=[{"op": "focus", "span": {"t_start": 2.0, "t_end": 3.0}}],
    )
    inv_store.save(db, state, tenant_id="t1", user_id="u1", conversation_id="c1")

    loaded = inv_store.load_latest(db, tenant_id="t1", user_id="u1",
                                   video_id="v1", conversation_id="c1")
    assert loaded is not None
    assert loaded.investigation_id == state.investigation_id
    assert loaded.raw["coverage"] == {"inspected_s": 4.0}
    # 空会话 / 别的会话不得拿到这份账本（否则同视频的两个会话串味）。
    assert inv_store.load_latest(db, tenant_id="t1", user_id="u1",
                                 video_id="v1", conversation_id="") is None
    assert inv_store.load_latest(db, tenant_id="t1", user_id="u1",
                                 video_id="v1", conversation_id="c2") is None
    assert inv_store.load_latest(db, tenant_id="t2", user_id="u1",
                                 video_id="v1", conversation_id="c1") is None


def test_projection_carries_products_but_not_steps() -> None:
    prev = _state().evolve(
        fingerprint=_cur(), coverage={"inspected_s": 4.0},
        observations=[{"op": "focus"}], findings=[{"finding_id": "f1"}],
        falsified=[{"hypothesis": "h1"}],
        steps=[{"step_seq": 1}, {"step_seq": 2}],
    )
    proj = agent_api._project_inherited(
        prev, question="它往哪走了", lang="zh", video=_video(),
        settings=PlatformSettings(), conversation_id="c1")
    assert proj.raw["question"]["text"] == "它往哪走了"
    assert proj.raw["coverage"] == {"inspected_s": 4.0}
    assert proj.raw["observations"] == [{"op": "focus"}]
    assert proj.raw["findings"] == [{"finding_id": "f1"}]
    assert proj.raw["falsified"] == [{"hypothesis": "h1"}]
    assert proj.raw["fingerprint"] == _cur()
    assert proj.raw["inherited_from"] == prev.investigation_id
    assert proj.raw["steps"] == []            # 不带推理链
    assert proj.investigation_id != prev.investigation_id


def test_t178_shadow_mode_executes_without_capability_gap_and_records_comparison(monkeypatch) -> None:
    """T178：shadow 模式不得因缺 offline_replay/session_delegate 永久抛 LegacyLoopCapabilityGap，
    且必须生成 applied=False 的真实对照记录。
    """
    from panoptes.agent.loop import service as loop_service
    from panoptes.agent.session import service as session_service

    monkeypatch.setattr("panoptes.platform.repo.get_video", lambda *a, **k: _video())
    monkeypatch.setattr(
        "panoptes.platform.modelconfig.resolve",
        lambda *a, **k: SimpleNamespace(configured=True, fast_model="m1", source="test"),
    )
    monkeypatch.setattr("panoptes.agent.loop.store.load_latest", lambda *a, **k: None)

    replay_calls: list[dict] = []

    def _fake_replay(**kwargs):
        replay_calls.append(kwargs)
        st = _state().evolve(
            observations=[{"op": "focus", "span": {"t_start": 1.0, "t_end": 2.0}, "frames": {"count": 4}}],
        )
        res = loop_service.RunResult(state=st, views=[], plan={"mode": "direct"})
        res.answer = {
            "claims": [{"statement_zh": "第 1 秒可见目标。", "statement_en": "Target visible at 1s.", "status": "confirmed", "in_body": True}],
            "gaps": [],
            "budget_summary": {"used": {"tokens": 42}},
        }
        return res

    monkeypatch.setattr(loop_service, "_replay_once", _fake_replay, raising=False)
    trace: dict = {}
    shadow_reply = agent_api._investigation_reply(
        None, PlatformSettings(), None, p=_p(), video_id="v1", text="第 1 秒有什么",
        lang="zh", conversation_id="c1", mode="shadow", trace=trace,
    )
    assert shadow_reply is not None
    assert shadow_reply.ok is True
    assert len(replay_calls) == 1
    assert trace["reason_code"] == "ok"

    primary_reply = SimpleNamespace(
        ok=True, text="第 1 秒可见目标。", engine="openjiuwen.ReActAgent",
        tool_trace=[{"tool": "inspect_video_window", "ok": True}],
    )
    cmp = session_service.build_shadow_comparison(
        primary=primary_reply, shadow=shadow_reply, trace=trace,
    )
    assert cmp["applied"] is False
    assert cmp["status"] == "compared"
    assert cmp["reason_code"] == "ok"
    assert cmp["primary_ok"] is True and cmp["shadow_ok"] is True
    assert cmp["text_match"] is True
    assert cmp["tool_count_delta"] == 0


def test_t178_shadow_failure_records_honest_reason_in_comparison(monkeypatch) -> None:
    from panoptes.agent.session import service as session_service

    monkeypatch.setattr("panoptes.platform.repo.get_video", lambda *a, **k: None)
    trace: dict = {}
    shadow_reply = agent_api._investigation_reply(
        None, PlatformSettings(), None, p=_p(), video_id="v1", text="第 1 秒有什么",
        lang="zh", conversation_id="c1", mode="shadow", trace=trace,
    )
    assert shadow_reply is None
    primary_reply = SimpleNamespace(ok=True, text="主路回答", engine="openjiuwen.ReActAgent", tool_trace=[])
    cmp = session_service.build_shadow_comparison(
        primary=primary_reply, shadow=shadow_reply, trace=trace,
    )
    assert cmp["applied"] is False
    assert cmp["status"] == "shadow_failed"
    assert cmp["reason_code"] == "media_missing"
    assert cmp["shadow_ok"] is False

