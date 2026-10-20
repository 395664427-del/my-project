"""P6 报告生成：六章固定结构 + 降级记录 + 已知局限 + 双语（设计文档 §6.2）。

三条纪律：

1. **章节固定**：执行摘要 / 事件时间线 / 逐事件证据链 / 已知局限 / 参数与成本 / 人工复核建议
   ——顺序与标题不随实现者喜好变化（宪法 Principle V 要求"降级如实披露"有固定落点）。
2. **三元组准入**：`evidence` 不全的事件**不进正文**，只进"已知局限"（宪法 Principle I / SC-007）。
3. **措辞红线**：只出"初步线索 / 建议人工复核"，**不做责任认定**（宪法「产品红线」）。
   `check_redline()` 在渲染前扫描禁用表述，命中即报错——
   注意它必须能区分"不做责任认定"（免责声明，合法）与"认定责任为…"（越界，非法）：
   判定规则是**看该表述前是否被否定词限定**（不/无/未/非/免责）。
"""

from __future__ import annotations

import re
from datetime import datetime

from ..i18n import strings as i18n
from ..models.event import ConfirmationState, EventLabel
from ..models.report import REPORT_SECTIONS, Report
from .report_narrative import entity_text, event_narrative, scene_context

# 越界表述（正则）。命中后还要看是否被否定词限定，才判定是否违规。
_REDLINE_PATTERNS: tuple[str, ...] = (
    r"责任方是",
    r"负(全部|主要|次要|同等)?责任",
    r"全责|主责|次责",
    r"应(当)?赔偿|应予赔偿|赔偿责任",
    r"认定责任(为|是)",
    r"建议(追责|起诉|索赔)",
    r"已(成功)?避免(了)?事故",
    r"判定.*责任",
)
_NEGATION_MARKERS = ("不", "无", "未", "非", "免", "勿", "不得", "不构成", "不做")


class RedlineViolation(RuntimeError):
    """报告措辞越界——必须拦截，不允许生成。"""


def _cell(value: object) -> str:
    """Markdown 表格单元格转义：竖线与换行不能破坏表格。"""
    return str(value).replace("|", "\\|").replace("\n", " ").strip()


def check_redline(text: str) -> list[str]:
    """扫描越界表述；返回违规片段列表（空 = 通过）。"""
    violations: list[str] = []
    for pattern in _REDLINE_PATTERNS:
        for m in re.finditer(pattern, text):
            start = max(0, m.start() - 12)
            context = text[start : m.end()]
            if any(neg in context[: len(context) - len(m.group(0))] for neg in _NEGATION_MARKERS):
                continue  # 被否定词限定（例如"不做责任认定"）——合法
            snippet = text[max(0, m.start() - 20) : m.end() + 20].replace("\n", " ")
            violations.append(f"{pattern} → …{snippet}…")
    return violations


