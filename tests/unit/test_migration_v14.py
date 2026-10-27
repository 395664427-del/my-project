from pathlib import Path

from panoptes.platform.db import Database


def test_v14_reasoning_tables_exist(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.db")
    assert db.one("SELECT MAX(version) AS v FROM schema_meta")["v"] >= 14
    for table in ("agent_run_events", "reasoning_answer_snapshots",
                  "reasoning_corrections", "evidence_artifacts",
                  "reasoning_reports", "reasoning_feedback", "improvement_releases"):
        assert db.one("SELECT name FROM sqlite_master WHERE type='table' AND name=?", (table,))
