"""033 T025：BUILD 质量门（时基漂移 <1 帧 / 镜头覆盖 100% / 轨迹连续率 / OCR 置信）。"""

from __future__ import annotations

import json

import pytest

from panoptes.catalog.quality import (
    CHECK_NAMES,
    OCR_CONFIDENCE,
    SHOT_COVERAGE,
    TIMEBASE_DRIFT,
    TRACK_CONTINUITY,
    QualityCheck,
    check_ocr_confidence,
    check_shot_coverage,
    check_timebase_drift,
    check_track_continuity,
    gate,
)

FRAME = 1 / 30  # 30fps：一帧 ≈ 0.0333s


def _passing_checks() -> list[QualityCheck]:
    return [
        check_timebase_drift(0.001, FRAME),
        check_shot_coverage(600.0, 600.0),
        check_track_continuity(0.9, 0.8),
        check_ocr_confidence([0.9, 0.8, 0.7], 0.6),
    ]


# -- 时基漂移 ----------------------------------------------------------

def test_timebase_drift_must_stay_under_one_frame() -> None:
    ok = check_timebase_drift(0.99 * FRAME, FRAME)
    assert ok.ok is True
    assert ok.value == pytest.approx(0.99, abs=1e-3) and ok.threshold == 1.0
    assert ok.unit == "frame" and "1 帧" in ok.note_zh and "<1 frame" in ok.note_en
    # 恰好一帧不过（门槛是严格小于）
    exactly = check_timebase_drift(FRAME, FRAME)
    assert exactly.ok is False and exactly.value == pytest.approx(1.0, abs=1e-9)
    assert check_timebase_drift(-2 * FRAME, FRAME).ok is False


def test_timebase_drift_missing_or_invalid_input_is_failed() -> None:
    for drift, frame in ((None, FRAME), (0.1, None), (0.1, 0.0), (0.1, -1.0)):
        check = check_timebase_drift(drift, frame)
        assert check.ok is False
        assert check.value is None  # 没测出来就写 None，不写 0
        assert check.note_zh and check.note_en


# -- 镜头覆盖 ----------------------------------------------------------

def test_shot_coverage_requires_full_coverage() -> None:
    full = check_shot_coverage(600.0, 600.0)
    assert full.ok is True and full.value == 1.0 and full.threshold == 1.0
    short = check_shot_coverage(599.9, 600.0)
    assert short.ok is False and short.value == pytest.approx(0.999833, abs=1e-6)
    assert "99.983%" in short.note_zh and "100%" in short.note_en
    invalid = check_shot_coverage(10.0, 0.0)
    assert invalid.ok is False and invalid.value is None
    over = check_shot_coverage(120.0, 100.0)  # 疑似重复计入：通过但要提示
    assert over.ok is True
    assert "重复" in over.note_zh and "double" in over.note_en


# -- 轨迹连续率 --------------------------------------------------------

def test_track_continuity_threshold_and_missing() -> None:
    ok = check_track_continuity(0.9, 0.8)
    assert ok.ok is True and ok.value == pytest.approx(0.9) and ok.threshold == 0.8
    assert check_track_continuity(0.7, 0.8).ok is False
    missing = check_track_continuity(None, 0.8)
    assert missing.ok is False and missing.value is None
    assert "没有轨迹" in missing.note_zh and "neither" in missing.note_en
    assert check_track_continuity(1.5, 0.8).ok is False  # 不在 0–1
    assert check_track_continuity(0.9, 2.0).ok is False  # 门槛无效
    assert check_track_continuity(True, 0.8).ok is False  # bool 不算数字


# -- OCR 置信 ----------------------------------------------------------

def test_ocr_confidence_uses_median_not_mean() -> None:
    samples = [0.99, 0.99, 0.2, 0.3, 0.4]  # 中位数 0.4，均值 0.576
    check = check_ocr_confidence(samples, 0.5)
    assert check.ok is False and check.value == pytest.approx(0.4)
    passing = check_ocr_confidence([0.6, 0.7, 0.8], 0.6)
    assert passing.ok is True and passing.value == pytest.approx(0.7)
    assert passing.threshold == 0.6
    assert "样本 3 条" in passing.note_zh and "3 samples" in passing.note_en


