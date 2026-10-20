"""P1 广域初筛：两路信号 + 强制对照窗（设计文档 §4 P1）。

顺序纪律（宪法 Principle II / SC-004）：**L0 免费信号必须先跑完，才允许发出第一次模型调用。**
本模块显式记录 `l0_seconds` 与 `first_call_offset_s`，让"免费信号先行"成为产物里可核对的事实，
而不是一句口号。

对照窗纪律（宪法 Principle VI）：初筛**强制插入**
- **阴性对照**：随机 2 个未命中窗，用同一 P1 配置复跑，统计误报 → 假阳率基线；
- **阳性对照**：最强命中窗用 P2 审问配置复跑，看能否复现命中 → 证明"该档配置有效"。
  无外部真值时这是**代理对照**，`positive_control_note` 会如实标注，不冒充真值对照。
"""

from __future__ import annotations

import random
import time
from dataclasses import dataclass, field

import numpy as np

from ..config import RunConfig
from ..llm.cache import ResultCache
from ..llm.client import LLMClient, map_concurrent
from ..llm.routing import Stage
from ..media.frames import decode_frames
from ..models.budget import BudgetLedger
from ..models.candidate import (
    Candidate,
    CandidateSource,
    ControlWindowResult,
    Window,
    WindowKind,
)
from ..models.profile import AnalysisPlan, VideoProfile
from ..models.signal import FreeSignalResult
from ..prompts.registry import PromptRegistry
from ..scenario.schema import ScenarioPack
from ..signals import frame_diff
from .p0_profile import window_starts
from .window_call import WindowSpec, run_window

L0_WORK_WIDTH = 320
"""L0 差分的工作宽度：低分辨率足够判断"哪里变了"，且全片零 token。"""


@dataclass
class SweepResult:
    l0: FreeSignalResult
    windows: list[Window] = field(default_factory=list)
    control: ControlWindowResult = field(default_factory=ControlWindowResult)
    candidates: list[Candidate] = field(default_factory=list)
    l0_seconds: float = 0.0
    first_call_offset_s: float | None = None
    calls_made: int = 0
    cache_hits: int = 0
    parse_failures: int = 0
    notes: list[str] = field(default_factory=list)

    @property
    def hit_intervals(self) -> list[tuple[float, float]]:
        return _merge(sorted((w.t_start, w.t_end) for w in self.windows if w.verdict is True))

    @property
    def l0_first_ok(self) -> bool:
        """免费信号是否确实先行（SC-004 的可核对判据）。"""
        return self.first_call_offset_s is None or self.first_call_offset_s <= 0.0


def _merge(intervals: list[tuple[float, float]]) -> list[tuple[float, float]]:
    out: list[list[float]] = []
    for a, b in sorted(intervals):
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [(a, b) for a, b in out]


# ---------------------------------------------------------------------------
# L0：免费信号（零 token，全片覆盖）
# ---------------------------------------------------------------------------
def run_l0(
    video_path: str, profile: VideoProfile, cfg: RunConfig, pack: ScenarioPack
) -> tuple[FreeSignalResult, float]:
    """跑 L0 帧差（含逐帧解码全片，不做跳采，保证 100% 时长覆盖）。"""
    t0 = time.time()
    if cfg.disable_l0:
        # 仅供"对照组基线"实验（SC-004 需要对比有/无 L0 的调用数）
        return FreeSignalResult(coverage_s=profile.duration_s), time.time() - t0

    params: dict = {}
    for spec in pack.free_signals:
        if spec.kind == "frame_diff":
            params = spec.params
            break

    frames = decode_frames(
        video_path, 0.0, profile.duration_s, fps=profile.fps, width=L0_WORK_WIDTH, gray=True
    )
    if not frames:
        return FreeSignalResult(coverage_s=0.0), time.time() - t0
    arr = np.stack(frames)
    result = frame_diff.analyze(
        arr,
        fps=profile.fps,
        duration_s=profile.duration_s,
        top_n=int(params.get("top_n", 12)),
        nms_window_s=float(params.get("nms_window_s", 0.5)),
    )
    return result, time.time() - t0


