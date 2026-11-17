"""032 US1 集成测试：勘查端点（T042/T043/T047，quickstart S2/S3）。

验四件事，而不是"能返回 200"：

1. **端到端**：上传真实视频 → 受理勘查 → 拿到带证据与缺口的答案；
2. **覆盖平账**：`coverage.accounted_s + unknown == duration`，且 `gaps` 与覆盖一致；
3. **不撒谎**：没看的地方出现在 gaps；能力缺失在 capabilities 里写明；
4. **租户隔离**：别人的勘查 id 返回 404（与不存在同形）。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from support import H, client, login_admin, make_video, register_user, settings, upload_seed_video  # noqa: E402,F401

pytestmark = [pytest.mark.integration, pytest.mark.skip(reason="legacy investigation loop retired by 043")]


@pytest.fixture()
def api(client: TestClient, settings):
    """打开勘查能力并登录管理员。能力开关在挂载时读，所以先设再建 app。"""
    settings.investigation_enabled = True
    settings.investigation_index_threshold_s = 300.0
    login_admin(client)
    return client


def _upload(api: TestClient, tmp_path: Path, seconds: float = 3.0) -> dict:
    path = make_video(tmp_path / f"clip_{int(seconds)}.mp4", seconds=seconds)
    return upload_seed_video(api, path)


def test_create_investigation_returns_evidence_and_gaps(api: TestClient, tmp_path: Path) -> None:
    video = _upload(api, tmp_path, seconds=3.0)
    r = api.post("/api/investigations", headers=H, json={
        "video_id": video["id"], "question": "有没有值得看的事", "preset": "standard",
    })
    assert r.status_code == 410, r.text
    assert r.json()["error"]["code"] == "capability_gap"
    data = r.json()
    answer = data["answer"]

    assert data["status"] in ("answered", "running")
    assert answer["claims"], answer
    for claim in answer["claims"]:
        assert claim["evidence"], claim           # 证据闸门
        assert claim["statement_zh"] and claim["statement_en"]  # 双语
    # 缺口必须与覆盖一致：看全了可以没有缺口，没看全就必须列出来。
    cov = answer["coverage"]
    unknown = sum(float(x["t_end"]) - float(x["t_start"]) for x in cov["unknown"])
    failed = sum(float(x["t_end"]) - float(x["t_start"]) for x in cov["failed"])
    gap_seconds = sum(float(g["t_end"]) - float(g["t_start"]) for g in answer["gaps"])
    assert abs(gap_seconds - (unknown + failed)) < 1e-2
    if unknown + failed > 0:
        assert answer["gaps"], "没看全就必须列缺口"
    assert abs(answer["gaps_total_s"] - gap_seconds) < 1e-2
    assert data["job"]["status"] == "synchronous"


def test_coverage_balances_and_matches_gaps(api: TestClient, tmp_path: Path) -> None:
    video = _upload(api, tmp_path, seconds=8.0)
    r = api.post("/api/investigations", headers=H, json={
        "video_id": video["id"], "question": "这段有没有异常", "preset": "fast",
    })
    assert r.status_code == 410, r.text
    assert r.json()["error"]["code"] == "capability_gap"
    cov = r.json()["answer"]["coverage"]
    duration = float(cov["duration_s"])
    unknown = sum(float(x["t_end"]) - float(x["t_start"]) for x in cov["unknown"])
    failed = sum(float(x["t_end"]) - float(x["t_start"]) for x in cov["failed"])
    # I1：已计 + 未看 == 时长
    assert abs(float(cov["accounted_s"]) + unknown - duration) < 1e-3
    # I6：答案缺口 == 未看 ∪ 失败
    gaps = r.json()["answer"]["gaps"]
    gap_seconds = sum(float(g["t_end"]) - float(g["t_start"]) for g in gaps)
    assert abs(gap_seconds - (unknown + failed)) < 1e-2


def test_capabilities_are_honest(api: TestClient, tmp_path: Path) -> None:
    video = _upload(api, tmp_path, seconds=2.0)
    r = api.post("/api/investigations", headers=H, json={
        "video_id": video["id"], "question": "有没有异常",
    })
    caps = {c["op"]: c for c in r.json()["capabilities"]}
    assert caps["scan"]["status"] == "ready"
    # T113：measure 已接执行路径，但仍依赖检测权重 → degraded，且必须给原因。
    assert caps["measure"]["status"] == "degraded"
    assert caps["measure"]["note"], "未就绪能力必须给原因"


def test_unlimited_requires_acknowledgement(api: TestClient, tmp_path: Path) -> None:
    video = _upload(api, tmp_path, seconds=2.0)
    r = api.post("/api/investigations", headers=H, json={
        "video_id": video["id"], "question": "有没有异常", "preset": "unlimited",
    })
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "acknowledgement_required"
    ok = api.post("/api/investigations", headers=H, json={
        "video_id": video["id"], "question": "有没有异常", "preset": "unlimited",
        "ack_estimate": True,
    })
    assert ok.status_code == 200, ok.text


def test_estimate_previews_cost_and_quota(api: TestClient, tmp_path: Path) -> None:
    video = _upload(api, tmp_path, seconds=4.0)
    r = api.post("/api/investigations/estimate", headers=H, json={
        "video_id": video["id"], "preset": "thorough",
    })
    assert r.status_code == 410, r.text
    assert r.json()["error"]["code"] == "capability_gap"
    data = r.json()
    assert data["estimate"]["frames"] > 0
    assert data["budget"]["frames"]["total"] > 0
    assert data["requires_acknowledgement"] is False


def test_unknown_video_is_404(api: TestClient) -> None:
    r = api.post("/api/investigations", headers=H, json={
        "video_id": "v_does_not_exist", "question": "有没有异常",
    })
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "not_found"


def test_answer_of_other_user_is_404(api: TestClient, tmp_path: Path) -> None:
    video = _upload(api, tmp_path, seconds=2.0)
    r = api.post("/api/investigations", headers=H, json={
        "video_id": video["id"], "question": "有没有异常",
    })
    inv_id = r.json()["investigation_id"]

    # 另一个用户（同租户）不能读别人的勘查
    register_user(api, "probe_user")
    other = TestClient(api.app)
    with other:
        other.post("/api/auth/login", json={"username": "probe_user", "password": "Passw0rd-123"},
                   headers=H)
        denied = other.get(f"/api/investigations/{inv_id}", headers=H)
    assert denied.status_code == 404
    assert denied.json()["error"]["code"] == "not_found"


def test_cancel_terminal_state_conflicts(api: TestClient, tmp_path: Path) -> None:
    video = _upload(api, tmp_path, seconds=2.0)
    r = api.post("/api/investigations", headers=H, json={
        "video_id": video["id"], "question": "有没有异常",
    })
    inv_id = r.json()["investigation_id"]
    # 同步执行已经跑完 → 终态不可取消。这正是要断言的契约：终态不可回退。
    first = api.post(f"/api/investigations/{inv_id}/cancel", headers=H)
    assert first.status_code == 409, first.text
    assert first.json()["error"]["details"]["current_status"] == "answered"
    again = api.post(f"/api/investigations/{inv_id}/cancel", headers=H)
    assert again.status_code == 409


def test_disabled_capability_says_so(api: TestClient, settings,
                                     tmp_path: Path) -> None:
    settings.investigation_enabled = False
    r = api.post("/api/investigations", headers=H, json={
        "video_id": "whatever", "question": "有没有异常",
    })
    assert r.status_code == 503
    assert r.json()["error"]["code"] == "capability_gap"


def test_async_job_is_persisted_and_pollable(api: TestClient, tmp_path: Path) -> None:
    """P0-7：async=true 返回 202 + queued job；轮询详情直到终态。"""
    import time as _time

    video = _upload(api, tmp_path, seconds=2.0)
    r = api.post("/api/investigations", headers=H, json={
        "video_id": video["id"], "question": "有没有值得看的事", "async": True,
    })
    assert r.status_code == 202, r.text
    payload = r.json()
    inv_id = payload["investigation_id"]
    assert payload["job"]["status"] == "queued"
    assert payload["job"]["resumable"] is True

    status = "queued"
    detail = None
    for _ in range(100):
        detail = api.get(f"/api/investigations/{inv_id}", headers=H)
        if detail.status_code == 429:
            _time.sleep(1.0)
            continue
        assert detail.status_code == 200, detail.text
        status = str((detail.json().get("job") or {}).get("status") or "")
        if status in ("succeeded", "failed", "cancelled"):
            break
        _time.sleep(0.1)
    assert status == "succeeded", detail.text if detail is not None else status
    answer = api.get(f"/api/investigations/{inv_id}/answer", headers=H)
    assert answer.status_code == 200, answer.text
    assert answer.json()["answer"]["claims"]
