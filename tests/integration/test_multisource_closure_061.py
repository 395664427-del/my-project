"""Spec 061 integration tests:
1. Gated asynchronous upload-time catalog autobuild trigger in POST /api/videos.
2. End-to-end delivery of dynamic runtime context outside static messages[0] via VisualWorkingMemoryProcessor.
"""
from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from support import H, login_admin, make_video, platform_settings

from panoptes.agent.harness.visual_working_memory import VisualWorkingMemoryProcessor
from panoptes.catalog import long_video as catalog_long
from panoptes.platform.app import create_app

pytestmark = pytest.mark.integration


def test_upload_catalog_autobuild_gated_and_fail_safe(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """US4 (P1): Upload invokes schedule_catalog_autobuild only when enabled, asynchronously, never failing HTTP 201."""
    from panoptes.platform import app as app_mod

    monkeypatch.setattr(app_mod, "spawn_video_recount", lambda *a, **k: None)
    clip = make_video(tmp_path / "seed.mp4", seconds=1.0)
    raw_bytes = clip.read_bytes()

    scheduled_calls: list[dict[str, Any]] = []
    monkeypatch.setattr(
        catalog_long,
        "schedule_catalog_autobuild",
        lambda **kw: scheduled_calls.append(kw) or {"scheduled": bool(kw.get("auto_build")), "video_id": kw.get("video_id")},
    )

    # Disabled default: zero build execution / auto_build=False
    app_off = create_app(platform_settings(tmp_path / "off", catalog_auto_build=False, resume_leader=True))
    with TestClient(app_off, raise_server_exceptions=False) as c_off:
        login_admin(c_off)
        res_off = c_off.post(
            "/api/videos",
            headers=H,
            files={"file": ("clip1.mp4", raw_bytes, "video/mp4")},
        )
        assert res_off.status_code == 201, res_off.text
    app_off.state.runner.shutdown()
    if scheduled_calls:
        assert scheduled_calls[-1]["auto_build"] is False

    # Enabled + builder exception: upload still succeeds 201 asynchronously
    scheduled_calls.clear()

    def _boom(**kw: Any) -> dict[str, Any]:
        scheduled_calls.append(kw)
        raise RuntimeError("background catalog failure")

    monkeypatch.setattr(catalog_long, "schedule_catalog_autobuild", _boom)
    app_on = create_app(platform_settings(tmp_path / "on", catalog_auto_build=True, resume_leader=True))
    with TestClient(app_on, raise_server_exceptions=False) as c_on:
        login_admin(c_on)
        res_on = c_on.post(
            "/api/videos",
            headers=H,
            files={"file": ("clip2.mp4", raw_bytes, "video/mp4")},
        )
        assert res_on.status_code == 201, res_on.text
    app_on.state.runner.shutdown()
    assert len(scheduled_calls) == 1
    assert scheduled_calls[0]["auto_build"] is True
    assert scheduled_calls[0]["run_async"] is True


def test_dynamic_runtime_context_delivered_in_tail_preserving_prefix() -> None:
    """US5 (P2): VisualWorkingMemoryProcessor injects [RuntimeDynamicContext] at tail, leaving messages[0] immutable."""
    from openjiuwen.core.context_engine import ContextWindow
    from openjiuwen.core.foundation.llm import SystemMessage, UserMessage

    proc = VisualWorkingMemoryProcessor(
        investigation_id="inv_061_dyn",
        dynamic_context_provider=lambda: "[RuntimeDynamicContext]\nPrior coverage: 0-10s inspected\nHistory: user asked Q1",
    )
    static_sys = "STATIC_SYSTEM_PROMPT_FOR_MULTISOURCE_AGENT"
    hashes: list[str] = []
    for turn in range(2):
        win = ContextWindow(
            system_messages=[SystemMessage(content=static_sys)],
            context_messages=[UserMessage(content=f"Turn {turn} question")],
        )
        proc.apply_to_context_window(win, lang="zh")
        msgs = win.get_messages()
        hashes.append(hashlib.sha256(str(msgs[0].content).encode("utf-8")).hexdigest())
        tail = str(msgs[-1].content)
        assert msgs[-1].role == "user"
        assert "[RuntimeDynamicContext]" in tail
        assert "Prior coverage: 0-10s inspected" in tail
    assert len(set(hashes)) == 1
