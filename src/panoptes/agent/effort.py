"""049: Adaptive Investigation Effort Level & Evidence Density Precedence.

Pure, deterministic projection functions obeying Constitution v1.6.0 (Principles
IX, X, XI):

- ``EffortLevel`` (``medium`` / ``high`` [default] / ``max``) NEVER selects a
  second execution loop and NEVER gates read-only observation capabilities.
- ``project_effort_profile`` deterministically maps ``(effort, duration_s)``
  into four auditable runtime axes:
  1. Duration-adaptive budgets (lifting the legacy 20-iter / 24-call caps),
  2. Free L0 discovery & L1/L2/L3 visual/detector sampling floors,
  3. Bounded concurrent read-only tool execution & long-video sharding limits,
  4. Completion-gate coverage/interception & verification strictness.
- ``EvidenceDensityTier`` formalizes resolution precedence
  (``l4_measure >= l3_zoom > l2_dense > l1_coarse``) so 30-40s coarse scans
  never falsely veto 1fps+ dense inspection or native-pixel ROI zoom.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Literal, Mapping

EffortLevel = Literal["medium", "high", "max"]
DurationBucket = Literal["short", "medium", "long", "long_30m"]
EvidenceDensityTier = Literal[
    "l1_coarse",
    "neural_visual_aid",
    "l2_dense",
    "physical_visual_aid",
    "l3_zoom",
    "l4_measure",
]

DEFAULT_EFFORT: EffortLevel = "high"
EFFORT_LEVELS: tuple[EffortLevel, ...] = ("medium", "high", "max")

_EFFORT_ALIASES: dict[str, EffortLevel] = {
    "medium": "medium",
    "fast": "medium",
    "low": "medium",
    "light": "medium",
    "quick": "medium",
    "off": "medium",
    "high": "high",
    "default": "high",
    "standard": "high",
    "thorough": "high",
    "deep": "high",
    "auto": "high",
    "analysis": "high",
    "max": "max",
    "maximum": "max",
    "extreme": "max",
    "unlimited": "max",
}

TIER_RANK: dict[EvidenceDensityTier, int] = {
    "l1_coarse": 1,
    "neural_visual_aid": 2,
    "l2_dense": 3,
    "physical_visual_aid": 3,
    "l3_zoom": 4,
    "l4_measure": 5,
}


def normalize_effort(value: Any, *, default: EffortLevel = DEFAULT_EFFORT) -> EffortLevel:
    """Map an explicit or legacy effort token onto ``medium | high | max``."""
    raw = str(value or "").strip().lower()
    if not raw:
        return default
    return _EFFORT_ALIASES.get(raw, default)


def resolve_effort(
    *,
    effort: Any = None,
    preset: Any = None,
    budget_tier: Any = None,
    mode: Any = None,
    reasoning: Any = None,
    context: Mapping[str, Any] | None = None,
) -> tuple[EffortLevel, str]:
    """Resolve canonical effort level and provenance source (FR-001 / FR-004).

    Precedence:
    1. explicit ``effort`` arg / ``context["effort"]``
    2. explicit ``budget_tier`` / ``preset``
    3. legacy ``mode`` / ``reasoning``
    4. default ``"high"``
    """
    ctx = dict(context or {})
    candidates = (
        (effort, "explicit_effort"),
        (ctx.get("effort"), "context_effort"),
        (budget_tier, "legacy_budget_tier"),
        (ctx.get("budget_tier"), "context_budget_tier"),
        (preset, "legacy_preset"),
        (ctx.get("preset"), "context_preset"),
        (mode, "legacy_mode"),
        (ctx.get("requested_mode"), "context_mode"),
        (reasoning, "legacy_reasoning"),
        (ctx.get("reasoning"), "context_reasoning"),
    )
    for raw_val, src in candidates:
        token = str(raw_val or "").strip().lower()
        if not token:
            continue
        mapped = _EFFORT_ALIASES.get(token)
        if mapped is not None:
            return mapped, f"{src}:{token}"
    return DEFAULT_EFFORT, "default"


def legacy_preset_for_effort(effort: EffortLevel) -> str:
    """Backward-compatible preset label for legacy stores/schemas."""
    if effort == "medium":
        return "fast"
    if effort == "max":
        return "thorough"
    return "standard"


def duration_bucket_for(duration_s: float) -> DurationBucket:
    dur = max(0.0, float(duration_s or 0.0))
    if dur <= 60.0:
        return "short"
    if dur <= 600.0:
        return "medium"
    if dur < 1800.0:
        return "long"
    return "long_30m"


@dataclass(frozen=True)
class EffortProfile:
    """Immutable 4-axis effort projection logged in 041 Trace (FR-002)."""

    effort: EffortLevel
    source: str
    duration_s: float
    duration_bucket: DurationBucket
    max_model_calls: int
    max_iterations: int
    max_wall_s: float
    max_parallel_windows: int
    l0_target_fps: float
    l0_min_points: int
    l0_max_points: int
    l0_top_k: int
    l1_contact_sheet_enabled: bool
    l1_max_sheets_per_call: int
    l2_max_window_s: float
    l2_max_frames_per_call: int
    detect_target_fps: float
    detect_max_frames: int
    context_token_budget: int
    keep_recent_tool_messages: int
    short_clip_min_coverage_ratio: float
    long_clip_min_peak_ratio: float
    max_steering_interceptions: int
    require_zoom_on_ambiguity: bool
    require_independent_review: bool
    allow_subagent_sharding: bool
    #: 055：子勘查有界并发上限（effort 投影维度，非执行分支）。区别于
    #: max_parallel_windows（单轮只读窗口工具上限）；medium 串行诚实=1。
    max_parallel_children: int = 1

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def describe(self, lang: str = "zh") -> str:
        if str(lang).lower().startswith("en"):
            return (
                f"effort={self.effort} ({self.duration_bucket}, {self.duration_s:.1f}s): "
                f"calls<={self.max_model_calls}, iters<={self.max_iterations}, "
                f"wall<={self.max_wall_s:.0f}s, parallel<={self.max_parallel_windows}, "
                f"L0 top-{self.l0_top_k}@{self.l0_target_fps:.2g}fps, "
                f"L2 window<={self.l2_max_window_s:.0f}s"
            )
        return (
            f"投入度={self.effort}（{self.duration_bucket}，{self.duration_s:.1f}s）："
            f"调用≤{self.max_model_calls}、轮次≤{self.max_iterations}、"
            f"墙钟≤{self.max_wall_s:.0f}s、并发≤{self.max_parallel_windows}、"
            f"L0 候选峰 Top-{self.l0_top_k}@{self.l0_target_fps:.2g}fps、"
            f"单窗精看≤{self.l2_max_window_s:.0f}s"
        )


#: 2026-11-21：model_calls 需覆盖主循环 + 视觉工具 VLM + 复核 + 重入余量；
#: 墙钟与 max_iterations 针对 5–6 分钟高效率目标收敛，防止高档位低效单窗长拖。
_BUDGET_TABLE: dict[EffortLevel, dict[DurationBucket, tuple[int, int, float]]] = {
    # (max_model_calls, max_iterations, max_wall_s)
    "medium": {
        "short": (36, 16, 240.0),
        "medium": (56, 22, 360.0),
        "long": (72, 26, 480.0),
        "long_30m": (96, 32, 720.0),
    },
    "high": {
        "short": (64, 18, 360.0),
        "medium": (108, 28, 480.0),
        "long": (144, 36, 660.0),
        "long_30m": (192, 48, 1080.0),
    },
    "max": {
        "short": (84, 24, 480.0),
        "medium": (144, 40, 720.0),
        "long": (220, 56, 1200.0),
        "long_30m": (280, 68, 1680.0),
    },
}

_L0_FPS_TABLE: dict[EffortLevel, dict[DurationBucket, tuple[float, int, int, int]]] = {
    # (target_fps, min_points, max_points, top_k)
    "medium": {
        "short": (1.0, 48, 180, 4),
        "medium": (0.5, 120, 480, 4),
        "long": (0.5, 180, 960, 4),
        "long_30m": (0.5, 240, 1200, 6),
    },
    "high": {
        "short": (2.0, 60, 240, 6),
        "medium": (1.0, 180, 900, 8),
        "long": (0.75, 360, 1800, 8),
        "long_30m": (0.75, 480, 2400, 12),
    },
    "max": {
        "short": (2.0, 90, 300, 8),
        "medium": (1.5, 240, 1200, 10),
        "long": (1.0, 600, 2400, 10),
        "long_30m": (1.0, 720, 3600, 14),
    },
}


def compute_video_wall_budget_s(
    effort_profile: EffortProfile,
    *,
    video_duration_s: float = 0.0,
    base_timeout_s: float = 40.0,
    settings: Any = None,
    extra_floor_s: float = 0.0,
) -> float:
    """Single deterministic wall-clock budget projection shared by runtime & session contract."""
    dur = max(0.0, float(video_duration_s or 0.0))
    prof_wall = float(effort_profile.max_wall_s)
    floor_s = max(float(base_timeout_s or 40.0), prof_wall, float(extra_floor_s or 0.0))
    if str(effort_profile.effort) == "medium":
        return floor_s
    default_cap = max(1800.0, prof_wall)
    raw_cap = getattr(settings, "agent_max_turn_timeout_s", default_cap) if settings is not None else default_cap
    cap = max(prof_wall, float(raw_cap or default_cap))
    target_wall = max(280.0, prof_wall, 180.0 + 1.2 * dur, float(extra_floor_s or 0.0))
    return max(float(base_timeout_s or 40.0), min(cap, target_wall))


def project_effort_profile(
    effort: Any,
    duration_s: float,
    *,
    source: str = "explicit",
    settings: Any = None,
) -> EffortProfile:
    """Deterministically project ``(effort, duration_s)`` into ``EffortProfile``."""
    level = normalize_effort(effort)
    try:
        dur = max(0.0, float(duration_s or 0.0))
    except (TypeError, ValueError):
        dur = 0.0
    bucket = duration_bucket_for(dur)
    calls, iters, wall_s = _BUDGET_TABLE[level][bucket]
    l0_fps, l0_min, l0_max, l0_top_k = _L0_FPS_TABLE[level][bucket]

    # Allow optional platform setting overrides without shrinking effort guarantees
    if settings is not None:
        cfg_ctx = getattr(settings, "agent_hot_context_token_budget", None)
    else:
        cfg_ctx = None
    default_ctx = 36000 if level == "medium" else (40000 if level == "high" else 48000)
    try:
        ctx_budget = max(8000, int(cfg_ctx or default_ctx))
    except (TypeError, ValueError):
        ctx_budget = default_ctx

    if level == "medium":
        return EffortProfile(
            effort=level,
            source=str(source or "explicit"),
            duration_s=round(dur, 3),
            duration_bucket=bucket,
            max_model_calls=calls,
            max_iterations=iters,
            max_wall_s=wall_s,
            max_parallel_windows=3 if bucket == "long_30m" else 2,
            l0_target_fps=l0_fps,
            l0_min_points=l0_min,
            l0_max_points=l0_max,
            l0_top_k=l0_top_k,
            l1_contact_sheet_enabled=bucket != "short",
            l1_max_sheets_per_call=12,
            l2_max_window_s=24.0,
            l2_max_frames_per_call=32,
            detect_target_fps=1.0,
            detect_max_frames=24,
            context_token_budget=ctx_budget,
            keep_recent_tool_messages=6,
            short_clip_min_coverage_ratio=0.50,
            long_clip_min_peak_ratio=0.50,
            max_steering_interceptions=1,
            require_zoom_on_ambiguity=False,
            require_independent_review=False,
            allow_subagent_sharding=False,
            max_parallel_children=1,
        )
    if level == "max":
        return EffortProfile(
            effort=level,
            source=str(source or "explicit"),
            duration_s=round(dur, 3),
            duration_bucket=bucket,
            max_model_calls=calls,
            max_iterations=iters,
            max_wall_s=wall_s,
            max_parallel_windows=6 if bucket == "long_30m" else 4,
            l0_target_fps=l0_fps,
            l0_min_points=l0_min,
            l0_max_points=l0_max,
            l0_top_k=l0_top_k,
            l1_contact_sheet_enabled=True,
            l1_max_sheets_per_call=24,
            l2_max_window_s=45.0,
            l2_max_frames_per_call=45,
            detect_target_fps=2.0,
            detect_max_frames=60,
            context_token_budget=ctx_budget,
            keep_recent_tool_messages=10,
            short_clip_min_coverage_ratio=0.95,
            long_clip_min_peak_ratio=0.70,
            max_steering_interceptions=5,
            require_zoom_on_ambiguity=True,
            require_independent_review=True,
            allow_subagent_sharding=bucket in {"long", "long_30m"},
            max_parallel_children=4,
        )
    # Default: "high"
    return EffortProfile(
        effort="high",
        source=str(source or "explicit"),
        duration_s=round(dur, 3),
        duration_bucket=bucket,
        max_model_calls=calls,
        max_iterations=iters,
        max_wall_s=wall_s,
        max_parallel_windows=6 if bucket == "long_30m" else 4,
        l0_target_fps=l0_fps,
        l0_min_points=l0_min,
        l0_max_points=l0_max,
        l0_top_k=l0_top_k,
        l1_contact_sheet_enabled=bucket != "short",
        l1_max_sheets_per_call=18,
        l2_max_window_s=32.0,
        l2_max_frames_per_call=40,
        detect_target_fps=1.5,
        detect_max_frames=40,
        context_token_budget=ctx_budget,
        keep_recent_tool_messages=8,
        short_clip_min_coverage_ratio=0.85,
        long_clip_min_peak_ratio=0.65,
        max_steering_interceptions=2,
        require_zoom_on_ambiguity=True,
        require_independent_review=True,
        allow_subagent_sharding=False,
        max_parallel_children=2,
    )


def project_region_effort(
    effort: Any,
    sources: Any,
    *,
    source: str = "explicit",
    settings: Any = None,
    task_concurrency: int = 1,
    tenant_concurrency: int = 2,
    parent_synthesis_wall_s: float = 90.0,
) -> dict[str, Any]:
    """055 T027（FR-012/014）：区域多源投入度**纯投影**（零执行、零模型调用）。

    每源按各自时长独立分桶（各调 ``project_effort_profile``），不按源数平均摊派；
    区域墙钟 = 逐源投影之和（串行上界）与并行折减（LPT 贪心调度到
    ``max_parallel_children`` 个工位的确定性 makespan）+ 父合成余量。
    平台任务 fan-out（监测/统计逐源任务）另受 ``task_concurrency``/
    ``tenant_concurrency`` 排队约束（默认 1/2，见 platform/config.py），
    其排队折减单独投影，**不**与进程内 A4 子勘查并发混算。

    这是投影不是实测：所有墙钟数字标 ``provisional``，真实基线由
    ``scripts/eval_region_baseline.py`` 实跑建立（T030/T031）。
    """
    level = normalize_effort(effort)
    rows: list[dict[str, Any]] = []
    for raw in sources or ():
        if not isinstance(raw, Mapping):
            continue
        source_id = str(raw.get("source_id") or raw.get("video_id") or raw.get("id") or "").strip()
        if not source_id:
            continue
        try:
            dur = max(0.0, float(raw.get("duration_s") or 0.0))
        except (TypeError, ValueError):
            dur = 0.0
        prof = project_effort_profile(level, dur, source=source, settings=settings)
        rows.append({
            "source_id": source_id,
            "duration_s": prof.duration_s,
            "duration_bucket": prof.duration_bucket,
            "max_model_calls": prof.max_model_calls,
            "max_iterations": prof.max_iterations,
            "max_wall_s": prof.max_wall_s,
            "max_parallel_children": prof.max_parallel_children,
        })
    anchor = project_effort_profile(level, 0.0, source=source, settings=settings)
    parallel_cap = max(1, int(anchor.max_parallel_children))
    serial_wall_s = round(sum(row["max_wall_s"] for row in rows), 3)
    synthesis_wall_s = max(0.0, float(parent_synthesis_wall_s or 0.0))
    # LPT 贪心：长源优先放到当前负载最小的工位；确定性（同时长保源序）。
    loads = [0.0] * parallel_cap
    order = sorted(range(len(rows)), key=lambda i: (-rows[i]["max_wall_s"], i))
    for i in order:
        slot = min(range(parallel_cap), key=lambda k: (loads[k], k))
        loads[slot] += rows[i]["max_wall_s"]
    makespan_s = round(max(loads), 3) if loads else 0.0
    region_wall_s = round(makespan_s + synthesis_wall_s, 3)
    try:
        task_q = max(1, int(task_concurrency))
    except (TypeError, ValueError):
        task_q = 1
    try:
        tenant_q = max(1, int(tenant_concurrency))
    except (TypeError, ValueError):
        tenant_q = 2
    platform_parallel = min(task_q, tenant_q)
    platform_queue_wall_s = (
        round(serial_wall_s / platform_parallel + synthesis_wall_s, 3) if rows else round(synthesis_wall_s, 3)
    )
    return {
        "method": "region-effort-projection@1",
        "effort": level,
        "provisional": True,
        "per_source": rows,
        "totals": {
            "sources": len(rows),
            "max_model_calls": sum(row["max_model_calls"] for row in rows),
            "max_iterations": sum(row["max_iterations"] for row in rows),
            "serial_wall_s": serial_wall_s,
        },
        "parallel_cap": parallel_cap,
        "parent_synthesis_wall_s": synthesis_wall_s,
        "region_wall_projection_s": region_wall_s,
        "scheduling": "lpt_greedy_on_max_parallel_children",
        "platform_queue": {
            "task_concurrency": task_q,
            "tenant_concurrency": tenant_q,
            "effective_parallel": platform_parallel,
            "queue_wall_projection_s": platform_queue_wall_s,
            "applies_to": "platform_task_fanout",
            "note_zh": ("平台逐源任务（监测/统计 fan-out）默认按 task_concurrency=1、"
                        "tenant_concurrency=2 串行排队；进程内 A4 子勘查并发不受该队列约束。"
                        "调参经 PANOPTES_TASK_CONCURRENCY/PANOPTES_TENANT_CONCURRENCY 显式文档化，非静默。"),
            "note_en": ("Platform per-source tasks (monitoring/statistics fan-out) queue serially by "
                        "default (task_concurrency=1, tenant_concurrency=2); in-process A4 child "
                        "concurrency is not bound by that queue. Tuning via "
                        "PANOPTES_TASK_CONCURRENCY/PANOPTES_TENANT_CONCURRENCY is explicit and "
                        "documented, never silent."),
        },
        "note_zh": ("每源按各自时长独立分桶投影；区域墙钟=并行折减（LPT）+父合成余量，"
                    "是投影不是实测（provisional）。"),
        "note_en": ("Each source is bucketed and projected by its own duration; region wall clock = "
                    "parallel reduction (LPT) + parent synthesis margin. A projection, not a "
                    "measurement (provisional)."),
    }


def classify_evidence_tier(
    *,
    tool: str = "",
    fps: float | None = None,
    max_gap_s: float | None = None,
    partition: str = "",
    layout: str = "",
    enhance: str = "none",
    evidence_role: str = "",
) -> EvidenceDensityTier:
    """Classify an observation into the evidence resolution ladder (059 FR-018 / §3.3)."""
    t = str(tool or "").strip().lower()
    part = str(partition or "").strip().lower()
    lay = str(layout or "").strip().lower()
    role = str(evidence_role or "").strip().lower()
    enh = str(enhance or "none").strip().lower()
    if t in {"measure_gap_window", "segment_mask", "gap_scan", "measurement"} or part == "measured":
        return "l4_measure"
    if role == "neural_visual_aid" or enh == "neural":
        return "neural_visual_aid"
    if role == "physical_visual_aid" or enh == "physical":
        return "physical_visual_aid"
    if t in {"zoom", "small_object", "roi_zoom"}:
        return "l3_zoom"
    if lay == "contact_sheet" or t in {"scan", "overview", "skim_fast", "motion_map"}:
        return "l1_coarse"
    if t in {"dense_frames", "dense", "fast"} or part == "inspected":
        if max_gap_s is not None and float(max_gap_s) > 2.5:
            return "l1_coarse"
        if fps is not None and 0.0 < float(fps) < 0.45:
            return "l1_coarse"
        return "l2_dense"
    if max_gap_s is not None:
        return "l2_dense" if float(max_gap_s) <= 2.0 else "l1_coarse"
    if fps is not None and float(fps) >= 0.8:
        return "l2_dense"
    return "l1_coarse"


def _window_bounds(obs: Mapping[str, Any]) -> tuple[float, float] | None:
    win = obs.get("window")
    if isinstance(win, Mapping) and win.get("t_start") is not None and win.get("t_end") is not None:
        return float(win["t_start"]), float(win["t_end"])
    params = obs.get("parameters")
    if isinstance(params, Mapping) and params.get("start_s") is not None and params.get("end_s") is not None:
        return float(params["start_s"]), float(params["end_s"])
    if obs.get("t_start") is not None and obs.get("t_end") is not None:
        return float(obs["t_start"]), float(obs["t_end"])
    return None


def supersedes_lower_density(
    higher: Mapping[str, Any],
    lower: Mapping[str, Any],
    *,
    min_overlap_s: float = 0.5,
) -> bool:
    """Return True when ``higher`` strictly outranks ``lower`` on overlapping time."""
    tier_h = str(higher.get("density_tier") or "") or classify_evidence_tier(
        tool=str(higher.get("tool") or ""),
        fps=higher.get("fps"),
        max_gap_s=higher.get("max_gap_s"),
        partition=str(higher.get("partition") or ""),
        layout=str(higher.get("layout") or ""),
        enhance=str(higher.get("enhance") or "none"),
        evidence_role=str(higher.get("evidence_role") or ""),
    )
    tier_l = str(lower.get("density_tier") or "") or classify_evidence_tier(
        tool=str(lower.get("tool") or ""),
        fps=lower.get("fps"),
        max_gap_s=lower.get("max_gap_s"),
        partition=str(lower.get("partition") or ""),
        layout=str(lower.get("layout") or ""),
        enhance=str(lower.get("enhance") or "none"),
        evidence_role=str(lower.get("evidence_role") or ""),
    )
    # 059 §3.3: Neural visual aid may never supersede dense native frames or ROI zoom
    if tier_h == "neural_visual_aid" and tier_l in {
        "l2_dense",
        "physical_visual_aid",
        "l3_zoom",
        "l4_measure",
    }:
        return False
    if TIER_RANK.get(tier_h, 0) <= TIER_RANK.get(tier_l, 0):  # type: ignore[arg-type]
        return False
    wh = _window_bounds(higher)
    wl = _window_bounds(lower)
    if wh is None or wl is None:
        return False
    overlap = min(wh[1], wl[1]) - max(wh[0], wl[0])
    if overlap <= 0.0:
        return False
    span_h = max(0.1, wh[1] - wh[0])
    return overlap >= min(min_overlap_s, 0.5 * span_h)


_COLLISION_ZH = (
    "交通事故", "车祸", "碰撞", "追尾", "刮蹭", "剐蹭", "侧翻", "翻车", "撞车",
    "撞击", "谁全责", "全责", "主责", "行车记录仪", "肇事", "两车相撞", "擦碰",
)
_COLLISION_EN = (
    "accident", "collision", "crash", "rear-end", "rear end", "sideswipe",
    "scrape", "rollover", "dashcam", "ego car", "liable", "liability", "fault",
    "hit each other", "struck",
)
_NON_TRAFFIC_SCENES = frozenset({
    "rail_transit", "indoor", "indoor_general", "medical", "subway", "station",
})
_SPORTS_ZH = ("记分牌", "比分", "球队", "投篮", "进球", "助攻", "传球", "比赛", "热身", "球衣", "获胜")
_SPORTS_EN = ("scoreboard", "score", "team", "jersey", "basketball", "soccer", "football", "goal", "shot", "winner", "game clock")


def is_traffic_collision_context(
    *,
    query: str = "",
    scene_domain: str = "",
    pack: str = "",
) -> bool:
    """True only when query/scene/pack genuinely concerns road-traffic collision analysis."""
    dom = str(scene_domain or "").strip().lower()
    if dom in _NON_TRAFFIC_SCENES:
        return False
    q = str(query or "").strip()
    ql = q.lower()
    if any(tok in q for tok in _COLLISION_ZH) or any(tok in ql for tok in _COLLISION_EN):
        return True
    pk = str(pack or "").strip().lower()
    if pk in {"traffic", "traffic_accident", "wrong_way", "road_debris"}:
        # Pure traffic-flow counting / signal optimization on overhead CCTV is NOT collision analysis
        flow_only = any(
            k in q or k in ql
            for k in ("车流", "信号优化", "配时", "排队长度", "拥堵瓶颈", "traffic flow", "signal timing", "queue length")
        )
        return not flow_only
    return False


_MEDICAL_ENDOSCOPY_ZH = (
    "内镜", "胃镜", "肠镜", "腹腔镜", "宫腔镜", "支气管镜", "黏膜", "息肉", "活检",
    "电凝", "止血钳", "止血夹", "切开刀", "剥离", "溃疡面", "内窥镜",
)
_MEDICAL_ENDOSCOPY_EN = (
    "endoscop", "esd", "emr", "mucosa", "mucosal", "submucosal", "hemosta",
    "gastroscop", "colonoscop", "laparoscop", "polypectomy", "biopsy", "electrocautery",
)


def is_sports_scoreboard_context(*, query: str = "", scene_domain: str = "") -> bool:
    """True only when query/scene genuinely asks about sports/scoreboard/game-clock text."""
    dom = str(scene_domain or "").strip().lower()
    if "sport" in dom:
        return True
    q = str(query or "").strip()
    ql = q.lower()
    return any(tok in q for tok in _SPORTS_ZH) or any(tok in ql for tok in _SPORTS_EN)


def is_medical_endoscopy_context(*, query: str = "", scene_domain: str = "") -> bool:
    """True only when query/scene genuinely concerns endoscopic/mucosal surgery footage."""
    dom = str(scene_domain or "").strip().lower()
    if dom in {"medical", "endoscopy", "medical_endoscopy"}:
        return True
    q = str(query or "").strip()
    ql = q.lower()
    return (
        any(tok in q for tok in _MEDICAL_ENDOSCOPY_ZH)
        or any(tok in ql for tok in _MEDICAL_ENDOSCOPY_EN)
        or "esd" in ql
    )


def visual_domain_hint(
    *,
    query: str = "",
    scene_domain: str = "",
    pack: str = "",
) -> str:
    """Resolve `eyes.describe` verification-card hint without nesting branches in runtime tools."""
    if is_traffic_collision_context(query=query, scene_domain=scene_domain, pack=pack):
        return "traffic_collision"
    if is_medical_endoscopy_context(query=query, scene_domain=scene_domain):
        return "medical_endoscopy"
    if is_sports_scoreboard_context(query=query, scene_domain=scene_domain):
        return "sports"
    return "generic"


__all__ = [
    "DEFAULT_EFFORT",
    "EFFORT_LEVELS",
    "TIER_RANK",
    "DurationBucket",
    "EffortLevel",
    "EffortProfile",
    "EvidenceDensityTier",
    "classify_evidence_tier",
    "compute_video_wall_budget_s",
    "duration_bucket_for",
    "is_medical_endoscopy_context",
    "is_sports_scoreboard_context",
    "is_traffic_collision_context",
    "legacy_preset_for_effort",
    "normalize_effort",
    "project_region_effort",
    "visual_domain_hint",
    "project_effort_profile",
    "resolve_effort",
    "supersedes_lower_density",
]
