"""`run_pipeline` 规划器（033 P8 · T083 · FR-005/007/008/009）。

把 A3（事件级全流程分析）从"档位分支"改成**工具调用前的规划**：先校验场景包、
能力、预算（套餐门禁）与任务关联，再给出可执行 `task_spec` 与启发式代价估算。
本模块只做**规划与拒绝理由**，不建任务、不入队、不调用模型（平台 API 仍是执行面）。

纪律：

- **不可执行就说清楚缺什么**：包不存在/外部包无实现/预算不足/监控包缺区域/
  模型或视觉未配置 → `capability_gap`（双语原因 + 可执行替代路径，宪法 IX）；
- **代价只是启发式**：8 帧/分钟、42 token/帧，按时长与预估帧数算，
  不是报价、不折算金额；`cost_estimate.is_estimate=True`；
- **任务关联只校验形状**：`task_id` 的归属/存在性要查库，本模块不碰 DB，
  在 reasons 里如实标注"由调用方校验"；
- **不静默降级**：任何降级/未校验项都写进 `reasons`，不藏在返回值里。
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from ...packs import loader as packs_loader
from ...packs.loader import PackError
from .gaps import CapabilityGap

#: 预算预设（与 `investigation-state@1` / task API 口径一致）。
PRESETS = ("fast", "standard", "thorough", "unlimited")

#: 场景包 `analysis_mode` → 平台任务 mode；不在表里的包不能走 run_pipeline。
PACK_TASK_MODES: dict[str, str] = {
    "collision": "analyze",
    "hazard": "analyze",
    "statistics": "statistics",
    "monitoring": "monitoring",
}

#: 需要额外参数的包（与 `_submit_task_core` 的 422 口径一致）。
PACK_REQUIRED_PARAMS: dict[str, tuple[str, ...]] = {
    "monitoring": ("zones",),
}

#: 估算口径（与 `loop/service.estimate` 对齐；这里显式写成常量便于测试与声明）。
PER_MINUTE_FRAMES = 8.0
TOKENS_PER_FRAME = 42
ESTIMATED_CALLS = 3

#: 任务 id 形状校验（真实存在性/归属由平台 DB 校验）。
TASK_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{2,79}$")

#: 问题长度上限（与聊天/任务 API 的 2000 字符口径一致）。
QUESTION_MAX_CHARS = 2000


def _reason(code: str, zh: str, en: str) -> dict[str, str]:
    return {"code": code, "zh": zh, "en": en}


def _gap(*, code: str, detail_zh: str, detail_en: str, missing_op: str = "",
         missing_port: str = "", missing_knowledge: str = "",
         alternatives: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """构造统一的能力缺口（复用 `loop.gaps.CapabilityGap` 的字段约定）。"""
    gap = CapabilityGap(
        reason_code=code,
        missing_op=missing_op,
        missing_port=missing_port,
        missing_knowledge=missing_knowledge,
        alternatives=list(alternatives or []),
        detail_zh=detail_zh,
        detail_en=detail_en,
    )
    return gap.to_dict()


def _refusal(gap: dict[str, Any], reasons: list[dict[str, str]]) -> dict[str, Any]:
    return {
        "ok": False,
        "capability_gap": gap,
        "reason_zh": gap.get("detail_zh", ""),
        "reason_en": gap.get("detail_en", ""),
        "cost_estimate": None,
        "cost_hint": None,
        "requires_confirmation": False,
        "reasons": reasons,
    }


def _video_info(video: Mapping[str, Any]) -> tuple[str, float, float]:
    video_id = str(video.get("id") or video.get("video_id") or "").strip()
    duration = float(video.get("duration_s") or 0.0)
    fps = float(video.get("fps") or 0.0)
    return video_id, duration, fps


def _resolve_preset(budget: Any) -> tuple[str | None, dict[str, Any] | None]:
    """从 budget（预设字符串 / estimate 的 budget dict / 完整预算 dict）提取 preset 与 dims。"""
    if budget is None:
        return "standard", None
    if isinstance(budget, str):
        return budget.strip().lower(), None
    if isinstance(budget, Mapping):
        # 兼容 service.estimate() 的返回：{"preset":..., "budget": {dims}}
        inner = budget.get("budget")
        if isinstance(inner, Mapping):
            dims = inner.get("dims", inner)
            return str(budget.get("preset") or inner.get("preset") or "standard").lower(), dict(dims)
        preset = str(budget.get("preset") or "standard").lower()
        dims = budget.get("dims")
        if isinstance(dims, Mapping):
            return preset, dict(dims)
        # {axis: {"total":...}} 形式
        if any(axis in budget for axis in ("tokens", "wall_s", "cpu_s", "frames")):
            return preset, dict(budget)
        return preset, None
    return None, None


def _dims_totals(dims: Mapping[str, Any] | None) -> dict[str, float] | None:
    if not isinstance(dims, Mapping):
        return None
    totals: dict[str, float] = {}
    for axis in ("tokens", "wall_s", "cpu_s", "frames"):
        item = dims.get(axis)
        if not isinstance(item, Mapping):
            return None
        value = item.get("total", item.get("used"))
        try:
            totals[axis] = float(value or 0.0)
        except (TypeError, ValueError):
            return None
    return totals


def _estimate(video: Mapping[str, Any], preset: str, settings: Any) -> dict[str, Any]:
    """启发式代价：估算帧数与 token，不折算金额。"""
    duration = float(video.get("duration_s") or 0.0)
    frames_needed = max(8.0, duration / 60.0 * PER_MINUTE_FRAMES)
    tokens_needed = frames_needed * TOKENS_PER_FRAME
    wall_needed = max(5.0, round(duration / 60.0 * 6.0, 1))
    from .service import budget_dims  # 局部导入：避免 loop 包内循环

    dims = budget_dims(settings, preset)
    return {
        "preset": preset,
        "duration_s": round(duration, 3),
        "required": {
            "frames": int(round(frames_needed)),
            "tokens": int(round(tokens_needed)),
            "wall_s": float(wall_needed),
            "calls": ESTIMATED_CALLS,
        },
        "available": {
            "frames": float((dims.get("frames") or {}).get("total") or 0.0),
            "tokens": float((dims.get("tokens") or {}).get("total") or 0.0),
            "wall_s": float((dims.get("wall_s") or {}).get("total") or 0.0),
        },
        "is_estimate": True,
        "basis_zh": (f"按时长 {duration:.1f}s 与预设 {preset} 的启发式估算"
                     f"（{PER_MINUTE_FRAMES:.0f} 帧/分钟、{TOKENS_PER_FRAME} token/帧）；"
                     "不是报价，也不折算金额。"),
        "basis_en": (f"heuristic estimate from a {duration:.1f}s duration and preset {preset} "
                     f"({PER_MINUTE_FRAMES:.0f} frames/min, {TOKENS_PER_FRAME} tokens/frame); "
                     "this is not a quote and no money amount is derived."),
    }


def _available_packs() -> list[str]:
    try:
        return packs_loader.available()
    except Exception:  # noqa: BLE001 - 目录读不到时如实给空清单，不编造
        return []


def plan_pipeline(*, video: Mapping[str, Any], pack: str, question: str,
                  budget: Any, settings: Any, task_id: str = "",
                  params: Mapping[str, Any] | None = None,
                  capabilities: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """规划一次 `run_pipeline` 工具调用（T083）。

    参数：

    - `video`：素材 dict（至少 `id`、`duration_s`；`fps` 可选）；
    - `pack`：场景包 id（内置包或已安装且有实现的包）；
    - `question`：要判断的问题（≤2000 字符，超出部分截断并声明）；
    - `budget`：预设字符串，或 `service.estimate()` 的 budget dict（含 dims totals）；
    - `settings`：平台配置（读取预算轴与开关；可为 None）；
    - `task_id`：可选，关联既有任务（**只校验形状，不查归属**）；
    - `params`：可选，包所需参数（monitoring 必须有 `zones`）；
    - `capabilities`：可选，调用方已知的模型/视觉能力声明
      （`{"model_configured": bool, "vision_ok": bool}`）；不传则如实标"未校验"。

    返回：可执行 → `{ok, task_spec, cost_estimate, cost_hint, requires_confirmation, reasons}`；
    不可执行 → `{ok: False, capability_gap, reason_zh/en, reasons}`。
    """
    reasons: list[dict[str, str]] = []
    question = str(question or "").strip()
    if not question:
        return _refusal(_gap(
            code="question_missing", missing_op="run_pipeline", missing_port="question",
            detail_zh="run_pipeline 需要明确的问题（要判断什么事件/什么时段）。",
            detail_en="run_pipeline needs a concrete question (which event, which time range).",
            alternatives=[
                {"action": "ask_user", "available": True,
                 "detail_zh": "先向用户确认要判断的事件与时段",
                 "detail_en": "ask the user for the event and time range first"},
                {"action": "observe_only", "available": True,
                 "detail_zh": "改为只观察（scan/focus），不做事件定性",
                 "detail_en": "switch to observation only (scan/focus) without event determination"},
            ]), reasons)
    if len(question) > QUESTION_MAX_CHARS:
        question = question[:QUESTION_MAX_CHARS]
        reasons.append(_reason("question_truncated",
                              f"问题超过 {QUESTION_MAX_CHARS} 字符，已截断。",
                              f"the question exceeded {QUESTION_MAX_CHARS} characters and was truncated."))

    if not isinstance(video, Mapping) or not video:
        return _refusal(_gap(
            code="video_missing", missing_op="run_pipeline", missing_port="video",
            detail_zh="缺少视频素材（video_id + duration_s），无法规划全流程分析。",
            detail_en="no video material (video_id + duration_s) was provided, so the pipeline cannot be planned.",
            alternatives=[{"action": "attach_video", "available": True,
                           "detail_zh": "先附上视频再提交", "detail_en": "attach a video first"},
                          {"action": "direct_answer", "available": True,
                           "detail_zh": "改为直接回答（不跑管线）",
                           "detail_en": "answer directly without the pipeline"}]), reasons)
    video_id, duration, fps = _video_info(video)
    if not video_id:
        return _refusal(_gap(
            code="video_id_missing", missing_op="run_pipeline", missing_port="video",
            detail_zh="视频缺少 id，无法把任务关联到素材。",
            detail_en="the video has no id, so the task cannot be linked to material.",
            alternatives=[{"action": "attach_video", "available": True,
                           "detail_zh": "重新附上带 id 的视频",
                           "detail_en": "attach the video with an id"}]), reasons)
    if duration <= 0:
        return _refusal(_gap(
            code="video_duration_unknown", missing_op="run_pipeline", missing_port="probe",
            detail_zh="视频时长未知，无法估算预算与任务范围。",
            detail_en="the video duration is unknown, so budget and scope cannot be estimated.",
            alternatives=[{"action": "probe_media", "available": True,
                           "detail_zh": "先探测时长/帧率再提交",
                           "detail_en": "probe duration/fps first"},
                          {"action": "observe_only", "available": True,
                           "detail_zh": "改为只观察，不跑全流程",
                           "detail_en": "switch to observation only"}]), reasons)

    # ---- 场景包 / 能力 ---------------------------------------------------
    pack_id = str(pack or "").strip().lower()
    if not pack_id:
        available = _available_packs()
        return _refusal(_gap(
            code="pack_missing", missing_op="run_pipeline", missing_port="scenario_pack",
            detail_zh=f"未指定场景包；内置可用：{', '.join(available) or '（无）'}。",
            detail_en=f"no scenario pack was specified; built-in packs: {', '.join(available) or '(none)'}.",
            alternatives=[{"action": "pick_pack", "available": bool(available),
                           "packs": available,
                           "detail_zh": "从内置包中选一个", "detail_en": "pick one of the built-in packs"},
                          {"action": "observe_only", "available": True,
                           "detail_zh": "改为只观察，不做事件定性",
                           "detail_en": "switch to observation only"}]), reasons)
    try:
        pack_obj = packs_loader.load_execution(pack_id)
    except PackError as exc:
        code = str(getattr(exc, "code", "") or "pack_unavailable")
        available = _available_packs()
        if code == "pack_not_found":
            gap = _gap(
                code="pack_not_found", missing_op="run_pipeline", missing_port="scenario_pack",
                detail_zh=f"场景包 {pack_id!r} 不存在；内置可用：{', '.join(available) or '（无）'}。",
                detail_en=f"scenario pack {pack_id!r} does not exist; built-in packs: {', '.join(available) or '(none)'}.",
                alternatives=[{"action": "pick_pack", "available": bool(available),
                               "packs": available,
                               "detail_zh": "改用内置包", "detail_en": "use a built-in pack"},
                              {"action": "observe_only", "available": True,
                               "detail_zh": "改为只观察，不跑管线",
                               "detail_en": "switch to observation only"}])
        elif code == "pack_no_implementation":
            gap = _gap(
                code="pack_no_implementation", missing_op="run_pipeline",
                missing_port="scenario_pack", missing_knowledge="",
                detail_zh=f"场景包 {pack_id!r} 只有声明、没有 Python 实现，不能执行全流程。",
                detail_en=f"scenario pack {pack_id!r} is declarative only and has no Python implementation.",
                alternatives=[{"action": "install_implementation", "available": False,
                               "detail_zh": "由部署方把实现装进镜像（当前未接入）",
                               "detail_en": "deploy the implementation into the image (not wired yet)"},
                              {"action": "observe_only", "available": True,
                               "detail_zh": "改为只观察，不跑管线",
                               "detail_en": "switch to observation only"}])
        else:
            gap = _gap(
                code="pack_unavailable", missing_op="run_pipeline", missing_port="scenario_pack",
                detail_zh=f"场景包 {pack_id!r} 加载失败：{exc}",
                detail_en=f"scenario pack {pack_id!r} failed to load: {exc}",
                alternatives=[{"action": "observe_only", "available": True,
                               "detail_zh": "改为只观察，不跑管线",
                               "detail_en": "switch to observation only"}])
        return _refusal(gap, reasons)

    analysis_mode = str(getattr(pack_obj, "analysis_mode", "") or "")
    mode = PACK_TASK_MODES.get(analysis_mode)
    if mode is None:
        return _refusal(_gap(
            code="pack_not_pipeline", missing_op="run_pipeline", missing_port="scenario_pack",
            detail_zh=f"场景包 {pack_id!r} 的 analysis_mode={analysis_mode!r} 不走 run_pipeline"
                      "（film 走叙事索引入口，superpod 走并行分析入口）。",
            detail_en=f"scenario pack {pack_id!r} has analysis_mode={analysis_mode!r}, which is not a "
                      "run_pipeline target (film uses the narrative index; superpod uses parallel analysis).",
            alternatives=[{"action": "use_dedicated_entry", "available": True,
                           "detail_zh": "改走该能力自己的入口", "detail_en": "use that capability's own entry"},
                          {"action": "observe_only", "available": True,
                           "detail_zh": "改为只观察", "detail_en": "switch to observation only"}]), reasons)

    if params is not None and not isinstance(params, Mapping):
        return _refusal(_gap(
            code="params_invalid", missing_op="run_pipeline", missing_port="task_params",
            detail_zh="params 必须是对象（键 → 值），例如 monitoring 包的 zones 列表。",
            detail_en="params must be a mapping (key -> value), e.g. the zones list for monitoring packs.",
            alternatives=[{"action": "fix_params", "available": True,
                           "detail_zh": "按包要求修正参数后重试",
                           "detail_en": "fix the parameters as required by the pack and retry"}]), reasons)
    params = dict(params or {})
    required_params = PACK_REQUIRED_PARAMS.get(analysis_mode, ())
    missing_params = [key for key in required_params if not params.get(key)]
    if not missing_params and analysis_mode == "monitoring":
        zones = params.get("zones")
        zones_ok = (isinstance(zones, list) and bool(zones)
                    and all(isinstance(zone, Mapping)
                            and isinstance(zone.get("polygon"), list)
                            and len(zone.get("polygon") or []) >= 3 for zone in zones))
        if not zones_ok:
            return _refusal(_gap(
                code="params_invalid", missing_op="run_pipeline", missing_port="task_params",
                detail_zh="zones 格式非法：需要 [{polygon: [[x,y], ...]}], 且 polygon ≥3 个顶点。",
                detail_en="zones are malformed: expected [{polygon: [[x,y], ...]}] with >=3 vertices per polygon.",
                alternatives=[{"action": "ask_user_for_zones", "available": True,
                               "detail_zh": "向用户索取区域多边形（≥3 顶点）",
                               "detail_en": "ask the user for zone polygons (>=3 vertices)"},
                              {"action": "observe_only", "available": True,
                               "detail_zh": "改为只观察，不做区域判定",
                               "detail_en": "switch to observation only without zone adjudication"}]), reasons)
    if missing_params:
        return _refusal(_gap(
            code="params_missing", missing_op="run_pipeline", missing_port="task_params",
            detail_zh=f"包 {pack_id!r}（{analysis_mode}）缺少参数：{', '.join(missing_params)}；"
                      "监测任务必须提供区域定义，不得静默用默认区域。",
            detail_en=f"pack {pack_id!r} ({analysis_mode}) is missing parameters: "
                      f"{', '.join(missing_params)}; monitoring tasks require explicit zones and "
                      "must not silently fall back to defaults.",
            alternatives=[{"action": "ask_user_for_zones", "available": True,
                           "detail_zh": "向用户索取区域多边形（≥3 顶点）",
                           "detail_en": "ask the user for zone polygons (>=3 vertices)"},
                          {"action": "observe_only", "available": True,
                           "detail_zh": "改为只观察，不做区域判定",
                           "detail_en": "switch to observation only without zone adjudication"}]), reasons)

    # ---- 任务关联（只校验形状） ------------------------------------------
    existing_task = str(task_id or "").strip() or str(video.get("task_id") or "").strip()
    video_task = str(video.get("task_id") or "").strip()
    if task_id and video_task and str(task_id).strip() != video_task:
        return _refusal(_gap(
            code="task_video_mismatch", missing_op="run_pipeline", missing_port="task_link",
            detail_zh="提供的 task_id 与视频上挂的任务不一致，拒绝把两段素材混在一个任务里。",
            detail_en="the provided task_id does not match the task attached to the video; refusing "
                      "to mix two materials in one task.",
            alternatives=[{"action": "pick_one", "available": True,
                           "detail_zh": "只保留一个任务关联（重开任务或复用视频上的任务）",
                           "detail_en": "keep exactly one task link (start a new task or reuse the video's task)"}]), reasons)
    if existing_task and not TASK_ID_RE.match(existing_task):
        return _refusal(_gap(
            code="task_id_invalid", missing_op="run_pipeline", missing_port="task_link",
            detail_zh=f"task_id 形状非法：{existing_task!r}。",
            detail_en=f"task_id has an invalid shape: {existing_task!r}.",
            alternatives=[{"action": "omit_task_id", "available": True,
                           "detail_zh": "去掉 task_id，按新任务规划",
                           "detail_en": "drop task_id and plan a new task"}]), reasons)
    if existing_task:
        reasons.append(_reason(
            "task_association_unverified",
            f"将关联既有任务 {existing_task}；其存在性与租户归属由平台在提交时校验（本模块不查 DB）。",
            f"will attach to existing task {existing_task}; its existence and tenant ownership are "
            "verified by the platform at submission time (this module does not query the DB)."))

    # ---- 预算（套餐门禁） ------------------------------------------------
    preset, dims = _resolve_preset(budget)
    if preset is None or preset not in PRESETS:
        return _refusal(_gap(
            code="preset_invalid", missing_op="run_pipeline", missing_port="budget",
            detail_zh=f"预算预设非法：{budget!r}；只支持 {', '.join(PRESETS)}。",
            detail_en=f"invalid budget preset: {budget!r}; supported: {', '.join(PRESETS)}.",
            alternatives=[{"action": "pick_preset", "available": True, "presets": list(PRESETS),
                           "detail_zh": "从 fast/standard/thorough/unlimited 中选一个",
                           "detail_en": "pick fast/standard/thorough/unlimited"}]), reasons)
    totals = _dims_totals(dims)
    if totals is None:
        if dims is not None:
            return _refusal(_gap(
                code="budget_malformed", missing_op="run_pipeline", missing_port="budget",
                detail_zh="预算结构不完整：dims 必须同时给出 tokens/wall_s/cpu_s/frames 的 total；"
                          "不完整的预算不得静默替换成默认值。",
                detail_en="malformed budget: dims must provide total for tokens/wall_s/cpu_s/frames; "
                          "an incomplete budget must not be silently replaced with defaults.",
                alternatives=[{"action": "pass_preset", "available": True,
                               "detail_zh": "直接传预设名（fast/standard/thorough/unlimited）",
                               "detail_en": "pass a preset name instead"},
                              {"action": "use_estimate", "available": True,
                               "detail_zh": "用 service.estimate() 的 budget 字段",
                               "detail_en": "use the budget field from service.estimate()"}]), reasons)
        from .service import budget_dims  # 局部导入：避免 loop 包内循环

        if budget is None:
            reasons.append(_reason("budget_defaulted",
                                   "未提供预算，按 standard 预设估算并需确认。",
                                   "no budget was provided; estimating with the standard preset, "
                                   "which requires confirmation."))
        totals = {axis: float((item or {}).get("total") or 0.0)
                  for axis, item in budget_dims(settings, preset).items()}
    estimate = _estimate(video, preset, settings)
    estimate["available"] = {axis: round(float(totals[axis]), 6)
                             for axis in ("frames", "tokens", "wall_s")}
    required = estimate["required"]
    if preset != "unlimited":
        insufficient: list[str] = []
        if totals["frames"] <= 0:
            insufficient.append("frames")
        elif required["frames"] > totals["frames"] + 1e-9:
            insufficient.append(f"frames({required['frames']}>{totals['frames']:.0f})")
        if totals["tokens"] <= 0:
            insufficient.append("tokens")
        elif required["tokens"] > totals["tokens"] + 1e-9:
            insufficient.append(f"tokens({required['tokens']}>{totals['tokens']:.0f})")
        if totals["wall_s"] > 0 and required["wall_s"] > totals["wall_s"] + 1e-9:
            insufficient.append(f"wall_s({required['wall_s']}>{totals['wall_s']:.0f})")
        if insufficient:
            return _refusal(_gap(
                code="budget_insufficient", missing_op="run_pipeline", missing_port="budget",
                detail_zh="预算不足以跑这次全流程分析：" + "；".join(insufficient)
                          + f"（预设 {preset}）。缺的额度可以调高预设/缩小范围，或改为只观察。",
                detail_en="the budget is insufficient for this pipeline run: " + "; ".join(insufficient)
                          + f" (preset {preset}). Raise the preset, narrow the scope, or observe only.",
                alternatives=[
                    {"action": "raise_preset", "available": True,
                     "detail_zh": "调到更高的预算预设后重试",
                     "detail_en": "retry with a higher budget preset"},
                    {"action": "narrow_scope", "available": True,
                     "detail_zh": "缩小问题/时段范围后重试",
                     "detail_en": "narrow the question/time range and retry"},
                    {"action": "observe_only", "available": True,
                     "detail_zh": "改为只观察（零 token 扫描），不做事件定性",
                     "detail_en": "switch to observation-only (zero-token scan) without event determination"},
                ]), reasons)

    # ---- 能力声明（可选） ------------------------------------------------
    caps = dict(capabilities or {})
    if getattr(settings, "investigation_enabled", True) is False:
        return _refusal(_gap(
            code="investigation_disabled", missing_op="run_pipeline", missing_port="agent.investigation.loop",
            detail_zh="勘查能力未开启（PANOPTES_INVESTIGATION_ENABLED=false）。",
            detail_en="investigation is disabled (PANOPTES_INVESTIGATION_ENABLED=false).",
            alternatives=[{"action": "observe_only", "available": True,
                           "detail_zh": "改用只观察路径", "detail_en": "use observation only"}]), reasons)
    if caps:
        if not caps.get("model_configured", True):
            return _refusal(_gap(
                code="model_not_configured", missing_op="run_pipeline", missing_port="model",
                detail_zh="没有配置可用的模型档案，事件级分析无法执行。",
                detail_en="no usable model profile is configured, so event-level analysis cannot run.",
                alternatives=[{"action": "configure_model", "available": True,
                               "detail_zh": "先配置模型档案并做带图测试",
                               "detail_en": "configure a model profile and pass the image test"},
                              {"action": "observe_only", "available": True,
                               "detail_zh": "改为只观察（零 token）",
                               "detail_en": "switch to observation only (zero token)"}]), reasons)
        if mode == "analyze" and not caps.get("vision_ok", True):
            return _refusal(_gap(
                code="model_not_verified", missing_op="run_pipeline", missing_port="vision",
                detail_zh="模型未通过带图测试，不能进入事件级全流程分析。",
                detail_en="the model has not passed the image test, so event-level analysis cannot run.",
                alternatives=[{"action": "verify_vision", "available": True,
                               "detail_zh": "先跑模型的带图连通性测试",
                               "detail_en": "run the model's image connectivity test"},
                              {"action": "scan_only", "available": True,
                               "detail_zh": "改为扫描分析（零 token）",
                               "detail_en": "fall back to a zero-token scan"}]), reasons)
    else:
        reasons.append(_reason(
            "capabilities_unverified",
            "调用方未提供模型/视觉能力声明；提交前必须由平台校验（本模块不查模型配置）。",
            "the caller did not provide model/vision capability declarations; the platform must "
            "verify them before submission (this module does not read model config)."))

    # ---- 可执行：task_spec + 代价 + 确认 ----------------------------------
    task_spec: dict[str, Any] = {
        "video_id": video_id,
        "mode": mode,
        "pack": pack_id,
        "pack_version": str(getattr(pack_obj, "version", "") or ""),
        "pack_name_zh": str(getattr(pack_obj, "name_zh", "") or ""),
        "pack_name_en": str(getattr(pack_obj, "name_en", "") or ""),
        "analysis_mode": analysis_mode,
        "concern": question,
        "strictness": "normal",
        "lang": str(getattr(settings, "default_lang", "zh") or "zh"),
        "preset": preset,
        "budget_totals": {axis: round(float(value), 6) for axis, value in totals.items()},
        "params": params,
        "task_id": existing_task,
        "association": "attach_existing" if existing_task else "new",
        "requires_acknowledgement": preset == "unlimited",
        "video": {"duration_s": round(duration, 6), "fps": round(fps, 6)},
    }
    requires_confirmation = True  # A3 是计费执行：任何一次 run_pipeline 都需用户确认计划
    confirmation_reasons: list[dict[str, str]] = [
        _reason("pipeline_billable",
                "A3 全流程分析会计费，必须先确认计划再执行。",
                "the A3 pipeline is billable, so the plan must be confirmed before execution."),
    ]
    if preset == "unlimited":
        confirmation_reasons.append(_reason(
            "unlimited_requires_ack",
            "选择‘不限’前必须展示预估并留下知情确认（ack_estimate）。",
            "before choosing 'unlimited', show the estimate and record explicit acknowledgement "
            "(ack_estimate)."))
    reasons.extend(confirmation_reasons)
    reasons.append(_reason(
        "cost_is_estimate",
        "代价是按时长/预设的启发式估算，不是报价；实际以任务账单为准。",
        "the cost is a heuristic estimate from duration/preset, not a quote; the task ledger is authoritative."))
    if existing_task:
        task_spec["requires_confirmation"] = requires_confirmation

    return {
        "ok": True,
        "task_spec": task_spec,
        "cost_estimate": estimate,
        "cost_hint": estimate,
        "requires_confirmation": requires_confirmation,
        "confirmation_reasons": confirmation_reasons,
        "reasons": reasons,
    }


__all__ = [
    "ESTIMATED_CALLS",
    "PACK_REQUIRED_PARAMS",
    "PACK_TASK_MODES",
    "PER_MINUTE_FRAMES",
    "PRESETS",
    "QUESTION_MAX_CHARS",
    "TOKENS_PER_FRAME",
    "plan_pipeline",
]
