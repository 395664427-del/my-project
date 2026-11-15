"""高价值区域闯入监测场景包（spec 014，监测型）。

定位：与 traffic/road_debris/wrong_way（事故事件检测）、flow_stats（013 交通流统计）
**并列**的监测型包——固定机位敏感区域的闯入事件时间线，**不做事故定性**
（无事件清单、无 P1/P2 提示词）。

宪法边界自检：
- VII 场景包边界：全部领域差异（区域判定参数/列车信号阈值/风险容差/GT）都在本文件
  与任务参数（zones），管线骨架不改写；
- IV 双语完备：报告/任务/HUD 可见字符串唯一来源是 `i18n/strings.py`（ZONE_* 段），
  本包只携带领域名词（domain_terms_*），不复制文案；
- II 免费信号先行：列车在场由 signals/train_presence 提议、大模型逐区间有界裁决，
  本包不引入任何专有列车检测模型（宪法 III，原型已实证两级方案有效）；
- 默认值全部来自三段真实铁路视频原型实测（v1 确认 / v2 v3 否决，CPU ≈3.2× 实时）。
"""

from __future__ import annotations

from ..schema import ScenarioPack, SmallModelSpec, ZoneIntrusionSpec

ZONE = ZoneIntrusionSpec()

#: 参照基线最少样本数（T130）：数值 + owner 写在同一处，回答必须带它。
MIN_BASELINE_SAMPLES = 3  # owner: zone_intrusion pack
BASELINE_OWNER = "zone_intrusion"
BASELINE_NOTE_ZH = "区域闯入按事件稀疏：至少 3 段同口径样本才谈偏离"

PACK = ScenarioPack(
    id="zone_intrusion",
    version="1.0",
    name_zh="区域闯入监测",
    name_en="Zone Intrusion Monitoring",
    description_zh=(
        "监测型：固定机位敏感区域（铁路沿线/围栏/禁区）闯入事件时间线、"
        "逐事件取证截图、列车在场分级裁决（非事故检测，无事故结论）"
    ),
    description_en=(
        "Monitoring: intrusion event timeline with per-event evidence crops and "
        "graded train-presence adjudication for fixed-camera sensitive zones "
        "(not accident detection; no accident conclusions)"
    ),
    event_types=[],
    smallmodel=SmallModelSpec(
        enabled=True,
        engine="yolox",
        model_path="var/models/yolox_s.onnx",
        sample_fps=2.0,
        camera_mode="fixed",
        conf_threshold=0.15,
        nms_threshold=0.45,
        vehicle_classes=["person"],
    ),
    analysis_mode="monitoring",
    zone=ZONE,
    gt_ref="specs/014-zone-intrusion/gt/zone_intrusion_gt_v1.json",
    domain_terms_zh=[
        "敏感区域", "围栏", "闯入", "滞留", "禁入", "铁路沿线", "股道",
        "限界", "列车在场", "巡视",
    ],
    domain_terms_en=[
        "sensitive zone", "fence", "intrusion", "dwell", "restricted area",
        "railway corridor", "track", "clearance", "train presence", "patrol",
    ],
)
