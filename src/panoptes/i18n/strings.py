"""双语文案与缺翻检测（宪法 Principle IV，NON-NEGOTIABLE）。

**双语是平台级硬约束，不是"翻译功能"**：每个可见字符串必须中英双份，
页内/报告内即时切换，新增字符串时同一次提交必须补齐另一语言。

本模块是**唯一**的可见字符串来源；`audit_coverage()` 提供可执行的缺翻检测——
"如何证明两种语言都齐全"的答案是"枚举这张表，两列都非空"。
"""

from __future__ import annotations

# ---------------------------------------------------------------------------
# 事件类型（与 models.event.EventType 对齐；场景包按 extend-never-rename 扩展）
# ---------------------------------------------------------------------------
EVENT_TYPE_ZH: dict[str, str] = {
    "collision": "碰撞",
    "scratch": "刮蹭",
    "near_miss": "险情",
    "abnormal_stop": "异常停车",
}
EVENT_TYPE_EN: dict[str, str] = {
    "collision": "Collision",
    "scratch": "Scratch",
    "near_miss": "Near miss",
    "abnormal_stop": "Abnormal stop",
}

# ---------------------------------------------------------------------------
# 严重度
# ---------------------------------------------------------------------------
SEVERITY_ZH: dict[str, str] = {"high": "高", "medium": "中", "low": "低"}
SEVERITY_EN: dict[str, str] = {"high": "High", "medium": "Medium", "low": "Low"}

# ---------------------------------------------------------------------------
# 确认状态（"疑似"语义是宪法 Principle I 的产物，必须双语可见）
# ---------------------------------------------------------------------------
STATE_ZH: dict[str, str] = {"suspected": "疑似", "confirmed": "已定型"}
STATE_EN: dict[str, str] = {"suspected": "Suspected", "confirmed": "Confirmed"}

# ---------------------------------------------------------------------------
# 两级标签（宪法「评测契约」）
# ---------------------------------------------------------------------------
LABEL_ZH: dict[str, str] = {"event": "事件", "near_miss": "险情"}
LABEL_EN: dict[str, str] = {"event": "Event", "near_miss": "Near miss"}

