"""语言协商覆盖 v1 新端点与错误码（US4，SC-005）。"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "tests"))
sys.path.insert(0, str(REPO / "src"))

from support import H, client, login_admin, make_video, settings, upload_seed_video  # noqa: E402,F401

pytestmark = pytest.mark.contract


def test_language_query_wins_and_is_echoed(client):
    login_admin(client)
    en = client.get("/api/v1/tasks/task_missing?lang=en")
    zh = client.get("/api/v1/tasks/task_missing?lang=zh")
    assert en.status_code == zh.status_code == 404
    assert en.json()["error"]["lang"] == "en"
    assert "not found" in en.json()["error"]["message"].lower()
    assert en.json()["error"]["message"] != zh.json()["error"]["message"]


def test_unsupported_language_falls_back_but_is_declared(client):
    login_admin(client)
    r = client.get("/api/v1/tasks/task_missing?lang=fr")
    assert r.status_code == 404
    assert r.json()["error"]["lang"] in ("zh", "en")


def test_accept_language_header_is_used(client):
    # 有个人偏好时用户设置优先（FR-048）；这里测没有 principal 的请求（未认证错误）。
    r = client.get("/api/v1/tasks", headers={"Accept-Language": "en-US,en;q=0.9"})
    assert r.status_code == 401
    assert r.json()["error"]["lang"] == "en"


def test_new_error_codes_are_bilingual_at_runtime(client):
    login_admin(client)
    en = client.get("/api/v1/usage?from=nope&lang=en")
    zh = client.get("/api/v1/usage?from=nope&lang=zh")
    assert en.status_code == zh.status_code == 400
    assert en.json()["error"]["code"] == "validation_failed"
    assert "Invalid request" in en.json()["error"]["message"]
    assert "不合法" in zh.json()["error"]["message"]


def test_progress_and_usage_carry_lang(client, tmp_path: Path):
    login_admin(client)
    video = upload_seed_video(client, make_video(tmp_path / "a.mp4", seconds=1.0))
    task = client.post("/api/v1/tasks", headers=H,
                       json={"video_id": video["id"], "mode": "scan"}).json()["task"]
    for path in (f"/api/v1/tasks/{task['id']}/progress?lang=en",
                 "/api/v1/usage?lang=en"):
        r = client.get(path)
        assert r.status_code == 200, r.text
        assert r.json()["lang"] == "en"
