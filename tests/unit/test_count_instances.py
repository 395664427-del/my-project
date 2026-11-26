"""T152：计数 = 实例清单 + 测量判据（FR-043/044/045），不是一个数字。"""

from __future__ import annotations

from panoptes.agent.loop import counting as c


def _det(t: float, label: str, box: list[float], conf: float = 0.8) -> dict:
    return {"t": t, "label": label, "bbox": box, "confidence": conf}


def _person_track(times, x=100.0, y=100.0, w=40.0, h=80.0):
    return [_det(t, "person", [x, y, w, h]) for t in times]


def test_without_criterion_only_candidates_no_count() -> None:
    got = c.count_instances(_person_track([0.0, 0.5, 1.0]), label="person")
    assert got["ok"] is True
    assert got["count"] is None and "count" in got
    assert got["candidates"]["frames_with_hits"] == 3
    assert "criterion_missing" in got["limitations"]
    assert got["statement"]["zh"] and got["statement"]["en"]


def test_invalid_criterion_is_refused_with_choices() -> None:
    got = c.count_instances(_person_track([0.0, 0.5]), label="person",
                            criterion="vibes")
    assert got["ok"] is False and got["reason"] == "criterion_invalid"
    assert got["supported"] == list(c.CRITERIA)


def test_two_people_are_two_instances_and_listed() -> None:
    rows = _person_track([0.0, 0.5, 1.0], x=100) + _person_track([0.0, 0.5, 1.0], x=400)
    got = c.count_instances(rows, label="person", criterion="trajectory")
    assert got["ok"] is True and got["count"] == 2
    assert [i["instance_id"] for i in got["instances"]] == ["inst_001", "inst_002"]
    for instance in got["instances"]:
        assert instance["measurement"]["method"] == "track_continuity_v1"
        assert instance["measurement"]["validity"] == "valid"
        assert instance["evidence"], instance
        assert instance["t_start"] <= instance["t_end"]


def test_fragments_across_a_detection_gap_are_merged_and_logged() -> None:
    # 关联断档 1.0s > max_gap(0.8) → 先成两条；合并规则（≤2×max_gap）再收成一条。
    rows = (_person_track([0.0, 0.5]) + _person_track([1.5, 2.0]))
    got = c.count_instances(rows, label="person", criterion="trajectory",
                            max_gap_s=0.8)
    assert got["count"] == 1
    merge = got["merge"]
    assert merge["before"] == 2 and merge["after"] == 1
    assert merge["log"] and merge["ordinal_map"]


def test_short_track_is_fragment_not_instance() -> None:
    rows = _person_track([0.0]) + _person_track([2.0, 2.5, 3.0], x=400)
    got = c.count_instances(rows, label="person", criterion="trajectory", min_hits=2)
    assert got["count"] == 1
    assert len(got["fragments"]) == 1


def test_dwell_uses_duration_and_reports_seconds() -> None:
    rows = _person_track([0.0, 1.0, 2.0, 3.0])
    got = c.count_instances(rows, label="person", criterion="dwell", min_dwell_s=2.0)
    assert got["count"] == 1
    measurement = got["instances"][0]["measurement"]
    assert measurement["unit"] == "s" and measurement["value"] == 3.0
    assert measurement["method"] == "dwell_duration_v1"


def test_direction_reversal_counts_hits_without_attributing_actor() -> None:
    ball = [
        _det(0.0, "sports ball", [100, 100, 45, 45]),
        _det(0.25, "sports ball", [120, 100, 45, 45]),
        _det(0.5, "sports ball", [145, 100, 45, 45]),
        _det(0.75, "sports ball", [120, 100, 45, 45]),
        _det(1.0, "sports ball", [100, 100, 45, 45]),
    ]
    got = c.count_instances(ball, label="sports ball", criterion="direction_reversal",
                            min_dx_px=20)
    assert got["ok"] is True and got["count"] == 1
    assert got["cross_track_instance_count"] == 0
    hit = got["instances"][0]
    assert hit["track_id"] == 1
    assert hit["measurement"]["method"] == "direction_reversal_v1"
    assert hit["from"] == "right" and hit["to"] == "left"
    assert "不说明是谁击打" in got["statement"]["zh"]
    assert "not who hit it" in got["statement"]["en"]


