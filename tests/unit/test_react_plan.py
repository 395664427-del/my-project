"""028 补口：ReAct 首轮的取证计划（复杂度 + 工具顺序），及失败回退。

计划是建议不是硬约束（024 的教训）；这里只测"计划生成 / 渲染 / 回退"三件事，
不启动真实 ReAct 循环。
"""

from __future__ import annotations

from types import SimpleNamespace

from panoptes.agent import agent_runtime


def _scope(**overrides):
    values = dict(
        db=None,
        settings=SimpleNamespace(agent_react_plan=True),
        tenant_id="t1",
        user_id="u1",
        lang="zh",
        context={},
        conversation_id="",
        trace=[],
    )
    values.update(overrides)
    return SimpleNamespace(**values)


def _resolved():
    return SimpleNamespace(base_url="http://127.0.0.1:9/v1", api_key="test-key", source="test")


def test_plan_block_renders_steps_and_complexity(monkeypatch) -> None:
    plan = {"complexity": "deep", "source": "model", "steps": [
        {"tool": "motion_map", "t0": 0.0, "t1": 42.6, "why": "零 token 找运动"},
        {"tool": "zoom", "t0": 4.3, "t1": 6.0, "why": "放大接触点"},
    ]}
    zh = agent_runtime._plan_block(plan, "zh")
    en = agent_runtime._plan_block(plan, "en")
    assert "deep" in zh and "motion_map" in zh and "4.3-6.0s" in zh
    # 032：上限来自 PANOPTES_AGENT_MAX_EVIDENCE_CALLS，默认 12；这里断言"提示词
    # 真的带了当前上限"，而不是某个写死的数字。
    limit = 12
    assert f"不超过 {limit} 次" in zh
    assert f"at most {limit}" in en
    assert "deep" in en and "zoom" in en and f"{limit} evidence calls" in en
    assert agent_runtime._plan_block({"steps": []}, "zh") == ""


def test_plan_hint_falls_back_to_heuristic_without_model(monkeypatch) -> None:
    import panoptes.llm.client as llm_client

    def boom(*args, **kwargs):
        raise RuntimeError("no gateway")

    monkeypatch.setattr(llm_client, "LLMClient", boom)
    hint = agent_runtime._evidence_plan_hint(
        _scope(), _resolved(), "fast-model", "这个视频里到底有没有发生交通事故？")
    assert hint is not None
    assert hint["source"] == "heuristic"
    assert hint["complexity"] == "medium"
    assert [s["tool"] for s in hint["steps"]][:2] == ["motion_map", "scan"]
    assert hint["duration_s"] == 60.0          # 拿不到时长按默认


def test_plan_hint_uses_model_plan_when_available(monkeypatch) -> None:
    import panoptes.llm.client as llm_client

    body = ('{"complexity":"deep","reason":"多处可疑","steps":['
            '{"tool":"zoom","t0":2,"t1":5,"why":"看接触"},'
            '{"tool":"dense_frames","t0":4,"t1":7,"why":"逐帧"}]}')

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def call_text(self, *args, **kwargs):
            return SimpleNamespace(ok=True, text=body)

    monkeypatch.setattr(llm_client, "LLMClient", FakeClient)
    hint = agent_runtime._evidence_plan_hint(_scope(), _resolved(), "fast-model", "看细节")
    assert hint is not None
    assert hint["source"] == "model" and hint["complexity"] == "deep"
    assert [s["tool"] for s in hint["steps"]] == ["zoom", "dense_frames"]


def test_plan_hint_respects_switch() -> None:
    assert agent_runtime._evidence_plan_hint(
        _scope(settings=SimpleNamespace(agent_react_plan=False)),
        _resolved(), "m", "到底有没有事故？") is None


def test_plan_hint_skips_when_window_already_named(monkeypatch) -> None:
    """点名了秒数 ⇒ 窗口已知，不再花一次模型调用做规划。"""
    import panoptes.llm.client as llm_client

    called = {"n": 0}

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def call_text(self, *args, **kwargs):
            called["n"] += 1
            return SimpleNamespace(ok=True, text='{"complexity":"deep","steps":[{"tool":"zoom","t0":20,"t1":22}]}')

    monkeypatch.setattr(llm_client, "LLMClient", FakeClient)
    assert agent_runtime._evidence_plan_hint(
        _scope(), _resolved(), "m", "第 21 秒到底有没有接触？") is None
    assert called["n"] == 0


def test_reply_meta_carries_plan() -> None:
    """`payload.chat.plan` 的来源：Reply.meta() 必须带计划（可审计）。"""
    from panoptes.agent.assistant import Reply

    meta = Reply(ok=True, text="x", plan={"complexity": "deep", "steps": [], "source": "model"}).meta()
    assert meta["plan"]["complexity"] == "deep"
    assert Reply(ok=True).meta()["plan"] == {}
