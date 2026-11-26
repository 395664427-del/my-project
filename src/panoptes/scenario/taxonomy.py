"""报告结论分类：把事件文本映射成“事故/风险 + 事故形态 + 当事方”。

**领域词表全部来自场景包**（宪法 Principle VII）；本模块只做通用匹配与拼装。
法律口径：
- 事故形态采用公安交管常见口径（碰撞/刮擦/碾压/翻车/坠车/爆炸/失火等），
  细分正面/侧面/追尾、同向/对向刮擦；
- 当事方采用机动车—机动车 / 机动车—非机动车 / 机动车—行人 / 单方 / 固定物；
- 人员伤亡与财产损失属《道路交通事故处理程序规定》第三条的后果分类，
  视频无法判定，结论只写“待现场核实”，不得猜测。
"""

from __future__ import annotations

from ..i18n import strings as i18n
from ..models.event import ConfirmationState, Event, EventType
from ..models.evidence import MeasurementValidity
from .schema import AccidentTaxonomy, ScenarioPack, TaxonomyForm, TaxonomyParty

_NEGATIONS = (
    "未", "无", "没有", "避免", "险些", "差点", "非", "不构成",
    "not ", "no ", "avoid", "without", "nearly ",
)

#: 测量轨迹类别 → 当事方。以 L4 选中的轨迹对为准，不让模型文本里的
#: 旁观行人/路边车辆把两车碰撞改写成"机动车—行人碰撞"。
_VEHICLE_CLASSES = {"car", "van", "truck", "bus"}
_MOTORCYCLE_CLASSES = {"motorcycle"}
_NONMOTOR_CLASSES = {"bicycle", "e_bike", "rider", "tricycle"}
_PERSON_CLASSES = {"person", "fallen_person"}

#: 确定性轨迹形态 → 场景包词表 id。测量优先于 VLM 文本。
_IMPACT_FORM = {
    "rear_end": "rear_end",
    "barrier": "fixed_object",
    "rollover": "rollover",
    "single_vehicle": "collision",
}
_IMPACT_PARTY = {
    "rear_end": "vehicle_vehicle",
    "barrier": "fixed",
    "rollover": "single",
    "single_vehicle": "single",
}

#: 实体描述里与轨迹类别对应的车型/角色词，用于把"画面右侧的行人"这类
#: 旁观实体从当事方描述里剔除。
_CLASS_DESC_TOKENS: dict[str, tuple[str, ...]] = {
    "car": ("轿车", "小汽车", "汽车", "越野车", "车辆", "出租车", "网约车", "suv", "mpv",
            "car", "sedan", "taxi", "vehicle"),
    "van": ("面包车", "mpv", "商务车", "van", "minivan"),
    "truck": ("货车", "卡车", "渣土车", "truck", "lorry"),
    "bus": ("客车", "公交车", "大巴", "bus", "coach"),
    "motorcycle": ("摩托车", "机车", "motorcycle", "motorbike"),
    "bicycle": ("自行车", "单车", "bicycle", "bike"),
    "e_bike": ("电动车", "电动自行车", "e-bike", "ebike", "scooter"),
    "rider": ("骑手", "外卖员", "快递员", "rider", "cyclist"),
    "tricycle": ("三轮车", "tricycle", "three-wheeler"),
    "person": ("行人", "路人", "步行者", "pedestrian", "person", "walker"),
    "fallen_person": ("行人", "倒地", "pedestrian", "person"),
}


def _text(event: Event) -> str:
    parts = [
        event.name_zh, event.name_en, event.rationale,
        event.observation_zh, event.observation_en,
        event.surroundings_zh, event.surroundings_en,
        event.source_zh, event.source_en,
        event.guidance_zh, event.guidance_en,
        " ".join(str(getattr(e, "desc", "")) for e in event.entities),
        " ".join(str(q) for q in event.evidence.model_quotes),
    ]
    return "\n".join(p for p in parts if p)