def test_direction_reversal_never_counts_across_separate_tracks() -> None:
    # Track 1 moves right only; Track 2 appears later moving left.
    # Neither individual track reverses, so cross-track reversals must stay 0.
    rows = [
        {"t": 0.0, "label": "car", "bbox": [10, 50, 40, 30]},
        {"t": 0.2, "label": "car", "bbox": [25, 50, 40, 30]},
        {"t": 0.4, "label": "car", "bbox": [40, 50, 40, 30]},
        # Long time gap > max_gap_s forces a separate track ID moving left
        {"t": 3.0, "label": "car", "bbox": [400, 200, 40, 30]},
        {"t": 3.2, "label": "car", "bbox": [385, 200, 40, 30]},
        {"t": 3.4, "label": "car", "bbox": [370, 200, 40, 30]},
    ]
    got = c.count_instances(rows, label="car", criterion="direction_reversal",
                            min_dx_px=20, max_gap_s=0.5)
    assert got["ok"] is True
    assert got["merge"]["after"] == 2
    assert got["count"] == 0
    assert got["cross_track_instance_count"] == 0


def test_unseen_spans_are_named_and_never_say_total() -> None:
    got = c.count_instances(_person_track([0.0, 0.5, 1.0]), label="person",
                            criterion="trajectory",
                            unseen=[{"t_start": 1.0, "t_end": 3.0}])
    assert got["unseen"] == ["1.0–3.0s"]
    assert "未看区间" in got["statement"]["zh"]
    assert "不能当作“没有”" in got["statement"]["zh"]
    assert "共 " not in got["statement"]["zh"] and "共1" not in got["statement"]["zh"]


def test_no_detections_is_not_absence() -> None:
    got = c.count_instances([], label="person", criterion="trajectory")
    assert got["ok"] is True and got["count"] is None
    assert "不代表" in got["statement"]["zh"]
    assert "detector_miss_possible" in got["limitations"]


def test_count_tool_is_registered_for_the_assistant() -> None:
    from pathlib import Path

    from panoptes.agent.harness.specs import ROLE_TOOLS, TOOL_SPECS

    spec = TOOL_SPECS["count_instances"]
    assert spec.boundary.strip() and spec.description.strip()
    assert "count_instances" in ROLE_TOOLS["assistant"]
    source = (Path(__file__).resolve().parents[2]
              / "src/panoptes/agent/agent_runtime.py").read_text(encoding="utf-8")
    assert '@tool(name="count_instances"' in source
    assert 'tools["count_instances"] = count_instances' in source


def test_merge_log_bounded_at_source_with_honest_truncation_meta() -> None:
    """051 follow-up: dense-window merge logs exceeded the 041 generic 256-item
    array cap (array_items:$.payload.result.merge.log).  The source now bounds the
    log and declares truncation explicitly; small logs stay byte-identical."""
    from panoptes.agent.loop.counting import _merge_block, _MERGE_LOG_LIMIT

    small = [{"before": "1", "after": "2"}]
    block = _merge_block(2, 1, small, {"2": "inst_002"})
    assert block["log"] == small
    assert "log_total" not in block and "log_truncated" not in block

    big = [{"before": str(i), "after": str(i + 1)} for i in range(_MERGE_LOG_LIMIT + 50)]
    block = _merge_block(len(big) + 1, 1, big, {})
    assert len(block["log"]) == _MERGE_LOG_LIMIT
    assert block["log_total"] == len(big)
    assert block["log_truncated"] is True
    assert len(block["log"]) <= 256  # passes the frozen generic array cap
