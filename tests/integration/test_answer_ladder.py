"""011 集成：A0–A3 档位、确认前不建任务、诚实降级。"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from support import H, client, login_admin, make_video, settings  # noqa: F401

pytestmark = pytest.mark.integration


def _chat(c: TestClient, text: str, **extra) -> dict:
    body = {"text": text, **extra}
    r = c.post("/api/agent/chat", headers=H, json=body)
    assert r.status_code in (200, 201), r.text
    return r.json()


def _video(c: TestClient, tmp_path) -> str:
    from support import upload_seed_video

    path = make_video(tmp_path / "clip.mp4", 1.0)
    return upload_seed_video(c, path)["id"]


def test_a0_greeting_declares_no_video_viewed(client: TestClient) -> None:
    login_admin(client)
    data = _chat(client, "你好")
    result = data["result"]
    assert result["ladder"]["level"] == "A0"
    assert result["task_id"] == ""
    coverage = result["answer"]["evidence_coverage"]
    assert coverage["watched_frames"] == 0
    assert "没有查看视频" in coverage["statement"]["zh"]


def test_followup_reuses_prior_video_without_reupload(
        client: TestClient, tmp_path) -> None:
    """同一会话追问“这个视频”不需要重新上传附件。"""
    login_admin(client)
    video_id = _video(client, tmp_path)
    first = _chat(client, "你好", video_ids=[video_id])
    conv_id = first["conversation"]["id"]
    second = _chat(client, "你好", conversation_id=conv_id)
    assert second["messages"][0]["payload"]["attachments"] == []
    assert second["messages"][0]["payload"]["context_video_id"] == video_id
    assert second["result"]["ladder"]["level"] == "A0"


def test_metadata_is_a0_and_does_not_start_a_task(client: TestClient, tmp_path) -> None:
    login_admin(client)
    video_id = _video(client, tmp_path)
    data = _chat(client, "这段视频多长", video_ids=[video_id])
    result = data["result"]
    assert result["ladder"]["level"] == "A0"
    assert result["task_id"] == ""
    assert result["answer"]["evidence_coverage"]["watched_frames"] == 0
    assert "时长" in result["answer"]["text"]["zh"]


def test_explicit_a2_for_event_question_is_honored_not_upgraded(
        client: TestClient, tmp_path) -> None:
    """用户显式要 A2 就做观察，不按意图类型静默升到 A3。"""
    login_admin(client)
    video_id = _video(client, tmp_path)
    result = _chat(client, "有没有交通事故", video_ids=[video_id], ladder="A2")["result"]
    assert result["ladder"]["level"] == "A2"
    assert result["task_id"] == ""
    assert result["answer"]["evidence_coverage"]["level"] == "A2"


def test_explicit_a3_for_count_question_reports_recipe_gap_not_wrong_pipeline(
        client: TestClient, tmp_path) -> None:
    """用户显式升档不得被意图层拒绝；缺 Recipe 时说明缺口并用 A2 替代，不跑默认事件检测。"""
    login_admin(client)
    video_id = _video(client, tmp_path)
    result = _chat(client, "视频中有多少行人", video_ids=[video_id], ladder="A3")["result"]
    assert result["ladder"]["level"] == "A2"
    assert result["capability_gap"]["code"] == "no_matching_recipe"
    assert result["status"] == "degraded"
    assert result["task_id"] == ""
    assert "没有可执行" in result["answer"]["text"]["zh"]


def test_deep_wording_is_honored_and_reports_gap(
        client: TestClient, tmp_path) -> None:
    """“深度分析”不能被计数意图静默压成 A2；缺 Recipe 要报具体 gap。"""
    login_admin(client)
    video_id = _video(client, tmp_path)
    result = _chat(client, "深度分析这个视频里有多少行人", video_ids=[video_id])["result"]
    assert result["capability_gap"]["code"] == "no_matching_recipe"
    assert result["ladder"]["level"] == "A2"
    assert result["task_id"] == ""


def test_explicit_a0_does_not_fake_an_event_answer_from_metadata(
        client: TestClient, tmp_path) -> None:
    login_admin(client)
    video_id = _video(client, tmp_path)
    result = _chat(client, "有没有交通事故", video_ids=[video_id], ladder="A0")["result"]
    assert result["ladder"]["level"] == "A0"
    text = result["answer"]["text"]["zh"]
    assert "不查看视频画面" in text
    assert "时长" not in text


def test_a1_search_does_not_start_a_task(client: TestClient) -> None:
    login_admin(client)
    data = _chat(client, "找白色面包车")
    result = data["result"]
    assert result["ladder"]["level"] == "A1"
    assert result["task_id"] == ""
    assert result["answer"]["evidence_coverage"]["level"] == "A1"


def test_a2_vision_unavailable_is_not_reported_as_nothing_there(client: TestClient, tmp_path) -> None:
    login_admin(client)
    video_id = _video(client, tmp_path)
    data = _chat(client, "画面里有没有人", video_ids=[video_id])
    result = data["result"]
    assert result["ladder"]["level"] == "A2"
    assert result["task_id"] == ""
    assert result["answer"]["evidence_coverage"]["level"] == "A2"
    text = result["answer"]["text"]["zh"]
    assert "没有观察画面" in text or "未完成" in text
    assert any(d["code"] in ("vision_unavailable", "capability_unavailable", "timeout")
               for d in result.get("degradations", []))


def test_a3_plan_requires_confirmation_and_creates_no_task(client: TestClient, tmp_path) -> None:
    login_admin(client)
    video_id = _video(client, tmp_path)
    data = _chat(client, "有没有交通事故", video_ids=[video_id])
    result = data["result"]
    assert result["status"] == "awaiting_confirmation"
    assert result["ladder"]["level"] == "A3"
    assert result["requires_confirmation"] is True
    assert result["task_id"] == ""
    plan = result["plan"]
    assert plan["status"] == "awaiting_confirmation"
    assert plan["recipe_id"] == "traffic.deep_anomaly.v1"
    assert result["confirmation"]["one_time"] is True
    # 计划卡与确认卡都在消息里，用户不需要自己拼 URL
    types = [card["type"] for card in data["messages"][1]["payload"]["cards"]]
    assert "plan" in types and "confirmation" in types


def test_a3_confirmation_refuses_without_verified_vision(client: TestClient, tmp_path) -> None:
    login_admin(client)
    video_id = _video(client, tmp_path)
    result = _chat(client, "有没有交通事故", video_ids=[video_id])["result"]
    plan = result["plan"]
    token = result["confirmation"]["confirmation_token"]
    r = client.post(f"/api/agent/plans/{plan['plan_id']}/confirm",
                    headers=H, json={"token": token})
    assert r.status_code == 422, r.text
    # 确认令牌未被消耗；计划仍待确认
    fresh = client.get(f"/api/agent/plans/{plan['plan_id']}", headers=H)
    assert fresh.json()["plan"]["status"] == "awaiting_confirmation"


def test_count_question_answers_from_frames_not_the_event_pipeline(
        client: TestClient, tmp_path, monkeypatch) -> None:
    """“视频中有多少行人”必须走 A2 抽样帧回答，不能建事件检测任务。"""
    from panoptes.agent import core
    from panoptes.platform import modelconfig

    login_admin(client)
    video_id = _video(client, tmp_path)
    resolved = modelconfig.Resolved(
        source="user", base_url="https://default.invalid/v1", api_key="test-key",
        models=["mock"], fast_model="mock", strong_model="mock",
        vision=True, vision_ok=True)
    monkeypatch.setattr(modelconfig, "resolve", lambda *a, **kw: resolved)

    class FakeResult:
        ok = True
        text = "画面中可见 3 名行人。"
        input_tokens = 10
        output_tokens = 5
        error = ""
        truncated = False

    class FakeClient:
        def __init__(self, *a, **kw):
            pass

        def call_vision(self, *a, **kw):
            return FakeResult()

    monkeypatch.setattr(core, "LLMClient", FakeClient)
    result = _chat(client, "视频中有多少行人", video_ids=[video_id])["result"]
    assert result["ladder"]["level"] == "A2"
    assert result["task_id"] == ""
    assert result["intent"]["intent"] == "observe"
    text = result["answer"]["text"]["zh"]
    assert text.count("3 名行人") == 1, "同一段跨帧观察不能在回答里重复 N 遍"
    assert any("抽样帧" in item or "全视频" in item
               for item in result["answer"]["limitations"])
    coverage = result["answer"]["evidence_coverage"]
    assert coverage["watched_frames"] >= 1
    assert "/" not in coverage["statement"]["zh"], "证据覆盖只显示帧文件名，不暴露服务器绝对路径"


def test_truncated_vision_output_is_marked_degraded(
        client: TestClient, tmp_path, monkeypatch) -> None:
    """模型在 max_tokens 处截断时必须显式降级，而不是把半句话当完整回答。"""
    from panoptes.agent import core
    from panoptes.platform import modelconfig

    login_admin(client)
    video_id = _video(client, tmp_path)
    resolved = modelconfig.Resolved(
        source="user", base_url="https://default.invalid/v1", api_key="test-key",
        models=["mock"], fast_model="mock", strong_model="mock",
        vision=True, vision_ok=True)
    monkeypatch.setattr(modelconfig, "resolve", lambda *a, **kw: resolved)

    class FakeResult:
        ok = True
        text = "t=0.0s：约 3 名行人"
        input_tokens = 10
        output_tokens = 5
        error = ""
        truncated = True

    class FakeClient:
        def __init__(self, *a, **kw):
            pass

        def call_vision(self, *a, **kw):
            return FakeResult()

    monkeypatch.setattr(core, "LLMClient", FakeClient)
    result = _chat(client, "视频中有多少行人", video_ids=[video_id])["result"]
    assert result["status"] == "degraded"
    assert any(d["code"] == "output_truncated" for d in result["degradations"])
    assert any("截断" in item for item in result["answer"]["limitations"])


def test_a3_confirmation_links_the_agent_run_to_the_task(
        client: TestClient, tmp_path, monkeypatch) -> None:
    """确认后报告/工作台要能按 task_id 找到这条 Agent turn。"""
    from panoptes.platform import modelconfig

    login_admin(client)
    video_id = _video(client, tmp_path)
    resolved = modelconfig.Resolved(
        source="user", base_url="https://default.invalid/v1", api_key="test-key",
        models=["mock"], fast_model="mock", strong_model="mock",
        vision=True, vision_ok=True)
    monkeypatch.setattr(modelconfig, "resolve", lambda *a, **kw: resolved)

    result = _chat(client, "有没有交通事故", video_ids=[video_id])["result"]
    plan = result["plan"]
    token = result["confirmation"]["confirmation_token"]
    r = client.post(f"/api/agent/plans/{plan['plan_id']}/confirm",
                    headers=H, json={"token": token})
    assert r.status_code == 202, r.text
    task_id = r.json()["task"]["id"]
    try:
        found = client.get(f"/api/agent/tasks/{task_id}/run", headers=H)
        assert found.status_code == 200, found.text
        record = found.json()["run"]
        assert record["run_id"] == result["run"]["run_id"]
        assert record["task_id"] == task_id
        assert record["plan"]["task_id"] == task_id
    finally:
        client.post(f"/api/tasks/{task_id}/cancel", headers=H)


def test_unsupported_is_refused_not_guessed(client: TestClient, tmp_path) -> None:
    login_admin(client)
    video_id = _video(client, tmp_path)
    result = _chat(client, "这是谁", video_ids=[video_id])["result"]
    assert result["status"] == "unsupported"
    assert result["ladder"]["level"] == "A0"
    assert result["answer"]["evidence_coverage"]["watched_frames"] == 0
    assert result["task_id"] == ""


def test_ambiguous_request_asks_for_clarification(client: TestClient, tmp_path) -> None:
    login_admin(client)
    video_id = _video(client, tmp_path)
    result = _chat(client, "看看有没有问题", video_ids=[video_id])["result"]
    assert result["status"] == "clarification_required"
    assert result["task_id"] == ""
