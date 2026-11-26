"""内置 Recipe 声明。

`traffic.deep_anomaly.v1` 是 Traffic 包的 certified 路径骨架：步骤顺序与既有 P0–P6
一致（L0 免费信号 → 候选 → 模型复核 → 测量 → 证据 → 报告），但具体 handler 在
US3 里桥接既有管线。当前阶段允许“声明完整、执行器可用”，不允许把 dry-run 说成
真实分析。
"""

from __future__ import annotations

from .schema import FailurePolicy, IOSpec, LocalizedText, RecipeBudgets, RecipeSpec, RecipeStep

_REGISTRY: dict[str, RecipeSpec] = {}


def register(recipe: RecipeSpec) -> RecipeSpec:
    _REGISTRY[recipe.recipe_id] = recipe
    return recipe


def available() -> list[str]:
    return sorted(_REGISTRY)


def load(recipe_id: str) -> RecipeSpec:
    if recipe_id not in _REGISTRY:
        raise KeyError(recipe_id)
    return _REGISTRY[recipe_id]


def recipes_for(pack_id: str) -> list[RecipeSpec]:
    return [r for r in _REGISTRY.values() if r.pack_id == pack_id]


def all_recipes() -> list[RecipeSpec]:
    return list(_REGISTRY.values())


def _retry(max_retries: int = 1) -> FailurePolicy:
    return FailurePolicy(action="retry", max_retries=max_retries)


DEEP_ANOMALY = register(RecipeSpec(
    recipe_id="traffic.deep_anomaly.v1",
    version="1.0.0",
    pack_id="traffic",
    display_name=LocalizedText(
        zh="交通深度异常分析 v1", en="Traffic deep anomaly analysis v1"),
    inputs=[
        IOSpec(name="video_id", type="string", required=True),
        IOSpec(name="concern", type="string", required=False, default=""),
        IOSpec(name="time_range", type="object", required=False, default={}),
    ],
    outputs=[
        IOSpec(name="report", type="report", required=True),
        IOSpec(name="observations", type="array", required=True),
        IOSpec(name="claims", type="array", required=True),
    ],
    steps=[
        RecipeStep(
            id="l0", use="signal.free.l0", checkpoint=True,
            params={"full_coverage": True},
            on_failure=FailurePolicy(action="stop", label=LocalizedText(
                zh="免费信号是定性前置，失败不得继续模型调用",
                en="Free signals are a prerequisite; do not continue to model calls on failure")),
        ),
        RecipeStep(
            id="detect", use="detector.candidates", needs=["l0"],
            params={"max_candidates": 6}, on_failure=_retry(1),
        ),
        RecipeStep(
            id="review", use="vlm.review", needs=["detect"], when="has_candidates",
            params={"require_structured": True}, on_failure=_retry(1),
        ),
        RecipeStep(
            id="measure", use="cv.measure", needs=["review"],
            params={"gap_zero_tol_px": 2.0}, on_failure=FailurePolicy(action="degrade"),
        ),
        RecipeStep(
            id="evidence", use="evidence.bind", needs=["measure"], checkpoint=True,
            on_failure=FailurePolicy(action="stop"),
        ),
        RecipeStep(
            id="report", use="report.compose", needs=["evidence"],
            on_failure=FailurePolicy(action="degrade"),
        ),
    ],
    budgets=RecipeBudgets(max_cost_usd=1.0, max_wall_s=600.0, max_frames=200, max_calls=40),
    checkpoints=["after:l0", "after:evidence"],
    on_failure={"detect": _retry(1)},
    maturity="assisted",
    compatible_pack_versions="^1.0.0",
))

