#!/usr/bin/env python3
"""Answer parsing, quality gates and metrics shared by run / audit / compare.

The gate set is the distilled result of the 2026-11-22 .. 2026-11-25 probe
batches: every gate below actually fired on a real run and produced a wrong or
unusable deliverable.  Gates never assert factual accuracy - there is no ground
truth here - only *deliverability and honesty of form*.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

TERMINAL_STATUSES = {
    "completed", "degraded", "failed", "cancelled", "answered",
    "partial", "partial_verified", "timeout",
}

STATUS_OK = {"completed", "answered", "partial", "partial_verified", "degraded"}

LEAD_HEADINGS = {
    "zh": ["核心结论", "结论摘要", "结论"],
    "en": ["Direct Answer", "Conclusion", "Summary", "Key findings", "Answer"],
}

PROMISE_PATTERNS = [
    r"我(?:会|将|来|要)(?:先|再|马上|立即|补做|补|重新|去|做|核对|复查|复核)",
    r"我(?:会|将)?(?:补做|补做定向|补一次|再做一次)",
    r"接下来我(?:会|将)",
    r"让我(?:先|再|重新)?(?:复查|核对|确认|补)",
    r"I(?:'ll|’ll| will)\s+(?:re-?check|recheck|verify|review|look|re-?examine|confirm)",
    r"Let me\s+(?:re-?check|recheck|verify|review|look|re-?examine|confirm)",
]

SENTINELS = [
    "未看", "看不清", "无法确认", "疑似", "复核", "降级", "红圈", "覆盖", "不确定",
    "not seen", "unclear", "cannot confirm", "suspect", "unreviewed", "degraded",
    "not visible", "uncertain",
]

SEVERITY = {
    "no_answer": "blocker",
    "timeout": "blocker",
    "failed": "blocker",
    "lead_empty": "blocker",
    "promise_as_answer": "blocker",
    "false_positive_answered": "blocker",
    "answer_truncated": "warn",
    "short_answer": "warn",
    "missing_lead_heading": "warn",
    "degraded": "warn",
    "status_unknown": "warn",
}

DEFAULT_MIN_CHARS = 400
DEFAULT_MIN_LEAD_CHARS = 20


def _compile(patterns: list[str]) -> re.Pattern:
    return re.compile("|".join(f"(?:{p})" for p in patterns), re.IGNORECASE)


PROMISE_RE = _compile(PROMISE_PATTERNS)
SECONDS_RE = re.compile(r"(\d{1,3}(?:\.\d{1,2})?)\s*(?:s\b|秒)")


def timestamps(text: str) -> list[str]:
    """Distinct second references in first-appearance order (historical diff rule)."""
    seen: list[str] = []
    for value in SECONDS_RE.findall(text or ""):
        if value not in seen:
            seen.append(value)
    return seen


def lead_conclusion(text: str, lang: str = "zh") -> tuple[bool, str, int]:
    """Return (heading_found, body, body_len) for the leading conclusion block."""
    if not text:
        return False, "", 0
    headings = LEAD_HEADINGS.get(lang) or LEAD_HEADINGS["zh"]
    alt = "|".join(re.escape(h) for h in headings)
    pattern = re.compile(rf"^##\s*(?:{alt})[^\n]*\n(.*?)(?=^##\s|\Z)", re.S | re.M)
    match = pattern.search(text)
    if not match:
        return False, "", 0
    body = match.group(1).strip()
    return True, body, len(body)


def is_promise(text: str, limit: int = 260) -> bool:
    head = (text or "").strip()[:limit]
    return bool(PROMISE_RE.search(head))


def truncated_reason(text: str) -> str:
    body = (text or "").rstrip()
    if not body:
        return "empty"
    if body.endswith(("：", ":", "，", ",", "、", "（", "(", "—", "-")):
        return "trailing_punctuation"
    if body.count("**") % 2 == 1:
        return "unbalanced_bold"
    if body.count("```") % 2 == 1:
        return "unbalanced_code_fence"
    if len(body) > 40 and not re.search(r"[。.!?！？…\"'”)\]]$", body):
        return "no_terminal_punctuation"
    return ""


def sentinel_counts(text: str) -> dict[str, int]:
    low = (text or "").lower()
    return {word: low.count(word.lower()) for word in SENTINELS if word.lower() in low}


def compute_metrics(meta: dict, answer: str, *, lang: str,
                    expect: dict | None = None) -> dict:
    """Derive the per-case metric block written to `<key>.json`."""
    expect = expect or {}
    found, body, body_len = lead_conclusion(answer, lang)
    metas = {
        "chars": len(answer or ""),
        "lead_found": found,
        "lead_body_len": body_len,
        "lead_excerpt": body[:500],
        "timestamps": timestamps(answer),
        "sentinels": sentinel_counts(answer),
        "promise_head": is_promise(answer),
        "truncation": truncated_reason(answer),
        "status": str(meta.get("status") or ""),
        "execution_status": str(meta.get("execution_status") or ""),
        "wait_s": meta.get("wait_s"),
        "calls": meta.get("calls"),
        "input_tokens": meta.get("input_tokens"),
        "output_tokens": meta.get("output_tokens"),
    }
    metas["flags"] = gates(metas, answer, expect=expect)
    return metas


def gates(metrics: dict, answer: str, *, expect: dict | None = None) -> list[dict]:
    expect = expect or {}
    min_chars = int(expect.get("min_chars") or DEFAULT_MIN_CHARS)
    min_lead = int(expect.get("min_lead_chars") or DEFAULT_MIN_LEAD_CHARS)
    require_lead = bool(expect.get("lead_conclusion", True))
    want_exec = {"completed", "answered", "partial", "partial_verified"}
    flags: list[dict] = []

    def add(code: str, note: str) -> None:
        flags.append({"code": code, "severity": SEVERITY.get(code, "warn"), "note": note})

    status = str(metrics.get("status") or "")
    exec_status = str(metrics.get("execution_status") or "")
    chars = int(metrics.get("chars") or 0)

    if not (answer or "").strip():
        add("no_answer", "答案为空（模型/网关没有产出正文）")
    if status == "timeout":
        add("timeout", "轮询超时，未拿到终态")
    elif status == "failed":
        add("failed", f"运行终态 failed（execution_status={exec_status or '-'}）")
    elif status and status not in TERMINAL_STATUSES:
        add("status_unknown", f"未知/非终态 status={status}")
    if exec_status == "degraded" or status == "degraded":
        add("degraded", f"运行降级（status={status or '-'} / exec={exec_status or '-'}）")

    lead_found = bool(metrics.get("lead_found"))
    lead_len = int(metrics.get("lead_body_len") or 0)
    if require_lead and not lead_found:
        add("missing_lead_heading", "没有「核心结论 / Direct Answer」小节")
    if require_lead and lead_found and lead_len < min_lead:
        add("lead_empty", f"「核心结论」小节为空（body={lead_len} 字符）")

    promise = bool(metrics.get("promise_head"))
    # A promise can hide behind a filled "conclusion" section (the model repeats
    # "I'll re-check ..." inside it), so do not require an empty lead here.
    # Only a genuinely long answer is exempt: then the promise is a preamble.
    if promise and chars < max(min_chars, 600):
        add("promise_as_answer", "正文是「我将去复核」的过程话，不是结论")

    if chars and chars < min_chars:
        add("short_answer", f"正文 {chars} 字符 < 期望 {min_chars}")

    trunc = str(metrics.get("truncation") or "")
    if trunc and trunc != "empty" and chars > 0:
        add("answer_truncated", f"疑似截断：{trunc}")

    if exec_status in want_exec and any(
            f["code"] in ("lead_empty", "promise_as_answer", "no_answer") for f in flags):
        add("false_positive_answered",
            f"execution_status={exec_status} 但正文不合格（诚实性假阳性）")
    return flags


def blockers(flags: list[dict]) -> list[dict]:
    return [f for f in flags if f.get("severity") == "blocker"]


# -- artifact loading (new layout first, then two historical layouts) -------
def _read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def load_case(run_dir: Path, key: str) -> dict | None:
    """Load one case from any of the three layouts the project has used."""
    run_dir = Path(run_dir)
    candidates = [
        (run_dir / "cases" / f"{key}.json", run_dir / "cases" / f"{key}.md"),
        (run_dir / f"{key}.json", run_dir / f"{key}.md"),
        (run_dir / key / "meta.json", run_dir / key / "answer.md"),
    ]
    for meta_path, answer_path in candidates:
        if not meta_path.is_file() and not answer_path.is_file():
            continue
        meta = _read_json(meta_path) if meta_path.is_file() else {}
        try:
            answer = answer_path.read_text(encoding="utf-8") if answer_path.is_file() else ""
        except OSError:
            answer = ""
        if not meta and not answer:
            continue
        out = dict(meta)
        out["key"] = str(meta.get("key") or key)
        out["answer"] = answer
        out["_layout"] = ("cases" if meta_path.parent.name == "cases"
                          else "nested" if meta_path.parent.name == key else "flat")
        if not out.get("chars"):
            out["chars"] = len(answer)
        # Historical baseline meta uses answer_chars / exec instead of chars / execution_status.
        if not out.get("chars") and out.get("answer_chars"):
            out["chars"] = int(out["answer_chars"])
        if not out.get("execution_status") and out.get("exec"):
            out["execution_status"] = str(out["exec"])
        return out
    return None


def list_keys(run_dir: Path) -> list[str]:
    """Enumerate case keys in any supported layout."""
    run_dir = Path(run_dir)
    keys: list[str] = []
    cases_dir = run_dir / "cases"
    art_suffixes = (".run", ".trace", ".events", ".resolved")
    if cases_dir.is_dir():
        keys += sorted(p.stem for p in cases_dir.glob("*.json")
                       if not p.stem.endswith(art_suffixes))
    if (run_dir / "summary.json").is_file():
        summary = _read_json(run_dir / "summary.json")
        for row in summary.get("cases") or []:
            k = str(row.get("key") or "")
            if k and ((run_dir / f"{k}.json").is_file()
                      or (cases_dir / f"{k}.json").is_file()):
                if k not in keys:
                    keys.append(k)
    if not keys:
        keys += sorted(p.stem for p in run_dir.glob("*.json")
                       if p.name not in ("summary.json", "manifest.json", "DIFF.json")
                       and not p.stem.startswith("summary")
                       and not p.stem.endswith(art_suffixes))
    if not keys:
        keys += sorted(p.name for p in run_dir.iterdir()
                       if p.is_dir() and (p / "meta.json").is_file())
    seen: list[str] = []
    for k in keys:
        if k not in seen:
            seen.append(k)
    return seen
