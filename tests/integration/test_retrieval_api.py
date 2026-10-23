"""004 检索 API：真实产物索引、能力降级、租户隔离与契约形状。

这些用例不跑引擎：直接把一个已存在的 run 目录挂到任务行上，验证检索链路
（outbox → 事件/报告入库 → 词法召回 → 响应）。这样测试是确定性的，且不会
产生模型调用费用。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import jsonschema
import pytest
from fastapi.testclient import TestClient

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from panoptes.platform import repo  # noqa: E402
from panoptes.platform.app import create_app  # noqa: E402
from panoptes.platform.config import PlatformSettings  # noqa: E402

pytestmark = pytest.mark.integration

H = {"X-Panoptes-Client": "web"}
ADMIN = ("jamespang", "Nimei1234")
RUN_DIR = "runs/demo_zh_debris/debris_fast_cctv_420"
SCHEMA = json.loads(
    (REPO / "specs/004-retrieval/contracts/search-response.schema.json").read_text(encoding="utf-8")
)


@pytest.fixture()
def settings(tmp_path: Path) -> PlatformSettings:
    s = PlatformSettings(var_dir=tmp_path / "var", repo_root=REPO, task_concurrency=1,
                         embedded_worker=False)
    s.agent_runtime = "off"
    return s


@pytest.fixture()
def client(settings: PlatformSettings):
    app = create_app(settings)
    with TestClient(app, raise_server_exceptions=False) as c:
        c.app = app
        yield c
    app.state.runner.shutdown()


def login(client: TestClient, username: str, password: str) -> None:
    r = client.post("/api/auth/login", json={"username": username, "password": password}, headers=H)
    assert r.status_code == 200, r.text


def current_user(client: TestClient) -> dict:
    return dict(client.app.state.db.one("SELECT * FROM users WHERE username = ?", (ADMIN[0],)))


def seed_task(client: TestClient, *, run_dir: str = RUN_DIR) -> tuple[dict, dict]:
    db = client.app.state.db
    user = current_user(client)
    video = repo.create_video(
        db, tenant_id=user["tenant_id"], user_id=user["id"], name="debris.mp4",
        rel_path="x", size_bytes=1,
        probe={"duration_s": 30, "fps": 10, "width": 640, "height": 360, "n_frames": 300},
    )
    task = repo.create_task(
        db, tenant_id=user["tenant_id"], user_id=user["id"], video_id=video["id"],
        mode="scan", concern="", pack="road_debris@1.0", strictness="normal", lang="zh",
        model_source="", model_label="", model_fast="", model_strong="",
    )
    repo.update_task(db, task["id"], status="succeeded", run_dir=run_dir)
    return user, repo.get_task(db, user["tenant_id"], task["id"], user["id"]) or task


def test_text_search_returns_event_and_report_chunks(client: TestClient):
    login(client, *ADMIN)
    _user, task = seed_task(client)

    r = client.post("/api/search", headers=H, json={
        "modality": "text", "text": "抛洒物", "top_k": 10,
    })
    assert r.status_code == 200, r.text
    data = r.json()
    errs = list(jsonschema.Draft202012Validator(SCHEMA).iter_errors(data))
    assert not errs, [e.message for e in errs]

    assert data["hits"], data
    event = next(h for h in data["hits"] if h["content_type"] == "event")
    assert event["task_id"] == task["id"]
    assert event["score_kind"] == "lexical_v1"
    assert event["score_scope"] == "within_query"
    assert event["basis"] == ["lexical"]
    assert data["degraded"] is True
    assert any(s["space"] == "omni" and s["status"] == "degraded" for s in data["spaces"])
    assert any(a["type"] == "seek" for a in event["actions"])
    assert data["freshness"]["generation"] >= 1

    status = client.get(f"/api/index/status?task_id={task['id']}").json()
    assert status["complete"] is True
    assert status["expected"]["events"] == 1
    assert status["indexed"]["events"] == 1

    caps = client.get("/api/search/capabilities").json()
    assert caps["modes"]["text"] == "ok"
    assert caps["modes"]["image"] == "unavailable"
    assert caps["matrix"]["text"]["event"] == "ok"
    assert caps["cross_modal_scores_comparable"] is False


def test_tenant_isolation_and_task_scope(client: TestClient):
    login(client, *ADMIN)
    _user, task = seed_task(client)

    r = client.post("/api/auth/register", headers=H, json={
        "username": "other", "password": "Passw0rd-123", "org": "Other",
    })
    assert r.status_code == 201, r.text
    client.post("/api/auth/logout", headers=H)
    login(client, "other", "Passw0rd-123")

    r = client.post("/api/search", headers=H, json={"modality": "text", "text": "抛洒物"})
    assert r.status_code == 200
    assert r.json()["hits"] == []
    assert r.json()["no_hit_reason"] == "no_match"

    # 越权任务与不存在同形 404，不泄露存在性。
    r = client.post("/api/search", headers=H, json={
        "modality": "text", "text": "抛洒物", "filters": {"task_ids": [task["id"]]},
    })
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "not_found"


def test_search_scoped_to_task(client: TestClient):
    login(client, *ADMIN)
    _user, task = seed_task(client)
    r = client.post("/api/search", headers=H, json={
        "modality": "text", "text": "抛洒物", "filters": {"task_ids": [task["id"]]},
    })
    assert r.status_code == 200
    assert r.json()["hits"]
    assert {h["task_id"] for h in r.json()["hits"]} == {task["id"]}

    r = client.post("/api/search", headers=H, json={
        "modality": "text", "text": "抛洒物", "filters": {"task_ids": ["task_missing"]},
    })
    assert r.status_code == 404


def test_search_rejects_tenant_identity_in_body(client: TestClient):
    login(client, *ADMIN)
    r = client.post("/api/search", headers=H, json={
        "modality": "text", "text": "抛洒物", "tenant_id": "t_x",
    })
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "tenant_in_body"


def test_search_validation_and_unavailable_modalities(client: TestClient):
    login(client, *ADMIN)
    r = client.post("/api/search", headers=H, json={"modality": "text", "text": ""})
    assert r.status_code == 400
    r = client.post("/api/search", headers=H, json={"modality": "image", "text": "x"})
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "unsupported_modality"
    r = client.post("/api/search", headers=H, json={
        "modality": "text", "text": "x", "filters": {"attributes": {"colour": ["white"]}},
    })
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "invalid_filter"
    r = client.post("/api/search", headers=H, json={"modality": "text", "text": "x", "top_k": 101})
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "validation_failed"


def test_deleted_task_disappears_from_search(client: TestClient):
    login(client, *ADMIN)
    user, task = seed_task(client)
    first = client.post("/api/search", headers=H, json={"modality": "text", "text": "抛洒物"})
    assert first.json()["hits"]

    db = client.app.state.db
    assert repo.soft_delete_task(db, user["tenant_id"], task["id"], user["id"]) is True

    after = client.post("/api/search", headers=H, json={"modality": "text", "text": "抛洒物"})
    assert after.status_code == 200
    assert after.json()["hits"] == []


def test_outbox_is_idempotent_and_index_status_complete(client: TestClient):
    from panoptes.retrieval import service as retrieval_service

    login(client, *ADMIN)
    _user, task = seed_task(client)
    db = client.app.state.db
    settings = client.app.state.settings

    first = retrieval_service.enqueue_task(db, task, settings=settings)
    second = retrieval_service.enqueue_task(db, task, settings=settings)
    assert first == second
    rows = db.query(
        "SELECT id FROM index_outbox WHERE tenant_id = ? AND task_id = ?",
        (task["tenant_id"], task["id"]),
    )
    assert len(rows) == 1

    # 检索会处理 pending outbox；同一任务不会重复计数。
    for _ in range(2):
        r = client.post("/api/search", headers=H, json={"modality": "text", "text": "抛洒物"})
        assert r.status_code == 200
    status = client.get(f"/api/index/status?task_id={task['id']}").json()
    assert status["complete"] is True
    assert status["indexed"]["events"] == 1


def test_report_only_task_is_searchable_without_fabricated_events(client: TestClient, tmp_path: Path):
    run_dir = tmp_path / "report_only"
    run_dir.mkdir()
    (run_dir / "player_package.json").write_text(json.dumps({
        "lang": "zh",
        "scenario_pack": "traffic@1.0",
        "video": {"video_id": "engine_x"},
        "events": [],
    }, ensure_ascii=False), encoding="utf-8")
    (run_dir / "report.md").write_text(
        "# 报告\n\n## 一、执行摘要\n未检出事件；本段仅用于验证报告文本可检索。\n",
        encoding="utf-8",
    )

    login(client, *ADMIN)
    _user, task = seed_task(client, run_dir=str(run_dir))
    r = client.post("/api/search", headers=H, json={"modality": "text", "text": "未检出"})
    assert r.status_code == 200
    data = r.json()
    assert data["hits"]
    assert all(h["content_type"] == "report_chunk" for h in data["hits"])
    status = client.get(f"/api/index/status?task_id={task['id']}").json()
    assert status["expected"]["events"] == 0
    assert status["indexed"]["events"] == 0
    assert status["complete"] is True

