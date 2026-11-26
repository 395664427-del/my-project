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
STATE_ZH: dict[str, str] = {
    "suspected": "疑似",
    "confirmed": "已确认",
    "measurement_invalid": "测量无效",
}
STATE_EN: dict[str, str] = {
    "suspected": "Suspected",
    "confirmed": "Confirmed",
    "measurement_invalid": "Measurement invalid",
}

# ---------------------------------------------------------------------------
# 008 感知：相机模式 / 场景类型 / 标定 / 测量有效性 / 碰撞后证据
# ---------------------------------------------------------------------------
CAMERA_MODE_ZH: dict[str, str] = {
    "fixed": "固定机位",
    "dashcam": "车载/行车记录仪",
    "ptz": "云台/可变视角",
    "drone": "无人机",
    "handheld": "手持/移动",
    "unknown": "未判定",
}
CAMERA_MODE_EN: dict[str, str] = {
    "fixed": "Fixed camera",
    "dashcam": "Dashcam",
    "ptz": "PTZ / variable view",
    "drone": "Drone",
    "handheld": "Handheld",
    "unknown": "Undetermined",
}
SCENE_TYPE_ZH: dict[str, str] = {
    "intersection": "路口",
    "highway": "高速/快速路",
    "tunnel": "隧道",
    "parking": "停车场",
    "other": "其他道路场景",
    "unknown": "未识别",
}
SCENE_TYPE_EN: dict[str, str] = {
    "intersection": "Intersection",
    "highway": "Highway / expressway",
    "tunnel": "Tunnel",
    "parking": "Parking area",
    "other": "Other road scene",
    "unknown": "Undetermined",
}
CALIBRATION_STATUS_ZH: dict[str, str] = {
    "uncalibrated": "未标定",
    "valid": "标定有效",
    "invalid": "标定无效",
}
CALIBRATION_STATUS_EN: dict[str, str] = {
    "uncalibrated": "Uncalibrated",
    "valid": "Calibration valid",
    "invalid": "Calibration invalid",
}
MEASUREMENT_VALIDITY_ZH: dict[str, str] = {
    "valid": "测量有效",
    "invalid": "测量无效",
    "unknown": "测量未完成",
}
MEASUREMENT_VALIDITY_EN: dict[str, str] = {
    "valid": "Measurement valid",
    "invalid": "Measurement invalid",
    "unknown": "Measurement not completed",
}
INVALID_REASON_ZH: dict[str, str] = {
    "identity_not_distinct": "身份不可分（两个轨迹落在同一物体上）",
    "scale_jump": "尺度跳变（疑似跟踪身份切换）",
    "insufficient_track_coverage": "跟踪覆盖不足",
    "gap_scan_degenerate": "间隙扫描退化（夜间/低对比度/目标过小）",
    "calibration_missing": "标定缺失",
    "camera_motion_uncompensated": "相机运动未补偿",
    "model_unavailable": "感知模型不可用",
    "budget_skipped": "预算不足，测量被跳过",
}
INVALID_REASON_EN: dict[str, str] = {
    "identity_not_distinct": "Identity not distinct (two tracks on the same object)",
    "scale_jump": "Scale jump (suspected ID switch)",
    "insufficient_track_coverage": "Insufficient track coverage",
    "gap_scan_degenerate": "Gap scan degenerate (night / low contrast / small target)",
    "calibration_missing": "Calibration missing",
    "camera_motion_uncompensated": "Camera motion not compensated",
    "model_unavailable": "Perception model unavailable",
    "budget_skipped": "Budget exhausted; measurement skipped",
}
POST_IMPACT_CUE_ZH: dict[str, str] = {
    "deceleration": "碰撞后急减速",
    "yaw_change": "碰撞后偏航/转向突变",
    "fall_aspect": "碰撞后倒地（长宽比塌缩）",
    "stop": "碰撞后停止",
    "debris": "抛洒物/碎片",
    "sustained_contact": "持续接触（两车贴零且仍在运动）",
    "loss_of_control": "失控（航向/横向大幅突变）",
}
POST_IMPACT_CUE_EN: dict[str, str] = {
    "deceleration": "Post-impact deceleration",
    "yaw_change": "Post-impact yaw change",
    "fall_aspect": "Post-impact fall (aspect collapse)",
    "stop": "Post-impact stop",
    "debris": "Debris / scattered objects",
    "sustained_contact": "Sustained contact (boxes stay merged while both move)",
    "loss_of_control": "Loss of control (large heading/lateral change)",
}

# ---------------------------------------------------------------------------
# 两级标签（宪法「评测契约」）
# ---------------------------------------------------------------------------
LABEL_ZH: dict[str, str] = {"event": "事件", "near_miss": "险情"}
LABEL_EN: dict[str, str] = {"event": "Event", "near_miss": "Near miss"}

# ---------------------------------------------------------------------------
# 012 深推理：题型 / 覆盖模式 / 槽位状态 / 终止原因 / 事件链标签
# ---------------------------------------------------------------------------
QUESTION_TYPE_ZH: dict[str, str] = {
    "T1": "实体与属性",
    "T2": "时序定位",
    "T3": "状态变化",
    "T4": "计数",
    "T5": "前因后果",
    "T6": "假前提核查",
    "T7": "关系判断",
    "T8": "开放叙述",
}
QUESTION_TYPE_EN: dict[str, str] = {
    "T1": "Entity and attribute",
    "T2": "Temporal localization",
    "T3": "State change",
    "T4": "Counting",
    "T5": "Cause and effect",
    "T6": "False-premise check",
    "T7": "Relation",
    "T8": "Open narration",
}

COVERAGE_MODE_ZH: dict[str, str] = {"fine": "细看", "index_only": "仅索引"}
COVERAGE_MODE_EN: dict[str, str] = {"fine": "Watched", "index_only": "Index only"}

SLOT_STATUS_ZH: dict[str, str] = {
    "open": "待取证",
    "filled": "已取证",
    "insufficient": "证据不足",
    "contradicted": "被反证",
}
SLOT_STATUS_EN: dict[str, str] = {
    "open": "Open",
    "filled": "Filled",
    "insufficient": "Insufficient",
    "contradicted": "Contradicted",
}

TERMINATION_ZH: dict[str, str] = {
    "sufficient": "证据足够",
    "budget": "预算触顶",
    "low_gain": "新增证据不足",
    "oscillation": "候选来回摆动",
    "failed": "执行失败",
    "cancelled": "已取消",
}
TERMINATION_EN: dict[str, str] = {
    "sufficient": "Sufficient evidence",
    "budget": "Budget exhausted",
    "low_gain": "Low marginal gain",
    "oscillation": "Candidate oscillation",
    "failed": "Failed",
    "cancelled": "Cancelled",
}

CHAIN_RELATION_ZH: dict[str, str] = {
    "before": "在此之前",
    "after": "在此之后",
    "same_entity": "同一实体（外观连续）",
    "triggers": "导致",
}
CHAIN_RELATION_EN: dict[str, str] = {
    "before": "Before",
    "after": "After",
    "same_entity": "Same entity (appearance continuity)",
    "triggers": "Triggers",
}

EVIDENCE_KIND_ZH: dict[str, str] = {"observed": "观察到", "inferred": "推断"}
EVIDENCE_KIND_EN: dict[str, str] = {"observed": "Observed", "inferred": "Inferred"}

