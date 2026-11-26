"""铁路轨道侵入监测场景包（2026-11-01，监测型）。

**为什么需要它**：19 秒铁路视频走 `traffic` 包，"确认执行"被场景门禁拦下
（`capability_gap`：该视频判定为铁路/轨道，traffic 只适用于道路交通）。
本包让同一段视频能落到正确的判定口径上，而不是只被拒绝。

定位：与 `zone_intrusion`（人员闯入敏感区）**同管线、不同口径**的铁路版——
- 判据是"人是否进入股道/轨道带 + 停留多久"，不是"事故责任"；
- 列车在场作为**风险升级**信号（沿用 014 的两级裁决：免费信号提议 → 大模型三态裁决）；
- 报告是巡检记录 + 逐事件证据，**不做责任认定**。

宪法边界自检：
- VII 场景包边界：铁路领域差异（股道词表、停留阈值、默认轨道带）全在本文件，管线骨架不改；
- II 免费信号先行：不引入任何铁路专用检测模型，人员检测沿用 YOLOX，列车沿用免费信号 + 有界裁决；
- 诚实降级：没有人工标注 GT（`gt_ref` 空），报告与能力清单**不得**宣称召回率。
"""

from __future__ import annotations

from ..schema import ScenarioPack, SmallModelSpec, ZoneIntrusionSpec

# 铁路场景的判据与通用监测不同：
# - 横穿/侵入往往只有 1–5 秒，停留阈值不能沿用 3 秒（会漏掉快步穿过）；
# - 远场股道行人更小，切片网格保持 6（4×4 在实测中会漏远端的人）；
# - 采样率保持 2fps：再低会漏掉"走过轨面"这种短事件。
ZONE = ZoneIntrusionSpec(
    sample_fps=2.0,
    tile_grid=6,
    tile_overlap=0.2,
    conf_threshold=0.15,
    track_high_conf=0.2,
    person_classes=["person"],
    min_hits=2,
    min_dwell_s=1.0,
    # 实测：前景绿植被检成 person（框高 92–164px，置信 0.16–0.32）。
    # 近场大框要求更高置信度，可压掉这类杂物而不牺牲远场小目标（<60px 仍用 0.15）。
    large_box_h_px=60.0,
    large_box_conf_boost=0.25,
)

PACK = ScenarioPack(
    id="rail_intrusion",
    version="1.0",
    name_zh="铁路轨道侵入监测",
    name_en="Rail Track Intrusion Monitoring",
    description_zh=(
        "监测型：铁路股道/轨道带的人员侵入与横穿事件时间线、逐事件取证截图、"
        "列车在场风险升级（非事故检测，不做责任认定）"
    ),
    description_en=(
        "Monitoring: intrusion and track-crossing timeline with per-event evidence crops "
        "and train-presence risk escalation for railway track areas "
        "(not accident detection; no fault determination)"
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
    domain_terms_zh=[
        "股道", "轨道带", "轨面", "道砟", "线路", "限界", "侵入", "横穿",
        "列车接近", "区间", "巡视", "防护", "封锁",
    ],
    domain_terms_en=[
        "track", "track band", "rail surface", "ballast", "railway line", "clearance",
        "intrusion", "track crossing", "approaching train", "block section",
        "patrol", "protection", "possession",
    ],
)
