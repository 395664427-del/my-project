"""交通监控场景包（场景包 #1，种子集已就绪）。

设计文档 §2.4 的交通包：事件清单含碰撞/刮蹭/违停/逆行/抛洒物/路面障碍，
按"事件（有实质后果） vs 险情（无接触的危险行为）"两级分级。

**本包是宪法 Principle VII 的样板**：所有领域可变物都在这里，管线骨架 P0-P6 不含任何
交通词汇。新增行业包应照此结构另开一个 `packs/<domain>.py`，**不改动管线代码**。

待演进（诚实登记，不掩盖）：
- `illegal_parking` / `wrong_way` / `debris_spill` / `road_obstacle` 的 `core_type`
  是 M1 的**临时映射**（把领域名词硬塞进设计文档 §6.1 的四个传输层取值）；
  设计文档 §2.4 的"通用事件原语 + 行业名词映射"机制应由 spec 006 落地并替换本处映射。
- 本包 GT 使用 gt_v3（gt_v2 的加法升级；gt_v2 保持只读）。
"""

from __future__ import annotations

from ..schema import (
    AccidentTaxonomy,
    CalibrationSpec,
    EventTypeSpec,
    FreeSignalSpec,
    MeasureCriteria,
    PerceptionSpec,
    ScenarioPack,
    SceneRouteSpec,
    SmallModelSpec,
    TaxonomyForm,
    TaxonomyParty,
)

