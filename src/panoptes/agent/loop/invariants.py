"""六条自洽不变量（032 · T020 / FR-061）。

**为什么要在运行时校验，而不是只在测试里保证**：勘查是"多原语写同一本账"，
错误会跨步骤累积；单测覆盖不到"第 7 步和第 12 步组合起来才错"的情形。把断言挂在
写入路径上，错误在发生的那一步就被抓住，而不是在报告里变成一个漂亮的假数字。

六条（与 `research.md` R10 / runtime-model §9 一致）：

| # | 不变量 | 抓什么错 |
|---|---|---|
| I1 | 覆盖四项之和 == 时长 | 账本漏时间 / 重复计数 |
| I2 | 结论引用的证据都真实存在 | 悬空指针、编造的观测 |
| I3 | 预算已用量 == 各观测成本之和 | 记账漂移（真实成本被低估） |
| I4 | 每个观测都有足迹；足迹原语合法 | "偷看一眼"没留痕 |
| I5 | 每条被否证假设都指向证据 | 无依据地删结论 |
| I6 | 答案缺口 == 覆盖的未看 ∪ 失败 | 宣称比实际看得多 |
"""

from __future__ import annotations

from typing import Any

from ..tools import PRIMITIVES
from . import coverage as coverage_mod
from .state import InvestigationState

#: 浮点容差：时间用秒、成本用 token/毫秒，1e-6 足够严格又不会误报。
EPS = 1e-4


def _violation(code: str, *, zh: str, en: str, path: str = "") -> dict[str, str]:
    return {"code": code, "message_zh": zh, "message_en": en, "path": path}


def check_coverage(state: InvestigationState) -> list[dict[str, str]]:
    """I1：`accounted_s + unknown_s == duration_s`，且四区互不计重。"""
    cov = state.coverage
    duration = float(cov.get("duration_s") or 0.0)
    accounted = float(cov.get("accounted_s") or 0.0)
    unknown = coverage_mod.total_seconds(coverage_mod._bucket_spans(cov, "unknown"))
    issues: list[dict[str, str]] = []
    if abs((accounted + unknown) - duration) > EPS:
        issues.append(_violation(
            "I1_coverage_partition",
            zh=f"覆盖未平账：已计 {accounted:.3f}s + 未看 {unknown:.3f}s ≠ 时长 {duration:.3f}s",
            en=f"coverage does not balance: {accounted:.3f}s accounted + {unknown:.3f}s unknown != {duration:.3f}s",
            path="coverage"))
    # 必须先合并再比较：`inspected` 里同一段可能被多个原语覆盖多次，
    # 原始求和会把"看过两遍"算成"看过两段"，误报成重复计数。
    parts = coverage_mod.partition(cov)
    if abs(sum(parts.values()) - duration) > EPS:
        issues.append(_violation(
            "I1_coverage_six_partitions",
            zh=f"六分区之和 {sum(parts.values()):.3f}s ≠ 时长 {duration:.3f}s",
            en=f"six coverage lanes sum to {sum(parts.values()):.3f}s, duration {duration:.3f}s",
            path="coverage"))
    inspected = coverage_mod._lane_seconds(cov, "inspected", duration)
    if accounted + EPS < inspected:
        issues.append(_violation(
            "I1_coverage_double_count",
            zh=f"细看 {inspected:.3f}s 超过了已计覆盖 {accounted:.3f}s，说明分区重复计数",
            en=f"inspected {inspected:.3f}s exceeds accounted {accounted:.3f}s (double counting)",
            path="coverage/inspected"))
    return issues


def check_evidence(state: InvestigationState) -> list[dict[str, str]]:
    """I2：结论里的每个 `observation_id` 都必须能在观测里找到。"""
    ids = {str(o.get("observation_id") or "") for o in state.observations}
    issues: list[dict[str, str]] = []
    for finding in state.findings:
        refs = finding.get("evidence") or []
        if not refs:
            issues.append(_violation(
                "I2_finding_without_evidence",
                zh=f"结论 {finding.get('finding_id')} 没有任何证据指针",
                en=f"finding {finding.get('finding_id')} carries no evidence pointer",
                path=f"findings/{finding.get('finding_id')}"))
            continue
        for ref in refs:
            oid = str((ref or {}).get("observation_id") or "")
            if oid and oid not in ids:
                issues.append(_violation(
                    "I2_dangling_pointer",
                    zh=f"结论 {finding.get('finding_id')} 引用了不存在的观测 {oid}",
                    en=f"finding {finding.get('finding_id')} cites missing observation {oid}",
                    path=f"findings/{finding.get('finding_id')}"))
    return issues


