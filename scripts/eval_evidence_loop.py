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


def run_case(case: dict, *, settings, db, box, runtime, user: dict) -> dict:
    def observe_agent(*, text: str, video_id: str, lang: str):
        # 与 /api/agent/chat 一致：同一视频有已完成任务时，把 task_id 交给循环，
        # 这样评测既测"看画面"，也测"查已有测量"。
        ctx: dict = {"video_ids": [video_id], "reasoning": "auto"}
        try:
            for task in repo.list_tasks(db, user["tenant_id"], limit=8, user_id=user["id"]):
                if (str(task.get("video_id") or "") == video_id
                        and str(task.get("status") or "") == "succeeded"):
                    ctx["task_id"] = task["id"]
                    break
        except Exception:  # noqa: BLE001
            pass
        return agent_runtime.answer_with_fallback(
            runtime, db, settings, box,
            user_id=user["id"], tenant_id=user["tenant_id"], profile_id="",
            lang=lang, context=ctx,
            conversation_id="", text=text, history=None, task_facts="")

    started = time.time()
    result = core.handle_turn(
        db, settings, box,
        tenant_id=user["tenant_id"], user_id=user["id"],
        conversation_id="", text=case["question"],
        lang="zh", video_ids=[case["video_id"]],
        context={"reasoning": "auto"}, observe_agent=observe_agent,
    )
    elapsed = round(time.time() - started, 1)
    answer = result.get("answer") or {}
    text = str((answer.get("text") or {}).get("zh") or "")
    trace = list((result.get("chat") or {}).get("tool_trace") or [])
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
        "engine": str((result.get("chat") or {}).get("engine") or answer.get("engine") or ""),
        "level": str((result.get("ladder") or {}).get("level") or ""),
        "tool_calls": len(trace),
        "tool_windows": tool_windows,
        "window_hits": window_hits,
        "window_recall": (sum(window_hits) / len(gold)) if gold else 0.0,
        "answer_seconds": answer_seconds,
        "answer_hits": answer_hits,
        "answer_recall": (sum(answer_hits) / len(gold)) if gold else 0.0,
        "expect_terms": terms,
        "term_hits": term_hits,
        "term_recall": (sum(term_hits) / len(terms)) if terms else None,
        "elapsed_s": elapsed,
        "text": text[:1500],
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--gt", default=str(ROOT / "specs/025-unified-entry-eval/gt.json"))
    parser.add_argument("--case", default="")
    parser.add_argument("--user", default="jamespang")
    parser.add_argument("--allow-host", default="", help="模型端点白名单（本机代理场景）")
    parser.add_argument("--out", default="")
    args = parser.parse_args()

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

    gt = json.loads(Path(args.gt).read_text(encoding="utf-8"))
    cases = gt.get("cases") or []
    if args.case:
        cases = [c for c in cases if c.get("id") == args.case]
    if not cases:
        print("no cases", file=sys.stderr)
        return 2

    results = []
    for case in cases:
        print(f"▶ {case['id']} …", flush=True)
        try:
            results.append(run_case(case, settings=settings, db=db, box=box,
                                    runtime=runtime, user=user))
        except Exception as exc:  # noqa: BLE001 - 评测失败要如实记录
            results.append({"id": case.get("id"), "error": f"{type(exc).__name__}: {exc}"})

    stdout = [f"# evidence-loop eval · {time.strftime('%Y-%m-%dT%H:%M:%S')}", ""]
    stdout.append("| case | engine | calls | windows | window_recall | answer_recall | term_recall | elapsed |")
    stdout.append("|---|---|---|---|---|---|---|---|")
    for item in results:
        if item.get("error"):
            stdout.append(f"| {item['id']} | ERROR | — | — | — | — | {item['error'][:80]} |")
            continue
        windows = "<br>".join(
            f"{w['start_s']:.1f}–{w['end_s']:.1f}s" for w in item["tool_windows"]) or "—"
        term_text = ("—" if item.get("term_recall") is None
                     else f"{item['term_recall']:.0%}")
        stdout.append(
            f"| {item['id']} | {item['engine']} | {item['tool_calls']} | {windows} | "
            f"{item['window_recall']:.0%} | {item['answer_recall']:.0%} | "
            f"{term_text} | {item['elapsed_s']}s |")
    report = "\n".join(stdout)
    print(report)
    out = Path(args.out) if args.out else ROOT / "var/eval" / (
        f"evidence_loop_{time.strftime('%Y%m%d_%H%M%S')}.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                               "gt": str(args.gt), "results": results},
                              ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nJSON → {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
