"""Run/step/decision 落库与引擎 JSONL 导入。"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from panoptes.platform import repo  # noqa: E402
from panoptes.platform.db import Database  # noqa: E402
from panoptes.platform.harness.runlog import (DbRunLog, JsonlRunLog, RunRecord,  # noqa: E402
                                               read_agent_run)


def _db() -> Database:
    tmp = Path(tempfile.mkdtemp()) / "agent.db"
    db = Database(tmp)
    with db.tx() as cur:
        cur.execute("INSERT INTO tenants (id, name, created_at)"
                    " VALUES ('t', 'T', '2026-10-20')")
        cur.execute("INSERT INTO users (id, tenant_id, username, password_hash, created_at)"
                    " VALUES ('u', 't', 'u', 'x', '2026-10-20')")
    return db


def _record(run_id: str = "r1") -> RunRecord:
    return RunRecord(id=run_id, role="opsis", engine_path="openjiuwen.ReActAgent",
                     tenant_id="t", user_id="u", task_id="task1", model="mock")


def test_db_runlog_roundtrip_and_counts():
    db = _db()
    log = DbRunLog(db)
    log.start(_record())
    log.step("r1", kind="tool", name="get_p2_evidence", status="ok",
             latency_ms=3.2, cost_kind="zero_token", summary="2 candidates")
    log.decision("r1", stage="P2", subject="c0", decision="escalate",
                 reason="suspected", triggers=["overlap_ambiguity"],
                 from_tier="L2", to_tier="L3c", evidence={"window": [1, 2]})
    log.finish("r1", "succeeded", usage={"input_tokens": 10, "output_tokens": 4})

    got = log.get("r1")
    assert got and got["status"] == "succeeded"
    assert got["usage"]["input_tokens"] == 10
    assert got["steps"][0]["name"] == "get_p2_evidence"
    assert got["decisions"][0]["triggers"] == ["overlap_ambiguity"]

    counts = log.counts("opsis")
    assert counts["runs"] == 1 and counts["ok"] == 1 and counts["failed"] == 0


def test_jsonl_runlog_roundtrip_and_import_is_idempotent():
    db = _db()
    path = Path(tempfile.mkdtemp()) / "agent_run.jsonl"
    log = JsonlRunLog(path)
    log.start(_record("r2"))
    log.step("r2", kind="tool", name="get_p2_evidence", status="ok", summary="1 candidate")
    log.decision("r2", stage="P2", subject="c0", decision="reject",
                 reason="normal", triggers=[], from_tier="L2", to_tier="",
                 evidence={"window": [3, 4]})
    log.finish("r2", "failed", failure_reason="timeout", usage={"usage_available": False})

    payload = read_agent_run(path)
    assert payload["run"]["status"] == "failed"
    assert payload["run"]["failure_reason"] == "timeout"
    assert len(payload["steps"]) == 1 and len(payload["decisions"]) == 1

    assert repo.import_agent_run(db, tenant_id="t", user_id="u",
                                 task_id="task1", payload=payload) == 2
    # 重复导入不翻倍
    assert repo.import_agent_run(db, tenant_id="t", user_id="u",
                                 task_id="task1", payload=payload) == 2
    runs = repo.list_agent_runs(db, "t", "u", task_id="task1")
    assert len(runs) == 1 and runs[0]["status"] == "failed"
    detail = repo.get_agent_run(db, "t", "u", "r2")
    assert detail["steps"][0]["seq"] == 1
    assert detail["decisions"][0]["evidence"]["window"] == [3, 4]


def test_import_refuses_cross_tenant_overwrite():
    db = _db()
    payload = {"run": _record("r3").as_dict(), "steps": [], "decisions": []}
    assert repo.import_agent_run(db, tenant_id="t", user_id="u",
                                 task_id="task1", payload=payload) == 0
    assert repo.import_agent_run(db, tenant_id="other", user_id="u",
                                 task_id="task1", payload=payload) == 0
    assert repo.get_agent_run(db, "other", "u", "r3") is None


def test_jsonl_without_run_end_is_marked_failed():
    path = Path(tempfile.mkdtemp()) / "agent_run.jsonl"
    log = JsonlRunLog(path)
    log.start(_record("r4"))
    log.step("r4", kind="tool", name="get_p2_evidence", status="ok")
    payload = read_agent_run(path)
    assert payload["run"]["status"] == "failed"
    assert "run_end" in payload["run"]["failure_reason"]
