"""T034：`/api/catalog/*` 只读接口契约（租户隔离、缺失/损坏、双语原因）。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from panoptes.platform import repo
from support import H, client, login_admin, register_user, settings  # noqa: F401

pytestmark = pytest.mark.contract


def _seed_video(client: TestClient) -> dict:
    db = client.app.state.db
    row = db.one("SELECT id, tenant_id FROM users WHERE username = ?", ("jamespang",))
    return repo.create_video(db, tenant_id=row["tenant_id"], user_id=row["id"],
                             name="clip.mp4", rel_path="uploads/missing.mp4",
                             size_bytes=1,
                             probe={"duration_s": 10.0, "fps": 25.0,
                                    "n_frames": 250, "width": 320, "height": 240})


def test_coverage_reads_empty_catalog_honestly(client: TestClient) -> None:
    login_admin(client)
    video = _seed_video(client)
    r = client.get(f"/api/catalog/{video['id']}/coverage", headers=H)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["video_id"] == video["id"]
    assert body["catalog_version"] == 0
    assert body["stages"] == {}
    assert body["read_only"] is True
    assert body["coverage"]["complete"] is False
    # 七个目标都要给 ready_for，且没建目录时不能说 ready。
    assert {"locate", "timeline", "measure", "count", "read_text",
            "speech", "reference"} <= set(body["ready_for"])
    assert body["ready_for"]["locate"]["ready"] is False
    assert body["ready_for"]["locate"]["missing"]
    assert body["ready_for"]["locate"]["alternative"]["available"] is True


def test_quality_without_build_is_not_passed(client: TestClient) -> None:
    login_admin(client)
    video = _seed_video(client)
    r = client.get(f"/api/catalog/{video['id']}/quality", headers=H)
    assert r.status_code == 200, r.text
    report = r.json()["report"]
    assert report["ok"] is False
    assert "未验证" in report["summary_zh"]


def test_unknown_video_is_404(client: TestClient) -> None:
    login_admin(client)
    r = client.get("/api/catalog/v_does_not_exist/coverage", headers=H)
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "not_found"


def test_cross_user_video_is_404(client: TestClient) -> None:
    login_admin(client)
    video = _seed_video(client)
    register_user(client, "catalog_bob")  # cookie 切到 bob
    r = client.get(f"/api/catalog/{video['id']}/coverage", headers=H)
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "not_found"


def test_corrupt_catalog_is_409_not_empty(client: TestClient) -> None:
    login_admin(client)
    video = _seed_video(client)
    var_dir = Path(client.app.state.settings.var_dir)
    root = var_dir / "catalog" / video["id"]
    root.mkdir(parents=True, exist_ok=True)
    (root / "catalog.json").write_text("{not json", encoding="utf-8")
    r = client.get(f"/api/catalog/{video['id']}/coverage", headers=H)
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "catalog_corrupt"
    # 坏文件不能被"顺手覆盖"成空目录。
    assert (root / "catalog.json").read_text(encoding="utf-8") == "{not json"


def test_goals_endpoint_lists_supported_queries(client: TestClient) -> None:
    login_admin(client)
    r = client.get("/api/catalog/goals", headers=H)
    assert r.status_code == 200
    goals = set(r.json()["goals"])
    assert {"locate", "timeline", "measure", "count", "read_text",
            "speech", "reference"} == goals
