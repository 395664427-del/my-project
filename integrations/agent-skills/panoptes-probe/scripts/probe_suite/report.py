#!/usr/bin/env python3
"""Markdown rendering for summary / audit / diff reports."""
from __future__ import annotations

import statistics
from typing import Any

DISCLAIMER_ZH = (
    "> 口径声明：本报告只描述**可交付性与稳定性**（耗时、成本、状态、正文形态、跨次一致性），"
    "**不是准确率**。全部素材没有人工作为唯一真值的标注，模型/双模型复核也不构成独立 GT。"
    "任何“结论对不对”的判断都必须回到人工复核。"
)


def secs(value: Any) -> str:
    if value in (None, ""):
        return "-"
    try:
        return f"{float(value):.1f}s"
    except (TypeError, ValueError):
        return str(value)


def ints(value: Any) -> str:
    if value in (None, ""):
        return "-"
    try:
        return f"{int(value):,}"
    except (TypeError, ValueError):
        return str(value)


def pct(new: Any, old: Any) -> str:
    try:
        n, o = float(new), float(old)
    except (TypeError, ValueError):
        return "-"
    if not o:
        return "-"
    delta = (n - o) / o * 100
    return f"{delta:+.1f}%"


def table(headers: list[str], rows: list[list[Any]]) -> str:
    lines = ["| " + " | ".join(headers) + " |",
             "|" + "|".join(["---"] * len(headers)) + "|"]
    for row in rows:
        lines.append("| " + " | ".join(str(c).replace("\n", " ") for c in row) + " |")
    return "\n".join(lines)


def flag_codes(flags: list[dict] | None) -> str:
    if not flags:
        return "-"
    return ", ".join(str(f.get("code")) for f in flags)


def median(values: list[float]) -> float | None:
    vals = [float(v) for v in values if isinstance(v, (int, float))]
    return statistics.median(vals) if vals else None


def outcomes(rows: list[dict]) -> dict:
    counts: dict[str, int] = {}
    for row in rows:
        status = str(row.get("status") or "unknown")
        counts[status] = counts.get(status, 0) + 1
    return counts


def blockers(rows: list[dict]) -> list[dict]:
    out = []
    for row in rows:
        for flag in row.get("flags") or []:
            if flag.get("severity") == "blocker":
                out.append({"key": row.get("key"), "code": flag.get("code"),
                            "note": flag.get("note")})
    return out


def render_summary(*, suite_name: str, run_dir: str, requirements: str,
                   protocol: dict, rows: list[dict], manifest: dict | None = None) -> str:
    manifest = manifest or {}
    counts = outcomes(rows)
    total_wait = sum(float(r.get("wait_s") or 0) for r in rows)
    total_in = sum(int(r.get("input_tokens") or 0) for r in rows)
    total_out = sum(int(r.get("output_tokens") or 0) for r in rows)
    zh = [r.get("wait_s") for r in rows if r.get("lang") == "zh"]
    en = [r.get("wait_s") for r in rows if r.get("lang") == "en"]
    lines = [
        f"# 探针批次总结 · {suite_name}",
        "",
        f"- 运行目录：`{run_dir}`",
        (f"- 协议：effort=`{protocol.get('effort')}` / mode=`{protocol.get('mode')}` / "
         f"async={protocol.get('respond_async')} / timeout={protocol.get('timeout_s') or '-'}s"
         if protocol else "- 协议：未记录（历史批次产物）"),
        f"- 用例数：{len(rows)}；状态分布：" + "，".join(f"{k}={v}" for k, v in sorted(counts.items())),
        f"- 总墙钟：{secs(total_wait)}；输入 {ints(total_in)} tok / 输出 {ints(total_out)} tok",
        f"- 中位耗时：zh {secs(median(zh))}，en {secs(median(en))}",
    ]
    if requirements:
        lines += ["", "## 批次要求（原文）", "", requirements.strip()]
    blockers_list = blockers(rows)
    lines += ["", "## 阻断项", ""]
    if blockers_list:
        lines += [f"- `{b['key']}` · **{b['code']}**：{b['note']}" for b in blockers_list]
    else:
        lines.append("无（本批没有触发 blocker 级质量门）")
    lines += ["", "## 逐用例", ""]
    lines.append(table(
        ["用例", "lang", "状态", "exec", "耗时", "calls", "输入 tok", "输出 tok", "字数", "结论字数", "质量门"],
        [[r.get("key"), r.get("lang") or "-", r.get("status") or "-",
          r.get("execution_status") or "-", secs(r.get("wait_s")), ints(r.get("calls")),
          ints(r.get("input_tokens")), ints(r.get("output_tokens")), ints(r.get("chars")),
          ints(r.get("lead_body_len")), flag_codes(r.get("flags"))] for r in rows]))
    lines += ["", "## 结论摘录", ""]
    for row in rows:
        excerpt = str(row.get("lead_excerpt") or "").strip()
        if excerpt:
            head = excerpt if len(excerpt) <= 260 else excerpt[:260] + "…"
            lines += [f"### {row.get('key')}", "", head, ""]
    lines += ["", "---", "", DISCLAIMER_ZH, ""]
    if manifest.get("started_at"):
        lines.insert(4, f"- 开始：{manifest.get('started_at')}")
    return "\n".join(lines)


