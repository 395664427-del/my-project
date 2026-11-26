#!/usr/bin/env python3
"""Execution orchestration for the probe harness.

Design rules distilled from the historical batches (see docs/probe-suite/RUNBOOK.md):

* one conversation per case run, async chat (`Prefer: respond-async`) + polling;
* the answer is read from the assistant message payload, the run view supplies
  cost / degradations / trace id;
* every artifact is written as soon as a case finishes, so a crash or a timeout
  never loses finished cases and `--resume` can continue;
* a case that hits the wall-clock limit is recorded as `timeout`, never retried
  silently inside the same batch;
* the harness never restarts the platform itself (a restart truthfully fails the
  in-flight run and is a manual, deliberate action).
"""
from __future__ import annotations

import json
import sqlite3
import time
import traceback
from datetime import datetime
from pathlib import Path
from typing import Any

from . import analyze, report
from .client import ApiError, Client
from .store import RunPaths, case_meta_payload
from .suite import CaseRun, Suite, load_sidecar, write_sidecar

TERMINAL = analyze.TERMINAL_STATUSES


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def log(message: str, *, quiet: bool = False) -> None:
    if quiet:
        return
    print(message, flush=True)


def _message_text(message: dict, lang: str) -> str:
    text = message.get("text")
    if isinstance(text, dict):
        return str(text.get(lang) or text.get("zh") or text.get("en") or "")
    text = str(text or "")
    if text:
        return text
    payload = message.get("payload") or {}
    answer = payload.get("answer")
    if isinstance(answer, dict):
        inner = answer.get("text")
        if isinstance(inner, dict):
            return str(inner.get(lang) or inner.get("zh") or inner.get("en") or "")
        if inner:
            return str(inner)
    return ""


def _event_counts(db_path: Path, trace_id: str) -> dict:
    if not trace_id or not Path(db_path).is_file():
        return {}
    try:
        con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        rows = con.execute(
            "select type, count(*) from agent_run_events where trace_id=? group by type",
            (trace_id,)).fetchall()
        con.close()
    except sqlite3.Error:
        return {}
    return {str(k): int(v) for k, v in rows}


def resolve_db_path(suite: Suite, override: str = "",
                    repo_root: Path | None = None) -> Path | None:
    """Optional local DB used only for per-trace event counters.

    Cloud deployments often have no checkout / DB; every metric except the event
    counters comes from HTTP, so a missing DB is a graceful degradation.
    """
    candidates: list[Path] = []
    if override:
        candidates.append(Path(override).expanduser())
    if suite.platform.db_path:
        configured = Path(suite.platform.db_path).expanduser()
        if not configured.is_absolute() and repo_root:
            configured = Path(repo_root) / configured
        candidates.append(configured)
    if repo_root:
        candidates.append(Path(repo_root) / "var" / "platform.db")
    candidates.append(Path("var") / "platform.db")
    candidates.append(suite.path.parent / "platform.db")
    for candidate in candidates:
        if candidate.is_file():
            return candidate.resolve()
    return None


def _answer_hash(answer: str) -> str:
    import hashlib
    return hashlib.sha256(answer.encode("utf-8")).hexdigest()[:12]


