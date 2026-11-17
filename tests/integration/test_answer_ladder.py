"""043 cutover: the old A0–A3 planner ladder is not an execution selector.

Video turns now run through the one InvestigationSession; there is no fixed A3
plan/confirmation.  These integration checks assert the observable cutover shape,
not the retired six-step plan contract.
"""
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
    result = _chat(client, "你好")["result"]
    assert result["ladder"]["level"] == "A0"
    coverage = result["answer"]["evidence_coverage"]
    assert coverage["watched_frames"] == 0
    assert "没有查看视频" in coverage["statement"]["zh"]


def test_video_metadata_turn_is_observed_without_starting_a_task(
        client: TestClient, tmp_path) -> None:
    login_admin(client)
    video_id = _video(client, tmp_path)
    result = _chat(client, "这段视频多长", video_ids=[video_id])["result"]
    assert result["ladder"]["level"] == "A2"
    assert result["task_id"] == ""
    assert result["answer"]["evidence_coverage"]["level"] == "A2"
    # Without a configured vision model the turn honestly reports the unviewed
    # span instead of inventing a duration answer.
    assert result["answer"]["text"]["zh"]


def test_followup_reuses_prior_video_and_stays_in_the_same_session(
        client: TestClient, tmp_path) -> None:
    login_admin(client)
    video_id = _video(client, tmp_path)
    first = _chat(client, "你好", video_ids=[video_id])
    conv_id = first["conversation"]["id"]
    second = _chat(client, "你好", conversation_id=conv_id)
    assert second["messages"][0]["payload"]["attachments"] == []
    assert second["messages"][0]["payload"]["context_video_id"] == video_id
    assert second["result"]["ladder"]["level"] == "A2"
    assert second["result"]["investigation_id"] == first["result"]["investigation_id"]


def test_no_fixed_a3_plan_or_confirmation_is_created(
        client: TestClient, tmp_path) -> None:
    login_admin(client)
    video_id = _video(client, tmp_path)
    result = _chat(client, "有没有交通事故", video_ids=[video_id])["result"]
    assert result["ladder"]["level"] == "A2"
    assert result["plan"] is None
    assert result["confirmation"] is None
    assert result["requires_confirmation"] is False
    assert not client.get("/api/tasks", headers=H).json()["tasks"]


def test_explicit_selector_does_not_bypass_the_session(
        client: TestClient, tmp_path) -> None:
    login_admin(client)
    video_id = _video(client, tmp_path)
    for selector in ("A0", "A2", "A3"):
        result = _chat(client, "视频中有多少行人", video_ids=[video_id],
                       ladder=selector)["result"]
        assert result["ladder"]["level"] == "A2", selector
        assert result["plan"] is None
        assert result["task_id"] == ""
