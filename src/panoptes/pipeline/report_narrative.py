"""报告叙述层：把已有证据组织成**可读的定性/定量报告**。

纪律（与 p6_report 一致）：

- **只从现有证据取词**：场景、周边、过程描述来自 `Event.rationale` / 模型原话 /
  实体 / 测量；不调用模型、不引入新判定，也不补写没有证据的天气、地点或责任。
- **未知就写未知**：视频没有拍摄时间/地点元数据时，报告显式写“未提供/未知”，
  不用“某地”“白天”之类猜测填充。
- **冲突并列**：模型窗口描述与 P3 连续描述冲突时，两者都展示，并注明采信规则。
- **不越红线**：这里只生成“疑似/初步线索”措辞；责任认定仍由 p6_report 的红线扫描拦截。
"""

from __future__ import annotations

import re
from typing import Any

from ..i18n import strings as i18n
from ..models.event import ConfirmationState, Event, EventLabel, EventType
from ..models.report import Report

_CONFLICT_MARK = "冲突"
# 直接接触词 + “碰撞后果”线索（气囊/骤停/遮挡前挡风玻璃）。后者只用于报告措辞，
# 不用于事件定型；事件定型仍由 L4 测量收口。
_CONTACT_PHRASES = (
    "碰撞", "相撞", "撞上", "撞到", "撞击", "追尾", "砸中", "接触", "贴靠",
    "气囊", "安全气囊", "车速由", "降至0", "车辆最终停下", "遮挡前挡风玻璃",
)
_CONTACT_NEGATIONS = ("未发生", "未出现", "没有", "未见", "未确认", "无", "未", "非", "不", "避免")

_TRAFFIC_TERMS = (
    "高速", "车道", "道路", "路口", "行车记录仪", "自车", "本车", "前车",
    "车辆", "轿车", "货车", "卡车", "客车", "摩托车", "电动车", "行人",
)
_ROAD_TERMS = ("高速", "车道", "道路", "路口", "停车场", "匝道", "隧道", "桥梁", "扶梯", "电梯")
_WEATHER_TERMS = ("雨", "雪", "雾", "夜", "白天", "光照", "逆光", "强光", "地下", "隧道")


def entity_field(entity: Any, key: str) -> str:
    """兼容 Entity 对象与从 JSON 读回的 dict（报告重建/测试时会出现 dict）。"""
    if isinstance(entity, dict):
        return str(entity.get(key) or "").strip()
    return str(getattr(entity, key, "") or "").strip()


def entity_text(entity: Any) -> str:
    role = entity_field(entity, "role")
    desc = entity_field(entity, "desc")
    return f"{role}: {desc}".strip(": ") if (role or desc) else ""


def _text_of(report: Report) -> str:
    parts: list[str] = []
    for e in report.events:
        parts.append(e.rationale or "")
        parts.extend(e.evidence.model_quotes or [])
        parts.extend(e.contradictions or [])
        parts.extend(e.limitations or [])
        parts.extend(entity_field(x, "desc") for x in e.entities)
    return "\n".join(parts)


def _text_of_event(event: Event) -> str:
    return "\n".join(
        [event.rationale or "", *(event.evidence.model_quotes or []), *(event.contradictions or [])]
    )


def _positive_contact(text: str) -> bool:
    """是否出现**未被否定**的接触/碰撞表述。

    只用于“报告措辞”，不用于事件定型；事件定型仍由 L4 测量门禁决定。
    """
    for phrase in _CONTACT_PHRASES:
        for m in re.finditer(phrase, text):
            prefix = text[max(0, m.start() - 8):m.start()]
            if any(neg in prefix for neg in _CONTACT_NEGATIONS):
                continue
            return True
    return False


def _split_rationale(text: str) -> tuple[str, str]:
    """从 rationale 中拆出“连续观察”和“窗口观察”。

    p5_annotate 的固定拼接格式：
      `连续过程：…；测量结论：…；窗口动态：…`
    解析失败时返回原文本作为连续观察，窗口观察留空——不编造。
    """
    raw = (text or "").strip()
    if not raw:
        return "", ""
    cont = raw
    window = ""
    if "连续过程：" in raw:
        cont = raw.split("连续过程：", 1)[1]
        cont = re.split(r"；测量结论[:：]", cont, maxsplit=1)[0]
    if "；窗口动态：" in raw:
        window = raw.split("；窗口动态：", 1)[1]
    elif "窗口动态：" in raw:
        window = raw.split("窗口动态：", 1)[1]
    return cont.strip("； "), window.strip("； ")


def _entities_text(event: Event, lang: str) -> str:
    descs = [entity_field(x, "desc") for x in event.entities]
    descs = [d for d in descs if d]
    if not descs:
        return i18n.t("report.no_entities", lang)
    return ("、" if lang == "zh" else ", ").join(descs)


