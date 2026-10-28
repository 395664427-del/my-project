"""T066：FR-027 判据边界的确定性单测。

核心断言（防误定型）：**检出冲击型转折但间隙未归零 → 必须 `near_miss`，不得 `collision`**。
"画面重叠 ≠ 接触"（教训 11）与"检测不到 ≠ 没有"（宪法 V）是这条边界的两个物理依据。

导入方式：把仓库根的 `src/` 加入 sys.path（本仓库不装 editable，`.venv` 内无 pip）。
"""

from __future__ import annotations

import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
_SRC = str(_REPO_ROOT / "src")
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

from types import SimpleNamespace

import pytest

from panoptes.models.evidence import Measurement, MeasurementVerdict
from panoptes.pipeline.orchestrator import _infer_type_id
from panoptes.pipeline.verdict import measure_verdict

pytestmark = pytest.mark.unit


# ---------------------------------------------------------------------------
# 判据边界：碰撞必须同时满足"冲击转折 + 间隙归零"
# ---------------------------------------------------------------------------


def test_impact_without_gap_zero_is_near_miss_not_collision():
    """T066 的核心边界：冲击但间隙还剩 25px（画面已重叠、实际未接触）。"""
    verdict = measure_verdict(
        impact=True, gap_px_end=25.0, gap_series=[60.0, 40.0, 25.0]
    )
    assert verdict is MeasurementVerdict.NEAR_MISS
    assert verdict is not MeasurementVerdict.COLLISION


@pytest.mark.parametrize("gap_end", [2.5, 5.0, 40.0])
def test_any_gap_above_tolerance_blocks_collision(gap_end):
    assert (
        measure_verdict(impact=True, gap_px_end=gap_end, gap_series=[60.0, gap_end])
        is MeasurementVerdict.NEAR_MISS
    )


def test_collision_requires_both_impact_and_zeroed_gap():
    assert (
        measure_verdict(impact=True, gap_px_end=0.0, gap_series=[40.0, 20.0, 0.0])
        is MeasurementVerdict.COLLISION
    )
    assert (
        measure_verdict(impact=True, gap_px_end=1.5, gap_series=[40.0, 20.0, 1.5])
        is MeasurementVerdict.COLLISION
    )


def test_collision_uses_minimum_gap_when_vehicles_separate_after_impact():
    """撞上后两车分开：终点间隙重新变大，但最小间隙已经归零。"""
    assert (
        measure_verdict(
            impact=True,
            gap_px_end=180.0,
            gap_px_min=0.0,
            gap_series=[80.0, 0.0, 120.0, 180.0],
        )
        is MeasurementVerdict.COLLISION
    )


def test_gap_zero_tolerance_boundary_is_inclusive():
    assert measure_verdict(impact=True, gap_px_end=2.0) is MeasurementVerdict.COLLISION
    assert measure_verdict(impact=True, gap_px_end=2.5) is MeasurementVerdict.NEAR_MISS
    # 容差可调：收紧到 0.5px 后，2px 的残差就不再算归零
    assert (
        measure_verdict(impact=True, gap_px_end=2.0, gap_zero_tol=0.5)
        is MeasurementVerdict.NEAR_MISS
    )


def test_impact_without_gap_measurement_is_near_miss():
    """间隙没测到（低对比度退化）：缺证据 ≠ 无接触，只能交人工复核。"""
    assert measure_verdict(impact=True, gap_px_end=None) is MeasurementVerdict.NEAR_MISS
    assert (
        measure_verdict(impact=True, gap_px_end=None, gap_series=[])
        is MeasurementVerdict.NEAR_MISS
    )


def test_nan_gap_is_rejected_as_invalid_input():
    # nan 既不是"归零"也不是"未归零"，直接拒绝比静默当 0 安全
    with pytest.raises(ValueError):
        measure_verdict(impact=True, gap_px_end=float("nan"))


# ---------------------------------------------------------------------------
# 无冲击分支：险情 = 间隙未归零但急剧缩小；正常 = 平滑无突变
# ---------------------------------------------------------------------------


def test_sharp_shrink_without_impact_is_near_miss():
    # 相对口径：40 → 8（缩掉 80%）
    assert (
        measure_verdict(impact=False, gap_px_end=8.0, gap_series=[40.0, 30.0, 20.0, 8.0])
        is MeasurementVerdict.NEAR_MISS
    )


def test_tail_rate_can_trigger_near_miss_even_without_half_shrink():
    # 总缩幅只有 40%（未过半），但末段每帧掉 15px（趋势口径）→ 险情
    steep_tail = [100.0, 100.0, 100.0, 90.0, 75.0, 60.0]
    assert (
        measure_verdict(impact=False, gap_px_end=60.0, gap_series=steep_tail)
        is MeasurementVerdict.NEAR_MISS
    )
    # 首末值相近但末端平缓：两条路径都不成立 → 正常
    gentle_tail = [100.0, 95.0, 90.0, 85.0, 80.0, 78.0]
    assert (
        measure_verdict(impact=False, gap_px_end=78.0, gap_series=gentle_tail)
        is MeasurementVerdict.NORMAL
    )


