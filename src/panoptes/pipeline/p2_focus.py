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

from ..config import RunConfig
from ..llm.cache import ResultCache
from ..llm.client import LLMClient, map_concurrent
from ..llm.routing import Stage
from ..models.budget import BudgetLedger
from ..models.candidate import (
    TRIGGER_TARGET,
    Candidate,
    CandidateSource,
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
) -> FocusResult:
    """执行 P2 聚焦审问。"""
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
    for item in batch.results:
        if not (isinstance(item, tuple) and len(item) == 2):
            result.parse_failures += 1
            continue
        cand, outcome = item
        parsed = outcome.parsed
        if parsed is None or parsed.parse_failed:
            result.parse_failures += 1

        triggers = evaluate_triggers(parsed, pack=pack, cfg=cfg)
        target = _target_level(triggers, already_at=LadderLevel.L2)

        updated = cand.model_copy(
            update={
                "t_start": outcome.window.t_start,
                "t_end": outcome.window.t_end,
                "decision": _decide(parsed, triggers),
                "reject_reason": _reject_reason(parsed),
                "trigger": triggers[0] if triggers else None,
                "target_level": target,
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