# ---------------------------------------------------------------------------
# resolution / preflight
# ---------------------------------------------------------------------------
def resolve_videos(suite: Suite, client: Client, *, ingest: bool = False,
                   match_name: bool = True) -> dict[str, dict[str, str]]:
    """Map every case+lang to a platform video id.

    Resolution order per language: explicit `video_ids[lang]` / `video_id`,
    sidecar (`<suite>.resolved.json`), then a platform library match by filename.
    With `--ingest`, a missing file is uploaded once and reused for both languages.
    """
    library = client.list_videos()
    by_id = {str(v.get("id")): v for v in library}
    by_name = {str(v.get("name") or ""): v for v in library}
    sidecar = load_sidecar(suite)
    mapping: dict[str, dict[str, str]] = {}
    missing: list[str] = []
    dataset_root = Path(suite.dataset_dir) if suite.dataset_dir else None
    if dataset_root and not dataset_root.is_absolute():
        dataset_root = suite.path.parent / dataset_root
    uploaded_by_name: dict[str, str] = {}

    for case in suite.cases:
        raw = sidecar.get(case.id)
        sidecar_ids = raw if isinstance(raw, dict) else ({lang: raw for lang in suite.protocol.langs}
                                                         if raw else {})
        per_lang: dict[str, str] = {}
        for lang in suite.protocol.langs:
            vid = case.video_ids.get(lang) or case.video_id or str(sidecar_ids.get(lang) or "")
            if vid and vid in by_id:
                per_lang[lang] = vid
                continue
            if case.video and match_name:
                row = by_name.get(case.video)
                if row:
                    per_lang[lang] = str(row.get("id"))
                    continue
                if case.video in uploaded_by_name:
                    per_lang[lang] = uploaded_by_name[case.video]
                    continue
                if ingest:
                    candidate = _locate_video(suite, case.video, dataset_root)
                    if candidate is None:
                        missing.append(f"{case.id}/{lang}:{case.video}（目录里找不到）")
                        continue
                    log(f"[resolve] 上传 {candidate.name} …")
                    uploaded = client.upload_video(candidate)
                    new_id = str(uploaded.get("id") or "")
                    if not new_id:
                        missing.append(f"{case.id}/{lang}:{case.video}（上传未返回 id）")
                        continue
                    uploaded_by_name[case.video] = new_id
                    by_name[candidate.name] = uploaded
                    by_id[new_id] = uploaded
                    per_lang[lang] = new_id
                    continue
            missing.append(f"{case.id}/{lang}:{vid or case.video or '(未声明)'}")
        if per_lang:
            mapping[case.id] = per_lang
    if missing:
        raise RuntimeError("有 case 无法解析到平台 video_id：\n  - " + "\n  - ".join(missing)
                           + "\n可加 --ingest 上传，或先把视频登记进平台库。")
    # Only persist a sidecar when resolution actually added something; a suite
    # that pins every video_id explicitly must not leave generated files around.
    explicit_all = all(
        all(case.video_ids.get(lang) or case.video_id for lang in suite.protocol.langs)
        for case in suite.cases)
    if not explicit_all:
        write_sidecar(suite, mapping)
    return mapping


def _locate_video(suite: Suite, name: str, dataset_root: Path | None) -> Path | None:
    bases = [Path(name)] if Path(name).is_absolute() else []
    if dataset_root:
        bases.append(dataset_root / name)
    bases.append(suite.path.parent / name)
    for base in bases:
        if base.is_file():
            return base.resolve()
    return None


def preflight(suite: Suite, client: Client, mapping: dict[str, dict[str, str]],
              *, doctor: bool = False, db_path: Path | None = None,
              repo_root: Path | None = None) -> dict:
    health = client.health()
    library = client.list_videos()
    ids = {str(v.get("id")) for v in library}
    missing = [f"{case}/{lang}→{vid}"
               for case, per_lang in mapping.items()
               for lang, vid in per_lang.items() if vid not in ids]
    prompt_rows = []
    for case in suite.cases:
        for lang, sha in case.prompt_hashes.items():
            prompt_rows.append({"case": case.id, "lang": lang, "sha": sha,
                                "chars": len(case.prompt_texts.get(lang) or "")})
    result: dict[str, Any] = {
        "ok": health.get("ok") is True and not missing,
        "health": {"ok": health.get("ok"), "version": health.get("version"),
                   "origin": health.get("origin")},
        "auth_source": client.auth_source,
        "videos": {"declared": sum(len(v) for v in mapping.values()),
                   "missing": missing, "library": len(library)},
        "prompts": prompt_rows,
        "protocol": suite.protocol.to_dict(),
        "event_counts": {"available": db_path is not None,
                         "path": str(db_path) if db_path else None,
                         "note": "读本地 agent_run_events；云端无库时该指标为空，其余指标不受影响"},
    }
    doctor_result = None
    if doctor:
        doctor_result = _run_doctor(repo_root)
        result["doctor"] = doctor_result
        blocked = [c for c in (doctor_result.get("checks") or [])
                   if c.get("status") == "blocked"]
        if blocked:
            result["ok"] = False
    result["dataset_dir"] = suite.dataset_dir
    return result


def _run_doctor(repo_root: Path | None = None) -> dict:
    import importlib.util
    import subprocess
    from .service import python_executable
    root = Path(repo_root or Path.cwd())
    if importlib.util.find_spec("panoptes") is None:
        return {"skipped": "当前 Python 环境没有 panoptes（云端只读部署常见）；"
                           "跳过 doctor，其余检查照常", "checks": []}
    cmd = [python_executable(root), "-m", "panoptes.cli", "doctor", "agent", "--json"]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    except Exception as exc:  # noqa: BLE001
        return {"error": f"{type(exc).__name__}: {exc}", "checks": []}
    text = (proc.stdout or "").strip()
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return {"error": (text or proc.stderr or "")[:400], "checks": []}
    return data