# ---------------------------------------------------------------------------
# P1 主流程
# ---------------------------------------------------------------------------
def run(
    video_path: str,
    profile: VideoProfile,
    plan: AnalysisPlan,
    cfg: RunConfig,
    pack: ScenarioPack,
    registry: PromptRegistry,
    client: LLMClient,
    cache: ResultCache,
    ledger: BudgetLedger,
) -> SweepResult:
    # ---- ① L0 免费信号（必须先跑完）----
    l0, l0_seconds = run_l0(video_path, profile, cfg, pack)
    if not l0.is_full_coverage(profile.duration_s):
        raise RuntimeError(
            f"L0 覆盖不完整：coverage={l0.coverage_s}s vs 视频 {profile.duration_s:.2f}s"
            f"（FR-007 要求覆盖 100% 时长）"
        )
    l0_ready_at = time.time()
    result = SweepResult(l0=l0, l0_seconds=l0_seconds)

    # ---- ② 滑窗初筛 ----
    duration = profile.duration_s
    starts = window_starts(duration, plan.window_s, plan.stride_s)

    # 用户关切作为**加权因子**：含 L0 突变的窗口优先处理（不替换系统提示词，FR-010）
    spike_ts = [s.t_s for s in l0.spikes]

    def priority(start: float) -> tuple[int, float]:
        on_spike = any(start <= ts <= start + plan.window_s for ts in spike_ts)
        return (0 if on_spike else 1, start)

    specs = [
        WindowSpec(
            t_start=a,
            duration=min(plan.window_s, duration - a),
            stage=Stage.P1_SWEEP,
            prompt_name="v-sweep",
            fps=plan.fps,
            width=plan.width,
            max_tokens=100,
            structured=False,
            kind=WindowKind.MISS,
        )
        for a in sorted(starts, key=priority)
    ]

    first_call_counter = {"at": None}

    def work(spec: WindowSpec):
        outcome = run_window(
            video_path, profile, spec, cfg, pack, registry, client, cache, ledger
        )
        if first_call_counter["at"] is None and not outcome.window.from_cache:
            first_call_counter["at"] = time.time()
        return outcome

    batch = map_concurrent(specs, work, concurrency=cfg.concurrency)
    windows = [
        o.window for o in batch.results if hasattr(o, "window")
    ]
    windows.sort(key=lambda w: w.t_start)
    result.windows = windows
    result.calls_made = ledger.calls
    result.cache_hits = ledger.cached_windows
    result.parse_failures = sum(1 for w in windows if w.parse_failed)

    if first_call_counter["at"] is not None:
        # 负值表示首次调用发生在 L0 完成之后（合规）
        result.first_call_offset_s = round(l0_ready_at - first_call_counter["at"], 3)

    # ---- ③ 两路信号合并成候选 ----
    result.candidates = _build_candidates(l0, windows, plan.window_s)

    # ---- ④ 强制对照窗 ----
    result.control = _calibrate_controls(
        video_path, profile, plan, cfg, pack, registry, client, cache, ledger, windows
    )

    result.notes.append(
        f"L0 免费信号耗时 {l0_seconds:.2f}s，覆盖 {l0.coverage_s:.1f}s"
        f"（视频 {profile.duration_s:.1f}s 的 100%）"
    )
    result.notes.append(
        f"初筛 {len(windows)} 窗：命中 {sum(1 for w in windows if w.verdict is True)}、"
        f"未命中 {sum(1 for w in windows if w.verdict is False)}、"
        f"解析失败 {result.parse_failures}、缓存命中 {result.cache_hits}"
    )
    if result.first_call_offset_s is not None and result.first_call_offset_s > 0:
        result.notes.append(
            "⚠️ 免费信号先行被违反：首次模型调用早于 L0 完成"
        )
    result.calls_made = ledger.calls
    return result


#: 用 L0 突变收窄长候选所需的最小强度；低于它的突变可能只是噪声/光照变化。
LOCALIZE_MIN_STRENGTH = 5.0


