"""场景包结构（宪法 Principle VII：领域差异的**唯一**合法入口）。

一个场景包 = 事件清单 + 严重度分级 + 免费信号（L0）+ 专用提示词版本 + 测量器（L4）判据
+ GT 回归集 + 升级阈值 + 双语字段。

**强制双语**（宪法 Principle IV）：`*_zh` 与 `*_en` 任一为空即校验失败——
"缺翻"必须在加载期就被拦下，而不是等用户切到英文才发现。

**extend, never rename**（宪法 Principle VII）：扩展既有包只增不改名。
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, model_validator


class EventTypeSpec(BaseModel):
    """一个事件类型的定义（含强制双语）。

    `core_type` 把领域名词映射到事件 JSON 传输层的 `type` 取值
    （设计文档 §6.1：collision | scratch | near_miss | abnormal_stop）。
    设计文档 §2.4 的"通用事件原语"机制（原语 + 行业名词映射）由 spec 006 落地；
    M1 用本字段承载映射，属**临时实现**，已在 traffic 包中登记为待演进项。
    """

    model_config = ConfigDict(extra="forbid")

    id: str
    name_zh: str
    name_en: str
    guidance_zh: str
    guidance_en: str
    core_type: str = Field(
        default="",
        description="映射到传输层 type；留空则等于 id（要求 id 本身是核心类型）",
    )
    label: str = Field(default="event", description="event | near_miss（两级标签）")
    severity: str = Field(default="medium", description="high | medium | low")

    @model_validator(mode="after")
    def _require_bilingual(self) -> EventTypeSpec:
        missing = [
            k
            for k, v in (
                ("name_zh", self.name_zh),
                ("name_en", self.name_en),
                ("guidance_zh", self.guidance_zh),
                ("guidance_en", self.guidance_en),
            )
            if not (v or "").strip()
        ]
        if missing:
            raise ValueError(
                f"事件类型 {self.id} 双语字段缺失：{missing}"
                f"（宪法 Principle IV 硬约束：可见字符串必须中英双份）"
            )
        if self.label not in ("event", "near_miss"):
            raise ValueError(f"事件类型 {self.id} 的 label 非法：{self.label}")
        core = self.core_type or self.id
        if core not in _CORE_TYPES:
            raise ValueError(
                f"事件类型 {self.id} 的 core_type={core!r} 不是传输层核心类型之一："
                f"{sorted(_CORE_TYPES)}"
            )
        return self

    @property
    def resolved_core_type(self) -> str:
        return self.core_type or self.id


_CORE_TYPES: frozenset[str] = frozenset(
    {"collision", "scratch", "near_miss", "abnormal_stop"}
)


class FreeSignalSpec(BaseModel):
    """一个 L0/L4 免费信号的定义。"""

    model_config = ConfigDict(extra="forbid")

    id: str
    kind: str = Field(description="frame_diff | motion_stat | rule | measure")
    description_zh: str
    description_en: str
    enabled: bool = True
    params: dict = Field(default_factory=dict)

    @model_validator(mode="after")
    def _require_bilingual(self) -> FreeSignalSpec:
        if not (self.description_zh or "").strip() or not (self.description_en or "").strip():
            raise ValueError(f"免费信号 {self.id} 的双语描述缺失（宪法 Principle IV）")
        return self


class SmallModelSpec(BaseModel):
    """场景包声明的小模型（L1 免费信号）配置。

    为什么放在场景包而不是管线：检测什么、在画面哪个区域检测、固定机位还是车载，
    都是**领域差异**（宪法 Principle VII）。管线只读取这份声明并执行通用规则。
    """

    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    engine: str = Field(default="auto", description="auto | yolox | motion | bright")
    model_path: str = Field(
        default="var/models/yolox_s.onnx",
        description="YOLOX-S ONNX 权重路径（相对仓库根目录）；缺失时如实降级",
    )
    sample_fps: float = Field(default=6.0, gt=0.0, le=30.0)
    width: int = Field(default=640, ge=320, le=1280)
    camera_mode: str = Field(default="auto", description="auto | fixed | dashcam")
    conf_threshold: float = Field(default=0.35, ge=0.0, le=1.0)
    nms_threshold: float = Field(default=0.45, ge=0.0, le=1.0)
    roi: list[float] = Field(
        default_factory=lambda: [0.0, 0.30, 1.0, 1.0],
        description="检测区域（归一化 x1,y1,x2,y2）；路面通常在画面下半部",
    )
    min_area_ratio: float = Field(default=0.0008, gt=0.0, le=0.2)
    max_area_ratio: float = Field(default=0.10, gt=0.0, le=1.0)
    persist_s: float = Field(default=0.6, ge=0.0, le=10.0)
    wrong_way_angle_deg: float = Field(default=120.0, ge=90.0, le=180.0)
    wrong_way_min_speed_px_s: float = Field(default=12.0, ge=0.0)
    approach_growth: float = Field(default=1.8, ge=1.0, le=10.0)
    approach_window_s: float = Field(default=1.0, gt=0.0, le=10.0)
    bright_threshold: int = Field(default=200, ge=0, le=255)
    max_events: int = Field(default=3, ge=1, le=10)
    vehicle_classes: list[str] = Field(
        default_factory=lambda: ["car", "motorcycle", "bus", "truck"]
    )

    @model_validator(mode="after")
    def _validate(self) -> SmallModelSpec:
        if self.engine not in ("auto", "yolox", "motion", "bright"):
            raise ValueError(f"小模型 engine 非法：{self.engine}")
        if self.camera_mode not in ("auto", "fixed", "dashcam"):
            raise ValueError(f"小模型 camera_mode 非法：{self.camera_mode}")
        if len(self.roi) != 4:
            raise ValueError("小模型 roi 必须是 4 个归一化坐标：x1,y1,x2,y2")
        x1, y1, x2, y2 = (float(v) for v in self.roi)
        if not (0.0 <= x1 < x2 <= 1.0 and 0.0 <= y1 < y2 <= 1.0):
            raise ValueError(f"小模型 roi 非法：{self.roi}")
        if self.min_area_ratio >= self.max_area_ratio:
            raise ValueError("小模型 min_area_ratio 必须小于 max_area_ratio")
        return self


class SceneRouteSpec(BaseModel):
    """场景路由：相机模式/场景类型 → 检测/跟踪/几何/阈值的一组参数。

    这些是**领域差异**（宪法 Principle VII）：固定路口的检测宽度、车载的跟踪策略、
    隧道的夜间阈值都不同。管线只按 `route_id` 取用，不内联任何交通词汇。
    """

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    camera_mode: str = "fixed"
    scene_type: str = "other"
    lens: str = "pinhole"
    day_night: str = "unknown"
    detection_width: int = Field(default=960, ge=320, le=3840)
    detection_fps: float = Field(default=12.0, gt=0.0, le=30.0)
    tiling: bool = False
    tracker: str = Field(default="bytetrack", description="bytetrack | template")
    calibration: str = Field(default="none", description="ground_homography | scale_ttc | none")
    measure_width: int = Field(default=640, ge=320, le=1920)
    gap_zero_tol_px: float = Field(default=2.0, ge=0.0)
    min_track_coverage: float = Field(default=0.70, ge=0.0, le=1.0)
    scene_type_verified: bool = False
    """场景类型是否由像素独立核验；false 时报告必须写“由路由默认值给出”。"""
    notes_zh: str = ""
    notes_en: str = ""

    @model_validator(mode="after")
    def _validate_route(self) -> SceneRouteSpec:
        if self.camera_mode not in (
            "fixed", "dashcam", "ptz", "drone", "handheld", "unknown"
        ):
            raise ValueError(f"路由 {self.id} 的 camera_mode 非法：{self.camera_mode}")
        if self.scene_type not in (
            "intersection", "highway", "tunnel", "parking", "other", "unknown"
        ):
            raise ValueError(f"路由 {self.id} 的 scene_type 非法：{self.scene_type}")
        if self.lens not in ("pinhole", "fisheye", "unknown"):
            raise ValueError(f"路由 {self.id} 的 lens 非法：{self.lens}")
        if self.calibration not in ("ground_homography", "scale_ttc", "none"):
            raise ValueError(f"路由 {self.id} 的 calibration 非法：{self.calibration}")
        if self.tracker not in ("bytetrack", "template"):
            raise ValueError(f"路由 {self.id} 的 tracker 非法：{self.tracker}")
        return self


class CalibrationSpec(BaseModel):
    """标定声明：文件路径与默认方法；实际单应在运行时求解并校验误差。"""

    model_config = ConfigDict(extra="forbid")

    method: str = Field(default="none", description="ground_homography | scale_ttc | none")
    file: str = ""
    description_zh: str = ""
    description_en: str = ""

    @model_validator(mode="after")
    def _validate_method(self) -> CalibrationSpec:
        if self.method not in ("ground_homography", "scale_ttc", "none"):
            raise ValueError(f"标定方法非法：{self.method}")
        return self


class PerceptionSpec(BaseModel):
    """感知链路参数（008）。所有阈值都可被租户配置收紧，但不能放宽默认安全门。"""

    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    model_manifest: str = "var/models/manifest.yaml"
    device: str = Field(default="auto", description="auto | cpu | cuda")
    detection_fps: float = Field(default=12.0, gt=0.0, le=30.0)
    detection_width: int = Field(default=960, ge=320, le=1920)
    top_k_pairs: int = Field(default=3, ge=1, le=10)
    high_conf: float = Field(default=0.5, ge=0.0, le=1.0)
    low_conf: float = Field(default=0.12, ge=0.0, le=1.0)
    conf_threshold: float = Field(default=0.25, ge=0.0, le=1.0)
    gap_zero_tol_px: float = Field(default=2.0, ge=0.0)
    min_track_coverage: float = Field(default=0.70, ge=0.0, le=1.0)
    shrink_ratio: float = Field(default=0.5, gt=0.0, le=1.0)
    min_ttc_s: float = Field(default=1.5, ge=0.0)
    min_confidence: float = Field(default=0.5, ge=0.0, le=1.0)
    second_pass: bool = True
    second_pass_max_windows: int = Field(default=6, ge=0, le=50)
    roi_adjudication: bool = True
    roi_top_k: int = Field(default=5, ge=1, le=20)
    lens: str = "pinhole"
    night_confidence_penalty: float = Field(default=0.15, ge=0.0, le=0.5)
    road_user_classes: list[str] = Field(
        default_factory=lambda: [
            "person", "rider", "bicycle", "e_bike", "tricycle", "motorcycle",
            "car", "van", "truck", "bus", "fallen_person",
        ]
    )

    @model_validator(mode="after")
    def _validate_perception(self) -> PerceptionSpec:
        if self.device not in ("auto", "cpu", "cuda"):
            raise ValueError(f"感知设备非法：{self.device}")
        if self.low_conf >= self.high_conf:
            raise ValueError("low_conf 必须小于 high_conf")
        if self.lens not in ("pinhole", "fisheye", "unknown"):
            raise ValueError(f"感知 lens 非法：{self.lens}")
        return self


class MeasureCriteria(BaseModel):
    """L4 测量判据（宪法 Principle I 的收口规则）。"""

    model_config = ConfigDict(extra="forbid")

    gap_zero_tol: float = Field(default=2.0, ge=0.0, description="间隙归零容忍（像素）")
    impact_k: float = Field(default=3.0, gt=0.0, description="冲击转折的稳健倍数")
    impact_min_delta: float = Field(default=1.0, ge=0.0, description="冲击最小变化量（像素）")
    shrink_ratio: float = Field(default=0.5, gt=0.0, le=1.0, description="险情的最小收缩比例")


class TaxonomyForm(BaseModel):
    """事故形态（碰撞/刮擦/碾压/翻车…）——领域词表只放场景包。"""

    model_config = ConfigDict(extra="forbid")

    id: str
    name_zh: str
    name_en: str
    keywords_zh: list[str] = Field(default_factory=list)
    keywords_en: list[str] = Field(default_factory=list)
    contact: bool = True
    """该形态是否意味着已发生物理接触；用于区分“事故”与“未接触风险”。"""

    @model_validator(mode="after")
    def _require_bilingual(self) -> TaxonomyForm:
        if not self.name_zh.strip() or not self.name_en.strip():
            raise ValueError(f"事故形态 {self.id} 缺少双语名称（宪法 Principle IV）")
        return self


class TaxonomyParty(BaseModel):
    """当事方（机动车—机动车 / 机动车—行人 / 单方…）。"""

    model_config = ConfigDict(extra="forbid")

    id: str
    name_zh: str
    name_en: str
    keywords_zh: list[str] = Field(default_factory=list)
    keywords_en: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _require_bilingual(self) -> TaxonomyParty:
        if not self.name_zh.strip() or not self.name_en.strip():
            raise ValueError(f"当事方 {self.id} 缺少双语名称（宪法 Principle IV）")
        return self


class AccidentTaxonomy(BaseModel):
    """报告结论分类：前缀 + 事故形态 + 当事方。

    法律口径与产品口径分开：视频只能判断**形态/当事方**，
    人员伤亡与财产损失属于《道路交通事故处理程序规定》第三条的后果分类，
    必须写成“待现场核实”，不得由画面猜测。
    """

    model_config = ConfigDict(extra="forbid")

    accident_prefix_zh: str = "道路交通事故"
    accident_prefix_en: str = "Road traffic accident"
    risk_prefix_zh: str = "道路交通事故风险"
    risk_prefix_en: str = "Road traffic accident risk"
    forms: list[TaxonomyForm] = Field(default_factory=list)
    parties: list[TaxonomyParty] = Field(default_factory=list)


class StatisticsSpec(BaseModel):
    """统计型场景包（analysis_mode="statistics"）的口径与阈值（spec 013）。

    全部默认值来自 184s 道口片段的实测原型（371 轨迹 / 132 停车，端到端 ≈4 min）。
    任何影响统计结果的参数变更必须附 flow-stats 评测对比表（宪法 Principle VI）；
    领域词汇不在这里——可见字符串唯一来源是 `i18n/strings.py`（宪法 Principle IV）。
    """

    model_config = ConfigDict(extra="forbid")

    sample_fps: float = Field(default=2.0, gt=0.0, le=10.0)
    """全片采样帧率：道口排队场景 2fps 足够，超 samples 会线性放大耗时。"""

    tiled_grid: int = Field(default=3, ge=1, le=4)
    """检测切片网格：3×3 是摩托车远场召回与耗时的实测最优档。"""

    tiled_overlap: float = Field(default=0.12, ge=0.0, lt=0.5)

    conf_threshold: float = Field(default=0.15, ge=0.0, le=1.0)
    """COCO 远场小目标分数天然偏低；低分框由跟踪确认门槛过滤，不直接进台账。"""

    speed_ratio: float = Field(default=0.10, gt=0.0, le=1.0)
    """停走判定：相邻采样质心位移 ≤ speed_ratio × bbox 对角线 / 秒 记为停留。"""

    min_stop_s: float = Field(default=3.0, gt=0.0)
    merge_gap_s: float = Field(default=2.0, ge=0.0)
    """停留碎段间隔小于该值时合并（防跟车蠕行把一段排队拆成多段）。"""

    min_hits: int = Field(default=2, ge=2)
    min_dets: int = Field(default=3, ge=1)
    """确认轨迹门槛：≥min_hits 次命中且 ≥min_dets 次检出才进台账（滤瞬时噪声）。"""

    count_classes: list[str] = Field(
        default_factory=lambda: ["car", "bus", "truck", "motorcycle", "bicycle"],
    )
    person_classes: list[str] = Field(default_factory=lambda: ["person"])
    rider_policy: str = Field(default="merge_with_vehicle")
    """骑手与摩托车同框时按一辆计（merge_with_vehicle）；不做单独骑手计数。"""

    max_duration_min: float = Field(default=30.0, gt=0.0)
    """超过该时长（分钟）的视频如实拒绝：分段统计不在 013 范围。"""

    @model_validator(mode="after")
    def _validate(self) -> "StatisticsSpec":
        if self.rider_policy not in ("merge_with_vehicle", "count_separately", "ignore"):
            raise ValueError(f"rider_policy 非法：{self.rider_policy}")
        if not self.count_classes:
            raise ValueError("count_classes 不能为空（统计型包必须声明计数口径）")
        if set(self.count_classes) & set(self.person_classes):
            raise ValueError("count_classes 与 person_classes 不允许交集（行人不计入车辆）")
        return self


class ZoneIntrusionSpec(BaseModel):
    """监测型场景包（analysis_mode="monitoring"）的区域判定与信号参数（spec 014）。

    全部默认值来自三段真实铁路沿线视频的离线原型实测（v1 列车区间被裁决确认、
    v2/v3 手持误报被否决、区域内行人滞留 13.0–14.5s 事件稳定检出，CPU ≈3.2× 实时）。
    任何影响判定结果的参数变更必须附 zone-intrusion 评测对比表（宪法 Principle VI）；
    可见字符串唯一来源是 `i18n/strings.py`（宪法 Principle IV）。
    """

    model_config = ConfigDict(extra="forbid")

    sample_fps: float = Field(default=2.0, gt=0.0, le=10.0)
    """全片采样帧率；4.0 为远场小目标升级位（耗时约 ×2，需 SC-003 复核）。"""

    tile_grid: int = Field(default=6, ge=1, le=8)
    """检测切片网格：6×6 是远场行人（高 20–32px）检出的实测下限（3×3 全漏）。"""

    tile_overlap: float = Field(default=0.2, ge=0.0, lt=0.5)

    conf_threshold: float = Field(default=0.15, ge=0.0, le=1.0)

    track_high_conf: float = Field(default=0.2, ge=0.0, le=1.0)
    """建轨门槛：远场行人检测分 0.15–0.35，必须放低建轨、靠 min_hits 过滤噪声。"""

    person_classes: list[str] = Field(default_factory=lambda: ["person"])
    """计事件类别；区域外轨迹仅记录不产事件。"""

    min_hits: int = Field(default=2, ge=2)
    """确认轨迹门槛：≥min_hits 次命中（滤瞬时误检）。"""

    large_box_h_px: float = Field(default=60.0, gt=0.0)
    """框高超过该值的检测视为"近场目标"：本应看得更清楚，低置信度多半是背景杂物。"""

    large_box_conf_boost: float = Field(default=0.0, ge=0.0, le=0.6)
    """近场目标额外的置信度门槛（0 = 关闭）。实测铁路镜头前景绿植被检成 person，靠它压掉。"""

    stitch_max_gap_s: float = Field(default=2.0, ge=0.0, le=10.0)
    """事后轨迹拼接：允许的最大时间断档（秒）。跟踪器 max_lost 4s，但断 2s 以上多半真走了。"""

    stitch_max_dist_ratio: float = Field(default=3.0, gt=0.0, le=10.0)
    """事后轨迹拼接：允许的最大位移（按人高归一）。2fps 快步走约 1–2 个人高。"""

    stitch_concurrent_dist_ratio: float = Field(default=1.0, gt=0.0, le=3.0)
    """同时存在的两条轨，脚点平均距离 ≤ 该倍数×人高 时判为重复检测并合并。"""

    stitch_size_ratio: float = Field(default=1.8, gt=1.0, le=4.0)
    """事后轨迹拼接：两段轨迹的框高比值上限（同一人靠近镜头会变大，但不会翻倍）。"""

    min_dwell_s: float = Field(default=3.0, gt=0.0)
    """滞留时长 ≥ 该值记为闯入事件（与 013 的 min_stop_s 口径对齐）。"""

    merge_gap_samples: int = Field(default=2, ge=0)
    """区域段间隔 ≤ 该采样数时合并（遮挡/瞬时丢检不拆事件）。"""

    min_bbox_h: int = Field(default=6, ge=1)
    """低于该高度（px）的检出框按噪声丢弃。"""

    risk_tolerance_s: float = Field(default=1.0, ge=0.0)
    """事件↔列车区间相交容差；检出断点（遮挡）不改变风险判定。"""

    train_fg_frac: float = Field(default=0.08, gt=0.0, le=1.0)
    """列车信号（初值）：前景占比阈值。手持机位会误触发，由裁决兜底。"""

    train_blob_w_frac: float = Field(default=0.35, gt=0.0, le=1.0)
    """列车信号：最大连通块宽占帧宽比阈值。"""

    train_min_s: float = Field(default=2.0, gt=0.0)
    """候选列车区间最短时长。"""

    train_merge_gap_s: float = Field(default=1.0, ge=0.0)
    """候选列车碎段合并间隔。"""

    train_warmup_s: float = Field(default=2.0, ge=0.0)
    """MOG2 预热期：该时长内的信号忽略（背景模型未稳，原型实测启动期占比 0.25）。"""

    max_duration_min: float = Field(default=30.0, gt=0.0)

    max_adjudication_intervals: int = Field(default=3, ge=0)
    """每任务大模型裁决区间上限（有界裁决，宪法 III）。"""


class FilmIndexSpec(BaseModel):
    """film 模式的叙事索引口径（040）。

    这里只声明**形状与默认值**，每部片子生效的数值以场景包资产
    `scenario/packs/film_index.py` 为准（宪法 Principle VII：领域阈值不进平台层）。
    """

    model_config = ConfigDict(extra="forbid")

    shot_split_k: int = Field(default=3, ge=1, le=10)
    """镜头切分灵敏度（场景包传给免费信号的档位，不是像素差阈值）。"""

    shot_score_floor: float = Field(default=0.06, gt=0.0, le=1.0)
    """自适应阈值的下限：几乎无剪辑的片源中位数×k 会掉到无意义低位，必须有兜底。"""

    shot_score_ceiling: float = Field(default=0.45, gt=0.0, le=1.0)
    """自适应阈值的上限：动作片中位数高，防止"每一帧都切"。"""

    shot_min_gap_s: float = Field(default=0.4, ge=0.0)
    """两个切点的最小间隔：闪白会连出多帧高分，间隔内只留峰值。"""

    shot_target_s_per_shot: float = Field(default=6.0, gt=0.0)
    """目标镜头密度：平均多长一个镜头（秒/镜头）。

    这是**领域先验**（叙事片的剪辑节奏），不是从真值学到的参数；用于把阈值
    从"中位数×k"校准到"整片大约切出 时长/目标密度 个镜头"，再由 `[floor, ceiling]`
    兜底。刘三姐 1960 在旧口径下被切出 2587 个镜头（平均 2.61s、49% 压在下限），
    新口径按此先验校准后回到 861 个（平均 7.85s）。
    """

    shot_gradual_min_frames: int = Field(default=3, ge=1, le=25)
    """渐变（淡入淡出/叠化）判定的最少连续帧数。"""

    shot_gradual_floor_ratio: float = Field(default=0.6, gt=0.0, le=1.0)
    """渐变峰值必须达到阈值的这个比例，否则更像慢摇而非转场。"""

    scene_similarity_floor: float = Field(default=0.60, ge=0.0, le=1.0)
    """场景合并判据下限：自适应分位点低于它时按它算（防止把两个不同地点并起来）。"""

    scene_similarity_ceiling: float = Field(default=0.95, ge=0.0, le=1.0)
    """场景合并判据上限：分位点高于它时按它算（防止一个场景都不合并）。"""

    scene_merge_quantile: float = Field(default=0.75, gt=0.0, lt=1.0)
    """相邻镜头外观交叠的分位点：≥ 该分位点才合并。

    **为什么不用绝对阈值**：2026-11-10 在小城之春上实测相邻镜头交叠
    中位 0.729 / 最大 0.899，绝对阈值 0.92 导致 229 个镜头一个都没合并。
    """

    scene_gap_break_s: float = Field(default=8.0, ge=0.0)
    """镜头间空档超过它、且外观也变了 → 断场景（design §2.2 第 3 条）。"""

    scene_max_s: float = Field(default=180.0, gt=0.0)
    """合并后场景时长上限：防止一个长镜头群吞掉半部片。"""

    sample_fps: float = Field(default=2.0, gt=0.0, le=10.0)
    """抽样帧率；镜头边界与角色簇都在这个时间基上计算。"""

    merge_similarity: float = Field(default=0.86, ge=0.0, le=1.0)
    """跨场景角色合并的外观相似度下限（余弦）。仅判据，不构成身份认定。"""

    desc_compat_min: float = Field(default=0.6, ge=0.0, le=1.0)
    """描述相容度下限（颜色/服饰/体型/配饰的确定性规则打分）。"""

    min_cluster_size: int = Field(default=5, ge=1)
    """一个角色簇的最少出现次数；少于它只记 `low_evidence`，不建角色。"""

    act_range: tuple[int, int] = (8, 12)
    """全片幕数区间（k-means 的 k 在区间内取轮廓系数最优）。"""

    frames_per_scene: int = Field(default=4, ge=1, le=8)
    """每场景送 VLM 的默认帧数（允许 3–6；降到 2 帧必须在卡片上声明降级）。"""

    card_prompt: str = "v-film-card@1.0"
    """场景卡提示词版本引用（必须带版本，宪法 Principle VI）。"""

    act_prompt: str = "v-film-act@1.0"
    """幕标题提示词版本引用。"""

    no_audio: bool = True
    """本口径只吃画面：不做 ASR/字幕，提示词必须显式声明（FR-033）。"""

    @model_validator(mode="after")
    def _act_range_ordered(self) -> FilmIndexSpec:
        low, high = self.act_range
        if not (1 <= low <= high):
            raise ValueError(f"act_range 非法：{self.act_range}（要求 1 <= low <= high）")
        return self


class ScenarioPack(BaseModel):
    """场景包。"""

    model_config = ConfigDict(extra="forbid")

    id: str
    version: str
    name_zh: str
    name_en: str
    description_zh: str = ""
    description_en: str = ""

    event_types: list[EventTypeSpec]
    free_signals: list[FreeSignalSpec] = Field(default_factory=list)
    smallmodel: SmallModelSpec | None = None
    """L1 小模型声明；None/未启用时该包走纯大模型或纯免费信号路径。"""

    scene_routes: list[SceneRouteSpec] = Field(default_factory=list)
    """008 场景路由表；旧包为空时引擎按通用参数运行并如实降级。"""

    perception: PerceptionSpec | None = None
    """008 感知链路声明；None 时视为禁用（走旧模板链路）。"""

    calibration: CalibrationSpec = Field(default_factory=CalibrationSpec)
    """标定声明；默认无度量。"""

    taxonomy: AccidentTaxonomy | None = None
    """报告结论分类词表；None 时事件只能退回场景包事件名。"""

    analysis_mode: str = Field(
        default="collision",
        description="collision（P0-P6 碰撞管线）| hazard（小模型候选 + 大模型复核）| statistics（013 交通流统计：确定性台账，无事件定性）| monitoring（014 区域闯入监测：区域判定 + 事件时间线 + 列车裁决）| film（040 叙事索引：镜头→场景→幕 + 角色簇，不做事件定性）",
    )
    stats: StatisticsSpec | None = None
    """statistics 模式的统计口径与阈值；其余模式必须为 None。"""
    zone: ZoneIntrusionSpec | None = None
    """monitoring 模式的区域判定与信号参数；其余模式必须为 None。"""
    film: FilmIndexSpec | None = None
    """film 模式的叙事索引口径与阈值；其余模式必须为 None。"""
    prompts: dict[str, str] = Field(default_factory=dict)
    """阶段 → 提示词带版本引用，如 {"P1": "v-sweep@1.0", "P2": "v-gap@1.1"}。"""

    measure_criteria: MeasureCriteria = Field(default_factory=MeasureCriteria)
    thresholds: dict[str, float] = Field(default_factory=dict)
    gt_ref: str = ""
    """GT 回归集引用（如 "eval/seed/gt_v2.yaml"）。"""

    domain_terms_zh: list[str] = Field(default_factory=list)
    domain_terms_en: list[str] = Field(default_factory=list)
    """注入提示词 `{domain_terms}` 的领域名词——**提示词模板保持领域无关**。"""

    anchor_terms: dict[str, list[str]] = Field(default_factory=dict)
    """扩展实体锚定词表：{"positions": [...], "colors": [...], "types": [...]}。"""

    @model_validator(mode="after")
    def _require_bilingual_and_refs(self) -> ScenarioPack:
        if not (self.name_zh or "").strip() or not (self.name_en or "").strip():
            raise ValueError(f"场景包 {self.id} 缺少双语名称（宪法 Principle IV）")
        if self.analysis_mode not in ("collision", "hazard", "statistics", "monitoring", "film"):
            raise ValueError(f"场景包 {self.id} 的 analysis_mode 非法：{self.analysis_mode}")
        if self.analysis_mode == "hazard" and not (
            self.smallmodel is not None and self.smallmodel.enabled
        ):
            raise ValueError(
                f"场景包 {self.id} 是 hazard 模式但没有启用小模型；"
                f"该模式必须先有小模型候选，再让大模型复核（不得直接跳到结论）"
            )
        if self.analysis_mode == "statistics":
            # 统计型包没有事件清单与 P1/P2 提示词（无事件定性），但必须有统计口径。
            if self.stats is None:
                raise ValueError(
                    f"场景包 {self.id} 是 statistics 模式但缺少 stats 统计口径声明"
                )
            if self.event_types:
                raise ValueError(
                    f"场景包 {self.id} 是 statistics 模式却声明了事件清单；"
                    f"统计型任务不做事件定性（spec 013）"
                )
        elif self.analysis_mode == "monitoring":
            # 监测型包没有事件清单与 P1/P2 提示词（不做事故定性），
            # 但必须有区域判定参数（没有区域定义的监测无从谈起——FR-012）。
            if self.zone is None:
                raise ValueError(
                    f"场景包 {self.id} 是 monitoring 模式但缺少 zone 区域判定参数声明"
                )
            if self.event_types:
                raise ValueError(
                    f"场景包 {self.id} 是 monitoring 模式却声明了事件清单；"
                    f"监测型任务不做事故定性（spec 014）"
                )
        elif self.analysis_mode == "film":
            # 叙事索引型包：没有事件清单（不做事故/异常定性），但必须有索引口径。
            # 与 statistics/monitoring 同理，"无事件清单"是合法形态而非缺漏。
            if self.film is None:
                raise ValueError(
                    f"场景包 {self.id} 是 film 模式但缺少 film 叙事索引口径声明"
                )
            if self.event_types:
                raise ValueError(
                    f"场景包 {self.id} 是 film 模式却声明了事件清单；"
                    f"电影叙事索引不做事件定性（spec 040）"
                )
        else:
            if not self.event_types:
                raise ValueError(f"场景包 {self.id} 的事件清单为空")
            if not self.prompts.get("P1") or not self.prompts.get("P2"):
                raise ValueError(
                    f"场景包 {self.id} 必须声明 P1 与 P2 的提示词版本引用"
                    f"（否则无法追溯'本次用的哪一版提示词'，宪法 Principle VI）"
                )
        # 事件类型 id 唯一
        ids = [e.id for e in self.event_types]
        dup = sorted({i for i in ids if ids.count(i) > 1})
        if dup:
            raise ValueError(f"场景包 {self.id} 事件类型 id 重复：{dup}")
        route_ids = [r.id for r in self.scene_routes]
        route_dup = sorted({i for i in route_ids if route_ids.count(i) > 1})
        if route_dup:
            raise ValueError(f"场景包 {self.id} 场景路由 id 重复：{route_dup}")
        return self

    # -- 便捷查询 ---------------------------------------------------------
    def spec_of(self, type_id: str) -> EventTypeSpec | None:
        for spec in self.event_types:
            if spec.id == type_id:
                return spec
        return None

    def domain_terms(self, lang: str = "zh") -> str:
        terms = self.domain_terms_zh if lang == "zh" else self.domain_terms_en
        if terms:
            return "、".join(terms) if lang == "zh" else ", ".join(terms)
        # 退路：用事件类型的名字（仍保持双语正确）
        return "、".join(
            (e.name_zh if lang == "zh" else e.name_en) for e in self.event_types
        )

    def label_of(self, type_id: str) -> str:
        spec = self.spec_of(type_id)
        return spec.label if spec else "event"

    def route_of(self, route_id: str) -> SceneRouteSpec | None:
        for route in self.scene_routes:
            if route.id == route_id:
                return route
        return None

    def default_route(self, camera_mode: str = "fixed") -> SceneRouteSpec | None:
        for route in self.scene_routes:
            if route.camera_mode == camera_mode:
                return route
        return self.scene_routes[0] if self.scene_routes else None

    def name_of(self, type_id: str, lang: str = "zh") -> str:
        spec = self.spec_of(type_id)
        if not spec:
            return type_id
        return spec.name_zh if lang == "zh" else spec.name_en

    def guidance_of(self, type_id: str, lang: str = "zh") -> str:
        spec = self.spec_of(type_id)
        if not spec:
            return ""
        return spec.guidance_zh if lang == "zh" else spec.guidance_en