# ---------------------------------------------------------------------------
# run
# ---------------------------------------------------------------------------
def run_suite(suite: Suite, client: Client, mapping: dict[str, dict[str, str]], *,
              out_dir: str | Path, case_ids: list[str] | None = None,
              langs: list[str] | None = None, repeat: int = 1,
              resume: bool = True, max_minutes: float = 0,
              fail_fast: bool = False, canary_timeout_s: int = 0,
              db_override: str = "", repo_root: Path | None = None) -> int:
    runs = suite.expand(case_ids, langs, video_ids=mapping)
    paths = RunPaths(Path(out_dir))
    paths.acquire()
    started = time.time()
    manifest = {
        "schema": "probe-run/1",
        "suite": suite.name,
        "suite_path": str(suite.path),
        "requirements": suite.requirements,
        "protocol": suite.protocol.to_dict(),
        "platform": {"base_url": suite.platform.base_url},
        "started_at": now_iso(),
        "cases": [
            {"key": r.key, "case_id": r.case.id, "lang": r.lang,
             "video_id": r.video_id, "prompt_sha": r.prompt_sha,
             "repeat": i + 1}
            for r in runs for i in range(max(1, repeat))
        ],
        "resume": resume,
        "repeat": repeat,
    }
    paths.write_manifest(manifest)
    log(f"[run] suite={suite.name} cases={len(runs)} repeat={repeat} out={paths.root}")

    db_path = resolve_db_path(suite, db_override, repo_root)
    log(f"[run] event_counts_db={db_path or '（无，事件计数留空）'}")

    failures = 0
    skipped = 0
    first_case = True
    try:
        for base in runs:
            for r in range(1, max(1, repeat) + 1):
                key = base.key if repeat == 1 else f"{base.key}__r{r}"
                if resume and paths.has_terminal(key):
                    log(f"[skip] {key} (已有终态)")
                    skipped += 1
                    continue
                if max_minutes and (time.time() - started) > max_minutes * 60:
                    log(f"[stop] 超出 --max-minutes {max_minutes}，剩余用例未启动")
                    failures += 1
                    break
                timeout_override = 0
                if first_case and canary_timeout_s:
                    timeout_override = min(canary_timeout_s, suite.protocol.timeout_s)
                try:
                    ok, case_status = _run_one(suite, client, base, key=key, repeat=r,
                                               paths=paths, db_path=db_path,
                                               timeout_s=timeout_override)
                except KeyboardInterrupt:
                    log("[stop] 收到中断，已完成的用例已落盘")
                    raise
                except Exception as exc:  # noqa: BLE001
                    failures += 1
                    log(f"[error] {key}: {type(exc).__name__}: {exc}")
                    traceback.print_exc(limit=3)
                    if fail_fast:
                        raise
                    continue
                if not ok:
                    failures += 1
                if first_case and canary_timeout_s and case_status == "timeout":
                    log(f"[abort] 首个用例 {key} 超过 --canary-timeout "
                        f"{timeout_override}s 仍未终态：判定平台不健康，停止整批。"
                        "（先查服务日志/模型网关，别把剩余用例一起耗掉）")
                    return 2
                first_case = False
            else:
                continue
            break
    finally:
        try:
            collect(paths.root, suite=suite)
        finally:
            paths.release()

    log(f"[done] total={len(runs)} repeat={repeat} failures={failures} skipped={skipped} "
        f"wall={time.time() - started:.0f}s")
    return 0 if failures == 0 else 1


