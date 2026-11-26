"""回放与对比：一次运行 → 回放 → 确定性证据一致；重跑同输入证据集相同。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from panoptes.agent.superpod.artifacts import RunArtifacts
from panoptes.agent.superpod.plan import PlanBudget
from panoptes.agent.superpod.run import RunOptions, run_superpod

pytestmark = pytest.mark.integration


def _video(tmp_path: Path) -> str:
    import subprocess

    path = tmp_path / "replay.mp4"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
         "testsrc=size=320x240:rate=5", "-t", "10", "-pix_fmt", "yuv420p", str(path)],
        check=True,
    )
    return str(path)


def test_replay_and_rerun_have_same_deterministic_evidence(tmp_path):
    video = _video(tmp_path)
    first = run_superpod(RunOptions(
        media_path=video, out_dir=tmp_path / "a", run_id="spr_replay01",
        tenant_id="t", user_id="u", media_id="r", mode="scan", question="回放",
        lang="zh", pack_id="generic", budget=PlanBudget(max_calls=10, deadline_s=60)))
    second = run_superpod(RunOptions(
        media_path=video, out_dir=tmp_path / "b", run_id="spr_replay01",
        tenant_id="t", user_id="u", media_id="r", mode="scan", question="回放",
        lang="zh", pack_id="generic", budget=PlanBudget(max_calls=10, deadline_s=60)))
    assert first["plan_hash"] == second["plan_hash"]

    replay = RunArtifacts(tmp_path / "a", "spr_replay01").replay()
    assert replay["plan_hash"] == first["plan_hash"]
    assert replay["evidence_ids"]
    ids_a = set(replay["evidence_ids"])
    ids_b = set(RunArtifacts(tmp_path / "b", "spr_replay01").replay()["evidence_ids"])
    assert ids_a == ids_b
    assert replay["nondeterministic_ids"] == []
    claims = json.loads((tmp_path / "a" / "superpod" / "claims.json").read_text())
    assert claims["run_id"] == "spr_replay01"