MULTI_VIDEO = register(RecipeSpec(
    recipe_id="investigation.multi_video.v1",
    version="1.0.0",
    pack_id="traffic",
    display_name=LocalizedText(
        zh="多视频时间线调查 v1", en="Multi-video timeline investigation v1"),
    inputs=[
        IOSpec(name="video_ids", type="array", required=True),
        IOSpec(name="time_range", type="object", required=False, default={}),
    ],
    outputs=[
        IOSpec(name="dossier", type="dossier", required=True),
        IOSpec(name="timeline", type="array", required=True),
    ],
    steps=[
        RecipeStep(id="align", use="timeline.align", checkpoint=True,
                   on_failure=FailurePolicy(action="degrade")),
        RecipeStep(id="search", use="retrieval.search", needs=["align"],
                   params={"top_k": 30}),
        RecipeStep(id="analyze", use="analysis.deep", needs=["search"],
                   params={"max_clips": 4}),
        RecipeStep(id="link", use="investigation.link", needs=["analyze"]),
        RecipeStep(id="dossier", use="dossier.compose", needs=["link"]),
    ],
    budgets=RecipeBudgets(max_cost_usd=3.0, max_wall_s=1200.0, max_frames=400, max_calls=80),
    checkpoints=["after:align"],
    on_failure={"analyze": FailurePolicy(action="degrade")},
    maturity="draft",
))

WATER_LEVEL = register(RecipeSpec(
    recipe_id="water_level.probe.v1",
    version="0.1.0",
    pack_id="water_level",
    display_name=LocalizedText(zh="水位观察 v0.1", en="Water-level probe v0.1"),
    inputs=[
        IOSpec(name="video_id", type="string", required=True),
        IOSpec(name="time_range", type="object", required=False, default={}),
    ],
    outputs=[
        IOSpec(name="measurement", type="object", required=True),
        IOSpec(name="claims", type="array", required=True),
    ],
    steps=[
        RecipeStep(id="probe", use="vlm.review", checkpoint=True,
                   on_failure=FailurePolicy(action="stop")),
        RecipeStep(id="measure", use="cv.measure", needs=["probe"]),
        RecipeStep(id="report", use="report.compose", needs=["measure"]),
    ],
    budgets=RecipeBudgets(max_cost_usd=1.0, max_wall_s=600.0, max_frames=120, max_calls=30),
    checkpoints=["after:probe"],
    on_failure={"compare": FailurePolicy(action="degrade")},
    maturity="draft",
))

FLOW_STATS_LEDGER = register(RecipeSpec(
    recipe_id="flow_stats.ledger.v1",
    version="1.0.0",
    pack_id="flow_stats",
    display_name=LocalizedText(zh="交通流统计台账 v1", en="Traffic flow stats ledger v1"),
    inputs=[
        IOSpec(name="video_id", type="string", required=True),
        IOSpec(name="lang", type="string", required=False, default="zh"),
    ],
    outputs=[
        IOSpec(name="ledger", type="object", required=True),
        IOSpec(name="report", type="report", required=True),
        IOSpec(name="annotated_video", type="video", required=True),
    ],
    steps=[
        RecipeStep(id="submit", use="stats.submit", checkpoint=True,
                   on_failure=FailurePolicy(action="stop", label=LocalizedText(
                       zh="统计任务无法提交：缺视频或统计包不可用",
                       en="Cannot submit stats task: missing video or pack unavailable")),
        ),
        RecipeStep(id="await", use="stats.await", needs=["submit"],
                   on_failure=_retry(1)),
        RecipeStep(id="answer", use="stats.answer", needs=["await"],
                   params={"cite_ledger": True}),
    ],
    budgets=RecipeBudgets(max_cost_usd=0.0, max_wall_s=3600.0, max_frames=40000, max_calls=1),
    checkpoints=["after:submit"],
    on_failure={"await": FailurePolicy(action="degrade")},
    maturity="draft",
))

