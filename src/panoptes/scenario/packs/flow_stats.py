"""交通流统计场景包（spec 013，统计型）。

定位：与 traffic/road_debris/wrong_way（事件检测）**并列**的统计型包——
全视频逐车计数与停车台账，**不做事件定性**（无事件清单、无 P1/P2 提示词）。

宪法边界自检：
- VII 场景包边界：全部领域差异（阈值/口径/GT）都在本文件；管线骨架不改写；
- IV 双语完备：报告/任务/HUD 可见字符串唯一来源是 `i18n/strings.py`（STATS_* 段），
  本包只携带领域名词（domain_terms_*），不复制文案；
- 默认值全部来自 184s 道口片段实测原型（371 轨迹 / 132 停车 ≥3s，端到端 ≈4 min）。
"""

from __future__ import annotations

from ..schema import ScenarioPack, SmallModelSpec, StatisticsSpec

STATS = StatisticsSpec(
    sample_fps=2.0,
    tiled_grid=3,
    tiled_overlap=0.12,
    conf_threshold=0.15,
    speed_ratio=0.10,
    min_stop_s=3.0,
    merge_gap_s=2.0,
    min_hits=2,
    min_dets=3,
    count_classes=["car", "bus", "truck", "motorcycle", "bicycle"],
    person_classes=["person"],
    rider_policy="merge_with_vehicle",
    max_duration_min=30.0,
)

#: 参照基线最少样本数（T130）：数值 + owner 写在同一处，回答必须带它。
MIN_BASELINE_SAMPLES = 3  # owner: flow_stats pack
BASELINE_OWNER = "flow_stats"
BASELINE_NOTE_ZH = "短窗计数波动大：至少 3 段同机位/同时段样本才谈偏离"

PACK = ScenarioPack(
    id="flow_stats",
    version="1.0",
    name_zh="交通流统计",
    name_en="Traffic Flow Statistics",
    description_zh="统计型：全视频逐车计数与停车台账（非事件检测，无事故结论）",
    description_en=(
        "Statistics: full-video per-vehicle counting and stop ledger "
        "(not event detection; no accident conclusions)"
    ),
    event_types=[],
    smallmodel=SmallModelSpec(
        enabled=True,
        engine="yolox",
        model_path="var/models/yolox_s.onnx",
        sample_fps=2.0,
        camera_mode="fixed",
        conf_threshold=0.3,
        nms_threshold=0.45,
        vehicle_classes=["car", "bus", "truck", "motorcycle", "bicycle", "person"],
    ),
    analysis_mode="statistics",
    stats=STATS,
    gt_ref="specs/013-vehicle-stop-statistics/gt/flow_stats_gt_v1.json",
    domain_terms_zh=["道口", "排队", "停车", "台账", "计数", "车流", "放行", "汇入", "让行", "蠕行"],
    domain_terms_en=[
        "level crossing", "queue", "stop", "ledger", "count",
        "traffic flow", "release", "merge", "yield", "creeping",
    ],
)
