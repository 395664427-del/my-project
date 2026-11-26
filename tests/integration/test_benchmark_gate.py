"""T077：评测门禁失败返回退出码 9（与 fixture 全链路分开的快速用例）。"""

from __future__ import annotations

from panoptes.eval import report


def _metrics(**overall):
    base = {
        "event_recall": 1.0,
        "false_events_per_minute": 0.0,
        "localization_hit_rate": 1.0,
        "type_accuracy": 1.0,
        "measurement_validity_rate": 1.0,
        "id_switch_count": 0,
        "confirmed_with_invalid_measurement": 0,
        "hard_negative_confirmed": 0,
        "invalid_predictions": 0,
        "cases": 60,
        "gt_events": 10,
        "duration_s": 600.0,
    }
    base.update(overall)
    return {
        "overall": base,
        "groups": [
            {
                **base,
                "scene_type": "intersection",
                "camera_mode": "fixed",
            }
        ],
    }


def test_gate_fails_on_invalid_confirmed():
    failures = report.gate_failures(_metrics(confirmed_with_invalid_measurement=1))
    assert "confirmed_with_invalid_measurement > 0" in failures


def test_gate_fails_on_hard_negative_confirmed():
    failures = report.gate_failures(_metrics(hard_negative_confirmed=1))
    assert "hard_negative_confirmed > 0" in failures


def test_gate_passes_on_clean_metrics():
    assert report.gate_failures(_metrics()) == []