#: 结论分类词表：事故形态 + 当事方。只在本包内定义，管线不出现交通词汇。
TRAFFIC_TAXONOMY = AccidentTaxonomy(
    forms=[
        TaxonomyForm(
            id="rear_end", name_zh="碰撞（追尾）", name_en="rear-end collision",
            keywords_zh=["追尾", "追撞", "尾随相撞", "后车撞前车", "前车尾部", "被追尾"],
            keywords_en=["rear-end", "rear end", "tailgating", "hit the rear"],
        ),
        TaxonomyForm(
            id="head_on", name_zh="碰撞（正面）", name_en="head-on collision",
            keywords_zh=["正面相撞", "正面碰撞", "迎头", "对向相撞", "对撞"],
            keywords_en=["head-on", "head on", "frontal collision"],
        ),
        TaxonomyForm(
            id="side", name_zh="碰撞（侧面）", name_en="side collision",
            keywords_zh=["侧面相撞", "侧面碰撞", "侧撞", "横向碰撞", "侧向碰撞"],
            keywords_en=["side collision", "side impact", "broadside", "t-bone"],
        ),
        TaxonomyForm(
            id="sideswipe", name_zh="刮擦", name_en="sideswipe",
            keywords_zh=["刮擦", "剐蹭", "擦碰", "同向刮擦", "对向刮擦", "刮撞"],
            keywords_en=["sideswipe", "side swipe", "scrape", "scratch", "glancing"],
        ),
        TaxonomyForm(
            id="run_over", name_zh="碾压", name_en="run-over",
            keywords_zh=["碾压", "碾轧", "压过", "轧过", "卷入车底"],
            keywords_en=["run over", "run-over", "crushed", "ran over"],
        ),
        TaxonomyForm(
            id="rollover", name_zh="翻车", name_en="rollover",
            keywords_zh=["翻车", "侧翻", "滚翻", "翻覆"],
            keywords_en=["rollover", "rolled over", "overturned"],
        ),
        TaxonomyForm(
            id="fall", name_zh="坠车", name_en="fall from road",
            keywords_zh=["坠车", "坠桥", "坠崖", "坠入", "冲出桥"],
            keywords_en=["fell off", "fall from", "plunged"],
        ),
        TaxonomyForm(
            id="fire", name_zh="失火", name_en="fire",
            keywords_zh=["起火", "失火", "燃烧", "火情", "冒烟"],
            keywords_en=["caught fire", "burning", "fire"],
        ),
        TaxonomyForm(
            id="explosion", name_zh="爆炸", name_en="explosion",
            keywords_zh=["爆炸"], keywords_en=["explosion", "exploded"],
        ),
        TaxonomyForm(
            id="fixed_object", name_zh="碰撞", name_en="collision",
            keywords_zh=["撞护栏", "撞路灯", "撞电线杆", "撞树", "撞墙", "撞固定物", "撞隔离", "撞桥墩"],
            keywords_en=["guardrail", "lamp post", "utility pole", "tree", "wall",
                         "fixed object", "barrier", "bridge pier"],
        ),
        TaxonomyForm(
            id="near_conflict", name_zh="近距冲突", name_en="near conflict",
            keywords_zh=["贴近", "间距急剧缩小", "险些", "差点", "逼近", "横穿", "切入", "擦身而过"],
            keywords_en=["close call", "near miss", "cut in", "cut across", "narrowly", "close pass"],
            contact=False,
        ),
        TaxonomyForm(
            id="collision", name_zh="碰撞（形态待定）", name_en="collision (form undetermined)",
            keywords_zh=["碰撞", "相撞", "撞上", "撞到", "撞击"],
            keywords_en=["collision", "crash", "impact", "hit"],
        ),
    ],
    parties=[
        TaxonomyParty(
            id="pedestrian", name_zh="机动车—行人", name_en="motor vehicle–pedestrian",
            keywords_zh=["行人", "路人", "步行者", "横穿马路的行人"],
            keywords_en=["pedestrian", "walker"],
        ),
        TaxonomyParty(
            id="nonmotor", name_zh="机动车—非机动车", name_en="motor vehicle–non-motor vehicle",
            keywords_zh=["非机动车", "自行车", "电动车", "电动自行车", "骑手", "外卖员",
                         "快递员", "三轮车", "共享单车"],
            keywords_en=["non-motor vehicle", "bicycle", "cyclist", "e-bike",
                         "electric bicycle", "scooter", "rider"],
        ),
        TaxonomyParty(
            id="motorcycle", name_zh="机动车—摩托车", name_en="motor vehicle–motorcycle",
            keywords_zh=["摩托车", "机车"], keywords_en=["motorcycle", "motorbike"],
        ),
        TaxonomyParty(
            id="single", name_zh="单方", name_en="single vehicle",
            keywords_zh=["单方", "自撞", "失控", "自行翻车", "单车事故"],
            keywords_en=["single-vehicle", "single vehicle", "lost control"],
        ),
        TaxonomyParty(
            id="fixed", name_zh="机动车—固定物", name_en="motor vehicle–fixed object",
            keywords_zh=["护栏", "路灯", "电线杆", "树木", "墙体", "固定物", "隔离墩", "桥墩"],
            keywords_en=["guardrail", "lamp post", "utility pole", "tree", "wall",
                         "fixed object", "barrier", "bridge pier"],
        ),
        TaxonomyParty(
            id="vehicle_vehicle", name_zh="机动车—机动车", name_en="motor vehicle–motor vehicle",
            keywords_zh=["机动车之间", "两车", "车辆之间", "前车", "后车", "对向车辆", "同车道"],
            keywords_en=["vehicle-to-vehicle", "two vehicles", "vehicle to vehicle",
                         "leading vehicle", "following vehicle"],
        ),
        TaxonomyParty(
            id="vehicle", name_zh="车辆", name_en="vehicle",
            keywords_zh=["车辆", "机动车"], keywords_en=["vehicle", "motor vehicle"],
        ),
    ],
)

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
    taxonomy=TRAFFIC_TAXONOMY,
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
    # L4 的搜索种子：用通用 COCO 小模型找"左右半区各一辆近景车"，再交给模板匹配
    # 逐帧跟踪。小模型只给搜索起点，事件定性仍由 L4 测量 + 模型判读收口；
    # 权重缺失/解码失败时回退本地对比度种子，并在测量 notes 中写明来源。
    smallmodel=SmallModelSpec(
        enabled=True,
        engine="yolox",
        model_path="var/models/yolox_s.onnx",
        sample_fps=6.0,
        width=640,
        camera_mode="dashcam",
        conf_threshold=0.30,
        roi=[0.0, 0.25, 1.0, 1.0],
        max_area_ratio=0.20,
        vehicle_classes=["car", "motorcycle", "bus", "truck"],
    ),
    # 008：相机模式/场景类型 → 检测分辨率、跟踪、几何与阈值。
    # 场景类型标注为“路由默认值，未独立核验”（scene_type_verified=false），
    # 报告必须如实写出这一点，不能把默认值冒充成像素判断。
    scene_routes=[
        SceneRouteSpec(
            id="fixed_intersection", camera_mode="fixed", scene_type="intersection",
            detection_width=960, detection_fps=12.0, tiling=True,
            calibration="ground_homography", measure_width=960,
            gap_zero_tol_px=2.0, min_track_coverage=0.70,
            notes_zh="路口固定机位：地平面单应 + 高分辨率切片检测",
            notes_en="Fixed intersection: ground homography + tiled high-resolution detection",
        ),
        SceneRouteSpec(
            id="fixed_highway", camera_mode="fixed", scene_type="highway",
            detection_width=1280, detection_fps=10.0, tiling=True,
            calibration="ground_homography", measure_width=960,
            gap_zero_tol_px=2.0, min_track_coverage=0.70,
            notes_zh="高速固定机位：远场目标多，检测宽度提高并切片",
            notes_en="Fixed highway: many distant targets; wider detection with tiling",
        ),
        SceneRouteSpec(
            id="fixed_tunnel", camera_mode="fixed", scene_type="tunnel",
            detection_width=960, detection_fps=12.0, tiling=True,
            calibration="ground_homography", measure_width=960,
            gap_zero_tol_px=2.0, min_track_coverage=0.70,
            notes_zh="隧道固定机位：低照度/反光，掩码退化时判测量无效",
            notes_en="Fixed tunnel: low light/glare; degenerate masks yield invalid measurement",
        ),
        SceneRouteSpec(
            id="fixed_parking", camera_mode="fixed", scene_type="parking",
            detection_width=960, detection_fps=8.0, tiling=False,
            calibration="ground_homography", measure_width=640,
            gap_zero_tol_px=2.0, min_track_coverage=0.65,
            notes_zh="停车场固定机位：低速、遮挡多",
            notes_en="Fixed parking: low speed, frequent occlusion",
        ),
        SceneRouteSpec(
            id="dashcam_general", camera_mode="dashcam", scene_type="other",
            detection_width=960, detection_fps=12.0, tiling=False,
            calibration="scale_ttc", measure_width=640,
            gap_zero_tol_px=2.0, min_track_coverage=0.70,
            notes_zh="车载：尺度-TTC + 全局运动补偿，无绝对米制",
            notes_en="Dashcam: scale-TTC + global motion compensation, no absolute metric",
        ),
        SceneRouteSpec(
            id="ptz_general", camera_mode="ptz", scene_type="other",
            detection_width=960, detection_fps=10.0, tiling=True,
            calibration="none", measure_width=640,
            gap_zero_tol_px=2.0, min_track_coverage=0.70,
            notes_zh="PTZ：视角变化，只做相对运动测量",
            notes_en="PTZ: variable view; relative motion only",
        ),
        SceneRouteSpec(
            id="drone_general", camera_mode="drone", scene_type="other",
            detection_width=960, detection_fps=8.0, tiling=True,
            calibration="none", measure_width=640,
            gap_zero_tol_px=2.0, min_track_coverage=0.65,
            notes_zh="无人机：无稳定地面平面，只做相对运动测量",
            notes_en="Drone: no stable ground plane; relative motion only",
        ),
        SceneRouteSpec(
            id="handheld_general", camera_mode="handheld", scene_type="other",
            detection_width=960, detection_fps=10.0, tiling=False,
            calibration="none", measure_width=640,
            gap_zero_tol_px=2.0, min_track_coverage=0.65,
            notes_zh="手持：抖动大，提高运动补偿强度",
            notes_en="Handheld: high jitter; stronger motion compensation",
        ),
    ],
    perception=PerceptionSpec(
        enabled=True,
        model_manifest="var/models/manifest.yaml",
        device="auto",
        detection_fps=12.0,
        detection_width=960,
        top_k_pairs=3,
        conf_threshold=0.25,
        gap_zero_tol_px=2.0,
        min_track_coverage=0.70,
        shrink_ratio=0.5,
        min_ttc_s=1.5,
        second_pass=True,
        second_pass_max_windows=6,
        roi_adjudication=True,
        roi_top_k=5,
    ),
    calibration=CalibrationSpec(
        method="none",
        file="",
        description_zh="默认无标定；固定机位可通过 --calibration 传控制点文件",
        description_en="Uncalibrated by default; fixed cameras may pass control points via --calibration",
    ),
    prompts={
        "P1": "v-sweep@1.0",
        "P2": "v-gap@1.1",
        "P3": "v-track@1.1",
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
        # 长档不再降采样：2026-11-02 实测同一段 42.58s 追尾视频，
        # 单独跑（5s 窗/2s 步长/10fps）检出 2 起 confirmed；放进 468s 长视频后
        # 用 10s/4s/8fps 全漏。窗口数翻倍仍在宪法预算内（30 窗/分钟 < 40 调用/分钟），
        # 因此长档与短档取同一时间密度，把"长视频"和"粗采样"两个变量分开。
        "window_s_long": 5.0,
        "stride_s_long": 2.0,
        "fps_long": 10.0,
        "long_video_threshold_s": 60.0,
        # 长候选内最多保留几个不相交的强突变候选（多事件不互相吞并）
        "max_localized_candidates": 4,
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
        # L0 运动突变强度达到此值时，即使模型滑窗判"无异常"也必须升档做测量收口。
        # 取值依据：真实固定机位视频的碰撞帧差强度约 2–4（jilin 案例 2.56）；
        # 低于 2.0 多为光照/树叶抖动，升档只会增加 CPU 不增加召回。
        "motion_escalate_min": 2.0,
    },
    gt_ref="eval/seed/gt_v3.yaml",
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
