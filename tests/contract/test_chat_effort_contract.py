"""049 T021: Contract tests for /api/agent/chat effort parameter & Pure Agent UI surface."""
from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from panoptes.platform.app import create_app
from support import H, REPO, login_admin, platform_settings

pytestmark = pytest.mark.contract


def test_chat_api_defaults_effort_to_high_and_validates_explicit_and_legacy(tmp_path: Path) -> None:
    cfg = platform_settings(tmp_path, var_dir=tmp_path / "var")
    app = create_app(cfg)
    with TestClient(app, raise_server_exceptions=False) as client:
        login_admin(client)

        # 1. Default effort is "high"
        r_default = client.post(
            "/api/agent/chat",
            json={"text": "hello"},
            headers=H,
        )
        assert r_default.status_code in (200, 201), r_default.text
        d_def = r_default.json()
        assert d_def["effort"] == "high"
        user_msgs = [m for m in d_def.get("messages", []) if m.get("role") == "user"]
        assert user_msgs and user_msgs[-1]["payload"].get("effort") == "high"

        # 2. Explicit "medium" and "max"
        for lvl in ("medium", "max"):
            r_lvl = client.post(
                "/api/agent/chat",
                json={"text": f"test effort {lvl}", "effort": lvl},
                headers=H,
            )
            assert r_lvl.status_code in (200, 201), r_lvl.text
            assert r_lvl.json()["effort"] == lvl

        # 3. Invalid effort -> 422 invalid_input
        r_bad = client.post(
            "/api/agent/chat",
            json={"text": "bad effort", "effort": "ultra"},
            headers=H,
        )
        assert r_bad.status_code == 422

        # 4. Backward-compatible legacy preset="fast" -> effort="medium"
        r_legacy = client.post(
            "/api/agent/chat",
            json={"text": "legacy fast preset", "preset": "fast"},
            headers=H,
        )
        assert r_legacy.status_code in (200, 201), r_legacy.text
        assert r_legacy.json()["effort"] == "medium"


def test_pure_agent_chat_and_welcome_ui_replace_legacy_mode_and_pack_controls() -> None:
    for rel in ("web/app/views/chat.js", "web/app/views/welcome.js"):
        src = (REPO / rel).read_text(encoding="utf-8")
        assert 'id="effortSeg"' in src, f"{rel} missing #effortSeg"
        assert 'data-effort="medium"' in src
        assert 'data-effort="high"' in src
        assert 'data-effort="max"' in src
        assert 'id="modeSeg"' not in src, f"{rel} still renders legacy #modeSeg"
        assert 'id="modeChip"' not in src, f"{rel} still renders legacy #modeChip"
        assert 'id="packChip"' not in src, f"{rel} still renders legacy #packChip"
