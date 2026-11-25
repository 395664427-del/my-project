#!/usr/bin/env python3
"""Run-directory IO: artifacts, manifest, summary, single-flight lock."""
from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

LOCK_STALE_S = 6 * 3600


def _dump(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def _load(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


@dataclass
class RunPaths:
    root: Path

    def __post_init__(self) -> None:
        self.root = Path(self.root)

    @property
    def cases_dir(self) -> Path:
        return self.root / "cases"

    def case_meta(self, key: str) -> Path:
        return self.cases_dir / f"{key}.json"

    def case_answer(self, key: str) -> Path:
        return self.cases_dir / f"{key}.md"

    def case_run(self, key: str) -> Path:
        return self.cases_dir / f"{key}.run.json"

    def case_trace(self, key: str) -> Path:
        return self.cases_dir / f"{key}.trace.json"

    def case_events(self, key: str) -> Path:
        return self.cases_dir / f"{key}.events.json"

    @property
    def manifest(self) -> Path:
        return self.root / "manifest.json"

    @property
    def summary(self) -> Path:
        return self.root / "summary.json"

    def report(self, name: str) -> Path:
        return self.root / name

    def ensure(self) -> None:
        self.cases_dir.mkdir(parents=True, exist_ok=True)

    def has_terminal(self, key: str) -> bool:
        meta = _load(self.case_meta(key))
        if not meta:
            return False
        if not self.case_answer(key).is_file():
            return False
        return str(meta.get("status") or "") not in ("", "running", "queued", "timeout")

    def write_case(self, key: str, *, meta: dict, answer: str,
                   run_view: dict | None = None, trace: dict | None = None,
                   events: dict | None = None) -> None:
        self.ensure()
        self.case_answer(key).write_text(answer or "", encoding="utf-8")
        _dump(self.case_meta(key), meta)
        if run_view is not None:
            _dump(self.case_run(key), run_view)
        if trace is not None:
            _dump(self.case_trace(key), trace)
        if events is not None:
            _dump(self.case_events(key), events)

    def read_manifest(self) -> dict:
        return _load(self.manifest)

    def write_manifest(self, payload: dict) -> None:
        _dump(self.manifest, payload)

    def read_summary(self) -> dict:
        return _load(self.summary)

    def write_summary(self, payload: dict) -> None:
        _dump(self.summary, payload)

    # -- single-flight -----------------------------------------------------
    def acquire(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        lock = self.root / ".lock"
        if lock.is_file():
            body = _load(lock)
            age = time.time() - float(body.get("ts") or 0)
            pid = int(body.get("pid") or 0)
            if age < LOCK_STALE_S and pid and _pid_alive(pid):
                raise RuntimeError(
                    f"{self.root} 已有进程在跑（pid={pid}，{int(age)}s 前加锁）；"
                    "换一个 --out，或确认后删除 .lock")
        _dump(lock, {"pid": os.getpid(), "ts": time.time()})

    def release(self) -> None:
        lock = self.root / ".lock"
        try:
            body = _load(lock)
            if int(body.get("pid") or 0) == os.getpid():
                lock.unlink()
        except OSError:
            pass


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def case_meta_payload(*, key: str, case_id: str, scenario: str, lang: str,
                      video_id: str, prompt_sha: str, conversation_id: str,
                      run_id: str, status: str, execution_status: str,
                      wait_s: float, repeat: int, metrics: dict,
                      run_view: dict | None, extra: dict | None = None) -> dict:
    run = (run_view or {}).get("run") or {}
    plan = run.get("plan") or {}
    cost = run.get("cost") or {}
    payload = {
        "key": key,
        "case_id": case_id,
        "scenario": scenario,
        "lang": lang,
        "video_id": video_id,
        "prompt_sha": prompt_sha,
        "conversation_id": conversation_id,
        "run_id": run_id,
        "repeat": repeat,
        "status": status,
        "execution_status": execution_status,
        "wait_s": wait_s,
        "chars": metrics.get("chars"),
        "calls": cost.get("calls"),
        "input_tokens": cost.get("input_tokens"),
        "output_tokens": cost.get("output_tokens"),
        "level": plan.get("level"),
        "investigation_id": plan.get("investigation_id"),
        "session_trace_id": plan.get("session_trace_id"),
        "degradations": run.get("degradations"),
        "lead_found": metrics.get("lead_found"),
        "lead_body_len": metrics.get("lead_body_len"),
        "lead_excerpt": metrics.get("lead_excerpt"),
        "timestamps": metrics.get("timestamps"),
        "sentinels": metrics.get("sentinels"),
        "truncation": metrics.get("truncation"),
        "promise_head": metrics.get("promise_head"),
        "flags": metrics.get("flags"),
        "answer_sha": metrics.get("answer_sha"),
        "finished_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
    }
    payload.update(extra or {})
    return payload