def test_ocr_confidence_accepts_precomputed_median_and_samples() -> None:
    assert check_ocr_confidence({"median": 0.8}, 0.6).ok is True
    assert check_ocr_confidence({"p50": 0.4}, 0.6).ok is False
    assert check_ocr_confidence({"samples": [0.7, 0.8, 0.9], "n": 3}, 0.7).ok is True
    no_median = check_ocr_confidence({"mean": 0.95}, 0.6)  # 只给均值：不猜
    assert no_median.ok is False and no_median.value is None


def test_ocr_confidence_missing_or_wrong_scale_is_failed() -> None:
    for dist in ([], None, {}):
        check = check_ocr_confidence(dist, 0.5)
        assert check.ok is False and check.value is None
        assert check.note_zh and check.note_en
    wrong_scale = check_ocr_confidence([90.0, 95.0], 0.5)
    assert wrong_scale.ok is False
    assert "0–100" in wrong_scale.note_zh and "0–100" in wrong_scale.note_en


def test_ocr_confidence_threshold_invalid() -> None:
    assert check_ocr_confidence([0.9], None).ok is False
    assert check_ocr_confidence([0.9], 1.5).ok is False


# -- gate --------------------------------------------------------------

def test_check_names_order_is_fixed() -> None:
    assert CHECK_NAMES == (TIMEBASE_DRIFT, SHOT_COVERAGE, TRACK_CONTINUITY, OCR_CONFIDENCE)
    assert [check.name for check in _passing_checks()] == list(CHECK_NAMES)


def test_gate_passes_only_when_all_checks_pass() -> None:
    report = gate(_passing_checks(), clock=lambda: "2026-11-10T00:00:00Z")
    assert report.ok is True
    assert report.failed == () and len(report.checks) == 4
    assert report.checked_at == "2026-11-10T00:00:00Z"
    assert "全部通过" in report.summary_zh and "passed" in report.summary_en


def test_gate_fails_when_any_check_fails() -> None:
    checks = _passing_checks()
    checks[3] = check_ocr_confidence([0.2, 0.3], 0.6)
    report = gate(checks)
    assert report.ok is False
    assert report.failed == (OCR_CONFIDENCE,)
    assert OCR_CONFIDENCE in report.summary_zh and OCR_CONFIDENCE in report.summary_en


def test_gate_empty_is_failure_not_pass() -> None:
    report = gate([])
    assert report.ok is False
    assert report.checks == () and report.failed == ()
    assert "未验证" in report.summary_zh and "unverified" in report.summary_en


def test_gate_rejects_non_check_items() -> None:
    with pytest.raises(TypeError):
        gate(["timebase_drift"])  # type: ignore[list-item]


def test_check_requires_bilingual_note() -> None:
    with pytest.raises(ValueError):
        QualityCheck(name="x", ok=True)  # 用户可见文案必须双语
    with pytest.raises(ValueError):
        QualityCheck(name="x", ok=True, note_zh="通过")
    with pytest.raises(ValueError):
        QualityCheck(name="", ok=True, note_zh="通过", note_en="passed")


def test_report_to_dict_is_json_ready_and_keeps_bilingual_notes() -> None:
    data = gate(_passing_checks()).to_dict()
    assert set(data) == {"ok", "checks", "failed", "checked_at", "summary_zh", "summary_en"}
    assert data["ok"] is True and len(data["checks"]) == 4
    for check in data["checks"]:
        assert set(check) == {"name", "ok", "value", "threshold", "unit", "note_zh", "note_en"}
        assert check["note_zh"] and check["note_en"]
    roundtrip = json.loads(json.dumps(data, ensure_ascii=False))
    assert roundtrip["ok"] is True and roundtrip["checks"][0]["name"] == TIMEBASE_DRIFT