# ---------------------------------------------------------------------------
# 渲染
# ---------------------------------------------------------------------------
def render_markdown(report: Report, *, lang: str | None = None) -> str:
    """渲染 Markdown 报告。`lang` 覆盖 report.lang（双语同源，一次数据两种输出）。"""
    lang = lang or report.lang
    t = lambda key, **kw: i18n.t(key, lang, **kw)  # noqa: E731

    lines: list[str] = []
    zh = lang == "zh"

    # ---- 页眉 ----
    lines.append(f"# {t('report.title')}")
    lines.append("")
    lines.append(
        f"> {i18n.t('brand.name', 'zh')} · {i18n.t('brand.name', 'en')} — "
        f"{t('brand.slogan')}"
    )
    lines.append("")
    p = report.profile
    scene = scene_context(report, lang)
    lines.append(
        f"- {t('report.scenario_pack')}: `{report.scenario_pack}`  |  "
        f"{t('report.language')}: `{lang}`  |  "
        f"{t('report.model')}: `{', '.join(report.stats.models_used) or '—'}`"
    )
    lines.append(
        f"- {t('report.video')}: `{p.video_id}` — {p.n_frames} 帧 / {p.fps:g}fps / "
        f"{p.width}×{p.height} / {p.duration_s:.2f}s"
    )
    lines.append(f"- {t('report.analyzed_at')}: {report.generated_at or datetime.now().isoformat(timespec='seconds')}")
    lines.append("")
    lines.append(f"### {t('report.basic_info')}")
    lines.append("")
    lines.append(f"| {t('report.item')} | {t('report.value')} |")
    lines.append("|---|---|")
    for label, value in (
        (t("report.capture_time"), scene["capture_time"]),
        (t("report.location"), scene["location"]),
        (t("report.scene_type"), scene["scene_type"]),
        (t("report.camera_view"), scene["camera_view"]),
        (t("report.environment"), scene["environment"]),
    ):
        lines.append(f"| {_cell(label)} | {_cell(value)} |")
    lines.append("")
    if scene["scene_basis"]:
        lines.append(
            f"> {t('report.scene_basis', basis=scene['scene_basis'])}"
        )
        lines.append("")
    lines.append(f"_{t('report.source_note')}_")
    lines.append("")
    lines.append("---")
    lines.append("")

    # ---- 一、执行摘要 ----
    lines.append(f"## 一、{REPORT_SECTIONS[0][1 if zh else 2]}")
    lines.append("")
    events = report.reportable_events
    n_event = sum(1 for e in events if e.label is EventLabel.EVENT)
    n_near = sum(1 for e in events if e.label is EventLabel.NEAR_MISS)
    # 先给可读的综合判断，再给事件/险情计数；否则读者第一眼只看到“险情 × 2”，
    # 会把“测量未收口”误读成“只是险情、不是事故”（2026-10-20 用户反馈）。
    lines.append(f"- **{t('report.overall_judgement')}**: {scene['overall']}")
    scene_line = scene["scene_type"]
    if scene["scene_basis"]:
        scene_line = t("report.scene_basis_line", scene=scene_line, basis=scene["scene_basis"])
    lines.append(f"- **{t('report.scene_summary')}**: {scene_line}")
    lines.append(f"- **{t('report.location')}**: {scene['location']}")
    lines.append(f"- **{t('report.capture_time')}**: {scene['capture_time']}")
    lines.append(f"- **{t('report.environment')}**: {scene['environment']}")
    lines.append(f"- **{t('report.surroundings')}**: {scene['surroundings']}")
    if scene["has_conflict"]:
        lines.append(f"- ⚠️ {t('report.qualitative_conflict')}")
    lines.append(f"- **{t('summary.conclusion')}**: ", )
    if events:
        lines[-1] += t("summary.detected", n_event=n_event, n_near=n_near)
        lines.append(f"  {t('summary.count_note')}")
    else:
        lines[-1] += t("summary.none_detected")
    if events:
        confs = [e.confidence for e in events if e.confidence]
        avg = sum(confs) / len(confs) if confs else 0.0
        lines.append(f"- {t('summary.overall_confidence')}: {avg:.2f}")
        lines.append(f"- {t('summary.timeline_oneline')}: " + "；".join(
            f"{i18n.event_type_name(e.type.value, lang)} @{e.t_start:.1f}-{e.t_end:.1f}s"
            for e in events
        ))
    lines.append("")

    # ---- 二、事件时间线 ----
    lines.append(f"## 二、{REPORT_SECTIONS[1][1 if zh else 2]}")
    lines.append("")
    if events:
        lines.append(
            f"| {t('timeline.header')} | {t('timeline.type')} | {t('evidence.state')} "
            f"| {t('timeline.entities')} | {t('timeline.confidence')} |"
        )
        lines.append("|---|---|---|---|---|")
        for e in sorted(events, key=lambda x: x.t_start):
            ents = "; ".join(entity_text(x) for x in e.entities) or "—"
            lines.append(
                f"| {e.t_start:.1f}–{e.t_end:.1f}s | "
                f"{i18n.event_type_name(e.type.value, lang)} | "
                f"{i18n.state_name(e.state.value, lang)} | {ents} | {e.confidence:.2f} |"
            )
    else:
        lines.append(t("summary.none_detected"))
    lines.append("")

    # ---- 三、逐事件证据链 ----
    lines.append(f"## 三、{REPORT_SECTIONS[2][1 if zh else 2]}")
    lines.append("")
    for e in sorted(events, key=lambda x: x.t_start):
        narr = event_narrative(report, e, lang)
        lines.append(f"### {e.event_id} · {i18n.event_type_name(e.type.value, lang)} "
                     f"({e.t_start:.1f}–{e.t_end:.1f}s)")
        lines.append("")
        lines.append(f"**{t('report.time_location')}**")
        lines.append("")
        lines.append(f"- {t('report.event_time')}: **{e.t_start:.1f}–{e.t_end:.1f}s**")
        if e.t_contact_est is not None:
            lines.append(f"- 接触时刻估计 / Estimated contact: **{e.t_contact_est:.1f}s**")
        lines.append(f"- {t('report.location')}: {narr['location']}")
        lines.append(f"- {t('evidence.state')}: {i18n.state_name(e.state.value, lang)}"
                     f"  |  {t('timeline.confidence')}: {e.confidence:.2f}")
        for ent in e.entities:
            line = entity_text(ent)
            if line:
                lines.append(f"- {line}")
        lines.append("")
        lines.append(f"**{t('report.scene_description')}**")
        lines.append("")
        lines.append(f"- {t('report.continuous_view')}: {narr['continuous']}")
        lines.append(f"- {t('report.window_view')}: {narr['window']}")
        lines.append("")
        lines.append(f"**{t('report.surroundings')}**")
        lines.append("")
        lines.append(narr["surroundings"])
        lines.append("")
        lines.append(f"**{t('report.qualitative')}**")
        lines.append("")
        lines.append(narr["qualitative"])
        lines.append("")
        lines.append(f"**{t('report.quantitative')}**")
        lines.append("")
        lines.append(narr["quantitative"])
        lines.append("")
        if e.rationale:
            lines.append(f"**{t('report.raw_rationale')}**")
            lines.append("")
            lines.append(f"> {e.rationale}")
            lines.append("")
        lines.append(f"**{t('evidence.frames')}**")
        lines.append("")
        for f in e.evidence.frames[:6]:
            lines.append(f"- `{f}`")
        m = e.evidence.measurement
        lines.append("")
        lines.append(f"**{t('evidence.measurement')}**")
        lines.append("")
        if m is not None:
            lines.append(f"- {t('evidence.method')}: `{m.method}`  |  verdict: `{m.verdict.value}`")
            lines.append(f"- {t('evidence.impact')}: {m.impact_detected}  |  "
                         f"{t('evidence.gap_end')}: "
                         f"{'—' if m.gap_px_end is None else f'{m.gap_px_end:.1f}'}")
            if m.dx_series:
                lines.append(f"- dx_series: [{', '.join(f'{v:.1f}' for v in m.dx_series[:24])}"
                             f"{' …' if len(m.dx_series) > 24 else ''}]")
            if m.gap_series:
                lines.append(f"- gap_series: [{', '.join(f'{v:.1f}' for v in m.gap_series[:24])}"
                             f"{' …' if len(m.gap_series) > 24 else ''}]")
            if m.notes:
                lines.append(f"- {m.notes}")
        else:
            lines.append(f"- （{t('limitations.title')}: 定量测量缺失）")
        if e.evidence.model_quotes:
            lines.append("")
            lines.append(f"**{t('evidence.model_quotes')}**")
            lines.append("")
            for q in e.evidence.model_quotes:
                lines.append(f"> {q}")
        if e.contradictions:
            lines.append("")
            lines.append(f"**{t('evidence.contradictions')}**")
            lines.append("")
            for c in e.contradictions:
                lines.append(f"- {c}")
        if e.limitations:
            lines.append("")
            for lim in e.limitations:
                lines.append(f"- ⚠️ {lim}")
        lines.append("")

    # ---- 四、已知局限 ----
    lines.append(f"## 四、{REPORT_SECTIONS[3][1 if zh else 2]}")
    lines.append("")
    lims: list[str] = list(report.limitations)
    for e in report.non_reportable_events:
        lims.append(
            t("limitations.missing_evidence", event_id=e.event_id,
              missing=", ".join(e.evidence.missing_parts))
        )
    for e in report.suspected_events:
        if e.reportable:
            lims.append(t("limitations.suspected_pending", event_id=e.event_id))
    for stage in report.ledger.skipped_stages:
        lims.append(t("limitations.skipped_stage", stage=stage))
    for note in report.control.notes:
        lims.append(note)
    if lims:
        for lim in lims:
            lines.append(f"- {lim}")
    else:
        lines.append(f"- {t('limitations.none')}")
    lines.append("")
    # 对照窗与假阳率基线（宪法 Principle VI）——"未检出"可信度的依据
    lines.append(f"### {t('control.header')}")
    lines.append("")
    ctl = report.control
    lines.append(f"- {t('control.baseline')}: {ctl.false_positive_baseline:.2f} "
                 f"（{ctl.negative_control_count} 个阴性对照窗）")
    pc = ctl.positive_control_passed
    pc_text = (
        t("control.not_run") if pc is None
        else ("通过 / passed" if pc else "未通过 / failed")
    )
    lines.append(f"- {t('control.positive_control')}: {pc_text}")
    if ctl.positive_control_note:
        lines.append(f"- {ctl.positive_control_note}")
    lines.append("")

    # ---- 五、参数与成本 ----
    lines.append(f"## 五、{REPORT_SECTIONS[4][1 if zh else 2]}")
    lines.append("")
    plan = report.plan
    lines.append(f"- {t('cost.window_params')}: window={plan.window_s:g}s / stride={plan.stride_s:g}s "
                 f"/ fps={plan.fps} / width={plan.width}px")
    lines.append(f"- {t('cost.prompt_versions')}: "
                 f"{', '.join(f'`{v}`' for v in report.stats.prompt_versions_used) or '—'}")
    lines.append(f"- {t('cost.calls')}: {report.ledger.calls} / {report.ledger.call_budget}")
    lines.append(f"- {t('cost.input_tokens')}: {report.ledger.input_tokens} / {report.ledger.token_budget}")
    lines.append(f"- {t('cost.output_tokens')}: {report.ledger.output_tokens}")
    lines.append(f"- {t('cost.cache_hits')}: {report.ledger.cached_windows}")
    lines.append(f"- {t('cost.total_time')}: {report.stats.total_duration_s:.1f}s")
    lines.append("")
    lines.append(f"**{t('cost.degradations')}**")
    lines.append("")
    if report.ledger.degradations:
        for d in report.ledger.degradations:
            lines.append(f"- {d.describe_zh() if zh else d.describe_en()}")
    else:
        lines.append(f"- {t('cost.no_degradation')}")
    lines.append("")

    # ---- 六、人工复核建议 ----
    lines.append(f"## 六、{REPORT_SECTIONS[5][1 if zh else 2]}")
    lines.append("")
    if report.human_review_suggestions:
        for s in report.human_review_suggestions:
            lines.append(f"- {s}")
    else:
        lines.append(f"- {t('limitations.none')}")
    lines.append("")
    lines.append(f"> ⚠️ {t('review.disclaimer')}")
    lines.append("")

    text = "\n".join(lines)
    violations = check_redline(text)
    if violations:
        raise RedlineViolation(
            "报告措辞越界（宪法「产品红线」：只出初步线索/建议人工复核，不做责任认定）：\n"
            + "\n".join(f"  - {v}" for v in violations)
        )
    return text


