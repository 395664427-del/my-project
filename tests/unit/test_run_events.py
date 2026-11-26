from pathlib import Path

import pytest

from panoptes.agent import run_events
from panoptes.platform.db import Database


def test_events_are_append_only_sequenced_and_tenant_scoped(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.db")
    first = run_events.append(db, tenant_id="t1", user_id="u1", run_id="run_1",
                              event_type="run_accepted", payload={"status": "queued"})
    second = run_events.append(db, tenant_id="t1", user_id="u1", run_id="run_1",
                               event_type="answer_ready", payload={"answer_version": 1})
    assert (first["seq"], second["seq"]) == (1, 2)
    assert first["schema_version"] == "reasoning.run_event@1"
    assert first["round_index"] is None
    assert run_events.list_events(db, "t1", "u1", "run_1", after_seq=1) == [second]
    assert run_events.list_events(db, "t2", "u1", "run_1") == []


def test_event_payload_drops_sensitive_or_raw_fields(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.db")
    event = run_events.append(db, tenant_id="t1", user_id="u1", run_id="run_1",
                              event_type="observation_recorded", round_index=1,
                              payload={"observation_id": "obs_1", "api_key": "never", "prompt": "never"})
    assert event["payload"] == {"observation_id": "obs_1"}


def test_event_type_and_round_are_validated(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.db")
    with pytest.raises(ValueError):
        run_events.append(db, tenant_id="t1", user_id="u1", run_id="run_1",
                          event_type="round_started")