# ---------------------------------------------------------------------------
# 通用文案
# ---------------------------------------------------------------------------
STRINGS: dict[str, tuple[str, str]] = {
    # key: (中文, English)
    "brand.name": ("九问百目", "Panoptes"),
    "brand.slogan": ("百目所视，纤毫毕现", "A hundred eyes on every frame"),
    # 报告六章
    "report.title": ("视频异常事件分析报告", "Video Anomaly Analysis Report"),
    "report.scenario_pack": ("场景包", "Scenario pack"),
    "report.language": ("语言", "Language"),
    "report.video": ("视频", "Video"),
    "report.analyzed_at": ("分析时间", "Analyzed at"),
    "report.model": ("模型", "Model"),
    # 报告基本信息 / 场景上下文
    "report.basic_info": ("报告基本信息", "Report basics"),
    "report.item": ("项目", "Item"),
    "report.value": ("内容", "Value"),
    "report.basic_duration": ("时长", "Duration"),
    "report.basic_fps": ("帧率 / 分辨率", "FPS / resolution"),
    "report.capture_time": ("拍摄时间", "Capture time"),
    "report.capture_unknown": ("未提供（视频元数据无拍摄时间）", "Not provided (no capture time in video metadata)"),
    "report.location": ("地点", "Location"),
    "report.location_unknown": ("具体地理位置未知（视频未提供 GPS/地点元数据）", "Exact location unknown (no GPS/location metadata in the video)"),
    "report.scene_type": ("场景类型", "Scene type"),
    "report.scene_traffic": ("道路交通", "Road traffic"),
    "report.scene_unknown": ("未判定（现有证据不足）", "Not determined (insufficient evidence)"),
    "report.scene_basis": ("判断依据：{basis}", "Basis: {basis}"),
    "report.scene_basis_model": ("模型连续/窗口描述，未独立核验", "model continuous/window descriptions, not independently verified"),
    "report.camera_view": ("摄像头视角", "Camera view"),
    "report.camera_dashcam": ("前向车载视角（模型描述）", "Forward dashcam view (model description)"),
    "report.camera_unknown": ("未标注", "Not labelled"),
    "report.scene_summary": ("场景概述", "Scene overview"),
    "report.scene_basis_line": ("场景判断：{scene}（{basis}）", "Scene: {scene} ({basis})"),
    "report.environment": ("环境与天气", "Environment & weather"),
    "report.environment_value": ("{road}；{weather}", "{road}; {weather}"),
    "report.road_unknown": ("道路/场所类型未标注", "Road/venue type not labelled"),
    "report.weather_unknown": ("天气/光照信息未提供", "Weather/lighting not provided"),
    "report.weather_mentioned": ("模型描述提及：{terms}", "Model description mentions: {terms}"),
    "report.overall_judgement": ("综合判断", "Overall assessment"),
    "report.overall_suspected_contact": (
        "疑似交通事故/碰撞：模型描述出现接触、追尾、撞击或气囊/骤停等碰撞线索，但 L4 定量测量未确认接触；事件类型按测量保守记为险情，需人工复核。",
        "Suspected traffic accident/collision: the model output contains contact, rear-end impact, a strike, or impact clues such as airbag deployment/rapid stop, but L4 measurement did not confirm contact. The event is conservatively classified as a near miss and needs human review.",
    ),
    "report.overall_suspected_event": (
        "疑似事件：检出了事件级候选，但定量测量尚未完成收口。",
        "Suspected event: an event-level candidate was detected, but quantitative measurement has not closed it out.",
    ),
    "report.overall_suspected_near": (
        "疑似险情：检出未接触的危险行为，未确认碰撞。",
        "Suspected near miss: risky behaviour without confirmed contact.",
    ),
    "report.overall_confirmed": (
        "碰撞已由 L4 测量收口（{n} 起）。",
        "Collision confirmed by L4 measurement ({n} event(s)).",
    ),
    "report.overall_none": (
        "未检出达到阈值的事件或险情。未检出不等于确认安全，见「已知局限」。",
        "No event or near miss reached the threshold. Not detected is not proof of safety; see Known limitations.",
    ),
    # 逐事件报告
    "report.time_location": ("时间与地点", "Time & location"),
    "report.event_time": ("事件时间", "Event time"),
    "report.event_location": (
        "画面位置：{entities}；具体地理位置未知",
        "On-screen location: {entities}; exact geographic location unknown",
    ),
    "report.no_entities": ("无可用锚定实体", "No anchored entity available"),
    "report.scene_description": ("场景描述", "Scene description"),
    "report.continuous_view": ("连续观察（P3）", "Continuous view (P3)"),
    "report.window_view": ("窗口观察（P2）", "Window view (P2)"),
    "report.scene_missing": ("现有证据未提供可用的场景描述", "No usable scene description in the available evidence"),
    "report.surroundings": ("周边情况", "Surroundings"),
    "report.surroundings_entities": ("涉事目标：{entities}", "Involved objects: {entities}"),
    "report.surroundings_unknown": (
        "其他周边目标与环境未在结构化证据中完整覆盖",
        "Other surrounding objects and environment are not fully covered by structured evidence",
    ),
    "report.source_note": (
        "场景、周边与过程描述来自模型原始输出或事件理由，未经独立核验；关键结论以人工复核为准。",
        "Scene, surroundings and process descriptions come from raw model output or event rationale and are not independently verified; critical conclusions require human review.",
    ),
    "report.qualitative": ("定性分析", "Qualitative analysis"),
    "report.qualitative_confirmed_collision": (
        "已确认碰撞：L4 测量收口为 collision。",
        "Collision confirmed: L4 measurement closed out as collision.",
    ),
    "report.qualitative_suspected_contact": (
        "疑似碰撞/交通事故：模型描述出现接触、追尾、撞击或气囊/骤停等碰撞线索，但 L4 测量未确认接触；不得据此认定责任。",
        "Suspected collision/traffic accident: the model output contains contact, rear-end impact, a strike, or impact clues such as airbag deployment/rapid stop, but L4 did not confirm contact. No liability determination.",
    ),
    "report.qualitative_suspected_event": (
        "疑似事件：事件级候选，定量测量未完成收口。",
        "Suspected event: event-level candidate; quantitative measurement incomplete.",
    ),
    "report.qualitative_suspected_near": (
        "疑似险情：未确认接触的危险行为。",
        "Suspected near miss: risky behaviour without confirmed contact.",
    ),
    "report.qualitative_conflict": (
        "模型窗口描述与连续描述存在冲突，已并列展示并按 P3 连续版优先；冲突本身不构成事故确认。",
        "The window description and continuous description conflict; both are shown and the P3 continuous version takes precedence. The conflict itself does not confirm an accident.",
    ),
    "report.quantitative": ("定量分析", "Quantitative analysis"),
    "report.yes": ("是", "Yes"),
    "report.no": ("否", "No"),
    "report.quant_sentence": (
        "方法：{method}；测量结论：{verdict}；冲击转折：{impact}；终点间隙：{gap}；测量置信度：{conf}。",
        "Method: {method}; verdict: {verdict}; impact turn: {impact}; final gap: {gap}; measurement confidence: {conf}.",
    ),
    "report.quant_none": (
        "该事件没有可用的 L4 定量测量；因此只能标记为疑似。",
        "No usable L4 quantitative measurement; the event can only remain suspected.",
    ),
    "report.raw_rationale": ("原始判定理由", "Original rationale"),
    # 执行摘要
    "summary.conclusion": ("结构化计数", "Structured counts"),
    "summary.detected": ("检测到 {n_event} 起事件、{n_near} 起险情", "Detected {n_event} event(s), {n_near} near-miss(es)"),
    "summary.count_note": (
        "（事件级/险情级是按 L4 测量收口的保守计数，不替代上面的综合判断）",
        "(Event/near-miss counts are conservative labels from L4 measurement and do not replace the overall assessment above.)",
    ),
    "summary.none_detected": (
        "未检出事件。**注意：未检出不等于没有**——本条视频的假阳率基线与本档配置的有效性对照见参照窗章节。",
        "No events detected. **Note: not-detected does not mean absent** — see the control-window section for this video's false-positive baseline and this tier's validity evidence.",
    ),
    "summary.overall_confidence": ("整体置信度", "Overall confidence"),
    "summary.timeline_oneline": ("一句话时间线", "One-line timeline"),
    # 时间线
    "timeline.header": ("时刻", "Time"),
    "timeline.type": ("类型", "Type"),
    "timeline.entities": ("涉事目标", "Entities"),
    "timeline.confidence": ("置信度", "Confidence"),
    # 证据链
    "evidence.frames": ("证据帧", "Evidence frames"),
    "evidence.measurement": ("定量测量", "Quantitative measurement"),
    "evidence.model_quotes": ("模型原话", "Model statements"),
    "evidence.method": ("方法", "Method"),
    "evidence.gap_end": ("终点间隙(px)", "Final gap (px)"),
    "evidence.impact": ("冲击转折", "Impact turn detected"),
    "evidence.state": ("状态", "State"),
    "evidence.contradictions": ("测量与模型口供的冲突", "Conflicts between measurement and model"),
    # 已知局限
    "limitations.title": ("已知局限", "Known limitations"),
    "limitations.none": ("无（本次分析未触发任何降级或跳过）", "None (no degradation or skip occurred)"),
    "limitations.skipped_stage": ("阶段 {stage} 因预算未执行", "Stage {stage} was not executed (budget)"),
    "limitations.suspected_pending": (
        "事件 {event_id} 的定量测量未完成，仅标记为疑似",
        "Event {event_id} is marked suspected only — quantitative measurement incomplete",
    ),
    "limitations.missing_evidence": (
        "事件 {event_id} 缺少证据三元组的 {missing}，未进入正文",
        "Event {event_id} lacks evidence part(s) {missing} and was excluded from the main body",
    ),
    "limitations.artifact": ("伪影嫌疑：{desc}", "Suspected artifact: {desc}"),
    "limitations.low_resolution": ("源分辨率不足（{res}），放大受源上限约束", "Low source resolution ({res}); upscaling bounded by the source"),
    # 参数与成本
    "cost.header": ("参数与成本", "Parameters & Cost"),
    "cost.window_params": ("窗口参数", "Window parameters"),
    "cost.prompt_versions": ("提示词版本", "Prompt versions"),
    "cost.calls": ("模型调用次数", "Model calls"),
    "cost.input_tokens": ("输入 token", "Input tokens"),
    "cost.output_tokens": ("输出 token", "Output tokens"),
    "cost.total_time": ("总耗时", "Total time"),
    "cost.cache_hits": ("缓存命中窗口", "Cached windows"),
    "cost.degradations": ("降级记录", "Degradation log"),
    "cost.no_degradation": ("无降级", "No degradation"),
    # 人工复核
    "review.title": ("人工复核建议", "Human review recommendations"),
    "review.disclaimer": (
        "本报告只提供初步线索，供人工复核参考，不构成任何责任认定。",
        "This report provides preliminary leads for human review only and does not constitute any determination of liability.",
    ),
    "review.suggest": ("建议重点复核 {t}s 附近（{reason}）", "Recommend reviewing around {t}s ({reason})"),
    "review.reason_contact_est": ("接触时刻为估计值", "contact time is an estimate"),
    "review.reason_low_confidence": ("置信度偏低", "low confidence"),
    "review.reason_suspected": ("仅判定为疑似", "suspected only"),
    "review.reason_artifact": ("存在伪影嫌疑", "artifact suspected"),
    # 对照窗
    "control.header": ("对照窗与假阳率基线", "Control windows & false-positive baseline"),
    "control.baseline": ("假阳率基线", "False-positive baseline"),
    "control.positive_control": ("阳性对照是否通过", "Positive control passed"),
    "control.not_run": ("未运行", "Not run"),
    # CLI 与错误
    "cli.analyzing": ("开始分析", "Analyzing"),
    "cli.stage": ("阶段", "Stage"),
    "cli.done": ("分析完成", "Analysis complete"),
    "cli.out_dir": ("产物目录", "Output directory"),
    "cli.events_found": ("事件数", "Events"),
    "err.video_unreadable": ("输入不可解码或缺少视频流", "Input is undecodable or has no video stream"),
    "err.payload_limit": ("载荷超上限（请减帧而非放大载荷）", "Payload over limit (reduce frames, do not enlarge payload)"),
    "err.budget_exhausted": ("预算已耗尽且降级链用尽", "Budget exhausted and degradation chain fully applied"),
    "err.parse_failed_all": ("全部分析窗解析失败——无法得出任何结论", "All windows failed to parse — no conclusion can be drawn"),
    "err.llm_unavailable": ("模型网关不可用", "Model gateway unavailable"),
}

