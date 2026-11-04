"""P3 连续性校验：单次调用看完整过程（设计文档 §4 P3）。

目的（教训 1）：**窗口化会产生时序伪影**——滑窗把匀速直行误读成"持续倒车、存在刮擦风险"；
连续 80 帧单次调用后模型改口"向前行驶、无倒车、无接触"。

规则：
- 取事件前后足够区间（±`continuity_pad_s`），8fps **单次调用**；
- 帧数封顶 ≤90（**叙事档**，宪法修订 1.0.1），超限自动降低 fps 并记录；
- 连续描述与窗口描述矛盾时**以连续版为准**，并把矛盾写入事件的局限字段与报告
  （FR-023/024）——矛盾必须可见，不得静默取其一。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ..config import RunConfig
from ..llm.cache import ResultCache
from ..llm.client import LLMClient, map_concurrent
from ..llm.routing import Stage
from ..models.budget import BudgetLedger
from ..models.candidate import Candidate, WindowKind
from ..models.profile import AnalysisPlan, VideoProfile
from ..prompts.registry import PromptRegistry
from ..scenario.schema import ScenarioPack
from .window_call import WindowSpec, run_window


@dataclass
class ContinuityCase:
    """一个候选的连续校验结果。"""

    candidate: Candidate
    t_start: float
    t_end: float
    used_fps: float
    biography: str = ""
    verdict: str | None = None
    confidence: float | None = None
    artifact_suspected: bool = False
    contradictions: list[str] = field(default_factory=list)
    parse_failed: bool = False
    model_quote: str = ""
    prompt_version: str = ""
    entities: list[dict] = field(default_factory=list)
    """P3 结构化输出里的实体（含锚定描述）。

    刻意在此**保存已解析的实体**而不是让下游重新解析 `model_quote`：
    `model_quote` 为控制产物体积被截断，重新解析会因 JSON 不完整而稳定失败——
    这曾导致事件实体数恒为 0。
    """

    @property
    def resolved_with_continuity(self) -> bool:
        return bool(self.biography)


@dataclass
class ContinuityResult:
    cases: list[ContinuityCase] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    downgrades: list[tuple[float, float]] = field(default_factory=list)
    """因帧数封顶而降低 fps 的区间 (t0, t1)。"""

    calls_made: int = 0

    def case_for(self, cand: Candidate) -> ContinuityCase | None:
        for c in self.cases:
            if c.candidate.t_start == cand.t_start and c.candidate.t_end == cand.t_end:
                return c
        return None


def _plan_fps(duration_s: float, target_fps: float, max_frames: int) -> tuple[float, bool]:
    """按帧数封顶倒推可用 fps。返回 (fps, 是否降档)。"""
    if duration_s <= 0:
        return target_fps, False
    frames_at_target = duration_s * target_fps
    if frames_at_target <= max_frames:
        return target_fps, False
    return max(1.0, max_frames / duration_s), True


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
) -> ContinuityResult:
    """对"升级复核"的候选执行连续性校验。"""
    if cfg.drop_continuity:
        return ContinuityResult(
            notes=["P3 连续性校验因预算降级被跳过（只保留 P2）——详见降级记录"]
        )

    pad = float(pack.thresholds.get("continuity_pad_s", 12.0))
    target_fps = float(pack.thresholds.get("continuity_fps", 8.0))
    max_frames = int(pack.thresholds.get("continuity_max_frames", 90))
    # 短片段（≤60s）加密度：碰撞只有一两帧，8fps/90 帧在宽幅俯拍上仍会漏。
    # 上限放宽到 160 帧、12fps（只影响 ≤60s 的片段，成本可控）。
    if profile.duration_s <= 60.0:
        target_fps = max(target_fps, 12.0)
        max_frames = max(max_frames, 160)
    duration = profile.duration_s

    def work(cand: Candidate):
        t0 = max(0.0, round(cand.t_start - pad, 3))
        t1 = min(duration, round(cand.t_end + pad, 3))
        span = max(1.0, t1 - t0)
        fps, downgraded = _plan_fps(span, target_fps, max_frames)
        spec = WindowSpec(
            t_start=t0,
            duration=span,
            stage=Stage.P3_CONTINUITY,
            prompt_name="v-track",
            fps=max(1, int(round(fps))),
            width=cfg.frame_width,
            max_tokens=600,
            structured=True,
            max_frames=max_frames,  # 叙事档
            kind=WindowKind.MISS,
        )
        outcome = run_window(
            video_path, profile, spec, cfg, pack, registry, client, cache, ledger
        )
        return cand, outcome, t0, t1, fps, downgraded

    batch = map_concurrent(candidates, work, concurrency=cfg.concurrency)

    result = ContinuityResult()
    for item in batch.results:
        if not (isinstance(item, tuple) and len(item) == 6):
            continue
        cand, outcome, t0, t1, fps, downgraded = item
        parsed = outcome.parsed
        case = ContinuityCase(
            candidate=cand,
            t_start=t0,
            t_end=t1,
            used_fps=round(fps, 2),
            biography=(getattr(parsed, "biography", "") or getattr(parsed, "dynamics", ""))
            if parsed
            else "",
            verdict=getattr(parsed, "verdict", None) if parsed else None,
            confidence=getattr(parsed, "confidence", None) if parsed else None,
            artifact_suspected=bool(getattr(parsed, "artifact_suspected", False)),
            parse_failed=bool(parsed is None or parsed.parse_failed),
            model_quote=(outcome.window.text or "")[:400],
            prompt_version=outcome.window.prompt_version,
            entities=list(parsed.entities) if parsed is not None else [],
        )
        if downgraded:
            result.downgrades.append((t0, t1))
        # 矛盾检测：窗口版"有事件" vs 连续版"正常"（或反之）
        window_says = cand.decision != "reject"
        cont_normal = case.verdict == "normal"
        if window_says and cont_normal:
            case.contradictions.append(
                f"窗口化观察倾向「有异常」（{cand.dynamics or '见候选动态'}），"
                f"而连续过程描述判为「正常」：{case.biography[:60]}"
                f"——按 P3 规则**以连续版为准**（时序伪影已被消除）"
            )
        if not window_says and case.verdict in ("contact", "near_miss"):
            case.contradictions.append(
                f"窗口化观察判为「无异常」，而连续过程描述判为「{case.verdict}」"
                f"——以连续版为准"
            )
        result.cases.append(case)

    result.calls_made = ledger.calls
    if result.downgrades:
        first_fps = result.cases[0].used_fps if result.cases else 0.0
        ledger.record_payload_downgrade(
            reason=f"连续校验帧数封顶 {max_frames}（叙事档上限）",
            before=f"fps={target_fps:g}",
            after=f"fps≈{first_fps:g}",
            at_stage="P3",
        )
        result.notes.append(
            f"{len(result.downgrades)} 个区间因帧数封顶自动降低 fps"
            f"（已作为载荷封顶降档记入降级记录，不占用预算降级链）"
        )
    n_contra = sum(1 for c in result.cases if c.contradictions)
    result.notes.append(
        f"连续校验 {len(result.cases)} 个候选，其中 {n_contra} 个与窗口化观察矛盾"
        f"（已按规则采信连续版并登记矛盾）"
        if n_contra
        else f"连续校验 {len(result.cases)} 个候选，无与窗口化观察的矛盾"
    )
    return result
