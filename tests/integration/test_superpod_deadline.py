"""US3 紧张时限：到期前停止派发、给出 partial + 缺口，不静默超时。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from panoptes.agent.superpod.plan import PlanBudget
from panoptes.agent.superpod.run import RunOptions, run_superpod

pytestmark = pytest.mark.integration


def _video(tmp_path: Path) -> str:
    import subprocess

    path = tmp_path / "deadline.mp4"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
         "testsrc=size=320x240:rate=5", "-t", "30", "-pix_fmt", "yuv420p", str(path)],
        check=True,
    )
    return str(path)


def test_deadline_returns_partial_with_gaps(tmp_path):
    summary = run_superpod(RunOptions(
        media_path=_video(tmp_path), out_dir=tmp_path / "run", run_id="spr_deadline",
        tenant_id="t", user_id="u", media_id="d", mode="scan",
        question="紧张时限", lang="zh", pack_id="generic",
        budget=PlanBudget(max_calls=240, deadline_s=0)))
    assert summary["status"] in ("partial", "failed")
    assert summary["status"] != "succeeded"
    assert summary["degradations"]
    assert summary["finished_at"]
    tasks = [json.loads(line) for line in
             (tmp_path / "run" / "superpod" / "tasks.jsonl").read_text().splitlines()]
    skipped = [row for row in tasks if row["state"] in ("skipped", "failed")]
    if summary["status"] == "partial":
        assert skipped
        assert all(row.get("skip_reason") or row.get("state") == "failed" for row in skipped)
    coverage = summary["coverage_summary"]["by_scope"]
    assert coverage  # 覆盖必须仍可读，未覆盖区间不得消失
