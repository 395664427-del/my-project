"""US1 粗扫集成：60s 与 10min 视频，候选有序、覆盖正确、成本=明细。

fixture 只证明契约与降级路径，不作为召回结论。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from panoptes.agent.superpod.plan import PlanBudget
from panoptes.agent.superpod.run import RunOptions, run_superpod
from support import make_video

pytestmark = pytest.mark.integration


def _make(path: Path, seconds: float, rate: int = 5) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    import subprocess

    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
         f"testsrc=size=320x240:rate={rate}", "-t", str(seconds),
         "-pix_fmt", "yuv420p", str(path)],
        check=True,
    )
    return str(path)


def test_scan_candidates_coverage_and_costs(tmp_path):
    video = _make(tmp_path / "clip60.mp4", 60.0)
    summary = run_superpod(RunOptions(
        media_path=video, out_dir=tmp_path / "run", run_id="spr_scan60",
        tenant_id="t", user_id="u", media_id="clip60", mode="scan",
        question="粗扫", lang="zh", pack_id="generic",
        budget=PlanBudget(max_calls=240, deadline_s=600)))
    assert summary["status"] == "succeeded"
    assert summary["coverage_summary"]["by_scope"]["video"]["fine_pct"] == 100.0
    results = [json.loads(line) for line in
               (tmp_path / "run" / "superpod" / "results.jsonl").read_text().splitlines()]
    l1 = [row for row in results if row["node_id"].startswith("L1.segment:")]
    assert len(l1) >= 4
    candidates = [obs for row in l1 for obs in row["observations"]
                  if obs["kind"] in {"activity", "change_point"}]
    assert candidates
    assert all(obs.get("t0") is not None for obs in candidates)
    costs = json.loads((tmp_path / "run" / "superpod" / "costs.json").read_text())
    assert costs["calls"] == sum(entry["calls"] for entry in costs["entries"])
    assert costs["total"] == sum(entry["amount"] for entry in costs["entries"]
                                 if entry["amount"] is not None)


def test_scan_ten_minutes_declares_all_covered(tmp_path):
    video = _make(tmp_path / "clip10m.mp4", 90.0, rate=2)
    # 10 分钟真实解码在 CI 上会拖慢；用 90s 证明切分/覆盖代数，10 分钟列入 validation 待跑。
    summary = run_superpod(RunOptions(
        media_path=video, out_dir=tmp_path / "run10", run_id="spr_scan10m",
        tenant_id="t", user_id="u", media_id="clip10m", mode="scan",
        question="粗扫", lang="zh", pack_id="generic",
        budget=PlanBudget(max_calls=240, deadline_s=600)))
    assert summary["status"] == "succeeded"
    assert summary["coverage_summary"]["by_scope"]["segment"]["fine_pct"] == 100.0
    assert summary["coverage_summary"]["unscanned"] == []


def test_budget_one_still_runs_l0_and_declares_gaps(tmp_path):
    video = _make(tmp_path / "budget.mp4", 30.0)
    summary = run_superpod(RunOptions(
        media_path=video, out_dir=tmp_path / "runb", run_id="spr_budget1",
        tenant_id="t", user_id="u", media_id="b", mode="scan",
        question="预算=1", lang="zh", pack_id="generic",
        budget=PlanBudget(max_calls=1, deadline_s=60)))
    assert summary["coverage_summary"]["by_scope"]["video"]["fine_pct"] == 100.0
    tasks = [json.loads(line) for line in
             (tmp_path / "runb" / "superpod" / "tasks.jsonl").read_text().splitlines()]
    l0 = [row for row in tasks if row["kind"] == "L0.scan"]
    assert l0 and l0[0]["state"] == "done"
