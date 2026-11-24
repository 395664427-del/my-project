"""043 T170：默认聊天必须走唯一生产组合根（SessionRuntimeAdapter）。

这些测试全部离线：模型是假的，不触网，不改生产源码。

反例要证明的两件事：

1. **单视频默认聊天不再进入旧 ReAct 执行面**（``answer_with_fallback``）。
   没有装配 Session 组合根时，必须显式返回 ``capability_gap``，而不是悄悄
   用另一套覆盖率/成本/轨迹口径跑一遍旧路径。
2. **装配了组合根时，回答确实来自 Session 内核**——即 ``SessionTurnResult``
   里的 ``harness`` 被 ``core._reply_from_runtime`` 读到并投影成用户可见答案。
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from panoptes.agent import agent_runtime as agent_runtime_mod
from panoptes.agent import core
from panoptes.agent.harness import HarnessRequest, HarnessResult, HarnessRuntime
from panoptes.agent.session.invocation import ToolDescriptor
from panoptes.agent.session.runtime import SessionRuntimeAdapter
from panoptes.platform import repo
from panoptes.platform.config import PlatformSettings
from panoptes.platform.db import Database

pytestmark = pytest.mark.integration

CONVERSATION = "conversation_t170_wiring"
QUESTION = "第一段视频里发生了什么？"


class _FakeSessionReAct(HarnessRuntime):
    """A ReAct that answers without touching media; it only proves wiring."""

    def __init__(self) -> None:
        super().__init__(SimpleNamespace(
            agent_runtime="openjiuwen",
            agent_concurrency=1,
            agent_verify_ssl=False,
        ))
        self.run_calls: list[HarnessRequest] = []

    def run(self, request: HarnessRequest) -> HarnessResult:
        self.run_calls.append(request)
        return HarnessResult(
            ok=True,
            text="会话内核给出的答案",
            reason="",
            error="",
            engine_path="openjiuwen.ReActAgent",
            tool_trace=[{"tool": "list_my_videos", "ok": True, "summary": "0.0-2.0s"}],
            run_id=request.run_id,
            usage={"input_tokens": 3, "output_tokens": 2},
        )


def _platform(tmp_path: Path, monkeypatch: pytest.MonkeyPatch
              ) -> tuple[PlatformSettings, Database, list[dict]]:
    settings = PlatformSettings(
        var_dir=tmp_path / "var",
        repo_root=tmp_path,
        embedded_worker=False,
        agent_runtime="off",
    )
    db = Database(settings.db_path)
    repo.bootstrap_admin(db, username="jamespang", password="Nimei1234",
                         tenant_name="Video Arts")
    user = repo.get_user_by_username(db, "jamespang")
    tenant = repo.get_tenant(db, user["tenant_id"])
    videos = []
    for name, digest in (("a.mp4", "a" * 64), ("b.mp4", "b" * 64)):
        videos.append(repo.create_video(
            db,
            tenant_id=tenant["id"],
            user_id=user["id"],
            name=name,
            rel_path=f"uploads/{name}",
            size_bytes=1024,
            sha256=digest,
            probe={"duration_s": 4.0, "fps": 24, "width": 1280, "height": 720, "n_frames": 96},
        ))
    resolved = SimpleNamespace(
        configured=True, vision=True, vision_ok=True,
        fast_model="fake-model", strong_model="fake-model", source="test",
        base_url="http://127.0.0.1:9/v1", api_key="test-key",
    )
    monkeypatch.setattr(core, "_resolve_model", lambda *args, **kwargs: (resolved, ""))
    return settings, db, videos


def _descriptors() -> tuple[ToolDescriptor, ...]:
    def handler(arguments: dict[str, Any]) -> dict[str, Any]:
        return {"ok": True, "videos": []}

    return (ToolDescriptor(
        capability_id="list_my_videos",
        capability_version="1.0.0",
        provider_id="builtin.test",
        provider_version="1.0.0",
        input_schema={"type": "object", "properties": {}},
        handler=handler,
        permission="read",
    ),)


def _runner(fake: _FakeSessionReAct):
    def run(context):
        adapter = SessionRuntimeAdapter(
            fake,
            invocations=context.invocations,
            working_set=context.working_set,
            working_set_writer=context.working_set_writer,
        )
        return adapter.run(
            query=QUESTION,
            system_prompt="probe",
            model="fake-model",
            resolved=SimpleNamespace(api_key="test-key", base_url="http://fake.test/v1"),
        )

    return run


def test_single_video_chat_without_session_runtime_is_an_explicit_gap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """T170 反例：没有装配组合根时，必须显式 capability_gap，不得跑旧 ReAct。"""
    settings, db, videos = _platform(tmp_path, monkeypatch)
    entered: list[str] = []

    def _forbidden(*args: Any, **kwargs: Any):
        entered.append("answer_with_fallback")
        raise AssertionError("默认聊天不得进入旧 ReAct 执行面")

    monkeypatch.setattr(agent_runtime_mod, "answer_with_fallback", _forbidden)
    result = core.handle_turn(
        db, settings, None,
        tenant_id=videos[0]["tenant_id"], user_id=videos[0]["user_id"],
        conversation_id=CONVERSATION, text=QUESTION, lang="zh",
        video_ids=[videos[0]["id"]],
    )
    assert entered == [], "默认聊天进入了 answer_with_fallback"
    answer = result.get("answer") or {}
    limitations = " ".join(str(item) for item in (answer.get("limitations") or []))
    assert "没有完成取证" in limitations, limitations
    assert "capability_gap" in limitations, limitations
    assert "没有异常" in limitations, limitations


def test_single_video_chat_with_session_runtime_answers_from_the_session_core(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """T170：装配组合根后，回答必须来自 Session 内核而不是别的执行面。"""
    settings, db, videos = _platform(tmp_path, monkeypatch)
    fake = _FakeSessionReAct()
    entered: list[str] = []
    monkeypatch.setattr(
        agent_runtime_mod, "answer_with_fallback",
        lambda *args, **kwargs: entered.append("answer_with_fallback"))
    result = core.handle_turn(
        db, settings, None,
        tenant_id=videos[0]["tenant_id"], user_id=videos[0]["user_id"],
        conversation_id=CONVERSATION, text=QUESTION, lang="zh",
        video_ids=[videos[0]["id"]],
        session_turn_runner=_runner(fake),
        session_tools=_descriptors(),
    )
    assert entered == [], "默认聊天仍进入了旧 ReAct 执行面"
    assert fake.run_calls, "Session 内核没有被调用"
    text = str((result.get("answer") or {}).get("text", {}).get("zh") or "")
    assert "会话内核给出的答案" in text, text


def test_multi_video_for_each_still_runs_through_its_explicit_side_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """046 T036（继承 043 T170）：拆除 len(videos)>1 旁路后，多视频统一走 InvestigationSession。"""
    settings, db, videos = _platform(tmp_path, monkeypatch)
    fake = _FakeSessionReAct()
    legacy_calls: list[dict[str, Any]] = []

    def observe_agent(*, text: str, video_id: str, lang: str,
                      tier: str = "standard", video_ids: list[str] | None = None,
                      prior_coverage: dict | None = None, duration_s: float = 0.0):
        legacy_calls.append({"text": text, "video_id": video_id, "video_ids": list(video_ids or [])})
        raise AssertionError("Legacy multi-video observe_agent bypass must not run after 046 T036")

    result = core.handle_turn(
        db, settings, None,
        tenant_id=videos[0]["tenant_id"], user_id=videos[0]["user_id"],
        conversation_id=CONVERSATION, text="联合检查两段视频", lang="zh",
        video_ids=[videos[0]["id"], videos[1]["id"]],
        observe_agent=observe_agent,
        session_turn_runner=_runner(fake),
        session_tools=_descriptors(),
    )
    assert legacy_calls == []
    assert fake.run_calls, "多视频必须进入统一 InvestigationSession"
    assert result.get("answer") is not None


def test_first_turn_creates_exactly_one_required_question(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """T171 反例：首轮不得产生两个 required 开放节点。

    `service.create` 与 `service.turn` 都会构建一次问题图；若每次都追加一个
    required+investigating 节点，必需子问题永远闭合不了。
    """
    settings, db, videos = _platform(tmp_path, monkeypatch)
    fake = _FakeSessionReAct()
    core.handle_turn(
        db, settings, None,
        tenant_id=videos[0]["tenant_id"], user_id=videos[0]["user_id"],
        conversation_id=CONVERSATION, text=QUESTION, lang="zh",
        video_ids=[videos[0]["id"]],
        session_turn_runner=_runner(fake),
        session_tools=_descriptors(),
    )
    from panoptes.agent.session.store import InvestigationSessionStore

    store = InvestigationSessionStore(
        db, tenant_id=videos[0]["tenant_id"], user_id=videos[0]["user_id"])
    sessions = store.list_sessions()
    assert sessions, "会话未建立"
    working_set = store.current_working_set(sessions[0]["investigation_id"])
    assert working_set is not None
    graph = working_set.question_graph.model_dump(mode="python")
    questions = list(graph.get("questions") or [])
    required = [item for item in questions if item.get("requirement") == "required"]
    assert len(required) == 1, [item.get("question_id") for item in questions]
    assert required[0].get("status") == "investigating"
    questions = list(graph.get("questions") or [])
    required = [item for item in questions if item.get("requirement") == "required"]
    assert len(required) == 1, [item.get("question_id") for item in questions]
    assert required[0].get("status") == "investigating"
