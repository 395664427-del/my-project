"""043 T064: a scene mismatch is a capability gap, never a fixed executor mapping."""

from __future__ import annotations

from pathlib import Path

from panoptes.agent import scene_guard

REPO = Path(__file__).resolve().parents[2]


def test_indoor_and_other_return_capability_context_not_a_task() -> None:
    for domain in ("indoor_public", "other"):
        probe = {"domain": domain, "label_zh": "x", "label_en": "x", "evidence": "C"}
        got = scene_guard.scene_context(probe, pack_id="traffic")
        assert got["fit"] is False
        assert got["domain"] == domain
        assert got["used_domain_criteria"] is False
        assert "task" not in got
        assert "mode" not in got and "pack" not in got
        assert got["capability_gap"]["code"] == "capability_gap"
        assert got["capability_gap"]["kind"] == "scene_pack_mismatch"
        assert got["tool_context"]["executor_mapping"] is None
        assert got["tool_context"]["selection"] == "same_react_decides"
        assert "未使用任何领域判据" in got["note"]["zh"]
        assert "no domain criteria" in got["note"]["en"]
        assert got["label_zh"] and got["label_en"]


def test_rail_keeps_a_matching_pack() -> None:
    assert scene_guard.fit("rail_intrusion", "rail_transit") is True
    assert scene_guard.fit("traffic", "rail_transit") is False


def test_generic_fallback_is_removed_and_confirm_has_no_executor_override() -> None:
    assert not hasattr(scene_guard, "generic_fallback")
    source = (REPO / "src/panoptes/platform/agent_api.py").read_text(encoding="utf-8")
    assert "generic_fallback" not in source
    assert 'submit_override = {"mode": "scan", "pack": "generic"}' not in source
    assert "scene_guard.scene_context" in source
    assert '"capability_gap", 422' in source
