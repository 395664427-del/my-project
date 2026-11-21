"""052 D8a（T010/T012）：事件词表补齐 + scene probe 单次重试。

新词（车祸/暴力/持刀/伤人/群殴/袭击/抢劫/坠落/人流/客流 及英文对应）逐一中英命中；
既有词零回归；开放问法仍要求"事件词 ∩ 问法"双命中；probe 的 RunConfig 重试 0→1。
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from panoptes.agent.loop.question_facts import asks_open_question, mentions_event


@pytest.mark.parametrize("query", [
    "有没有车祸", "是否发生暴力", "有没有持刀伤人", "有人在打人吗", "有没有群殴",
    "检查有没有袭击", "有没有抢劫", "有人坠落吗", "分析人流情况", "看看客流",
    "any car accident", "is there violence", "any assault", "a brawl broke out",
    "armed robbery", "fall from height", "crowd flow", "passenger flow", "armed with a knife",
])
def test_new_event_terms_match(query: str) -> None:
    assert mentions_event(query), query        # 现状红：新词不在表


@pytest.mark.parametrize("query", [
    "有没有撞车", "有没有打架", "是否发生事故", "有没有碰撞", "any crash",
    "did anyone fall", "a fight", "any accident",
])
def test_existing_terms_no_regression(query: str) -> None:
    assert mentions_event(query)


def test_plain_sentence_without_event_words() -> None:
    assert not mentions_event("这段视频的分辨率是多少")


def test_open_question_requires_event_and_pattern() -> None:
    assert asks_open_question(
        "到底有没有车祸", intent="analyze", general_question=False, metadata_question=False)
    # 只有事件词、没有开放问法且 intent 非 analyze → 不构成开放探索
    assert not asks_open_question(
        "车祸", intent="", general_question=False, metadata_question=False)


# ---- T012：scene probe 重试 0→1（只读闭集问题；判定失败仍放行语义不变） ----
def test_scene_probe_retries_transient_failure(monkeypatch) -> None:
    from panoptes.agent import core as agent_core
    from panoptes.agent import scene_guard
    from panoptes.llm import client as llm_client
    from panoptes.media import frames as media_frames

    captured: dict = {}

    class _FakeRunConfig:
        def __init__(self, **kw):
            captured.update(kw)

    class _FakeClient:
        def __init__(self, gateway, runconfig):
            captured["_client_built"] = True

        def call_vision(self, *args, **kwargs):
            return SimpleNamespace(ok=True, text="A 道路交通画面")

    # probe 内部为函数局部导入——patch 源模块符号
    monkeypatch.setattr(agent_core, "_video_path", lambda settings, video: "/tmp/fake.mp4")
    monkeypatch.setattr(
        media_frames, "extract", lambda *a, **k: SimpleNamespace(b64_jpegs=["ZmFrZQ=="]))
    monkeypatch.setattr(llm_client, "RunConfig", _FakeRunConfig)
    monkeypatch.setattr(llm_client, "LLMClient", _FakeClient)
    monkeypatch.setattr(scene_guard, "cached", lambda *a, **k: None)
    monkeypatch.setattr(scene_guard, "_save", lambda *a, **k: None)

    resolved = SimpleNamespace(
        configured=True, vision_ok=True, base_url="https://gw.example",
        api_key="k", source="test", fast_model="m", strong_model="m")
    video = {"id": "v_test", "duration_s": 19.3}
    result = scene_guard.probe(
        object(), resolved, object(), tenant_id="t", user_id="u", video=video)
    domain = result if isinstance(result, str) else (result or {}).get("domain", "")
    assert domain == "road_traffic"
    assert captured.get("max_retries") == 1    # 现状红：0
