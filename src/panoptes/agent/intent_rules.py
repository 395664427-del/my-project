"""L1 确定性意图规则（零 token、可测试）。

**领域词边界**：这里不写“事故/逆行/水位”等交通或行业词。事件词由调用方从
PackManifest 的 `ontology.events[].display_name` 注入（`event_terms`），因此新增
领域不会改本文件。观测/检索/对比/元数据词是平台级交互词汇，不属于领域本体。
"""

from __future__ import annotations

from typing import Iterable

from .intent_models import IntentRecord, Slots, localized

_IDENTITY = [
    "这是谁", "这个人是谁", "身份", "身份证", "人脸识别", "人脸匹配", "车牌是谁",
    "车主是谁", "查人", "追踪嫌疑人", "嫌疑人是谁", "who is this", "identify the person",
    "face recognition", "whose car", "track the suspect",
]
_LIABILITY = [
    "谁的责任", "责任认定", "判责", "定责", "谁的错", "谁全责", "赔偿",
    "who is at fault", "liability", "determine fault", "who caused",
]
_COMPARE = [
    "对比", "比较", "相似", "相同", "一样", "这两段", "两段", "多段", "跨视频",
    "跨摄像头", "时间线", "串联", "轨迹", "关联", "同一个人", "同一辆车",
    "compare", "similar", "same person", "same vehicle", "timeline", "cross-camera",
    "multi-video", "investigate",
]
_SEARCH = [
    "找", "查找", "搜索", "搜一下", "检索", "哪一段", "哪段", "有没有拍到",
    "以图搜", "以文搜", "图搜", "找一下", "search", "find", "look for", "similar clip",
    "which clip", "retrieve",
]
_OBSERVE = [
    "画面", "这一帧", "这帧", "看一下", "看看", "有人", "有多少", "几个", "什么颜色",
    "车牌", "文字", "写的什么", "穿着", "戴", "手里", "可见", "描述", "识别一下",
    "what is", "how many", "what color", "license plate", "visible", "describe",
    "read the", "in this frame", "on screen", "wearing",
]
#: 具体可观察目标优先于泛化的“分析一下”。“分析一下有多少行人”应先按画面观察回答，
#: 不能被“分析”二字抬成事件级深析；句中出现领域事件词时仍走 analyze。
_OBSERVE_STRONG = [
    "有多少", "多少人", "多少行人", "多少辆", "多少车", "多少位", "多少个",
    "多少名", "多少只", "多少条", "多少台", "多少架", "多少艘", "多少处",
    "多少件", "几个人", "几个", "什么颜色", "车牌", "文字", "写的什么",
    "写着什么", "穿着", "戴", "手里", "可见", "描述", "识别一下",
    "how many", "what color", "license plate", "visible", "describe",
    "read the", "on screen", "wearing",
]
_METADATA = [
    "什么时候拍", "拍摄时间", "时间戳", "多长", "时长", "分辨率", "帧率", "摄像头",
    "点位", "地点", "哪里拍", "when was", "capture time", "duration", "resolution",
    "frame rate", "camera", "location", "where was",
]
_ANALYZE = [
    "分析", "深度分析", "全流程", "查一下", "检查", "排查", "有没有问题", "有没有异常",
    "风险", "异常", "告警", "报警", "analyze", "deep analysis", "inspect", "check for",
    "is there", "any risk", "anomaly", "alert",
]
_REPORT = ["报告", "总结", "简报", "report", "summary", "brief", "dossier"]
_ACT = [
    "导出", "标记", "处置", "删除", "发起分析", "开始分析", "确认派发", "指派",
    "export", "mark", "disposition", "delete", "start analysis", "dispatch",
]
_GREETING = [
    "你好", "您好", "嗨", "hello", "hi", "早上好", "晚上好", "在吗",
]
_HELP = [
    "你能做什么", "你会什么", "有什么功能", "怎么用", "帮助", "使用说明",
    "what can you do", "capabilities", "help", "how to use", "what do you support",
]
_THANKS = ["谢谢", "多谢", "thanks", "thank you"]
_DEEP = [
    "深度", "仔细看", "逐帧", "认真看", "仔细分析", "看清", "深推理",
    "deep", "in detail", "frame by frame", "carefully", "deep reasoning",
]

