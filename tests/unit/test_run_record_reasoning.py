"""T023：RunRecord 携带深推理轨迹，但不写 prompt 原文或凭证。"""

from __future__ import annotations

from panoptes.agent import run_record


def _record(reasoning: dict | None = None) -> dict:
    return run_record.build_record(
        run_id="run_abc", tenant_id="t1", user_id="u1",
        intent={"intent": "observe", "slots": {"video_ids": ["v1"]}},
        plan={"plan_id": "plan_1", "level": "A2", "status": "completed"},
        steps=[], versions={"pack": "traffic@1", "recipe": "none",
                            "model": "fast", "prompt": "reasoning@1",
                            "capability": "registry@1"},
        reasoning=reasoning,
    )


def test_reasoning_is_nested_under_plan() -> None:
    record = _record({
        "question_type": "T2",
        "slots": [{"slot_id": "slot_time1", "status": "filled"}],
        "rounds": [{"round_index": 0, "action": "observe"}],
        "coverage": {"sufficient": True},
        "termination": {"reason": "sufficient", "round": 0},
        "budget": {"rounds": 3},
        "prompt": "SHOULD NOT LEAK",
        "api_key": "SHOULD NOT LEAK",
    })
    reasoning = record["plan"]["reasoning"]
    assert reasoning["question_type"] == "T2"
    assert reasoning["termination"]["reason"] == "sufficient"
    assert "prompt" not in reasoning
    assert "api_key" not in reasoning


def test_no_reasoning_means_no_extra_field() -> None:
    record = _record(None)
    assert "reasoning" not in record["plan"]


def test_run_record_still_matches_011_contract() -> None:
    import json
    from pathlib import Path

    from jsonschema import Draft202012Validator

    schema_path = (Path(__file__).resolve().parents[2] /
                   "specs/011-agentic-video-platform/contracts/run-record.schema.json")
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    record = _record({"question_type": "T4", "slots": [], "rounds": [],
                      "coverage": {}, "termination": {"reason": "budget", "round": 1}})
    errors = list(Draft202012Validator(schema).iter_errors(record))
    assert not errors, "; ".join(error.message for error in errors)
