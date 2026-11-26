"""SC-011：感知新增可见字符串必须中英双份（Python + 前端字典）。"""

from __future__ import annotations

from pathlib import Path

from panoptes.i18n import strings

REPO = Path(__file__).resolve().parents[2]


def test_python_perception_tables_are_bilingual_and_complete():
    for zh, en in (
        (strings.CAMERA_MODE_ZH, strings.CAMERA_MODE_EN),
        (strings.SCENE_TYPE_ZH, strings.SCENE_TYPE_EN),
        (strings.CALIBRATION_STATUS_ZH, strings.CALIBRATION_STATUS_EN),
        (strings.MEASUREMENT_VALIDITY_ZH, strings.MEASUREMENT_VALIDITY_EN),
        (strings.INVALID_REASON_ZH, strings.INVALID_REASON_EN),
        (strings.POST_IMPACT_CUE_ZH, strings.POST_IMPACT_CUE_EN),
    ):
        assert set(zh) == set(en)
        assert all(zh[k].strip() and en[k].strip() for k in zh)
    assert strings.audit_coverage()["ok"] is True


def test_frontend_dictionary_has_perception_keys():
    text = (REPO / "web" / "app" / "i18n.js").read_text(encoding="utf-8")
    for key in (
        "perception.camera_mode.fixed",
        "perception.camera_mode.dashcam",
        "perception.scene_type.intersection",
        "perception.validity.valid",
        "perception.validity.invalid",
        "perception.invalid.identity_not_distinct",
        "perception.cue.deceleration",
        "perception.measurementInvalid",
        "ev.state.measurement_invalid",
    ):
        assert f'"{key}"' in text, key


def test_invalid_reason_helper_never_returns_empty():
    for key in strings.INVALID_REASON_ZH:
        assert strings.invalid_reason_name(key, "zh")
        assert strings.invalid_reason_name(key, "en")