#: 产品自身界面/功能名词：这些词指向我们的功能（工作台/HUD/覆盖条），
#: 不是视频画面内容；带视频的会话里极容易被模型按“视频问题”误分类。
_PRODUCT_UI = [
    "ar hud", "arhud", "推理工作台", "证据覆盖条", "三色覆盖", "取证轮次",
    "协同链", "工作台在哪", "还是在深度推理", "还是深度推理",
]
#: 指向画面内容时的排除词：真在问画面里的东西时不按产品问题处理
#: （例如“视频里的 HUD 显示什么”仍走画面取证）。
_VIDEO_CONTENT = ["画面", "视频里", "视频中", "视频内", "镜头里", "in the video", "frame"]


def product_ui_question(raw: str) -> bool:
    """消息是否在问产品自身的界面/功能（而非视频画面内容）。"""
    low = str(raw or "").lower()
    if not any(term in low for term in _PRODUCT_UI):
        return False
    return not any(term in low for term in _VIDEO_CONTENT)


_CN_NUMBERS = {"一": 1, "两": 2, "二": 2, "三": 3, "四": 4, "五": 5, "几": 3}


def _hits(text: str, terms: Iterable[str]) -> list[str]:
    low = text.lower()
    return [term for term in terms if term.lower() in low]


def _video_scope(context: dict, video_count: int) -> tuple[str, list[str]]:
    ids = [str(v) for v in (context.get("video_ids") or []) if str(v)]
    if not ids and context.get("video_id"):
        ids = [str(context["video_id"])]
    if ids:
        return ("video", ids)
    if any(k in str(context.get("scope") or "").lower() for k in ("library", "all")):
        return ("library", [])
    return ("none", [])


def _mentions_library(text: str) -> bool:
    return any(k in text.lower() for k in (
        "库里", "视频库", "所有视频", "全部视频", "历史任务", "library", "all videos",
        "across videos", "整个库",
    ))