def test_smooth_gap_is_normal():
    assert (
        measure_verdict(impact=False, gap_px_end=38.0, gap_series=[40.0, 39.0, 38.0])
        is MeasurementVerdict.NORMAL
    )
    assert measure_verdict(impact=False, gap_px_end=None) is MeasurementVerdict.NORMAL
    assert measure_verdict(impact=False, gap_px_end=None, gap_series=[]) is MeasurementVerdict.NORMAL


def test_zero_gap_without_impact_is_near_miss_not_normal():
    """规格边界取舍：间隙归零但无冲击转折（缓慢贴靠后停住）。

    FR-027 的碰撞要求"冲击转折 **且** 间隙归零"，缺转折不许收口成碰撞；
    而"间隙实测为 0"又绝不能报"正常"——落入中间档交人工，宁可多一次复核。
    """
    assert (
        measure_verdict(impact=False, gap_px_end=0.0, gap_series=[20.0, 10.0, 0.0])
        is MeasurementVerdict.NEAR_MISS
    )
    assert measure_verdict(impact=False, gap_px_end=0.0) is MeasurementVerdict.NEAR_MISS


def test_series_only_shrink_is_detected_without_end_value():
    assert (
        measure_verdict(impact=False, gap_px_end=None, gap_series=[50.0, 30.0, 10.0])
        is MeasurementVerdict.NEAR_MISS
    )


# ---------------------------------------------------------------------------
# 与证据链模型的契约（FR-028 的字段可装配性）与通道纪律
# ---------------------------------------------------------------------------


def test_measurement_model_accepts_verdict_outputs():
    verdict = measure_verdict(impact=True, gap_px_end=0.0, gap_series=[40.0, 12.0, 0.0])
    measurement = Measurement(
        method="template_match+phase_correlate+gap_scan",
        verdict=verdict,
        dx_series=[6.0, 6.0, 6.0, 0.0],
        gap_series=[40.0, 12.0, 0.0],
        gap_px_end=0.0,
        impact_detected=True,
        confidence=0.9,
        notes="",
    )
    assert measurement.is_decisive is True
    assert measurement.verdict is MeasurementVerdict.COLLISION


def test_verdict_values_stay_within_physical_enum():
    """通道纪律：判据只允许输出三个物理结论，不得夹带领域事件名（宪法 Principle II）。"""
    allowed = {"collision", "near_miss", "normal"}
    cases = [
        dict(impact=True, gap_px_end=0.0),
        dict(impact=True, gap_px_end=30.0),
        dict(impact=True, gap_px_end=None),
        dict(impact=False, gap_px_end=2.0, gap_series=[40.0, 2.0]),
        dict(impact=False, gap_px_end=39.0, gap_series=[40.0, 39.0]),
        dict(impact=False, gap_px_end=None, gap_series=None),
    ]
    for kwargs in cases:
        verdict = measure_verdict(**kwargs)
        assert isinstance(verdict, MeasurementVerdict)
        assert verdict.value in allowed
        # 判据本身不得出现"事故/追尾"这类领域措辞（宪法 Principle II 通道纪律）
        assert "事故" not in verdict.value and "追尾" not in verdict.value


def test_normal_measurement_does_not_become_an_event():
    """测量收口为 normal 时不得产出事件（曾把整段候选窗误报成 abnormal_stop）。"""
    normal = SimpleNamespace(measurement=SimpleNamespace(verdict=MeasurementVerdict.NORMAL))
    assert _infer_type_id(None, normal, None) == ""
    # P3 解析失败时即使测量正常，也不能产出事件
    assert _infer_type_id(None, normal, SimpleNamespace(verdict="contact", parse_failed=True)) == ""
    # P3 明确说接触/险情、测量却正常：只能以险情疑似登记，绝不升级为碰撞
    assert _infer_type_id(None, normal, SimpleNamespace(verdict="contact", parse_failed=False)) == "near_miss"

    # 没有测量时：只有 P3 明确说 contact/near_miss 才允许按险情疑似登记
    assert _infer_type_id(None, None, SimpleNamespace(verdict="normal", parse_failed=False)) == ""
    assert _infer_type_id(None, None, SimpleNamespace(verdict="contact", parse_failed=False)) == "near_miss"
    assert _infer_type_id(None, None, SimpleNamespace(verdict=None, parse_failed=False)) == ""


def test_collision_and_near_miss_measurements_map_to_event_types():
    collision = SimpleNamespace(measurement=SimpleNamespace(verdict=MeasurementVerdict.COLLISION))
    near = SimpleNamespace(measurement=SimpleNamespace(verdict=MeasurementVerdict.NEAR_MISS))
    assert _infer_type_id(None, collision, None) == "collision"
    assert _infer_type_id(None, near, None) == "near_miss"


def test_verdict_is_deterministic():
    kwargs = dict(impact=True, gap_px_end=12.0, gap_series=[40.0, 30.0, 20.0, 12.0])
    assert measure_verdict(**kwargs) is measure_verdict(**kwargs)


def test_verdict_rejects_bad_parameters():
    with pytest.raises(ValueError):
        measure_verdict(impact=True, gap_px_end=1.0, gap_zero_tol=-1.0)
    with pytest.raises(ValueError):
        measure_verdict(impact=True, gap_px_end=1.0, shrink_ratio=1.0)
