#!/usr/bin/env python3
"""窗口级取证评测（spec 025 FR-006）。

检验"有没有看对时刻"，不是"事件定性准不准"：

- `window_hit@±tol`：任一工具窗口与 gold 秒数重叠；
- `answer_hit@±tol`：回答文本里提到 gold 附近的秒数。

GT 在 `specs/025-unified-entry-eval/gt.json`；脚本不读报告、不读数据库事件，
只比对工具轨迹与回答，避免"用系统自己的结论给自己打分"。

用法：
    .venv/bin/python scripts/eval_evidence_loop.py
    .venv/bin/python scripts/eval_evidence_loop.py --case road_explicit_4_17
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from panoptes.agent import agent_runtime, core  # noqa: E402
from panoptes.eval.retired_guards import count_model_calls, normalize_evaluator_status  # noqa: E402
from panoptes.platform import repo  # noqa: E402
from panoptes.platform.config import get_settings  # noqa: E402
from panoptes.platform.db import Database  # noqa: E402
from panoptes.platform.secrets import SecretBox  # noqa: E402

WINDOW_RE = re.compile(r"(\d+(?:\.\d+)?)\s*[-–]\s*(\d+(?:\.\d+)?)s\s+(\d+)\s+frames")
SECONDS_RE = re.compile(
    r"(\d{1,2})\s*[:：]\s*(\d{2})|(\d+(?:\.\d+)?)\s*秒|(\d+(?:\.\d+)?)\s*s\b")


def _answer_seconds(text: str) -> list[float]:
    out: list[float] = []
    for match in SECONDS_RE.finditer(text or ""):
        if match.group(1) is not None:
            value = float(int(match.group(1)) * 60 + int(match.group(2)))
        elif match.group(3) is not None:
            value = float(match.group(3))
        else:
            value = float(match.group(4))
        if value not in out:
            out.append(round(value, 2))
    return out


def _overlaps(window: dict, gold: float, tol: float) -> bool:
    return float(window["start_s"]) <= gold + tol and float(window["end_s"]) >= gold - tol


def summarize_results(results: list[dict], *, retired: bool = False) -> dict:
    """Keep all errors/timeouts/invalid outputs in the total denominator and enforce zero-call."""
    total_cases = len(results)
    error_count = sum(1 for item in results if item.get("error") or item.get("status") in {
        "error", "timeout", "invalid_output", "route_error",
    })
    total_model_calls = count_model_calls(results)
    status = normalize_evaluator_status(model_calls=total_model_calls, retired=retired)
    if status in {"retired", "blocked(no_model_call)"}:
        return {
            "status": status,
            "cases": total_cases,
            "errors": error_count,
            "model_calls": total_model_calls,
            "window_recall": "unverified",
            "answer_recall": "unverified",
            "history_task_autobind": False,
        }
    denom = max(1, total_cases)
    win_mean = round(sum(float(item.get("window_recall") or 0.0) for item in results) / denom, 4)
    ans_mean = round(sum(float(item.get("answer_recall") or 0.0) for item in results) / denom, 4)
    return {
        "status": status,
        "cases": total_cases,
        "errors": error_count,
        "model_calls": total_model_calls,
        "window_recall": win_mean,
        "answer_recall": ans_mean,
        "history_task_autobind": False,
    }


def run_case(case: dict, *, settings, db, box, runtime, user: dict) -> dict:
    # 043 T173: route exclusively through InvestigationSession / build_session_turn_runner,
    # and never auto-bind preexisting historical task_id as source gold.
    from panoptes.agent.session.stop import StopPolicy

    session_turn_runner, session_tools = agent_runtime.build_session_turn_runner(
        runtime,
        db,
        settings,
        box,
        user_id=user["id"],
        tenant_id=user["tenant_id"],
        profile_id="",
        lang="zh",
        context={"reasoning": "auto", "video_ids": [case["video_id"]]},
        conversation_id="",
        text=case["question"],
        history=None,
        task_facts="",
        stop_policy=StopPolicy(),
    )

    started = time.time()
    result = core.handle_turn(
        db, settings, box,
        tenant_id=user["tenant_id"], user_id=user["id"],
        conversation_id="", text=case["question"],
        lang="zh", video_ids=[case["video_id"]],
        context={"reasoning": "auto"},
        session_turn_runner=session_turn_runner,
        session_tools=session_tools,
    )
    elapsed = round(time.time() - started, 1)
    answer = result.get("answer") or {}
    chat = result.get("chat") or {}
    text = str((answer.get("text") or {}).get("zh") or "")
    trace = list(chat.get("tool_trace") or [])
    usage = chat.get("usage") or answer.get("usage") or {}
    model_calls = int(
        chat.get("model_calls")
        or (usage.get("calls") if isinstance(usage, dict) else 0)
        or (1 if str(chat.get("engine") or "").endswith("session") and text else 0)
    )
    tool_windows = []
    for item in trace:
        match = WINDOW_RE.search(str(item.get("summary") or ""))
        if match:
            tool_windows.append({
                "tool": item.get("tool"),
                "start_s": float(match.group(1)),
                "end_s": float(match.group(2)),
                "frames": int(match.group(3)),
            })
    tol = float(case.get("tolerance_s") or 2.0)
    gold = [float(x) for x in case.get("gold_seconds") or []]
    window_hits = [any(_overlaps(w, g, tol) for w in tool_windows) for g in gold]
    answer_seconds = _answer_seconds(text)
    answer_hits = [any(abs(t - g) <= tol for t in answer_seconds) for g in gold]
    terms = [str(x) for x in (case.get("expect_terms") or [])]
    term_hits = [term in text for term in terms]
    return {
        "id": case["id"],
        "video": case["video"],
        "question": case["question"],
        "gold_seconds": gold,
        "tolerance_s": tol,
        "engine": str(chat.get("engine") or answer.get("engine") or ""),
        "level": str((result.get("ladder") or {}).get("level") or ""),
        "model_calls": model_calls,
        "tool_calls": len(trace),
        "tool_windows": tool_windows,
        "window_hits": window_hits,
        "window_recall": (sum(window_hits) / len(gold)) if (gold and model_calls > 0) else 0.0,
        "answer_seconds": answer_seconds,
        "answer_hits": answer_hits,
        "answer_recall": (sum(answer_hits) / len(gold)) if (gold and model_calls > 0) else 0.0,
        "expect_terms": terms,
        "term_hits": term_hits,
        "term_recall": ((sum(term_hits) / len(terms)) if (terms and model_calls > 0) else (None if not terms else 0.0)),
        "history_task_autobind": False,
        "elapsed_s": elapsed,
        "text": text[:1500],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--gt", default=str(ROOT / "specs/025-unified-entry-eval/gt.json"))
    parser.add_argument("--case", default="")
    parser.add_argument("--user", default="jamespang")
    parser.add_argument("--allow-host", default="", help="模型端点白名单（本机代理场景）")
    parser.add_argument("--out", default="")
    parser.add_argument(
        "--use-session",
        action="store_true",
        help="显式启用 043 InvestigationSession 主链运行；默认返回 status=retired",
    )
    args = parser.parse_args(argv)

    gt = json.loads(Path(args.gt).read_text(encoding="utf-8"))
    cases = gt.get("cases") or []
    if args.case:
        cases = [c for c in cases if c.get("id") == args.case]

    if not args.use_session:
        summary = summarize_results([], retired=True)
        payload = {
            "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "status": "retired",
            "blocked_reason": "legacy_answer_with_fallback_retired",
            "gt": str(args.gt),
            "summary": summary,
            "results": [],
        }
        out = Path(args.out) if args.out else ROOT / "var/eval" / (
            f"evidence_loop_{time.strftime('%Y%m%d_%H%M%S')}.json")
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        print("RETIRED: legacy eval_evidence_loop is retired under 043 T173; pass --use-session to run 043 chain.",
              file=sys.stderr)
        return 3

    settings = get_settings()
    if args.allow_host:
        settings.model_url_allowed_hosts = args.allow_host
    db = Database(settings.db_path)
    box = SecretBox(settings.secret_key_path)
    user = repo.get_user_by_username(db, args.user)
    if not user:
        print(f"user not found: {args.user}", file=sys.stderr)
        return 2
    runtime = agent_runtime.PanoptesAgentRuntime(settings)
    if runtime.mode == "off":
        print("agent runtime is off (PANOPTES_AGENT_RUNTIME=off)", file=sys.stderr)
        return 2

    if not cases:
        print("no cases", file=sys.stderr)
        return 2

    results = []
    for case in cases:
        print(f"▶ {case['id']} …", flush=True)
        try:
            results.append(run_case(case, settings=settings, db=db, box=box,
                                    runtime=runtime, user=user))
        except Exception as exc:  # noqa: BLE001 - errors must stay in denominator
            results.append({
                "id": case.get("id"),
                "error": f"{type(exc).__name__}: {exc}",
                "model_calls": 0,
                "window_recall": 0.0,
                "answer_recall": 0.0,
                "history_task_autobind": False,
            })

    summary = summarize_results(results)
    stdout = [f"# evidence-loop eval ({summary['status']}) · {time.strftime('%Y-%m-%dT%H:%M:%S')}", ""]
    stdout.append("| case | engine | model_calls | windows | window_recall | answer_recall | term_recall | elapsed |")
    stdout.append("|---|---|---|---|---|---|---|---|")
    for item in results:
        if item.get("error"):
            stdout.append(f"| {item['id']} | ERROR | 0 | — | 0% | 0% | — | {str(item['error'])[:80]} |")
            continue
        windows = "<br>".join(
            f"{w['start_s']:.1f}–{w['end_s']:.1f}s" for w in item["tool_windows"]) or "—"
        term_text = ("—" if item.get("term_recall") is None
                     else f"{item['term_recall']:.0%}")
        stdout.append(
            f"| {item['id']} | {item['engine']} | {item.get('model_calls', 0)} | {windows} | "
            f"{item['window_recall']:.0%} | {item['answer_recall']:.0%} | "
            f"{term_text} | {item['elapsed_s']}s |")
    report = "\n".join(stdout)
    print(report)
    out = Path(args.out) if args.out else ROOT / "var/eval" / (
        f"evidence_loop_{time.strftime('%Y%m%d_%H%M%S')}.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "status": summary["status"],
        "summary": summary,
        "gt": str(args.gt),
        "results": results,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nJSON → {out}")
    return 0 if summary["status"] == "measured" and summary["errors"] == 0 else 3


if __name__ == "__main__":
    raise SystemExit(main())
