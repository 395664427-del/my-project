"""Serial Popen execution with process-group, wall, storage and rusage controls."""
from __future__ import annotations

import os
import resource
import signal
import subprocess
import time
from pathlib import Path
from typing import Any

from .common import RunnerError, canonical_json_bytes, lexists, require
from .network import CHILD_DIR, NetworkAuthorizer, counter_environment
from .resources import sample_process_group_cpu
from .telemetry import TelemetryHub, telemetry_environment
from .acceptance import normalize_usage


def directory_size(path: Path) -> int:
    """Count regular-file bytes without following output symlinks."""
    total = 0
    for root, dirs, files in os.walk(path, followlinks=False):
        for name in dirs:
            require(not (Path(root) / name).is_symlink(), "OUTPUT_SYMLINK_NOT_ALLOWED",
                    "attempt 输出目录不允许符号链接。",
                    "Symlinks are not allowed in attempt output directories.")
        for name in files:
            item = Path(root) / name
            require(not item.is_symlink(), "OUTPUT_SYMLINK_NOT_ALLOWED",
                    "attempt 输出文件不允许符号链接。",
                    "Symlinks are not allowed in attempt output files.")
            try:
                total += item.stat().st_size
            except FileNotFoundError:
                # A concurrently removed temporary file did not survive as output.
                continue
    return total


def _rusage_cpu_seconds() -> float:
    usage = resource.getrusage(resource.RUSAGE_CHILDREN)
    return float(usage.ru_utime + usage.ru_stime)


def _live_group_members(pgid: int) -> list[int] | None:
    """Return non-zombie process ids in a group, or None if unavailable.

    ``ps`` may be denied in a sandbox. In that case killpg(0) can still prove that
    no process group remains; it cannot prove emptiness when a group still exists.
    """
    def killpg_fallback() -> list[int] | None:
        try:
            os.killpg(pgid, 0)
        except ProcessLookupError:
            return []
        except PermissionError:
            return None
        return None

    try:
        completed = subprocess.run(
            ["ps", "-eo", "pid=,pgid=,stat="],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=2,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return killpg_fallback()
    if completed.returncode != 0:
        return killpg_fallback()
    members: list[int] = []
    for line in completed.stdout.splitlines():
        fields = line.split()
        if len(fields) < 3:
            continue
        try:
            pid, group = int(fields[0]), int(fields[1])
        except ValueError:
            continue
        if group == pgid and not fields[2].startswith("Z"):
            members.append(pid)
    return members


def _wait(proc: subprocess.Popen[Any], timeout: float) -> bool:
    try:
        proc.wait(timeout=max(0.0, timeout))
        return True
    except subprocess.TimeoutExpired:
        return False


def _terminate_group(proc: subprocess.Popen[Any], grace_s: float) -> dict[str, Any]:
    pgid = proc.pid  # start_new_session=True makes the child a process-group leader.
    record: dict[str, Any] = {
        "pgid": pgid,
        "sigterm_sent": False,
        "sigkill_sent": False,
        "leader_reaped": False,
    }
    if proc.poll() is None:
        try:
            os.killpg(pgid, signal.SIGTERM)
            record["sigterm_sent"] = True
        except ProcessLookupError:
            pass
        if not _wait(proc, grace_s):
            try:
                os.killpg(pgid, signal.SIGKILL)
                record["sigkill_sent"] = True
            except ProcessLookupError:
                pass
            _wait(proc, 2.0)
    if proc.poll() is None:
        # Last-resort leader kill still avoids future.cancel-style false completion.
        try:
            os.kill(proc.pid, signal.SIGKILL)
            record["sigkill_sent"] = True
        except ProcessLookupError:
            pass
        _wait(proc, 2.0)
    record["leader_reaped"] = proc.poll() is not None
    # SIGTERM may have been ignored by a grandchild after the leader exited.
    members = _live_group_members(pgid)
    if members:
        try:
            os.killpg(pgid, signal.SIGKILL)
            record["sigkill_sent"] = True
        except ProcessLookupError:
            pass
        time.sleep(0.02)
        members = _live_group_members(pgid)
    record["live_group_members"] = members
    record["process_group_terminated"] = members == [] and record["leader_reaped"]
    return record


def _base_environment(root: Path, attempt_dir: Path, entrypoint_env: dict[str, str],
                      extra_env: dict[str, str] | None) -> dict[str, str]:
    home = attempt_dir / "home"
    tmp = attempt_dir / ".runner" / "tmp"
    home.mkdir(exist_ok=True)
    tmp.mkdir(parents=True, exist_ok=True)
    python_paths = [os.fspath(CHILD_DIR), os.fspath(root / "src")]
    for value in entrypoint_env.get("PYTHONPATH", "").split(os.pathsep):
        if value:
            candidate = Path(value)
            python_paths.append(os.fspath((root / candidate).resolve() if not candidate.is_absolute()
                                          else candidate.resolve()))
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": os.fspath(home),
        "TMPDIR": os.fspath(tmp),
        "LC_ALL": "C.UTF-8",
        "PYTHONNOUSERSITE": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONPATH": os.pathsep.join(dict.fromkeys(python_paths)),
        "PANOPTES_VAR_DIR": os.fspath(attempt_dir / "var"),
        "NO_PROXY": "*",
        "no_proxy": "*",
    }
    for key, value in (extra_env or {}).items():
        require(key.startswith("PARITY_TEST_"), "CHILD_ENV_NOT_ALLOWED",
                "额外测试环境变量必须使用 PARITY_TEST_ 前缀。",
                "Additional test environment variables must use the PARITY_TEST_ prefix.")
        env[key] = str(value)
    return env


