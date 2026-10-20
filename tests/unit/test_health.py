"""健康检查：live/ready、worker 心跳新鲜度。"""

from __future__ import annotations

import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from panoptes.platform import health, repo  # noqa: E402
from panoptes.platform.db import Database  # noqa: E402
from panoptes.platform.storage import LocalStorage  # noqa: E402

pytestmark = pytest.mark.unit


def test_live_payload_has_uptime():
    payload = health.live_payload("1.0.0")
    assert payload["ok"] and payload["platform"]
    assert payload["uptime_s"] >= 0


def test_ready_ok_with_fresh_heartbeat(tmp_path: Path):
    db = Database(tmp_path / "t.db")
    storage = LocalStorage(tmp_path / "objects")
    health.heartbeat(db, "worker_1")
    code, payload = health.ready_payload(db, storage, embedded_worker=False)
    assert code == 200
    assert payload["checks"]["db"]["ok"] and payload["checks"]["storage"]["ok"]
    assert payload["checks"]["worker"]["ok"]


def test_ready_reports_stale_worker(tmp_path: Path):
    db = Database(tmp_path / "t.db")
    storage = LocalStorage(tmp_path / "objects")
    health.heartbeat(db, "worker_1")
    old = (datetime.now().astimezone() - timedelta(seconds=120)).isoformat(timespec="seconds")
    with db.tx() as cur:
        cur.execute("UPDATE worker_heartbeats SET heartbeat_at = ?", (old,))
    code, payload = health.ready_payload(db, storage, embedded_worker=False)
    assert code == 503
    assert payload["checks"]["worker"]["ok"] is False
    assert any("heartbeat" in n for n in payload["notes"])


def test_embedded_mode_does_not_require_beat(tmp_path: Path):
    db = Database(tmp_path / "t.db")
    storage = LocalStorage(tmp_path / "objects")
    code, payload = health.ready_payload(db, storage, embedded_worker=True)
    assert code == 200
    assert payload["checks"]["worker"].get("embedded") is True