def render_html(markdown_text: str, *, lang: str = "zh") -> str:
    """把 Markdown 报告包成零依赖的可读 HTML（M1 不引入 markdown 库，用最小转换）。"""
    import html as _html

    body_lines: list[str] = []
    in_table = False
    for raw in markdown_text.splitlines():
        line = raw.rstrip()
        if line.startswith("|"):
            if not in_table:
                body_lines.append("<table>")
                in_table = True
            cells = [c.strip() for c in line.strip("|").split("|")]
            if all(set(c) <= set("-: ") for c in cells):
                continue
            tag = "th" if body_lines[-1] == "<table>" else "td"
            body_lines.append(
                "<tr>" + "".join(f"<{tag}>{_html.escape(c)}</{tag}>" for c in cells) + "</tr>"
            )
            continue
        if in_table:
            body_lines.append("</table>")
            in_table = False
        if line.startswith("#### "):
            body_lines.append(f"<h4>{_html.escape(line[5:])}</h4>")
        elif line.startswith("### "):
            body_lines.append(f"<h3>{_html.escape(line[4:])}</h3>")
        elif line.startswith("## "):
            body_lines.append(f"<h2>{_html.escape(line[3:])}</h2>")
        elif line.startswith("# "):
            body_lines.append(f"<h1>{_html.escape(line[2:])}</h1>")
        elif line.startswith("> "):
            body_lines.append(f"<blockquote>{_html.escape(line[2:])}</blockquote>")
        elif line.startswith("- "):
            body_lines.append(f"<li>{_html.escape(line[2:])}</li>")
        elif line.strip() == "---":
            body_lines.append("<hr>")
        elif not line.strip():
            body_lines.append("")
        else:
            body_lines.append(f"<p>{_html.escape(line)}</p>")
    if in_table:
        body_lines.append("</table>")

    title = "视频异常事件分析报告" if lang == "zh" else "Video Anomaly Analysis Report"
    return f"""<!DOCTYPE html>
<html lang="{lang}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{_html.escape(title)} · 九问百目 Panoptes</title>
<style>
  :root {{ color-scheme: light; }}
  body {{ max-width: 920px; margin: 0 auto; padding: 32px 20px 80px;
         font: 15px/1.7 -apple-system, "PingFang SC", "Noto Sans SC", system-ui, sans-serif;
         color: #1f2328; background: #fff; }}
  h1 {{ font-size: 26px; border-bottom: 3px solid #c00000; padding-bottom: 10px; }}
  h2 {{ font-size: 20px; margin-top: 34px; color: #c00000; }}
  h3 {{ font-size: 16px; margin-top: 24px; }}
  h4 {{ font-size: 15px; margin: 18px 0 6px; }}
  table {{ border-collapse: collapse; width: 100%; margin: 12px 0; font-size: 14px; }}
  th, td {{ border: 1px solid #d8dce0; padding: 6px 10px; text-align: left; }}
  th {{ background: #f5f6f8; }}
  blockquote {{ margin: 8px 0; padding: 8px 14px; border-left: 3px solid #9aa0a6;
                background: #f7f8fa; color: #3a4046; }}
  li {{ margin: 3px 0; }}
  code {{ background: #f2f3f5; padding: 1px 5px; border-radius: 4px;
          font: 13px/1.4 ui-monospace, SFMono-Regular, Menlo, monospace; }}
  hr {{ border: none; border-top: 1px solid #e3e6ea; margin: 22px 0; }}
  .footer {{ margin-top: 48px; padding-top: 14px; border-top: 1px solid #e3e6ea;
             color: #6a7076; font-size: 13px; }}
</style>
</head>
<body>
{"".join(body_lines)}
<div class="footer">九问百目 · Jiuwen Panoptes — A hundred eyes on every frame.</div>
</body>
</html>
"""


def build_limitations(report: Report, *, lang: str | None = None) -> list[str]:
    """汇总"已知局限"（供 Report.limitations 使用）。"""
    lang = lang or report.lang
    out: list[str] = []
    for e in report.non_reportable_events:
        out.append(
            i18n.t(
                "limitations.missing_evidence",
                lang,
                event_id=e.event_id,
                missing=", ".join(e.evidence.missing_parts),
            )
        )
    for e in report.events:
        if e.state is ConfirmationState.SUSPECTED and e.reportable:
            out.append(i18n.t("limitations.suspected_pending", lang, event_id=e.event_id))
    return out
