"""Unit tests verifying `panoptes agent ask|plan` wires SessionRuntimeAdapter when video_ids are given."""
from __future__ import annotations

from argparse import Namespace
from pathlib import Path

from panoptes import cli
from panoptes.agent import agent_runtime, core
from panoptes.platform import repo
from panoptes.platform.config import PlatformSettings
from panoptes.platform.db import Database
from panoptes.platform.secrets import SecretBox


def test_cli_agent_ask_wires_session_turn_runner_instead_of_default_runner(
    tmp_path: Path,
    monkeypatch,
) -> None:
    var_dir = tmp_path / "var"
    var_dir.mkdir()
    settings = PlatformSettings(
        var_dir=var_dir,
        repo_root=tmp_path,
        db_url=f"sqlite:///{var_dir / 'panoptes.db'}",
    )
    db = Database(var_dir / "panoptes.db")
    box = SecretBox(var_dir / "secret.key")
    tenant = repo.create_tenant(db, "t_cli")
    user = repo.create_user(
        db, tenant_id=tenant["id"], username="cli_admin", password="x", role="admin",
    )
    media = var_dir / "sample.mp4"
    media.write_bytes(b"fake_mp4")
    video = repo.create_video(
        db, tenant_id=tenant["id"], user_id=user["id"],
        name="sample.mp4", rel_path="sample.mp4", size_bytes=8,
        probe={"duration_s": 12.0, "fps": 2.0, "width": 640, "height": 360, "n_frames": 24},
    )

    captured: dict[str, object] = {}

    def fake_runner(_turn_context):
        captured["ran_wired_runner"] = True
        raise RuntimeError("wired_runner_executed")

    def fake_build_runner(runtime, *args, **kwargs):
        captured["build_called"] = True
        captured["profile_id"] = kwargs.get("profile_id")
        return fake_runner, ("mock_tool_descriptor",)

    def fake_handle_turn(*args, **kwargs):
        captured["session_turn_runner"] = kwargs.get("session_turn_runner")
        captured["session_tools"] = kwargs.get("session_tools")
        assert kwargs.get("session_turn_runner") is fake_runner
        assert kwargs.get("session_tools") == ("mock_tool_descriptor",)
        return {
            "mode": "deep_reasoning",
            "answer": {"text": "wired ok"},
            "conversation": {"id": kwargs.get("conversation_id", "c1")},
        }

    shutdown_called = {"value": False}

    class DummyRuntime:
        def __init__(self, _settings) -> None:
            pass

        def shutdown(self) -> None:
            shutdown_called["value"] = True

    monkeypatch.setattr(cli, "_cli_platform", lambda: (settings, db, box, user, tenant))
    monkeypatch.setattr(agent_runtime, "PanoptesAgentRuntime", DummyRuntime)
    monkeypatch.setattr(agent_runtime, "build_session_turn_runner", fake_build_runner)
    monkeypatch.setattr(core, "handle_turn", fake_handle_turn)

    rc = cli._cmd_agent(
        Namespace(
            agent_cmd="ask",
            text="视频里发生了什么？",
            video_id=[video["id"]],
            conversation_id="",
            lang="zh",
            ladder="",
            pack="",
            deep=False,
            no_deep=False,
            max_cost_usd=None,
            json=True,
        )
    )
    assert rc == 0
    assert captured["build_called"] is True
    assert captured["session_turn_runner"] is fake_runner
    assert captured["session_tools"] == ("mock_tool_descriptor",)
    assert shutdown_called["value"] is True
