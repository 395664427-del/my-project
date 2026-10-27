"""交通领域包 manifest：把既有 `scenario.packs.traffic` 包装成 011 契约。

**行为不变**：这里不新增阈值、不改提示词、不改 P0–P6；只是把已经存在的领域知识
声明成 PackManifest，让 Agent/计划/报告有统一的版本与本体可引用。真正的执行仍走
`scenario` 包与既有管线，直到 US3 的 Recipe 桥接上线。
"""

from __future__ import annotations

from ..schema import (
    LocalizedText,
    PackHooks,
    PackCompliance,
    PackEvaluation,
    PackEventType,
    PackManifest,
    PackMeasurement,
    PackOntology,
    PackSeverity,
)

#: 领域事件 → 通用原语。原语是跨领域可复用的动作/状态，不是交通名词。
PRIMITIVES: dict[str, str] = {
    "collision": "contact",
    "scratch": "contact",
    "near_miss": "proximity",
    "abnormal_stop": "stop",
    "illegal_parking": "stop",
    "wrong_way": "direction_violation",
    "debris_spill": "object_on_road",
    "road_obstacle": "object_on_road",
}

#: 领域同义词/口语说法。只放在 pack 内；意图层通过 manifest 读取，不硬编码。
ALIASES: dict[str, list[str]] = {
    "collision": ["事故", "交通事故", "车祸", "撞车", "相撞", "碰撞",
                  "accident", "traffic accident", "crash", "collision"],
    "scratch": ["刮蹭", "剐蹭", "擦碰", "scratch", "sideswipe"],
    "near_miss": ["险情", "危险行为", "差点撞上", "near miss", "close call"],
    "abnormal_stop": ["异常停车", "停在路上", "abnormal stop"],
    "illegal_parking": ["违停", "乱停车", "illegal parking"],
    "wrong_way": ["逆行", "逆向行驶", "反方向", "wrong way", "wrong-way"],
    "debris_spill": ["抛洒物", "掉落物", "货物掉落", "spill", "debris"],
    "road_obstacle": ["路面障碍", "障碍物", "road obstacle", "obstacle"],
}


#: 领域措辞/判据词表：从 pipeline 常量的原值迁入（行为不变）。
HOOKS = PackHooks(
    contact_patterns=[
        r"发生碰撞", r"碰撞发生", r"相撞", r"撞上", r"撞到", r"撞击", r"追尾",
        r"被追尾", r"被撞", r"撞了", r"碰撞", r"collided", r"collision",
        r"crash(?:ed)?", r"rear-?ended", r"struck",
        r"hit\s+(?:the|a|another)\s+(?:car|vehicle|truck|van|pedestrian)",
    ],
    strong_patterns=[
        r"安全气囊", r"气囊(?:弹出|弹开|打开|起爆)", r"气帘",
        r"引擎盖.{0,16}(?:覆盖|遮挡|掀起|变形)",
        r"(?:前挡风玻璃|挡风玻璃).{0,10}(?:遮挡|覆盖|碎裂|破裂)",
        r"车身.{0,8}遮挡", r"画面.{0,10}车身.{0,10}遮挡", r"翻滚", r"侧翻",
        r"翻车", r"失控", r"airbag", r"rolled\s+over", r"overturned",
        r"hood.{0,24}(?:covered|blocked|bent)",
    ],
    stopped_patterns=[
        r"车速.{0,16}(?:降至|降到|降为|从).{0,10}0", r"最终停(?:下|住)",
        r"车辆(?:最终)?停止",
        r"speed.{0,16}(?:to|dropped\s+to|fell\s+to).{0,6}0",
        r"came\s+to\s+a\s+stop",
    ],
    negations=["未", "无", "没有", "避免", "险些", "差点", "不是", "不构成",
               "not ", "no ", "without", "avoid", "nearly "],
    risk_suffix=["风险", "危险", "预警", "warning", "risk"],
    contact_phrases=["碰撞", "相撞", "撞上", "撞到", "撞击", "追尾", "砸中", "接触", "贴靠",
                     "气囊", "安全气囊", "车速由", "降至0", "车辆最终停下", "遮挡前挡风玻璃"],
    contact_negations=["未发生", "未出现", "没有", "未见", "未确认", "无", "未", "非", "不", "避免"],
    traffic_terms=["高速", "车道", "道路", "路口", "行车记录仪", "自车", "本车", "前车",
                   "车辆", "轿车", "货车", "卡车", "客车", "摩托车", "电动车", "行人"],
    road_terms_zh=["高速", "车道", "道路", "路口", "停车场", "匝道", "隧道", "桥梁", "扶梯", "电梯"],
    road_terms_en=["highway", "expressway", "freeway", "roadway", "road", "lane", "intersection",
                   "parking lot", "ramp", "tunnel", "bridge", "guardrail"],
    weather_terms_zh=["雨", "雪", "雾", "夜", "白天", "光照", "逆光", "强光", "地下", "隧道"],
    weather_terms_en=["rain", "snow", "fog", "night", "nighttime", "daylight", "lighting",
                      "glare", "low-light", "dim", "dark", "underground", "tunnel"],
)