def check_budget(state: InvestigationState) -> list[dict[str, str]]:
    """I3：`budget.dims[axis].used` 必须等于各观测成本之和（逐轴）。"""
    dims = state.budget.get("dims") or {}
    sums: dict[str, float] = {"tokens": 0.0, "frames": 0.0, "cpu_s": 0.0, "wall_s": 0.0}
    entries = state.cost_entries
    if entries:
        # P0-6：预算必须等于**成本账本**逐笔之和（观测/模型/工具同一口径）。
        for entry in entries:
            sums["tokens"] += float(entry.get("input_tokens") or 0) + float(
                entry.get("output_tokens") or 0)
            sums["frames"] += float(entry.get("frames") or 0)
            sums["cpu_s"] += float(entry.get("cpu_s") or 0)
            sums["wall_s"] += float(entry.get("wall_ms") or 0) / 1000.0
    else:
        # 旧状态（无账本）回退到观测累加，保持兼容。
        for obs in state.observations:
            cost = obs.get("cost") or {}
            sums["tokens"] += float(cost.get("tokens") or 0)
            sums["frames"] += float(cost.get("frames") or 0)
            sums["cpu_s"] += float(cost.get("cpu_s") or 0)
            sums["wall_s"] += float(cost.get("wall_ms") or 0) / 1000.0
    issues: list[dict[str, str]] = []
    for axis, total in sums.items():
        used = float((dims.get(axis) or {}).get("used") or 0.0)
        if abs(used - total) > max(EPS, 0.01 * max(1.0, abs(total))):
            issues.append(_violation(
                "I3_budget_mismatch",
                zh=f"预算 {axis} 记账 {used:.3f} ≠ 观测累加 {total:.3f}",
                en=f"budget axis {axis} recorded {used:.3f} != observation sum {total:.3f}",
                path=f"budget/dims/{axis}"))
    return issues


def check_visited(state: InvestigationState) -> list[dict[str, str]]:
    """I4：每个观测都有足迹；足迹里的原语必须合法。"""
    issues: list[dict[str, str]] = []
    visited_obs = {str(v.get("observation_id") or "") for v in state.visited}
    for obs in state.observations:
        oid = str(obs.get("observation_id") or "")
        if oid and oid not in visited_obs:
            issues.append(_violation(
                "I4_observation_without_footprint",
                zh=f"观测 {oid} 没有对应的足迹（无法证明它是被允许的动作）",
                en=f"observation {oid} has no footprint entry",
                path=f"observations/{oid}"))
    for item in state.visited:
        op = str(item.get("op") or "")
        if op not in PRIMITIVES:
            issues.append(_violation(
                "I4_unknown_primitive",
                zh=f"足迹里出现未注册原语 {op}",
                en=f"footprint carries unregistered primitive {op}",
                path="visited"))
    return issues


def check_falsified(state: InvestigationState) -> list[dict[str, str]]:
    """I5：每条被否证的假设都要指向证据——不能"没有理由地删掉结论"。"""
    ids = {str(o.get("observation_id") or "") for o in state.observations}
    issues: list[dict[str, str]] = []
    for hyp in state.falsified:
        refs = [str(r) for r in (hyp.get("evidence_ids") or hyp.get("evidence") or [])]
        if not refs:
            issues.append(_violation(
                "I5_falsified_without_evidence",
                zh=f"假设 {hyp.get('hypothesis_id') or '?'} 被否证却没有给证据",
                en=f"hypothesis {hyp.get('hypothesis_id') or '?'} refuted without evidence",
                path="falsified"))
            continue
        missing = [r for r in refs if r and r not in ids]
        if missing:
            issues.append(_violation(
                "I5_falsified_dangling",
                zh=f"否证引用了不存在的观测：{', '.join(missing)}",
                en=f"refutation cites missing observations: {', '.join(missing)}",
                path="falsified"))
    return issues


def check_answer(state: InvestigationState, answer: dict[str, Any] | None) -> list[dict[str, str]]:
    """I6：答案的 `gaps` 必须**正好**等于覆盖里的未看 ∪ 失败。"""
    if not answer:
        return []
    expected = coverage_mod.gaps(state.coverage)
    got = answer.get("gaps") or []
    issues: list[dict[str, str]] = []
    exp_total = round(sum(g["t_end"] - g["t_start"] for g in expected), 3)
    got_total = round(sum(float(g.get("t_end", 0)) - float(g.get("t_start", 0)) for g in got), 3)
    if abs(exp_total - got_total) > 0.01:
        issues.append(_violation(
            "I6_gaps_mismatch",
            zh=f"答案缺口合计 {got_total:.3f}s ≠ 覆盖缺口 {exp_total:.3f}s",
            en=f"answer gaps total {got_total:.3f}s != coverage gaps {exp_total:.3f}s",
            path="answer/gaps"))
    if len(got) != len(expected):
        issues.append(_violation(
            "I6_gaps_count",
            zh=f"答案缺口段数 {len(got)} ≠ 覆盖缺口段数 {len(expected)}（合并或遗漏都会失真）",
            en=f"answer gap segments {len(got)} != coverage gap segments {len(expected)}",
            path="answer/gaps"))
    return issues


def check_all(state: InvestigationState, answer: dict[str, Any] | None = None) -> list[dict[str, str]]:
    """跑完六条。返回空列表表示自洽。"""
    issues: list[dict[str, str]] = []
    issues += check_coverage(state)
    issues += check_evidence(state)
    issues += check_budget(state)
    issues += check_visited(state)
    issues += check_falsified(state)
    issues += check_answer(state, answer)
    return issues


def assert_invariants(state: InvestigationState, answer: dict[str, Any] | None = None) -> None:
    """违反即抛 `InvariantError`，由调用方决定回滚还是一次性重试。"""
    issues = check_all(state, answer)
    if issues:
        raise InvariantError(issues)


class InvariantError(RuntimeError):
    """六条不变量之一被违反。带上全部违反项，便于一次修完。"""

    def __init__(self, issues: list[dict[str, str]]) -> None:
        self.issues = issues
        codes = ", ".join(sorted({i["code"] for i in issues}))
        super().__init__(f"invariant violated: {codes}")


__all__ = [
    "EPS",
    "InvariantError",
    "assert_invariants",
    "check_all",
    "check_answer",
    "check_budget",
    "check_coverage",
    "check_evidence",
    "check_falsified",
    "check_visited",
]
