"""产物 → 索引记录的形状（004 US1/US2）。"""

from __future__ import annotations

from panoptes.retrieval.indexer import records_from_package


def _task() -> dict:
    return {
        "id": "task_t1",
        "tenant_id": "t_1",
        "user_id": "u_1",
        "video_id": "v_1",
        "pack": "traffic@1.0",
        "lang": "zh",
    }


def _pkg() -> dict:
    return {
        "lang": "zh",
        "scenario_pack": "traffic@1.0",
        "video": {"video_id": "engine_v1", "camera_id": "cam_1", "geo": {"lat": 1.2, "lon": 3.4}},
        "events": [{
            "event_id": "evt_001",
            "name_zh": "机动车碰撞",
            "name_en": "Vehicle collision",
            "type": "collision",
            "state": "confirmed",
            "severity": "high",
            "confidence": 0.9,
            "t_start": 4.0,
            "t_end": 6.5,
            "entities": [{"role": "目标1", "desc": "白色面包车"}],
            "rationale": "白色面包车倒车时与灰色轿车接触",
            "guidance_zh": "建议人工复核",
            "guidance_en": "Recommend human review",
            "evidence": {
                "frames": ["frames/f_004_00s.jpg"],
                "measurement": {"method": "box_gap", "verdict": "collision", "gap_px_end": 0.0},
                "model_quotes": ["两车接触"],
            },
        }],
    }


def test_event_record_carries_measurement_and_time():
    records, expected = records_from_package(
        _pkg(), task=_task(), reports={"zh": "## 一、摘要\n白色面包车碰撞。"}
    )
    event = next(r for r in records if r["content_type"] == "event")
    assert event["event_id"] == "evt_001"
    assert event["task_id"] == "task_t1"
    assert event["video_id"] == "v_1"
    assert event["t_start"] == 4.0 and event["t_end"] == 6.5
    assert "白色面包车" in event["snippet_zh"]
    assert "vehicle collision" in event["text_norm"]
    assert event["thumb_key"] == "frames/f_004_00s.jpg"
    assert "collision" in event["evidence_json"]
    assert expected == {"events": 1, "report_chunks": 1}


def test_report_chunks_are_split_per_language_and_heading():
    records, expected = records_from_package(
        _pkg(),
        task=_task(),
        reports={
            "zh": "## 一、摘要\n内容甲\n\n## 二、证据\n内容乙",
            "en": "## 1. Summary\ncontent A\n\n## 2. Evidence\ncontent B",
        },
    )
    chunks = [r for r in records if r["content_type"] == "report_chunk"]
    assert len(chunks) == 4
    assert expected == {"events": 1, "report_chunks": 4}
    assert {c["language"] for c in chunks} == {"zh", "en"}
    assert all(c["report_id"] == "rep_task_t1" for c in chunks)


def test_no_events_still_indexes_report_and_does_not_fabricate_events():
    pkg = _pkg()
    pkg["events"] = []
    records, expected = records_from_package(
        pkg, task=_task(), reports={"zh": "## 一、摘要\n未检出事件。"}
    )
    assert not [r for r in records if r["content_type"] == "event"]
    assert expected == {"events": 0, "report_chunks": 1}
    assert records[0]["snippet_zh"].startswith("未检出事件")