def _run_one(suite: Suite, client: Client, case_run: CaseRun, *, key: str,
             repeat: int, paths: RunPaths, db_path: Path | None,
             timeout_s: int = 0) -> tuple[bool, str]:
    title = f"PROBE {suite.name} {key}"
    conversation = client.create_conversation(title)
    cid = str(conversation.get("id") or "")
    if not cid:
        raise RuntimeError("创建会话失败（没有 id）")
    t0 = time.time()
    log(f"[case] {key} conv={cid} video={case_run.video_id} "
        f"prompt={case_run.prompt_sha} lang={case_run.lang}")
    response = client.chat_async(
        conversation_id=cid, text=case_run.prompt,
        video_ids=[case_run.video_id], lang=case_run.lang,
        effort=suite.protocol.effort, mode=suite.protocol.mode,
        timeout=180)
    message_id = str(((response.get("answer") or {}).get("message_id")) or "")
    if not message_id:
        raise RuntimeError(f"异步受理没有返回 answer.message_id: {str(response)[:200]}")

    message, status, timed_out = _poll(client, cid, message_id,
                                       timeout_s=timeout_s or suite.protocol.timeout_s,
                                       poll_s=suite.protocol.poll_s,
                                       started=t0, label=key)
    wait_s = round(time.time() - t0, 1)
    answer = _message_text(message, case_run.lang)
    payload = (message or {}).get("payload") or {}
    execution_status = str(payload.get("execution_status") or status or "")
    if timed_out:
        status = "timeout"
        log(f"[timeout] {key} after {wait_s}s；保留已拿到的 {len(answer)} 字符")

    run_id = str(payload.get("run_id") or "")
    run_view: dict = {}
    trace: dict = {}
    events: dict = {}
    if run_id:
        try:
            run_view = client.run_view(run_id)
        except ApiError as exc:
            log(f"[warn] {key} run view 不可用（{exc.status} {exc.code}）")
        try:
            trace = client.run_trace(run_id)
        except ApiError as exc:
            log(f"[warn] {key} trace 不可用（{exc.status} {exc.code}）")
        try:
            events = client.run_events(run_id)
        except ApiError as exc:
            log(f"[warn] {key} events 不可用（{exc.status} {exc.code}）")

    session_trace_id = str(((run_view.get("run") or {}).get("plan") or {})
                           .get("session_trace_id") or "")
    event_counts = _event_counts(db_path, session_trace_id) if db_path else {}
    routing_tools = (payload.get("routing") or {}).get("tools") or []
    meta = case_meta_payload(
        key=key, case_id=case_run.case.id, scenario=case_run.case.scenario,
        lang=case_run.lang, video_id=case_run.video_id,
        prompt_sha=case_run.prompt_sha, conversation_id=cid, run_id=run_id,
        status=status, execution_status=execution_status, wait_s=wait_s,
        repeat=repeat, metrics={},
        run_view=run_view,
        extra={
            "tool_calls": len(routing_tools),
            "routing_engine": (payload.get("routing") or {}).get("engine"),
            "event_counts": event_counts,
            "mode": suite.protocol.mode, "effort": suite.protocol.effort,
            "timed_out": timed_out,
        },
    )
    metrics = analyze.compute_metrics(meta, answer, lang=case_run.lang,
                                      expect=case_run.case.expect)
    meta.update({k: metrics.get(k) for k in (
        "chars", "lead_found", "lead_body_len", "lead_excerpt", "timestamps",
        "sentinels", "truncation", "promise_head", "flags")})
    meta["answer_sha"] = _answer_hash(answer)
    paths.write_case(key, meta=meta, answer=answer, run_view=run_view,
                     trace=trace, events=events)
    flags = ", ".join(f["code"] for f in metrics.get("flags") or []) or "-"
    log(f"[done] {key} status={status} exec={execution_status} {wait_s}s "
        f"{len(answer)}c calls={meta.get('calls')} flags={flags}")
    ok = not any(f.get("severity") == "blocker" for f in metrics.get("flags") or [])
    return ok, status


def _poll(client: Client, cid: str, message_id: str, *, timeout_s: int,
          poll_s: int, started: float, label: str = "") -> tuple[dict, str, bool]:
    deadline = started + timeout_s
    last: dict = {}
    status = "running"
    grace_until = 0.0
    last_log = time.time()
    while time.time() < deadline:
        time.sleep(poll_s)
        try:
            messages, running = client.conversation_messages(cid)
        except ApiError as exc:
            if exc.status in (404, 425, 429, 500, 502, 503):
                continue
            raise
        target = next((m for m in messages if str(m.get("id")) == message_id), None)
        if time.time() - last_log >= 60:
            last_log = time.time()
            elapsed = int(time.time() - started)
            log(f"[wait] {label or cid} {elapsed}s status={status} "
                f"text={len(_message_text(target, '')) if target else 0}c")
        if target is None:
            continue
        last = target
        payload = target.get("payload") or {}
        status = str(payload.get("execution_status") or status or "running")
        text = _message_text(target, "")
        if status in TERMINAL and text.strip():
            return target, status, False
        if status in TERMINAL and not text.strip():
            if not grace_until:
                grace_until = time.time() + 30
            elif time.time() > grace_until:
                return target, status, False
        if status not in TERMINAL and not running and text.strip() and \
                payload.get("run_id") and status not in ("queued", "running", "pending"):
            return target, status, False
    return last, status, True


