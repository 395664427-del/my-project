"""站台拥挤与「上不了车」分析场景包（2026-11-18，监测型）。

**为什么需要它**：地铁站台素材（704×576 SD DVR 导��，单段 30 min）落不到任何现有包上——
`traffic` 只认道路交通，`flow_stats` 的台账只数车辆（行人从不进 ledger），
`zone_intrusion` / `rail_intrusion` 判的是"闯入敏感区 / 侵入股道带"，
站台候车区既不是敏感区也没有股道带。本包给出站台自己的口径：**候车区占用曲线 →
拥挤分级 → 列车进站波次 → 「上不了车」判定**。

口径与阈值全部在本文件（宪法 VII 场景包边界），管线骨架不改。

**实测依据（2026-11-18，22 段 LTA 素材，704×576/8.5fps）**：
- 切片检测在这批机位上会**系统性虚增人数**：HGN 113 站台画面目视 6 人，
  YOLOX 6×6 切片得到 20+ 个"person"（地板/长椅/立柱被放大误检）。
  整帧检测（640×640 letterbox，25 ms/帧）目视 20 人得 19、目视 10 人得 8。
  ⇒ 本包固定 `tile_grid=1`，**不用切片**；占用数是**估计值**，报告如实标注口径。
- 站台/站厅的"拥挤"在本批素材里的量级是**个位数到二十余人**，不是人山人海；
  分级必须**相对于本机位自身分布**（同摄像头健康基线的做法），
  跨机位绝对阈值无效 ⇒ 阈值全是**分位数**（p40/p85/p97），不是人数绝对值。
- 门态三字段（`train_present` / `psd_state` / `car_load`）在同族机位上
  3 帧 @480w 的**合法枚举率实测 12/12 = 100%**（均值 5.0 s），
  ⇒ 本包用它做有界复核（宪法 III：判别式做测量、通用模型做语义）。

**诚实降级**：没有人工标注 GT（`gt_ref` 空）；本包产出的是**拥挤分级与复核意见**，
不是"拥堵检出率"；任何"上不了车"结论都必须带证据与原话，证据不足一律 `unsure`。
"""

from __future__ import annotations

from ..schema import FreeSignalSpec, ScenarioPack, SmallModelSpec, ZoneIntrusionSpec

#: 免费信号（L0，零 token）声明——本包的占用/进站曲线都由它们供给。
#: 声明在这里，manifest 才会给出 `uses_free_signals=true` + `free_signal_stages`
#: （029 契约 FR-028）；zone/rail 两个包在这一点上是**欠声明**的。
FREE_SIGNALS = [
    FreeSignalSpec(
        id="frame_diff_activity",
        kind="frame_diff",
        description_zh="2fps 帧差能量曲线：画面变化强度（列车进站、人员走动）",
        description_en="2 fps frame-difference energy curve: scene change intensity "
                       "(train arrival, people moving)",
    ),
    FreeSignalSpec(
        id="person_occupancy",
        kind="motion_stat",
        description_zh="整帧 person 检测占用曲线：候车区人数估计（框高下限过滤）",
        description_en="Whole-frame person-detection occupancy curve: estimated waiting-area "
                       "headcount (minimum box-height filter)",
    ),
]

#: 监测型包的区域参数。`tile_grid=1` 是**刻意的**：实测切片会在这批 SD 站台机位上
#: 把地板/长椅/立柱误检成 person，系统性虚增占用（目视 6 人 → 切片检出 20+）。
#: `max_duration_min` 抬到 60：默认 30 分钟会把这批**正好 30 分钟**的素材压线拒绝。
ZONE = ZoneIntrusionSpec(
    sample_fps=2.0,
    tile_grid=1,
    tile_overlap=0.0,
    conf_threshold=0.15,
    track_high_conf=0.2,
    person_classes=["person"],
    min_hits=2,
    min_dwell_s=1.0,
    max_duration_min=60.0,
)

