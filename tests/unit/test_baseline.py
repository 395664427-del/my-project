"""P6 T074–T077：参照基线四口径 / 不可比 / 样本不足 / 只写差异提示。"""

from __future__ import annotations

import pytest

from panoptes.agent.loop import baseline as base

_SCOPE = {"camera_id": "cam_1", "scene": "road_traffic",
          "time_band": "morning", "density_band": "low"}


def _rows(n: int = 30, value: int = 5) -> list[dict]:
    return [{"count": value + (index % 3), "dwell_s": 2.0, "speed": 10.0}
            for index in range(n)]


def test_ready_baseline_compares_and_writes_hints_only() -> None:
    baseline = base.build_baseline(_rows(), scope=_SCOPE, min_samples=30)
    current = {**_SCOPE, "count": 99, "dwell_s": 2.1, "speed": 10.0}
    result = base.difference_hints(current, baseline)
    assert result["comparable"] is True and result["status"] == "ok"
    assert result["differences"] and result["differences"][0]["metric"] == "count"
    assert "差异提示" in result["wording_zh"]
    assert "不是定性结论" in result["wording_zh"]
    base.assert_hint_only(result["wording_zh"])
    assert "异常" not in result["wording_zh"]


def test_scope_mismatch_says_no_comparable_baseline() -> None:
    baseline = base.build_baseline(_rows(), scope=_SCOPE, min_samples=30)
    current = {**_SCOPE, "camera_id": "cam_2", "count": 99}
    result = base.difference_hints(current, baseline)
    assert result["comparable"] is False
    assert result["status"] == "scope_mismatch"
    assert "无法建立可比基线" in result["wording_zh"]
    assert result["differences"] == []


def test_insufficient_samples_cannot_support_deviation() -> None:
    baseline = base.build_baseline(_rows(5), scope=_SCOPE, min_samples=30)
    result = base.difference_hints({**_SCOPE, "count": 99}, baseline)
    assert result["comparable"] is False
    assert result["status"] == "baseline_insufficient"
    assert "样本" in result["wording_zh"] and result["differences"] == []


def test_hint_gate_rejects_qualitative_terms() -> None:
    with pytest.raises(base.BaselineError):
        base.assert_hint_only("与基线相比 count 偏高，判定为异常")
    with pytest.raises(base.BaselineError):
        base.assert_hint_only("this is a violation")


def test_scope_requires_all_four_fields() -> None:
    with pytest.raises(base.BaselineError):
        base.build_baseline(_rows(), scope={"camera_id": "cam_1"})


def test_no_beyond_threshold_diff_still_not_normal() -> None:
    baseline = base.build_baseline(_rows(), scope=_SCOPE, min_samples=30)
    result = base.difference_hints({**_SCOPE, "count": 5, "speed": 10.0}, baseline)
    assert result["comparable"] is True and result["differences"] == []
    assert "不等于" in result["wording_zh"]


def test_compare_flow_short_circuits_on_scope_mismatch() -> None:
    calls: list[str] = []

    def retrieve(current):
        calls.append("retrieve")
        return [{"t": 1.0}]

    def measure(candidate):
        calls.append("measure")
        return {"count": 99}

    def focus(candidate, hints):
        calls.append("focus")
        return ["frame:1"]

    baseline = base.build_baseline(_rows(), scope=_SCOPE, min_samples=30)
    result = base.compare_flow({**_SCOPE, "camera_id": "cam_2"}, baseline,
                               retrieve=retrieve, measure=measure, focus=focus)
    assert result["comparable"] is False and result["status"] == "scope_mismatch"
    assert calls == ["retrieve"]  # 口径不过，测量与细看都不跑
    assert [step["op"] for step in result["steps"]] == ["retrieve", "scope_check"]


def test_compare_flow_runs_measure_then_focus_when_comparable() -> None:
    calls: list[str] = []

    def retrieve(current):
        calls.append("retrieve")
        return [{"t": 1.0}]

    def measure(candidate):
        calls.append("measure")
        return {"count": 99}

    def focus(candidate, hints):
        calls.append("focus")
        return ["frame:1"]

    baseline = base.build_baseline(_rows(), scope=_SCOPE, min_samples=30)
    result = base.compare_flow({**_SCOPE}, baseline, retrieve=retrieve,
                               measure=measure, focus=focus)
    assert result["comparable"] is True
    assert calls == ["retrieve", "measure", "focus"]
    assert result["evidence"] == ["frame:1"]
    assert "差异提示" in result["wording_zh"]
