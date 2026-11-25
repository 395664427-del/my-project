#!/usr/bin/env python3
"""Baseline vs new-batch comparison + cross-repeat stability.

Works on all three artifact layouts used in this project:

* this harness:      `<run>/cases/<key>.{json,md}`
* 2026-11-23 probes: `<run>/<key>.{json,md}`
* 2026-11-22 baseline: `<run>/<key>/{meta.json,answer.md}`

Comparability is checked, not assumed: if the two runs' prompt fingerprints
differ, the diff marks the case as not comparable instead of silently comparing.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path

from . import analyze, report
from .runner import _row_from
from .suite import Suite


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def _row(run_dir: Path, key: str, suite: Suite | None) -> dict | None:
    loaded = analyze.load_case(run_dir, key)
    if not loaded:
        return None
    answer = str(loaded.pop("answer", "") or "")
    expect = None
    if suite:
        for case in suite.cases:
            if case.id == (loaded.get("case_id") or ""):
                expect = case.expect
    row = _row_from(loaded, answer, key=key, expect=expect)
    if not row.get("prompt_sha") and loaded.get("prompt"):
        row["prompt_sha"] = _sha(str(loaded["prompt"]))
    if suite and not row.get("prompt_sha"):
        lang = row.get("lang") or "zh"
        bare = key[:-len(lang) - 1] if key.endswith("_" + lang) else key
        for case in suite.cases:
            if case.id == bare:
                row["prompt_sha"] = case.prompt_hashes.get(lang)
                break
    row["run_dir"] = str(run_dir)
    return row


def compare(baseline: str | Path, new: str | Path, *, suite: Suite | None = None,
            out: str | Path | None = None) -> dict:
    base_dir, new_dir = Path(baseline), Path(new)
    base_keys = analyze.list_keys(base_dir)
    new_keys = analyze.list_keys(new_dir)
    keys: list[str] = []
    for key in [*new_keys, *base_keys]:
        if key not in keys:
            keys.append(key)
    rows: list[dict] = []
    for key in keys:
        base = _row(base_dir, key, suite)
        new = _row(new_dir, key, suite)
        lang = (new or base or {}).get("lang") or "zh"
        entry = {"key": key, "lang": lang, "base": base, "new": new}
        if base and new and base.get("prompt_sha") and new.get("prompt_sha"):
            entry["comparable"] = base["prompt_sha"] == new["prompt_sha"]
        else:
            entry["comparable"] = None
        rows.append(entry)

    groups = stability_groups(rows)
    main_rows = [r for r in rows if "__r" not in str(r["key"])]
    diff = {
        "baseline": str(base_dir),
        "new": str(new_dir),
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "rows": main_rows,
        "stability": groups,
        "summary": _summary(main_rows),
    }
    target = Path(out) if out else new_dir / "DIFF.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    md = report.render_diff(baseline=str(base_dir), new=str(new_dir), rows=main_rows,
                            protocol=(suite.protocol.to_dict() if suite else None))
    if groups:
        md += "\n" + _render_stability(groups)
    target.write_text(md + "\n", encoding="utf-8")
    json_target = target.with_suffix(".json")
    json_target.write_text(json.dumps(diff, ensure_ascii=False, indent=2) + "\n",
                           encoding="utf-8")
    return {"diff_md": str(target), "diff_json": str(json_target), "rows": rows,
            "stability": groups, "summary": diff["summary"]}


def _summary(rows: list[dict]) -> dict:
    base_rows = [r["base"] for r in rows if r.get("base")]
    new_rows = [r["new"] for r in rows if r.get("new")]
    return {
        "cases": len(rows),
        "base_present": len(base_rows),
        "new_present": len(new_rows),
        "not_comparable": [r["key"] for r in rows if r.get("comparable") is False],
        "base_wait_s": round(sum(float(r.get("wait_s") or 0) for r in base_rows), 1),
        "new_wait_s": round(sum(float(r.get("wait_s") or 0) for r in new_rows), 1),
        "base_blockers": len(report.blockers(base_rows)),
        "new_blockers": len(report.blockers(new_rows)),
    }


def stability(rows: list[dict]) -> bool:
    return any(g["unstable"] for g in stability_groups(rows))


def stability_groups(rows: list[dict]) -> list[dict]:
    """Group repeated runs of one case+lang and test whether they agree."""
    buckets: dict[str, list[dict]] = {}
    for row in rows:
        new = row.get("new")
        if not new:
            continue
        base_key = str(row["key"]).split("__r")[0]
        buckets.setdefault(base_key, []).append(new)
    groups = []
    for key, samples in buckets.items():
        if len(samples) < 2:
            continue
        statuses = sorted({str(s.get("status") or "-") for s in samples})
        leads = sorted({bool(s.get("lead_found")) for s in samples})
        char_values = [int(s.get("chars") or 0) for s in samples]
        ts_sets = [set(s.get("timestamps") or []) for s in samples]
        jaccards: list[float] = []
        for i in range(len(ts_sets)):
            for j in range(i + 1, len(ts_sets)):
                union = ts_sets[i] | ts_sets[j]
                if union:
                    jaccards.append(len(ts_sets[i] & ts_sets[j]) / len(union))
        min_j = min(jaccards) if jaccards else None
        unstable = len(statuses) > 1 or len(leads) > 1 or (
            min_j is not None and min_j < 0.5)
        groups.append({
            "key": key,
            "samples": len(samples),
            "statuses": statuses,
            "lead_present": leads,
            "chars": char_values,
            "timestamp_jaccard_min": round(min_j, 3) if min_j is not None else None,
            "unstable": unstable,
        })
    return groups


def _render_stability(groups: list[dict]) -> str:
    lines = ["", "## 多次采样稳定性", "",
             "| 用例 | 次数 | 状态集合 | 有结论 | 字数范围 | 秒数 Jaccard 最低 | 判定 |",
             "|---|---|---|---|---|---|---|"]
    for g in groups:
        chars = g.get("chars") or [0]
        lines.append(
            f"| {g['key']} | {g['samples']} | {', '.join(g['statuses'])} | "
            f"{', '.join(str(x) for x in g['lead_present'])} | "
            f"{min(chars)}–{max(chars)} | {g.get('timestamp_jaccard_min') or '-'} | "
            f"{'**不稳定**' if g['unstable'] else '稳定'} |")
    lines.append("")
    lines.append("> 判定口径：状态集合不一致 / 结论有无不一致 / 秒数集合 Jaccard < 0.5 "
                 "任一命中即视为不稳定。稳定性不等于正确性，只说明同一问题同一素材能否复现同一交付。")
    return "\n".join(lines)