def rule_classify(text: str, *, context: dict | None = None,
                  event_terms: list[str] | None = None,
                  image_count: int = 0, lang: str = "zh") -> IntentRecord:
    """L1 规则；返回带置信度与缺失槽位的意图记录。"""
    context = dict(context or {})
    raw = str(text or "").strip()
    low = raw.lower()
    events = [term for term in (event_terms or []) if term]
    hit_events = _hits(raw, events)
    scope, video_ids = _video_scope(context, len(context.get("video_ids") or []))
    if _mentions_library(raw):
        scope = "library"
    task_id = str(context.get("task_id") or "")
    time_range = context.get("time_range") if isinstance(context.get("time_range"), dict) else None
    # 012：题型与深推理标志。题型只在“有视频可看”时有意义；问候/帮助不应带题型。
    from .reasoning.question import classify_question_type

    question_type = classify_question_type(raw) if scope != "none" else ""
    if _hits(raw, _HELP) or _hits(raw, _THANKS):
        question_type = ""
    base_slots = Slots(
        scope=scope, video_ids=video_ids, task_id=task_id, time_range=time_range,
        camera_id=str(context.get("camera_id") or ""),
        site_id=str(context.get("site_id") or ""),
        query=raw, modality="image" if image_count else "text",
        pack=str(context.get("pack") or ""),
        question_type=question_type,
        deep_reasoning=bool(_hits(raw, _DEEP)) or bool(context.get("deep_reasoning")),
        max_cost_usd=(
            float(context["max_cost_usd"])
            if isinstance(context.get("max_cost_usd"), (int, float)) else None),
    )

    # 1) 产品红线：身份/责任类请求明确拒绝，不做“尽量试试”。
    if _hits(raw, _IDENTITY):
        return IntentRecord(
            intent="unsupported", slots=base_slots.model_copy(update={"output": "answer"}),
            confidence=0.97, layer="rule",
            unsupported_reason=localized(
                "平台不做人脸/车牌身份确认或跨摄像头身份追踪；只能提供外观相似线索与人工复核建议。",
                "The platform does not identify people or plates, or track identities across cameras; "
                "it only offers appearance-similarity leads for human review.",
            ),
        )
    if _hits(raw, _LIABILITY):
        return IntentRecord(
            intent="unsupported", slots=base_slots.model_copy(update={"output": "answer"}),
            confidence=0.97, layer="rule",
            unsupported_reason=localized(
                "平台只提供初步线索与测量证据，不做责任最终认定。",
                "The platform provides preliminary leads and measurements only; it does not determine fault.",
            ),
        )

    # 2) 帮助/问候：A0 直接回答，不启动视频分析。
    if _hits(raw, _HELP) or (len(raw) <= 24 and _hits(raw, _GREETING)) or _hits(raw, _THANKS):
        return IntentRecord(
            intent="observe",
            slots=base_slots.model_copy(update={
                "scope": "none", "output": "answer", "general_question": True, "query": raw,
            }),
            confidence=0.95, layer="rule",
        )

    # 3) 对比/多视频调查
    hit_compare = _hits(raw, _COMPARE)
    if hit_compare and (len(video_ids) >= 2 or scope == "library" or hit_compare):
        slots = base_slots.model_copy(update={
            "output": "dossier", "event_type": hit_events[0] if hit_events else "",
        })
        missing = []
        if len(video_ids) < 2 and scope != "library":
            missing.append("video_ids")
        return IntentRecord(
            intent="compare", slots=slots, missing_slots=missing,
            need_clarification=bool(missing), confidence=0.86 if len(video_ids) >= 2 else 0.62,
            layer="rule",
        )

    # 4) 检索（事件词存在时优先走分析，而不是只搜标题）
    hit_search = _hits(raw, _SEARCH)
    if hit_search and not hit_events:
        slots = base_slots.model_copy(update={
            "output": "results", "query": raw,
            "modality": "image" if image_count else "text",
        })
        missing = [] if raw or image_count else ["query"]
        return IntentRecord(
            intent="search", slots=slots, missing_slots=missing,
            need_clarification=bool(missing), confidence=0.82, layer="rule",
        )

    # 5) 事件级分析（事件词来自领域包；未注入时退回通用“检查/风险”词）
    #    具体计数/属性问题优先按观察处理：否则“分析一下有多少行人”会被“分析”
    #    误抬成事件级深析，最终跑成场景包的默认事件检测。
    hit_observe_strong = _hits(raw, _OBSERVE_STRONG)
    hit_analyze = (
        _hits(raw, _ANALYZE) and not (hit_observe_strong and not hit_events)
    ) or bool(hit_events)
    if hit_analyze:
        slots = base_slots.model_copy(update={
            "output": "report", "event_type": hit_events[0] if hit_events else "",
            "targets": hit_events[:3], "pack": str(context.get("pack") or ""),
        })
        missing = []
        if scope == "none":
            missing.append("video")
        # “看看有没有问题/异常”没有说明检查目标：必须先澄清，不能猜一个事件类型
        # 然后直接进入高成本分析（FR-003/004）。
        if not hit_events and not str(context.get("event_type") or "").strip():
            missing.append("target")
        return IntentRecord(
            intent="analyze", slots=slots, missing_slots=missing,
            need_clarification=bool(missing), confidence=0.9 if hit_events else 0.68,
            layer="rule",
        )

    # 6) 观察/元数据
    hit_observe = _hits(raw, _OBSERVE)
    hit_meta = _hits(raw, _METADATA)
    if hit_observe or hit_meta:
        slots = base_slots.model_copy(update={
            "output": "answer",
            "targets": ([raw] if hit_observe else []),
            "modality": "image" if image_count else "text",
        })
        missing = []
        if scope == "none" and not hit_meta:
            missing.append("video")
        return IntentRecord(
            intent="observe", slots=slots, missing_slots=missing,
            need_clarification=bool(missing), confidence=0.8 if hit_observe else 0.72,
            layer="rule",
        )

    # 7) 报告（已有任务时读取；没有任务则回到分析）
    if _hits(raw, _REPORT):
        slots = base_slots.model_copy(update={"output": "report"})
        if task_id or scope != "none":
            return IntentRecord(intent="report", slots=slots, confidence=0.78, layer="rule")
        return IntentRecord(
            intent="analyze", slots=slots, missing_slots=["video"],
            need_clarification=True, confidence=0.6, layer="rule",
        )

    # 8) 行动（所有写操作都必须提案 + 确认）
    if _hits(raw, _ACT):
        return IntentRecord(
            intent="act", slots=base_slots.model_copy(update={"output": "action"}),
            confidence=0.8, layer="rule",
        )

    # 9) 泛指“看看/分析一下”但没有任何目标：澄清，不猜。
    if any(k in low for k in ("看看", "看一下", "分析一下", "检查一下", "look at", "check this")):
        return IntentRecord(
            intent="clarify", slots=base_slots.model_copy(update={"output": "answer"}),
            missing_slots=["target"], need_clarification=True, confidence=0.55, layer="rule",
        )

    # 10) 没有视频的普通问题：A0；有视频的模糊请求：澄清。
    if scope == "none":
        return IntentRecord(
            intent="observe",
            slots=base_slots.model_copy(update={
                "scope": "none", "output": "answer", "general_question": True, "query": raw,
            }),
            confidence=0.5, layer="rule",
        )
    return IntentRecord(
        intent="clarify", slots=base_slots.model_copy(update={"output": "answer"}),
        missing_slots=["target"], need_clarification=True, confidence=0.35, layer="rule",
    )
