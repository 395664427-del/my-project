"""评测报告：总体 + 分场景表 + 门禁结论（Markdown）。"""

from __future__ import annotations

import json
from datetime import datetime


def gate_failures(metrics: dict, *, required_cases: int = 60) -> list[str]:
    failures: list[str] = []
    overall = metrics.get("overall") or {}
    groups = metrics.get("groups") or []
    if overall.get("confirmed_with_invalid_measurement", 0) != 0:
        failures.append("confirmed_with_invalid_measurement > 0")
    if overall.get("hard_negative_confirmed", 0) != 0:
        failures.append("hard_negative_confirmed > 0")
    total_cases = sum(int(g.get("cases", 0)) for g in groups)
    if total_cases < required_cases:
        failures.append(f"样本数 {total_cases} < {required_cases}")
    recall = overall.get("event_recall")
    if recall is not None and recall < 0.85:
        failures.append(f"event_recall {recall:.3f} < 0.85")
    for g in groups:
        if g.get("gt_events", 0) and (g.get("event_recall") or 0.0) < 0.70:
            failures.append(
                f"场景 {g['scene_type']}/{g['camera_mode']} 召回 "
                f"{(g.get('event_recall') or 0):.3f} < 0.70"
            )
    return failures


def render(
    metrics: dict,
    *,
    benchmark_id: str,
    gt_version: str,
    fingerprint: dict | None = None,
) -> str:
    o = metrics["overall"]
    recall = "—" if o["event_recall"] is None else f"{o['event_recall']:.1%}"
    lines = [
        f"# 评测报告 · {benchmark_id}",
        "",
        f"- 生成时间：{datetime.now().astimezone().isoformat(timespec='seconds')}",
        f"- GT 版本：`{gt_version}`",
        f"- 样本：{sum(int(g['cases']) for g in metrics['groups'])} 段",
        f"- 总时长：{o['duration_s'] / 60.0:.1f} 分钟",
        "",
        "## 总体",
        "",
        "| 指标 | 值 |",
        "|---|---|",
        f"| 事件召回 | {recall} |",
        f"| 误报率（次/分钟） | {o['false_events_per_minute']:.2f} |",
        f"| 定位命中率（±1s） | {o['localization_hit_rate']:.1%} |",
        f"| 类型准确率 | {o['type_accuracy']:.1%} |",
        f"| 测量有效率 | {o['measurement_validity_rate']:.1%} |",
        f"| 无效测量预测 | {o['invalid_predictions']} |",
        f"| confirmed + 无效测量 | {o['confirmed_with_invalid_measurement']} |",
        f"| 硬负样本 confirmed | {o['hard_negative_confirmed']} |",
        f"| ID switch 嫌疑 | {o['id_switch_count']} |",
        "",
        "## 分场景 / 相机",
        "",
        "| 场景 | 相机 | 样本 | GT 事件 | 召回 | 误报/分钟 | 定位 | 类型 | 测量有效 | 硬负 confirmed |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for g in metrics["groups"]:
        recall = "—" if g["event_recall"] is None else f"{g['event_recall']:.1%}"
        lines.append(
            f"| {g['scene_type']} | {g['camera_mode']} | {g['cases']} | {g['gt_events']} | "
            f"{recall} | {g['false_events_per_minute']:.2f} | "
            f"{g['localization_hit_rate']:.1%} | {g['type_accuracy']:.1%} | "
            f"{g['measurement_validity_rate']:.1%} | {g['hard_negative_confirmed']} |"
        )
    failures = gate_failures(metrics)
    lines += ["", "## 门禁", ""]
    if failures:
        lines += [f"- ✘ {item}" for item in failures]
    else:
        lines.append("- ✔ 全部门禁通过")
    if fingerprint:
        lines += [
            "",
            "## 指纹",
            "",
            "```json",
            json.dumps(fingerprint, ensure_ascii=False, indent=2),
            "```",
        ]
    lines.append("")
    return "\n".join(lines)
