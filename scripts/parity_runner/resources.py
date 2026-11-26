"""Best-effort OS process-group CPU sampling with explicit completeness."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path


def _linux_group_cpu(pgid: int) -> tuple[float, bool] | None:
    proc = Path("/proc")
    if not proc.is_dir():
        return None
    ticks = float(os.sysconf("SC_CLK_TCK"))
    total = 0.0
    found = False
    try:
        entries = list(proc.iterdir())
    except OSError:
        return None
    for entry in entries:
        if not entry.name.isdigit():
            continue
        try:
            raw = (entry / "stat").read_text(encoding="utf-8")
            fields = raw[raw.rfind(")") + 2:].split()
            if int(fields[2]) != pgid:
                continue
            total += (int(fields[11]) + int(fields[12])) / ticks
            found = True
        except (OSError, ValueError, IndexError):
            # A process may exit between directory enumeration and stat read.
            continue
    return total, True if found or entries else False


def _clock_seconds(value: str) -> float:
    days = 0
    if "-" in value:
        day_text, value = value.split("-", 1)
        days = int(day_text)
    fields = value.split(":")
    if len(fields) == 3:
        hours, minutes, seconds = int(fields[0]), int(fields[1]), float(fields[2])
    elif len(fields) == 2:
        hours, minutes, seconds = 0, int(fields[0]), float(fields[1])
    else:
        raise ValueError("invalid ps CPU time")
    return days * 86400 + hours * 3600 + minutes * 60 + seconds


def sample_process_group_cpu(pgid: int) -> tuple[float, bool]:
    """Return (CPU user+system seconds, complete) without treating unavailable as zero."""
    linux = _linux_group_cpu(pgid)
    if linux is not None:
        return linux
    try:
        completed = subprocess.run(
            ["ps", "-eo", "pid=,pgid=,time="],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=1,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return 0.0, False
    if completed.returncode != 0:
        return 0.0, False
    total = 0.0
    try:
        for line in completed.stdout.splitlines():
            fields = line.split()
            if len(fields) >= 3 and int(fields[1]) == pgid:
                total += _clock_seconds(fields[2])
    except (ValueError, IndexError):
        return 0.0, False
    return total, True
