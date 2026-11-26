"""P0-7：作业 runner——取消停在一致状态、恢复从快照续跑。"""

from __future__ import annotations

import json
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from panoptes.agent.jobs import runner as jobs
from panoptes.agent.loop import service as investigation_service
from panoptes.agent.loop.state import InvestigationState


class FakeDB:
    """只实现 runner 用到的两种查询/写入。"""

    def __init__(self) -> None:
        self.jobs: dict[str, dict] = {}

    def one(self, sql: str, params: tuple = ()):
        if "FROM videos" in sql:
            return {"id": "v1"}
        if "SELECT status FROM investigation_jobs" in sql:
            return {"status": self.jobs[params[0]]["status"]}
        if "FROM investigation_jobs WHERE job_id" in sql:
            return self.jobs.get(params[0])
        return None

    @contextmanager
    def tx(self):
        class _Cur:
            def __init__(self, db):
                self.db = db

            def execute(self, sql, params=()):
                self.db.execute(sql, params)

        yield _Cur(self)

    def execute(self, sql: str, params: tuple = ()):
        if sql.startswith("INSERT INTO investigation_jobs"):
            job_id, inv, tenant, user = params[0], params[1], params[2], params[3]
            self.jobs[job_id] = {
                "job_id": job_id, "investigation_id": inv, "tenant_id": tenant,
                "user_id": user, "status": "queued", "params_json": params[4],
                "state_json": "", "error": "", "last_consistent_version": 0,
            }
        elif sql.startswith("UPDATE investigation_jobs SET status='running'"):
            self.jobs[params[3]]["status"] = "running"
        elif sql.startswith("UPDATE investigation_jobs SET status='cancelling'"):
            self.jobs[params[2]]["status"] = "cancelling"
        elif "state_json=?" in sql:
            self.jobs[params[3]]["state_json"] = params[0]
            self.jobs[params[3]]["last_consistent_version"] = params[1]
        elif sql.startswith("UPDATE investigation_jobs SET status=?"):
            self.jobs[params[3]]["status"] = params[0]
            self.jobs[params[3]]["error"] = params[1]


def _fake_state(version: int = 1):
    return SimpleNamespace(
        to_dict=lambda: {"state_version": version, "investigation_id": "inv_1"},
        raw={"state_version": version}, investigation_id="inv_1")


def _job(db: FakeDB) -> str:
    job_id = "job_1"
    db.jobs[job_id] = {
        "job_id": job_id, "investigation_id": "inv_1", "tenant_id": "t",
        "user_id": "u", "status": "queued", "params_json": json.dumps({
            "video_id": "v1", "question": "q", "preset": "standard", "lang": "zh",
            "max_steps": 4}),
        "state_json": "", "error": "", "last_consistent_version": 0,
    }
    return job_id


def test_create_job_persists_queued_job() -> None:
    db = FakeDB()
    info = jobs.create_job(db, tenant_id="t", user_id="u", video_id="v1",
                           question="q", preset="standard", lang="zh", max_steps=4)
    assert info["status"] == "queued" and info["resumable"] is True
    assert info["job_id"] in db.jobs
    assert db.jobs[info["job_id"]]["status"] == "queued"
    assert db.jobs[info["job_id"]]["investigation_id"] == info["investigation_id"]


def test_cancel_marks_cancelling(monkeypatch) -> None:
    db = FakeDB()
    job_id = _job(db)
    assert jobs.request_cancel(db, "t", "u", job_id) is True
    assert db.jobs[job_id]["status"] == "cancelling"
    # 终态不可再取消
    db.jobs[job_id]["status"] = "succeeded"
    assert jobs.request_cancel(db, "t", "u", job_id) is False


def test_run_job_stops_on_cancel_and_saves_state(monkeypatch) -> None:
    db = FakeDB()
    job_id = _job(db)

    def fake_run_once(**kwargs):
        state = _fake_state(2)
        kwargs["on_state"](state)          # 第一步已持久化
        db.jobs[job_id]["status"] = "cancelling"
        if kwargs["should_cancel"]():
            raise investigation_service.InvestigationCancelled("stop")
        return SimpleNamespace(state=state, investigation_id="inv_1")

    monkeypatch.setattr(investigation_service, "run_once", fake_run_once)
    out = jobs.run_job(db, settings=object(), job_id=job_id)
    assert out["status"] == "cancelled"
    assert db.jobs[job_id]["status"] == "cancelled"
    assert db.jobs[job_id]["state_json"], "取消前的一致快照必须保留"


def test_run_job_resumes_from_snapshot(monkeypatch) -> None:
    db = FakeDB()
    job_id = _job(db)
    db.jobs[job_id].update(status="queued", state_json=json.dumps({
        "state_version": 3, "investigation_id": "inv_1"}))
    monkeypatch.setattr(InvestigationState, "from_dict",
                        classmethod(lambda cls, payload: _fake_state(3)))
    seen: dict[str, object] = {}

    def fake_run_once(**kwargs):
        seen["initial_state"] = kwargs["initial_state"]
        return SimpleNamespace(state=_fake_state(4), investigation_id="inv_1")

    monkeypatch.setattr(investigation_service, "run_once", fake_run_once)
    out = jobs.run_job(db, settings=object(), job_id=job_id)
    assert out["status"] == "succeeded"
    assert seen["initial_state"] is not None, "必须从快照恢复，而不是从头再来"


def test_run_job_marks_failed_with_error(monkeypatch) -> None:
    db = FakeDB()
    job_id = _job(db)

    def boom(**kwargs):
        raise RuntimeError("model exploded")

    monkeypatch.setattr(investigation_service, "run_once", boom)
    out = jobs.run_job(db, settings=object(), job_id=job_id)
    assert out["status"] == "failed"
    assert "model exploded" in db.jobs[job_id]["error"]
