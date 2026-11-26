"""Bilingual, non-claiming benchmark report writers."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterable, Mapping

STATUS_TEXT = {
    "pass": {"zh": "通过", "en": "PASS"},
    "fail": {"zh": "失败", "en": "FAIL"},
    "not_run": {"zh": "未执行", "en": "NOT_RUN"},
    "blocked": {"zh": "阻塞", "en": "BLOCKED"},
    "unknown": {"zh": "未知", "en": "UNKNOWN"},
}


def status_text(status: str, lang: str) -> str:
    return STATUS_TEXT.get(status, STATUS_TEXT["unknown"])[lang]


def write_json(path: str | Path, value: Any) -> Path:
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    return destination


def write_jsonl(path: str | Path, rows: Iterable[Mapping[str, Any]]) -> Path:
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True, allow_nan=False) + "\n")
    return destination


def write_bilingual_report(
    output_dir: str | Path,
    *,
    title_zh: str,
    title_en: str,
    sections_zh: Iterable[str],
    sections_en: Iterable[str],
) -> tuple[Path, Path]:
    root = Path(output_dir)
    root.mkdir(parents=True, exist_ok=True)
    zh = root / "report.zh.md"
    en = root / "report.en.md"
    zh.write_text(f"# {title_zh}\n\n" + "\n\n".join(sections_zh) + "\n", encoding="utf-8")
    en.write_text(f"# {title_en}\n\n" + "\n\n".join(sections_en) + "\n", encoding="utf-8")
    return zh, en


def limitation(reason: Mapping[str, str]) -> dict[str, str]:
    return {
        "reason_code": reason["reason_code"],
        "detail_zh": reason["detail_zh"],
        "detail_en": reason["detail_en"],
    }


def write_harness_outputs(audit: Any, output_dir: str | Path) -> tuple[Path, Path]:
    root = Path(output_dir)
    write_json(root / "harness-audit.json", audit.model_dump(mode="json"))
    rows_zh = [f"- **{item.dimension}**：{status_text(item.status, 'zh')}；{item.detail_zh}" for item in audit.items]
    rows_en = [f"- **{item.dimension}**: {status_text(item.status, 'en')}; {item.detail_en}" for item in audit.items]
    return write_bilingual_report(
        root,
        title_zh="Harness 成熟度审计",
        title_en="Harness Maturity Audit",
        sections_zh=[
            f"审计结论：`{audit.maturity_decision}`。本结论只针对指定运行及其证据，不能外推到全部任务。",
            *rows_zh,
        ],
        sections_en=[
            f"Decision: `{audit.maturity_decision}`. This decision is limited to the supplied run and evidence and is not a general maturity claim.",
            *rows_en,
        ],
    )


def write_quality_outputs(run: Any, outcomes: Iterable[Any], output_dir: str | Path) -> tuple[Path, Path]:
    root = Path(output_dir)
    rows = list(outcomes)
    write_jsonl(root / "quality.jsonl", [outcome.model_dump(mode="json") for outcome in rows])
    counts: dict[str, int] = {}
    for outcome in rows:
        counts[outcome.comparison] = counts.get(outcome.comparison, 0) + 1
    independent = run.protocol_mode == "fresh_independent" and all(outcome.independent_quality_claim for outcome in rows)
    protocol_note_zh = "独立质量协议校验通过。" if independent else "本结果不是独立质量声明；只能作为回归或 provisional 观察。"
    protocol_note_en = "Independent quality protocol checks passed." if independent else "This is not an independent quality claim; it is a regression or provisional observation only."
    return write_bilingual_report(
        root,
        title_zh="双方真实质量对比",
        title_en="Paired Quality Comparison",
        sections_zh=[
            protocol_note_zh,
            f"共 {len(rows)} 个配对。逐案结果：`{json.dumps(counts, ensure_ascii=False, sort_keys=True)}`。",
            "语义、时间、测量、证据与成本分别呈现；未知和不可比较维度不填零。",
        ],
        sections_en=[
            protocol_note_en,
            f"{len(rows)} pairs. Outcomes: `{json.dumps(counts, sort_keys=True)}`.",
            "Semantic, temporal, measurement, evidence, and cost dimensions are separate; unknown or incomparable values are never zero-filled.",
        ],
    )


def write_report_review_outputs(review: Any, output_dir: str | Path) -> tuple[Path, Path]:
    root = Path(output_dir)
    write_json(root / "report-review.json", review.model_dump(mode="json"))
    decision_zh = "满足双人独立评审与裁决条件。" if review.formal_conclusion_allowed else "未满足正式结论条件，仅作观察。"
    decision_en = "Independent dual review and adjudication requirements met." if review.formal_conclusion_allowed else "Formal conclusion requirements are not met; observation only."
    return write_bilingual_report(
        root,
        title_zh="报告专业性与遵从性盲评",
        title_en="Blind Report Professionalism and Compliance Review",
        sections_zh=[
            decision_zh,
            f"盲评报告 {len(review.blind_items)} 份，原始评审 {len(review.reviews)} 条，追加裁决 {len(review.adjudications)} 条。",
            "评分维度：完整性、证据、清晰度、局限、交付、双语、遵从性；不以文风或长度代替判断。",
        ],
        sections_en=[
            decision_en,
            f"{len(review.blind_items)} blind reports, {len(review.reviews)} original reviews, and {len(review.adjudications)} adjudications.",
            "Dimensions: completeness, evidence, clarity, limitations, delivery, bilingual completeness, and compliance; style and length are not proxies for quality.",
        ],
    )


__all__ = [
    "limitation", "status_text", "write_bilingual_report", "write_harness_outputs",
    "write_json", "write_jsonl", "write_quality_outputs", "write_report_review_outputs",
]
