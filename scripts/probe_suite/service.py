#!/usr/bin/env python3
"""Service lifecycle helper: start / status / stop the local platform.

The probe harness never restarts a platform that is already serving: a restart
kills in-flight runs, and the platform truthfully marks those runs failed
(AGENTS.md).  `start` is therefore idempotent - it only boots when `/api/health`
is unreachable.  `restart` requires `--yes` and refuses while any probe run
directory still holds a live `.lock`.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlparse


def health(base_url: str, timeout: float = 3) -> dict | None:
    url = base_url.rstrip("/") + "/api/health"
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", "replace"))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError):
        return None


def pidfile_for(port: int) -> Path:
    root = Path("var/probe-suite")
    root.mkdir(parents=True, exist_ok=True)
    return root / f"serve-{port}.pid"


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _read_pid(path: Path) -> int:
    try:
        return int(json.loads(path.read_text(encoding="utf-8")).get("pid") or 0)
    except (OSError, json.JSONDecodeError, TypeError, ValueError):
        return 0


def _locks() -> list[Path]:
    root = Path("var/probe")
    if not root.is_dir():
        return []
    out = []
    for lock in root.glob("*/.lock"):
        try:
            body = json.loads(lock.read_text(encoding="utf-8"))
            pid = int(body.get("pid") or 0)
        except (OSError, json.JSONDecodeError, TypeError, ValueError):
            continue
        if pid and _pid_alive(pid):
            out.append(lock)
    return out


def python_executable(repo_root: Path | None = None) -> str:
    """Prefer the repo venv so panoptes/platform deps are importable."""
    root = Path(repo_root or Path.cwd())
    candidate = root / ".venv" / "bin" / "python"
    return str(candidate) if candidate.is_file() else sys.executable


def ensure_service(base_url: str, *, allowed_hosts: str = "",
                   log_path: str = "var/log/probe-serve.log",
                   timeout_s: int = 120, repo_root: Path | None = None) -> dict:
    current = health(base_url)
    if current is not None:
        return {"started": False, "health": current, "reason": "already_healthy"}
    port = urlparse(base_url).port or 18898
    host = urlparse(base_url).hostname or "127.0.0.1"
    if host not in ("127.0.0.1", "localhost", "::1"):
        raise RuntimeError(f"只能拉起本机服务；{base_url} 指向远端主机，请手动部署")
    root = Path(repo_root or Path.cwd())
    log = root / log_path
    log.parent.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    hosts = allowed_hosts or env.get("PANOPTES_MODEL_URL_ALLOWED_HOSTS", "")
    if hosts:
        env["PANOPTES_MODEL_URL_ALLOWED_HOSTS"] = hosts
    cmd = [python_executable(root), "-m", "panoptes.platform", "serve",
           "--host", host, "--port", str(port)]
    with open(log, "ab") as handle:
        proc = subprocess.Popen(cmd, cwd=str(root), env=env,
                                stdout=handle, stderr=subprocess.STDOUT,
                                start_new_session=True)
    pf = pidfile_for(port)
    pf.write_text(json.dumps({"pid": proc.pid, "port": port, "cmd": cmd,
                              "log": str(log), "started_at": time.time()}) + "\n",
                  encoding="utf-8")
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        time.sleep(1.5)
        if proc.poll() is not None:
            raise RuntimeError(f"服务启动后退出（code={proc.returncode}），看日志 {log}")
        current = health(base_url)
        if current is not None:
            # The port may have been taken by another process in the race between
            # our pre-check and the spawn; that process would make our child fail
            # to bind. Give it a moment, then require our own child to still live.
            time.sleep(1.0)
            if proc.poll() is not None:
                raise RuntimeError(
                    f"端口 {port} 已被其它进程占用（我们的子进程已退出 code={proc.returncode}）。"
                    f"这通常意味着另一个会话/服务正在服务 {base_url}；不要重启它，"
                    f"直接对现有服务跑 probe，或换一个 --base-url。日志 {log}")
            return {"started": True, "pid": proc.pid, "health": current,
                    "log": str(log), "allowed_hosts": bool(hosts)}
    raise RuntimeError(f"服务 {timeout_s}s 内未通过 /api/health，看日志 {log}")


def stop_service(port: int) -> dict:
    pf = pidfile_for(port)
    pid = _read_pid(pf)
    if not pid:
        return {"stopped": False, "reason": "no_pidfile"}
    if not _pid_alive(pid):
        pf.unlink(missing_ok=True)
        return {"stopped": False, "reason": "already_exited"}
    os.kill(pid, 15)
    for _ in range(40):
        if not _pid_alive(pid):
            break
        time.sleep(0.5)
    if _pid_alive(pid):
        os.kill(pid, 9)
    pf.unlink(missing_ok=True)
    return {"stopped": True, "pid": pid}


def assert_no_active_runs() -> None:
    locks = _locks()
    if locks:
        raise RuntimeError("还有探针批次在跑（.lock 存活）："
                           + ", ".join(str(p) for p in locks)
                           + "；等它结束再重启，别把运行中的轮次打断。")
