"""水位领域包（第二个领域，用于证明“新增领域零核心改动”）。

**成熟度诚实声明**：这是 `draft`。它没有接入专用感知模型，也没有真实标注集；
manifest/recipe 可被校验与 dry-run，但不得把 dry-run 说成真实水位识别能力。
评测集 `water_level_golden_v0` 尚未冻结，baseline 为 `none`。
"""

from __future__ import annotations

from ..schema import (
    LocalizedText,
    PackCompliance,
    PackEvaluation,
    PackEventType,
    PackManifest,
    PackMeasurement,
    PackOntology,
    PackSeverity,
)


def manifest() -> PackManifest:
    return PackManifest(
        pack_id="water_level",
        version="0.1.0",
        display_name=LocalizedText(zh="水位监测", en="Water Level Monitoring"),
        ontology=PackOntology(
            entities=["water_surface", "gauge", "embankment", "riverbank", "person"],
            events=[
                PackEventType(
                    id="water_level_exceeded",
                    display_name=LocalizedText(zh="水位超限", en="Water level exceeded"),
                    level="event",
                    severity="high",
                    primitive="threshold_cross",
                    aliases=["水位超限", "超过警戒线", "水位过高", "water level exceeded"],
                ),
                PackEventType(
                    id="rapid_rise",
                    display_name=LocalizedText(zh="水位快速上涨", en="Rapid water-level rise"),
                    level="hazard",
                    severity="high",
                    primitive="rate_threshold",
                    aliases=["水位上涨", "水位快速上涨", "涨水", "rapid rise"],
                ),
                PackEventType(
                    id="overflow",
                    display_name=LocalizedText(zh="漫堤/溢出", en="Overtopping / overflow"),
                    level="event",
                    severity="high",
                    primitive="spill",
                    aliases=["漫堤", "溢出", "内涝", "overflow", "flooding"],
                ),
            ],
            primitives=["threshold_cross", "rate_threshold", "spill"],
        ),
        measurements=[
            PackMeasurement(
                id="water_level_m", unit="m", method="gauge_reference_point",
                description=LocalizedText(zh="相对水尺基准的水位", en="Level relative to the gauge datum"),
            ),
            PackMeasurement(
                id="rise_rate_m_per_min", unit="m/min", method="level_derivative",
                description=LocalizedText(zh="单位时间水位变化", en="Water-level change per minute"),
            ),
            PackMeasurement(
                id="duration_s", unit="s", method="time_above_threshold",
                description=LocalizedText(zh="超过阈值持续时长", en="Duration above threshold"),
            ),
        ],
        severity=PackSeverity(levels=["low", "medium", "high"]),
        prompts={"probe": "v-water-probe@0.1"},
        report_templates={"brief": "water_level.report.brief@0.1"},
        evaluation=PackEvaluation(
            set="water_level_golden_v0",
            metrics=["event_recall", "false_positive_rate", "measurement_error_m"],
            baseline="none",
        ),
        maturity="draft",
        compliance=PackCompliance(
            retention_days=30, human_review="always", data_residency="tenant",
        ),
        compatible_event_schema="4.0",
    )
