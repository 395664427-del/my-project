"""T120 / FR-069：学习闭环总开关（关闭即回出厂行为，历史不删除）。"""

from __future__ import annotations

import pytest

from panoptes.agent.loop import learning


def test_enabled_by_default(monkeypatch) -> None:
    monkeypatch.delenv("PANOPTES_LEARNING_OFF", raising=False)
    assert learning.enabled() is True


@pytest.mark.parametrize("value", ["0", "false", "OFF", " off "])
def test_explicit_off_values_disable(monkeypatch, value) -> None:
    monkeypatch.setenv("PANOPTES_LEARNING_OFF", value)
    assert learning.enabled() is False


def test_typo_does_not_silently_disable(monkeypatch) -> None:
    monkeypatch.setenv("PANOPTES_LEARNING_OFF", "of")  # 拼错
    assert learning.enabled() is True


def test_settings_override_env(monkeypatch) -> None:
    monkeypatch.setenv("PANOPTES_LEARNING_OFF", "1")
    assert learning.enabled(type("S", (), {"learning_off": True})()) is False
    monkeypatch.delenv("PANOPTES_LEARNING_OFF", raising=False)
    assert learning.enabled(type("S", (), {"learning_off": False})()) is True


def test_active_cases_are_empty_when_disabled(monkeypatch) -> None:
    store = learning.LearningStore()
    case = learning.propose(
        "negative_memory",
        payload={"window": [0, 5]},
        provenance={"run_id": "run_1", "investigation_id": "inv_1",
                    "evidence_ids": ["obs_1"], "version": 1},
        scope={"video_id": "v1"}, reason_zh="无异常", reason_en="no anomaly",
        index_generation="gen_test_v1")
    store.add(case)
    store.approve(case["case_id"], reviewer="tester",
                  approval_scope={"video_id": "v1"})
    store.activate(case["case_id"], current_index_generation="gen_test_v1",
                   actor="tester")
    assert learning.active_cases(store, current_index_generation="gen_test_v1")
    monkeypatch.setenv("PANOPTES_LEARNING_OFF", "off")
    assert learning.active_cases(store) == []