#: 拥挤分级阈值——**全部是分位数**（本机位自身分布），人数下限只是防抖地板。
#: 跨机位绝对阈值在本批素材上无效（同摄像头健康基线的实测结论：跨机位指标差 4.9×）。
CONGESTION_THRESHOLDS: dict[str, float] = {
    # 分位点（本机位自身占用分布）
    "quiet_pct": 40.0,
    "busy_pct": 85.0,
    "crowded_pct": 97.0,
    # 人数地板（防止单个误检把整段抬成"严重拥挤"）
    "normal_min_persons": 2.0,
    "busy_min_persons": 4.0,
    "crowded_min_persons": 8.0,
    # 采样与分箱
    "sample_fps": 2.0,
    "detect_every_n_samples": 2,  # 2 fps 采样 → 每 2 个样本做一次检测 ≈ 1 fps
    "bin_s": 10.0,
    "min_box_h_px": 25.0,
    # 列车进站（免费信号：帧差能量突变）
    "train_activity_ratio": 2.0,
    "train_activity_pct": 90.0,
    # 「上不了车」判定
    "retention_drop_ratio": 0.20,  # 开门窗内占用下降不足 20% → 视为滞留
    "review_max_windows": 8,
    "review_window_pad_s": 15.0,
}

#: 门态复核提示词（闭集 + 单 JSON 对象）。
#: 三字段沿用已实测 100% 合法枚举率的写法；crowd_level 是**辅助**，不参与最终判定。
STATION_PROMPT_V1 = """You are analysing frames from ONE fixed CCTV camera at an MRT station platform.
Answer with ONLY one JSON object, no other text. All values in English.

{"train_present":"yes|no|unknown",
 "psd_state":"open|closed|unknown",
 "car_load":"empty|moderate|full|unknown",
 "crowd_level":"low|moderate|high|unknown",
 "note":"<=24 chars"}

Rules:
- train_present = "yes" only if a train carriage body is actually visible (metal/white body,
  lit interior windows, or a carriage door in frame). A platform wall or ad panel is NOT a train.
- psd_state = "open" only if you can clearly see an open gap between platform screen doors
  where the track side is visible. If the doors are out of frame, use "unknown".
- car_load = judge ONLY from what is visible through an open door. If psd_state is not "open",
  use "unknown" (never guess).
- crowd_level = how busy the waiting area in front of the platform doors looks:
  low = a few people, moderate = a line or small groups, high = a dense crowd.
- If you cannot tell, use "unknown" for that field. Never invent detail.
"""

PACK = ScenarioPack(
    id="station_congestion",
    version="1.0",
    name_zh="站台拥挤与无法上车分析",
    name_en="Station Congestion & Unable-to-Board Analysis",
    description_zh=(
        "监测型：站台候车区占用曲线、相对本机位基线的拥挤分级、列车进站波次、"
        "以及有界复核的「上不了车」意见（非事故检测，不做责任认定）"
    ),
    description_en=(
        "Monitoring: waiting-area occupancy curve, congestion grading relative to the camera's "
        "own baseline, train-arrival waves, and bounded-review opinions on unable-to-board "
        "(not accident detection; no fault determination)"
    ),
    event_types=[],
    free_signals=FREE_SIGNALS,
    smallmodel=SmallModelSpec(
        enabled=True,
        engine="yolox",
        model_path="var/models/yolox_s.onnx",
        # 占用检测走**整帧**（不切片）：实测切片会在这批 SD 站台机位上虚增人数。
        sample_fps=1.0,
        camera_mode="fixed",
        conf_threshold=0.15,
        nms_threshold=0.45,
        vehicle_classes=["person"],
    ),
    analysis_mode="monitoring",
    zone=ZONE,
    prompts={"P1": STATION_PROMPT_V1},
    thresholds=CONGESTION_THRESHOLDS,
    domain_terms_zh=[
        "候车区", "屏蔽门", "进站", "出站", "上下车", "滞留", "满载",
        "列车进站", "开门", "关门", "波次", "站台", "站厅", "闸机",
        "拥挤", "通勤高峰", "上车", "下车",
    ],
    domain_terms_en=[
        "waiting area", "platform screen door", "boarding", "alighting", "retention",
        "full load", "train arrival", "doors open", "doors closed", "wave",
        "platform", "concourse", "fare gate", "congestion", "peak hour",
        "board", "alight",
    ],
)
