"""P2 聚焦审问与 Gap 触发器（设计文档 §4 P2 + §2.3 升级阶梯）。

对每个候选做三件事：
1. 时间上向前后各扩展 `focus_pad_s` 重新抽帧（fps 提到 `focus_fps`、宽度提到 `focus_width`）；
2. 切换 **V-gap 间距变化型**提示词（这是"换提示词零额外成本翻转运气"的落点，教训 2）；
3. 输出**三选一决策**：`escalate` / `near_miss` / `reject`（附理由）。

升级档位**由 Gap 触发器驱动、沿阶梯逐级推进、不得跳档**（宪法 Principle III）。
`Candidate.upgrade_is_legal()` 会校验"触发器 → 目标档位"的一致性，
`evaluate_triggers()` 是唯一的判据来源——不允许在别处再写一套升档条件。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from ..config import RunConfig
from ..llm.cache import ResultCache
from ..llm.client import LLMClient, map_concurrent
from ..llm.routing import Stage
from ..models.budget import BudgetLedger
from ..models.candidate import (
    TRIGGER_TARGET,
    Candidate,
    GapTrigger,
    LadderLevel,
)
from ..models.evidence import anchor_deficiencies
from ..models.profile import AnalysisPlan, VideoProfile
from ..prompts.registry import PromptRegistry
from ..scenario.schema import ScenarioPack
from .window_call import WindowSpec, run_window


@dataclass
class FocusResult:
    candidates: list[Candidate] = field(default_factory=list)
    artifacts: list[str] = field(default_factory=list)
    parse_failures: int = 0
    notes: list[str] = field(default_factory=list)
    calls_made: int = 0
    decision_source: str = "deterministic"
    agent_run_id: str = ""
    agent_error: str = ""

    @property
    def escalate(self) -> list[Candidate]:
        return [c for c in self.candidates if c.decision == "escalate"]

    @property
    def near_miss(self) -> list[Candidate]:
        return [c for c in self.candidates if c.decision == "near_miss"]

    @property
    def rejected(self) -> list[Candidate]:
        return [c for c in self.candidates if c.decision == "reject"]

    @property
    def illegal_upgrades(self) -> list[Candidate]:
        """触发器与目标档位不一致的候选（应为空；非空即实现 bug）。"""
        return [c for c in self.candidates if not c.upgrade_is_legal()]


def evaluate_triggers(
    parsed,
    *,
    pack: ScenarioPack,
    cfg: RunConfig,
    already_at: LadderLevel = LadderLevel.L2,
    candidate: Candidate | None = None,
) -> list[GapTrigger]:
    """Gap 触发器判据（唯一来源）。

    返回本次候选命中的全部触发器；空列表表示"证据充分、无需升档"。
    """
    triggers: list[GapTrigger] = []

    if parsed is None:
        triggers.append(GapTrigger.PARSE_FAILED)
        return triggers

    if getattr(parsed, "parse_failed", False):
        triggers.append(GapTrigger.PARSE_FAILED)

    if getattr(parsed, "artifact_suspected", False):
        triggers.append(GapTrigger.ARTIFACT_SUSPECTED)

    conf = getattr(parsed, "confidence", None)
    low = float(pack.thresholds.get("low_confidence", 0.5))
    if conf is not None and conf < low:
        triggers.append(GapTrigger.LOW_CONFIDENCE)

    # 实体归属不清：模型给出的实体描述缺少"方位+颜色+类别"三要素
    for ent in getattr(parsed, "entities", []) or []:
        desc = str(ent.get("desc") or "")
        if desc and anchor_deficiencies(desc):
            triggers.append(GapTrigger.ENTITY_UNCLEAR)
            break

    verdict = getattr(parsed, "verdict", None)
    if verdict == "suspected":
        # 疑似有两种典型成因，都指向"必须用测量收口"
        triggers.append(GapTrigger.OVERLAP_AMBIGUITY)
    elif verdict == "contact":
        # 判定有接触 → 需要 L4 收口（间隙归零 + 冲击转折），并可能需 ROI 放大
        triggers.append(GapTrigger.GAP_APPROACHING_ZERO)
    elif verdict == "near_miss":
        # 光凭模型无法区分"险情"与"轻微接触"，同样需要测量
        triggers.append(GapTrigger.GAP_APPROACHING_ZERO)

    # 快慢信号分歧：L0 已标出显著运动突变，模型却判"无异常"。
    # 背景目标/小目标在低分辨率滑窗里很容易被前景吸走注意力；这类否决必须由 L4 测量复核，
    # 不能让模型单方面把真实碰撞丢进 reject（jilin 固定机位视频的实际漏检形态）。
    # 只认 motion_strength（免费信号/二遍回扫来源才填）；模型滑窗候选恒为 0。
    if candidate is not None and verdict in (None, "normal"):
        min_motion = float(pack.thresholds.get("motion_escalate_min", 2.0))
        if candidate.motion_strength >= min_motion:
            triggers.append(GapTrigger.MOTION_SPIKE)

    # 用户声明高严格度：全线阈值收紧一档
    if cfg.strictness == "strict":
        triggers.append(GapTrigger.USER_STRICTNESS)

    # 去重并保持固定顺序（可复现）
    seen: list[GapTrigger] = []
    for t in triggers:
        if t not in seen:
            seen.append(t)
    return seen


def _target_level(triggers: list[GapTrigger], already_at: LadderLevel) -> LadderLevel | None:
    """按触发器取目标档位；已在目标档位或更高时不重复升档。

    设计约束：升级必须**逐级**。若触发器指向的档位低于当前档位，说明该项已在当前档位覆盖，
    不产生新升档；若高于当前档位，取最高者（但仍是阶梯上的一级，不是跳跃到顶）。
    """
    order = list(LadderLevel)
    idx_now = order.index(already_at)
    best: LadderLevel | None = None
    for t in triggers:
        target = TRIGGER_TARGET.get(t)
        if target is None:
            continue
        if order.index(target) <= idx_now:
            continue
        if best is None or order.index(target) > order.index(best):
            best = target
    return best


def decisive_trigger(triggers: list[GapTrigger],
                     target: LadderLevel | None) -> GapTrigger | None:
    """选出发起本次升档的触发器。

    一个候选可能同时命中多个触发器（例如 entity_unclear → L2 与
    gap_approaching_zero → L3a）。`Candidate.trigger` 只能存一个；如果存第一个，
    `upgrade_is_legal()` 会拿 L2 的目标去比 L3a 的 target_level，误报“升档不一致”。
    因此存**与 target_level 对应的那个**触发器。
    """
    if not triggers:
        return None
    if target is not None:
        for trigger in triggers:
            if TRIGGER_TARGET.get(trigger) is target:
                return trigger
    return triggers[0]


def allowed_decisions(parsed, triggers: list[GapTrigger],
                      target: LadderLevel | None) -> tuple[str, ...]:
    """返回该候选**允许**的裁决集合（确定性规则的硬边界）。

    Agent 可以在这个集合里选择，但不能把"解析失败/接触/疑似"降级成否决，也不能在
    没有可用升档目标时凭空升级。集合之外的选择会被逐项回退并留痕。
    """
    if parsed is None or getattr(parsed, "parse_failed", False):
        return ("escalate",)
    # L0 与模型分歧：模型判"无异常"不能直接否决，必须先做 L4 测量。
    if GapTrigger.MOTION_SPIKE in triggers:
        return ("escalate",)
    verdict = getattr(parsed, "verdict", None)
    if verdict in ("contact", "suspected"):
        return ("escalate",)
    if verdict == "near_miss":
        if GapTrigger.GAP_APPROACHING_ZERO in triggers:
            return ("escalate",)
        return ("escalate", "near_miss")
    if verdict == "normal":
        hard = {GapTrigger.LOW_CONFIDENCE, GapTrigger.ENTITY_UNCLEAR}
        if hard & set(triggers):
            return ("escalate",)
        # 没有可用的升档目标时，只允许否决；否则允许 agent 选择复核。
        return ("escalate", "reject") if target is not None else ("reject",)
    return ("escalate",)


def run(
    video_path: str,
    profile: VideoProfile,
    plan: AnalysisPlan,
    candidates: list[Candidate],
    cfg: RunConfig,
    pack: ScenarioPack,
    registry: PromptRegistry,
    client: LLMClient,
    cache: ResultCache,
    ledger: BudgetLedger,
    *,
    decision_hook: Callable[[list[dict]], dict] | None = None,
) -> FocusResult:
    """执行 P2 聚焦审问。

    `decision_hook` 是 Opsis harness 的接入点：它拿到**全部候选的证据摘要**，返回
    逐候选的 `decision/reason` 覆盖值。hook 失败、返回缺失或越界时，逐项回退到
    `_decide` 的确定性裁决——agent 不可用不能阻断分析交付。
    """
    focus_fps = int(pack.thresholds.get("focus_fps", 13.0))
    focus_width = int(pack.thresholds.get("focus_width", 704))
    pad = float(pack.thresholds.get("focus_pad_s", 1.0))
    duration = profile.duration_s

    def work(cand: Candidate):
        t0 = max(0.0, round(cand.t_start - pad, 3))
        t1 = min(duration, round(cand.t_end + pad, 3))
        spec = WindowSpec(
            t_start=t0,
            duration=max(1.0, t1 - t0),
            stage=Stage.P2_FOCUS,
            prompt_name="v-gap",
            fps=focus_fps,
            width=focus_width,
            max_tokens=300,
            structured=True,
            triple_only=False,
        )
        return cand, run_window(
            video_path, profile, spec, cfg, pack, registry, client, cache, ledger
        )

    batch = map_concurrent(candidates, work, concurrency=cfg.concurrency)

    result = FocusResult()
    rows: list[dict] = []
    for idx, item in enumerate(batch.results):
        if not (isinstance(item, tuple) and len(item) == 2):
            result.parse_failures += 1
            continue
        cand, outcome = item
        parsed = outcome.parsed
        if parsed is None or parsed.parse_failed:
            result.parse_failures += 1

        triggers = evaluate_triggers(parsed, pack=pack, cfg=cfg, candidate=cand)
        target = _target_level(triggers, already_at=LadderLevel.L2)
        default = _decide(parsed, triggers)
        allowed = allowed_decisions(parsed, triggers, target)
        if default not in allowed:  # 防御：规则与允许集合不得互相矛盾
            allowed = allowed + (default,)
        rows.append({
            "index": idx,
            "candidate_id": f"c{idx}",
            "candidate": cand,
            "outcome": outcome,
            "parsed": parsed,
            "triggers": triggers,
            "trigger": decisive_trigger(triggers, target),
            "target": target,
            "default_decision": default,
            "decision": default,
            "reason": _reject_reason(parsed),
            "allowed_decisions": list(allowed),
        })

    if decision_hook is not None and rows:
        records = [{
            "candidate_id": row["candidate_id"],
            "window": [round(row["outcome"].window.t_start, 3),
                       round(row["outcome"].window.t_end, 3)],
            "verdict": getattr(row["parsed"], "verdict", None),
            "confidence": getattr(row["parsed"], "confidence", None),
            "dynamics": (getattr(row["parsed"], "dynamics", "") or "")[:200],
            "entities": [str(e.get("desc") or "") for e in
                         (getattr(row["parsed"], "entities", []) or [])][:8],
            "triggers": [t.value for t in row["triggers"]],
            "target_level": row["target"].value if row["target"] else None,
            "default_decision": row["default_decision"],
            "allowed_decisions": row["allowed_decisions"],
        } for row in rows]
        try:
            payload = decision_hook(records) or {}
        except Exception as exc:
            payload = {"error": f"{type(exc).__name__}: {exc}"}
        if not isinstance(payload, dict):
            payload = {"error": "decision hook returned a non-object"}
        overrides = payload.get("decisions") if "decisions" in payload else payload
        if isinstance(overrides, dict):
            by_id = {str(k): v for k, v in overrides.items()}
            for row in rows:
                got = by_id.get(row["candidate_id"])
                if not isinstance(got, dict):
                    continue
                decision = str(got.get("decision") or "")
                if decision not in row["allowed_decisions"]:
                    result.agent_error = (
                        f"{row['candidate_id']}: decision {decision!r} not in "
                        f"{row['allowed_decisions']}")
                    continue
                row["decision"] = decision
                reason = str(got.get("reason") or "").strip()
                if reason:
                    row["reason"] = reason[:500]
        result.decision_source = str(payload.get("engine_path") or "openjiuwen.ReActAgent")
        result.agent_run_id = str(payload.get("run_id") or "")
        if payload.get("error"):
            result.agent_error = str(payload["error"])[:500]

    for row in rows:
        cand = row["candidate"]
        outcome = row["outcome"]
        parsed = row["parsed"]
        updated = cand.model_copy(
            update={
                "t_start": outcome.window.t_start,
                "t_end": outcome.window.t_end,
                "decision": row["decision"],
                "reject_reason": row["reason"] if row["decision"] == "reject"
                else _reject_reason(parsed),
                "trigger": row["trigger"],
                "target_level": row["target"],
                "confidence": getattr(parsed, "confidence", None),
                "artifact_suspected": bool(getattr(parsed, "artifact_suspected", False)),
                "dynamics": (getattr(parsed, "dynamics", "") or cand.dynamics)[:120],
            }
        )
        if updated.artifact_suspected and updated.t_start not in result.artifacts:
            result.artifacts.append(f"{updated.t_start:.1f}-{updated.t_end:.1f}s")
        result.candidates.append(updated)

    result.calls_made = ledger.calls
    result.notes.append(
        f"聚焦审问 {len(result.candidates)} 个候选："
        f"升级复核 {len(result.escalate)}、判险情 {len(result.near_miss)}、"
        f"否决 {len(result.rejected)}、解析失败 {result.parse_failures}"
    )
    if result.decision_source != "deterministic":
        result.notes.append(
            f"P2 裁决引擎：{result.decision_source}"
            + (f"（run {result.agent_run_id}）" if result.agent_run_id else "")
            + (f"；部分裁决回退：{result.agent_error}" if result.agent_error else "")
        )
    if result.illegal_upgrades:
        result.notes.append(
            f"⚠️ {len(result.illegal_upgrades)} 个候选的升档目标与 Gap 触发器规定不一致"
            f"（应为空）"
        )
    if result.artifacts:
        result.notes.append(
            f"伪影嫌疑 {len(result.artifacts)} 处，已降档排除并在报告中标注"
        )
    return result


def _decide(parsed, triggers: list[GapTrigger]) -> str:
    """三选一决策。"""
    if parsed is None:
        return "escalate"  # 解析失败 → 不能当"无异常"，必须继续查
    if getattr(parsed, "parse_failed", False):
        return "escalate"
    # L0 强突变 + 模型判正常：这是信号分歧，不是"无异常"；交由测量收口。
    if GapTrigger.MOTION_SPIKE in triggers:
        return "escalate"
    verdict = getattr(parsed, "verdict", None)
    if verdict == "contact":
        return "escalate"  # 判定有接触 → 必须由 L4 测量收口才能定型
    if verdict == "suspected":
        return "escalate"
    if verdict == "near_miss":
        # 险情同样需要测量确认"未归零"（否则可能实际是轻微接触）
        return "escalate" if GapTrigger.GAP_APPROACHING_ZERO in triggers else "near_miss"
    if verdict == "normal":
        # 若存在其他升档理由（低置信度/实体不清/伪影），仍要复核而非直接否决
        hard = {GapTrigger.LOW_CONFIDENCE, GapTrigger.ENTITY_UNCLEAR}
        return "escalate" if (hard & set(triggers)) else "reject"
    return "escalate"


def _reject_reason(parsed) -> str:
    if parsed is None:
        return ""
    if getattr(parsed, "verdict", None) == "normal":
        dyn = getattr(parsed, "dynamics", "")
        return f"判为正常：{dyn[:60]}" if dyn else "判为正常"
    return ""