def _build_candidates(
    l0: FreeSignalResult, windows: list[Window], window_s: float
) -> list[Candidate]:
    """两路信号合并成候选，并按时间区间**去重合并**（FR-011）。

    为什么必须合并：L0 的一次物理突变会在相邻若干帧上产生多个局部极大，
    滑窗的相邻窗也会同时命中同一事件；不合并就会把同一事件重复计数成十几起
    （实测：12s 合成片段未合并时产出 17 起事件）。

    M1 的去重口径是**时间区间合并**（重叠或间隔小于半个窗即视为同一事件）；
    基于 embedding 的**语义去重**（把描述相近但时间相隔的候选合并）是设计文档 §8.3
    交给 M4 检索子系统的能力，此处不做——避免在 M1 引入尚未验证的相似度阈值。

    合并规则：
    - **模型命中之间**：区间重叠或间隔 ≤ `window_s/2` → 合并为并集；
    - **免费信号之间**：同样合并，但它们只用于模型没有覆盖的时段——
      免费信号绝不能把两段相隔较远的模型命中"桥接"成一个整段候选
      （实测：一段 30s 事故视频被 L0 的零散突变连成 0–30s，事件时间完全失准）；
    - 一段候选超过 2 个窗口且内部有**强** L0 突变时，用该突变把候选收窄到
      一个窗口（`LOCALIZE_MIN_STRENGTH`），让 P2/P3 聚焦真正的事发时刻。
    """
    model_raw: list[Candidate] = []
    free_raw: list[Candidate] = []
    for s in l0.spikes:
        free_raw.append(
            Candidate(
                t_start=max(0.0, round(s.t_s - window_s / 2, 3)),
                t_end=round(s.t_s + window_s / 2, 3),
                source=CandidateSource.FREE_SIGNAL,
                dynamics="",  # 免费信号不做事件定性
            )
        )
    for w in windows:
        if w.verdict is True:
            first_line = (w.text or "").strip().splitlines()
            model_raw.append(
                Candidate(
                    t_start=w.t_start,
                    t_end=w.t_end,
                    source=CandidateSource.MODEL_SWEEP,
                    dynamics=(first_line[0][:80] if first_line else ""),
                )
            )

    gap_tol = window_s / 2.0
    model_merged = _merge_group(model_raw, gap_tol)
    free_merged = _merge_group(free_raw, gap_tol)
    if not model_merged and not free_merged:
        return []

    # 免费信号只在模型没有覆盖的时段独立成候选；与模型候选重叠的直接丢弃，
    # 避免它把两段模型命中连成一大段。
    free_kept = [
        fc for fc in free_merged
        if not any(fc.t_start <= mc.t_end and fc.t_end >= mc.t_start for mc in model_merged)
    ]
    merged = sorted(model_merged + free_kept, key=lambda c: c.t_start)

    # 长候选收窄：只在存在**强**突变时做，且只取最强的一个；弱突变不配当锚点。
    for cand in merged:
        span = cand.t_end - cand.t_start
        if span <= window_s * 2:
            continue
        inside = [s for s in l0.spikes if cand.t_start <= s.t_s <= cand.t_end]
        if not inside:
            continue
        anchor = max(inside, key=lambda s: float(getattr(s, "strength", 0.0)))
        if float(getattr(anchor, "strength", 0.0)) < LOCALIZE_MIN_STRENGTH:
            continue
        cand.t_start = max(cand.t_start, round(anchor.t_s - window_s / 2, 3))
        cand.t_end = min(cand.t_end, round(anchor.t_s + window_s / 2, 3))
    return merged