def run_controlled_process(root: Path, argv: list[str], attempt_dir: Path, caps: dict[str, Any], *,
                           entrypoint_env: dict[str, str] | None = None,
                           extra_env: dict[str, str] | None = None,
                           zero_model_expected: bool = False,
                           poll_interval_s: float = 0.05,
                           terminate_grace_s: float = 0.1,
                           late_settle_s: float = 0.1,
                           cpu_sampler=None) -> dict[str, Any]:
    """Run exactly one attempt; there is no retry, best-of-N or whole-unit rerun."""
    require(bool(argv), "EMPTY_COMMAND", "受控命令不能为空。", "The controlled command is empty.")
    require(not lexists(attempt_dir), "ATTEMPT_DIR_ALREADY_EXISTS",
            "attempt_dir 必须不存在，禁止复用。", "attempt_dir must not exist; reuse is forbidden.")
    wall_cap = float(caps["wall_seconds"])
    storage_cap = int(caps["storage_bytes"])
    cpu_cap = float(caps["cpu_seconds"])
    decode_cap = float(caps.get("decode_seconds", cpu_cap))
    http_cap = int(caps["http_attempts"])
    require(wall_cap > 0 and storage_cap >= 0 and cpu_cap >= 0 and http_cap >= 0,
            "PROCESS_CAP_INVALID", "进程 cap 无效。", "A process cap is invalid.")
    attempt_dir.mkdir(parents=True, exist_ok=False)
    authorizer = NetworkAuthorizer(attempt_dir, http_cap, attempt_dir.name)
    authorizer.start()
    telemetry = TelemetryHub(attempt_dir, attempt_dir.name)
    try:
        telemetry.start()
    except BaseException:
        authorizer.close()
        raise
    try:
        env = _base_environment(root, attempt_dir, entrypoint_env or {}, extra_env)
        env.update(counter_environment(authorizer))
        env.update(telemetry_environment(telemetry))
        require(directory_size(attempt_dir) <= storage_cap, "STORAGE_CAP_EXCEEDED",
                "runner 元数据已超过存储 cap，拒绝启动子进程。",
                "Runner metadata already exceeds the storage cap; child startup is denied.")
    except BaseException:
        telemetry.close()
        authorizer.close()
        raise
    started = time.monotonic()
    cpu_before = _rusage_cpu_seconds()
    result: dict[str, Any] = {
        "schema_version": "043-controlled-attempt@1",
        "status": "FAILED_CONTROLLED",
        "reason": "NOT_TERMINATED",
        "attempt_dir": os.fspath(attempt_dir),
        "attempts_started": 1,
        "best_of_n": False,
        "whole_unit_retry": False,
        "popen_start_new_session": True,
        "stdio_policy": "DEVNULL; child stdout/stderr are neither printed nor persisted",
        "usage": normalize_usage(None),
        "actual_decode_seconds": None,
        "cpu_scope": "resource.RUSAGE_CHILDREN delta (includes watchdog ps overhead; descendants not independently reaped may be missing)",
    }
    proc: subprocess.Popen[Any] | None = None
    reason = ""
    wall_seconds = 0.0
    storage_before_late = 0
    network_before_late = 0
    termination: dict[str, Any] = {
        "pgid": None,
        "sigterm_sent": False,
        "sigkill_sent": False,
        "leader_reaped": False,
        "live_group_members": None,
        "process_group_terminated": False,
    }
    sampler = cpu_sampler or sample_process_group_cpu
    periodic_cpu_seconds: float | None = None
    periodic_cpu_complete = False
    try:
        proc = subprocess.Popen(
            argv,
            cwd=root,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
            close_fds=True,
        )
        result["pid"] = proc.pid
        termination["pgid"] = proc.pid
        while proc.poll() is None:
            wall_seconds = time.monotonic() - started
            if wall_seconds >= wall_cap:
                reason = "WALL_DEADLINE_EXCEEDED"
                break
            sampled_cpu, periodic_cpu_complete = sampler(proc.pid)
            if periodic_cpu_complete:
                periodic_cpu_seconds = float(sampled_cpu)
                if periodic_cpu_seconds > cpu_cap:
                    reason = "CPU_CAP_EXCEEDED"
                    break
            if telemetry.current_decode_seconds() > decode_cap:
                reason = "DECODE_CAP_EXCEEDED"
                break
            try:
                if directory_size(attempt_dir) > storage_cap:
                    reason = "STORAGE_CAP_EXCEEDED"
                    break
            except RunnerError as exc:
                reason = exc.code
                break
            time.sleep(poll_interval_s)
        if not reason and proc.poll() not in (None, 0):
            reason = "EXIT_NONZERO"
        live = _live_group_members(proc.pid)
        if reason or live:
            if not reason:
                reason = "ORPHANED_PROCESS_GROUP"
            termination = _terminate_group(proc, terminate_grace_s)
        else:
            _wait(proc, 0)
            termination.update({
                "leader_reaped": proc.poll() is not None,
                "live_group_members": live,
                "process_group_terminated": live == [] and proc.poll() is not None,
            })
        wall_seconds = time.monotonic() - started
    except Exception as exc:
        reason = exc.code if isinstance(exc, RunnerError) else "SPAWN_OR_WATCHDOG_FAILED"
        if proc is not None:
            termination = _terminate_group(proc, terminate_grace_s)
        wall_seconds = time.monotonic() - started
    network_after = authorizer.snapshot()
    decode_after = telemetry.snapshot()
    network_before_late = int(network_after["used"])
    decode_before_late = float(decode_after["decode_seconds"])
    denied_before_late = int(network_after["denied"])
    protocol_before_late = int(network_after["protocol_denied"])
    storage_before_late = directory_size(attempt_dir)
    if late_settle_s > 0:
        time.sleep(late_settle_s)
    network_late = authorizer.close()
    decode_late = telemetry.close()
    storage_after_late = directory_size(attempt_dir)
    cpu_after = _rusage_cpu_seconds()
    cpu_seconds = max(0.0, cpu_after - cpu_before)
    late_bytes = max(0, storage_after_late - storage_before_late)
    late_http = max(0, int(network_late["used"]) - network_before_late)
    if not reason and int(network_late["protocol_denied"]) > 0:
        reason = "NETWORK_PROTOCOL_DENIED"
    if not reason and not network_late["channel_intact"]:
        reason = "NETWORK_CHANNEL_TAMPERED"
    if not reason and int(decode_late["protocol_denied"]) > 0:
        reason = "TELEMETRY_PROTOCOL_DENIED"
    if not reason and not decode_late["channel_intact"]:
        reason = "TELEMETRY_CHANNEL_TAMPERED"
    if not reason and decode_late["decode_calls"] > 0 and not decode_late["decode_complete"]:
        reason = "DECODE_MEASUREMENT_INCOMPLETE"
    if not reason and int(network_late["denied"]) > 0:
        reason = "NETWORK_CAP_DENIED"
    if not reason and periodic_cpu_complete and periodic_cpu_seconds is not None \
            and periodic_cpu_seconds > cpu_cap:
        reason = "CPU_CAP_EXCEEDED"
    if not reason and cpu_seconds > cpu_cap:
        reason = "CPU_CAP_EXCEEDED"
    if not reason:
        reason = "COMPLETED"
    status = "COMPLETED" if reason == "COMPLETED" and termination["process_group_terminated"] else "FAILED_CONTROLLED"
    if reason == "COMPLETED" and status != "COMPLETED":
        reason = "PROCESS_GROUP_TERMINATION_UNPROVEN"
    if (zero_model_expected and int(network_late["used"]) == 0
            and int(network_late["denied"]) == 0
            and int(network_late["protocol_denied"]) == 0
            and network_late["channel_intact"]):
        usage = {"input_tokens": 0, "output_tokens": 0, "usage_available": True,
                 "basis": "declared_zero_model_unit_and_zero_instrumented_http"}
    else:
        usage = normalize_usage(None)
    result.update({
        "status": status,
        "reason": reason,
        "returncode": proc.poll() if proc is not None else None,
        "wall_seconds": wall_seconds,
        "wall_cap_seconds": wall_cap,
        "actual_cpu_seconds": cpu_seconds,
        "cpu_cap_seconds": cpu_cap,
        "actual_decode_seconds": (None if decode_late["decode_calls"] == 0
                                  else float(decode_late["decode_seconds"])),
        "decode": decode_late,
        "resource_sampling": {
            "periodic_cpu_seconds": periodic_cpu_seconds if periodic_cpu_complete else None,
            "periodic_cpu_complete": periodic_cpu_complete,
            "sampler": getattr(sampler, "__name__", type(sampler).__name__),
            "decode_cap_seconds": decode_cap,
        },
        "actual_storage_bytes_before_result": storage_after_late,
        "storage_cap_bytes": storage_cap,
        "http": network_late,
        "http_accounting": "parent-memory append-only authorization over Unix socket; pre-send requests/httpx2/httpx instrumentation",
        "usage": usage,
        "late_status": {
            "settle_seconds": late_settle_s,
            "additional_output_bytes": late_bytes,
            "additional_decode_seconds": max(0.0, float(decode_late["decode_seconds"]) - decode_before_late),
            "additional_http_attempts": late_http,
            "additional_denied": max(0, int(network_late["denied"]) - denied_before_late),
            "additional_protocol_denied": max(0, int(network_late["protocol_denied"]) - protocol_before_late),
            "observed": bool(late_bytes or late_http),
            "usage": normalize_usage(None),
        },
        "termination": termination,
        "partial_cost_preserved": True,
        "overshoot": {
            "wall": wall_seconds > wall_cap,
            "cpu": cpu_seconds > cpu_cap,
            "decode": float(decode_late["decode_seconds"]) > decode_cap,
            "storage": storage_after_late > storage_cap,
            "http": int(network_late["used"]) > http_cap,
        },
    })
    result_path = attempt_dir / ".runner" / "result.json"
    result_path.write_bytes(canonical_json_bytes(result))
    result["actual_storage_bytes"] = directory_size(attempt_dir)
    result["overshoot"]["storage"] = result["actual_storage_bytes"] > storage_cap
    if result["overshoot"]["storage"] and result["status"] == "COMPLETED":
        result["status"] = "FAILED_CONTROLLED"
        result["reason"] = "STORAGE_CAP_EXCEEDED"
    result_path.write_bytes(canonical_json_bytes(result))
    return result
