"""意图识别门面：L1 规则优先，低置信度才调用 L2/L3 模型（011 FR-002–006）。

为什么规则优先：大多数视频请求（检索、看某帧、查已有报告）有明确交互词，规则
零 token、可测试、可解释；模型只处理口语/省略/多意图。模型失败时保留规则结果，
并如实记录 `layer` 与失败原因，不把“没听懂”伪装成“没有问题”。
"""

from __future__ import annotations

from functools import lru_cache
from typing import Any

from ..packs import loader as pack_loader
from .intent_models import IntentRecord, Slots
from .intent_rules import product_ui_question, rule_classify

#: 低于此置信度才值得花一次模型调用。
MODEL_THRESHOLD = 0.7


@lru_cache(maxsize=1)
def event_terms() -> tuple[str, ...]:
    """从所有内置 PackManifest 收集事件显示名（zh/en）。

    这样 011 核心不含任何领域词；新增水位包后，“水位超限”自动成为 L1 事件词。
    """
    terms: list[str] = []
    for pack_id in pack_loader.available():
        try:
            manifest = pack_loader.load(pack_id)
        except Exception:
            continue
        for event in manifest.ontology.events:
            for text in [event.display_name.zh, event.display_name.en, *event.aliases]:
                if text and text not in terms:
                    terms.append(text)
    return tuple(terms)


def _merge_prior(record: IntentRecord, prior: dict | None) -> IntentRecord:
    if not prior:
        return record
    slots = record.slots.model_copy()
    if not slots.video_ids and prior.get("video_ids"):
        slots.video_ids = [str(v) for v in prior["video_ids"] if str(v)]
    if not slots.task_id and prior.get("task_id"):
        slots.task_id = str(prior["task_id"])
    if slots.time_range is None and isinstance(prior.get("time_range"), dict):
        slots.time_range = prior["time_range"]
    if not slots.camera_id and prior.get("camera_id"):
        slots.camera_id = str(prior["camera_id"])
    if not slots.site_id and prior.get("site_id"):
        slots.site_id = str(prior["site_id"])
    if not slots.pack and prior.get("pack"):
        slots.pack = str(prior["pack"])
    # 追问沿用上一轮的题型；本轮若已判定题型则覆盖，避免“上一轮 T2 永远粘住”。
    if not slots.question_type and prior.get("question_type"):
        slots.question_type = str(prior["question_type"])
    if not slots.deep_reasoning and prior.get("deep_reasoning"):
        slots.deep_reasoning = True
    hard = dict(record.hard_constraints)
    for key, value in (prior.get("hard_constraints") or {}).items():
        hard.setdefault(key, value)
    soft = dict(record.soft_constraints)
    for key, value in (prior.get("soft_constraints") or {}).items():
        soft.setdefault(key, value)
    return record.model_copy(update={"slots": slots, "hard_constraints": hard,
                                     "soft_constraints": soft})


def classify(text: str, *, context: dict | None = None, lang: str = "zh",
             image_count: int = 0, prior: dict | None = None,
             db=None, settings=None, box=None, profile_id: str = "",
             allow_model: bool = True) -> IntentRecord:
    context = dict(context or {})
    # 追问的“这个视频”要能在规则层就解析出来。否则 rule_classify 先按
    # scope=none 判成“缺 video”，即使 `_merge_prior` 事后补回 video_ids，
    # `need_clarification` 和 missing_slots 仍然是旧的，导致无限澄清。
    if prior:
        for key in ("video_ids", "task_id", "time_range", "camera_id", "site_id", "pack"):
            if not context.get(key) and prior.get(key):
                context[key] = prior[key]
    # 产品功能/界面名词短路：问的是我们自己的界面（AR HUD、推理工作台…），
    # 不是视频画面内容——不能拿去对视频做取证（2026-10-25 实测：“你还是深度
    # 推理啊，AR HUD”被当成“视频里有没有 AR HUD 元素”跑了一轮取证）。也不等
    # 模型：这类消息在带视频的会话里模型最容易按“视频问题”分类。
    if product_ui_question(text):
        return IntentRecord(
            intent="observe",
            slots=Slots(
                scope="none", output="answer", general_question=True,
                query=str(text or "")[:2000],
                video_ids=[str(v) for v in (context.get("video_ids") or []) if str(v)],
                task_id=str(context.get("task_id") or ""),
            ),
            confidence=0.97, layer="rule",
        )
    record = rule_classify(
        text, context=context, event_terms=list(event_terms()),
        image_count=image_count, lang=lang,
    )
    should_ask_model = (
        allow_model
        and db is not None and settings is not None and box is not None
        and (record.confidence < MODEL_THRESHOLD or record.intent == "clarify")
    )
    if should_ask_model:
        from .intent_model import classify_with_model

        model_context = dict(context)
        model_context["user_id"] = str(context.get("user_id") or "")
        model_record, error = classify_with_model(
            db, settings, box, text=text, context=model_context, lang=lang,
            profile_id=profile_id,
        )
        if model_record and model_record.confidence >= record.confidence:
            record = model_record
        elif error and error not in ("model_not_configured", ""):
            # 模型失败是事实，但不改变规则结果；记录在 soft_constraints 里供 UI/审计展示。
            record = record.model_copy(update={
                "soft_constraints": {**record.soft_constraints, "intent_model_error": error},
            })
    record = _merge_prior(record, prior)
    slots = record.slots.model_copy(update={
        "requested_ladder": str(context.get("requested_ladder") or ""),
        "pack": record.slots.pack or str(context.get("pack") or ""),
    })
    hard = dict(record.hard_constraints)
    hard.setdefault("pack", slots.pack or "")
    hard.setdefault("product_redlines", ["no_identity", "no_fault_determination"])
    soft = dict(record.soft_constraints)
    soft.setdefault("lang", lang)
    return record.model_copy(update={
        "slots": slots, "hard_constraints": hard, "soft_constraints": soft,
    })


def slots_from_context(context: dict[str, Any]) -> Slots:
    """仅从服务端可见的上下文构造槽位（不信任客户端传来的 tenant/user）。"""
    return Slots(
        video_ids=[str(v) for v in (context.get("video_ids") or []) if str(v)],
        task_id=str(context.get("task_id") or ""),
        camera_id=str(context.get("camera_id") or ""),
        site_id=str(context.get("site_id") or ""),
        time_range=context.get("time_range") if isinstance(context.get("time_range"), dict) else None,
    )