def render_audit(*, run_dir: str, rows: list[dict]) -> str:
    counts = outcomes(rows)
    blockers_list = blockers(rows)
    warns = [{"key": r.get("key"), "code": f.get("code"), "note": f.get("note")}
             for r in rows for f in (r.get("flags") or []) if f.get("severity") == "warn"]
    lines = [
        f"# 质量门审计 · `{run_dir}`",
        "",
        f"- 用例数：{len(rows)}；状态：" + "，".join(f"{k}={v}" for k, v in sorted(counts.items())),
        f"- blocker：{len(blockers_list)}；warn：{len(warns)}",
        "",
        "## blocker",
        "",
    ]
    lines += ([f"- `{b['key']}` · **{b['code']}**：{b['note']}" for b in blockers_list]
              or ["无"])
    lines += ["", "## warn", ""]
    lines += ([f"- `{w['key']}` · {w['code']}：{w['note']}" for w in warns] or ["无"])
    lines += ["", "## 逐用例", "", table(
        ["用例", "状态", "exec", "字数", "结论字数", "blk", "warn"],
        [[r.get("key"), r.get("status") or "-", r.get("execution_status") or "-",
          ints(r.get("chars")), ints(r.get("lead_body_len")),
          int(sum(1 for f in (r.get("flags") or []) if f.get("severity") == "blocker")),
          int(sum(1 for f in (r.get("flags") or []) if f.get("severity") == "warn"))]
         for r in rows])]
    lines += ["", "---", "", DISCLAIMER_ZH, ""]
    return "\n".join(lines)


def render_diff(*, baseline: str, new: str, rows: list[dict],
                protocol: dict | None = None) -> str:
    protocol = protocol or {}
    new_rows = [r for r in rows if r.get("new")]
    base_rows = [r for r in rows if r.get("base")]
    new_wait = [r["new"].get("wait_s") for r in new_rows]
    base_wait = [r["base"].get("wait_s") for r in base_rows]
    zh_new = [r["new"].get("wait_s") for r in new_rows if r.get("lang") == "zh"]
    zh_old = [r["base"].get("wait_s") for r in base_rows if r.get("lang") == "zh"]
    en_new = [r["new"].get("wait_s") for r in new_rows if r.get("lang") == "en"]
    en_old = [r["base"].get("wait_s") for r in base_rows if r.get("lang") == "en"]
    lines = [
        f"# 批次对比 · `{baseline}` → `{new}`",
        "",
        f"- 可比用例：{len(new_rows)} / 基线有 {len(base_rows)} / 共 {len(rows)}",
        f"- 总墙钟：基线 {secs(sum(float(v or 0) for v in base_wait))} → "
        f"新批 {secs(sum(float(v or 0) for v in new_wait))}",
        f"- 中位耗时：zh {secs(median(zh_old))} → {secs(median(zh_new))}；"
        f"en {secs(median(en_old))} → {secs(median(en_new))}",
    ]
    if protocol:
        lines.append(f"- 新批协议：effort=`{protocol.get('effort')}` / mode=`{protocol.get('mode')}`")
    lines += ["", "## 指标", "", table(
        ["用例", "基线耗时", "新批耗时", "耗时变化", "基线状态", "新批状态",
         "基线 calls", "新批 calls", "基线 in", "新批 in", "基线字数", "新批字数"],
        [[r.get("key"), secs((r.get("base") or {}).get("wait_s")),
          secs((r.get("new") or {}).get("wait_s")),
          pct((r.get("new") or {}).get("wait_s"), (r.get("base") or {}).get("wait_s")),
          (r.get("base") or {}).get("status") or (r.get("base") or {}).get("execution_status") or "-",
          (r.get("new") or {}).get("status") or (r.get("new") or {}).get("execution_status") or "-",
          ints((r.get("base") or {}).get("calls")), ints((r.get("new") or {}).get("calls")),
          ints((r.get("base") or {}).get("input_tokens")),
          ints((r.get("new") or {}).get("input_tokens")),
          ints((r.get("base") or {}).get("chars")), ints((r.get("new") or {}).get("chars"))]
         for r in rows])]
    lines += ["", "## 质量门变化", ""]
    for row in rows:
        base_flags = {f.get("code") for f in ((row.get("base") or {}).get("flags") or [])}
        new_flags = {f.get("code") for f in ((row.get("new") or {}).get("flags") or [])}
        added = sorted(new_flags - base_flags)
        removed = sorted(base_flags - new_flags)
        if added or removed:
            lines.append(f"- `{row.get('key')}`：新增 {added or '无'}；消失 {removed or '无'}")
    lines += ["", "## 逐用例正文对比", ""]
    for row in rows:
        base = row.get("base") or {}
        new = row.get("new") or {}
        sb, sn = set(base.get("timestamps") or []), set(new.get("timestamps") or [])
        overlap = len(sb & sn) / max(1, len(sb | sn)) if (sb or sn) else None
        lines += [f"### {row.get('key')}", "",
                  "**基线 · 结论**", "",
                  (str(base.get("lead_excerpt") or "").strip()[:700] or "（无结论小节/无正文）"),
                  "", "**新批 · 结论**", "",
                  (str(new.get("lead_excerpt") or "").strip()[:700] or "（无结论小节/无正文）"),
                  ""]
        if sb or sn:
            lines.append(f"- 秒数集合：基线 {len(sb)} 个 / 新批 {len(sn)} 个；"
                         f"仅基线 {len(sb - sn)} 个，仅新批 {len(sn - sb)} 个"
                         + (f"，Jaccard {overlap:.2f}" if overlap is not None else ""))
            if sb - sn:
                lines.append(f"- 仅基线：{', '.join(sorted(sb - sn)[:24])}")
            if sn - sb:
                lines.append(f"- 仅新批：{', '.join(sorted(sn - sb)[:24])}")
        if base.get("prompt_sha") and new.get("prompt_sha") and \
                base["prompt_sha"] != new["prompt_sha"]:
            lines.append(f"- ⚠️ prompt 指纹不同：{base['prompt_sha']} vs {new['prompt_sha']}（不可比）")
        lines.append("")
    lines += ["", "---", "", DISCLAIMER_ZH, ""]
    return "\n".join(lines)
