"""012 契约测试：6 个 JSON Schema 与运行期模型必须一致。

测试分两层：
1. **schema 自校验**（`check_schema`）：契约本身合法；
2. **样例往返**：领域模型序列化后的字典能通过 schema；非法样例被 schema 拒绝。

不依赖 ffmpeg、数据库或模型网关。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from panoptes.agent.reasoning.models import (
    CoverageReport,
    EvidenceSlot,
    Termination,
    localized,
    range_dict,
)

REPO = Path(__file__).resolve().parents[2]
CONTRACTS = REPO / "specs/012-video-deep-reasoning/contracts"

SCHEMA_FILES = [
    "segment.schema.json",
    "memory-record.schema.json",
    "evidence-slot.schema.json",
    "coverage-report.schema.json",
    "reasoning-trace.schema.json",
    "eval-case.schema.json",
]


def _load(name: str) -> dict:
    return json.loads((CONTRACTS / name).read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def schemas() -> dict[str, dict]:
    return {name: _load(name) for name in SCHEMA_FILES}


@pytest.mark.parametrize("name", SCHEMA_FILES)
def test_schema_is_valid_draft_2020_12(name: str, schemas: dict) -> None:
    Draft202012Validator.check_schema(schemas[name])


def _validate(schema: dict, payload: dict) -> None:
    validator = Draft202012Validator(schema)
    errors = sorted(validator.iter_errors(payload), key=lambda e: list(e.path))
    assert not errors, "; ".join(f"{list(e.path)}: {e.message}" for e in errors)


def test_segment_sample(schemas: dict) -> None:
    _validate(schemas["segment.schema.json"], {
        "segment_id": "seg_abc123",
        "tenant_id": "t1",
        "user_id": "u1",
        "video_id": "v1",
        "level": "segment",
        "time": {"start_s": 0.0, "end_s": 12.5, "alignment": "exact"},
        "method": "free_segment_v1",
        "version": "free_segment_v1",
        "change_score": 0.42,
        "keyframe_count": 3,
        "attributes": {"reason": "motion"},
        "created_at": "2026-10-23T00:00:00+00:00",
    })


def test_coverage_report_round_trip(schemas: dict) -> None:
    report = CoverageReport(
        level="A2",
        scope={"video_ids": ["v1"], "time": {"start_s": 0.0, "end_s": 60.0}},
        watched_frames=12,
        scanned_ranges=[range_dict(0.0, 30.0)],
        unscanned_ranges=[range_dict(30.0, 60.0)],
        sampling={"method": "segment_keyframes_v1", "fps": 1.0, "max_frames": 45},
        index_version="free_segment_v1",
        sufficient=False,
        notes=localized("只看了前半段", "Only the first half was viewed"),
        created_at="2026-10-23T00:00:00+00:00",
    ).as_dict()
    _validate(schemas["coverage-report.schema.json"], report)


def test_evidence_slot_round_trip(schemas: dict) -> None:
    slot = EvidenceSlot(
        slot_id="slot_time1", type="time",
        target=localized("第一次出现", "First appearance"),
        status="filled", evidence_ids=["obs_abc"],
        created_at="2026-10-23T00:00:00+00:00",
    )
    _validate(schemas["evidence-slot.schema.json"], slot.as_dict())


def test_filled_slot_without_evidence_is_rejected() -> None:
    with pytest.raises(ValueError):
        EvidenceSlot(slot_id="slot_empty", type="event",
                     target=localized("撞击", "impact"), status="filled")


def test_insufficient_slot_requires_bilingual_note() -> None:
    with pytest.raises(ValueError):
        EvidenceSlot(slot_id="slot_x", type="event",
                     target=localized("撞击", "impact"), status="insufficient")
    with pytest.raises(ValueError):
        EvidenceSlot(slot_id="slot_x", type="event",
                     target=localized("撞击", "impact"), status="insufficient",
                     note={"zh": "证据不足"})


def test_memory_record_negative_requires_coverage(schemas: dict) -> None:
    base = {
        "record_id": "mem_1", "tenant_id": "t1", "user_id": "u1", "kind": "negative",
        "scope": {"video_id": "v1"},
        "content": {"summary": localized("没有警车", "No police vehicle")},
        "evidence_ids": [],
        "method": {"capability_id": "reasoning.negative@1", "version": "1.0.0"},
        "version": "1.0.0",
        "created_at": "2026-10-23T00:00:00+00:00",
    }
    validator = Draft202012Validator(schemas["memory-record.schema.json"])
    assert list(validator.iter_errors(base)), "negative 缺 coverage 必须被拒绝"
    base["coverage"] = {
        "scanned_ranges": [range_dict(0.0, 30.0)],
        "unscanned_ranges": [],
        "sampling": {"method": "full_scan", "fps": 1.0, "max_frames": 30},
        "index_version": "free_segment_v1",
    }
    _validate(schemas["memory-record.schema.json"], base)


def test_reasoning_trace_round_trip(schemas: dict) -> None:
    trace = {
        "run_id": "run_abc",
        "tenant_id": "t1",
        "user_id": "u1",
        "question_type": "T2",
        "question": "第一次出现是几分几秒？",
        "slots": [EvidenceSlot(
            slot_id="slot_time1", type="time",
            target=localized("第一次出现", "First appearance"),
            status="filled", evidence_ids=["obs_abc"],
            created_at="2026-10-23T00:00:00+00:00").as_trace_dict()],
        "rounds": [{
            "round_index": 0, "action": "observe",
            "candidate_windows": [range_dict(10.0, 15.0)],
            "frames_observed": 3, "vision_calls": 1,
            "observation_ids": ["obs_abc"], "slot_filled": 1, "slot_total": 1,
            "latency_ms": 120.0,
        }],
        "coverage": CoverageReport(
            level="A2", scope={"video_ids": ["v1"]},
            scanned_ranges=[range_dict(10.0, 15.0)],
            unscanned_ranges=[range_dict(0.0, 10.0), range_dict(15.0, 60.0)],
            sampling={"method": "segment_keyframes_v1", "fps": 1.0, "max_frames": 45},
            index_version="free_segment_v1", sufficient=True,
            notes=localized("覆盖完整", "Coverage complete"),
            created_at="2026-10-23T00:00:00+00:00").as_trace_dict(),
        "termination": Termination(
            reason="sufficient", round=0,
            note=localized("槽位已填满", "Slots filled")).as_dict(),
        "cost": {"calls": 1, "input_tokens": 100, "output_tokens": 50,
                 "amount": 0.0, "currency": "USD"},
        "versions": {"segment_index": "free_segment_v1", "prompt": "reasoning@1",
                     "model": "fast"},
        "created_at": "2026-10-23T00:00:00+00:00",
    }
    _validate(schemas["reasoning-trace.schema.json"], trace)


def test_eval_case_sample(schemas: dict) -> None:
    _validate(schemas["eval-case.schema.json"], {
        "case_id": "dr_001",
        "video_ref": {"path": "eval/videos/x.mp4", "duration_s": 30.0},
        "question": "第一次出现是几分几秒？",
        "question_type": "T2",
        "answer": localized("3.2 秒", "3.2 s"),
        "acceptable_answers": [localized("3.2 秒左右", "Around 3.2 s")],
        "reference_evidence": [{"start_s": 2.0, "end_s": 4.0, "kind": "event"}],
        "should_refuse": False,
        "difficulty": "easy",
    })
