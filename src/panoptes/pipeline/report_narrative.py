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
from ..packs.hooks import traffic_hooks

_CONFLICT_MARK = "冲突"
_HOOKS = traffic_hooks()
# 直接接触词 + “碰撞后果”线索（气囊/骤停/遮挡前挡风玻璃）。后者只用于报告措辞，
# 不用于事件定型；事件定型仍由 L4 测量收口。
_CONTACT_PHRASES = tuple(_HOOKS.contact_phrases)
_CONTACT_NEGATIONS = tuple(_HOOKS.contact_negations)
_TRAFFIC_TERMS = tuple(_HOOKS.traffic_terms)
_ROAD_TERMS_ZH = tuple(_HOOKS.road_terms_zh)
_ROAD_TERMS_EN = tuple(_HOOKS.road_terms_en)
_WEATHER_TERMS_ZH = tuple(_HOOKS.weather_terms_zh)
_WEATHER_TERMS_EN = tuple(_HOOKS.weather_terms_en)


def entity_field(entity: Any, key: str) -> str:
    """兼容 Entity 对象与从 JSON 读回的 dict（报告重建/测试时会出现 dict）。"""
    if isinstance(entity, dict):
        return str(entity.get(key) or "").strip()
    return str(getattr(entity, key, "") or "").strip()


def entity_text(entity: Any, lang: str = "zh") -> str:
    """实体文本。hazard 事件把双语描述写成 `中文 / English`，按报告语言取一侧。"""
    role = entity_field(entity, "role")
    desc = entity_field(entity, "desc")
    if " / " in desc:
        zh, en = desc.split(" / ", 1)
        desc = zh if lang == "zh" else en
    if " / " in role:
        zh, en = role.split(" / ", 1)
        role = zh if lang == "zh" else en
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


_BI_PAIR = re.compile(
    r"\[\[zh\]\](.*?)\[\[/zh\]\]\s*\[\[en\]\](.*?)\[\[/en\]\]", re.S
)
_ZH_MARK = re.compile(r"\[\[zh\]\](.*?)\[\[/zh\]\]", re.S)
_EN_MARK = re.compile(r"\[\[en\]\](.*?)\[\[/en\]\]", re.S)


def localized_text(text: str, lang: str) -> str:
    """取双语文档中的一侧；没有 `[[zh]]/[[en]]` 标记时原样返回。

    一段文本里可能有**多组**双语（连续过程/测量结论/窗口动态），必须逐组替换，
    不能只取第一组——否则后两组会被整体丢掉（窗口观察会变成空）。
    为什么用标记而不是 `" / "` 分隔：报告里的英文本身可能含斜杠，按斜杠切会切坏；
    标记只由引擎写入，模型输出无法注入（写入方会先做字符串拼接而非解析）。
    """
    raw = str(text or "")
    if "[[zh]]" not in raw and "[[en]]" not in raw:
        return raw
    out = _BI_PAIR.sub(lambda m: m.group(1) if lang == "zh" else m.group(2), raw)
    # 不配对的单侧标记：直接去掉标记，保留内容
    out = _ZH_MARK.sub(lambda m: m.group(1) if lang == "zh" else "", out)
    out = _EN_MARK.sub(lambda m: m.group(1) if lang != "zh" else "", out)
    return re.sub(r"\[\[/?zh\]\]|\[\[/?en\]\]", "", out).strip()


def _split_rationale(text: str, lang: str = "zh") -> tuple[str, str]:
    """从 rationale 中拆出“连续观察”和“窗口观察”。

    p5_annotate 的固定拼接格式：
      `连续过程：…；测量结论：…；窗口动态：…`
    解析失败时返回原文本作为连续观察，窗口观察留空——不编造。
    双语内容用 `[[zh]]…[[/zh]][[en]]…[[/en]]` 标记，按报告语言取一侧。
    """
    raw = localized_text(text or "", lang).strip()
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
    descs: list[str] = []
    for entity in event.entities:
        desc = entity_field(entity, "desc")
        if " / " in desc:
            zh, en = desc.split(" / ", 1)
            desc = zh if lang == "zh" else en
        if desc:
            descs.append(desc)
    if not descs:
        return i18n.t("report.no_entities", lang)
    return ("、" if lang == "zh" else ", ").join(descs)


