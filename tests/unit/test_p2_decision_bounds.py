"""P2 裁决的硬边界：触发器选择与允许集合（不依赖视频/网络）。"""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from panoptes.models.candidate import GapTrigger, LadderLevel  # noqa: E402
from panoptes.pipeline.p2_focus import allowed_decisions, decisive_trigger  # noqa: E402


def test_decisive_trigger_matches_target_level_not_first_trigger():
    triggers = [GapTrigger.ENTITY_UNCLEAR, GapTrigger.GAP_APPROACHING_ZERO]
    assert decisive_trigger(triggers, LadderLevel.L3A) is GapTrigger.GAP_APPROACHING_ZERO
    assert decisive_trigger(triggers, LadderLevel.L2) is GapTrigger.ENTITY_UNCLEAR
    assert decisive_trigger([], LadderLevel.L3A) is None


def test_parse_failure_can_only_escalate():
    parsed = SimpleNamespace(parse_failed=True, verdict=None)
    assert allowed_decisions(parsed, [GapTrigger.PARSE_FAILED], None) == ("escalate",)


def test_contact_and_suspected_can_only_escalate():
    for verdict in ("contact", "suspected"):
        parsed = SimpleNamespace(parse_failed=False, verdict=verdict)
        assert allowed_decisions(parsed, [], LadderLevel.L3A) == ("escalate",)


def test_normal_without_upgrade_target_can_only_reject():
    parsed = SimpleNamespace(parse_failed=False, verdict="normal")
    assert allowed_decisions(parsed, [], None) == ("reject",)
    assert "escalate" in allowed_decisions(parsed, [], LadderLevel.L2)


def test_near_miss_with_gap_trigger_must_escalate():
    parsed = SimpleNamespace(parse_failed=False, verdict="near_miss")
    assert allowed_decisions(
        parsed, [GapTrigger.GAP_APPROACHING_ZERO], LadderLevel.L3A) == ("escalate",)
    assert "near_miss" in allowed_decisions(parsed, [], None)
