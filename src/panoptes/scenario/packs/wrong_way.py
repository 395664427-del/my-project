"""逆行场景包（hazard fast path）。

适用：高速公路/城市快速路的固定监控或车载视角，车辆相对主车流反向行驶。
小模型用车辆检测/亮斑轨迹估计主流方向；大模型复核证据帧并写报告。

夜间车载场景的诚实边界：车灯会粘连、反光会漂移，小模型只负责"高召回候选"，
最终是否逆行必须由大模型结合连续证据帧判断；两者都拿不准时报告写"疑似/待复核"，
不得写成"未发生"。
"""

from __future__ import annotations

from ..schema import (
    EventTypeSpec,
    FreeSignalSpec,
    MeasureCriteria,
    ScenarioPack,
    SmallModelSpec,
)
from .traffic import TRAFFIC_TAXONOMY

PACK = ScenarioPack(
    id="wrong_way",
    version="1.0",
    name_zh="车辆逆行",
    name_en="Wrong-Way Driving",
    description_zh="高速公路/快速路车辆逆主车流方向行驶；固定机位看方向，车载看逼近",
    description_en=(
        "Vehicles travelling against the dominant traffic flow on highways and "
        "expressways; fixed cameras use direction, dashcams use approach dynamics"
    ),
    analysis_mode="hazard",
    taxonomy=TRAFFIC_TAXONOMY,
    event_types=[
        EventTypeSpec(
            id="wrong_way",
            core_type="near_miss",
            name_zh="逆行",
            name_en="Wrong-way driving",
            label="near_miss",
            severity="high",
            guidance_zh=(
                "建议人工复核该车在连续帧中的行驶方向与所在车道，并结合上游卡口确认"
                "是否误入；本报告只提供初步线索，不做责任认定。"
            ),
            guidance_en=(
                "Recommend human review of the vehicle's heading and lane across "
                "consecutive frames, and upstream checkpoints to confirm the entry; this "
                "report provides preliminary leads only and does not assign responsibility."
            ),
        ),
    ],
    free_signals=[
        FreeSignalSpec(
            id="frame_diff_spikes",
            kind="frame_diff",
            description_zh="帧间差分突变榜：全片零 token 扫描，提供时间导航",
            description_en=(
                "Frame-difference spike ranking: zero-token full-length scan for time navigation"
            ),
            params={"top_n": 12, "nms_window_s": 0.5},
        ),
        FreeSignalSpec(
            id="direction_anomaly",
            kind="rule",
            description_zh="方向异常：车辆/车灯轨迹与主车流方向夹角超过阈值，或车载视角下快速逼近",
            description_en=(
                "Direction anomaly: vehicle/headlight tracks opposing the dominant flow, "
                "or rapidly looming in the dashcam view"
            ),
        ),
    ],
    smallmodel=SmallModelSpec(
        enabled=True,
        engine="auto",
        # 本种子是夜间车载视角：用"快速逼近 + 车道居中"规则。
        # 固定机位场景把 camera_mode 改为 fixed，引擎会改用主车流方向规则。
        camera_mode="dashcam",
        sample_fps=8.0,
        width=640,
        roi=[0.0, 0.18, 1.0, 1.0],
        min_area_ratio=0.0002,
        max_area_ratio=0.12,
        persist_s=0.4,
        wrong_way_angle_deg=115.0,
        wrong_way_min_speed_px_s=14.0,
        approach_growth=1.7,
        approach_window_s=1.0,
        bright_threshold=205,
    ),
    prompts={"P1": "v-sweep@1.0", "P2": "v-hazard@1.0"},
    measure_criteria=MeasureCriteria(),
    thresholds={
        "window_s_short": 5.0,
        "stride_s_short": 2.0,
        "fps_short": 10.0,
        "window_s_long": 10.0,
        "stride_s_long": 4.0,
        "fps_long": 8.0,
        "long_video_threshold_s": 60.0,
        "focus_fps": 13.0,
        "focus_width": 704,
        "focus_pad_s": 1.0,
        "continuity_pad_s": 12.0,
        "continuity_fps": 8.0,
        "continuity_max_frames": 90,
        "low_confidence": 0.5,
    },
    gt_ref="eval/hazard/gt_wrongway.yaml",
    domain_terms_zh=[
        "轿车", "面包车", "货车", "卡车", "客车", "摩托车", "车道", "车流",
        "逆行", "迎面", "对向",
    ],
    domain_terms_en=[
        "sedan", "van", "truck", "bus", "motorcycle", "lane", "traffic flow",
        "wrong way", "oncoming", "opposite direction",
    ],
    anchor_terms={
        "types": [
            "轿车", "面包车", "货车", "卡车", "客车", "摩托车", "车辆",
            "sedan", "van", "truck", "bus", "motorcycle", "vehicle", "car",
        ],
    },
)