# ---------------------------------------------------------------------------
# 通用文案
# ---------------------------------------------------------------------------
STRINGS: dict[str, tuple[str, str]] = {
    # key: (中文, English)
    "brand.name": ("Video Arts", "Video Arts"),
    "brand.slogan": ("每一眼，都有据可查", "Every frame, accounted for."),
    # 标注视频 HUD（烧进画面的文字）：**并排双语**，一次渲染两种读者都能读，
    # 不做"再渲一遍另一种语言"——解码是这块的主要成本，双份渲染等于双倍开销。
    "annot.measure_target": ("测量目标", "Measure target"),
    "annot.contact": ("接触", "Contact"),
    # 报告六章
    "report.title": ("视频异常事件分析报告", "Video Anomaly Analysis Report"),
    "report.scenario_pack": ("场景包", "Scenario pack"),
    "report.language": ("语言", "Language"),
    "report.video": ("视频", "Video"),
    "report.frames": ("帧", "frames"),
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
    "report.scene_basis_line": ("{scene}（{basis}）", "{scene} ({basis})"),
    "report.environment": ("环境与天气", "Environment & weather"),
    "report.environment_value": ("{road}；{weather}", "{road}; {weather}"),
    "report.road_unknown": ("道路/场所类型未标注", "Road/venue type not labelled"),
    "report.weather_unknown": ("天气/光照信息未提供", "Weather/lighting not provided"),
    "report.weather_mentioned": ("模型描述提及：{terms}", "Model description mentions: {terms}"),
    "report.overall_judgement": ("综合判断", "Overall assessment"),
    "report.overall_suspected_contact": (
        "疑似交通事故/碰撞：模型/窗口描述出现接触、追尾、撞击或气囊/骤停等碰撞线索，但 L4 定量测量未确认接触；已按「疑似碰撞」登记，需人工复核接触部位与过程。",
        "Suspected traffic accident/collision: the model/window output contains contact, rear-end impact, a strike, or impact clues such as airbag deployment/rapid stop, but L4 measurement did not confirm contact. The event is registered as a suspected collision and needs human review of the contact area and sequence.",
    ),
    "report.overall_suspected_event": (
        "疑似事件：检出了事件级候选，但定量测量尚未完成收口。",
        "Suspected event: an event-level candidate was detected, but quantitative measurement has not closed it out.",
    ),
    "report.overall_suspected_near": (
        "险情（待复核）：检出未接触的危险行为，未确认碰撞。",
        "Near miss (pending review): risky behaviour without confirmed contact.",
    ),
    "report.overall_confirmed_near": (
        "已确认险情：视频观测到未接触的危险行为，未发生接触/碰撞。",
        "Confirmed near miss: the video shows risky interaction without contact; no contact or collision occurred.",
    ),
    "report.overall_confirmed": (
        "碰撞已由 L4 测量收口（{n} 起）。",
        "Collision confirmed by L4 measurement ({n} event(s)).",
    ),
    "report.overall_hazard": (
        "疑似道路风险（{names}）：小模型候选经大模型复核，需人工确认。",
        "Suspected road hazard ({names}): small-model candidates reviewed by the large model; human confirmation required.",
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
    "report.continuous_view": ("连续观察（全片时序复核）", "Continuous view (full-clip temporal check)"),
    "report.conflict_prefer_close": (
        "**口径冲突（以精看为准）**：全片连续观察分辨率低、未判出接触，但 ROI 精看（放大）"
        "与 L4 测量（最小间隙 0.0px）均判定接触；本报告采用精看 + 测量结论，"
        "连续观察的原话保留在上面供核对。",
        "**Method conflict (close look wins)**: the low-resolution full-clip pass did not resolve "
        "contact, but the zoomed ROI review and the L4 measurement (min gap 0.0px) both did; this "
        "report adopts the close-look plus measurement result and keeps the raw continuous quote "
        "above for verification.",
    ),
    "report.window_view": ("窗口观察（候选窗复核）", "Window view (candidate-window check)"),
    "report.smallmodel_view": ("小模型候选（L1）", "Small-model candidate (L1)"),
    "report.vlm_view": ("大模型复核（VLM）", "Large-model review (VLM)"),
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
    "report.qualitative_category": (
        "结论分类：{category}；本报告不做责任认定。",
        "Classification: {category}; this report does not assign liability.",
    ),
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
        "险情（待复核）：未确认接触的危险行为。",
        "Near miss (pending review): risky behaviour without confirmed contact.",
    ),
    "report.qualitative_confirmed_near": (
        "已确认险情：未发生接触的危险行为。",
        "Confirmed near miss: risky interaction observed without contact.",
    ),
    "report.qualitative_hazard": (
        "初步线索：小模型候选已由大模型复核，结论仍需人工确认；本报告不做责任认定。",
        "Preliminary lead: the small-model candidate was reviewed by the large model and still requires human confirmation; this report does not assign liability.",
    ),
    "report.qualitative_conflict": (
        "模型窗口描述与连续描述存在冲突，已并列展示并按连续观察版优先；冲突本身不构成事故确认。",
        "The window description and continuous description conflict; both are shown and the continuous view takes precedence. The conflict itself does not confirm an accident.",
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
    "report.quant_smallmodel": (
        "小模型轨迹：{summary}。这是 L1 候选指标，不是 L4 碰撞物理测量。",
        "Small-model track: {summary}. This is an L1 candidate metric, not an L4 collision measurement.",
    ),
    "report.raw_rationale": ("原始判定理由", "Original rationale"),
    # 结构化报告：结论速览 / 场景 / 证据链 / 定性 / 定量 / 复核
    "report.glance": ("结论速览", "At a glance"),
    "report.verdict": ("分析结论", "Verdict"),
    "report.explicit_conclusion": ("明确结论", "Explicit conclusion"),
    "report.judgement_state": ("判定状态", "Judgement status"),
    "report.checked_scope": ("检查范围", "Checked scope"),
    "report.not_detected": ("未检出", "Not detected"),
    "report.category_near_miss": (
        "险情（未确认碰撞）",
        "Near miss (no confirmed collision)",
    ),
    "report.conclusion_near_miss": (
        "险情 {n} 起（无接触危险行为）",
        "Near miss: {n} event(s) (risky behaviour without contact)",
    ),
    "report.conclusion_collision_confirmed": (
        "已确认碰撞 {n} 起",
        "Collision confirmed: {n} event(s)",
    ),
    "report.conclusion_collision_suspected": (
        "疑似碰撞 {n} 起（L4 定量测量未收口）",
        "Suspected collision: {n} event(s) (L4 measurement not conclusive)",
    ),
    "report.conclusion_other": (
        "{state}{name} {n} 起",
        "{state} {name}: {n} event(s)",
    ),
    "report.conclusion_category": (
        "{name}（{n} 起）",
        "{name} ({n} event(s))",
    ),
    "report.conclusion_no_collision": (
        "未确认车辆碰撞；",
        "No vehicle collision confirmed; ",
    ),
    "report.conclusion_possible_collision": (
        "疑似车辆碰撞（L4 定量测量未收口）；",
        "Suspected vehicle collision (L4 measurement not conclusive); ",
    ),
    "report.state_confirmed": ("已确认", "Confirmed"),
    "report.state_suspected": ("疑似", "Suspected"),
    "report.state_mixed": ("部分已确认", "Partially confirmed"),
    "report.state_none": ("未检出", "Not detected"),
    "report.key_period": ("关键时段", "Key period"),
    "report.onscreen_location": ("画面位置", "On-screen location"),
    "report.evidence_level": ("证据等级", "Evidence level"),
    "report.event_counts": ("事件 / 险情", "Events / near misses"),
    "report.recommended_action": ("建议动作", "Recommended action"),
    "report.one_line": ("一句话结论", "One-line finding"),
    "report.video_scene": ("视频与场景", "Video & scene"),
    "report.duration_params": ("时长 / 帧率 / 分辨率", "Duration / FPS / resolution"),
    "report.analysis_mode": ("分析模式", "Analysis mode"),
    "report.mode_hazard": (
        "hazard 快速链路：L1 小模型 → P2 VLM 复核 → P6 报告",
        "hazard fast path: L1 small model → P2 VLM review → P6 report",
    ),
    "report.mode_collision": (
        "碰撞链路：P0–P6 + L4 定量测量",
        "collision pipeline: P0–P6 + L4 measurement",
    ),
    "report.camera_smallmodel": ("{camera}（小模型判定）", "{camera} (small-model assessment)"),
    "report.camera_fixed": ("固定机位", "Fixed camera"),
    "report.camera_dashcam_short": ("车载视角", "Dashcam"),
    "report.mean_brightness": ("画面平均亮度 {v}", "mean frame brightness {v}"),
    "report.analysis_frames": ("小模型分析 {n} 帧", "Small model analyzed {n} frames"),
    "report.smallmodel_unknown": ("未提供", "Not provided"),
    "report.smallmodel_params": ("小模型参数", "Small-model parameters"),
    "report.smallmodel_result": (
        "触发规则 {trigger}；候选置信度 {conf}",
        "Trigger {trigger}; candidate confidence {conf}",
    ),
    "report.event_nature": ("事件性质", "Event nature"),
    "report.hazard_nature": (
        "疑似危险物：{name}（险情级，未确认接触）",
        "Suspected hazard: {name} (near-miss level, no contact confirmed)",
    ),
    "report.near_nature": ("险情级（未接触）", "Near-miss level (no contact)"),
    "report.near_nature_undetermined": (
        "险情级（接触状态待判定）",
        "Near-miss level (contact undetermined)",
    ),
    "report.event_nature_event": ("事件级", "Event level"),
    "report.evidence_level_hazard": (
        "L1 小模型 + P2 VLM 复核（L3C，疑似）",
        "L1 small model + P2 VLM review (L3C, suspected)",
    ),
    "report.evidence_level_l4": ("L4 定量测量", "L4 quantitative measurement"),
    "report.evidence_level_collision_clue": (
        "模型碰撞证据（L4 未收口）",
        "Model collision evidence (L4 not closed)",
    ),
    "report.evidence_level_model": (
        "模型观察，未定量收口",
        "Model observation, not quantitatively closed out",
    ),
    "report.evidence_chain": ("证据链", "Evidence chain"),
    "report.stage": ("环节", "Stage"),
    "report.result": ("本次结果", "Result"),
    "report.basis": ("依据", "Basis"),
    "report.stage_smallmodel": ("L1 小模型", "L1 small model"),
    "report.stage_review": ("P2 大模型复核", "P2 large-model review"),
    "report.stage_evidence": ("证据完整性", "Evidence completeness"),
    "report.evidence_track": ("轨迹指标", "track metrics"),
    "report.stage_measure": ("L4 定量测量", "L4 quantitative measurement"),
    "report.candidate_count": (
        "{n} 个候选；触发规则 {trigger}；置信度 {conf}",
        "{n} candidate(s); trigger {trigger}; confidence {conf}",
    ),
    "report.review_summary": (
        "{verdict}；{severity}；置信度 {conf}",
        "{verdict}; {severity}; confidence {conf}",
    ),
    "report.verdict_hazard": ("确认是危险物", "Confirmed hazard"),
    "report.verdict_rejected": ("排除（不是危险物）", "Rejected (not a hazard)"),
    "report.verdict_failed": ("复核失败", "Review failed"),
    "report.severity_high": ("高", "High"),
    "report.severity_medium": ("中", "Medium"),
    "report.severity_low": ("低", "Low"),
    # 结论分类（事故/风险 + 形态 + 当事方）
    "taxonomy.confirmed": ("{prefix} · {subject}", "{prefix} · {subject}"),
    "taxonomy.suspected": (
        "疑似{prefix} · {subject}；{pending}",
        "Suspected {prefix} · {subject}; {pending}",
    ),
    "taxonomy.risk": (
        "{prefix} · {subject}；{no_contact}",
        "{prefix} · {subject}; {no_contact}",
    ),
    "taxonomy.confirmed_near": (
        "已确认险情 · {subject}；{no_contact}",
        "Confirmed near miss · {subject}; {no_contact}",
    ),
    "taxonomy.confirmed_event": (
        "已确认事件 · {subject}；{no_contact}",
        "Confirmed event · {subject}; {no_contact}",
    ),
    "taxonomy.no_contact": ("未接触", "no contact"),
    "taxonomy.contact_undetermined": (
        "接触状态待判定（测量无效）",
        "contact status undetermined (invalid measurement)",
    ),
    "taxonomy.pending_l4": ("待 L4 定量确认", "pending L4 quantitative confirmation"),
    "taxonomy.pending_review_l4": (
        "待人工复核（L4 跟踪不完整）",
        "pending human review (incomplete L4 tracking)",
    ),
    "taxonomy.generic_near": ("未接触险情", "risky interaction without contact"),
    "taxonomy.party_pending": ("当事方待定", "party pending"),
    "taxonomy.generic_vehicle": ("车辆", "vehicle"),
    "report.consequence": ("后果等级", "Consequence class"),
    "report.consequence_unknown": (
        "待现场核实（财产损失 / 伤人 / 死亡）——视频无法判定人员伤亡",
        "To be verified on site (property loss / injury / fatal); video cannot determine casualties",
    ),
    "report.consequence_none": (
        "视频范围内未见接触或损失，按现有画面不构成交通事故；人员伤亡/财产损失仍以现场核实为准",
        "No contact or loss observed in the video; on the available footage this is not a traffic accident. Casualties/property loss still require on-site verification",
    ),
    "report.classification_basis": ("分类口径", "Classification basis"),
    "report.classification_basis_value": (
        "事故形态（碰撞/刮擦/碾压/翻车等）+ 当事方（机动车/非机动车/行人）；"
        "后果等级按《道路交通事故处理程序规定》第三条（财产损失/伤人/死亡）需现场核实；不做责任认定",
        "Accident form (collision/sideswipe/run-over/rollover, etc.) + parties "
        "(motor vehicle/non-motor vehicle/pedestrian); consequence class per Article 3 of the "
        "Road Traffic Accident Handling Procedures (property loss/injury/fatal) requires on-site "
        "verification; no liability determination",
    ),
    "report.observation": ("观察到的现象", "Observed phenomenon"),
    "report.possible_source": ("可能来源", "Possible source"),
    "report.source_unknown": ("模型未给出明确来源", "No explicit source from the model"),
    "report.risk_assessment": ("风险判断", "Risk assessment"),
    "report.risk_hazard": (
        "路面障碍物可能迫使后车避让或引发二次事故；本片段未观察到实际接触。",
        "The road obstacle may force following vehicles to swerve or cause a secondary incident; no actual contact was observed in this clip.",
    ),
    "report.risk_wrong_way": (
        "对向车辆逆行可能引发正面碰撞；本片段未观察到实际接触。",
        "The wrong-way vehicle may cause a head-on collision; no actual contact was observed in this clip.",
    ),
    "report.risk_generic": (
        "需结合原始视频判断影响范围；本报告不认定责任。",
        "Impact must be assessed against the source video; this report does not determine liability.",
    ),
    "report.review_reason": ("大模型判断依据", "Large-model rationale"),
    "report.quant_metrics": ("定量指标", "Quantitative metrics"),
    "report.indicator": ("指标", "Metric"),
    "report.metric_value": ("数值", "Value"),
    "report.note": ("说明", "Note"),
    "report.metric_method": ("方法", "Method"),
    "report.metric_trigger": ("触发规则", "Trigger rule"),
    "report.metric_engine": ("小模型引擎", "Small-model engine"),
    "report.metric_track_frames": ("轨迹帧数", "Tracked frames"),
    "report.metric_persist": ("持续时长", "Persistence"),
    "report.metric_area_ratio": ("面积占比", "Area ratio"),
    "report.metric_area_growth": ("面积增长", "Area growth"),
    "report.metric_duration": ("轨迹时长", "Track duration"),
    "report.metric_dy": ("纵向位移", "Vertical displacement"),
    "report.metric_color": ("目标颜色", "Target colour"),
    "report.metric_type": ("目标类别", "Target type"),
    "report.metric_position": ("画面位置", "On-screen position"),
    "report.metric_label": ("检测标签", "Detector label"),
    "report.metric_tracker": ("跟踪器", "Tracker"),
    "report.metric_frame_size": ("分析分辨率", "Analysis resolution"),
    "report.metric_candidate_conf": ("候选置信度", "Candidate confidence"),
    "report.metric_review_conf": ("复核置信度", "Review confidence"),
    "report.metric_measure_conf": ("测量置信度", "Measurement confidence"),
    "report.metric_measure_targets": ("测量对象", "Measurement targets"),
    "report.metric_measure_targets_unbound": (
        "小模型自动选取的 2 个目标，未绑定到事件当事人；间隙数值只描述这两个目标",
        "Two auto-selected targets, not bound to the event parties; gap values describe only these two targets",
    ),
    "report.metric_gap_min": ("间隙最小值", "Minimum gap"),
    "report.metric_gap_max": ("间隙最大值", "Maximum gap"),
    "report.metric_verdict": ("事件判定", "Event verdict"),
    "report.metric_state": ("事件状态", "Event state"),
    "report.metric_note_persist": (
        "目标在画面中持续存在的时长",
        "Time the target persists in frame",
    ),
    "report.metric_note_frames": (
        "小模型轨迹点数",
        "Number of small-model track points",
    ),
    "report.metric_note_area_ratio": (
        "目标框面积 / 分析画面面积",
        "Target box area / analysis frame area",
    ),
    "report.metric_note_area_growth": (
        "末帧面积 / 首帧面积",
        "Last-frame area / first-frame area",
    ),
    "report.metric_note_duration": (
        "轨迹首末时刻差",
        "Time between first and last track points",
    ),
    "report.metric_note_dy": (
        "目标在画面纵向移动的像素距离",
        "Vertical pixel displacement of the target",
    ),
    "report.not_l4": (
        "小模型轨迹，不是 L4 物理测量",
        "Small-model track, not an L4 physical measurement",
    ),
    "report.review_table": ("大模型复核", "Large-model review"),
    "report.review_model": ("复核模型", "Review model"),
    "report.prompt_version": ("提示词版本", "Prompt version"),
    "report.review_verdict": ("复核结论", "Review verdict"),
    "report.review_type": ("复核类型 / 等级", "Review type / severity"),
    "report.review_latency": ("复核耗时", "Review latency"),
    "report.review_tokens": ("输入 / 输出 token", "Input / output tokens"),
    "report.review_unavailable": (
        "本次产物未记录复核元数据",
        "Review metadata was not recorded in this run",
    ),
    "report.review_priority": ("优先级", "Priority"),
    "report.review_window": ("时间窗", "Time window"),
    "report.review_event": ("事件", "Event"),
    "report.review_check": ("需要核对", "What to verify"),
    "report.review_high": ("高", "High"),
    "report.review_routine": ("常规", "Routine"),
    "report.review_full_clip": ("全片", "Full clip"),
    "report.review_no_events": (
        "未发现需要优先复核的事件",
        "No event requiring priority review",
    ),
    "report.review_check_event": (
        "回看原视频，确认物体是否真实存在、位置是否准确，并核对关键帧；"
        "现场条件允许时确认是否已清理/处置。",
        "Review the source video to confirm the object is real and its position is accurate, "
        "compare with the key frames, and confirm whether it has been cleared where possible.",
    ),
    "report.review_check_generic": (
        "回看事件时间窗，核对模型描述与视频画面是否一致。",
        "Review the event window and check whether the model description matches the video.",
    ),
    "report.conclusion_none": (
        "未发现达到阈值的事件或险情；未检出不等于安全",
        "No threshold event or near miss found; not detected is not proof of safety",
    ),
    "report.key_period_value": ("{eid} {window}", "{eid} {window}"),
    "report.location_onscreen": (
        "{loc}；具体地理位置未知",
        "{loc}; exact geographic location unknown",
    ),
    "report.action_value": (
        "人工回看 {window} 原视频并核对关键帧",
        "Review the source video at {window} and compare the key frames",
    ),
    # 执行摘要
    "summary.conclusion": ("结构化计数", "Structured counts"),
    "summary.detected": ("检测到 {n_event} 起事件、{n_near} 起险情", "Detected {n_event} event(s), {n_near} near-miss(es)"),
    "summary.count_note": (
        "（事件级/险情级是按 L4 测量收口的保守计数，不替代上面的综合判断）",
        "(Event/near-miss counts are conservative labels from L4 measurement and do not replace the overall assessment above.)",
    ),
    "summary.count_note_hazard": (
        "（事件级/险情级为保守计数；hazard 场景由小模型候选 + 大模型复核，不替代综合判断）",
        "(Event/near-miss counts are conservative; hazard runs use small-model candidates plus large-model review and do not replace the overall assessment.)",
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
    "evidence.gap_min": ("最小间隙(px)", "Minimum gap (px)"),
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
    "cost.end_to_end": ("端到端总耗时", "End-to-end time"),
    "cost.stage_sum": ("阶段合计", "Sum of measured stages"),
    "cost.stage_table": ("阶段耗时", "Stage durations"),
    "cost.stage": ("阶段", "Stage"),
    "cost.seconds": ("秒", "Seconds"),
    "cost.stage_p3p4": ("连续校验与定量测量", "Temporal check & quantitative measurement"),
    "cost.stage_p5render": ("AR 标注渲染", "AR annotation render"),
    "cost.stage_p2agent": ("聚焦审问 Agent 裁决", "Focused-review agent decision"),
    "cost.stage_p0": ("素材体检", "Media check"),
    "cost.stage_p1": ("广域初筛", "Window sweep"),
    "cost.stage_p2": ("聚焦审问", "Focused review"),
    "cost.stage_p3": ("连续校验", "Temporal check"),
    "cost.stage_p4": ("定量测量", "Quantitative measurement"),
    "cost.stage_p5": ("事件定型", "Event solidification"),
    "cost.stage_p6": ("报告生成", "Report generation"),
    "cost.not_measured": ("未单独计时（旧产物）", "Not separately timed (legacy artifact)"),
    "cost.timing_note": (
        "阶段合计只统计已注册阶段；端到端是引擎墙钟，包含未单独分阶段的启动、渲染与落盘开销。",
        "The stage sum only covers registered stages; end-to-end is the engine wall clock, including startup, rendering and artifact writes that are not split into stages.",
    ),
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
    "control.negative_count": ("（{n} 个阴性对照窗）", "({n} negative control windows)"),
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
    "perception.route_failed": (
        "场景路由失败（{err}）",
        "Scene routing failed ({err})",
    ),
    "perception.report_scene": ("场景与标定", "Scene & calibration"),
    "perception.report_validity": ("测量有效性", "Measurement validity"),
    "perception.report_invalid": ("测量无效，无法判定是否接触", "Measurement invalid; contact cannot be determined"),
    "perception.report_invalid_hint": (
        "这不是「未接触/无事故」；原因是 {reason}，建议人工复核。",
        "This is not a 'no contact / no accident' finding. Reason: {reason}. Human review recommended.",
    ),
    "perception.report_no_metric": ("无米制标定：仅像素/相对测量", "No metric calibration: pixel/relative measurement only"),
    "perception.report_tracks": ("轨迹 ID", "Track IDs"),
    "perception.report_cues": ("碰撞后证据", "Post-impact cues"),
    "perception.report_conflict": (
        "模型描述与测量冲突（以测量为准）：{note}",
        "Model description conflicts with measurement (measurement takes precedence): {note}",
    ),
    "perception.invalidReason": ("无效原因", "Invalid reason"),
    "perception.calibration": ("标定状态", "Calibration"),
    "perception.track_ids": ("轨迹 ID", "Track IDs"),
    "perception.metric_gap": ("米制最小间隙", "Metric minimum gap"),
    "perception.pixel_gap": ("像素最小间隙", "Pixel minimum gap"),
    "perception.ttc": ("最小 TTC", "Minimum TTC"),
    "perception.post_cues": ("碰撞后证据", "Post-impact cues"),
    "perception.no_metric": ("无米制标定：仅像素/相对测量", "No metric calibration: pixel/relative measurement only"),
    "perception.measurement_invalid": ("测量无效，无法判定是否接触", "Measurement invalid; contact cannot be determined"),
    "perception.measurement_invalid_hint": (
        "这不是「未接触/无事故」；原因是 {reason}，建议人工复核。",
        "This is not a 'no contact / no accident' finding. Reason: {reason}. Human review recommended.",
    ),
    "perception.scene_undefined": ("场景路由未提供", "Scene routing not provided"),
    "perception.tracks_undefined": ("轨迹未提供", "Tracks not provided"),
    # -- 012 深推理：问题理解与回答契约 --
    "reasoning.question_type": ("问题类型：{type}", "Question type: {type}"),
    "reasoning.coverage.fine": ("细看", "Watched"),
    "reasoning.coverage.index_only": ("仅索引", "Index only"),
    "reasoning.coverage.none": ("未查看", "Not viewed"),
    "reasoning.coverage.statement": (
        "细看 {fine} 段、仅索引 {index_only} 段、未查看 {unseen} 段；"
        "未查看区间不会被当作“没有发生”。",
        "Watched {fine} ranges, indexed {index_only} ranges, and left {unseen} ranges unviewed; "
        "unviewed ranges are never treated as 'did not happen'.",
    ),
    "reasoning.slot.filled": ("已取得 {count} 条证据", "{count} evidence item(s) obtained"),
    "reasoning.slot.insufficient": ("证据不足：{reason}", "Insufficient evidence: {reason}"),
    "reasoning.slot.contradicted": ("现有证据与问题预设冲突", "Evidence contradicts the premise"),
    "reasoning.template.direct": ("结论：{answer}", "Conclusion: {answer}"),
    "reasoning.template.refuted": (
        "该预设不成立：{reason}。反证：{counter}",
        "The premise does not hold: {reason}. Counter-evidence: {counter}",
    ),
    "reasoning.template.insufficient": (
        "无法确定：{reason}。本次查看范围：{coverage}。",
        "Cannot determine: {reason}. Scope viewed: {coverage}.",
    ),
    "reasoning.template.chain": ("事件链：{nodes}", "Event chain: {nodes}"),
    "reasoning.template.count": (
        "确认 {count} 个{unit}；方法：{method}；遮挡/不确定性：{uncertainty}。",
        "Confirmed {count} {unit}; method: {method}; occlusion/uncertainty: {uncertainty}.",
    ),
    "reasoning.chain.node": ("{time} {label}（{kind}）", "{time} {label} ({kind})"),
    "reasoning.chain.observed": ("观察到", "observed"),
    "reasoning.chain.inferred": ("推断", "inferred"),
    "reasoning.chain.partial": (
        "接触前时段未查看，因此不补写前因。",
        "The pre-contact period was not viewed, so no preceding cause is asserted.",
    ),
    # -- 012 错误码与降级文案 --
    "reasoning.error.reasoning_unavailable": (
        "深推理当前不可用：{reason}。没有查看完所需范围，因此不下结论。",
        "Deep reasoning is unavailable: {reason}. The required range was not viewed, "
        "so no conclusion is given.",
    ),
    "reasoning.error.index_stale": (
        "时间索引版本已过期（{reason}），需重建后才能否定“没有发生”。",
        "The temporal index is stale ({reason}); it cannot be used to refute 'did not happen' "
        "until it is rebuilt.",
    ),
    "reasoning.error.coverage_insufficient": (
        "查看范围不足：{reason}。这只说明没看全，不代表视频里没有。",
        "Coverage is insufficient: {reason}. This means the video was not fully viewed; "
        "it does not mean the event was absent.",
    ),
    "reasoning.error.premise_refuted": (
        "问题中的预设已被现有证据否定：{reason}。",
        "The premise in the question was refuted by the available evidence: {reason}.",
    ),
    "reasoning.error.budget_exhausted": (
        "推理预算已触顶（{reason}），结论仅覆盖已查看范围。",
        "The reasoning budget was exhausted ({reason}); the answer covers only what was viewed.",
    ),
    "reasoning.error.model_unavailable": (
        "视觉模型不可用（{reason}），本次没有完成观察。",
        "The vision model is unavailable ({reason}); the observation did not complete.",
    ),
    "reasoning.error.citation_unresolvable": (
        "引用无法解析或超出当前账号权限：{reason}。",
        "Citations cannot be resolved or are outside the current account: {reason}.",
    ),
    # -- 043 音频五态：缺失、无语音与失败不得合并成“无对白” --
    "audio.state.no_audio_track": (
        "素材没有音轨；未执行语音转写。",
        "The media has no audio track; speech transcription was not run.",
    ),
    "audio.state.no_speech": (
        "后端已完整处理请求范围，未检测到语音。",
        "The backend processed the complete requested range and detected no speech.",
    ),
    "audio.state.backend_missing": (
        "缺少真实本地 ASR 后端或权重；语音未转写，不等于无对白。",
        "A real local ASR backend or weights are missing; speech was not transcribed, which is not evidence of no dialogue.",
    ),
    "audio.state.transcription_failed": (
        "语音转写失败；不能据此推断没有对白。",
        "Transcription failed; this cannot be interpreted as no dialogue.",
    ),
    "audio.state.speaker_unknown": (
        "说话人未知；未配置或无有效说话人分离证据时，不按画面人物猜测。",
        "The speaker is unknown; without valid diarization evidence, no speaker is inferred from visible people.",
    ),
    "audio.state.speaker_candidate": (
        "仅有匿名说话人候选；身份未确认，仍需音视证据复核。",
        "Only an anonymous speaker candidate is available; identity is unconfirmed and audio/visual review is still required.",
    ),
    "audio.search.scope": (
        "检索只覆盖已接受的完整词级转写；空命中不等于没有相关语音。",
        "Search covers accepted complete word-timed transcripts only; no hit is not evidence of absent speech.",
    ),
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


# ---------------------------------------------------------------------------
# 交通流统计（spec 013 flow_stats；台账/报告/HUD/任务/Recipe 的可见字符串）
# ---------------------------------------------------------------------------
_STATS_STRINGS: dict[str, tuple[str, str]] = {
    "stats.report.title": ("车辆计数与停车统计", "Vehicle Count & Stop Statistics"),
    "stats.report.provenance": (
        "全视频逐车统计（确定性管线，非抽样估计）；数字均可由台账复算。",
        "Full-video per-vehicle statistics (deterministic pipeline, not sampling); every number is reproducible from the ledger.",
    ),
    "stats.report.section.method": ("统计口径", "Method & Definitions"),
    "stats.report.section.summary": ("汇总", "Summary"),
    "stats.report.section.top": ("停车时长 TOP{top_n}", "Top {top_n} longest stops"),
    "stats.report.section.ledger": ("全量台账（每车截图，共 {count} 辆）", "Full ledger with per-vehicle crops ({count})"),
    "stats.report.section.limits": ("误差与边界（如实）", "Known Biases & Limits"),
    "stats.method.vehicle_def": (
        "“车”= {classes}；行人不计入车辆统计（单独标注）",
        "Vehicles = {classes}; pedestrians are annotated but not counted as vehicles",
    ),
    "stats.method.stop_rule": (
        "停车：相邻采样质心位移 ≤ {speed_ratio}×bbox对角线/秒；间隔 <{merge_gap}s 的碎段合并；时长 ≥{min_stop}s 记停车段",
        "Stop: centroid displacement ≤ {speed_ratio} × bbox diagonal per second between samples; fragments <{merge_gap}s merged; a segment requires ≥{min_stop}s",
    ),
    "stats.method.confirmed": (
        "只统计确认轨迹（≥{min_hits} 次命中且 ≥{min_dets} 次检出）",
        "Confirmed tracks only (≥{min_hits} hits and ≥{min_dets} detections)",
    ),
    "stats.metric.count": ("车辆轨迹总数", "Vehicle trajectories"),
    "stats.metric.stopped": ("有 ≥{min_stop}s 停车", "Stopped ≥{min_stop}s"),
    "stats.metric.moving": ("未停车", "Never stopped"),
    "stats.col.id": ("ID", "ID"),
    "stats.col.class": ("类别", "Class"),
    "stats.col.seen": ("出现(s)", "Seen (s)"),
    "stats.col.stop": ("停车段(s)", "Stop (s)"),
    "stats.col.total": ("合计(s)", "Total (s)"),
    "stats.col.dets": ("检出", "Dets"),
    "stats.class.car": ("汽车", "car"),
    "stats.class.bus": ("公交", "bus"),
    "stats.class.truck": ("卡车", "truck"),
    "stats.class.motorcycle": ("摩托车", "motorcycle"),
    "stats.class.bicycle": ("自行车", "bicycle"),
    "stats.limits.queue_miss": (
        "密集静止车队漏检：packed 车队中的目标可能未被单独检出——该类计数偏低，漏检车辆不在台账与截图中",
        "Packed queues are under-detected — those vehicles are missing from the ledger and crops (count biased low)",
    ),
    "stats.limits.id_fragment": (
        "大车“一车多 ID”：车头/车斗分轨、类别漂移——该类计数偏高，裁决开启时由模型修正并留痕",
        "Large vehicles may split into multiple IDs (cab/bed, class drift) — count biased high; adjudication (when enabled) corrects with audit trail",
    ),
    "stats.limits.fragments": (
        "短碎片轨迹（<{min_stop}s）部分为重复计数",
        "Short fragment tracks (<{min_stop}s) are partly double counts",
    ),
    "stats.limits.no_stop_crop": (
        "停车段横跨遮挡空档的车辆无停车段截图（主截图仍在）",
        "Stops spanning detection gaps have no stop-segment crop (main crop only)",
    ),
    "stats.limits.crop_neighbours": (
        "密集处裁图可能包含相邻车辆",
        "Crops in dense clusters may include neighbours",
    ),
    "stats.limits.zero_detections": (
        "本次统计 0 检出：请结合本次配置有效性判断——不等于“没有车”（宪法 Principle V/VI）",
        "Zero detections this run: judge together with config validity — NOT 'no vehicles' (Constitution V/VI)",
    ),
    "stats.hud.title": ("车辆停车统计", "VEHICLE STOP STATS"),
    "stats.hud.vehicles": ("车辆累计 {cum}（{parts}）", "VEHICLES cum {cum}  ({parts})"),
    "stats.hud.on_screen": ("在画 {on_screen}   当前停车 {now_stopped}", "ON SCREEN {on_screen}   NOW STOPPED {now_stopped}"),
    "stats.hud.stopped_cum": ("停车≥{min_stop}s 累计 {stopped_cum}", "STOPPED>={min_stop}s cum {stopped_cum}"),
    "stats.hud.persons": ("行人累计 {persons_cum}  在画 {persons_on}", "PERSONS cum {persons_cum}  on-screen {persons_on}"),
    "stats.hud.legend": ("绿=行驶  红=停车  橙=行人", "green=moving  red=stopped  orange=person"),
    "stats.hud.disclaimer": (
        "漏检目标不画框（小模型上限）",
        "missed targets are NOT boxed (detector limit)",
    ),
    "stats.hud.stop_prefix": ("STOP {seconds:.1f}s", "STOP {seconds:.1f}s"),
    "ack_stats": (
        "已收到《{name}》：将执行交通流统计（确定性逐车台账 + HUD 标注视频，零大模型调用，场景包 {pack}）。",
        "Received {name}: running traffic-flow statistics (deterministic per-vehicle ledger + stats HUD video, zero LLM calls, pack {pack}).",
    ),
    "stats.task.concern": (
        "交通流统计：全视频逐车计数与停车台账（确定性管线，非事件检测）",
        "Traffic flow statistics: full-video per-vehicle count and stop ledger (deterministic, not event detection)",
    ),
    "stats.progress.scan": ("全片采样扫描（检测+跟踪）", "Full-video scan (detection + tracking)"),
    "stats.progress.scanDone": (
        "扫描完成：{samples} 个采样帧，{tracks} 条车辆轨迹",
        "Scan complete: {samples} sampled frames, {tracks} vehicle tracks",
    ),
    "stats.progress.ledger": ("生成逐车台账", "Building vehicle ledger"),
    "stats.progress.ledgerDone": (
        "台账完成：{vehicles} 辆车（{stopped} 辆有停车段）",
        "Ledger complete: {vehicles} vehicles ({stopped} with stop segments)",
    ),
    "stats.progress.crops": ("逐车取证截图", "Per-vehicle evidence crops"),
    "stats.progress.cropsDone": (
        "取证截图完成：{crops} 张",
        "Evidence crops complete: {crops} images",
    ),
    "stats.progress.report": ("渲染双语报告", "Rendering bilingual report"),
    "stats.progress.reportDone": ("报告完成：中英双语各一份", "Report complete: zh + en"),
    "stats.progress.hud": ("渲染统计 HUD 标注视频", "Rendering stats-HUD annotated video"),
    "stats.progress.hudDone": ("HUD 标注视频已生成", "HUD annotated video rendered"),
    "stats.progress.hudFailed": (
        "HUD 标注渲染失败（{reason}）：台账与报告仍有效",
        "HUD render failed ({reason}); ledger and report remain valid",
    ),
    "stats.error.model_missing": (
        "统计检测模型不可用：{detail}；请先运行 scripts/fetch_smallmodel.sh 获取权重",
        "Detection model unavailable: {detail}; run scripts/fetch_smallmodel.sh first",
    ),
    "stats.recipe.plan": (
        "将执行交通流统计：全片逐车检测+跟踪（确定性管线，约 {minutes} 分钟，零大模型调用），产出逐车台账报告与统计 HUD 标注视频。",
        "Will run traffic flow statistics: full-video detection + tracking (deterministic, ~{minutes} min, zero LLM calls), producing a per-vehicle ledger report and a stats-HUD annotated video.",
    ),
    "stats.recipe.done": (
        "统计完成：共 {count} 辆（{by_class}），其中 {stopped} 辆停车 ≥{min_stop}s。报告：{report_url}；标注视频：{video_url}",
        "Done: {count} vehicles ({by_class}), {stopped} stopped ≥{min_stop}s. Report: {report_url}; annotated video: {video_url}",
    ),
}


# ---------------------------------------------------------------------------
# 区域闯入监测（spec 014 zone_intrusion；报告/HUD/横幅/任务/Recipe 的可见字符串）
# ---------------------------------------------------------------------------
_ZONE_STRINGS: dict[str, tuple[str, str]] = {
    "zone.report.title": ("高价值区域巡检记录", "High-value Zone Patrol Record"),
    "zone.report.title.rail": ("铁路轨道侵入巡检记录", "Rail Track Intrusion Patrol Record"),
    "zone.report.provenance.rail": (
        "铁路轨道监测（确定性管线：行人检测跟踪 + 股道区域判定 + 侵入/横穿事件化；"
        "列车在场由免费信号提议、大模型逐区间裁决；**不做事故定性与责任认定**）。",
        "Rail track monitoring (deterministic pipeline: person detection/tracking + track-band "
        "zone test + intrusion/crossing events; train presence proposed by free signals and "
        "adjudicated per interval; no accident conclusions, no fault determination).",
    ),
    "zone.report.default_band": (
        "区域：{zone}（**默认轨道带**，按画面中部横带自动生成；未绘制实际股道，边界需人工确认）。",
        "Zone: {zone} (a **default track band** derived from the middle of the frame; the real "
        "track area was not drawn, so the boundary needs human confirmation).",
    ),
    "zone.report.provenance": (
        "固定机位区域闯入监测（确定性管线：检测跟踪 + 区域判定 + 滞留事件化；列车在场由免费信号提议、大模型逐区间裁决）。",
        "Fixed-camera zone intrusion monitoring (deterministic pipeline: detection+tracking, zone containment, dwell eventization; train presence proposed by free signals and adjudicated interval-by-interval by the LLM).",
    ),
    "zone.report.reviewed": ("本记录已经大模型复核（{model}）。", "This record was reviewed by the LLM ({model})."),
    "zone.report.not_reviewed": ("本记录**未经**大模型复核：结论仅由确定性管线给出。", "This record was **NOT** reviewed by the LLM: conclusions come from the deterministic pipeline only."),
    "zone.report.section.summary": ("巡检结论", "Patrol Conclusion"),
    "zone.report.section.timeline": ("事件时间线", "Event Timeline"),
    "zone.report.section.evidence": ("证据截图", "Evidence Crops"),
    "zone.report.section.train": ("列车区间（信号→复核）", "Train Intervals (signal → adjudication)"),
    "zone.report.section.limits": ("边界与诚实声明", "Boundaries & Honest Disclosures"),
    "zone.metric.duration": ("视频时长", "Video duration"),
    "zone.metric.samples": ("采样帧数", "Sampled frames"),
    "zone.metric.tracks": ("确认行人轨迹", "Confirmed person tracks"),
    "zone.metric.tracks_merged": (
        "轨迹拼接：原始 {raw} 条 → 合并后 **{kept}** 条（消掉 {away} 段碎片；同一人跨断档已合并）",
        "Track stitching: {raw} raw -> **{kept}** merged ({away} fragments absorbed; "
        "same person across short gaps merged)",
    ),
    "zone.metric.events": ("闯入事件", "Intrusion events"),
    "zone.metric.train_risk": ("与已确认列车同框（高风险）", "Overlapping a confirmed train (high risk)"),
    "zone.metric.train_suspect": ("与未确认信号重叠（疑似）", "Overlapping an unreviewed signal (suspected)"),
    "zone.metric.max_dwell": ("最长滞留", "Longest dwell"),
    "zone.metric.persons": ("人员轨迹", "Person tracks"),
    "zone.col.no": ("#", "#"),
    "zone.col.track": ("轨迹ID", "Track"),
    "zone.col.zone": ("区域", "Zone"),
    "zone.col.enter": ("进入", "Enter"),
    "zone.col.exit": ("离开", "Exit"),
    "zone.col.dwell": ("滞留", "Dwell"),
    "zone.col.train": ("列车", "Train"),
    "zone.col.max_h": ("最大高度px", "Max height px"),
    "zone.col.conf": ("最大置信", "Max conf"),
    "zone.risk.confirmed": ("⚠️ 列车同框", "⚠️ Train overlap"),
    "zone.risk.suspected": ("疑似列车", "Suspected train"),
    "zone.risk.none": ("—", "—"),
    "zone.train.confirmed": ("已确认在场", "Confirmed present"),
    "zone.train.rejected": ("已否决（镜头移动/植被等误报）", "Rejected (camera motion / vegetation false positive)"),
    "zone.train.unreviewed": ("未复核", "Not reviewed"),
    "zone.train.note_confirmed": ("列车区间 {interval}s 经大模型复核确认在场", "Train interval {interval}s confirmed present by LLM review"),
    "zone.train.note_rejected": ("信号区间 {interval}s 经大模型复核**否决**（误报，如镜头晃动/植被摆动）", "Signal interval {interval}s **rejected** by LLM review (false positive, e.g. camera shake / vegetation)"),
    "zone.train.note_none": ("无列车信号触发", "No train signal triggered"),
    "zone.limit.fixed_camera": (
        "本包前提为固定机位；手持/云台巡航视频会触发大量免费信号误报（由大模型裁决兜底否决），不保证列车判据可靠",
        "Fixed camera is a prerequisite; handheld/PTZ footage triggers many false free-signal candidates (rejected by LLM adjudication), train presence is not reliable",
    ),
    "zone.limit.min_height": (
        "远场极小目标（高度 <10px）可能漏检；本配置不宣称全覆盖，漏检不画框",
        "Very small far-field targets (<10px tall) may be missed; full coverage is not claimed; missed targets get no box",
    ),
    "zone.limit.id_fragmentation": (
        "跟踪 ID 碎片化可能把同一人拆成多条轨迹/多起事件；GT 评测按事件对口径衡量",
        "Track ID fragmentation may split one person into multiple tracks/events; GT evaluation uses event-pair alignment",
    ),
    "zone.limit.train_initial": (
        "列车信号判据为初值（前景占比+最大块宽度），未经标定；以大模型裁决为准",
        "Train signal thresholds are initial values (foreground fraction + blob width), not calibrated; LLM adjudication is authoritative",
    ),
    "zone.limit.no_zones": (
        "本任务未提供区域定义，使用了包默认示例区域——结果仅作演示口径，不代表部署区域",
        "No zone definition provided; the pack default example zone was used — results are demonstrative only",
    ),
    "zone.error.zones_missing": ("缺少区域定义：请在首帧上绘制区域或传入 zones 参数", "Zone definition missing: draw a zone on a frame or pass the zones parameter"),
    "zone.progress.scan": ("扫描视频（人员检测跟踪）", "Scanning video (person detection & tracking)"),
    "zone.progress.scanDone": (
        "扫描完成：{samples} 个采样帧", "Scan complete: {samples} sampled frames",
    ),
    "zone.progress.ledger": ("区域判定与事件化", "Zone containment & eventization"),
    "zone.progress.ledgerDone": (
        "事件化完成：{events} 起闯入事件（{tracks} 条人员轨迹）",
        "Eventization complete: {events} intrusions ({tracks} person tracks)",
    ),
    "zone.progress.crops": ("事件取证截图", "Event evidence crops"),
    "zone.progress.cropsDone": (
        "取证截图完成：{crops} 张（大模型裁决 {calls} 次）",
        "Evidence crops complete: {crops} images ({calls} model adjudications)",
    ),
    "zone.progress.report": ("生成巡检记录", "Rendering patrol record"),
    "zone.progress.reportDone": ("巡检记录完成：中英双语各一份", "Patrol record complete: zh + en"),
    "zone.progress.hud": ("渲染区域标注视频", "Rendering zone-annotated video"),
    "zone.progress.hudDone": ("区域标注视频已生成", "Zone-annotated video rendered"),
    "zone.progress.hudFailed": (
        "区域标注渲染失败（{reason}）：事件与记录仍有效",
        "Zone render failed ({reason}); events and record remain valid",
    ),
    "zone.hud.title": ("区域闯入监测 · 闯入事件 {n} 起", "Zone intrusion · {n} event(s)"),
    "zone.hud.banner_train": ("▲ 列车在场", "▲ Train present"),
    "zone.hud.banner_suspect": ("▲ 疑似列车(未确认)", "▲ Suspected train (unreviewed)"),
    "zone.hud.missed": ("漏检目标不画框", "Missed targets get no box"),
    "zone.ack": (
        "已收到《{name}》：将执行区域闯入监测（确定性区域判定 + 滞留事件时间线{zone_note}，场景包 {pack}）。",
        "Received {name}: running zone intrusion monitoring (deterministic zone containment + event timeline{zone_note}, pack {pack}).",
    ),
    "zone.ack.zone_default": ("；未提供区域，将使用包默认示例区域", "; no zone provided, the pack default example zone will be used"),
    "zone.recipe.done": (
        "监测完成：闯入事件 {events} 起（高风险 {train_risk}、疑似 {train_suspect}），最长滞留 {max_dwell}s。报告：{report_url}；标注视频：{video_url}",
        "Monitoring done: {events} intrusion event(s) ({train_risk} high risk, {train_suspect} suspected), longest dwell {max_dwell}s. Report: {report_url}; annotated video: {video_url}",
    ),
}
# ---------------------------------------------------------------------------
# station_congestion 站台拥挤与「上不了车」分析：报告 / HUD / 判定三态 / 边界
# ---------------------------------------------------------------------------
_STATION_STRINGS: dict[str, tuple[str, str]] = {
    "station.report.title": ("站台拥挤与无法上车分析记录", "Station Congestion & Unable-to-Board Record"),
    "station.report.provenance": (
        "场景包 `station_congestion@1.0`：免费信号（帧差活动度）+ 判别式测量（整帧 person 检测占用）"
        "+ 有界语义复核（门态/列车/载客）。分级阈值**相对于本机位自身分布**。",
        "Scenario pack `station_congestion@1.0`: free signals (frame-difference activity) + "
        "discriminative measurement (whole-frame person occupancy) + bounded semantic review "
        "(door/train/load). Grading thresholds are **relative to this camera's own distribution**.",
    ),
    "station.report.reviewed": ("本记录已经大模型复核（{model}）。", "This record was reviewed by the LLM ({model})."),
    "station.report.not_reviewed": (
        "本记录**未经**大模型复核：只给出拥挤分级与占用曲线，不给「上不了车」结论。",
        "This record was **NOT** reviewed by the LLM: only congestion grading and the occupancy "
        "curve are given, no unable-to-board conclusion.",
    ),
    "station.report.section.summary": ("拥挤分级摘要", "Congestion Grading Summary"),
    "station.report.section.segments": ("拥挤时段", "Congested Segments"),
    "station.report.section.train": (
        "活动度突变候选（免费信号，**未定性**；是否真有列车需门态复核确认）",
        "Activity-spike candidates (free signal, **not a conclusion**; whether a train is "
        "actually present needs door-state review)",
    ),
    "station.report.section.limits": ("边界与诚实声明", "Boundaries & Honest Disclosures"),
    "station.metric.duration": ("视频时长", "Video duration"),
    "station.metric.samples": ("采样帧数", "Sampled frames"),
    "station.metric.occupancy_peak": ("占用峰值（估计人数）", "Peak occupancy (estimated people)"),
    "station.metric.occupancy_p95": ("占用 P95（估计人数）", "Occupancy P95 (estimated people)"),
    "station.metric.level": ("整段等级（按 p90 占用）", "Clip level (by p90 occupancy)"),
    "station.metric.peak_level": ("峰值等级（全段最严重时刻）", "Peak level (worst moment in the clip)"),
    "station.metric.busy_share": ("拥挤及以上时长占比", "Share of time busy or worse"),
    "station.metric.train_candidates": ("活动度突变候选数（非列车计数）", "Activity-spike candidates (not a train count)"),
    "station.metric.model_calls": ("模型调用次数", "Model calls"),
    "station.col.item": ("项目", "Item"),
    "station.col.value": ("数值", "Value"),
    "station.col.level": ("等级", "Level"),
    "station.col.share": ("占比", "Share"),
    "station.col.time": ("时段", "Time"),
    "station.col.occupancy": ("占用（估计）", "Occupancy (est.)"),
    "station.col.verdict": ("判定", "Verdict"),
    "station.col.reason": ("依据", "Basis"),
    "station.level.empty": ("无人", "empty"),
    "station.level.quiet": ("通畅", "quiet"),
    "station.level.normal": ("正常", "normal"),
    "station.level.busy": ("拥挤", "busy"),
    "station.level.crowded": ("严重拥挤", "crowded"),
    "station.verdict.passive_retention": ("疑似上不了车（车厢满载被动滞留）", "suspected unable-to-board (passive retention, carriage full)"),
    "station.verdict.boarded_ok": ("开门期间占用下降（上车有效）", "occupancy dropped during doors-open (boarding effective)"),
    "station.verdict.waiting_for_train": ("门未开（尚未到上车窗口）", "doors not open (outside a boarding window)"),
    "station.verdict.no_train": ("该窗口无列车", "no train in this window"),
    "station.verdict.unsure": ("证据不足，无法判定", "insufficient evidence"),
    "station.verdict.unreviewed": ("未经大模型复核", "not reviewed by the LLM"),
    "station.limit.no_segments": ("本段未出现达到「拥挤」等级的时段。", "No segment reached the 'busy' level in this clip."),
    "station.limit.no_gt": (
        "**边界**：本包没有人工标注 GT，产出的是**拥挤分级与复核意见**，不是拥堵检出率；"
        "占用数是整帧检测的**估计值**，可能漏检/误检，不得当作精确人数。",
        "**Boundary**: this pack has no human-annotated GT; the output is a **congestion grading "
        "and review opinion**, not a congestion detection rate. Occupancy is an **estimate** from "
        "whole-frame detection and may miss or over-count; it is not an exact headcount.",
    ),
    "station.footer": (
        "Video Arts · station_congestion · 耗时 {elapsed:.0f}s · 模型 {model}",
        "Video Arts · station_congestion · elapsed {elapsed:.0f}s · model {model}",
    ),
    "station.error.model_missing": (
        "缺少本机 YOLOX 权重，站台占用无法测量（不产出任何占用数字）。",
        "Local YOLOX weights are missing, station occupancy cannot be measured "
        "(no occupancy figure is produced).",
    ),
    "station.hud.occupancy": ("占用", "occ"),
    "station.hud.busy_tag": ("拥挤", "busy"),
    "station.hud.cannot_board_tag": ("疑似上不了车", "cannot board?"),
}
# ---------------------------------------------------------------------------
# 016 视频/大图并行分析（superpod）：状态 / 七类错误 / 降级 / 覆盖三态 / 成本三态
# ---------------------------------------------------------------------------
_SUPERPOD_STRINGS: dict[str, tuple[str, str]] = {
    "superpod.task.concern": ("并行分析：粗扫全片并列出候选时间段", "Parallel analysis: scan the whole video and list candidate intervals"),
    "superpod.status.queued": ("排队中", "Queued"),
    "superpod.status.planning": ("生成计划", "Planning"),
    "superpod.status.running": ("并行执行", "Running"),
    "superpod.status.merging": ("合并证据", "Merging"),
    "superpod.status.succeeded": ("成功", "Succeeded"),
    "superpod.status.partial": ("部分完成", "Partial"),
    "superpod.status.failed": ("失败", "Failed"),
    "superpod.status.cancelled": ("已取消", "Cancelled"),
    "superpod.level.fine": ("已细看", "Fine-viewed"),
    "superpod.level.index_only": ("仅索引", "Index only"),
    "superpod.level.unscanned": ("未覆盖", "Not scanned"),
    "superpod.cost.exact": ("精确", "Exact"),
    "superpod.cost.estimated": ("估算", "Estimated"),
    "superpod.cost.unavailable": ("金额未知", "Amount unavailable"),
    "superpod.error.unavailable": ("能力不可用（权重/模型/网关缺失）", "Capability unavailable (weights/model/gateway missing)"),
    "superpod.error.not_found": ("范围内未发现（需覆盖证明）", "Not found (coverage proof required)"),
    "superpod.error.parse_error": ("模型输出不可解析", "Model output could not be parsed"),
    "superpod.error.timeout": ("执行超时", "Timed out"),
    "superpod.error.budget_exceeded": ("预算或时限耗尽", "Budget or deadline exhausted"),
    "superpod.error.cancelled": ("已取消", "Cancelled"),
    "superpod.error.rate_limited": ("被网关限流", "Rate limited by the gateway"),
    "superpod.degrade.downgraded_fps": ("抽取帧率已下调", "Sampling FPS was reduced"),
    "superpod.degrade.skipped_l2": ("部分窗口细看已跳过（预算）", "Some window reviews were skipped (budget)"),
    "superpod.degrade.skipped_l3": ("帧级验证已跳过（预算/未请求）", "Frame-level verification skipped (budget/not requested)"),
    "superpod.degrade.rate_limited": ("限流后重排并继续", "Rate limited; requeued and continued"),
    "superpod.degrade.timeout": ("单点超时后按缺口记录", "A task timed out and was recorded as a gap"),
    "superpod.degrade.unavailable": ("依赖不可用，已如实降级", "A dependency was unavailable; degraded honestly"),
    "superpod.degrade.budget_exceeded": ("预算触顶，停止派发新节点", "Budget exhausted; stopped dispatching new tasks"),
    "superpod.degrade.parse_error": ("输出不可解析，未重试超过一次", "Unparseable output; not retried more than once"),
    "superpod.degrade.index_missing": ("没有可用索引，本次重新解码", "No usable index; decoded from the source"),
    "superpod.degrade.detector_unverified": (
        "批量检测器不是卫星/俯视模型；未命中不代表没有目标，结果仅作链路验证",
        "Batch detector is not a satellite/overhead model; no hit does not mean no target; results are pipeline validation only",
    ),
    "superpod.note.unscanned_not_nothing": ("“未覆盖”不等于“没有事件”", "“Not scanned” does not mean “nothing happened”"),
    "superpod.note.partial_gap": ("部分节点未完成，缺口见覆盖账本", "Some tasks did not finish; see the coverage ledger"),
    "superpod.note.no_baseline": ("尚未登记同预算基线，不能宣称加速", "No same-budget baseline is registered; no speed-up may be claimed"),
    "superpod.boundary.throughput": ("并发受真实网关吞吐与租户配额约束，不是无限并发", "Concurrency is bounded by real gateway throughput and tenant quota; it is not unlimited"),
    "superpod.boundary.accuracy": ("不承诺全场景准确率；结果按场景包与评测集分层声明", "No all-scenario accuracy is promised; results are declared per pack and evaluation set"),
    "superpod.boundary.frame": ("帧级 fan-out 默认关闭，只在有子问题/ROI/触发器时启用", "Frame-level fan-out is off by default; it runs only with a sub-question, ROI and trigger"),
}

_VERDICT_STRINGS: dict[str, tuple[str, str]] = {
    # 三态结论（031 FR-001/002）
    "verdict.state.confirmed": ("已确认", "Confirmed"),
    "verdict.state.rejected": ("已否决", "Rejected"),
    "verdict.state.unreviewed": ("未复核", "Not reviewed"),
    # 未复核原因（031 FR-003，封闭集合）
    "verdict.reason.truncated": ("输出被截断", "Output truncated"),
    "verdict.reason.timeout": ("网关超时/不可用", "Gateway timeout / unavailable"),
    "verdict.reason.empty": ("空响应", "Empty response"),
    "verdict.reason.unparsable": ("无法解析", "Unparseable output"),
    "verdict.reason.insufficient_evidence": ("模型自判证据不足", "Model reported insufficient evidence"),
    "verdict.reason.criteria_conflict": ("正例与反例同时命中", "Positive and negative criteria both hit"),
    "verdict.reason.budget_exhausted": ("预算耗尽", "Budget exhausted"),
    # 记录与报告（031 FR-004/009/014）
    "verdict.note.unreviewed_not_nothing": ("“未复核”不等于“没有发生”", "“Not reviewed” does not mean “nothing happened”"),
    "verdict.note.inconsistent": ("同一候选的两次裁决不一致，已保留全部尝试", "Two verdicts on the same candidate disagree; all attempts kept"),
    "verdict.note.evidence_missing": ("缺少模型原话，仅进“已知局限”", "No model quote; moved to known limitations"),
    "verdict.record.criteria": ("判据", "Criteria"),
    "verdict.record.version": ("版本", "Version"),
}

_SESSION_STRINGS: dict[str, tuple[str, str]] = {
    "session.status.created": ("已创建", "Created"),
    "session.status.queued": ("排队中", "Queued"),
    "session.status.running": ("调查中", "Running"),
    "session.status.preprocessing": ("预处理中", "Preprocessing"),
    "session.status.awaiting_confirmation": ("等待确认", "Awaiting confirmation"),
    "session.status.verifying": ("复核中", "Verifying"),
    "session.status.answered": ("已完整回答", "Answered"),
    "session.status.partial": ("部分完成", "Partial"),
    "session.status.failed": ("失败", "Failed"),
    "session.status.cancelling": ("取消中", "Cancelling"),
    "session.status.cancelled": ("已取消", "Cancelled"),
    "session.status.archived": ("已归档", "Archived"),
    "session.delivery.pending": ("待生成", "Pending"),
    "session.delivery.queued": ("生成排队中", "Queued"),
    "session.delivery.building": ("生成中", "Building"),
    "session.delivery.validating": ("校验中", "Validating"),
    "session.delivery.delivered": ("已交付", "Delivered"),
    "session.delivery.missing": ("缺失", "Missing"),
    "session.delivery.failed": ("生成或校验失败", "Failed"),
    "session.delivery.cancelled": ("已取消", "Cancelled"),
    "session.delivery.superseded": ("已被新版本取代", "Superseded"),
    "session.provider.ready": ("可用", "Ready"),
    "session.provider.degraded": ("降级可用", "Degraded"),
    "session.provider.blocked": ("已阻塞", "Blocked"),
    "session.provider.unavailable": ("不可用", "Unavailable"),
    "session.provider.evaluation_only": ("仅限沙箱评测", "Evaluation only"),
    "session.provider.withdrawn": ("已撤回", "Withdrawn"),
    "session.error.not_found": ("找不到该调查或其证据（不存在、属于其它用户，或当前不可见）。", "The investigation or evidence was not found (missing, owned by another user, or not visible)."),
    "session.error.question_graph_open": ("仍有必需子问题未闭合，不能完整结案。", "Required subquestions remain open; the investigation cannot be fully answered."),
    "session.error.delivery_incomplete": ("必需交付物不存在或未通过校验，不能完整结案。", "Required deliveries are missing or failed validation; the investigation cannot be fully answered."),
    "session.error.budget_exceeded": ("预算已触顶；仅保留已取得的证据和未完成事项，不能完整结案。", "The budget is exhausted. Preserve obtained evidence and unresolved items; do not mark the investigation answered."),
    "session.error.capability_gap": ("缺少完成该调查所需的真实能力或判据；请查看能力缺口和可执行替代路径。", "A required capability or criterion is unavailable. Review the capability gap and executable alternatives."),
    "session.error.verification_unsupported": ("内容或推理复核不支持当前结论；相关子问题已重新打开。", "Content or reasoning review does not support the claim; affected subquestions have been reopened."),
    "session.error.evidence_withdrawn": ("相关证据已撤回，旧结论不得继续使用，需重新调查。", "Evidence has been withdrawn. The previous conclusion cannot be used and requires reinvestigation."),
    "session.error.no_progress": ("连续动作没有新增证据，必须换窗口、换方法、回退或停止。", "Repeated actions produced no new evidence. Change the window or method, fall back, or stop."),
    "session.error.cost_approval_required": ("该支出缺少与当前配置匹配的用户或租户批准；价格、币种或余额未知时不得按零放行。", "This spend lacks user or tenant approval bound to the current configuration. Unknown price, currency or balance is never treated as zero."),
    "session.error.trace_upstream_unavailable": ("041 轨迹写入或读取不可用；禁止创建本地备用轨迹账本。", "The 041 trace writer or reader is unavailable. Do not create a local fallback trace ledger."),
    "session.error.provider_unavailable": ("所需 Provider 当前不可用；相关覆盖记为失败，不得写成未检出。", "The required provider is unavailable. Record the coverage as failed, not as a negative detection."),
    "session.error.provider_timeout": ("Provider 调用超时；保留已发生成本和失败覆盖，不得伪装成功。", "The provider call timed out. Preserve incurred costs and failed coverage instead of claiming success."),
    "session.error.revision_conflict": ("调查状态已被新修订取代，请基于最新 revision 重试。", "The investigation advanced to a newer revision. Retry against the latest revision."),
    "session.error.superseded": ("当前动作已被新计划或新修订取代，不能继续按旧计划执行。", "This action was superseded by a newer plan or revision and cannot continue under the old plan."),
    "session.error.late_rejected": ("结果在取消或新修订后到达，仅保留审计与成本对账，不合并进当前状态。", "The result arrived after cancellation or a newer revision. Keep audit and cost reconciliation only; do not merge it into current state."),
    "session.error.confirmation_required": ("该工具调用需要按工具确认后才能执行。", "This tool invocation requires tool-specific confirmation before execution."),
    "session.error.source_timing_invalid": ("缺少可核验的源帧 PTS/timebase，不能用标称帧率伪造精确边界。", "Verifiable source-frame PTS/timebase is missing. Nominal FPS cannot be used to fabricate a precise boundary."),
    "session.error.seek_measurement_required": ("缺少实际 seek 落点及 signed/absolute error，不能声称时间定位已验证。", "The actual seek landing frame and signed/absolute error are missing. Temporal localization is not verified."),
    "session.error.boundary_review_required": ("缺少前态/过程/后态相邻源帧复核或有效不确定区间，不能标记精确边界。", "Before/process/after source-frame review or a valid uncertainty interval is missing. Do not claim a precise boundary."),
    "session.error.invalid_action_state_evidence": ("动作、结束或结果缺少对应过程/后态/反证，不能互相补写。", "Process, ending, outcome or counter-evidence is missing. Action and outcome states cannot be inferred from one another."),
    "session.error.invalid_resolution_confidence": ("分类、内容不可判定与观测不可用混用，或置信度未按证据政策计算。", "Category, content-undeterminable and observation-unavailable are conflated, or confidence was not computed by the evidence policy."),
    # 045 T004: Wing A capability gaps & Wing B Rails bilingual strings
    "session.error.referring_expression_unavailable": ("开放词汇或参考图指称模型未启用或权重缺失；禁止用 COCO 闭集类别近似替猜，请改用 inspect_video_window(zoom/dense_frames) 观察局部画面。", "The open-vocabulary or reference-crop referring model is disabled or missing weights. Closed-set COCO substitution is prohibited; use inspect_video_window(zoom/dense_frames) instead."),
    "session.error.reid_extractor_unavailable": ("外观 ReID 特征提取器未启用或权重缺失；禁止在缺乏特征比对证据时自动合并轨迹身份。", "The appearance ReID feature extractor is disabled or missing weights. Track identities cannot be merged without feature comparison evidence."),
    "session.error.interaction_attribution_unavailable": ("行为者—客体交互归因所需的轨迹或姿态证据不足；重度遮挡下仅输出状态变化方向，不指定唯一行为者。", "Insufficient track or posture evidence for actor-object interaction attribution. Under heavy occlusion only state-change direction is reported without naming an actor."),
    "session.error.instance_mask_unavailable": ("实例或接触掩码模型不可用；禁止用粗边界框重叠冒充像素级掩码接触。", "The instance or contact mask backend is unavailable. Coarse bounding-box overlap must not be presented as pixel-mask contact."),
    "session.error.bbox_proxy_not_pixel_mask": ("掩码分割仅退化为边界框矩形代理（非像素级分割，无有效图像或前景分离失败），禁止按像素轮廓确认接触。", "Mask segmentation fell back to a rectangular bbox proxy rather than pixel segmentation (non-image input or failed foreground separation); pixel-contour contact cannot be confirmed."),
    "session.error.mask_degenerate_invalid": ("实例掩码退化率超过 0.50 阈值，当前掩码判定为无效，不可用于精确几何接触确认。", "The instance mask degenerate ratio exceeded the 0.50 threshold; the mask is invalid and cannot support contact confirmation."),
    "session.error.unknown_question_id": ("显式指定的子问题 ID {question_id!r} 不在当前会话问题图中（可用 ID：{known}）；禁止静默改绑到其他问题。", "Explicitly specified question_id {question_id!r} is not in the live question graph (valid IDs: {known}); silent fallback to another question is forbidden."),
    "session.error.unknown_hypothesis_id": ("显式指定的假说 ID {hypothesis_id!r} 不在当前会话假说集中（可用 ID：{known}）。", "Explicitly specified hypothesis_id {hypothesis_id!r} is not in the live hypothesis set (valid IDs: {known})."),
    "session.error.unknown_target_handle": ("目标句柄 {handle_id!r} 不在当前会话实体或轨迹账本中；请先运行 detect_window 或 refer_window 取得真实句柄。", "Target handle {handle_id!r} is not in the live entity or tracklet registry; run detect_window or refer_window to obtain a real handle."),
    "session.error.handle_source_mismatch": ("目标句柄 {handle_id!r} 属于片源 {actual_source}，不可越源用于 {requested_source}。", "Target handle {handle_id!r} belongs to source {actual_source} and cannot be applied to {requested_source}."),
    "session.error.crop_unavailable": ("无法从视频窗口内对应轨迹帧抽取真实图像裁片（缺帧或轨迹框不在该时窗内），禁止传入空图像比对。", "Cannot extract real image crops from video frames for the requested tracks in this window; null-crop comparison is prohibited."),
    "session.rail.planning_hint": ("根据当前已接受观测与覆盖缺口动态更新子问题与竞争假说。", "Dynamically update subquestions and competing hypotheses from accepted observations and coverage gaps."),
    "session.rail.completion_blocked": ("存在未闭合必需子问题、未复核结论或覆盖缺口，拦截提前停机并继续取证。", "Open required subquestions, unreviewed claims, or coverage gaps remain; early termination was intercepted to continue evidence collection."),
    "session.rail.subagent_dispatched": ("在父会话租户权限与剩余预算内派生隔离视觉子调查，产物以非确认态回流。", "Dispatched an isolated visual sub-investigation within parent tenant scope and remaining budget; findings merge back as unconfirmed candidates."),
    "session.rail.skill_injected": ("已挂载声明式领域分析技能卡（外部文本仅作分析参考，不可越权修改工具边界）。", "Mounted declarative domain skill card (external text is advisory only and cannot override tool boundaries)."),
    "session.rail.memory_folded": ("视觉工作记忆已执行预算内折叠，已钉扎关键帧指针与强否定区间并清退已撤回结论。", "Visual working memory folded within budget, preserving pinned frame locators and negative spans while evicting retracted claims."),
}

# 055 区域多路视频联合勘查：区域/机位/时钟/融合/案卷双语文案（宪法 IV 同批成对）。
_REGION_STRINGS: dict[str, tuple[str, str]] = {
    "region.error.group_not_found": ("区域组不存在或无权访问。", "Region group not found or not accessible."),
    "region.error.edge_not_found": ("拓扑边不存在或无权访问。", "Topology edge not found or not accessible."),
    "region.error.calibration_not_found": ("时钟标定不存在或无权访问。", "Clock calibration not found or not accessible."),
    "region.error.source_not_authorized": ("源视频不存在或不属于当前用户。", "Source video not found or not owned by the current user."),
    "region.error.unknown_offset_must_be_null": ("未知对齐的时钟偏移必须为空，不得伪造为 0。", "Clock offset for unknown alignment must be null; it must not be fabricated as 0."),
    "region.error.invalid_topology_edge": ("拓扑边非法：禁止自环，且通行时间下界不得大于上界。", "Invalid topology edge: self-loops are forbidden and min pass time must not exceed max."),
    "region.error.name_bilingual_required": ("名称必须中英双语成对提供。", "Name must be provided in both Chinese and English."),
    "region.error.camera_not_found": ("机位成员不存在或不属于该区域组。", "Camera member not found in this region group."),
    "region.error.investigation_not_found": ("勘查不存在或无权访问。", "Investigation not found or not accessible."),
    "region.error.validation_failed": ("请求参数非法。", "Invalid request parameters."),
    "region.error.invalid_alignment": ("对齐状态必须是 shared/measured/unknown 三态之一。", "Alignment must be one of shared/measured/unknown."),
    "region.error.invalid_offset_source": ("偏移来源必须是 manual/anchor/unknown 之一。", "Offset source must be one of manual/anchor/unknown."),
    "region.error.measured_offset_required": ("实测对齐必须同时提供偏移与不确定度。", "Measured alignment requires both offset and uncertainty."),
    "region.error.anchor_values_required": ("锚点实测必须提供 anchor_from_ms 与 anchor_to_ms。", "Anchor-based calibration requires anchor_from_ms and anchor_to_ms."),
    "region.error.shared_offset_must_be_zero": ("共享时基的偏移只能为空或 0。", "A shared-timebase offset must be null or 0."),
    "region.error.reachability_input": ("接力判定输入非法：需要 elapsed_s 或成对的 t_from_s/t_to_s，偏移须带置信与窗口。", "Invalid reachability input: provide elapsed_s or both t_from_s/t_to_s; offsets need confidence and a window."),
    "region.error.timeline_sources_required": ("必须提供 source_ids 或 group_id 之一。", "Provide either source_ids or group_id."),
    "region.error.fuse_not_implemented": ("区域融合归约器由 US5 提供，尚未实现；本端点暂不产出融合事件。", "The region fusion reducer is delivered by US5 and is not implemented yet; this endpoint does not produce fused events."),
    "region.error.budget_exhausted": ("父剩余预算不足，无法签发子调查租约。", "Parent remaining budget is insufficient to issue a child investigation lease."),
    "region.error.capability_gap_zones": ("该源缺少区域参数（zones），无法执行监测；请补充本路区域预设。", "This source lacks zone parameters for monitoring; provide its zone preset."),
    "region.error.multi_video_single_mode": ("{mode} 模式按单路确定性管线执行，暂不支持一次提交多路；请逐路分别提交，或改用统一勘查入口（auto/analysis）做区域联合分析。已拒绝静默截取首段。", "The {mode} mode runs a single-source deterministic pipeline and does not yet accept multiple sources at once; submit each source separately, or use the unified investigation entry (auto/analysis) for joint region analysis. Silent first-source truncation is rejected."),
    "region.declaration.unaligned": ("未做墙钟对齐（缺拍摄时间/时钟标定），按不确定度扩窗。", "No wall-clock alignment performed (missing capture time/clock calibration); window expanded by uncertainty."),
    "region.declaration.unsubmitted": ("因并发/预算上限未提交，计入未看覆盖。", "Not submitted due to concurrency/budget cap; counted as unseen coverage."),
    "region.declaration.non_independent": ("副本或同独立组，仅作非独立佐证。", "Duplicate or same independence group; counted as non-independent corroboration only."),
    "region.declaration.candidate_only": ("外观相似≠身份确认，仅为候选关联，需人工复核。", "Appearance similarity is not identity confirmation; candidate association only, requires human review."),
    "region.reid.uncalibrated": ("跨源外观余弦未标定（calibrated=False）：当前 omni_v1 特征空间不是专用 re-ID 空间，相似度仅作候选线索，需人工复核，严禁据此确认身份。", "Cross-source appearance cosine is uncalibrated (calibrated=False): the current omni_v1 feature space is not a dedicated re-ID space; similarity is a candidate lead only, requires human review, and must never be used to confirm identity."),
    "region.withdraw.fused_stale": ("引用该记忆的区域融合结论已标 stale（仅标记，不改写历史审计）；需重新融合/复核后才可信。", "Region fusion conclusions citing this memory are marked stale (flag only; historical audit is not rewritten); they must be re-fused/re-reviewed before being trusted."),
    "region.declaration.empty_timeline": ("没有已分析产物；时间线为空不代表没有异常。", "No analyzed artifacts; an empty timeline does not mean there are no anomalies."),
    "region.declaration.fusion_pending": ("融合归约尚未执行（US5）；本案卷为只读投影，融合事件/覆盖/成本以已落库事实为限。", "Fusion has not run yet (US5); this dossier is a read-only projection limited to persisted facts."),
    "region.declaration.no_topology": ("未登记拓扑，接力判定为未知（非拒绝）。", "No topology registered; relay verdict is unknown (not rejected)."),
    "region.declaration.measurement_estimate": ("占用为估计值而非精确人数；分级相对本机位分布，跨机位不可直接比较。", "Occupancy is an estimate, not an exact headcount; levels are relative to each camera's own distribution and not comparable across cameras."),
    "region.alignment.shared": ("共享时基", "Shared timebase"),
    "region.alignment.measured": ("实测对齐", "Measured alignment"),
    "region.alignment.unknown": ("未知对齐", "Unknown alignment"),
    "region.reachability.possible": ("物理可达", "Physically reachable"),
    "region.reachability.rejected": ("物理不可达", "Physically unreachable"),
    "region.reachability.unknown": ("可达性未知", "Reachability unknown"),
    "region.dossier.title": ("区域案卷", "Region Dossier"),
    "region.dossier.timeline": ("墙钟时间线", "Wall-clock timeline"),
    "region.dossier.fused_events": ("融合区域事件", "Fused region events"),
    "region.dossier.candidates": ("跨源候选关联", "Cross-source candidate associations"),
    "region.dossier.coverage": ("逐源覆盖", "Per-source coverage"),
    "region.dossier.gaps": ("区域覆盖缺口", "Region coverage gaps"),
    "region.dossier.unexplained": ("未解释时段", "Unexplained periods"),
    "region.dossier.limitations": ("已知局限", "Known limitations"),
    "region.dossier.cost": ("成本双账", "Dual cost account"),
    "region.dossier.independent_corroboration": ("独立佐证计数", "Independent corroboration count"),
    "region.fusion.merged": ("同一事件多机位佐证", "Same event corroborated across cameras"),
    "region.fusion.independent": ("独立事件（不合并）", "Independent events (not merged)"),
    "region.scope.updated": ("会话范围已更新", "Session scope updated"),
    "region.scope.replaced": ("已换片：旧源绑定解除，失效帧覆盖清空", "Sources replaced: old bindings released and stale frame coverage cleared"),
    "region.child.merged": ("跨源子调查结论已以非确认态合入父案卷", "Cross-source child findings merged into the parent dossier as unconfirmed"),
    # 055 US2 真实跨源子勘查（T016–T024）新增声明，双语成对（宪法 IV）。
    "region.child.suspected": ("子调查结论出生为「疑似」且不进正文，须经父侧四层复核方可晋升；冲突双方保留，不投票。", "Child findings are born suspected and body-ineligible; promotion requires the parent's four-layer review. Conflicts keep both sides, no voting."),
    "region.child.request_invalid": ("跨源子调查请求非法或缺少父问题绑定。", "The cross-source child request is invalid or lacks a parent question binding."),
    "region.child.executor_unavailable": ("子勘查执行器未接线；该源范围保持未覆盖，不伪造结论。", "Child investigation executor is not wired; this source range remains uncovered, no fabricated conclusion."),
    "region.child.depth_limit": ("子勘查不再派生孙勘查（有界深度）；该源范围保持未覆盖。", "Child investigations do not spawn grandchildren (bounded depth); this source range remains uncovered."),
    "region.child.runtime_unavailable": ("子勘查运行时不可用（{reason}）；该源范围保持未覆盖，不伪造结论。", "Child investigation runtime unavailable ({reason}); this source range remains uncovered, no fabricated conclusion."),
    "region.child.assembly_failed": ("子勘查装配失败（{reason}）；该源范围保持未覆盖。", "Child investigation assembly failed ({reason}); this source range remains uncovered."),
    "region.child.react_failed": ("该源的子勘查失败（{reason}）；其他来源可继续，失败不得解释为未检出。", "This source's child investigation failed ({reason}); sibling sources may continue, failure is not a negative finding."),
    "region.child.no_evidence": ("子勘查未产出可核验证据图；该源范围保持未覆盖，不伪造结论。", "The child investigation produced no verifiable evidence graph; this source range remains uncovered, no fabricated conclusion."),
    "region.child.partial": ("子勘查仅部分完成或降级（{status}）；失败区间保持未覆盖，不得把失败解释为未检出。", "The child investigation only partially completed or degraded ({status}); failed ranges remain uncovered, and failure must not be read as a negative finding."),
    "region.child.failed_range": ("子调查失败区间计入区域覆盖缺口与局限，不抵消其它源的覆盖与结论。", "Child failed ranges are counted as region coverage gaps and limitations; they do not cancel other sources' coverage or findings."),
    # 055 US5 融合归约器/区域案卷（T042–T046）新增声明，双语成对（宪法 IV）。
    "region.fusion.event_name": ("{type} · {subject}", "{type} · {subject}"),
    "region.fusion.missing_triplet": ("融合事件 {ref} 缺证据三元组（帧区间/测量值/模型原话任一项），只进已知局限，不进正文。", "Fused event {ref} lacks the evidence triplet (any of frame interval / measurement / model quote); it goes to known limitations only, not the body."),
    "region.fusion.overlap_candidate_only": ("{a} 与 {b} 时钟未对齐，区间重叠仅为候选陈述，未判定为同一事件，禁判已确认。", "Clocks of {a} and {b} are unaligned; interval overlap is a candidate statement only, not judged as the same event, and confirmation is forbidden."),
    "region.fusion.measurement_only": ("融合事件 {ref} 仅有测量轨证据，未经语义复核，保持未复核态（测量层不输出语义结论）。", "Fused event {ref} has measurement-track evidence only and no semantic review; it remains unreviewed (the measurement layer does not issue semantic conclusions)."),
    "region.fusion.rejected_independent": ("{a} 与 {b} 拓扑可达性被拒绝（物理不可达），事件保持独立不合并。", "Reachability between {a} and {b} was rejected (physically unreachable); the events remain independent and are not merged."),
    "region.fusion.no_artifacts": ("源 {source} 没有已分析产物（测量/语义两轨均缺），计入区域覆盖缺口。", "Source {source} has no analyzed artifacts (both measurement and semantic tracks missing); counted as a region coverage gap."),
    "region.fusion.unsubmitted": ("源 {source} 因并发/预算上限未提交，计入未看覆盖。", "Source {source} was not submitted due to concurrency/budget caps; counted as unseen coverage."),
    "region.fusion.camera_fallback": ("部分源缺 camera_id，已用 video_id 兜底标识机位（可追溯，非真实机位登记）。", "Some sources lack camera_id; video_id is used as a fallback camera label (traceable, not a registered camera identity)."),
    "region.fusion.claim_no_evidence": ("子勘查命题 {ref} 无模型原话且无测量值，不构成可核验佐证，未参与融合计数（仅留痕）。", "Child claim {ref} has neither a model quote nor a measurement; it is not verifiable corroboration and was excluded from fusion counting (recorded for audit only)."),
    "region.dossier.source_failed": ("源 {source} 勘查失败，其区间计入区域覆盖缺口，不抵消其它源的覆盖与结论。", "Investigation of source {source} failed; its interval is counted as a region coverage gap and does not cancel other sources' coverage or findings."),
    "region.dossier.not_confirmed": ("事件 {ref} 为疑似/未复核态（证据门未满足），未进正文。", "Event {ref} is suspected/unreviewed (evidence gate not met) and is not included in the body."),
}

# ---------------------------------------------------------------------------
# 056 华为云就绪：入库状态枚举 / 上传与账号文案 / 白名单提示 / 华为 MaaS 预设
# ---------------------------------------------------------------------------
_CLOUD_STRINGS: dict[str, tuple[str, str]] = {
    "cloud.ingest.probing": ("探测中", "Probing"),
    "cloud.ingest.normalizing": ("归一化中", "Normalizing"),
    "cloud.ingest.counting": ("精确计数中", "Counting frames"),
    "cloud.ingest.ready": ("就绪", "Ready"),
    "cloud.ingest.capability_gap": ("可播放·分析受限", "Playable · analysis limited"),
    "cloud.ingest.failed": ("入库失败", "Ingest failed"),
    "cloud.ingest.unknown": ("未探测", "Not probed"),
    "cloud.ingest.processing": ("入库处理中，请稍候…", "Processing ingest, please wait…"),
    "cloud.preset.huawei_maas.label": ("华为云 MaaS", "Huawei Cloud MaaS"),
    "cloud.preset.huawei_maas.note": (
        "base_url 与模型 ID 以华为官方文档核实后填写；保存后请拉取模型并测试。",
        "Verify base_url and model IDs against Huawei's official docs; after saving, fetch models and test.",
    ),
    "cloud.allowlist.hint": (
        "逗号分隔主机名（小写，不含协议/路径/端口/通配符）。",
        "Comma-separated hostnames (lowercase, no scheme/path/port/wildcard).",
    ),
    "cloud.allowlist.empty_warning": (
        "白名单为空 = 允许任意公网模型地址。这放宽了 SSRF 防护，请仅在可信部署中留空；生产建议填写具体主机名。",
        "An empty allowlist permits any public model URL. This relaxes SSRF protection; leave it empty only in trusted deployments, and set explicit hostnames in production.",
    ),
    "cloud.upload.reason.undecodable": ("文件损坏或编码无法解码", "the file is corrupt or its codec cannot be decoded"),
    "cloud.upload.reason.no_video_stream": ("文件中没有视频流", "the file contains no video stream"),
    "cloud.upload.reason.probe_timeout": ("媒体探测超时", "media probing timed out"),
    "cloud.upload.probe_dependency_missing": (
        "服务器缺少媒体探测依赖（ffprobe/ffmpeg），暂时无法受理上传。这不是文件的问题——请联系管理员安装后重试。",
        "The server is missing media-probe dependencies (ffprobe/ffmpeg) and cannot accept uploads right now. This is not a problem with your file; ask the administrator to install them and retry.",
    ),
    "cloud.upload.storage_quota_exceeded": (
        "您的存储空间配额已用尽，本次上传被拒绝。请清理不用的视频，或联系管理员上调配额。",
        "Your storage quota is exhausted; this upload was rejected. Delete unused videos or ask the administrator to raise the quota.",
    ),
    "cloud.upload.accept_hint": (
        "支持常见视频容器；也可选择「全部文件」，是否受理由服务端解码验证决定。",
        "Common video containers are supported; you may also choose “All files” — acceptance is decided by server-side decoding.",
    ),
    "cloud.register.rate_limited": ("注册尝试过于频繁，请在 {retry_after} 秒后重试。", "Too many registration attempts. Please retry in {retry_after} seconds."),
    "cloud.register.locked": ("注册暂时被锁定，请稍后重试或联系管理员。", "Registration is temporarily locked. Please retry later or contact the administrator."),
    "cloud.invite.invalid": ("邀请码无效或已停用。", "The invite code is invalid or disabled."),
    "cloud.password.changed": ("口令已更新。", "Your password has been updated."),
    "cloud.password.other_devices_out": (
        "为安全起见，其他设备上的登录已全部退出，需重新登录。",
        "For security, sessions on all other devices have been signed out and must sign in again.",
    ),
}

_INSPECTION_059_STRINGS: dict[str, tuple[str, str]] = {
    # 059 视频深度侦查原语、误差边界、暗房与三态诚实降级文案
    "inspect.err.metric_uncalibrated": (
        "当前视频缺少单应地面标定或局部已知尺寸参照，无法输出可信米制距离（仅返回像素尺度）。",
        "No valid homography calibration or local reference scale is available; metric distance is omitted (pixel scale only).",
    ),
    "inspect.err.high_perspective_uncertainty": (
        "目标位于极端远景或浅视角区域，一阶误差传递 2σ/d 超过 35% 阈值，拒绝输出虚假米制读数。",
        "Target lies in the far perspective field where 2σ/d exceeds 35%; exact metric distance is refused.",
    ),
    "inspect.err.target_pair_required": (
        "缺少成对目标轨迹或实体标识，无法执行同纵深对比。",
        "A pair of tracklets or entities is required for relative ground-plane depth comparison.",
    ),
    "inspect.err.sr_model_unavailable": (
        "条件神经超分当前未开启或未通过独立对比 GT 评估门控，仅可使用物理暗房（physical）或原生放大（none）。",
        "Conditional neural super-resolution is disabled or not yet cleared by GT evaluation; use physical enhancement or raw zoom.",
    ),
    "inspect.err.reverse_span_exceeded": (
        "倒放窗口超出单次最大时长限制（30s），请缩小时间区间后重试。",
        "Reverse inspection span exceeds the 30s single-window cap; narrow the time range and retry.",
    ),
    "inspect.err.reverse_inspect_disabled": (
        "关键窗口倒放开关当前已关闭，已退回规范时间正序检查。",
        "Reverse-order inspection is currently disabled; falling back to canonical forward temporal order.",
    ),
    "inspect.err.darkroom_timeout": (
        "物理数字暗房超出 4s 处理上限，已回退原生最锐利单帧对比展示。",
        "Physical darkroom exceeded the 4s processing budget; falling back to the sharpest native frame.",
    ),
    "inspect.err.mfsr_skipped_low_parallax": (
        "连续帧有效亚像素视差低于 0.15px（静态编码块），已短路多帧融合，仅输出最锐利单帧 + 亮度增强。",
        "Inter-frame subpixel parallax is below 0.15px (static macroblocks); multi-frame fusion skipped in favor of Lucky Frame + CLAHE.",
    ),
    "inspect.err.referring_expression_unavailable": (
        "开放词汇定位后端尚未加载权重，无法执行文本指代分割。",
        "Open-vocabulary referring weights are unavailable; zero-shot referring localization cannot run.",
    ),
    "inspect.err.face_restoration_prohibited": (
        "依据系统隐私与宪法 III 红线，严禁注册或加载任何人脸超分/面部恢复/生物特征比对模型。",
        "Registering or loading face restoration or biometric identification models is strictly prohibited by Constitution III.",
    ),
    "inspect.err.enhanced_aid_measurement_rejected": (
        "增强视觉辅助产物（physical_visual_aid / neural_visual_aid）严禁输入物理测距、掩码或外观比对，请使用原生图像。",
        "Enhanced visual-aid outputs cannot be used for physical measurement, segmentation masks, or ReID; use native raw frames.",
    ),
    "inspect.audio.audio_present": ("音轨可用（声学通道已分析）", "Audio present (acoustic channel analyzed)"),
    "inspect.audio.audio_absent": ("无可用音轨（无法判定声音异常）", "Audio absent (cannot assert absence of acoustic events)"),
    "inspect.audio.asr_unavailable": ("语音转写权重未加载（仅完成声学能量通道）", "ASR unavailable (acoustic energy channel only)"),
    "inspect.badge.reverse": ("[REV 倒放]", "[REV]"),
    "inspect.badge.raw_native": ("原生帧 RAW", "RAW NATIVE"),
    "inspect.badge.enhanced_phys": ("物理暗房 ENHANCED (l_phys · 辅助读图)", "ENHANCED (l_phys · visual aid)"),
    "inspect.badge.enhanced_neural": ("神经超分 ENHANCED (l_neural · 不可推翻原生观测)", "ENHANCED (l_neural · non-authoritative aid)"),
    "inspect.bookmark.open": ("待核查书签", "Open bookmark"),
    "inspect.bookmark.resolved": ("已回看核销", "Resolved bookmark"),
    "inspect.segment.mounted": ("分段上下文已挂载", "Segment mounted"),
    "inspect.segment.unmounted": ("分段上下文已卸载", "Segment unmounted"),
    "inspect.tool.mark_moment": (
        "轻量只写书签工具：记录可疑时段/ROI/目标句柄待后续回看。",
        "Lightweight write-only bookmark tool to pin suspicious intervals/ROI/target handles for later revisit.",
    ),
    "inspect.tool.measure_geometry_window": (
        "基于单一几何事实源执行同纵深比对、TTC 或带 Jacobian 误差边界的地面单应物理测距。",
        "Compute ground-plane depth comparison, relative TTC, or Jacobian-bounded homography distance using canonical geometry.",
    ),
    "inspect.tool.segment_context": (
        "按需挂载或卸载长视频 L2 精细分段上下文（只出后续提示词窗口，041 轨迹与 DB 全量保留）。",
        "Mount or unmount long-video L2 segment details from active prompt context without removing 041 trace or DB records.",
    ),
}

STRINGS.update(_SESSION_STRINGS)
STRINGS.update(_STATS_STRINGS)
STRINGS.update(_ZONE_STRINGS)
STRINGS.update(_STATION_STRINGS)
STRINGS.update(_SUPERPOD_STRINGS)
STRINGS.update(_VERDICT_STRINGS)
STRINGS.update(_REGION_STRINGS)
STRINGS.update(_CLOUD_STRINGS)
STRINGS.update(_INSPECTION_059_STRINGS)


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


def camera_mode_name(value: str, lang: str = "zh") -> str:
    table = CAMERA_MODE_ZH if lang == "zh" else CAMERA_MODE_EN
    return table.get(value, value)


def scene_type_name(value: str, lang: str = "zh") -> str:
    table = SCENE_TYPE_ZH if lang == "zh" else SCENE_TYPE_EN
    return table.get(value, value)


def calibration_status_name(value: str, lang: str = "zh") -> str:
    table = CALIBRATION_STATUS_ZH if lang == "zh" else CALIBRATION_STATUS_EN
    return table.get(value, value)


def validity_name(value: str, lang: str = "zh") -> str:
    table = MEASUREMENT_VALIDITY_ZH if lang == "zh" else MEASUREMENT_VALIDITY_EN
    return table.get(value, value)


def invalid_reason_name(value: str, lang: str = "zh") -> str:
    table = INVALID_REASON_ZH if lang == "zh" else INVALID_REASON_EN
    return table.get(value, value)


def post_impact_cue_name(value: str, lang: str = "zh") -> str:
    table = POST_IMPACT_CUE_ZH if lang == "zh" else POST_IMPACT_CUE_EN
    return table.get(value, value)


def question_type_name(value: str, lang: str = "zh") -> str:
    table = QUESTION_TYPE_ZH if lang == "zh" else QUESTION_TYPE_EN
    return table.get(value, value)


def coverage_mode_name(value: str, lang: str = "zh") -> str:
    table = COVERAGE_MODE_ZH if lang == "zh" else COVERAGE_MODE_EN
    return table.get(value, value)


def slot_status_name(value: str, lang: str = "zh") -> str:
    table = SLOT_STATUS_ZH if lang == "zh" else SLOT_STATUS_EN
    return table.get(value, value)


def termination_name(value: str, lang: str = "zh") -> str:
    table = TERMINATION_ZH if lang == "zh" else TERMINATION_EN
    return table.get(value, value)


def chain_relation_name(value: str, lang: str = "zh") -> str:
    table = CHAIN_RELATION_ZH if lang == "zh" else CHAIN_RELATION_EN
    return table.get(value, value)


def evidence_kind_name(value: str, lang: str = "zh") -> str:
    table = EVIDENCE_KIND_ZH if lang == "zh" else EVIDENCE_KIND_EN
    return table.get(value, value)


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
        ("camera_mode", CAMERA_MODE_ZH, CAMERA_MODE_EN),
        ("scene_type", SCENE_TYPE_ZH, SCENE_TYPE_EN),
        ("calibration_status", CALIBRATION_STATUS_ZH, CALIBRATION_STATUS_EN),
        ("measurement_validity", MEASUREMENT_VALIDITY_ZH, MEASUREMENT_VALIDITY_EN),
        ("invalid_reason", INVALID_REASON_ZH, INVALID_REASON_EN),
        ("post_impact_cue", POST_IMPACT_CUE_ZH, POST_IMPACT_CUE_EN),
        ("question_type", QUESTION_TYPE_ZH, QUESTION_TYPE_EN),
        ("coverage_mode", COVERAGE_MODE_ZH, COVERAGE_MODE_EN),
        ("slot_status", SLOT_STATUS_ZH, SLOT_STATUS_EN),
        ("termination", TERMINATION_ZH, TERMINATION_EN),
        ("chain_relation", CHAIN_RELATION_ZH, CHAIN_RELATION_EN),
        ("evidence_kind", EVIDENCE_KIND_ZH, EVIDENCE_KIND_EN),
    ):
        keys = set(zh_tab) | set(en_tab)
        for key in sorted(keys):
            for lang, tab in (("zh", zh_tab), ("en", en_tab)):
                total += 1
                if not tab.get(key):
                    missing.append((kind, key, lang))

    return {"ok": not missing, "missing": missing, "total": total}