def _environment(text: str, lang: str) -> str:
    terms_road = _ROAD_TERMS_ZH if lang == "zh" else _ROAD_TERMS_EN
    terms_weather = _WEATHER_TERMS_ZH if lang == "zh" else _WEATHER_TERMS_EN
    sep = "、" if lang == "zh" else ", "
    roads = [term for term in terms_road if term in text.lower()]
    if lang == "zh":
        if "高速" in roads:
            roads = ["高速公路"] + (["车道"] if "车道" in roads else [])
        elif "车道" in roads and "道路" in roads:
            roads = ["车道", "道路"]
    else:
        if any(term in roads for term in ("highway", "expressway", "freeway")):
            roads = ["highway"] + (["lane"] if "lane" in roads else [])
        elif "lane" in roads and "road" in roads:
            roads = ["lane", "road"]
    road = sep.join(dict.fromkeys(roads)) if roads else i18n.t("report.road_unknown", lang)
    weather = [term for term in terms_weather if term in text.lower()]
    weather_text = (
        i18n.t("report.weather_mentioned", lang, terms=sep.join(dict.fromkeys(weather)))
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
    hazard_events = [
        e for e in events
        if e.evidence.measurement is not None
        and e.evidence.measurement.method == "smallmodel_track"
    ]
    if hazard_events:
        names = ("、" if lang == "zh" else ", ").join(
            (e.name_zh if lang == "zh" else e.name_en) or e.type.value
            for e in hazard_events
        )
        overall = i18n.t("report.overall_hazard", lang, names=names)
    elif confirmed:
        overall = i18n.t("report.overall_confirmed", lang, n=len(confirmed))
    elif events and contact:
        overall = i18n.t("report.overall_suspected_contact", lang)
    elif any(e.label is EventLabel.EVENT for e in events):
        overall = i18n.t("report.overall_suspected_event", lang)
    elif events and all(
        e.type is EventType.NEAR_MISS and e.state is ConfirmationState.CONFIRMED
        for e in events
    ):
        overall = i18n.t("report.overall_confirmed_near", lang)
    elif events:
        overall = i18n.t("report.overall_suspected_near", lang)
    else:
        overall = i18n.t("report.overall_none", lang)

    entities: list[str] = []
    for e in report.events:
        for ent in e.entities:
            desc = entity_field(ent, "desc")
            if " / " in desc:
                zh, en = desc.split(" / ", 1)
                desc = zh if lang == "zh" else en
            if desc and desc not in entities:
                entities.append(desc)
    surroundings = (
        i18n.t("report.surroundings_entities", lang, entities="、".join(entities))
        if entities
        else i18n.t("report.no_entities", lang)
    )
    surroundings += ("；" if lang == "zh" else "; ") + i18n.t("report.surroundings_unknown", lang)

    # 机位以 P0 场景路由为准（固定/车载/PTZ/无人机/手持）；只有旧产物没有
    # scene_profile 时，才退回模型文本里的行车记录仪线索。
    scene_profile = getattr(getattr(report, "plan", None), "scene_profile", None)
    routed_mode = getattr(getattr(scene_profile, "camera_mode", None), "value", "")
    if routed_mode and routed_mode != "unknown":
        camera_view = i18n.camera_mode_name(routed_mode, lang)
    else:
        camera_view = (
            i18n.t("report.camera_dashcam", lang)
            if has_camera else i18n.t("report.camera_unknown", lang)
        )

    return {
        "capture_time": report.profile.capture_time or i18n.t("report.capture_unknown", lang),
        "location": report.profile.location_text or i18n.t("report.location_unknown", lang),
        "scene_type": i18n.t("report.scene_traffic", lang) if is_traffic else i18n.t("report.scene_unknown", lang),
        "scene_basis": i18n.t("report.scene_basis_model", lang) if is_traffic else "",
        "camera_view": camera_view,
        "environment": _environment(text, lang),
        "surroundings": surroundings,
        "overall": overall,
        "contact_mentioned": contact,
        "has_conflict": any(bool(e.contradictions) for e in report.events),
    }


def explicit_conclusion(report: Report, lang: str = "zh") -> dict[str, Any]:
    """报告的**明确结论**：说清是哪一类事件、有没有确认、检查了哪些类型。

    纪律：类别名来自场景包（`report.checked_event_types` 或事件自身 name），
    这里只做归类与措辞，不新增判定。没有可报告事件时给否定结论，
    并把"检查范围/未检出"逐项列出来，避免报告只写"发现险情"而看不出到底是什么。
    """
    # 结论先写事故，再写险情：同一视频里既有碰撞又有险情时，不能让
    # 时间更早的险情占据“明确结论”的第一句。
    def _conclusion_rank(e: Event) -> tuple[int, float]:
        collision = e.type in (EventType.COLLISION, EventType.SCRATCH)
        confirmed = e.state is ConfirmationState.CONFIRMED
        if collision and confirmed:
            return (0, e.t_start)
        if collision:
            return (1, e.t_start)
        return (2, e.t_start)

    events = sorted(report.reportable_events, key=_conclusion_rank)
    checked = [
        (item.name_zh if lang == "zh" else item.name_en)
        for item in report.checked_event_types
        if (item.name_zh if lang == "zh" else item.name_en)
    ]
    checked_ids = {item.id for item in report.checked_event_types}
    generic_near_names = {
        (item.name_zh if lang == "zh" else item.name_en)
        for item in report.checked_event_types
        if item.id == "near_miss"
    }
    collision_names = {
        (item.name_zh if lang == "zh" else item.name_en)
        for item in report.checked_event_types
        if item.id == "collision"
    }
    contact_mentioned = bool(events) and _positive_contact(_text_of(report))
    categories = [
        (event.category_zh if lang == "zh" else event.category_en).strip()
        for event in events
    ]
    categories = [c for c in categories if c]
    if categories and len(categories) == len(events):
        # 分类已经明确写成“风险/未接触”或“疑似事故”时，不再额外拼
        # “疑似车辆碰撞”前缀——否则同一句话会出现两个互相重复的结论。
        if all(
            ("风险" in c or "risk" in c.lower()
             or "未接触" in c or "no contact" in c.lower())
            for c in categories
        ):
            contact_mentioned = False
        if any(c.startswith("疑似") or c.lower().startswith("suspected") for c in categories):
            contact_mentioned = False
    raw_detected: list[str] = []
    detected_display: list[str] = []
    groups: dict[str, list[Event]] = {}
    for event in events:
        name = (event.name_zh if lang == "zh" else event.name_en) or i18n.event_type_name(
            event.type.value, lang
        )
        if name not in raw_detected:
            raw_detected.append(name)
        category = (event.category_zh if lang == "zh" else event.category_en).strip()
        display = category or name
        if not category and name in generic_near_names and event.type is EventType.NEAR_MISS:
            display = i18n.t("report.category_near_miss", lang)
        if display not in detected_display:
            detected_display.append(display)
        groups.setdefault(display, []).append(event)

    parts: list[str] = []
    for name, group in groups.items():
        has_category = any(
            (e.category_zh if lang == "zh" else e.category_en).strip() for e in group
        )
        if has_category:
            parts.append(i18n.t("report.conclusion_category", lang, name=name, n=len(group)))
        elif name in generic_near_names or name == i18n.t("report.category_near_miss", lang):
            parts.append(i18n.t("report.conclusion_near_miss", lang, n=len(group)))
        elif all(e.type is EventType.COLLISION for e in group):
            confirmed = all(e.state is ConfirmationState.CONFIRMED for e in group)
            parts.append(
                i18n.t(
                    "report.conclusion_collision_confirmed" if confirmed
                    else "report.conclusion_collision_suspected",
                    lang,
                    n=len(group),
                )
            )
        else:
            confirmed = all(e.state is ConfirmationState.CONFIRMED for e in group)
            parts.append(
                i18n.t(
                    "report.conclusion_other",
                    lang,
                    state=i18n.t("report.state_confirmed" if confirmed else "report.state_suspected", lang),
                    n=len(group),
                    name=name,
                )
            )

    if events:
        headline = "；".join(parts)
        has_collision_group = any(
            all(e.type is EventType.COLLISION for e in group) for group in groups.values()
        )
        # 只有模型描述里出现**未被否定的**接触线索、且 L4 没给出碰撞结论时，
        # 才追加“疑似车辆碰撞”。纯险情（未接触）不再追加“未确认车辆碰撞”——
        # 那会和“已确认险情…未接触”重复，读起来仍然像没结论。
        if "collision" in checked_ids and not has_collision_group and contact_mentioned:
            note = i18n.t("report.conclusion_possible_collision", lang).strip().rstrip("；; ")
            sep = "；" if lang == "zh" else "; "
            if categories:
                headline = f"{headline}{sep}{note}"
            else:
                headline = f"{note}{sep}{headline}"
    else:
        headline = i18n.t("report.conclusion_none", lang)

    if not events:
        state = i18n.t("report.state_none", lang)
    else:
        confirmed_n = sum(1 for e in events if e.state is ConfirmationState.CONFIRMED)
        if confirmed_n == len(events):
            state = i18n.t("report.state_confirmed", lang)
        elif confirmed_n:
            state = i18n.t("report.state_mixed", lang)
        else:
            state = i18n.t("report.state_suspected", lang)

    not_detected = [
        name for name in checked
        if name not in raw_detected and not (contact_mentioned and name in collision_names)
    ]
    return {
        "headline": headline,
        "state": state,
        "scope": "、".join(checked) if lang == "zh" else ", ".join(checked),
        "not_detected": "、".join(not_detected) if lang == "zh" else ", ".join(not_detected),
        "has_scope": bool(checked),
        "detected": "、".join(detected_display) if lang == "zh" else ", ".join(detected_display),
    }


def event_narrative(report: Report, event: Event, lang: str = "zh") -> dict[str, Any]:
    """单个事件的场景/周边/定性/定量叙述（全部可追溯到事件字段）。"""
    cont, window = _split_rationale(event.rationale, lang)
    if not cont:
        cont = (event.evidence.model_quotes or [""])[0] or i18n.t("report.scene_missing", lang)
    text = _text_of_event(event)
    contact = _positive_contact(text)
    entities = _entities_text(event, lang)

    m = event.evidence.measurement
    has_confirmed_collision = (
        event.state is ConfirmationState.CONFIRMED and event.type is EventType.COLLISION
    )
    category = (event.category_zh if lang == "zh" else event.category_en).strip()
    is_hazard_track = m is not None and m.method == "smallmodel_track"
    if category:
        qualitative = i18n.t("report.qualitative_category", lang, category=category)
    elif is_hazard_track:
        qualitative = i18n.t("report.qualitative_hazard", lang)
    elif has_confirmed_collision:
        qualitative = i18n.t("report.qualitative_confirmed_collision", lang)
    elif contact and (m is None or m.verdict.value != "collision"):
        qualitative = i18n.t("report.qualitative_suspected_contact", lang)
    elif event.label is EventLabel.NEAR_MISS:
        qualitative = i18n.t(
            "report.qualitative_confirmed_near"
            if event.state is ConfirmationState.CONFIRMED
            else "report.qualitative_suspected_near",
            lang,
        )
    else:
        qualitative = i18n.t("report.qualitative_suspected_event", lang)
    if event.contradictions:
        qualitative += " " + i18n.t("report.qualitative_conflict", lang)

    if m is None:
        quantitative = i18n.t("report.quant_none", lang)
    elif is_hazard_track:
        quantitative = i18n.t(
            "report.quant_smallmodel", lang,
            summary=localized_text(m.notes, lang) or "—",
        )
    else:
        quantitative = i18n.t(
            "report.quant_sentence", lang,
            method=m.method or "—",
            verdict=m.verdict.value if m.verdict else "—",
            impact=i18n.t("report.yes" if m.impact_detected else "report.no", lang),
            gap="—" if m.gap_px_end is None else f"{m.gap_px_end:.1f} px",
            conf=f"{m.confidence:.2f}" if m.confidence is not None else "—",
        )

    # hazard 事件的"周边"来自 VLM 的 surroundings 字段；不能把复核理由（window）
    # 当成周边情况——那会把"我认为它是静止的"写成"周边环境"。
    review_surroundings = ""
    if is_hazard_track:
        review_surroundings = (
            event.surroundings_zh if lang == "zh" else event.surroundings_en
        ).strip()
    sep = "；" if lang == "zh" else "; "
    surroundings = (
        i18n.t("report.surroundings_entities", lang, entities=entities)
        + (sep + review_surroundings if review_surroundings else "")
        + (sep + window if window and not is_hazard_track else "")
        + sep + i18n.t("report.surroundings_unknown", lang)
    )
    return {
        "continuous": cont,
        "window": window or i18n.t("report.scene_missing", lang),
        "location": i18n.t("report.event_location", lang, entities=entities),
        "surroundings": surroundings,
        "qualitative": qualitative,
        "quantitative": quantitative,
        "contact_mentioned": contact,
        "has_conflict": bool(event.contradictions),
    }