def _merge_group(raw: list[Candidate], gap_tol: float) -> list[Candidate]:
    """按时间合并同一来源的候选（模型之间、免费信号之间各成一组）。"""
    if not raw:
        return []
    raw = sorted(raw, key=lambda c: c.t_start)
    merged: list[Candidate] = [raw[0].model_copy(deep=True)]
    for cand in raw[1:]:
        last = merged[-1]
        if cand.t_start <= last.t_end + gap_tol:
            last.t_end = max(last.t_end, cand.t_end)
            if cand.source is CandidateSource.MODEL_SWEEP and not last.dynamics:
                last.source = CandidateSource.MODEL_SWEEP
                last.dynamics = cand.dynamics
        else:
            merged.append(cand.model_copy(deep=True))
    return merged


def _calibrate_controls(
    video_path: str,
    profile: VideoProfile,
    plan: AnalysisPlan,
    cfg: RunConfig,
    pack: ScenarioPack,
    registry: PromptRegistry,
    client: LLMClient,
    cache: ResultCache,
    ledger: BudgetLedger,
    windows: list[Window],
) -> ControlWindowResult:
    """阴性对照标定假阳率基线 + 阳性对照验证本档配置有效（宪法 Principle VI）。"""
    control = ControlWindowResult()
    misses = [w for w in windows if w.verdict is False]
    hits = [w for w in windows if w.verdict is True]

    # 固定随机种子：对照窗选择必须可复现，否则回归对比表会因选窗不同而漂移
    rng = random.Random(f"{profile.video_id}:{profile.n_frames}")
    chosen = rng.sample(misses, k=min(2, len(misses)))

    ok_calls, over_calls = ledger.over_budget()
    if not ledger.can_afford(calls=len(chosen) + (1 if hits else 0)):
        control.notes.append(
            "⚠️ 预算不足，对照窗未全部执行——「本档配置有效性」与「假阳率基线」均未标定，"
            "因此本次的「未检出」结论不可信（宪法 Principle VI）"
        )
    else:
        false_positives = 0
        for w in chosen:
            outcome = run_window(
                video_path,
                profile,
                WindowSpec(
                    t_start=w.t_start,
                    duration=w.duration_s,
                    stage=Stage.P1_SWEEP,
                    prompt_name="v-sweep",
                    fps=plan.fps,
                    width=plan.width,
                    max_tokens=100,
                    structured=False,
                    kind=WindowKind.CONTROL,
                    control_role="negative",
                    extra_note="阴性对照复跑",
                ),
                cfg, pack, registry, client, cache, ledger,
            )
            control.windows.append(outcome.window)
            if outcome.window.verdict is True:
                false_positives += 1
        control.false_positive_baseline = (
            round(false_positives / len(chosen), 4) if chosen else 0.0
        )
        if not chosen:
            control.notes.append("无未命中窗可用于阴性对照（视频过短或全部窗口命中）")

        if hits:
            target = max(hits, key=lambda w: w.duration_s)
            pc = run_window(
                video_path,
                profile,
                WindowSpec(
                    t_start=target.t_start,
                    duration=target.duration_s,
                    stage=Stage.P2_FOCUS,
                    prompt_name="v-gap",
                    fps=int(pack.thresholds.get("focus_fps", 13.0)),
                    width=int(pack.thresholds.get("focus_width", 704)),
                    max_tokens=300,
                    structured=True,
                    kind=WindowKind.CONTROL,
                    control_role="positive",
                    extra_note="阳性对照：用 P2 审问配置复跑最强命中窗",
                ),
                cfg, pack, registry, client, cache, ledger,
            )
            control.windows.append(pc.window)
            control.positive_control_passed = pc.window.verdict is True
            # 刻意**不用 markdown 粗体**：这个字段同时进 markdown 报告、HTML 报告与前端界面，
            # 星号在前两者里是语法、在界面里是原样可见的字符（实测在原型上就是这么露出来的）。
            control.positive_control_note = (
                f"以初筛命中窗（{target.t_start:.1f}-{target.t_end:.1f}s）作为「代理阳性对照」"
                f"（无外部真值时的替代，非真值对照），用 P2 审问配置复跑："
                + (
                    "复现命中 → 该档配置在本视频上有效"
                    if pc.window.verdict is True
                    else "未复现命中 → 该档配置有效性存疑，本次「未检出」结论需谨慎"
                )
            )
    return control
