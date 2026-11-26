"""五个转移（032 · T022 / T024 / T025 / T031）。

`decide → execute → merge → check → answer`。其中只有 `execute` 是 I/O（在
`execute.py`），其余都是**纯函数**：同样的状态必然给同样的结论，因此可以离线回放。

本模块负责三件事：

1. **决定**：把"模型想做什么"变成"允许做什么"——契约、角色子集、范围、足迹、预算
   五道闸门，全部在**执行之前**判，拒绝要带原因码（可回放、可统计）；
2. **判定**：四态（充分 / 不充分 / 冲突 / 前提不成立）。**不看轮次、不看帧数**，
   只看判据（FR-011）；
3. **作答**：把结论、缺口、改判、预算一起装成 `answer.schema.json` 的形态，并在
   这里执行"证据闸门"（无证据不产出结论）与"缺口对账"（I6）。
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Mapping

from . import coverage as coverage_mod
from . import schema as contract
from . import triplet
from .state import FREE_SIGNAL_OPS, InvestigationState

#: 与 `investigation-state.schema.json#/$defs/step.rejection_code` 一致。
REJECTION_CODES = (
    "already_looked", "tool_not_allowed", "span_out_of_scope",
    "budget_exhausted", "extension_locked", "premise_false", "invariant_violated",
)

#: 结论陈述的字符上限（与 `answer.schema.json` 的 statement maxLength 一致）。
STATEMENT_MAX = 1000


def _clip_statement(text: str, *, lang: str = "zh") -> str:
    """按契约截断超长陈述，并显式标注"已截断"。

    模型偶尔会写上千字的叙述；契约上限是 1000 字（另一个字段 `model_quotes`
    保留完整原话，所以截断不丢证据）。**必须截断而不是让整条答案 500**——
    真实模型回归里已出现过两次（033 T122，safety-01 / cross-02）。
    """
    raw = str(text or "")
    if len(raw) <= STATEMENT_MAX:
        return raw
    suffix = "…（已截断，原文见 model_quotes）" if lang != "en" else "… (truncated; see model_quotes)"
    keep = max(1, STATEMENT_MAX - len(suffix))
    return raw[:keep] + suffix


#: 粗略成本估计：让"能不能付得起"在执行前就能判。真实成本由执行后记账覆盖。
FRAME_COST = {"tokens_per_frame": 42, "cpu_s_per_measure": 1.0}


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def estimate_cost(action: dict[str, Any], state: InvestigationState) -> dict[str, float]:
    """执行前的成本估计（粗）。只用于"付不付得起"，不用于记账。"""
    op = str(action.get("op") or "")
    args = action.get("args") or {}
    span = args.get("span") or {}
    seconds = max(0.1, float(span.get("t_end", 0.0) or 0.0) - float(span.get("t_start", 0.0) or 0.0))
    if op in ("catalog", "skim", "ascend", "search_speech"):
        return {"tokens": 0.0, "frames": 0.0, "cpu_s": 0.5 if op == "skim" else 0.0}
    if op == "measure":
        return {"tokens": 0.0, "frames": 0.0, "cpu_s": max(1.0, seconds * FRAME_COST["cpu_s_per_measure"])}
    if op in ("track",):
        return {"tokens": 0.0, "frames": 0.0, "cpu_s": max(0.5, seconds * 0.2)}
    frames = float(args.get("frames") or 0) or max(4.0, min(48.0, seconds * float(args.get("fps") or 1.0)))
    return {"tokens": frames * FRAME_COST["tokens_per_frame"], "frames": frames, "cpu_s": seconds * 0.1}


@dataclass
class Decision:
    """一次"决定"的结果。`action=None` 表示被拒绝，原因在 `rejection`。"""

    state: InvestigationState
    action: dict[str, Any] | None = None
    rejection: str = ""
    detail_zh: str = ""
    detail_en: str = ""
    estimate: dict[str, float] = field(default_factory=dict)

    @property
    def accepted(self) -> bool:
        return self.action is not None


def _reject(state: InvestigationState, action: dict[str, Any], code: str,
            *, zh: str, en: str) -> Decision:
    """拒绝也要记账：否则"为什么没看这里"无法复盘。"""
    new_state = state.add_step(
        phase="decide", op=str(action.get("op") or "") or None, decision="rejected",
        rejection_code=code if code in REJECTION_CODES else "tool_not_allowed",
        why=action.get("why") if isinstance(action.get("why"), dict) else None,
    )
    return Decision(state=new_state, rejection=code, detail_zh=zh, detail_en=en)


def decide(state: InvestigationState, action: dict[str, Any],
           *, allow_over_budget: bool = False) -> Decision:
    """五道闸门：契约 → 角色 → 免费信号 → 范围/足迹 → 预算。"""
    # 1) 契约
    try:
        normalized = contract_normalize(action)
    except contract.ContractError as exc:
        return _reject(state, action or {}, "tool_not_allowed",
                       zh=f"动作不合法：{exc}", en=f"invalid action: {exc}")
    op = str(normalized.get("op") or "")
    args = normalized.get("args") or {}

    # 2) 角色子集
    if op not in state.ops_available():
        return _reject(state, normalized, "tool_not_allowed",
                       zh=f"角色 {state.role_id} 不可用原语 {op}；可用：{', '.join(state.ops_available())}",
                       en=f"primitive {op} not available to role {state.role_id}")

    # 3) 免费信号先行（宪法 II）：running 之前必须有一次零 token 扫描
    if not state.free_signal_passed and op not in FREE_SIGNAL_OPS:
        return _reject(state, normalized, "tool_not_allowed",
                       zh=f"首轮必须先做一次零 token 的全片扫描（catalog/skim），才能调用 {op}",
                       en=f"first pass must be a zero-token sweep (catalog/skim) before {op}")

    # 4) 范围
    span = args.get("span") or {}
    t0 = float(span.get("t_start", 0.0) or 0.0)
    t1 = float(span.get("t_end", state.duration_s) or state.duration_s)
    # 容差取 1ms：时长达标时是"≤ 上界"，但解码时长与毫秒取整不可能永远精确相等；
    # 用 1e-9 会把合法窗口误判成越界（真实素材上必现）。
    if t0 < -1e-3 or t1 > state.duration_s + 1e-3 or t1 <= t0:
        return _reject(state, normalized, "span_out_of_scope",
                       zh=f"区间 {t0:.2f}–{t1:.2f}s 超出视频范围 0–{state.duration_s:.2f}s",
                       en=f"span {t0:.2f}-{t1:.2f}s lies outside 0-{state.duration_s:.2f}s")

    # 5) 足迹（同原语 + 重叠 >50%，除非 purpose=verify）
    purpose = str(normalized.get("purpose") or "explore")
    if purpose != "verify" and op not in ("ascend", "answer", "review"):
        hit = state.has_visited(t0, t1, op)
        if hit is not None:
            return _reject(state, normalized, "already_looked",
                           zh=f"区间 {t0:.2f}–{t1:.2f}s 已经用 {op} 看过（第 {hit.get('step_seq')} 步）；"
                              "要复核请把 purpose 设为 verify",
                           en=f"span {t0:.2f}-{t1:.2f}s already inspected with {op}; set purpose=verify to re-look")

    # 6) 预算
    estimate = estimate_cost(normalized, state)
    budget = state.budget
    if not allow_over_budget:
        for axis in ("tokens", "frames", "cpu_s"):
            dim = (budget.get("dims") or {}).get(axis) or {}
            total = float(dim.get("total") or 0)
            if total <= 0:
                continue
            left = total - float(dim.get("used") or 0)
            if estimate.get(axis, 0.0) > left + 1e-6:
                if budget.get("extension_locked"):
                    return _reject(state, normalized, "extension_locked",
                                   zh=f"预算 {axis} 不足且扩张被锁；请收尾并列出缺口",
                                   en=f"budget axis {axis} exhausted and extension is locked; finish with gaps")
                return _reject(state, normalized, "budget_exhausted",
                               zh=f"预算 {axis} 不足（需 {estimate.get(axis):.0f}，剩 {left:.0f}）；"
                                  "请收尾或申请扩张",
                               en=f"budget axis {axis} insufficient ({estimate.get(axis):.0f} needed, {left:.0f} left)")

    new_state = state.add_step(
        phase="decide", op=op, decision="accepted",
        why=normalized.get("why") if isinstance(normalized.get("why"), dict) else None,
    )
    return Decision(state=new_state, action=normalized, estimate=estimate)


def contract_normalize(action: dict[str, Any]) -> dict[str, Any]:
    """延迟导入，避免 `execute` ↔ `transitions` 循环。"""
    from .execute import normalize_action

    return normalize_action(action)


# ---------------------------------------------------------------------------
# 判定（四态）
# ---------------------------------------------------------------------------

def _consecutive_no_gain(state: InvestigationState, window: int = 2) -> int:
    """最近连续多少步没有扩大覆盖（用于边际收益判定）。"""
    merges = [s for s in state.steps if s.get("phase") == "merge"]
    if len(merges) < window:
        return 0
    streak = 0
    for prev, cur in zip(merges[-window - 1:-1], merges[-window:], strict=False):
        a = float((prev.get("coverage_after") or {}).get("accounted_s") or 0.0)
        b = float((cur.get("coverage_after") or {}).get("accounted_s") or 0.0)
        if b - a <= 1e-6:
            streak += 1
    return streak


def check(state: InvestigationState) -> dict[str, Any]:
    """四态判定。**不看轮次/帧数/时间**，只看证据与判据（FR-010/011）。"""
    for hyp in state.falsified:
        if str(hyp.get("kind") or "") in ("premise", "premise_false"):
            return {"verdict": "premise_false",
                    "missing": [], "conflicts": [],
                    "premise": str(hyp.get("statement_zh") or hyp.get("text") or "")}

    conflicts = [f.get("finding_id") for f in state.findings
                 if str(f.get("status") or "") == "conflict" or f.get("conflict")]
    if conflicts:
        return {"verdict": "contradiction", "missing": [], "conflicts": conflicts, "premise": ""}

    open_subs = [q.get("sub_question_id") for q in (state.raw.get("open_questions") or [])
                 if str(q.get("status") or "open") == "open"]
    if not state.observations:
        return {"verdict": "insufficient", "missing": open_subs or ["no_evidence"],
                "conflicts": [], "premise": ""}

    if open_subs:
        return {"verdict": "insufficient", "missing": open_subs, "conflicts": [], "premise": ""}

    if not state.findings:
        if coverage_mod.is_negative_ready(state.coverage):
            # 看全了也确实没有可下的结论：这是合法的"未发现异常"路径，
            # 但由 `answer` 的 kind=no_anomaly 承担准入条件。
            return {"verdict": "sufficient", "missing": [], "conflicts": [], "premise": ""}
        return {"verdict": "insufficient", "missing": ["coverage_incomplete"],
                "conflicts": [], "premise": ""}

    if _consecutive_no_gain(state) >= 2:
        return {"verdict": "insufficient", "missing": ["no_marginal_gain"],
                "conflicts": [], "premise": ""}

    return {"verdict": "sufficient", "missing": [], "conflicts": [], "premise": ""}


# ---------------------------------------------------------------------------
# 作答
# ---------------------------------------------------------------------------

def build_claim(*, statement_zh: str, statement_en: str, t_start: float, t_end: float,
                evidence: list[dict[str, Any]], kind: str = "conclusion",
                status: str = "unreviewed", confidence: str = "medium",
                claim_id: str = "", review: dict[str, Any] | None = None,
                frames: dict[str, int] | None = None,
                measurement: dict[str, Any] | None = None,
                model_quotes: list[str] | None = None,
                coverage: dict[str, Any] | None = None) -> dict[str, Any]:
    """一条结论。`claim_id` 必须以 `fnd_` 开头（契约 pattern）。

    **默认 `status="unreviewed"`**：没有跑过复核就说"已确认"是这套系统最不能犯的错，
    契约层也会拒（confirmed 必须带 `review.verdict=supported`）。要标 confirmed，
    调用方必须显式传入复核结果。

    **证据三元组（033 T116 / FR-095）**：`frames` 缺省时从证据指针的 `frame_range`
    并集推导；`measurement` / `model_quotes` **不自动补**——进正文的结论必须由调用方
    显式声明测量有效性与模型原话，披露类（`unobserved_candidate` / `premise_false`）
    由 `triplet.build()` 自动给"不涉及测量"的双语理由。缺项不在这里抛错，而是由
    `answer()` 的闸门统一拒绝（避免半成品 claim 在中间态就把流程炸掉）。
    """
    cid = claim_id or f"fnd_{uuid.uuid4().hex[:12]}"
    if not cid.startswith("fnd_"):
        cid = f"fnd_{cid}"
    claim: dict[str, Any] = {
        "claim_id": cid,
        "kind": kind if kind in ("conclusion", "no_anomaly", "premise_false",
                                 "unobserved_candidate", "detection", "tracking", "measurement") else "conclusion",
        "statement_zh": _clip_statement(statement_zh, lang="zh"),
        "statement_en": _clip_statement(statement_en or statement_zh, lang="en"),
        "t_start": round(float(t_start), 3),
        "t_end": round(float(t_end), 3),
        "status": status if status in ("confirmed", "suspected", "unreviewed") else "unreviewed",
        "evidence": list(evidence or []),
        "confidence": confidence if confidence in ("high", "medium", "low") else "low",
        **({"review": review} if review else {}),
    }
    claim.update(triplet.build(
        evidence=claim["evidence"], kind=claim["kind"], measurement=measurement,
        model_quotes=model_quotes, coverage=coverage,
        **({"frames": frames} if frames else {})))
    return claim


def answer(state: InvestigationState, *, claims: list[dict[str, Any]] | None = None,
           corrections: list[dict[str, Any]] | None = None,
           limitations_zh: list[str] | None = None,
           limitations_en: list[str] | None = None,
           decision: str = "finish",
           stopped_by_budget: bool | None = None,
           allow_legacy: bool = False) -> dict[str, Any]:
    """装成 `answer.schema.json`，并在这里执行证据闸门与缺口对账。

    抛 `ValueError` 的情形：
    - `decision=finish` 但没有任何 claim（没有结论不是"空答案"，是流程错误）；
    - 声称 `no_anomaly` 但覆盖仍有未看/失败（宪法 V）；
    - 结论缺证据三元组（033 FR-095），或旧格式 claim（无三元组）试图进入新正文
      （`allow_legacy=True` 仅供回放/重渲染读取历史，不用于新产出）。
    """
    claims = list(claims or [])
    role = state.raw.get("role") or {}
    cov = state.coverage
    gaps = coverage_mod.gaps(cov)
    budget = state.budget

    # 证据闸门（FR-028）：没有证据指针的结论不予发布。
    for index, claim in enumerate(claims):
        if not claim.get("evidence"):
            raise ValueError("evidence_required: claim without evidence pointer")
        if claim.get("kind") == "no_anomaly" and not coverage_mod.is_negative_ready(cov):
            raise ValueError("no_anomaly_requires_full_coverage")
        if claim.get("legacy") is True or triplet.is_legacy(claim):
            if not allow_legacy:
                raise ValueError(
                    "legacy_claim_not_emittable: "
                    f"{claim.get('claim_id')} 无证据三元组，旧格式不得进入新正文 / "
                    "legacy claim without an evidence triplet cannot enter a new answer")
            # 放行时也显式打标，避免下游把旧格式当新证据。
            claims[index] = triplet.mark_legacy(claim)
            continue
        problems = triplet.missing(claim)
        if problems:
            raise ValueError(
                "evidence_triplet_missing: "
                f"{','.join(problems)}:{claim.get('claim_id')}")

    if not claims and decision == "finish":
        raise ValueError("empty_answer: finish requires at least one claim")

    stopped = bool(stopped_by_budget) if stopped_by_budget is not None else False
    lim_zh = list(limitations_zh or [])
    lim_en = list(limitations_en or [])
    if stopped:
        lim_zh.append("因预算收尾：未覆盖区间见 gaps")
        lim_en.append("finished because the budget ran out; see gaps for uncovered spans")
    if gaps:
        lim_zh.append(f"未覆盖 {coverage_mod.gaps_total_seconds(cov):.1f}s，逐段列于 gaps")
        lim_en.append(f"{coverage_mod.gaps_total_seconds(cov):.1f}s uncovered; listed in gaps")

    payload = {
        "investigation_id": state.investigation_id,
        "answer_version": int(state.raw.get("state_version") or 0),
        "role_id": state.role_id,
        "prompt_version": str(((role.get("prompt_ref") or {}).get("version")) or "1.0.0"),
        "claims": claims,
        "gaps": gaps,
        "gaps_total_s": round(coverage_mod.gaps_total_seconds(cov), 3),
        "corrections": list(corrections or []),
        "coverage": cov,
        "limitations_zh": lim_zh or ["无额外局限"],
        "limitations_en": lim_en or ["no extra limitations"],
        "budget_summary": {
            "preset": str(budget.get("preset") or "standard"),
            "used": {k: float((v or {}).get("used") or 0.0)
                     for k, v in (budget.get("dims") or {}).items()},
            "ratio": float(budget.get("used_ratio") or 0.0),
            "expansions": list(budget.get("expansions") or []),
            "stopped_by_budget": stopped,
        },
    }
    contract.validate(payload, "answer")
    return payload


def body_claims(payload: Any) -> list[dict[str, Any]]:
    """从 answer（或 claims 列表）里取**可进正文**的结论（033 T117 / FR-064）。

    规则：`promotable is False` 的一律不进正文——包括复核不支持、无法判定、
    超上限未复核。没有该字段的历史答案按"可进正文"处理（向后兼容，不静默改变旧产物）。
    """
    if isinstance(payload, Mapping):
        raw = payload.get("claims")
    else:
        raw = payload
    return [dict(item) for item in (raw or [])
            if isinstance(item, Mapping) and item.get("promotable") is not False]


__all__ = [
    "REJECTION_CODES",
    "Decision",
    "answer",
    "body_claims",
    "build_claim",
    "check",
    "decide",
    "estimate_cost",
]