def _hit(text: str, keywords: list[str]) -> bool:
    """关键词命中，且排除“未碰撞/避免追尾/no collision”这类否定语境。"""
    lower = text.casefold()
    for kw in keywords:
        needle = str(kw or "").strip().casefold()
        if not needle:
            continue
        start = 0
        while True:
            idx = lower.find(needle, start)
            if idx < 0:
                break
            prefix = lower[max(0, idx - 12):idx]
            if not any(neg in prefix for neg in _NEGATIONS):
                return True
            start = idx + len(needle)
    return False


def _match_form(tax: AccidentTaxonomy, text: str) -> TaxonomyForm | None:
    for form in tax.forms:
        if _hit(text, list(form.keywords_zh) + list(form.keywords_en)):
            return form
    return None


def _match_party(tax: AccidentTaxonomy, text: str, event: Event) -> TaxonomyParty | None:
    # 测量对象优先：L4 选中了哪两条轨迹，就按哪两条轨迹定当事方。
    # 固定机位画面里常有旁观行人/停放车辆，模型复述里也可能提到它们；
    # 若按文本先命中"行人"，两车碰撞会被写成"机动车—行人碰撞"（实测回归）。
    labels = _pair_labels(event)
    measured = _party_from_pair(tax, labels)
    if measured is not None:
        return measured
    if event.evidence.measurement is not None and labels:
        # 有测量轨迹对但类别不在词表里：这是"未知"，不是"没测到"。
        # 继续扫文本会把旁观行人/无关车辆写进结论；按 FR-041 留待定。
        return None
    for party in tax.parties:
        if _hit(text, list(party.keywords_zh) + list(party.keywords_en)):
            return party
    if event.type in (EventType.COLLISION, EventType.SCRATCH) or len(event.entities) >= 2:
        return _by_id(tax.parties, "vehicle_vehicle")
    return None


def _pair_labels(event: Event) -> list[str]:
    measurement = event.evidence.measurement
    return [
        str(label or "").strip().lower()
        for label in (getattr(measurement, "pair_labels", []) or [])
    ]


def _party_from_pair(
    tax: AccidentTaxonomy, labels: list[str]
) -> TaxonomyParty | None:
    """按 L4 轨迹对的类别确定当事方；类别不全/未知时返回 None（回退文本）。"""
    if len(labels) != 2 or any(not label for label in labels):
        return None
    a, b = labels
    both = {a, b}
    motor = _VEHICLE_CLASSES | _MOTORCYCLE_CLASSES

    if both <= _VEHICLE_CLASSES:
        return _by_id(tax.parties, "vehicle_vehicle")
    if "motorcycle" in both and (both - _MOTORCYCLE_CLASSES) <= _VEHICLE_CLASSES:
        return _by_id(tax.parties, "motorcycle")
    if both <= motor:
        # 摩托车与摩托车：同属机动车，按机动车—机动车处理。
        return _by_id(tax.parties, "vehicle_vehicle")
    if both & _PERSON_CLASSES and (both & motor):
        return _by_id(tax.parties, "pedestrian")
    if both & _NONMOTOR_CLASSES and (both & motor):
        return _by_id(tax.parties, "nonmotor")
    return None


def _desc_matches_pair(desc: str, labels: list[str]) -> bool:
    tokens = [
        token
        for label in labels
        for token in _CLASS_DESC_TOKENS.get(label, ())
    ]
    low = desc.casefold()
    return any(token.casefold() in low for token in tokens)



def _by_id(items, item_id: str):
    for item in items:
        if item.id == item_id:
            return item
    return None


