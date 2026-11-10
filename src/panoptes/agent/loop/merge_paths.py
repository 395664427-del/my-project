"""A0/A1/A2 合并路径（033 P8 · T084 · S3 影子实现，**未接分发**）。

S3 的目标是把"澄清 / 检索 / 观察"从三个档位分支合并成**一个入口**：

- 澄清 = **缺槽位**（不再是一类"意图"）；
- 检索 = **工具**（`skim`/`catalog` 之类，能答就不看画面）；
- 观察 = **工具子集**（`scan/focus/...`，只看证据、不做事件定性）。

本模块只实现这个入口的**纯函数版本**，不接 `core.handle_turn`/`agent_api`（写作用域外）；
调用方可以拿它与旧路径做影子对比（T082/T086）。为了可审计，规则只读四类输入：
本轮问题、调用方声明的槽位/能力、是否有既有产物、显式请求；不读"问题类型→档位"表。

**缺能力不硬选**：没有模型/索引/视觉时给出降级原因并回退到可用路径；
既不能检索也不能看画面时只做直接回答，并把"没看"如实写进 reasons。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from ..tools import PRIMITIVES

#: 三个合并路径（对外字段值）。
PATHS = ("direct", "retrieval", "observe")

#: 显式路径请求的别名（前端历史叫法）。
PATH_ALIASES: dict[str, str] = {
    "direct": "direct", "answer": "direct", "chat": "direct",
    "retrieval": "retrieval", "search": "retrieval", "a1": "retrieval",
    "observe": "observe", "vision": "observe", "a2": "observe",
}

#: 槽位顺序（澄清清单按此排序，保证确定性）。
SLOT_ORDER = ("video_id", "task_id", "time_range", "target", "scope", "question")

SLOT_LABELS: dict[str, tuple[str, str]] = {
    "video_id": ("视频", "video"),
    "task_id": ("任务/产物", "task/artifact"),
    "time_range": ("时间段", "time range"),
    "target": ("检查目标", "target"),
    "scope": ("范围", "scope"),
    "question": ("要回答的问题", "question"),
}

#: 检索类问题的信号词（S3 影子规则；接线前要过影子对比，不直接上线）。
RETRIEVAL_TERMS = (
    "找", "搜", "检索", "查找", "查一下", "之前", "上次", "历史", "报告", "记录",
    "库里", "已有", "哪些视频", "回顾", "find", "search", "previous", "report",
)

#: 元数据问题：只读字段，不需要看画面。
METADATA_TERMS = (
    "时长", "多长", "分辨率", "帧率", "fps", "大小", "多大", "格式", "码率",
    "duration", "resolution", "file size", "bitrate",
)

#: 提到"要看画面/看视频"的词。
VIDEO_TERMS = (
    "视频", "画面", "这段", "片段", "帧", "摄像头", "录像", "clip", "video", "frame",
)

#: 观察路径的可用工具子集（按 PRIMITIVES 顺序过滤，保证确定性）。
OBSERVE_OPS_BASE = ("scan",)
OBSERVE_OPS_VISION = ("scan", "focus", "revisit")
OBSERVE_OPS_DETECTOR = ("scan", "track", "measure")
OBSERVE_OPS_OCR = ("scan", "read_text")
RETRIEVAL_OPS_INDEX = ("skim",)
RETRIEVAL_OPS_ARTIFACT = ("catalog",)


def _reason(code: str, zh: str, en: str) -> dict[str, str]:
    return {"code": code, "zh": zh, "en": en}


def _ordered_ops(wanted: Sequence[str]) -> list[str]:
    """按原语枚举顺序输出，非法名字直接拒绝（单一真相源）。"""
    chosen = set(wanted)
    unknown = sorted(chosen - set(PRIMITIVES))
    if unknown:
        raise ValueError(f"未知原语：{unknown}")
    return [op for op in PRIMITIVES if op in chosen]


def _flag(context: Mapping[str, Any], *keys: str, default: bool = False) -> bool:
    for key in keys:
        if key in context:
            return bool(context.get(key))
    return default


def _slot_value(context: Mapping[str, Any], name: str) -> Any:
    slots = context.get("slots") if isinstance(context.get("slots"), Mapping) else {}
    if name in slots:
        return slots.get(name)
    if name == "video_id":
        video = context.get("video")
        if isinstance(video, Mapping) and (video.get("id") or video.get("video_id")):
            return video.get("id") or video.get("video_id")
        ids = context.get("video_ids") or ()
        return ids[0] if isinstance(ids, (list, tuple)) and len(ids) == 1 else ""
    if name == "task_id":
        return context.get("task_id") or ""
    if name == "time_range":
        return context.get("time_range") or ""
    if name == "target":
        return context.get("target") or ""
    if name == "scope":
        return context.get("scope") or ""
    if name == "question":
        return context.get("question") or ""
    return slots.get(name)


def _resolve_ops(path: str, context: Mapping[str, Any]) -> list[str]:
    has_index = _flag(context, "has_index", "index_ready")
    has_artifacts = bool(context.get("task_id")) or _flag(context, "has_artifacts")
    has_vision = _flag(context, "has_vision", "vision_ok")
    has_detector = _flag(context, "has_detector")
    has_ocr = _flag(context, "has_ocr")
    if path == "retrieval":
        wanted: list[str] = []
        if has_index:
            wanted.extend(RETRIEVAL_OPS_INDEX)
        if has_artifacts:
            wanted.extend(RETRIEVAL_OPS_ARTIFACT)
        return _ordered_ops(wanted)
    if path == "observe":
        wanted = list(OBSERVE_OPS_VISION if has_vision else OBSERVE_OPS_BASE)
        if has_detector:
            wanted.extend(OBSERVE_OPS_DETECTOR)
        if has_ocr:
            wanted.extend(OBSERVE_OPS_OCR)
        return _ordered_ops(wanted)
    return []


def _clarifying_slots(context: Mapping[str, Any], question: str) -> list[str]:
    missing: set[str] = set()
    if not question:
        missing.add("question")
    declared = context.get("slots")
    if isinstance(declared, Mapping):
        for name, value in declared.items():
            if value in (None, "", [], {}, ()):
                missing.add(str(name))
    required = context.get("required_slots") or ()
    if isinstance(required, (list, tuple)):
        for name in required:
            if not _slot_value(context, str(name)):
                missing.add(str(name))
    # 隐式缺槽：问题明确在说画面/视频，但既没有视频也没有既有产物。
    # 检索类问题例外：跨库检索不需要"某个视频"，只要求索引/产物可用。
    lowered = str(question).lower()
    asks_visual = any(term in lowered for term in VIDEO_TERMS)
    retrieval_hint = any(term in lowered for term in RETRIEVAL_TERMS)
    if (asks_visual and not retrieval_hint
            and not _slot_value(context, "video_id") and not _slot_value(context, "task_id")):
        missing.add("video_id")
    ordered = [name for name in SLOT_ORDER if name in missing]
    ordered.extend(sorted(missing - set(SLOT_ORDER)))
    return ordered


def _has_video(context: Mapping[str, Any]) -> bool:
    video = context.get("video")
    if isinstance(video, Mapping) and (video.get("id") or video.get("video_id")):
        return True
    ids = context.get("video_ids") or ()
    return isinstance(ids, (list, tuple)) and bool(ids)


def merged_path(question: str, context: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """把 A0/A1/A2 合并成一个路径判定（纯函数，未接分发）。

    输入：

    - `question`：本轮问题原文；
    - `context`：只读四类事实——
      * 素材/产物：`video`、`video_ids`、`task_id`、`time_range`、`target`、`scope`；
      * 槽位：`slots`（键→值，空值即缺）、`required_slots`（必须有的槽名）；
      * 能力声明：`has_model`/`model_configured`、`has_vision`/`vision_ok`、
        `has_index`/`index_status=="ready"`、`has_artifacts`、`has_detector`、`has_ocr`；
      * 显式请求：`requested_path`（direct/retrieval/observe；别名见 `PATH_ALIASES`）。

    输出：`{path, reasons, ops, clarifying_slots, requires_clarification, degraded, ...}`。
    缺槽 → `direct` + `clarifying_slots`；需要检索且索引/产物可用 → `retrieval`；
    需要看画面且视觉可用 → `observe`。缺能力时给降级原因并回退，不硬选不可用路径。
    """
    context = dict(context or {})
    question = str(question or "").strip()
    reasons: list[dict[str, str]] = []
    degradation: dict[str, str] | None = None

    slots = {name: _slot_value(context, name) for name in SLOT_ORDER}
    if question:
        slots["question"] = question
    clarifying_slots = _clarifying_slots(context, question)
    if clarifying_slots:
        labels_zh = "、".join(SLOT_LABELS.get(name, (name, name))[0] for name in clarifying_slots)
        labels_en = ", ".join(SLOT_LABELS.get(name, (name, name))[1] for name in clarifying_slots)
        reasons.append(_reason(
            "clarify_missing_slots",
            f"信息不足，先补：{labels_zh}（澄清就是缺槽位，不是一类新意图）。",
            f"insufficient information; fill in: {labels_en} (clarification is a missing-slot "
            "policy, not a new intent)."))
        return {
            "path": "direct",
            "reasons": reasons,
            "reasons_zh": [item["zh"] for item in reasons],
            "reasons_en": [item["en"] for item in reasons],
            "ops": [],
            "clarifying_slots": clarifying_slots,
            "requires_clarification": True,
            "degraded": False,
            "degradation": None,
            "slots": slots,
            "declared_capabilities": {},
            "explicit_request": None,
            "notes_zh": ["先问清楚缺的槽位，不拿默认值硬猜。"],
            "notes_en": ["ask for the missing slots first; do not guess defaults."],
        }

    # 能力声明（区分"没声明"与"明确没有"）
    caps = {
        "has_model": _flag(context, "has_model", "model_configured"),
        "has_vision": _flag(context, "has_vision", "vision_ok"),
        "has_index": _flag(context, "has_index", "index_ready")
        or str(context.get("index_status") or "").lower() == "ready",
        "has_artifacts": bool(context.get("task_id")) or _flag(context, "has_artifacts"),
        "has_detector": _flag(context, "has_detector"),
        "has_ocr": _flag(context, "has_ocr"),
    }
    declared = any(key in context for key in
                   ("has_model", "model_configured", "has_vision", "vision_ok",
                    "has_index", "index_ready", "index_status", "has_artifacts",
                    "has_detector", "has_ocr"))
    retrieval_available = caps["has_index"] or caps["has_artifacts"]
    observe_available = caps["has_vision"] and caps["has_model"]

    lowered = question.lower()
    retrieval_hint = any(term in lowered for term in RETRIEVAL_TERMS)
    metadata_hint = any(term in lowered for term in METADATA_TERMS)
    video_hint = _has_video(context) or any(term in lowered for term in VIDEO_TERMS)

    # 显式请求：可用就照办；不可用就回退并说明（宪法 IX：不静默忽略）。
    requested = str(context.get("requested_path") or "").strip().lower()
    requested = PATH_ALIASES.get(requested, "")
    explicit_request = requested or None
    if requested == "retrieval" and not retrieval_available:
        reasons.append(_reason(
            "requested_path_unavailable",
            "用户显式要检索，但当前没有索引/既有产物，无法按检索执行。",
            "retrieval was explicitly requested but there is no index/artifact to search."))
        requested = ""
    if requested == "observe" and not observe_available:
        reasons.append(_reason(
            "requested_path_unavailable",
            "用户显式要看画面，但模型/视觉不可用，无法按观察执行。",
            "observation was explicitly requested but no model/vision is available."))
        requested = ""

    if requested:
        path = requested
        reasons.append(_reason(
            "explicit_path",
            f"按用户显式选择执行：{path}。",
            f"executing the explicitly requested path: {path}."))
        if metadata_hint and path == "observe":
            reasons.append(_reason("metadata_question",
                                   "问题只涉及元数据；观察路径会先读字段，不逐帧看画面。",
                                   "the question is about metadata; the observe path reads fields "
                                   "first instead of inspecting frames."))
    elif retrieval_hint:
        if retrieval_available:
            path = "retrieval"
            basis = "索引" if caps["has_index"] else "既有产物"
            basis_en = "the index" if caps["has_index"] else "existing artifacts"
            reasons.append(_reason(
                "retrieval_tool",
                f"问题可用{basis}回答：检索是工具，不新开取证。",
                f"the question can be answered from {basis_en}: retrieval is a tool, not a new pass."))
        elif observe_available and _has_video(context):
            path = "observe"
            degradation = _reason(
                "index_missing_fallback_observe",
                "没有可用索引/产物，检索退化为观察（会重新看画面）。",
                "no index/artifact is available; retrieval degrades to observation and will view frames.")
            reasons.append(degradation)
        elif not _has_video(context):
            path = "direct"
            degradation = _reason(
                "retrieval_unavailable_no_video",
                "没有索引/产物，也没有附视频：无法检索，也不能退化为观察；只能直接回答。",
                "there is no index/artifact and no attached video, so neither retrieval nor "
                "observation is possible; answer directly only.")
            reasons.append(degradation)
        else:
            path = "direct"
            degradation = _reason(
                "retrieval_unavailable_direct",
                "既没有索引/产物，也没有可用的视觉：不能检索也不能看画面；只能直接回答，"
                "并把‘未检索/未看画面’写进局限。",
                "neither an index/artifact nor vision is available; the answer is direct only and "
                "must state that nothing was searched or watched.")
            reasons.append(degradation)
    elif metadata_hint and _has_video(context):
        path = "direct"
        reasons.append(_reason(
            "direct_metadata",
            "只读取视频元数据（时长/分辨率等），不逐帧看画面。",
            "reading video metadata only (duration/resolution, etc.); no frames are inspected."))
    elif video_hint and _has_video(context):
        if observe_available:
            path = "observe"
            reasons.append(_reason(
                "observe_tool_subset",
                "问题要看画面：观察是工具子集，只给证据，不做事件定性。",
                "the question needs the frames: observation is a tool subset that yields evidence, "
                "not an event determination."))
        elif retrieval_available:
            path = "retrieval"
            degradation = _reason(
                "vision_missing_fallback_retrieval",
                "模型/视觉不可用，无法看画面；退化为检索已有索引/产物（不冒充已看）。",
                "no model/vision is available, so frames cannot be inspected; falling back to "
                "retrieval over the index/artifacts (without pretending they were watched).")
            reasons.append(degradation)
        else:
            path = "direct"
            degradation = _reason(
                "vision_missing",
                "模型/视觉不可用，无法看画面；只做直接回答，不得把‘没看’说成‘没异常’。",
                "no model/vision is available, so no frames can be inspected; answer directly and "
                "never turn 'not watched' into 'nothing happened'.")
            reasons.append(degradation)
    else:
        path = "direct"
        reasons.append(_reason(
            "direct_no_evidence_needed",
            "问题不需要观看画面或检索既有产物：直接回答。",
            "the question needs neither frame inspection nor retrieval: answer directly."))

    # 无模型但走检索：允许词法，但声明语义不可用
    if path == "retrieval" and not caps["has_model"]:
        reasons.append(_reason(
            "model_missing_lexical_only",
            "没有模型：检索只能走词法/元数据，不能做语义相似，也不能读图。",
            "no model is available: retrieval is lexical/metadata only, with no semantic matching "
            "or vision reading."))
        if degradation is None:
            degradation = reasons[-1]
    if not declared and path != "direct":
        reasons.append(_reason(
            "capabilities_undeclared",
            "调用方没有声明模型/索引/视觉能力：按当前声明执行，缺口由后续调用如实报错。",
            "the caller declared no model/index/vision capabilities; execution follows the current "
            "declarations and any gap must surface from the actual call."))

    ops = _resolve_ops(path, context)
    if path in ("retrieval", "observe") and not ops:
        reasons.append(_reason(
            "ops_empty_degraded",
            f"{path} 路径没有可执行的工具子集，已降级为直接回答。",
            f"the {path} path has no executable tool subset; degrading to a direct answer."))
        path = "direct"
        degradation = reasons[-1]
        ops = []

    if not reasons:
        reasons.append(_reason("path_selected", f"已选择 {path} 路径。", f"selected the {path} path."))
    return {
        "path": path,
        "reasons": reasons,
        "reasons_zh": [item["zh"] for item in reasons],
        "reasons_en": [item["en"] for item in reasons],
        "ops": ops,
        "clarifying_slots": [],
        "requires_clarification": False,
        "degraded": degradation is not None,
        "degradation": degradation,
        "slots": slots,
        "declared_capabilities": caps,
        "explicit_request": explicit_request,
        "notes_zh": [
            "路径只影响可用工具子集与预算，不改变用户请求；更浅的回答必须如实标注覆盖范围。",
            "这是 S3 的影子实现，未接 core/agent_api；接线前需用旧路径做影子对比（T082/T086）。",
        ],
        "notes_en": [
            "the path only projects the tool subset and budget; it never narrows the user's request.",
            "this is the S3 shadow implementation and is not wired into core/agent_api; shadow "
            "comparison against the old path is required before wiring (T082/T086).",
        ],
    }


__all__ = [
    "METADATA_TERMS",
    "PATH_ALIASES",
    "PATHS",
    "RETRIEVAL_TERMS",
    "SLOT_LABELS",
    "SLOT_ORDER",
    "VIDEO_TERMS",
    "merged_path",
]
