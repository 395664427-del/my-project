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
    second_pass_used: bool = False
    second_pass_windows: int = 0
    second_pass_skipped: str = ""
    spike_audit: dict = field(default_factory=dict)
    """L0 强突变覆盖率审计（覆盖前/修复后），写进 run_log 供回溯。"""
    cut_points: list[float] = field(default_factory=list)
    """疑似转场/拼接点（秒）：只用于切窗与排除候选，不当成事件证据。"""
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


#: 初筛"可疑"线索词：模型判无异常、但动态描述里出现这些词，说明它其实看见了
#: 接触/逼近/急停/遮挡——人看监控会"拿不准就停一下再看"，而不是当成没事。
SUSPICION_TERMS: tuple[str, ...] = (
    "接触", "相撞", "碰撞", "撞", "贴近", "逼近", "间隙", "贴合", "咬合",
    "急刹", "紧急制动", "突然减速", "骤然", "异常停", "停住", "横穿", "侵入",
    "遮挡", "覆盖", "花屏", "飞脱", "脱落", "侧翻", "翻车", "倒地", "摔倒",
    "贴身", "擦碰", "刮蹭", "剐蹭", "失控", "偏移", "压线", "逆行",
)

#: 转场/拼接判定：帧差绝对下限（0–255 灰度差）。正常运动通常 < 15。
CUT_MIN_STRENGTH = 20.0
#: 转场判定：全片逐帧帧差 p99 的倍数（本片内自适应，避免不同素材阈值漂移）。
CUT_P99_FACTOR = 1.1


def _signal_values(l0: FreeSignalResult) -> list[float]:
    """逐帧值；长视频会被降采样成包络，此时用包络的 max 近似分位数。"""
    values: list[float] = []
    for series in getattr(l0, "series", None) or []:
        raw = list(getattr(series, "values", None) or [])
        if raw:
            values.extend(float(v) for v in raw if v is not None)
            continue
        envelope = getattr(series, "envelope", None)
        maxima = (envelope.get("max") if isinstance(envelope, dict)
                  else getattr(envelope, "max", None)) if envelope else None
        values.extend(float(v) for v in (maxima or []) if v is not None)
    return values


def detect_cut_points(l0: FreeSignalResult, *, floor: float = CUT_MIN_STRENGTH,
                      factor: float = CUT_P99_FACTOR) -> list[float]:
    """从 L0 突变里判"疑似转场/拼接点"：强度远超本片 99 分位的孤立巨变。

    为什么需要：剪辑/拼接过的视频里，切镜的帧差远大于任何真实运动
    （2026-11-02 实测 455s 拼接片：转场 z=30–43，正常运动 z=2–11）。
    不处理时 P1 会把切镜当强突变补候选，P2 看到两个场景就报"接触"。
    输出只是**疑似**，报告里必须写明依据，不得当成事实。
    """
    spikes = list(getattr(l0, "spikes", None) or [])
    if not spikes:
        return []
    values = sorted(_signal_values(l0))
    p99 = values[min(len(values) - 1, int(len(values) * 0.99))] if values else 0.0
    threshold = max(float(floor), float(p99) * float(factor))
    return sorted(float(s.t_s) for s in spikes
                  if float(getattr(s, "strength", 0.0) or 0.0) >= threshold)


def _split_at_cuts(start: float, duration: float, cut_ts: list[float], *,
                   margin: float = 0.3,
                   min_part: float = 0.8) -> list[tuple[float, float]]:
    """把跨转场的窗口在转场处切开：一次模型调用只看一个场景。

    切不开（转场贴着窗口边）时返回原窗口——宁可看一次混合画面，也不能漏窗。
    """
    inside = [c for c in cut_ts
              if start + margin < c < start + duration - margin]
    if not inside:
        return [(max(0.0, float(start)), max(0.1, float(duration)))]
    parts: list[tuple[float, float]] = []
    cursor = float(start)
    for cut in inside:
        part_end = float(cut) - margin
        if part_end - cursor >= min_part:
            parts.append((cursor, part_end - cursor))
        cursor = float(cut) + margin
    tail = float(start) + float(duration) - cursor
    if tail >= min_part:
        parts.append((cursor, tail))
    return parts or [(max(0.0, float(start)), max(0.1, float(duration)))]


