"""046 US4 (T028): Offline 4-arm MINERVA eval_anchor runner isolation + retired run_once guard."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from panoptes.agent.harness import HarnessResult
from panoptes.agent.session.service import SessionTurnResult

pytestmark = pytest.mark.integration

ROOT = Path(__file__).resolve().parents[2]


def _make_dummy_mp4(path: Path, frames: int = 8) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 4.0, (160, 90))
    for _ in range(frames):
        writer.write(np.full((90, 160, 3), 64, dtype=np.uint8))
    writer.release()


def test_eval_anchor_cli_help() -> None:
    script = ROOT / "scripts" / "eval_anchor.py"
    proc = subprocess.run(
        [sys.executable, str(script), "--help"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0
    assert "minerva" in proc.stdout.lower()


def test_eval_anchor_four_arms_route_via_core_handle_turn_and_never_run_once(
    tmp_path: Path, monkeypatch,
) -> None:
    import scripts.eval_anchor as eval_anchor
    from panoptes.agent import core
    from panoptes.agent.loop import service as loop_service

    # Guard: retired loop/service.py::run_once must NEVER be invoked.
    def _retired_run_once(*_args, **_kwargs):
        raise AssertionError("Retired agent/loop/service.py::run_once must never be called")

    monkeypatch.setattr(loop_service, "run_once", _retired_run_once, raising=False)

    # Prepare 2 synthetic MINERVA items + tiny local mp4s.
    videos_dir = tmp_path / "videos"
    _make_dummy_mp4(videos_dir / "vid_m1.mp4")
    _make_dummy_mp4(videos_dir / "vid_m2.mp4")
    selection_path = tmp_path / "selection.json"
    selection_path.write_text(
        json.dumps({
            "items": [
                {
                    "item_id": "vid_m1:q1",
                    "dataset": "minerva",
                    "video_id": "vid_m1",
                    "question": "How many times did the object move?",
                    "options": ["1", "2", "3", "4", "5"],
                    "answer_key": "1",
                    "answer_text": "2",
                    "question_type": "Counting",
                    "duration_bucket": "lt5min",
                    "reasoning_timestamps": [1, 2],
                },
                {
                    "item_id": "vid_m2:q2",
                    "dataset": "minerva",
                    "video_id": "vid_m2",
                    "question": "Where is the camera relative to the house?",
                    "options": ["Left", "Right", "Front", "Back", "Top"],
                    "answer_key": "0",
                    "answer_text": "Left",
                    "question_type": "Spatial",
                    "duration_bucket": "lt5min",
                    "reasoning_timestamps": [1],
                },
            ],
        }, ensure_ascii=False),
        encoding="utf-8",
    )

    handle_turn_calls: list[dict] = []
    real_handle_turn = core.handle_turn

    def _spy_handle_turn(*args, **kwargs):
        handle_turn_calls.append({
            "video_ids": kwargs.get("video_ids"),
            "arm": (kwargs.get("context") or {}).get("eval_arm"),
        })
        return real_handle_turn(*args, **kwargs)

    monkeypatch.setattr(core, "handle_turn", _spy_handle_turn)

    def _fake_runner_factory(arm: str, *, item: dict, **_kw):
        def _runner(turn_context):
            ans_letter = "B" if arm == "agent" and item["item_id"] == "vid_m1:q1" else "A"
            txt = f"答案：{ans_letter}\n证据时间：00:01"
            return SessionTurnResult(
                working_set=turn_context.working_set,
                harness=HarnessResult(
                    ok=True,
                    text=txt,
                    engine_path="panoptes.InvestigationSession",
                    usage={"input_tokens": None, "output_tokens": None},
                ),
            )
        return _runner

    out_dir = tmp_path / "run_out"
    eval_anchor.run_minerva_evaluation(
        selection_path=selection_path,
        videos_dir=videos_dir,
        output_dir=out_dir,
        arms=("agent", "single_frame", "uniform", "dense"),
        limit=2,
        runner_factory=_fake_runner_factory,
    )

    # All 4 arms ran both items via core.handle_turn (8 calls total), never retired run_once.
    assert len(handle_turn_calls) == 8
    assert {c["arm"] for c in handle_turn_calls} == {"agent", "single_frame", "uniform", "dense"}

    metrics_path = out_dir / "metrics.json"
    report_path = out_dir / "report.md"
    assert metrics_path.is_file()
    assert report_path.is_file()
    metrics = json.loads(metrics_path.read_text(encoding="utf-8"))
    for arm in ("agent", "single_frame", "uniform", "dense"):
        assert arm in metrics["arms"]
        assert (out_dir / f"predictions.{arm}.jsonl").is_file()
        assert (out_dir / f"trace.{arm}.jsonl").is_file()
    assert metrics["arms"]["agent"]["accuracy"] == 1.0
    # Unknown token metrics must remain None / unknown, never 0.
    assert metrics["arms"]["agent"]["tokens_in_total"] is None
    assert "external" in report_path.read_text(encoding="utf-8").lower() or "外部锚点" in report_path.read_text(encoding="utf-8")


def test_eval_anchor_without_model_profile_reports_blocked_honestly(tmp_path: Path) -> None:
    import scripts.eval_anchor as eval_anchor

    videos_dir = tmp_path / "videos"
    _make_dummy_mp4(videos_dir / "vid_nom.mp4")
    selection_path = tmp_path / "sel_nom.json"
    selection_path.write_text(
        json.dumps({
            "items": [{
                "item_id": "vid_nom:q1",
                "dataset": "minerva",
                "video_id": "vid_nom",
                "question": "Q?",
                "options": ["1", "2", "3", "4", "5"],
                "answer_key": "0",
                "answer_text": "1",
                "question_type": "Reading",
                "duration_bucket": "lt5min",
            }],
        }),
        encoding="utf-8",
    )
    out_dir = tmp_path / "run_blocked"
    metrics = eval_anchor.run_minerva_evaluation(
        selection_path=selection_path,
        videos_dir=videos_dir,
        output_dir=out_dir,
        arms=("agent",),
        limit=1,
    )
    arm_data = metrics["arms"]["agent"]
    assert arm_data["status"] == "blocked"
    assert arm_data["reason"] == "BLOCKED(no_model)"
    assert arm_data["accuracy"] is None