def _subject(
    party: TaxonomyParty | None,
    form: TaxonomyForm | None,
    lang: str,
    actors: str = "",
    relation: str = "",
) -> str:
    p = (party.name_zh if lang == "zh" else party.name_en) if party else ""
    f = (form.name_zh if lang == "zh" else form.name_en) if form else ""
    if p and f:
        subject = f"{p}{f}" if lang == "zh" else f"{p} {f}"
    else:
        subject = p or f
    details = [x for x in (relation, actors) if x]
    if not subject or not details:
        return subject
    joined = "；".join(details) if lang == "zh" else "; ".join(details)
    # 形态名本身常带括号（"碰撞（形态待定）"）：把运动关系/当事方放进同一括号，
    # 避免出现"碰撞（形态待定）（行驶车辆 × 静止车辆）"这种括号套括号。
    if lang == "zh" and subject.endswith("）"):
        return f"{subject[:-1]}；{joined}）"
    if lang != "zh" and subject.endswith(")"):
        return f"{subject[:-1]}; {joined})"
    return f"{subject}（{joined}）" if lang == "zh" else f"{subject} ({joined})"


def _entity_desc(entity, lang: str) -> str:
    desc = str(getattr(entity, "desc", "") or "").strip()
    if " / " in desc:
        zh, en = desc.split(" / ", 1)
        desc = zh if lang == "zh" else en
    return desc.strip()


def _actors(event: Event, party: TaxonomyParty | None, lang: str) -> str:
    """从**已锚定的实体描述**里挑出最可能的当事双方，写成 `A × B`。

    只做展示层的挑选，不改变分类码：分类码仍是 `<type>:<form>:<party>`。
    选不出两个实体就返回空串，绝不用“车辆A/车辆B”这类占位名冒充具体当事方。
    """
    descs = [d for d in (_entity_desc(e, lang) for e in event.entities) if d]
    if not descs:
        return ""
    # 有测量轨迹对时，只允许与轨迹类别相符的实体进入"当事方"描述：
    # 车—车碰撞不能把画面里旁观的行人写成碰撞双方之一。
    pair = _pair_labels(event)
    if pair:
        descs = [d for d in descs if _desc_matches_pair(d, pair)]
        if not descs:
            return ""

    party_keywords = list(party.keywords_zh + party.keywords_en) if party else []
    primary = next(
        (d for d in descs if any(k.casefold() in d.casefold() for k in party_keywords)),
        "",
    )
    if not primary:
        primary = descs[0]
    others = [d for d in descs if d != primary]

    if party is not None and party.id in ("pedestrian", "nonmotor", "motorcycle"):
        # 非机动车/行人事件：第二方优先取车辆描述，避免把同属非机动车的两辆
        # 自行车拼成“机动车—非机动车”。
        vehicle_keywords = (
            "车", "car", "truck", "bus", "van", "mpv", "suv", "sedan", "vehicle", "taxi"
        )
        second = next(
            (d for d in others if any(k.casefold() in d.casefold() for k in vehicle_keywords)),
            others[0] if others else "",
        )
    else:
        second = others[0] if others else ""

    picked = [d for d in (primary, second) if d]
    if not picked:
        return ""
    # 多当事方分类只写双方都识别到的情况；只有一个实体时宁可省略，
    # 也不能把同框的某一辆车写成“碰撞双方”。单方事故除外（只有一个当事方）。
    needs_two = event.type in (EventType.COLLISION, EventType.SCRATCH) or (
        party is not None
        and party.id in ("vehicle_vehicle", "nonmotor", "pedestrian", "motorcycle", "fixed")
    )
    if needs_two and len(picked) < 2:
        return ""
    # 描述过长会把结论挤成一段散文；截到可读长度，保留车型/颜色锚点。
    limit = 28 if lang == "zh" else 52
    picked = [d if len(d) <= limit else d[: limit - 1] + "…" for d in picked]
    return " × ".join(picked)


