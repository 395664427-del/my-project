"""030 契约：Playbook 运行事件必须可落库、可回放，且不因未知键丢字段。"""

from __future__ import annotations

from pathlib import Path

import pytest

from panoptes.agent import run_events
from panoptes.platform.db import Database

PLAYBOOK_TYPES = (
    "node.started",
    "node.finished",
    "node.degraded",
    "node.skipped",
    "deviation",
    "flow.finished",
    "claim.ceiling_rejected",
    "eval.started",
    "eval.sample.finished",
    "eval.finished",
)


def test_playbook_event_types_are_registered() -> None:
    missing = sorted(set(PLAYBOOK_TYPES) - run_events.EVENT_TYPES)
    assert missing == []


def test_playbook_events_append_without_round_and_keep_payload(tmp_path: Path) -> None:
    db = Database(tmp_path / "events.db")
    for index, event_type in enumerate(PLAYBOOK_TYPES, start=1):
        event = run_events.append(
            db,
            tenant_id="t1",
            user_id="u1",
            run_id="run_1",
            event_type=event_type,
            payload={
                "flow_id": "traffic.collision",
                "node_id": "report",
                "node_status": "ok",
                "claim_ceiling": "confirmed",
                "unwatched_ranges": [[0.0, 4.3], [17.5, 21.0]],
                "cost_usd": 0.0,
                "api_key": "must-not-leak",
                "prompt": "must-not-leak",
            },
        )
        assert event["seq"] == index
        assert event["round_index"] is None
        assert event["payload"]["flow_id"] == "traffic.collision"
        assert event["payload"]["unwatched_ranges"] == [[0.0, 4.3], [17.5, 21.0]]
        assert "api_key" not in event["payload"]
        assert "prompt" not in event["payload"]


def test_claim_ceiling_rejection_payload_is_readable(tmp_path: Path) -> None:
    db = Database(tmp_path / "events.db")
    event = run_events.append(
        db,
        tenant_id="t1",
        user_id="u1",
        run_id="run_1",
        event_type="claim.ceiling_rejected",
        payload={
            "claim_id": "clm_1",
            "requested_ceiling": "confirmed",
            "claim_ceiling": "suspected",
            "code": "claim_ceiling_exceeded",
            "node_id": "claim",
        },
    )
    assert event["payload"]["requested_ceiling"] == "confirmed"
    assert event["payload"]["claim_ceiling"] == "suspected"
    assert event["payload"]["code"] == "claim_ceiling_exceeded"


def test_round_events_still_require_round_index(tmp_path: Path) -> None:
    db = Database(tmp_path / "events.db")
    with pytest.raises(ValueError):
        run_events.append(
            db, tenant_id="t1", user_id="u1", run_id="run_1",
            event_type="round_started",
        )
    with pytest.raises(ValueError):
        run_events.append(
            db, tenant_id="t1", user_id="u1", run_id="run_1",
            event_type="unknown.event",
        )
