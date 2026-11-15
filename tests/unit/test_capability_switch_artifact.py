"""T141 / FR-099：能力开关关闭必须写进产物（计划/回答），不能静默禁用。"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from panoptes.agent import core

REPO = Path(__file__).resolve().parents[2]


def test_default_snapshot_has_no_disabled_ops(monkeypatch) -> None:
    monkeypatch.delenv("PANOPTES_CAP_SCAN", raising=False)
    snap = core._capability_snapshot(SimpleNamespace())
    assert snap["disabled"] == [] and snap["switches"] == []


def test_disabled_op_is_reported(monkeypatch) -> None:
    monkeypatch.setenv("PANOPTES_CAP_SCAN", "off")
    snap = core._capability_snapshot(None)
    assert "scan" in snap["disabled"]
    assert ("PANOPTES_CAP_SCAN", False) in snap["switches"]


def test_snapshot_is_written_to_routing() -> None:
    source = (REPO / "src/panoptes/agent/core.py").read_text(encoding="utf-8")
    assert 'routing_record["capabilities"] = capability_snapshot' in source
    assert 'plan_routing["capabilities"] = plan_capabilities' in source