def _environment(text: str, lang: str) -> str:
    roads = [term for term in _ROAD_TERMS if term in text]
    road = ("、".join(dict.fromkeys(roads)) if roads else i18n.t("report.road_unknown", lang))
    weather = [term for term in _WEATHER_TERMS if term in text]
    weather_text = (
        i18n.t("report.weather_mentioned", lang, terms="、".join(dict.fromkeys(weather)))
        if weather
        else i18n.t("report.weather_unknown", lang)
    )
    return i18n.t("report.environment_value", lang, road=road, weather=weather_text)


def scene_context(report: Report, lang: str = "zh") -> dict[str, Any]:
    """场景级上下文：地点/拍摄时间/场景类型/视角/周边/综合判断。"""
    text = _text_of(report)
    is_traffic = any(term in text for term in _TRAFFIC_TERMS)
    has_camera = any(term in text for term in ("行车记录仪", "前挡风玻璃", "自车", "本车"))
    contact = _positive_contact(text)
    events = report.reportable_events
    confirmed = [
        e for e in events
        if e.state is ConfirmationState.CONFIRMED
        and e.type is EventType.COLLISION
    ]
    if confirmed:
        overall = i18n.t("report.overall_confirmed", lang, n=len(confirmed))
    elif events and contact:
        overall = i18n.t("report.overall_suspected_contact", lang)
    elif any(e.label is EventLabel.EVENT for e in events):
        overall = i18n.t("report.overall_suspected_event", lang)
    elif events:
        overall = i18n.t("report.overall_suspected_near", lang)
    else:
        overall = i18n.t("report.overall_none", lang)

    entities: list[str] = []
    for e in report.events:
        for ent in e.entities:
            desc = entity_field(ent, "desc")
            if desc and desc not in entities:
                entities.append(desc)
    surroundings = (
        i18n.t("report.surroundings_entities", lang, entities="、".join(entities))
        if entities
        else i18n.t("report.no_entities", lang)
    )
    surroundings += "；" + i18n.t("report.surroundings_unknown", lang)

    return {
        "capture_time": report.profile.capture_time or i18n.t("report.capture_unknown", lang),
        "location": report.profile.location_text or i18n.t("report.location_unknown", lang),
        "scene_type": i18n.t("report.scene_traffic", lang) if is_traffic else i18n.t("report.scene_unknown", lang),
        "scene_basis": i18n.t("report.scene_basis_model", lang) if is_traffic else "",
        "camera_view": i18n.t("report.camera_dashcam", lang) if has_camera else i18n.t("report.camera_unknown", lang),
        "environment": _environment(text, lang),
        "surroundings": surroundings,
        "overall": overall,
        "contact_mentioned": contact,
        "has_conflict": any(bool(e.contradictions) for e in report.events),
    }


def event_narrative(report: Report, event: Event, lang: str = "zh") -> dict[str, Any]:
    """单个事件的场景/周边/定性/定量叙述（全部可追溯到事件字段）。"""
    cont, window = _split_rationale(event.rationale)
    if not cont:
        cont = (event.evidence.model_quotes or [""])[0] or i18n.t("report.scene_missing", lang)
    text = _text_of_event(event)
    contact = _positive_contact(text)
    entities = _entities_text(event, lang)

    m = event.evidence.measurement
    has_confirmed_collision = (
        event.state is ConfirmationState.CONFIRMED and event.type is EventType.COLLISION
    )
    if has_confirmed_collision:
        qualitative = i18n.t("report.qualitative_confirmed_collision", lang)
    elif contact and (m is None or m.verdict.value != "collision"):
        qualitative = i18n.t("report.qualitative_suspected_contact", lang)
    elif event.label is EventLabel.NEAR_MISS:
        qualitative = i18n.t("report.qualitative_suspected_near", lang)
    else:
        qualitative = i18n.t("report.qualitative_suspected_event", lang)
    if event.contradictions:
        qualitative += " " + i18n.t("report.qualitative_conflict", lang)

    if m is None:
        quantitative = i18n.t("report.quant_none", lang)
    else:
        quantitative = i18n.t(
            "report.quant_sentence", lang,
            method=m.method or "—",
            verdict=m.verdict.value if m.verdict else "—",
            impact=i18n.t("report.yes" if m.impact_detected else "report.no", lang),
            gap="—" if m.gap_px_end is None else f"{m.gap_px_end:.1f} px",
            conf=f"{m.confidence:.2f}" if m.confidence is not None else "—",
        )

    return {
        "continuous": cont,
        "window": window or i18n.t("report.scene_missing", lang),
        "location": i18n.t("report.event_location", lang, entities=entities),
        "surroundings": (
            i18n.t("report.surroundings_entities", lang, entities=entities)
            + ("；" + window if window else "")
            + "；" + i18n.t("report.surroundings_unknown", lang)
        ),
        "qualitative": qualitative,
        "quantitative": quantitative,
        "contact_mentioned": contact,
        "has_conflict": bool(event.contradictions),
    }