# 事件处置指引（按类型给默认建议；场景包可按 extend-never-rename 覆盖）
GUIDANCE_ZH: dict[str, str] = {
    "collision": "建议人工复核接触时刻与涉事车辆，结合原始视频确认。",
    "scratch": "建议人工复核刮蹭发生时刻与接触部位。",
    "near_miss": "险情未发生接触，建议关注该时段的驾驶/通行行为。",
    "abnormal_stop": "建议复核异常停车原因（故障、违停或排队）。",
}
GUIDANCE_EN: dict[str, str] = {
    "collision": "Recommend human review of the contact moment and involved vehicles against the source video.",
    "scratch": "Recommend human review of the scratch moment and contact area.",
    "near_miss": "No contact occurred; recommend reviewing the traffic behaviour in this period.",
    "abnormal_stop": "Recommend reviewing the cause of the abnormal stop (breakdown, illegal parking, or queueing).",
}


def t(key: str, lang: str = "zh", **fmt) -> str:
    """取文案并做占位符替换；缺 key 时**显式报错**而不是静默回退（防缺翻被掩盖）。"""
    if key not in STRINGS:
        raise KeyError(f"文案 key 不存在：{key}（新增字符串必须在 STRINGS 中双语登记）")
    zh, en = STRINGS[key]
    raw = zh if lang == "zh" else en
    if not raw:
        raise KeyError(f"文案 {key} 缺少 {'中文' if lang == 'zh' else 'English'} 版本")
    return raw.format(**fmt) if fmt else raw


