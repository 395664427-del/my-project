"""视图投影（032 · T021 / FR-015）。

**投影不是截断**。截断是"放不下就切掉尾部"，后果是模型看不到关键结论却以为看全了；
投影是**有优先级的有损压缩**，并且明确告诉模型"这是投影"，同时在答案里声明。

优先级：已确认结论 > 近因观测 > 覆盖摘要 > 足迹。
"""

from __future__ import annotations

from typing import Any

from . import coverage as coverage_mod
from .state import InvestigationState, budget_remaining

#: 粗略 token 估计：中英混排下 1 token ≈ 2 字符，偏保守（宁可少给也不少算）。
CHARS_PER_TOKEN = 2

#: 各段配额（占 max_tokens 的比例）。
BUDGET = {"findings": 0.35, "observations": 0.35, "coverage": 0.15, "visited": 0.15}


def _fit(text: str, budget_chars: int) -> tuple[str, bool]:
    if len(text) <= budget_chars:
        return text, False
    if budget_chars <= 1:
        return "", True
    return text[: max(0, budget_chars - 1)] + "…", True


def _finding_line(f: dict[str, Any], zh: bool) -> str:
    evid = len(f.get("evidence") or [])
    if zh:
        return (f"- [{f.get('status')}] {f.get('statement_zh')} "
                f"（{f.get('t_start')}–{f.get('t_end')}s，证据 {evid} 条）")
    return (f"- [{f.get('status')}] {f.get('statement_en')} "
            f"({f.get('t_start')}-{f.get('t_end')}s, {evid} evidence)")


def _obs_line(o: dict[str, Any], zh: bool) -> str:
    summary = ((o.get("payload") or {}).get("summary") or {})
    text = str(summary.get("text") or "").strip().replace("\n", " ")[:120]
    span = o.get("span") or {}
    flag = f" [{o.get('degraded', {}).get('reason_code')}]" if o.get("degraded") else ""
    if zh:
        return f"- {o.get('op')} {float(span.get('t_start', 0)):.1f}–{float(span.get('t_end', 0)):.1f}s{flag}：{text}"
    return f"- {o.get('op')} {float(span.get('t_start', 0)):.1f}-{float(span.get('t_end', 0)):.1f}s{flag}: {text}"


def render(state: InvestigationState, *, max_tokens: int = 6000,
           lang: str = "") -> dict[str, Any]:
    """把状态投影成提示词可用的 `view`。"""
    zh = (lang or str((state.raw.get("question") or {}).get("lang") or "zh")) != "en"
    max_chars = max(256, int(max_tokens) * CHARS_PER_TOKEN)
    dropped: list[str] = []

    findings = sorted(state.findings, key=lambda f: (str(f.get("status") or ""), f.get("t_start") or 0))
    obs = sorted(state.observations, key=lambda o: float((o.get("span") or {}).get("t_start") or 0),
                 reverse=True)[:12]
    cov = state.coverage
    budget = budget_remaining(state.budget)

    sections: list[str] = []
    head = ("【状态投影】" if zh else "[state projection]")
    head += (f" 角色={state.role_id} 状态={state.status} 步={state.step_seq}" if zh
             else f" role={state.role_id} status={state.status} steps={state.step_seq}")
    sections.append(head)

    # 1) 结论
    f_text = ("已确认结论：" if zh else "Findings:") + "\n" + "\n".join(
        _finding_line(f, zh) for f in findings) if findings else ("已确认结论：无" if zh else "Findings: none")
    f_text, cut = _fit(f_text, int(max_chars * BUDGET["findings"]))
    if cut:
        dropped.append("findings")
    sections.append(f_text)

    # 2) 近因观测
    o_text = ("最近观测：" if zh else "Recent observations:") + "\n" + "\n".join(
        _obs_line(o, zh) for o in obs) if obs else ("最近观测：无" if zh else "Recent observations: none")
    o_text, cut = _fit(o_text, int(max_chars * BUDGET["observations"]))
    if cut:
        dropped.append("observations")
    sections.append(o_text)

    # 3) 覆盖摘要
    c_text = coverage_mod.describe(cov, "zh" if zh else "en")
    c_text, cut = _fit(c_text, int(max_chars * BUDGET["coverage"]))
    if cut:
        dropped.append("coverage")
    sections.append(("覆盖：" if zh else "Coverage:") + c_text)

    # 4) 足迹摘要
    v_text = ("已看过（同区间同原语不再重复）：" if zh else "Visited (no unexplained repeats):") + " " + (
        ", ".join(f"{v.get('op')}@{float(v.get('t_start', 0)):.0f}-{float(v.get('t_end', 0)):.0f}s"
                  for v in state.visited[-12:]) or ("无" if zh else "none"))
    v_text, cut = _fit(v_text, int(max_chars * BUDGET["visited"]))
    if cut:
        dropped.append("visited")
    sections.append(v_text)

    # 5) 预算余额（模型据此规划）
    sections.append(("预算剩余：" if zh else "Budget left:") + ", ".join(
        f"{k}={'-' if v is None or v < 0 else v}" for k, v in budget.items()))

    text = "\n".join(sections)
    return {
        "text": text,
        "is_projection": bool(dropped),
        "est_tokens": len(text) // CHARS_PER_TOKEN,
        "dropped": dropped,
        "max_tokens": int(max_tokens),
    }


__all__ = ["BUDGET", "CHARS_PER_TOKEN", "render"]