def _motion_relation(event: Event, lang: str) -> str:
    """用测量轨迹的运动状态写出"行驶车辆 × 静止/停放车辆"。

    只在**双方都是机动车**、且接触前一方在动、另一方静止时给出。这样
    "行驶车辆撞上路边停放车辆"能从结论直接读出来，而不是只写"车辆碰撞"。
    运动状态来自 L4 的接触前轨迹位移，不用于责任认定。
    """
    if event.type not in (EventType.COLLISION, EventType.SCRATCH):
        return ""
    m = event.evidence.measurement
    roles = [
        str(role or "").strip().lower()
        for role in (getattr(m, "track_motion", []) or [])
    ]
    labels = _pair_labels(event)
    if len(roles) != 2 or len(labels) != 2:
        return ""
    motor = _VEHICLE_CLASSES | _MOTORCYCLE_CLASSES
    moving_vehicle = any(
        role == "moving" and label in motor
        for role, label in zip(roles, labels, strict=False)
    )
    stationary_vehicle = any(
        role == "stationary" and label in motor
        for role, label in zip(roles, labels, strict=False)
    )
    if not (moving_vehicle and stationary_vehicle):
        return ""
    return (
        "行驶车辆 × 静止/停放车辆"
        if lang == "zh"
        else "moving vehicle × stationary/parked vehicle"
    )


def _contact_note(event: Event, lang: str) -> str:
    """接触状态措辞：测量无效时不得写“未接触”（P0-4 / 宪法 I、V）。"""
    measurement = event.evidence.measurement
    if measurement is not None and measurement.validity is MeasurementValidity.INVALID:
        return i18n.t("taxonomy.contact_undetermined", lang)
    return i18n.t("taxonomy.no_contact", lang)


