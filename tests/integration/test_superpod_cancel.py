"""取消语义：停止派发、在飞结果保留、运行不得为 succeeded。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from panoptes.agent.superpod.plan import PlanBudget
from panoptes.agent.superpod.run import RunOptions, run_superpod

pytestmark = pytest.mark.integration


def test_cancel_file_stops_new_nodes(tmp_path):
    import subprocess

    video = tmp_path / "cancel.mp4"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
         "testsrc=size=320x240:rate=5", "-t", "20", "-pix_fmt", "yuv420p", str(video)],
        check=True,
    )
    cancel = tmp_path / "cancel.request"
    cancel.write_text("cancel", encoding="utf-8")
    summary = run_superpod(RunOptions(
        media_path=str(video), out_dir=tmp_path / "run", run_id="spr_cancel01",
        tenant_id="t", user_id="u", media_id="c", mode="scan",
        question="取消", lang="zh", pack_id="generic",
        budget=PlanBudget(max_calls=240, deadline_s=60), cancel_file=cancel))
    assert summary["status"] == "cancelled"
    assert summary["finished_at"]
    tasks = [json.loads(line) for line in
             (tmp_path / "run" / "superpod" / "tasks.jsonl").read_text().splitlines()]
    assert any(row.get("skip_reason") == "cancelled_by_user" for row in tasks)
    # L0 是最先执行的；取消发生在派发新节点前，L0 结果仍应保留
    assert any(row["kind"] == "L0.scan" for row in tasks)
