"""T153 / FR-094：场景包不适配 -> 声明“未使用领域判据”并走通用扫描，不再 422。"""

from __future__ import annotations

from pathlib import Path

from panoptes.agent import scene_guard

REPO = Path(__file__).resolve().parents[2]


def test_indoor_and_other_fall_back_to_generic_scan() -> None:
    for domain in ("indoor_public", "other"):
        probe = {"domain": domain, "label_zh": "x", "label_en": "x", "evidence": "C"}
        got = scene_guard.generic_fallback(probe)
        assert got["fit"] is False
        assert got["domain"] == domain
        assert got["used_domain_criteria"] is False
        assert got["task"] == {"mode": "scan", "pack": "generic"}
        assert "未使用领域判据" in got["note"]["zh"]
        assert "No domain criteria" in got["note"]["en"]
        assert got["label_zh"] and got["label_en"]


def test_rail_keeps_a_matching_pack() -> None:
    assert scene_guard.fit("rail_intrusion", "rail_transit") is True
    assert scene_guard.fit("traffic", "rail_transit") is False


def test_confirm_endpoint_no_longer_rejects_the_scene() -> None:
    source = (REPO / "src/panoptes/platform/agent_api.py").read_text(encoding="utf-8")
    assert "generic_fallback" in source
    assert "only covers road traffic" not in source  # 旧的 422 文案已删除
    assert 'submit_override = {"mode": "scan", "pack": "generic"}' in source