def manifest() -> PackManifest:
    from ...scenario import loader

    scenario = loader.load("traffic")
    events = [
        PackEventType(
            id=spec.id,
            display_name=LocalizedText(zh=spec.name_zh, en=spec.name_en),
            level="hazard" if spec.label == "near_miss" else "event",
            severity=spec.severity,
            primitive=PRIMITIVES.get(spec.id, "unknown"),
            aliases=ALIASES.get(spec.id, []),
        )
        for spec in scenario.event_types
    ]
    return PackManifest(
        pack_id="traffic",
        version="1.0.0",
        display_name=LocalizedText(zh=scenario.name_zh, en=scenario.name_en),
        ontology=PackOntology(
            entities=["vehicle", "person", "motorcycle", "bicycle", "roadway", "fixed_object"],
            events=events,
            primitives=sorted(set(PRIMITIVES.values())),
        ),
        measurements=[
            PackMeasurement(
                id="gap_px", unit="px", method="pixel_boundary_scan",
                description=LocalizedText(
                    zh="两目标像素边界的最小间隙", en="Minimum pixel-boundary gap between two targets"),
            ),
            PackMeasurement(
                id="impact_delta_px", unit="px", method="template_matching_phase_correlation",
                description=LocalizedText(
                    zh="接触时刻的冲击型位移转折", en="Impact-type displacement turn at contact"),
            ),
            PackMeasurement(
                id="ttc_s", unit="s", method="scale_ttc",
                description=LocalizedText(
                    zh="基于尺度变化的碰撞时间估计", en="Time-to-collision from scale change"),
            ),
            PackMeasurement(
                id="stop_duration_s", unit="s", method="track_stationarity",
                description=LocalizedText(
                    zh="目标在车流区域的静止时长", en="Stationary duration in the traffic area"),
            ),
        ],
        severity=PackSeverity(levels=["low", "medium", "high"]),
        prompts={
            "P1": scenario.prompts.get("P1", "v-sweep@1.0"),
            "P2": scenario.prompts.get("P2", "v-gap@1.1"),
            "P3": scenario.prompts.get("P3", "v-track@1.0"),
            "P4": scenario.prompts.get("P4", "v-verify@1.0"),
        },
        report_templates={
            "brief": "traffic.report.brief@1",
            "full": "traffic.report.full@1",
        },
        evaluation=PackEvaluation(
            set="gt_v2",
            metrics=["event_recall", "false_events_per_minute", "time_localization_error_s",
                     "type_accuracy", "calls_per_minute", "cost_per_minute", "latency_s"],
            baseline="gt_v2@2026-10-20 (5 seeds)",
        ),
        maturity="assisted",
        compliance=PackCompliance(
            retention_days=30, human_review="high_risk", data_residency="tenant",
        ),
        compatible_event_schema="3.0",
        hooks=HOOKS,
    )