SUPERPOD_SCAN = register(RecipeSpec(
    recipe_id="superpod.scan.v1",
    version="1.0.0",
    pack_id="generic",
    display_name=LocalizedText(
        zh="视频/大图并行分析 v1", en="Video/raster parallel analysis v1"),
    inputs=[
        IOSpec(name="video_id", type="string", required=True),
        IOSpec(name="question", type="string", required=False, default=""),
        IOSpec(name="granularity", type="string", required=False, default="segment"),
        IOSpec(name="lang", type="string", required=False, default="zh"),
    ],
    outputs=[
        IOSpec(name="coverage", type="object", required=True),
        IOSpec(name="claims", type="array", required=True),
        IOSpec(name="summary", type="object", required=True),
    ],
    steps=[
        RecipeStep(id="submit", use="superpod.submit", checkpoint=True,
                   on_failure=FailurePolicy(action="stop", label=LocalizedText(
                       zh="并行分析无法提交：缺视频或 superpod 未启用",
                       en="Cannot submit superpod run: missing video or superpod disabled")),
        ),
        RecipeStep(id="l0", use="superpod.l0_scan", needs=["submit"],
                   params={"full_coverage": True},
                   on_failure=FailurePolicy(action="stop", label=LocalizedText(
                       zh="L0 覆盖失败，不得跳到模型结论",
                       en="L0 coverage failed; do not jump to model conclusions"))),
        RecipeStep(id="scan", use="superpod.segment_scan", needs=["l0"],
                   params={"fps": 1, "max_frames": 30}, on_failure=_retry(1)),
        RecipeStep(id="focus", use="superpod.window_focus", needs=["scan"],
                   when="has_candidates", params={"frames_per_call": 12},
                   on_failure=FailurePolicy(action="degrade")),
        RecipeStep(id="verify", use="superpod.frame_verify", needs=["focus"],
                   when="frame_requested", params={"require_roi": True},
                   on_failure=FailurePolicy(action="degrade")),
        RecipeStep(id="merge", use="superpod.merge", needs=["scan", "focus"],
                   checkpoint=True, on_failure=FailurePolicy(action="stop")),
        RecipeStep(id="report", use="superpod.summary", needs=["merge"],
                   on_failure=FailurePolicy(action="degrade")),
    ],
    budgets=RecipeBudgets(max_cost_usd=2.0, max_wall_s=1800.0, max_frames=600, max_calls=240),
    checkpoints=["after:submit", "after:merge"],
    on_failure={"focus": FailurePolicy(action="degrade")},
    maturity="draft",
))

ZONE_WATCH = register(RecipeSpec(
    recipe_id="zone_intrusion.watch.v1",
    version="1.0.0",
    pack_id="zone_intrusion",
    display_name=LocalizedText(zh="区域闯入监测 v1", en="Zone intrusion watch v1"),
    inputs=[
        IOSpec(name="video_id", type="string", required=True),
        # zones：区域多边形（1280×720 标准系）；缺省用包默认示例区域并如实声明
        IOSpec(name="zones", type="array", required=False),
        IOSpec(name="lang", type="string", required=False, default="zh"),
    ],
    outputs=[
        IOSpec(name="events", type="object", required=True),
        IOSpec(name="report", type="report", required=True),
        IOSpec(name="annotated_video", type="video", required=True),
    ],
    steps=[
        RecipeStep(id="submit", use="zone.submit", checkpoint=True,
                   on_failure=FailurePolicy(action="stop", label=LocalizedText(
                       zh="监测任务无法提交：缺视频、缺区域定义或监测包不可用",
                       en="Cannot submit monitoring task: missing video, zone definition, or pack unavailable")),
        ),
        RecipeStep(id="await", use="zone.await", needs=["submit"],
                   on_failure=_retry(1)),
        RecipeStep(id="answer", use="zone.answer", needs=["await"],
                   params={"cite_events": True}),
    ],
    budgets=RecipeBudgets(max_cost_usd=0.0, max_wall_s=3600.0, max_frames=40000, max_calls=3),
    checkpoints=["after:submit"],
    on_failure={"await": FailurePolicy(action="degrade")},
    maturity="draft",
))
