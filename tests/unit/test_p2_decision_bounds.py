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


def _normal_parsed():
    return SimpleNamespace(
        parse_failed=False, verdict="normal", confidence=0.9,
        entities=[], artifact_suspected=False,
    )


def _spike_pack():
    return SimpleNamespace(thresholds={"motion_escalate_min": 2.0, "low_confidence": 0.5})


def _cfg():
    return SimpleNamespace(strictness="standard")


def test_motion_spike_blocks_model_veto():
    """L0 标出显著运动、模型却判正常：必须升档测量，不能直接否决。"""
    from panoptes.models.candidate import Candidate, CandidateSource
    from panoptes.pipeline.p2_focus import _decide, evaluate_triggers

    cand = Candidate(
        t_start=2.5, t_end=7.5,
        source=CandidateSource.FREE_SIGNAL,
        motion_strength=2.56,
    )
    triggers = evaluate_triggers(
        _normal_parsed(), pack=_spike_pack(), cfg=_cfg(), candidate=cand,
    )
    assert GapTrigger.MOTION_SPIKE in triggers
    assert allowed_decisions(_normal_parsed(), triggers, LadderLevel.L3A) == ("escalate",)
    assert _decide(_normal_parsed(), triggers) == "escalate"
    assert decisive_trigger(triggers, LadderLevel.L3A) is GapTrigger.MOTION_SPIKE


def test_weak_motion_or_model_candidate_does_not_block_rejection():
    from panoptes.models.candidate import Candidate, CandidateSource
    from panoptes.pipeline.p2_focus import evaluate_triggers

    weak = Candidate(
        t_start=2.5, t_end=7.5,
        source=CandidateSource.FREE_SIGNAL,
        motion_strength=1.2,
    )
    model = Candidate(
        t_start=2.5, t_end=7.5,
        source=CandidateSource.MODEL_SWEEP,
        motion_strength=0.0,
    )
    for cand in (weak, model):
        triggers = evaluate_triggers(
            _normal_parsed(), pack=_spike_pack(), cfg=_cfg(), candidate=cand,
        )
        assert GapTrigger.MOTION_SPIKE not in triggers


def test_second_pass_candidate_keeps_motion_evidence():
    """长视频二遍回扫会把 source 改成 second_pass，但 L0 突变证据不能丢。"""
    from panoptes.models.candidate import Candidate, CandidateSource
    from panoptes.pipeline.p2_focus import evaluate_triggers

    refined = Candidate(
        t_start=2.5, t_end=7.5,
        source=CandidateSource.SECOND_PASS,
        motion_strength=2.56,
    )
    triggers = evaluate_triggers(
        _normal_parsed(), pack=_spike_pack(), cfg=_cfg(), candidate=refined,
    )
    assert GapTrigger.MOTION_SPIKE in triggers
