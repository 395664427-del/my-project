"""撤回传播（033 T118 / FR-061）：检索、后续勘查、报告三处都不能再"挂着"。

三处断言：

1. **检索**：`agent.memory_recall` 已有的 `NOT EXISTS`（T105）；
2. **后续勘查**：`evidence.memory.list_negative_findings` 读路径也必须过滤（本轮补齐）；
3. **报告**：`reasoning_reports.status` 标 `stale`；任务目录写 `report.stale.json`，
   **不改写历史正文**、不假装已重新生成。

另测端点：`POST /api/agent/memory/withdraw`（鉴权、422、租户隔离）。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from panoptes.agent import memory_provenance as provenance
from panoptes.evidence import memory as memory_mod
from panoptes.platform import memory_withdraw, repo
from panoptes.platform.config import PlatformSettings
from panoptes.platform.db import Database
from support import H, client, login_admin, settings  # noqa: E402,F401

pytestmark = pytest.mark.contract

COVERAGE = {
    "scanned_ranges": [[0.0, 5.0]],
    "unscanned_ranges": [],
    "sampling": {"fps": 2.0},
    "index_version": "idx_v1",
}


def _setup(tmp_path: Path) -> dict:
    db = Database(tmp_path / "t.db")
    tenant = repo.create_tenant(db, "甲")
    user = repo.create_user(db, tenant_id=tenant["id"], username="u1",
                            password="Passw0rd-123")
    other = repo.create_tenant(db, "乙")
    other_user = repo.create_user(db, tenant_id=other["id"], username="u2",
                                  password="Passw0rd-123")
    video = repo.create_video(db, tenant_id=tenant["id"], user_id=user["id"],
                              name="a.mp4", rel_path="uploads/a.mp4",
                              size_bytes=1, probe={})
    finding = memory_mod.make_record(
        tenant_id=tenant["id"], user_id=user["id"], kind="negative",
        video_id=video["id"], summary_zh="该段时间没有异常", summary_en="nothing here",
        evidence_ids=["obs_1"], scope_time={"start_s": 1.0, "end_s": 5.0},
        coverage=COVERAGE)
    memory_mod.write_negative(db, finding)
    other_finding = memory_mod.make_record(
        tenant_id=other["id"], user_id=other_user["id"], kind="negative",
        video_id=video["id"], summary_zh="另一租户没有异常", summary_en="other tenant",
        evidence_ids=["obs_2"], scope_time={"start_s": 1.0, "end_s": 5.0},
        coverage=COVERAGE)
    memory_mod.write_negative(db, other_finding)
    return {"db": db, "tenant": tenant, "user": user, "other": other,
            "other_user": other_user, "video": video, "finding": finding,
            "other_finding": other_finding}


def _insert_report(db: Database, *, tenant_id: str, user_id: str, report_id: str,
                   body: str, status: str = "ready", version: int = 1) -> None:
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO reasoning_reports (report_id, report_version, report_run_id,"
            " run_id, tenant_id, user_id, answer_version, snapshot_id, template_id,"
            " report_json, status, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (report_id, version, f"run_{report_id}", f"run_{report_id}",
             tenant_id, user_id, 1, f"snap_{report_id}", "generic",
             json.dumps({"statements": [{"text": body}]}, ensure_ascii=False),
             status, "2026-11-11T00:00:00Z"))


def _seed_task(db: Database, tmp_path: Path, *, tenant_id: str, user_id: str,
               video_id: str, report_text: str, name: str) -> tuple[dict, Path]:
    task = repo.create_task(
        db, tenant_id=tenant_id, user_id=user_id, video_id=video_id, mode="analyze",
        concern="", pack="traffic", strictness="normal", lang="zh",
        model_source="user", model_label="x", model_fast="f", model_strong="s")
    run_dir = tmp_path / f"run_{name}"
    run_dir.mkdir()
    (run_dir / "report.md").write_text(report_text, encoding="utf-8")
    (run_dir / "report.en.md").write_text(report_text, encoding="utf-8")
    repo.update_task(db, task["id"], run_dir=str(run_dir), status="succeeded")
    return task, run_dir


def test_negative_memory_read_path_filters_withdrawn(tmp_path: Path) -> None:
    ctx = _setup(tmp_path)
    db, tenant, user = ctx["db"], ctx["tenant"], ctx["user"]
    finding = ctx["finding"]
    assert len(memory_mod.list_negative_findings(
        db, tenant["id"], user["id"], video_id=ctx["video"]["id"])) == 1

    memory_withdraw.withdraw_and_propagate(
        db, PlatformSettings(var_dir=tmp_path / "var", repo_root=tmp_path),
        tenant_id=tenant["id"], user_id=user["id"], kind="negative",
        record_id=finding["record_id"], reason="判据变了")

    assert memory_mod.list_negative_findings(
        db, tenant["id"], user["id"], video_id=ctx["video"]["id"]) == []
    # 跨租户不受影响（同形记录不同属主）。
    assert len(memory_mod.list_negative_findings(
        db, ctx["other"]["id"], ctx["other_user"]["id"],
        video_id=ctx["video"]["id"])) == 1


def test_reasoning_reports_marked_stale_only_when_matching(tmp_path: Path) -> None:
    ctx = _setup(tmp_path)
    db, tenant, user = ctx["db"], ctx["tenant"], ctx["user"]
    finding_id = ctx["finding"]["record_id"]
    _insert_report(db, tenant_id=tenant["id"], user_id=user["id"],
                   report_id="rep_hit", body=f"报告引用了 {finding_id}")
    _insert_report(db, tenant_id=tenant["id"], user_id=user["id"],
                   report_id="rep_clean", body="报告没有引用任何负记忆")

    out = memory_withdraw.withdraw_and_propagate(
        db, PlatformSettings(var_dir=tmp_path / "var", repo_root=tmp_path),
        tenant_id=tenant["id"], user_id=user["id"], kind="negative",
        record_id=finding_id)

    rows = {row["report_id"]: row for row in db.query(
        "SELECT report_id, status FROM reasoning_reports WHERE tenant_id = ?",
        (tenant["id"],))}
    assert rows["rep_hit"]["status"] == "stale"
    assert rows["rep_clean"]["status"] == "ready"
    assert [item["report_id"] for item in out["propagation"]["reasoning_reports"]] == ["rep_hit"]
    assert out["propagation"]["rerun_required"] is True


def test_task_reports_get_stale_marker_without_rewriting(tmp_path: Path) -> None:
    ctx = _setup(tmp_path)
    db, tenant, user, video = ctx["db"], ctx["tenant"], ctx["user"], ctx["video"]
    finding_id = ctx["finding"]["record_id"]
    _, run_dir = _seed_task(db, tmp_path, tenant_id=tenant["id"], user_id=user["id"],
                            video_id=video["id"],
                            report_text=f"本报告依赖 {finding_id}", name="hit")
    _, clean_dir = _seed_task(db, tmp_path, tenant_id=tenant["id"], user_id=user["id"],
                              video_id=video["id"], report_text="无关报告", name="clean")

    memory_withdraw.withdraw_and_propagate(
        db, PlatformSettings(var_dir=tmp_path / "var", repo_root=tmp_path),
        tenant_id=tenant["id"], user_id=user["id"], kind="negative",
        record_id=finding_id)

    marker = json.loads((run_dir / memory_withdraw.MARKER).read_text(encoding="utf-8"))
    assert marker["stale"] is True
    assert marker["record_id"] == finding_id
    assert "report.md" in marker["matched_files"]
    assert marker["note_zh"] and marker["note_en"]
    # 历史正文不被改写（只加标记）。
    assert f"本报告依赖 {finding_id}" in (run_dir / "report.md").read_text(encoding="utf-8")
    assert not (clean_dir / memory_withdraw.MARKER).exists()


def test_withdrawal_is_idempotent_and_reports_propagation(tmp_path: Path) -> None:
    ctx = _setup(tmp_path)
    db, tenant, user = ctx["db"], ctx["tenant"], ctx["user"]
    finding_id = ctx["finding"]["record_id"]
    _insert_report(db, tenant_id=tenant["id"], user_id=user["id"],
                   report_id="rep_hit", body=finding_id)
    cfg = PlatformSettings(var_dir=tmp_path / "var", repo_root=tmp_path)
    first = memory_withdraw.withdraw_and_propagate(
        db, cfg, tenant_id=tenant["id"], user_id=user["id"], kind="negative",
        record_id=finding_id)
    second = memory_withdraw.withdraw_and_propagate(
        db, cfg, tenant_id=tenant["id"], user_id=user["id"], kind="negative",
        record_id=finding_id)
    assert first["withdrawn"] is True and second["already"] is True
    assert second["propagation"]["reasoning_reports"][0]["already_stale"] is True
    assert len(provenance.list_withdrawals(
        db, tenant_id=tenant["id"], user_id=user["id"])) == 1


# ---------------------------------------------------------------------------
# 端点
# ---------------------------------------------------------------------------

def _admin(client: TestClient) -> dict:
    return dict(client.app.state.db.one(
        "SELECT id, tenant_id FROM users WHERE username = ?", ("jamespang",)))


def _seed_finding_for_admin(client: TestClient) -> dict:
    from panoptes.agent import memory_provenance as provenance_mod

    db = client.app.state.db
    admin = _admin(client)
    video = repo.create_video(db, tenant_id=admin["tenant_id"], user_id=admin["id"],
                              name="a.mp4", rel_path="uploads/a.mp4", size_bytes=1, probe={})
    finding = memory_mod.make_record(
        tenant_id=admin["tenant_id"], user_id=admin["id"], kind="negative",
        video_id=video["id"], summary_zh="没有异常", summary_en="nothing",
        evidence_ids=["obs_1"], coverage=COVERAGE)
    memory_mod.write_negative(db, finding)
    return finding


def test_withdraw_endpoint_requires_auth(client: TestClient) -> None:
    r = client.post("/api/agent/memory/withdraw", headers=H,
                    json={"kind": "negative", "record_id": "nf_x"})
    assert r.status_code == 401


def test_withdraw_endpoint_propagates(client: TestClient) -> None:
    login_admin(client)
    finding = _seed_finding_for_admin(client)
    admin = _admin(client)
    _insert_report(client.app.state.db, tenant_id=admin["tenant_id"], user_id=admin["id"],
                   report_id="rep_hit", body=f"引用了 {finding['record_id']}")
    r = client.post("/api/agent/memory/withdraw", headers=H,
                    json={"kind": "negative", "record_id": finding["record_id"],
                          "reason": "人工复核撤回"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["withdrawn"] is True
    assert body["propagation"]["recall_filtered"] is True
    assert body["propagation"]["rerun_required"] is True
    assert [row["report_id"] for row in body["propagation"]["reasoning_reports"]] == ["rep_hit"]
    # 检索侧已过滤。
    db = client.app.state.db
    assert memory_mod.list_negative_findings(
        db, admin["tenant_id"], admin["id"]) == []
    repeated = client.post("/api/agent/memory/withdraw", headers=H,
                           json={"kind": "negative", "record_id": finding["record_id"],
                                 "reason": "重复请求不得新增事实或改写首次原因"})
    assert repeated.status_code == 200, repeated.text
    assert repeated.json()["already"] is True
    assert len(provenance.list_withdrawals(
        db, tenant_id=admin["tenant_id"], user_id=admin["id"])) == 1


def test_withdraw_endpoint_rejects_unknown_kind(client: TestClient) -> None:
    login_admin(client)
    finding = _seed_finding_for_admin(client)
    r = client.post("/api/agent/memory/withdraw", headers=H,
                    json={"kind": "face", "record_id": finding["record_id"]})
    assert r.status_code == 422, r.text
    assert "unsupported_kind" in r.text


def test_withdraw_endpoint_missing_and_foreign_are_same_404(client: TestClient) -> None:
    """043 T095: existence and ownership are checked before appending a withdrawal."""
    login_admin(client)
    admin = _admin(client)
    db = client.app.state.db
    other_tenant = repo.create_tenant(db, "外部租户")
    other_user = repo.create_user(
        db, tenant_id=other_tenant["id"], username="outsider",
        password="Passw0rd-123")
    video = repo.create_video(
        db, tenant_id=other_tenant["id"], user_id=other_user["id"],
        name="foreign.mp4", rel_path="uploads/foreign.mp4", size_bytes=1, probe={})
    foreign = memory_mod.make_record(
        tenant_id=other_tenant["id"], user_id=other_user["id"], kind="negative",
        video_id=video["id"], summary_zh="他人记忆", summary_en="foreign memory",
        evidence_ids=["obs_foreign"], coverage=COVERAGE, record_id="mem_foreign_404")
    memory_mod.write_negative(db, foreign)

    missing = client.post(
        "/api/agent/memory/withdraw", headers=H,
        json={"kind": "negative", "record_id": "mem_missing_404"})
    foreign_response = client.post(
        "/api/agent/memory/withdraw", headers=H,
        json={"kind": "negative", "record_id": foreign["record_id"]})
    assert missing.status_code == foreign_response.status_code == 404
    assert missing.json() == foreign_response.json()
    # Neither failed request can append a fact or affect the foreign owner's read model.
    assert provenance.list_withdrawals(
        db, tenant_id=admin["tenant_id"], user_id=admin["id"]) == []
    assert memory_mod.list_negative_findings(
        db, other_tenant["id"], other_user["id"], video_id=video["id"])
