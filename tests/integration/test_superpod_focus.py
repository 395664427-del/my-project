"""US2 细看集成：已知时刻的窗口误差、覆盖声明、Claim 证据。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from panoptes.agent.superpod.plan import PlanBudget
from panoptes.agent.superpod.run import RunOptions, run_superpod

pytestmark = pytest.mark.integration

CONTACT_S = 2.0


def _video(tmp_path: Path) -> str:
    import subprocess

    path = tmp_path / "focus.mp4"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
         "testsrc=size=320x240:rate=10", "-t", "4", "-pix_fmt", "yuv420p", str(path)],
        check=True,
    )
    return str(path)


def _vision(*, prompt, frames_b64, max_tokens=600):
    return {"text": json.dumps({
        "summary_zh": "画面中两个目标在窗口内接近",
        "summary_en": "Two targets approach within this window",
        "observations": [{"t": CONTACT_S - 1.0, "text_zh": "目标开始接近",
                          "text_en": "targets start approaching", "score": 0.9}],
        "confidence": 0.6}, ensure_ascii=False),
        "input_tokens": 800, "output_tokens": 50, "model": "stub",
        "version": "stub", "amount": None, "latency_ms": 2}


def test_window_observation_timing_and_coverage(tmp_path):
    summary = run_superpod(RunOptions(
        media_path=_video(tmp_path), out_dir=tmp_path / "run", run_id="spr_focus01",
        tenant_id="t", user_id="u", media_id="f", mode="focus", granularity="segment",
        question="接触发生在什么时候？", lang="zh", pack_id="generic",
        budget=PlanBudget(max_calls=6, deadline_s=60), vision=_vision))
    results = [json.loads(line) for line in
               (tmp_path / "run" / "superpod" / "results.jsonl").read_text().splitlines()]
    windows = [row for row in results if row["node_id"].startswith("L2.window:")]
    assert windows
    window = windows[0]
    assert window["status"] == "ok"
    assert window["model_quotes"] and window["prompt_version"]
    assert window["source_frames"] == sorted(window["source_frames"])
    observation = window["observations"][0]
    expected = float(window["scope"]["t0"]) + CONTACT_S - 1.0
    # 采样间隔 0.25s（4fps）；误差不超过一个采样帧
    assert abs(float(observation["t0"]) - expected) <= 0.3
    coverage = summary["coverage_summary"]["by_scope"]
    assert coverage["window"]["fine_pct"] > 0
    claims = json.loads((tmp_path / "run" / "superpod" / "claims.json").read_text())["claims"]
    assert claims and all(claim["evidence_result_ids"] for claim in claims)
    assert all(claim["status"] in ("suspected", "confirmed") for claim in claims)
    # 无测量时不得 confirmed
    assert all(claim["status"] != "confirmed" for claim in claims)