# ---------------------------------------------------------------------------
# collect / audit
# ---------------------------------------------------------------------------
def _row_from(meta: dict, answer: str, *, key: str, expect: dict | None = None) -> dict:
    lang = str(meta.get("lang") or (key.rsplit("_", 1)[-1] if "_" in key else "zh"))
    if lang not in ("zh", "en"):
        lang = "zh"
    metrics = analyze.compute_metrics(meta, answer, lang=lang, expect=expect)
    row = {
        "key": key,
        "case_id": meta.get("case_id") or meta.get("scenario") or key,
        "lang": lang,
        "video_id": meta.get("video_id"),
        "status": meta.get("status") or meta.get("execution_status") or "",
        "execution_status": meta.get("execution_status") or "",
        "wait_s": meta.get("wait_s"),
        "calls": meta.get("calls"),
        "input_tokens": meta.get("input_tokens"),
        "output_tokens": meta.get("output_tokens"),
        "chars": metrics["chars"],
        "lead_found": metrics["lead_found"],
        "lead_body_len": metrics["lead_body_len"],
        "lead_excerpt": metrics["lead_excerpt"],
        "timestamps": metrics["timestamps"],
        "sentinels": metrics["sentinels"],
        "truncation": metrics["truncation"],
        "promise_head": metrics["promise_head"],
        "flags": metrics["flags"],
        "prompt_sha": meta.get("prompt_sha"),
        "repeat": meta.get("repeat") or 1,
    }
    return row


def rows_for(run_dir: Path, suite: Suite | None = None) -> list[dict]:
    run_dir = Path(run_dir)
    keys = analyze.list_keys(run_dir)
    manifest = {}
    manifest_path = run_dir / "manifest.json"
    if manifest_path.is_file():
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            manifest = {}
    order = [c.get("key") for c in manifest.get("cases") or [] if c.get("key")]
    if order:
        keys = [k for k in order if k in set(keys)] + [k for k in keys if k not in set(order)]
    expect_by_case = {}
    if suite:
        for case in suite.cases:
            expect_by_case[case.id] = case.expect
    rows: list[dict] = []
    for key in keys:
        loaded = analyze.load_case(run_dir, key)
        if not loaded:
            continue
        answer = str(loaded.pop("answer", "") or "")
        case_id = str(loaded.get("case_id") or "")
        expect = expect_by_case.get(case_id)
        rows.append(_row_from(loaded, answer, key=key, expect=expect))
    return rows


def collect(run_dir: str | Path, *, suite: Suite | None = None) -> dict:
    paths = RunPaths(Path(run_dir))
    rows = rows_for(paths.root, suite=suite)
    manifest = paths.read_manifest()
    summary = {
        "suite": manifest.get("suite") or paths.root.name,
        "run_dir": str(paths.root),
        "generated_at": now_iso(),
        "protocol": manifest.get("protocol") or {},
        "requirements": manifest.get("requirements") or "",
        "outcomes": report.outcomes(rows),
        "totals": {
            "wait_s": round(sum(float(r.get("wait_s") or 0) for r in rows), 1),
            "input_tokens": sum(int(r.get("input_tokens") or 0) for r in rows),
            "output_tokens": sum(int(r.get("output_tokens") or 0) for r in rows),
            "calls": sum(int(r.get("calls") or 0) for r in rows),
        },
        "blockers": report.blockers(rows),
        "cases": rows,
    }
    paths.write_summary(summary)
    summary_text = report.render_summary(
        suite_name=summary["suite"], run_dir=str(paths.root),
        requirements=summary["requirements"], protocol=summary["protocol"],
        rows=rows, manifest=manifest)
    paths.report("SUMMARY.md").write_text(summary_text, encoding="utf-8")
    audit_text = report.render_audit(run_dir=str(paths.root), rows=rows)
    paths.report("AUDIT.md").write_text(audit_text, encoding="utf-8")
    if manifest:
        manifest["finished_at"] = now_iso()
        manifest["outcomes"] = summary["outcomes"]
        paths.write_manifest(manifest)
    return summary