def event_type_name(value: str, lang: str = "zh") -> str:
    table = EVENT_TYPE_ZH if lang == "zh" else EVENT_TYPE_EN
    return table.get(value, value)


def severity_name(value: str, lang: str = "zh") -> str:
    table = SEVERITY_ZH if lang == "zh" else SEVERITY_EN
    return table.get(value, value)


def state_name(value: str, lang: str = "zh") -> str:
    table = STATE_ZH if lang == "zh" else STATE_EN
    return table.get(value, value)


def label_name(value: str, lang: str = "zh") -> str:
    table = LABEL_ZH if lang == "zh" else LABEL_EN
    return table.get(value, value)


def guidance(value: str, lang: str = "zh") -> str:
    table = GUIDANCE_ZH if lang == "zh" else GUIDANCE_EN
    return table.get(value, "")


def audit_coverage() -> dict:
    """缺翻检测：枚举全部可见字符串与词表，报告缺失项（SC-009 的可执行证明）。

    Returns:
        {"ok": bool, "missing": [(kind, key, lang), ...], "total": int}
    """
    missing: list[tuple[str, str, str]] = []
    total = 0

    for key, (zh, en) in STRINGS.items():
        for lang, val in (("zh", zh), ("en", en)):
            total += 1
            if not val or not str(val).strip():
                missing.append(("string", key, lang))

    for kind, zh_tab, en_tab in (
        ("event_type", EVENT_TYPE_ZH, EVENT_TYPE_EN),
        ("severity", SEVERITY_ZH, SEVERITY_EN),
        ("state", STATE_ZH, STATE_EN),
        ("label", LABEL_ZH, LABEL_EN),
        ("guidance", GUIDANCE_ZH, GUIDANCE_EN),
    ):
        keys = set(zh_tab) | set(en_tab)
        for key in sorted(keys):
            for lang, tab in (("zh", zh_tab), ("en", en_tab)):
                total += 1
                if not tab.get(key):
                    missing.append((kind, key, lang))

    return {"ok": not missing, "missing": missing, "total": total}
