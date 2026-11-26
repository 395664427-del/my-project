"""Offline decode/CPU telemetry and unified preplan enforcement tests."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts.parity_runner.common import RunnerError
from scripts.parity_runner.plan import load_linked_documents
from scripts.parity_runner.process import run_controlled_process
from scripts.parity_runner.readiness import readiness_report
from scripts.parity_runner.unified import (
    build_unified_invocation,
    run_with_preplan_guard,
    static_preplan_calls,
)

ROOT = Path(__file__).resolve().parents[2]


def _caps(*, cpu: float = 30.0, decode: float = 30.0, wall: float = 4.0) -> dict:
    return {
        "cpu_seconds": cpu, "decode_seconds": decode, "wall_seconds": wall,
        "storage_bytes": 4_000_000, "http_attempts": 0,
    }


def test_opencv_and_fake_ffmpeg_decode_seconds_are_measured_per_call(tmp_path: Path) -> None:
    attempt = tmp_path / "decode-per-call"
    fake_bin = tmp_path / "fake-bin"
    fake_bin.mkdir()
    fake_ffmpeg = fake_bin / "ffmpeg"
    fake_ffmpeg.write_text(f"#!{sys.executable}\nimport time\ntime.sleep(0.02)\n", encoding="utf-8")
    fake_ffmpeg.chmod(0o755)
    child = r'''
import json, os
from pathlib import Path
import cv2
import numpy as np
import subprocess
out = Path(os.environ["PARITY_TEST_OUT"])
video = out / "tiny-synthetic.avi"
writer = cv2.VideoWriter(str(video), cv2.VideoWriter_fourcc(*"MJPG"), 3.0, (64, 48))
for index in range(3):
    writer.write(np.full((48, 64, 3), index * 40, dtype=np.uint8))
writer.release()
cap = cv2.VideoCapture(str(video))
observed = []
for _ in range(3):
    ok, frame = cap.read()
    observed.append(bool(ok and frame is not None))
cap.release()
os.environ["PATH"] = os.environ["PARITY_TEST_FAKE_BIN"] + os.pathsep + os.environ["PATH"]
subprocess.run(["ffmpeg", "-i", "synthetic-only"], check=True)
(out / "observed.json").write_text(json.dumps(observed))
'''
    result = run_controlled_process(
        ROOT, [sys.executable, "-c", child], attempt, _caps(),
        extra_env={
            "PARITY_TEST_OUT": os.fspath(attempt),
            "PARITY_TEST_FAKE_BIN": os.fspath(fake_bin),
        },
        poll_interval_s=0.01, late_settle_s=0.02,
    )
    assert json.loads((attempt / "observed.json").read_text()) == [True, True, True]
    assert result["status"] == "COMPLETED", result
    decode = result["decode"]
    assert decode["decode_calls"] == 4
    assert decode["decoded_frames"] == 3
    assert decode["decode_complete"] is True
    assert decode["by_engine"]["opencv"]["calls"] == 3
    assert decode["by_engine"]["ffmpeg"]["calls"] == 1
    assert result["actual_decode_seconds"] > 0
    assert all(call["seconds"] >= 0 for call in decode["calls"])
    assert all(len(call["pts"]) == call["frames"] for call in decode["calls"])


def test_active_decode_is_killed_at_cap_and_marked_late_incomplete(tmp_path: Path) -> None:
    attempt = tmp_path / "decode-cap"
    child = r'''
import time
import parity_telemetry
token = parity_telemetry.start_decode("opencv", "slow-decode", "test.slow")
time.sleep(1.0)
parity_telemetry.finish_decode(token, success=True, frames=1, pts=[1.0])
'''
    result = run_controlled_process(
        ROOT, [sys.executable, "-c", child], attempt,
        _caps(decode=0.05, wall=2.0),
        poll_interval_s=0.01, terminate_grace_s=0.02, late_settle_s=0.02,
    )
    assert result["reason"] == "DECODE_CAP_EXCEEDED", result
    decode = result["decode"]
    assert decode["decode_complete"] is False
    assert decode["decode_calls"] == 1
    assert decode["calls"][0]["late"] is True
    assert decode["calls"][0]["complete"] is False
    assert result["actual_decode_seconds"] >= 0.04
    assert result["termination"]["process_group_terminated"] is True


def test_process_group_cpu_cap_kills_and_incomplete_sampler_is_not_zero(tmp_path: Path) -> None:
    attempt = tmp_path / "cpu-cap"
    child = (
        "import signal,time; signal.signal(signal.SIGTERM, signal.SIG_IGN); "
        "\nwhile True: time.sleep(0.02)"
    )
    result = run_controlled_process(
        ROOT, [sys.executable, "-c", child], attempt,
        _caps(cpu=2.0, wall=3.0),
        cpu_sampler=lambda _pgid: (5.0, True),
        poll_interval_s=0.01, terminate_grace_s=0.02, late_settle_s=0.01,
    )
    assert result["reason"] == "CPU_CAP_EXCEEDED"
    assert result["resource_sampling"]["periodic_cpu_seconds"] == 5.0
    assert result["resource_sampling"]["periodic_cpu_complete"] is True
    assert result["termination"]["process_group_terminated"] is True

    other = tmp_path / "cpu-incomplete"
    incomplete = run_controlled_process(
        ROOT, [sys.executable, "-c", "pass"], other, _caps(),
        cpu_sampler=lambda _pgid: (0.0, False), late_settle_s=0.01,
    )
    assert incomplete["resource_sampling"]["periodic_cpu_seconds"] is None
    assert incomplete["resource_sampling"]["periodic_cpu_complete"] is False


def test_deleted_telemetry_socket_fails_closed_and_preserves_partial_decode(tmp_path: Path) -> None:
    attempt = tmp_path / "telemetry-deleted"
    child = r'''
import os, time
import parity_telemetry
token = parity_telemetry.start_decode("opencv", "deleted-decode", "test.slow")
os.unlink(os.environ["PANOPTES_PARITY_TELEMETRY_SOCKET"])
try:
    parity_telemetry.finish_decode(token, success=True, frames=1, pts=[1.0])
except RuntimeError:
    pass
'''
    result = run_controlled_process(
        ROOT, [sys.executable, "-c", child], attempt, _caps(),
        poll_interval_s=0.01, late_settle_s=0.01,
    )
    assert result["reason"] == "TELEMETRY_CHANNEL_TAMPERED"
    assert result["decode"]["channel_intact"] is False
    assert result["decode"]["decode_complete"] is False
    assert result["actual_decode_seconds"] is not None


def _invocation():
    documents = load_linked_documents(ROOT)
    unit = next(item for item in documents.preflight["units"] if item["unit_id"] == "unified_dialogue")
    return build_unified_invocation(
        unit, tenant_id="t_synthetic", user_id="u_synthetic",
        profile_id="p_synthetic", video_id="v_synthetic", conversation_id="c_synthetic")


def test_unified_preplan_guard_blocks_hook_before_harness() -> None:
    module = SimpleNamespace()
    module._evidence_plan_hint = lambda *args, **kwargs: {"preplan": "must-not-run"}
    module._plan_block = lambda *args, **kwargs: "must-not-run"
    called = {"harness": 0}

    class Runtime:
        def run(self, *args, **kwargs):
            module._evidence_plan_hint()
            called["harness"] += 1
            return SimpleNamespace(ok=True)

    with pytest.raises(RunnerError) as exc:
        run_with_preplan_guard(Runtime(), module, object(), SimpleNamespace(), object(), _invocation())
    assert exc.value.code == "UNIFIED_PREPLAN_NOT_ZERO"
    assert called["harness"] == 0


def test_unified_preplan_guard_allows_single_direct_run_without_preplan() -> None:
    module = SimpleNamespace()
    module._evidence_plan_hint = lambda *args, **kwargs: {"preplan": "unused"}
    module._plan_block = lambda *args, **kwargs: "unused"
    called = {"harness": 0}

    class Runtime:
        def run(self, *args, **kwargs):
            called["harness"] += 1
            return SimpleNamespace(ok=True)

    result = run_with_preplan_guard(Runtime(), module, object(), SimpleNamespace(), object(), _invocation())
    assert result.ok is True
    assert called["harness"] == 1


def test_readiness_separates_offline_mechanisms_from_external_evidence() -> None:
    report = readiness_report()
    assert report["real_run_status"] == "REAL_RUN_BLOCKED_NOT_FULLY_ENFORCED"
    mechanisms = report["offline_mechanisms"]
    blockers = report["execution_blockers"]
    assert len(mechanisms) == 7
    assert all(item["status"] == "CODE_CLOSED_OFFLINE" for item in mechanisms)
    assert all(item["real_run_evidence"] is False for item in mechanisms)
    assert len(blockers) == 8
    assert all(item["status"] == "EXTERNAL_EVIDENCE_PENDING" for item in blockers)
    assert all(item["offline_mechanism"] for item in blockers)


def test_static_preplan_scan_is_a_guard_input_not_execution_proof() -> None:
    source = '''
class PanoptesAgentRuntime:
    def run(self):
        self._evidence_plan_hint()
        self.harness.run()
'''
    assert static_preplan_calls(source) == [{"call": "_evidence_plan_hint", "line": 4}]
    clean = '''
class PanoptesAgentRuntime:
    def run(self):
        return self.harness.run()
'''
    assert static_preplan_calls(clean) == []

