"""产物级契约：真实运行写出的每个 JSON/JSONL 都必须过对应 schema。

这一层专门抓 `exclude_none` 类回归（必填但允许 null 的字段被删掉）。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from panoptes.agent.superpod.plan import PlanBudget
from panoptes.agent.superpod.run import RunOptions, run_superpod

pytestmark = pytest.mark.contract

CONTRACTS = Path(__file__).resolve().parents[2] / "specs" / "016-video-agent-superpod" / "contracts"


def _validator(name: str) -> Draft202012Validator:
    return Draft202012Validator(json.loads((CONTRACTS / name).read_text(encoding="utf-8")))


def _assert_valid(validator: Draft202012Validator, payload: dict, label: str) -> None:
    errors = sorted(validator.iter_errors(payload), key=lambda err: list(err.path))
    assert not errors, f"{label}: {[err.message for err in errors][:3]}"


def _vision(*, prompt, frames_b64, max_tokens=600):
    return {"text": json.dumps({
        "summary_zh": "窗口内有变化", "summary_en": "change in this window",
        "observations": [{"t": 0.5, "text_zh": "目标移动", "text_en": "target moves",
                          "score": 0.5}], "confidence": 0.4}, ensure_ascii=False),
        "input_tokens": 100, "output_tokens": 20, "model": "stub", "version": "stub",
        "amount": None, "latency_ms": 1}


def test_all_artifacts_match_contracts(tmp_path):
    import subprocess

    video = tmp_path / "art.mp4"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
         "testsrc=size=320x240:rate=5", "-t", "4", "-pix_fmt", "yuv420p", str(video)],
        check=True,
    )
    summary = run_superpod(RunOptions(
        media_path=str(video), out_dir=tmp_path / "run", run_id="spr_artifacts",
        tenant_id="t", user_id="u", media_id="a", mode="focus", granularity="segment",
        question="契约回归", lang="zh", pack_id="generic", vision=_vision,
        budget=PlanBudget(max_calls=4, deadline_s=60)))
    root = tmp_path / "run" / "superpod"
    assert summary["run_id"] == "spr_artifacts"

    _assert_valid(_validator("superpod-run.schema.json"),
                  json.loads((root / "summary.json").read_text()), "summary")
    _assert_valid(_validator("superpod-plan.schema.json"),
                  json.loads((root / "plan.json").read_text()), "plan")
    _assert_valid(_validator("coverage-ledger.schema.json"),
                  json.loads((root / "coverage.json").read_text()), "coverage")

    task_validator = _validator("analysis-task.schema.json")
    for line in (root / "tasks.jsonl").read_text().splitlines():
        _assert_valid(task_validator, json.loads(line), "task")
    result_validator = _validator("worker-result.schema.json")
    for line in (root / "results.jsonl").read_text().splitlines():
        _assert_valid(result_validator, json.loads(line), "result")

    # 焦点模式无冲突时没有 conflicts.jsonl；claims 是汇总不是契约行
    claims = json.loads((root / "claims.json").read_text())
    assert claims["run_id"] == "spr_artifacts"
