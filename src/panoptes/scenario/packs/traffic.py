"""交通监控场景包（场景包 #1，种子集已就绪）。

设计文档 §2.4 的交通包：事件清单含碰撞/刮蹭/违停/逆行/抛洒物/路面障碍，
按"事件（有实质后果） vs 险情（无接触的危险行为）"两级分级。

**本包是宪法 Principle VII 的样板**：所有领域可变物都在这里，管线骨架 P0-P6 不含任何
交通词汇。新增行业包应照此结构另开一个 `packs/<domain>.py`，**不改动管线代码**。

待演进（诚实登记，不掩盖）：
- `illegal_parking` / `wrong_way` / `debris_spill` / `road_obstacle` 的 `core_type`
  是 M1 的**临时映射**（把领域名词硬塞进设计文档 §6.1 的四个传输层取值）；
  设计文档 §2.4 的"通用事件原语 + 行业名词映射"机制应由 spec 006 落地并替换本处映射。
- 本包 GT 仅覆盖碰撞类事件（gt_v2 的种子集为交通碰撞视频）。
"""

from __future__ import annotations

from ..schema import EventTypeSpec, FreeSignalSpec, MeasureCriteria, ScenarioPack

PACK = ScenarioPack(
    id="traffic",
    version="1.0",
    name_zh="交通监控",
    name_en="Traffic Monitoring",
    description_zh="道路交通异常事件：碰撞、刮蹭、险情、违停、逆行、抛洒物、路面障碍",
    description_en=(
        "Road traffic anomalies: collisions, scratches, near misses, "
        "illegal parking, wrong-way driving, spilled cargo, road obstacles"
    ),
    event_types=[
        EventTypeSpec(
            id="collision",
            core_type="collision",
            name_zh="碰撞",
            name_en="Collision",
            guidance_zh="建议人工复核接触时刻与涉事车辆，结合原始视频确认碰撞部位与过程。",
            guidance_en=(
                "Recommend human review of the contact moment and involved vehicles "
                "against the source video to confirm the contact area and sequence."
            ),
            label="event",
            severity="high",
        ),
        EventTypeSpec(
            id="scratch",
            core_type="scratch",
            name_zh="刮蹭",
            name_en="Scratch",
            guidance_zh="建议人工复核刮蹭发生时刻与接触部位；接触区可能仅占画面数十像素。",
            guidance_en=(
                "Recommend human review of the scratch moment and contact area; "
                "the contact region may occupy only tens of pixels on screen."
            ),
            label="event",
            severity="medium",
        ),
        EventTypeSpec(
            id="near_miss",
            core_type="near_miss",
            name_zh="险情",
            name_en="Near miss",
            guidance_zh="未发生接触的危险行为（如压线、急刹、间隙急剧缩小），建议关注该时段通行行为。",
            guidance_en=(
                "Risky behaviour without contact (e.g. lane straddling, hard braking, "
                "rapid gap closure); recommend reviewing the traffic behaviour in this period."
            ),
            label="near_miss",
            severity="low",
        ),
        EventTypeSpec(
            id="abnormal_stop",
            core_type="abnormal_stop",
            name_zh="异常停车",
            name_en="Abnormal stop",
            guidance_zh="建议复核异常停车原因（故障、事故后停车或排队），并结合停留时长判断。",
            guidance_en=(
                "Recommend reviewing the cause of the abnormal stop (breakdown, "
                "post-collision stop, or queueing) together with the stop duration."
            ),
            label="event",
            severity="medium",
        ),
        EventTypeSpec(
            id="illegal_parking",
            core_type="abnormal_stop",
            name_zh="违停",
            name_en="Illegal parking",
            guidance_zh="车流区域长时间静止，建议结合停留时长与位置复核是否属于违停。",
            guidance_en=(
                "Long-duration stationary vehicle in a traffic area; recommend reviewing "
                "stop duration and location against parking rules."
            ),
            label="event",
            severity="low",
        ),
        EventTypeSpec(
            id="wrong_way",
            core_type="near_miss",
            name_zh="逆行",
            name_en="Wrong-way driving",
            guidance_zh="相对主车流方向相反的运动，建议复核该时段车道与行驶方向。",
            guidance_en=(
                "Motion opposing the dominant traffic direction; recommend reviewing "
                "the lane and heading in this period."
            ),
            label="near_miss",
            severity="medium",
        ),
        EventTypeSpec(
            id="debris_spill",
            core_type="near_miss",
            name_zh="抛洒物",
            name_en="Spilled cargo",
            guidance_zh="画面新增坠落物，建议复核抛洒时刻与来源车辆，并关注后续避让行为。",
            guidance_en=(
                "Newly appeared fallen object; recommend reviewing the spill moment and "
                "its source vehicle, and any subsequent avoidance manoeuvres."
            ),
            label="near_miss",
            severity="medium",
        ),
        EventTypeSpec(
            id="road_obstacle",
            core_type="near_miss",
            name_zh="路面障碍",
            name_en="Road obstacle",
            guidance_zh="路面出现静止障碍物，建议复核出现时刻与后方车辆的避让情况。",
            guidance_en=(
                "Stationary obstacle on the roadway; recommend reviewing its first "
                "appearance and how following vehicles reacted."
            ),
            label="near_miss",
            severity="low",
        ),
    ],
    free_signals=[
        FreeSignalSpec(
            id="frame_diff_spikes",
            kind="frame_diff",
            description_zh="帧间差分突变榜：全片零 token 扫描，排出值得花钱审问的时刻（L0 导航）",
            description_en=(
                "Frame-difference spike ranking: zero-token full-length scan producing "
                "the moments worth spending model calls on (L0 navigation)"
            ),
            params={"top_n": 12, "nms_window_s": 0.5},
        ),
        FreeSignalSpec(
            id="collision_dynamics",
            kind="measure",
            description_zh="碰撞动力学：模板匹配位移曲线 + 相位相关相对位移，检出冲击型转折（L4 收口）",
            description_en=(
                "Collision dynamics: template-matching displacement curve plus phase-correlation "
                "relative displacement, detecting impact-type turns (L4 close-out)"
            ),
        ),
        FreeSignalSpec(
            id="stop_anomaly",
            kind="rule",
            description_zh="静止异常：车辆在车流区域静止超过阈值时长即标记为候选（违停/异常停车）",
            description_en=(
                "Stop anomaly: a vehicle stationary in a traffic area beyond a duration "
                "threshold is flagged as a candidate (illegal parking / abnormal stop)"
            ),
            params={"min_stop_s": 5.0},
        ),
        FreeSignalSpec(
            id="gap_closure",
            kind="measure",
            description_zh="间隙归零：像素边界扫描得到间隙-时间曲线，间隙归零是接触定型的必要条件（L4）",
            description_en=(
                "Gap closure: pixel-boundary scanning yields a gap-over-time curve; gap "
                "reaching zero is a necessary condition for confirming contact (L4)"
            ),
        ),
    ],
    prompts={
        "P1": "v-sweep@1.0",
        "P2": "v-gap@1.1",
        "P3": "v-track@1.0",
        "P4": "v-verify@1.0",
    },
    measure_criteria=MeasureCriteria(
        gap_zero_tol=2.0,
        impact_k=3.0,
        impact_min_delta=1.0,
        shrink_ratio=0.5,
    ),
    thresholds={
        # 窗口与抽帧（设计文档 §4 P0 分档）
        "window_s_short": 5.0,
        "stride_s_short": 2.0,
        "fps_short": 10.0,
        "window_s_long": 10.0,
        "stride_s_long": 4.0,
        "fps_long": 8.0,
        "long_video_threshold_s": 60.0,
        # 聚焦审问
        "focus_fps": 13.0,
        "focus_width": 704,
        "focus_pad_s": 1.0,
        # 连续校验
        "continuity_pad_s": 12.0,
        "continuity_fps": 8.0,
        "continuity_max_frames": 90,
        # 低置信度阈值（Gap 触发器用）
        "low_confidence": 0.5,
    },
    gt_ref="eval/seed/gt_v2.yaml",
    domain_terms_zh=[
        "轿车", "MPV", "面包车", "货车", "卡车", "客车", "摩托车", "电动车", "行人",
    ],
    domain_terms_en=[
        "sedan", "MPV", "van", "truck", "bus", "motorcycle", "scooter", "pedestrian",
    ],
    anchor_terms={
        "types": [
            "轿车", "MPV", "面包车", "货车", "卡车", "客车", "摩托车", "电动车",
            "sedan", "van", "truck", "bus", "motorcycle", "scooter",
        ],
    },
)