def classify_event(event: Event, pack: ScenarioPack) -> tuple[str, str, str]:
    """返回 `(category_zh, category_en, code)`；场景包没有词表时返回空串。"""
    tax = pack.taxonomy
    if tax is None:
        return "", "", ""

    text = _text(event)
    measured = event.evidence.measurement
    impact_kind = str(getattr(measured, "impact_kind", "") or "")
    # 确定性轨迹给出的形态优先于 VLM 文本：文本没写“撞护栏/翻车/追尾”时，
    # 不能把已测到的单方事故降级成“形态待定”或“未接触”。
    form = _by_id(tax.forms, _IMPACT_FORM.get(impact_kind, "")) or _match_form(tax, text)
    if event.type is EventType.NEAR_MISS:
        # 险情按定义“未接触”：即使 VLM 复述里出现“碰撞/追尾”等词，也不把
        # 形态升级成接触类事故；否则报告会出现“未接触的追尾碰撞”这种自相矛盾。
        form = _by_id(tax.forms, "near_conflict") or form
    elif form is not None and not form.contact and event.type in (
        EventType.COLLISION, EventType.SCRATCH
    ):
        # 事件类型已表示接触（碰撞/刮擦）时，不能因为文本里出现“横穿/贴近”
        # 就把形态降级成“近距冲突”——接触类事件优先用接触形态。
        form = _by_id(tax.forms, "collision") or form
    party = _by_id(tax.parties, _IMPACT_PARTY.get(impact_kind, "")) or _match_party(
        tax, text, event
    )
    pair_labels = _pair_labels(event)
    party_pending = (
        event.evidence.measurement is not None
        and bool(pair_labels)
        and party is None
    )
    # 当事方未知时不要用实体描述硬凑 A×B；宁可写“当事方待定”。
    actors_zh = "" if party_pending else _actors(event, party, "zh")
    actors_en = "" if party_pending else _actors(event, party, "en")
    relation_zh = _motion_relation(event, "zh")
    relation_en = _motion_relation(event, "en")
    if party_pending:
        relation_zh = relation_zh or i18n.t("taxonomy.party_pending", "zh")
        relation_en = relation_en or i18n.t("taxonomy.party_pending", "en")

    generic_name = (event.name_zh or "") in ("", "险情", "事件")
    generic_name_en = (event.name_en or "") in ("", "Near miss", "Event")

    # 逆行/抛洒物/路面障碍/违停等有具体事件名的场景：结论直接用事件名，
    # 不拿 VLM 复述里的“vehicle/collision”等词去拼事故形态（容易把抛洒物说成撞车）。
    if event.type not in (EventType.COLLISION, EventType.SCRATCH) and (
        not generic_name or not generic_name_en
    ):
        subject_zh = event.name_zh or event.name_en
        subject_en = event.name_en or event.name_zh
        if actors_zh:
            subject_zh = f"{subject_zh}（{actors_zh}）"
        if actors_en:
            subject_en = f"{subject_en} ({actors_en})"
        key = (
            "taxonomy.confirmed_event"
            if event.state is ConfirmationState.CONFIRMED
            else "taxonomy.risk"
        )
        return (
            i18n.t(
                key, "zh", prefix=tax.risk_prefix_zh, subject=subject_zh,
                no_contact=_contact_note(event, "zh"),
            ),
            i18n.t(
                key, "en", prefix=tax.risk_prefix_en, subject=subject_en,
                no_contact=_contact_note(event, "en"),
            ),
            f"{event.type.value}:named",
        )

    # 只有碰撞/刮擦才由“接触”语义；险情即使被 L4 收口也仍然是“未接触”。
    contact = event.type in (EventType.COLLISION, EventType.SCRATCH)
    if event.type is not EventType.NEAR_MISS and form is not None and form.contact:
        contact = True
    if event.state is ConfirmationState.CONFIRMED and event.type in (
        EventType.COLLISION, EventType.SCRATCH
    ):
        contact = True

    if form is None and event.type in (EventType.COLLISION, EventType.SCRATCH):
        form = _by_id(tax.forms, "collision")

    if not contact:
        subject_zh = _subject(
            party, form, "zh", actors_zh, relation=relation_zh
        ) or i18n.t("taxonomy.generic_near", "zh")
        subject_en = _subject(
            party, form, "en", actors_en, relation=relation_en
        ) or i18n.t(
            "taxonomy.generic_near", "en"
        )
        confirmed_near = (
            event.state is ConfirmationState.CONFIRMED
            and event.type is EventType.NEAR_MISS
        )
        key = "taxonomy.confirmed_near" if confirmed_near else "taxonomy.risk"
        zh = i18n.t(
            key, "zh", prefix=tax.risk_prefix_zh, subject=subject_zh,
            no_contact=_contact_note(event, "zh"),
        )
        en = i18n.t(
            key, "en", prefix=tax.risk_prefix_en, subject=subject_en,
            no_contact=_contact_note(event, "en"),
        )
        code = f"{event.type.value}:{form.id if form else 'unknown'}:{party.id if party else 'unknown'}"
        return zh, en, code

    subject_zh = _subject(
        party, form, "zh", actors_zh, relation=relation_zh
    ) or (
        ("" if generic_name else (event.name_zh or ""))
        or i18n.t("taxonomy.generic_vehicle", "zh")
    )
    subject_en = _subject(
        party, form, "en", actors_en, relation=relation_en
    ) or (
        ("" if generic_name_en else (event.name_en or ""))
        or i18n.t("taxonomy.generic_vehicle", "en")
    )
    confirmed = event.state is ConfirmationState.CONFIRMED
    if confirmed:
        zh = i18n.t("taxonomy.confirmed", "zh", prefix=tax.accident_prefix_zh, subject=subject_zh)
        en = i18n.t("taxonomy.confirmed", "en", prefix=tax.accident_prefix_en, subject=subject_en)
    else:
        prefix_en = tax.accident_prefix_en
        prefix_en = prefix_en[:1].lower() + prefix_en[1:] if prefix_en else prefix_en
        m = event.evidence.measurement
        pending_key = (
            "taxonomy.pending_review_l4"
            if (
                m is not None
                and m.verdict.value == "collision"
                and m.confidence < 0.5
            )
            else "taxonomy.pending_l4"
        )
        zh = i18n.t(
            "taxonomy.suspected", "zh", prefix=tax.accident_prefix_zh, subject=subject_zh,
            pending=i18n.t(pending_key, "zh"),
        )
        en = i18n.t(
            "taxonomy.suspected", "en", prefix=prefix_en, subject=subject_en,
            pending=i18n.t(pending_key, "en"),
        )
    code = f"{event.type.value}:{form.id if form else 'unknown'}:{party.id if party else 'unknown'}"
    return zh, en, code