def _near_cut(t_s: float, cut_ts: list[float], *, margin: float = 0.3) -> bool:
    return any(abs(float(t_s) - float(cut)) <= float(margin) for cut in cut_ts)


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

    # 疑似转场/拼接点：切窗 + 排除候选，避免"切镜即事故"的假阳性。
    cut_ts = detect_cut_points(l0)
    result.cut_points = cut_ts
    if cut_ts:
        result.notes.append(
            f"检出 {len(cut_ts)} 个疑似转场/拼接点（"
            + "、".join(f"{t:.1f}s" for t in cut_ts[:8])
            + ("…" if len(cut_ts) > 8 else "")
            + "）；窗口已在转场处切开，转场本身不作为候选或事件证据"
        )

    # 用户关切作为**加权因子**：含 L0 突变的窗口优先处理（不替换系统提示词，FR-010）
    spike_ts = [s.t_s for s in l0.spikes if not _near_cut(s.t_s, cut_ts)]

    def priority(start: float) -> tuple[int, float]:
        on_spike = any(start <= ts <= start + plan.window_s for ts in spike_ts)
        return (0 if on_spike else 1, start)

    specs = [
        WindowSpec(
            t_start=part_start,
            duration=part_duration,
            stage=Stage.P1_SWEEP,
            prompt_name="v-sweep",
            fps=plan.fps,
            width=plan.width,
            max_tokens=100,
            structured=False,
            kind=WindowKind.MISS,
        )
        for a in sorted(starts, key=priority)
        for part_start, part_duration in _split_at_cuts(
            a, min(plan.window_s, duration - a), cut_ts)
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
    cand_stats: dict = {}
    result.candidates = _build_candidates(
        l0, windows, plan.window_s,
        max_localized=int(pack.thresholds.get("max_localized_candidates", 4)),
        context_min_strength=float(pack.thresholds.get("motion_escalate_min", 2.0)),
        cut_ts=cut_ts,
        stats=cand_stats,
    )
    if cand_stats.get("triage"):
        result.notes.append(
            f"三态初筛：{cand_stats['triage']} 个窗口判“无异常”但动态描述可疑，"
            "已作为 triage 候选送入 P2 复核（不直接定性）"
        )

    # ---- 008 二遍回扫：长视频围绕候选提高采样率，局部重算突变峰 ----
    if plan.two_pass and str(getattr(cfg, "second_pass", "auto") or "auto") != "off":
        _second_pass(
            video_path, profile, plan, result, cfg, pack,
            max_windows=int(
                getattr(getattr(pack, "perception", None), "second_pass_max_windows", 6)
            ),
        )

    # ---- ④ 强制对照窗 ----
    result.control = _calibrate_controls(
        video_path, profile, plan, cfg, pack, registry, client, cache, ledger, windows
    )

    # ---- ⑤ 强突变覆盖不变量：修复后每个强 L0 突变都有候选 ----
    result.candidates, result.spike_audit = _ensure_spike_coverage(
        [s for s in l0.spikes if not _near_cut(s.t_s, cut_ts)],
        result.candidates,
        window_s=plan.window_s,
        min_strength=float(pack.thresholds.get("motion_escalate_min", 2.0)),
    )
    if result.spike_audit.get("repaired"):
        result.notes.append(
            "⚠️ L0 强突变覆盖补窗："
            f"{result.spike_audit['uncovered_before_repair']} 个强突变未被候选覆盖，"
            f"已补 {result.spike_audit['repaired']} 个 free 候选"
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


def _second_pass(
    video_path: str,
    profile: VideoProfile,
    plan: AnalysisPlan,
    result: SweepResult,
    cfg: RunConfig,
    pack: ScenarioPack,
    *,
    max_windows: int,
) -> None:
    """长视频二遍回扫：只对候选附近提高采样率，重新定位突变峰（零 token）。"""
    if not result.candidates:
        result.second_pass_skipped = "无候选可回扫"
        return
    if max_windows <= 0:
        result.second_pass_skipped = "场景包关闭二遍回扫（max_windows=0）"
        return
    from ..media.frames import decode_frames
    from ..signals import frame_diff

    fps = min(30.0, max(plan.fps * 2.0, 15.0))
    width = 480
    used = 0
    try:
        for cand in sorted(result.candidates, key=lambda c: c.t_start)[:max_windows]:
            span = max(1.0, cand.t_end - cand.t_start)
            frames = decode_frames(
                video_path, cand.t_start, span, fps=fps, width=width, gray=True
            )
            if len(frames) < 3:
                continue
            sig = frame_diff.analyze(
                np.stack(frames), fps=fps, duration_s=span, top_n=1, nms_window_s=0.5
            )
            if not sig.spikes:
                continue
            peak = max(sig.spikes, key=lambda s: float(s.strength))
            pad = plan.window_s / 2.0
            lo = max(cand.t_start, round(peak.t_s + cand.t_start - pad, 3))
            hi = min(cand.t_end, round(peak.t_s + cand.t_start + pad, 3))
            if hi > lo + 0.5:
                cand.t_start, cand.t_end = lo, hi
                cand.source = CandidateSource.SECOND_PASS
                used += 1
        result.second_pass_used = used > 0
        result.second_pass_windows = used
        if used:
            result.notes.append(
                f"二遍回扫：{used} 个候选在 {fps:g}fps/{width}px 下重新定位突变峰（零 token）"
            )
        else:
            result.second_pass_skipped = "候选窗内未找到更清晰的突变峰"
    except Exception as exc:  # noqa: BLE001 - 二遍失败必须如实登记，不阻断主链路
        result.second_pass_skipped = f"二遍回扫失败：{type(exc).__name__}"
        result.notes.append(result.second_pass_skipped)


#: 用 L0 突变收窄长候选所需的最小强度；低于它的突变可能只是噪声/光照变化。
LOCALIZE_MIN_STRENGTH = 5.0


def _build_candidates(
    l0: FreeSignalResult,
    windows: list[Window],
    window_s: float,
    *,
    max_localized: int = 4,
    context_min_strength: float = 2.0,
    cut_ts: list[float] | None = None,
    stats: dict | None = None,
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
    cuts = list(cut_ts or [])
    for s in l0.spikes:
        if _near_cut(s.t_s, cuts):
            # 转场/拼接的巨变不是运动事件：不能拿它补候选（否则 P2 会报"接触"）。
            continue
        free_raw.append(
            Candidate(
                t_start=max(0.0, round(s.t_s - window_s / 2, 3)),
                t_end=round(s.t_s + window_s / 2, 3),
                source=CandidateSource.FREE_SIGNAL,
                dynamics="",  # 免费信号不做事件定性
                motion_strength=float(getattr(s, "strength", 0.0) or 0.0),
            )
        )
    triage_count = 0
    for w in windows:
        first_line = (w.text or "").strip().splitlines()
        dynamics = first_line[0][:80] if first_line else ""
        if w.verdict is True:
            model_raw.append(
                Candidate(
                    t_start=w.t_start,
                    t_end=w.t_end,
                    source=CandidateSource.MODEL_SWEEP,
                    dynamics=dynamics,
                )
            )
        elif w.verdict is False and any(term in dynamics for term in SUSPICION_TERMS):
            # 三态初筛：判"无异常"但描述里有关键动态 → 可疑，交给 P2 复核。
            # 这不是把 False 改写成 True（定性仍在 P2/P4），只是不丢掉线索。
            triage_count += 1
            model_raw.append(
                Candidate(
                    t_start=w.t_start,
                    t_end=w.t_end,
                    source=CandidateSource.TRIAGE,
                    dynamics=dynamics,
                )
            )

    if stats is not None:
        stats["triage"] = triage_count
    gap_tol = window_s / 2.0
    model_merged = _merge_group(model_raw, gap_tol)
    free_merged = _merge_group(free_raw, gap_tol)
    if not model_merged and not free_merged:
        return []

    # 免费信号只在模型没有覆盖的时段独立成候选；与模型候选重叠的直接丢弃，
    # 避免它把两段模型命中连成一大段。但 L0 突变强度必须转移给被保留的模型候选：
    # 否则 P2 在模型改口"正常"时会丢失"L0 曾标出强突变"这条召回证据。
    #
    # 同时向前/向后补接近上下文：模型命中窗常从"模型看见异常"的那一秒开始，
    # 撞击可能就在窗口起点之前（jilin：模型窗 5.0–12.0s，真实撞击 ~4.9s；窗口内
    # 只剩两车停着，P4 看不到从分离到贴合的接近过程，真实碰撞被判成无效测量）。
    # 只补与模型窗重叠的 L0 窗、每侧最多半个窗，避免把相隔较远的突变桥接成超长候选。
    for mc in model_merged:
        # 只吸收**附近**的 L0 强度。free_merged 可能把相距很远（>2.5s）的突变
        # 合并成一个长窗；若直接取 fc.motion_strength，21s 的强突变会污染 8–13s
        # 的模型候选，让 P2 用错误的时间点升级。上下文扩展同理，只认模型窗
        # 前后各一个窗以内的强突变。
        pad = window_s / 2.0
        local_strength = max(
            (
                float(getattr(s, "strength", 0.0) or 0.0)
                for s in l0.spikes
                if mc.t_start - pad <= float(s.t_s) <= mc.t_end + pad
            ),
            default=0.0,
        )
        mc.motion_strength = max(mc.motion_strength, local_strength)
        for fc in free_merged:
            if not (fc.t_start <= mc.t_end and fc.t_end >= mc.t_start):
                continue
            # 只有"强"L0 突变才值得扩大上下文；弱突变（光照/树叶）扩窗
            # 只会把相邻事件桥接在一起。且必须确实有强突变落在模型窗之外：
            # 强突变全在窗内时，模型窗本身已经覆盖它，不需要外扩。
            strong_context = [
                s for s in l0.spikes
                if float(getattr(s, "strength", 0.0) or 0.0)
                >= context_min_strength
                and mc.t_start - window_s <= float(s.t_s) <= mc.t_end + window_s
            ]
            if fc.t_start < mc.t_start and any(
                float(s.t_s) <= mc.t_start + 1e-6 for s in strong_context
            ):
                lead = min(window_s / 2.0, mc.t_start - fc.t_start)
                mc.t_start = round(max(0.0, mc.t_start - lead), 3)
            if fc.t_end > mc.t_end and any(
                float(s.t_s) >= mc.t_end - 1e-6 for s in strong_context
            ):
                tail = min(window_s / 2.0, fc.t_end - mc.t_end)
                mc.t_end = round(mc.t_end + tail, 3)
    free_kept = [
        fc for fc in free_merged
        if not any(fc.t_start <= mc.t_end and fc.t_end >= mc.t_start for mc in model_merged)
    ]
    merged = sorted(model_merged + free_kept, key=lambda c: c.t_start)

    # 长候选收窄：围绕**多个**强突变生成独立候选，而不是只留最强的一个。
    # 只留最强会把同一段视频里的第二起事件丢掉（实测：摩托车碰撞在 1.7s，
    # 后段另一起事件在 23s，旧逻辑只保留 23s，早期真实碰撞直接消失）。
    out: list[Candidate] = []
    for cand in merged:
        span = cand.t_end - cand.t_start
        if span <= window_s * 2:
            out.append(cand)
            continue
        inside = sorted(
            [s for s in l0.spikes if cand.t_start <= s.t_s <= cand.t_end],
            key=lambda s: float(getattr(s, "strength", 0.0)),
            reverse=True,
        )
        selected: list = []
        for spike in inside:
            if float(getattr(spike, "strength", 0.0)) < LOCALIZE_MIN_STRENGTH:
                continue
            if len(selected) >= max(1, max_localized):
                break
            if any(abs(spike.t_s - s.t_s) < window_s for s in selected):
                continue
            selected.append(spike)
        if not selected:
            out.append(cand)
            continue
        for spike in sorted(selected, key=lambda s: s.t_s):
            out.append(
                Candidate(
                    t_start=max(cand.t_start, round(spike.t_s - window_s / 2, 3)),
                    t_end=min(cand.t_end, round(spike.t_s + window_s / 2, 3)),
                    source=cand.source,
                    dynamics=cand.dynamics,
                    confidence=cand.confidence,
                    motion_strength=float(getattr(spike, "strength", 0.0) or 0.0),
                )
            )
    # 收窄后可能产生时间相邻的候选：保留，但去掉完全重复的区间
    seen: set[tuple[float, float]] = set()
    unique: list[Candidate] = []
    for cand in sorted(out, key=lambda c: c.t_start):
        key = (round(cand.t_start, 2), round(cand.t_end, 2))
        if key in seen:
            continue
        seen.add(key)
        unique.append(cand)
    return unique


def _ensure_spike_coverage(
    spikes,
    candidates: list[Candidate],
    *,
    window_s: float,
    min_strength: float,
) -> tuple[list[Candidate], dict]:
    """不变量：每个**强** L0 突变都必须被至少一个候选窗覆盖。

    P1 的候选合并/收窄逻辑再稳，也不能把"模型窗截掉了撞击前/后"这种漏检
    留给运行时碰运气。合并后逐条检查；未被覆盖的强突变直接补一个以它居中的
    free 候选，并把修复前后的覆盖率写进 run_log——这样下次漏检能从事后审计
    直接看出"是 L0 没标出"还是"候选没覆盖"。
    """
    strong = [
        s for s in spikes
        if float(getattr(s, "strength", 0.0) or 0.0) >= float(min_strength)
    ]
    uncovered = [
        s for s in strong
        if not any(c.t_start <= float(s.t_s) <= c.t_end for c in candidates)
    ]
    out = list(candidates)
    seen = {(round(c.t_start, 2), round(c.t_end, 2)) for c in out}
    repaired = 0
    for spike in uncovered:
        t_s = float(spike.t_s)
        lo = max(0.0, round(t_s - window_s / 2.0, 3))
        hi = round(t_s + window_s / 2.0, 3)
        key = (round(lo, 2), round(hi, 2))
        if key in seen:
            continue
        seen.add(key)
        out.append(
            Candidate(
                t_start=lo,
                t_end=hi,
                source=CandidateSource.FREE_SIGNAL,
                motion_strength=float(getattr(spike, "strength", 0.0) or 0.0),
            )
        )
        repaired += 1
    out.sort(key=lambda c: c.t_start)
    audit = {
        "strong_spikes": len(strong),
        "uncovered_before_repair": len(uncovered),
        "uncovered_times": [round(float(s.t_s), 3) for s in uncovered],
        "repaired": repaired,
        "coverage_before_repair": (
            round(1.0 - len(uncovered) / len(strong), 3) if strong else 1.0
        ),
        "coverage_after_repair": 1.0,
    }
    return out, audit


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
            last.motion_strength = max(last.motion_strength, cand.motion_strength)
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
                f"（无外部真值时的替代，非真值对照），用聚焦审问配置复跑："
                + (
                    "复现命中 → 该档配置在本视频上有效"
                    if pc.window.verdict is True
                    else "未复现命中 → 该档配置有效性存疑，本次「未检出」结论需谨慎"
                )
            )
    return control
