"""公路抛洒物场景包（hazard fast path）。

适用：高速公路/城市快速路的固定监控或车载视角，货车遗撒、路面新增障碍。
分工（用户 2026-10-21 要求）：

- **L1 小模型**：背景差分找"路面上新出现且持续存在"的团块（零 token，先跑）；
- **L2 大模型**：拿小模型框与证据帧复核，排除车辆阴影/水渍/镜头污点，输出
  事件类型、时间、场景描述与处置建议；
- **报告**：完整六章 + 小模型/大模型双证据链，中英双语。

领域词汇只在本包内；P0-P6 与 harness 不含"抛洒物/纸箱/轮胎"等词。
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
    id="road_debris",
    version="1.0",
    name_zh="公路抛洒物",
    name_en="Road Debris",
    description_zh="高速公路/快速路路面新增抛洒物、遗撒货物与障碍物；小模型先筛，大模型复核",
    description_en=(
        "Newly appeared spilled cargo, debris and obstacles on highways and expressways; "
        "small-model pre-filter followed by large-model review"
    ),
    analysis_mode="hazard",
    taxonomy=TRAFFIC_TAXONOMY,
    event_types=[
        EventTypeSpec(
            id="debris_spill",
            core_type="near_miss",
            name_zh="抛洒物",
            name_en="Spilled cargo",
            label="near_miss",
            severity="high",
            guidance_zh=(
                "建议人工复核抛洒发生时刻、来源车辆与占道位置；在确认前不要仅凭本报告"
                "封闭车道，应以现场复核为准。"
            ),
            guidance_en=(
                "Recommend human review of the spill moment, the source vehicle and the "
                "occupied lane; do not close a lane based on this report alone."
            ),
        ),
        EventTypeSpec(
            id="road_obstacle",
            core_type="near_miss",
            name_zh="路面障碍",
            name_en="Road obstacle",
            label="near_miss",
            severity="medium",
            guidance_zh="建议复核障碍物首次出现时刻、尺寸与后方车辆避让情况。",
            guidance_en=(
                "Recommend reviewing the obstacle's first appearance, size and how "
                "following vehicles reacted."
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
            id="static_foreground",
            kind="motion_blob",
            description_zh="路面静止前景：背景差分找新出现且持续存在的团块，作为抛洒物候选",
            description_en=(
                "Static road foreground: background subtraction finds newly appeared, "
                "persistent blobs as debris candidates"
            ),
            params={"min_persist_s": 0.5},
        ),
    ],
    smallmodel=SmallModelSpec(
        enabled=True,
        engine="motion",
        camera_mode="fixed",
        sample_fps=8.0,
        width=640,
        # 固定机位的高速/隧道画面，路面主要在中下部；上方保留给远处来车
        roi=[0.0, 0.32, 1.0, 1.0],
        min_area_ratio=0.0006,
        max_area_ratio=0.08,
        persist_s=0.55,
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
    gt_ref="eval/hazard/gt_debris.yaml",
    domain_terms_zh=[
        "货车", "卡车", "挂车", "纸箱", "木板", "金属板", "轮胎", "塑料布",
        "路面", "车道", "抛洒物", "障碍物",
    ],
    domain_terms_en=[
        "truck", "trailer", "cardboard", "wooden board", "metal sheet", "tire",
        "plastic sheet", "roadway", "lane", "debris", "obstacle",
    ],
    anchor_terms={
        "types": [
            "货车", "卡车", "挂车", "物体", "障碍物", "纸箱", "木板", "金属板", "轮胎",
            "truck", "trailer", "object", "obstacle", "debris", "tire",
        ],
    },
)
