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
from collections.abc import Iterable
from datetime import datetime
from json import JSONDecoder
from typing import Any

from ..evidence.memory import filter_withdrawn
from ..i18n import strings as i18n
from ..models.event import ConfirmationState, EventLabel, EventType
from ..models.evidence import MeasurementValidity
from ..models.report import REPORT_SECTIONS, Report
from .contact_status import contact_is_undetermined, report_category
from .report_narrative import (
    entity_text,
    event_narrative,
    explicit_conclusion,
    localized_text,
    scene_context,
)

# 越界表述（正则）。命中后还要看是否被否定词限定，才判定是否违规。
_REDLINE_PATTERNS: tuple[str, ...] = (
    r"责任方是",
    r"负(全部|主要|次要|同等)?责任",
    r"全责|主责|次责",
    r"应(当)?赔偿|应予赔偿|赔偿责任",
    r"认定责任(为|是)",
    r"建议(追责|起诉|索赔)",
    r"已(成功)?避免(了)?事故",
    # 只在"判定…责任(为/是/归属/方/在)"这种定性句式上命中。
    # 旧版 `判定.*责任` 会把「单方事故由轨迹运动学判定……接触部位与责任仍需人工复核」
    # 这类局限说明误判成越界（2026-11-02 长视频任务实测：15 起事件因此没有报告）。
    r"判定[^。；;\n]{0,20}?(责任|归责)(为|是|归属|方|在)",
)
_NEGATION_MARKERS = ("不", "无", "未", "非", "免", "勿", "不得", "不构成", "不做")


class RedlineViolation(RuntimeError):
    """报告措辞越界——必须拦截，不允许生成。"""


def _cell(value: object) -> str:
    """Markdown 表格单元格转义：竖线与换行不能破坏表格。"""
    return str(value).replace("|", "\\|").replace("\n", " ").strip()


def _section(index: int, zh: bool) -> str:
    """章节号：中文用"一、"，英文用"1. "——英文报告不能夹中文数字。"""
    return f"{'一二三四五六'[index]}、" if zh else f"{index + 1}. "


def _view_labels(event, t) -> tuple[str, str]:
    """hazard 事件的证据来自 L1 小模型 + VLM 复核，不能标成 P3/P2。"""
    method = event.evidence.measurement.method if event.evidence.measurement else ""
    if method == "smallmodel_track":
        return t("report.smallmodel_view"), t("report.vlm_view")
    return t("report.continuous_view"), t("report.window_view")


def _resolution_note(event, continuous: str, window: str, lang: str, t) -> str:
    """连续观察与精看/测量冲突时，明确写"以谁为准"，而不是让报告自相矛盾。

    2026-11-01 实测：42s 路口视频里 evt_001 标"已确认/0.95"，可它的连续观察原文写
    "未见接触"，同一份报告的 ROI 精看又说"追尾"，读者只会认为系统在胡说。
    规则：L4 测量给出零间隙（gap≈0）且精看判定接触时，连续低分辨率观察**不作数**，
    但必须把冲突写在报告里（诚实优先于好看）。
    """
    measurement = getattr(getattr(event, "evidence", None), "measurement", None)
    gap = getattr(measurement, "gap_px_min", None) if measurement is not None else None
    if gap is None or float(gap) > 1.0:
        return ""
    if not getattr(event, "t_contact_est", None):
        return ""
    neg = ("未接触", "无接触", "未见接触", "未发生接触", "未贴合", "间距稳定",
           "no contact", "did not touch", "no collision")
    if not any(word in (continuous or "") for word in neg):
        return ""
    return t("report.conflict_prefer_close")


def _event_name(event, lang: str) -> str:
    """优先用结论分类（如“道路交通事故 · 机动车—机动车碰撞（追尾）”），
    其次用场景包事件名（如“抛洒物/逆行”），最后退回核心类型名。

    为什么必须优先分类：hazard 场景把 `debris_spill`/`wrong_way` 映射到传输层
    `near_miss`；如果报告只显示“险情”，读者会丢掉真正的事件类别。
    """
    category = report_category(event, lang)
    if (category or "").strip():
        return category
    name = event.name_zh if lang == "zh" else event.name_en
    return name or i18n.event_type_name(event.type.value, lang)


def _entity_descs(event, lang: str) -> list[str]:
    """只要实体描述，不带 "目标:" 角色前缀——表格里的位置列要短。"""
    out: list[str] = []
    for entity in event.entities:
        text = entity_text(entity, lang)
        if not text:
            continue
        desc = text.split(": ", 1)[-1] if ": " in text else text
        if desc not in out:
            out.append(desc)
    return out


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
def _clock(seconds: float) -> str:
    """秒数 → mm:ss.ss；报告里的时间段一律用这个格式，避免 4.1 与 4.12 混读。"""
    total = max(0.0, float(seconds))
    minutes = int(total // 60)
    return f"{minutes:02d}:{total - minutes * 60:05.2f}"


def _window(t_start: float, t_end: float) -> str:
    return f"{_clock(t_start)}–{_clock(t_end)}"


def _confidence(value: object) -> str:
    try:
        return f"{float(value):.2f}"
    except (TypeError, ValueError):
        return "—"


def _perception_rows(event, report, lang: str, t) -> list[tuple[str, str]]:
    """场景/标定/测量有效性表格行。旧事件无 perception 时只显示 plan 的场景路由。"""
    rows: list[tuple[str, str]] = []
    scene = getattr(report.plan, "scene_profile", None)
    p = getattr(event, "perception", None)
    if p is not None:
        rows.append((
            t("perception.report_scene"),
            f"{i18n.camera_mode_name(p.camera_mode.value, lang)} / "
            f"{i18n.scene_type_name(p.scene_type.value, lang)}",
        ))
        rows.append((
            t("perception.calibration"),
            i18n.calibration_status_name(p.calibration_status.value, lang),
        ))
        rows.append((
            t("perception.report_validity"),
            i18n.validity_name(p.measurement_validity.value, lang),
        ))
        if p.invalid_reason is not None:
            rows.append((
                t("perception.invalidReason"),
                i18n.invalid_reason_name(p.invalid_reason.value, lang),
            ))
        if p.track_ids:
            rows.append((t("perception.report_tracks"), ", ".join(str(i) for i in p.track_ids)))
        if p.gap_min_m is not None:
            rows.append((t("perception.metric_gap"), f"{p.gap_min_m:.2f} m"))
        if p.gap_min_px is not None:
            rows.append((t("perception.pixel_gap"), f"{p.gap_min_px:.1f} px"))
        if p.ttc_min_s is not None:
            rows.append((t("perception.ttc"), f"{p.ttc_min_s:.2f} s"))
        if p.post_impact_cue:
            rows.append((
                t("perception.report_cues"),
                "、".join(i18n.post_impact_cue_name(c.value, lang) for c in p.post_impact_cue),
            ))
    elif scene is not None:
        rows.append((
            t("perception.report_scene"),
            f"{i18n.camera_mode_name(scene.camera_mode.value, lang)} / "
            f"{i18n.scene_type_name(scene.scene_type.value, lang)} "
            f"（{t('perception.no_metric') if not scene.calibration_status.value == 'valid' else ''}）".strip(),
        ))
    return rows


def _validity_text(event, lang: str) -> str:
    p = getattr(event, "perception", None)
    if p is None:
        return "—"
    text = i18n.validity_name(p.measurement_validity.value, lang)
    if p.invalid_reason is not None:
        text += f"（{i18n.invalid_reason_name(p.invalid_reason.value, lang)}）"
    return text


def _metrics_of(measurement, lang: str) -> dict:
    """结构化指标优先；旧产物回退到 notes 里的 `指标 {...}` / `metrics {...}`。"""
    if measurement is None:
        return {}
    stored = getattr(measurement, "metrics", None)
    if stored:
        return dict(stored)
    text = localized_text(getattr(measurement, "notes", "") or "", lang)
    for marker in ("指标 ", "metrics "):
        idx = text.find(marker)
        if idx < 0:
            continue
        raw = text[idx + len(marker):].lstrip()
        try:
            value, _ = JSONDecoder().raw_decode(raw)
        except ValueError:
            continue
        if isinstance(value, dict):
            return value
    return {}


def _trigger_of(measurement, lang: str) -> str:
    if measurement is None:
        return ""
    if getattr(measurement, "trigger", ""):
        return measurement.trigger
    text = localized_text(getattr(measurement, "notes", "") or "", lang)
    hit = re.search(r"(?:触发规则|trigger)\s*([A-Za-z0-9_+\-]+)", text)
    return hit.group(1) if hit else ""


def _engine_of(measurement, lang: str) -> str:
    if measurement is None:
        return ""
    if getattr(measurement, "engine", ""):
        return measurement.engine
    text = localized_text(getattr(measurement, "notes", "") or "", lang)
    hit = re.search(r"(?:小模型|Small model)\s*([A-Za-z0-9_+\-]+)", text)
    return hit.group(1) if hit else ""


def _metric_value(key: str, value: object) -> str:
    try:
        if key == "area_ratio":
            return f"{float(value) * 100:.2f}%"
        if key == "area_growth":
            return f"{float(value):.2f}×"
        if key in ("persist_s", "duration_s"):
            return f"{float(value):.2f}s"
        if key == "dy_px":
            return f"{float(value):.1f}px"
        if key == "frames":
            return str(int(value))
    except (TypeError, ValueError):
        pass
    return _cell(value)


def _metric_rows(measurement, lang: str, t) -> list[tuple[str, str, str]]:
    rows: list[tuple[str, str, str]] = []
    if measurement is not None:
        note = t("report.not_l4") if measurement.method == "smallmodel_track" else ""
        rows.append((t("report.metric_method"), f"`{measurement.method}`", note))
    trigger = _trigger_of(measurement, lang)
    if trigger:
        rows.append((t("report.metric_trigger"), f"`{trigger}`", ""))
    engine = _engine_of(measurement, lang)
    if engine and engine != (measurement.method if measurement else ""):
        rows.append((t("report.metric_engine"), f"`{engine}`", ""))

    metrics = _metrics_of(measurement, lang)
    handled = {
        "color_zh", "color_en", "type_zh", "type_en", "pos_zh", "pos_en",
        "label", "tracker", "frame_w", "frame_h",
        "persist_s", "duration_s", "frames", "area_ratio", "area_growth", "dy_px",
    }
    for key, label_key, note_key in (
        ("persist_s", "report.metric_persist", "report.metric_note_persist"),
        ("duration_s", "report.metric_duration", "report.metric_note_duration"),
        ("frames", "report.metric_track_frames", "report.metric_note_frames"),
        ("area_ratio", "report.metric_area_ratio", "report.metric_note_area_ratio"),
        ("area_growth", "report.metric_area_growth", "report.metric_note_area_growth"),
        ("dy_px", "report.metric_dy", "report.metric_note_dy"),
    ):
        if key in metrics:
            rows.append((t(label_key), _metric_value(key, metrics[key]), t(note_key)))
    for key, label_key in (
        ("color", "report.metric_color"),
        ("type", "report.metric_type"),
        ("pos", "report.metric_position"),
    ):
        value = metrics.get(f"{key}_{lang}") or metrics.get(f"{key}_en") or metrics.get(f"{key}_zh")
        if value not in (None, ""):
            rows.append((t(label_key), _cell(value), ""))
    if "label" in metrics:
        rows.append((t("report.metric_label"), f"`{metrics['label']}`", ""))
    if "tracker" in metrics:
        rows.append((t("report.metric_tracker"), _cell(metrics["tracker"]), ""))
    if "frame_w" in metrics and "frame_h" in metrics:
        rows.append((
            t("report.metric_frame_size"),
            f"{int(metrics['frame_w'])}×{int(metrics['frame_h'])}",
            "",
        ))
    for key, value in metrics.items():
        if key in handled:
            continue
        rows.append((_cell(key), _metric_value(key, value), ""))
    return rows


def _quote_meta(event) -> tuple[str, str]:
    """从模型原话末尾的 `（v-hazard@1.0, model）` 取提示词版本与模型名。"""
    for quote in event.evidence.model_quotes:
        hit = re.search(r"[（(]([^（）()]+)[）)]\s*$", quote)
        if not hit:
            continue
        parts = [part.strip() for part in hit.group(1).split(",") if part.strip()]
        if len(parts) >= 2:
            return parts[-2], parts[-1]
        if parts:
            return "", parts[-1]
    return "", ""


def _observation(event, lang: str) -> str:
    """事件的主观察描述：结构化字段 → 模型原话 → rationale 的连续过程段。"""
    stored = event.observation_zh if lang == "zh" else event.observation_en
    if stored.strip():
        return stored.strip()
    tag = f"[{lang}]"
    for quote in event.evidence.model_quotes:
        if quote.startswith(tag):
            text = re.sub(r"[（(][^（）()]*[）)]\s*$", "", quote[len(tag):].strip()).strip()
            if text:
                return text
    raw = localized_text(event.rationale or "", lang)
    for marker in ("连续过程：", "Continuous: "):
        if marker in raw:
            raw = raw.split(marker, 1)[1]
            break
    for marker in ("；测量结论：", "；测量结论:", "; Measurement:"):
        if marker in raw:
            raw = raw.split(marker, 1)[0]
    for marker in (" 周边：", " Surroundings:", " 可能来源：", " Possible source:"):
        if marker in raw:
            raw = raw.split(marker, 1)[0]
    return raw.strip("； ")


def _conclusion_line(event, lang: str) -> str:
    """事件的一句话结论：**测量已收口时以测量为准**，不让模型口供当结论。

    背景：模型（尤其低分辨率滑窗）可能整段描述成"正常通行"，而 L4 测量已明确
    间隙归零且有碰撞后证据。此时把模型原话放在"一句话结论"会让报告自相矛盾；
    模型描述仍完整保留在"场景描述/模型原话/冲突"里，不隐藏。
    """
    m = event.evidence.measurement
    if (
        m is not None
        and m.validity is MeasurementValidity.VALID
        and event.state is ConfirmationState.CONFIRMED
        and event.type in (EventType.COLLISION, EventType.NEAR_MISS)
    ):
        zh = lang == "zh"
        category = (
            event.category_zh if zh else event.category_en
        ) or _event_name(event, lang)
        parts = [category]
        if m.gap_px_min is not None:
            parts.append(
                f"{'最小间隙' if zh else 'min gap'} {m.gap_px_min:.1f}px"
            )
        if event.type is EventType.COLLISION and m.impact_detected:
            parts.append("冲击转折" if zh else "impact transition")
        if event.type is EventType.COLLISION and m.post_impact_cue:
            cues = "、".join(
                i18n.post_impact_cue_name(c.value, lang) for c in m.post_impact_cue
            )
            parts.append(f"{'碰撞后证据' if zh else 'post-impact cues'}：{cues}" if zh
                         else f"post-impact cues: {cues}")
        return "；".join(parts)
    return _observation(event, lang)


def _source(event, lang: str) -> str:
    stored = event.source_zh if lang == "zh" else event.source_en
    if stored.strip():
        return stored.strip()
    raw = localized_text(event.rationale or "", lang)
    for marker in ("可能来源：", "Possible source:"):
        if marker in raw:
            text = raw.split(marker, 1)[1]
            return re.split(r"[；;。]", text, maxsplit=1)[0].strip()
    return ""


def _severity_label(value: str, t) -> str:
    return {
        "high": t("report.severity_high"),
        "medium": t("report.severity_medium"),
        "low": t("report.severity_low"),
    }.get(str(value or "").lower(), str(value or "—"))


def _stage_label(stage: str, t) -> str:
    """成本表里的阶段名：把内部键换成可读名称，避免把 P3 阶段名误读成结论。"""
    return {
        "P3P4_parallel": t("cost.stage_p3p4"),
        "P5_render": t("cost.stage_p5render"),
        "P2_AGENT": t("cost.stage_p2agent"),
        "P0": t("cost.stage_p0"),
        "P1": t("cost.stage_p1"),
        "P2": t("cost.stage_p2"),
        "P3": t("cost.stage_p3"),
        "P4": t("cost.stage_p4"),
        "P5": t("cost.stage_p5"),
        "P6": t("cost.stage_p6"),
    }.get(stage, stage)


def _review_verdict_label(value: str, t) -> str:    return {
        "hazard": t("report.verdict_hazard"),
        "rejected": t("report.verdict_rejected"),
        "failed": t("report.verdict_failed"),
    }.get(str(value or "").lower(), str(value or "—"))


def _review_info(event, lang: str, t) -> dict[str, str]:
    measurement = event.evidence.measurement
    review = getattr(measurement, "review", None) if measurement else None
    if review and (review.model or review.prompt_version or review.verdict):
        confidence = review.confidence if review.confidence is not None else event.confidence
        return {
            "model": review.model or "—",
            "prompt": review.prompt_version or "—",
            "verdict": _review_verdict_label(review.verdict, t),
            "severity": _severity_label(review.severity, t),
            "confidence": _confidence(confidence),
            "latency": f"{review.latency_s:.2f}s" if review.latency_s is not None else "—",
            "tokens": (
                f"{review.input_tokens} / {review.output_tokens}"
                if review.input_tokens is not None and review.output_tokens is not None
                else "—"
            ),
            "reason": localized_text(review.reason, lang) or "—",
            "error": review.error,
        }
    prompt, model = _quote_meta(event)
    raw = localized_text(event.rationale or "", lang)
    reason = ""
    for marker in ("；窗口动态：", "窗口动态：", "; Review: ", "Review: "):
        if marker in raw:
            reason = raw.split(marker, 1)[1].strip("； ")
            break
    return {
        "model": model or "—",
        "prompt": prompt or "—",
        "verdict": _review_verdict_label("hazard" if event.reportable else "failed", t),
        "severity": _severity_label(event.severity.value, t),
        "confidence": _confidence(event.confidence),
        "latency": "—",
        "tokens": "—",
        "reason": reason or "—",
        "error": "",
    }


def _near_nature(event, t) -> str:
    """险情级性质：测量无效时不得写“未接触”（P0-4）。"""
    if contact_is_undetermined(event):
        return t("report.near_nature_undetermined")
    return t("report.near_nature")


def _nature(event, lang: str, t) -> str:
    measurement = event.evidence.measurement
    if measurement is not None and measurement.method == "smallmodel_track":
        return t("report.hazard_nature", name=_event_name(event, lang))
    if event.label is EventLabel.NEAR_MISS:
        return _near_nature(event, t)
    return t("report.event_nature_event")


def _evidence_level(event, lang: str, t) -> str:
    measurement = event.evidence.measurement
    if measurement is not None and measurement.method == "smallmodel_track":
        return t("report.evidence_level_hazard")
    if measurement is not None and measurement.is_decisive:
        return t("report.evidence_level_l4")
    return t("report.evidence_level_model")


def _risk_text(event, lang: str, t) -> str:
    measurement = event.evidence.measurement
    is_hazard = measurement is not None and measurement.method == "smallmodel_track"
    if not is_hazard:
        return t("report.risk_generic")
    name = f"{event.name_zh} {event.name_en}".lower()
    if "逆行" in name or "wrong" in name or "迎面" in name:
        return t("report.risk_wrong_way")
    return t("report.risk_hazard")


def _smallmodel_meta(report: Report, lang: str, t) -> tuple[str, str]:
    """从已知局限里的机位/亮度/帧数摘出小模型运行参数（没有就返回空）。"""
    text = "\n".join(localized_text(item, lang) for item in report.limitations)
    camera = ""
    hit = re.search(r"(?:机位判定|camera mode)\s*(fixed|dashcam)", text, re.I)
    if hit:
        camera = (
            t("report.camera_fixed")
            if hit.group(1).lower() == "fixed"
            else t("report.camera_dashcam_short")
        )
    parts: list[str] = []
    frames = re.search(r"(?:分析|analyzed|over)\s*(\d+)\s*(?:帧|frames)", text, re.I)
    if frames:
        parts.append(t("report.analysis_frames", n=int(frames.group(1))))
    brightness = re.search(r"(?:平均亮度|mean brightness)\s*(\d+(?:\.\d+)?)", text, re.I)
    if brightness:
        parts.append(t("report.mean_brightness", v=brightness.group(1)))
    sep = "；" if lang == "zh" else "; "
    return camera, sep.join(parts)


def project_current_report(
    report: Report,
    *,
    withdrawn_records: Iterable[Any],
) -> Report:
    """Project a new report without mutating the historical ``Report`` object.

    Current generation must pass the owner's withdrawal facts explicitly.  The
    default render path remains a byte-for-byte historical projection; it never
    silently rewrites yesterday's body.  Omitted current events leave a bilingual
    limitation and require reinvestigation rather than becoming "not detected".
    """
    events = filter_withdrawn(
        report.events, record_kind="event", withdrawn=withdrawn_records
    )
    removed = len(report.events) - len(events)
    if not removed:
        return report
    limitation = (
        f"[[zh]]有 {removed} 条事件因记忆撤回未进入本次报告；相关子问题需重新调查，"
        "历史报告只标记 stale，不改写正文。[[/zh]]"
        f"[[en]]{removed} event(s) were omitted from this current report because of "
        "memory withdrawal; dependent questions require reinvestigation. Historical "
        "reports are only marked stale and their bodies are not rewritten.[[/en]]"
    )
    return report.model_copy(update={
        "events": events,
        "limitations": [*report.limitations, limitation],
    })


def render_markdown(
    report: Report,
    *,
    lang: str | None = None,
    withdrawn_records: Iterable[Any] | None = None,
) -> str:
    """渲染六章 Markdown；当前读可显式排除撤回记忆，历史正文默认不变。"""
    withdrawn_count = 0
    if withdrawn_records is not None:
        before = len(report.events)
        report = project_current_report(report, withdrawn_records=withdrawn_records)
        withdrawn_count = before - len(report.events)
    lang = lang or report.lang
    t = lambda key, **kw: i18n.t(key, lang, **kw)  # noqa: E731
    zh = lang == "zh"
    sep = "；" if zh else "; "
    lines: list[str] = []

    # ---- 页眉与基本事实 ----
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
        f"- {t('report.video')}: `{p.video_id}` — "
        f"{p.duration_s:.2f}s / {p.fps:g}fps / {p.width}×{p.height}"
    )
    lines.append(
        f"- {t('report.analyzed_at')}: "
        f"{report.generated_at or datetime.now().isoformat(timespec='seconds')}"
    )
    lines.append("")

    camera_small, sm_params = _smallmodel_meta(report, lang, t)
    camera_value = scene["camera_view"]
    if camera_small:
        camera_value = t("report.camera_smallmodel", camera=camera_small)
    lines.append(f"### {t('report.basic_info')}")
    lines.append("")
    lines.append(f"| {t('report.item')} | {t('report.value')} |")
    lines.append("|---|---|")
    basic_rows = [
        (t("report.capture_time"), scene["capture_time"]),
        (t("report.location"), scene["location"]),
        (t("report.scene_type"), scene["scene_type"]),
        (t("report.camera_view"), camera_value),
        (t("report.environment"), scene["environment"]),
        (t("report.duration_params"), f"{p.duration_s:.2f}s / {p.fps:g}fps / {p.width}×{p.height}"),
    ]
    if sm_params or camera_small:
        basic_rows.append(
            (t("report.smallmodel_params"), sm_params or t("report.smallmodel_unknown"))
        )
    for label, value in basic_rows:
        lines.append(f"| {_cell(label)} | {_cell(value)} |")
    lines.append("")
    if scene["scene_basis"]:
        lines.append(f"> {t('report.scene_basis', basis=scene['scene_basis'])}")
        lines.append("")
    lines.append(t("report.source_note"))
    lines.append("")
    lines.append("---")
    lines.append("")

    events = report.reportable_events
    explicit = explicit_conclusion(report, lang)
    hazard_mode = any(
        e.evidence.measurement is not None
        and e.evidence.measurement.method == "smallmodel_track"
        for e in events
    )
    n_event = sum(1 for e in events if e.label is EventLabel.EVENT)
    n_near = sum(1 for e in events if e.label is EventLabel.NEAR_MISS)
    scene_line = scene["scene_type"]
    if scene["scene_basis"]:
        scene_line = t("report.scene_basis_line", scene=scene_line, basis=scene["scene_basis"])

    # ---- 一、执行摘要 ----
    lines.append(f"## {_section(0, zh)}{REPORT_SECTIONS[0][1 if zh else 2]}")
    lines.append("")
    if events:
        key_period = sep.join(
            f"{e.event_id} {_window(e.t_start, e.t_end)}" for e in events
        )
        locations: list[str] = []
        for e in events:
            for desc in _entity_descs(e, lang):
                if desc not in locations:
                    locations.append(desc)
        location_value = "、".join(locations) or scene["location"]
        if hazard_mode:
            evidence_level = t("report.evidence_level_hazard")
        elif any(
            e.type.value in ("collision", "scratch")
            and e.state is ConfirmationState.CONFIRMED
            for e in events
        ):
            evidence_level = t("report.evidence_level_l4")
        elif any(
            e.type.value in ("collision", "scratch")
            and e.state is not ConfirmationState.CONFIRMED
            for e in events
        ):
            evidence_level = t("report.evidence_level_collision_clue")
        elif any(
            e.evidence.measurement is not None and e.evidence.measurement.is_decisive
            for e in events
        ):
            evidence_level = t("report.evidence_level_l4")
        else:
            evidence_level = t("report.evidence_level_model")
        confidence_value = sep.join(
            f"{e.event_id} {_confidence(e.confidence)}" for e in events
        )
        # 有碰撞事件时，建议动作必须优先给碰撞复核，不能被排在前面的险情带偏。
        collision_events = [e for e in events if e.type.value in ("collision", "scratch")]
        first = collision_events[0] if collision_events else events[0]
        guidance = first.guidance_zh if zh else first.guidance_en
        action = guidance.strip() if guidance else t(
            "report.action_value", window=_window(first.t_start, first.t_end)
        )
    else:
        key_period = "—"
        location_value = scene["location"]
        evidence_level = t("report.evidence_level_model")
        confidence_value = "—"
        action = t("summary.none_detected")

    withdrawal_note = ""
    if withdrawn_count:
        withdrawal_note = (
            f"部分结果：已排除 {withdrawn_count} 条撤回记忆，相关子问题必须重新调查；"
            "不得据此宣称未检出。"
            if zh else
            f"Partial result: {withdrawn_count} withdrawn memor"
            f"{'y' if withdrawn_count == 1 else 'ies'} excluded; dependent questions "
            "must be reinvestigated. This is not a not-detected conclusion."
        )
        explicit = {
            **explicit,
            "headline": withdrawal_note,
            "state": "部分结果 / 需重新调查" if zh else "Partial / reinvestigation required",
            "not_detected": "—",
            "has_scope": False,
        }
        scene["overall"] = withdrawal_note
        action = withdrawal_note

    lines.append(f"**{t('report.glance')}**")
    lines.append("")
    lines.append(
        f"> **{t('report.explicit_conclusion')}{'：' if zh else ': '}{explicit['headline']}**"
    )
    lines.append("")
    lines.append(f"| {t('report.item')} | {t('report.value')} |")
    lines.append("|---|---|")
    rows = [
        (t("report.verdict"), explicit["headline"]),
        (t("report.judgement_state"), explicit["state"]),
    ]
    if events:
        has_contact = any(
            e.type.value in ("collision", "scratch")
            or "疑似" in (e.category_zh if zh else e.category_en)
            for e in events
        )
        rows.append((
            t("report.consequence"),
            t("report.consequence_unknown" if has_contact else "report.consequence_none"),
        ))
        rows.append((t("report.classification_basis"), t("report.classification_basis_value")))
    if explicit["has_scope"]:
        rows.append((t("report.checked_scope"), explicit["scope"] or "—"))
        rows.append((t("report.not_detected"), explicit["not_detected"] or "—"))
    rows.extend([
        (t("report.key_period"), key_period),
        (t("report.onscreen_location"), location_value),
        (t("report.evidence_level"), evidence_level),
        (t("timeline.confidence"), confidence_value),
        (t("report.event_counts"), f"{n_event} / {n_near}"),
        (t("report.recommended_action"), action),
    ])
    for label, value in rows:
        lines.append(f"| {_cell(label)} | {_cell(value)} |")
    lines.append("")
    lines.append(f"- **{t('report.overall_judgement')}**: {scene['overall']}")
    lines.append(f"- **{t('report.scene_summary')}**: {scene_line}")
    lines.append(f"- **{t('report.surroundings')}**: {scene['surroundings']}")
    if events:
        count_line = t("summary.detected", n_event=n_event, n_near=n_near)
        count_note = t("summary.count_note_hazard" if hazard_mode else "summary.count_note")
        lines.append(f"- **{t('summary.conclusion')}**: {count_line} {count_note}")
        lines.append("")
        lines.append(f"**{t('report.one_line')}**")
        lines.append("")
        for e in events:
            obs = _conclusion_line(e, lang)
            punct = "（" if zh else " ("
            close = "）" if zh else ")"
            lines.append(
                f"- **{e.event_id}**: {obs}{punct}{_window(e.t_start, e.t_end)}，"
                f"{t('timeline.confidence')} {_confidence(e.confidence)}，"
                f"{i18n.state_name(e.state.value, lang)}{close}"
                if zh else
                f"- **{e.event_id}**: {obs}{punct}{_window(e.t_start, e.t_end)}, "
                f"{t('timeline.confidence')} {_confidence(e.confidence)}, "
                f"{i18n.state_name(e.state.value, lang)}{close}"
            )
    else:
        lines.append(
            f"- **{t('summary.conclusion')}**: {withdrawal_note or t('summary.none_detected')}"
        )
    lines.append("")

    # ---- 二、事件时间线 ----
    lines.append(f"## {_section(1, zh)}{REPORT_SECTIONS[1][1 if zh else 2]}")
    lines.append("")
    if events:
        lines.append(
            f"| # | {t('timeline.header')} | {t('timeline.type')} | "
            f"{t('report.onscreen_location')} | {t('report.event_nature')} | "
            f"{t('evidence.state')} / {t('timeline.confidence')} | "
            f"{t('perception.report_validity')} |"
        )
        lines.append("|---|---|---|---|---|---|---|")
        for e in sorted(events, key=lambda x: x.t_start):
            ents = "; ".join(_entity_descs(e, lang)) or "—"
            lines.append(
                f"| {e.event_id} | {_window(e.t_start, e.t_end)} | "
                f"{_cell(_event_name(e, lang))} | {_cell(ents)} | "
                f"{_cell(_nature(e, lang, t))} | "
                f"{i18n.state_name(e.state.value, lang)} / {_confidence(e.confidence)} | "
                f"{_cell(_validity_text(e, lang))} |"
            )
    else:
        lines.append(withdrawal_note or t("summary.none_detected"))
    lines.append("")

    # ---- 三、逐事件证据链 ----
    lines.append(f"## {_section(2, zh)}{REPORT_SECTIONS[2][1 if zh else 2]}")
    lines.append("")
    for e in sorted(events, key=lambda x: x.t_start):
        narr = event_narrative(report, e, lang)
        observation = _observation(e, lang)
        source = _source(e, lang)
        review = _review_info(e, lang, t)
        measurement = e.evidence.measurement
        is_hazard = measurement is not None and measurement.method == "smallmodel_track"
        view_a, view_b = _view_labels(e, t)
        surroundings = (
            (e.surroundings_zh if zh else e.surroundings_en).strip()
            or narr["surroundings"]
        )

        lines.append(
            f"### {e.event_id} · {_event_name(e, lang)} "
            f"({_window(e.t_start, e.t_end)})"
        )
        lines.append("")
        lines.append(f"**{t('report.one_line')}**")
        lines.append("")
        lines.append(_conclusion_line(e, lang))
        lines.append("")
        lines.append(f"**{t('report.time_location')}**")
        lines.append("")
        lines.append(f"- {t('report.event_time')}: **{_window(e.t_start, e.t_end)}**")
        if e.t_contact_est is not None:
            lines.append(f"- {t('report.event_time')} (contact): **{_clock(e.t_contact_est)}**")
        lines.append(f"- {t('report.location')}: {narr['location']}")
        lines.append(
            f"- {t('evidence.state')}: {i18n.state_name(e.state.value, lang)}"
            f"  |  {t('timeline.confidence')}: {_confidence(e.confidence)}"
        )
        lines.append("")
        lines.append(f"**{t('report.scene_description')}**")
        lines.append("")
        lines.append(f"- {view_a}: {observation or narr['continuous']}")
        lines.append(f"- {view_b}: {narr['window']}")
        conflict = _resolution_note(e, observation or narr["continuous"],
                                    narr["window"], lang, t)
        if conflict:
            lines.append(f"- {conflict}")
        lines.append("")
        lines.append(f"**{t('report.surroundings')}**")
        lines.append("")
        lines.append(surroundings)
        lines.append("")

        perception_rows = _perception_rows(e, report, lang, t)
        if perception_rows:
            lines.append(f"**{t('perception.report_scene')} / {t('perception.report_validity')}**")
            lines.append("")
            lines.append(f"| {t('report.item')} | {t('report.value')} |")
            lines.append("|---|---|")
            for label, value in perception_rows:
                lines.append(f"| {_cell(label)} | {_cell(value)} |")
            lines.append("")
            p = getattr(e, "perception", None)
            if p is not None and p.measurement_validity.value == "invalid":
                reason = (
                    i18n.invalid_reason_name(p.invalid_reason.value, lang)
                    if p.invalid_reason else "—"
                )
                lines.append(
                    f"> ⚠️ **{t('perception.measurement_invalid')}** — "
                    f"{t('perception.measurement_invalid_hint', reason=reason)}"
                )
                lines.append("")

        lines.append(f"**{t('evidence.frames')}**")
        lines.append("")
        for frame in e.evidence.frames[:6]:
            name = frame.rsplit("/", 1)[-1]
            stamp = re.search(r"f_(\d+)_(\d+)s", name)
            alt = (
                f"t={int(stamp.group(1))}.{stamp.group(2)}s"
                if stamp
                else t("evidence.frames")
            )
            if frame.startswith("frames/") and name == frame[len("frames/"):]:
                lines.append(f"![{alt}](frames/{name})")
            else:
                lines.append(f"- `{frame}`")
        lines.append("")

        # 证据链：谁在什么阶段做了什么
        lines.append(f"**{t('report.evidence_chain')}**")
        lines.append("")
        lines.append(f"| {t('report.stage')} | {t('report.result')} | {t('report.basis')} |")
        lines.append("|---|---|---|")
        if is_hazard:
            metric_values = _metrics_of(measurement, lang)
            track_frames = metric_values.get("frames")
            persist = metric_values.get("persist_s") or metric_values.get("duration_s")
            trigger = _trigger_of(measurement, lang) or "—"
            basis_parts: list[str] = []
            if track_frames not in (None, ""):
                basis_parts.append(f"{track_frames} {t('report.frames')}")
            if isinstance(persist, (int, float)):
                basis_parts.append(f"{float(persist):.2f}s")
            lines.append(
                f"| {t('report.stage_smallmodel')} | "
                f"{t('report.smallmodel_result', trigger=trigger, conf=_confidence(measurement.confidence))} | "
                f"{' / '.join(basis_parts) or '—'} |"
            )
            lines.append(
                f"| {t('report.stage_review')} | "
                f"{t('report.review_summary', verdict=review['verdict'], severity=review['severity'], conf=review['confidence'])} | "
                f"{_cell(review['model'])} / {_cell(review['prompt'])} / "
                f"{_cell(review['latency'])} / {_cell(review['tokens'])} |"
            )
        elif measurement is not None:
            gap = "—" if measurement.gap_px_end is None else f"{measurement.gap_px_end:.1f}px"
            gap_min = (
                "—" if measurement.gap_px_min is None
                else f"{measurement.gap_px_min:.1f}px"
            )
            impact = t("report.yes" if measurement.impact_detected else "report.no")
            lines.append(
                f"| {t('report.stage_measure')} | "
                f"`{measurement.verdict.value}`；{t('evidence.impact')}: {impact}；"
                f"{t('evidence.gap_min')}: {gap_min}；"
                f"{t('evidence.gap_end')}: {gap} | `{measurement.method}` |"
            )
        else:
            lines.append(f"| {t('report.stage_measure')} | {t('report.quant_none')} | — |")
        evidence_middle = (
            t("report.evidence_track") if is_hazard else t("evidence.measurement")
        )
        lines.append(
            f"| {t('report.stage_evidence')} | "
            f"{len(e.evidence.frames)} {t('report.frames')} + "
            f"{evidence_middle} + {t('evidence.model_quotes')} | "
            f"{_evidence_level(e, lang, t)} |"
        )
        lines.append("")

        # 定性分析
        lines.append(f"**{t('report.qualitative')}**")
        lines.append("")
        lines.append(f"| {t('report.item')} | {t('report.value')} |")
        lines.append("|---|---|")
        for label, value in (
            (t("report.observation"), observation or narr["continuous"]),
            (t("report.possible_source"), source or t("report.source_unknown")),
            (t("report.surroundings"), surroundings),
            (t("report.review_reason"), review["reason"] if is_hazard else narr["window"]),
            (t("report.event_nature"), _nature(e, lang, t)),
            (
                t("report.risk_assessment"),
                _risk_text(e, lang, t),
            ),
        ):
            lines.append(f"| {_cell(label)} | {_cell(value)} |")
        lines.append("")

        # 定量分析
        lines.append(f"**{t('report.quantitative')}**")
        lines.append("")
        lines.append(
            f"| {t('report.indicator')} | {t('report.metric_value')} | {t('report.note')} |"
        )
        lines.append("|---|---|---|")
        quant_rows = _metric_rows(measurement, lang, t)
        if (
            measurement is not None
            and not is_hazard
            and not any(getattr(x, "bbox_track", []) for x in e.entities)
        ):
            quant_rows.append((
                t("report.metric_measure_targets"),
                t("report.metric_measure_targets_unbound"),
                "",
            ))
        if is_hazard:
            quant_rows.append((
                t("report.metric_candidate_conf"),
                _confidence(measurement.confidence),
                t("report.stage_smallmodel"),
            ))
            quant_rows.append((
                t("report.metric_review_conf"),
                review["confidence"],
                t("report.stage_review"),
            ))
            quant_rows.append((
                t("report.metric_verdict"),
                f"`{measurement.verdict.value}`",
                _near_nature(e, t),
            ))
        elif measurement is not None:
            quant_rows.append((
                t("report.metric_verdict"),
                f"`{measurement.verdict.value}`",
                "",
            ))
            if measurement.gap_series:
                quant_rows.append((
                    t("report.metric_gap_min"),
                    f"{min(measurement.gap_series):.1f}px",
                    "",
                ))
                quant_rows.append((
                    t("report.metric_gap_max"),
                    f"{max(measurement.gap_series):.1f}px",
                    "",
                ))
            quant_rows.append((
                t("report.metric_measure_conf"),
                _confidence(measurement.confidence),
                "",
            ))
        else:
            quant_rows.append((t("report.metric_verdict"), t("report.quant_none"), ""))
        quant_rows.append((
            t("report.metric_state"),
            i18n.state_name(e.state.value, lang),
            _evidence_level(e, lang, t),
        ))
        for label, value, note in quant_rows:
            lines.append(f"| {_cell(label)} | {_cell(value)} | {_cell(note)} |")
        lines.append("")

        # 大模型复核表（hazard）
        if is_hazard:
            lines.append(f"**{t('report.review_table')}**")
            lines.append("")
            lines.append(f"| {t('report.item')} | {t('report.value')} |")
            lines.append("|---|---|")
            for label, value in (
                (t("report.review_model"), review["model"]),
                (t("report.prompt_version"), review["prompt"]),
                (t("report.review_verdict"), review["verdict"]),
                (
                    t("report.review_type"),
                    f"{_event_name(e, lang)} / {review['severity']}",
                ),
                (t("report.metric_review_conf"), review["confidence"]),
                (t("report.review_latency"), review["latency"]),
                (t("report.review_tokens"), review["tokens"]),
                (t("report.review_reason"), review["reason"]),
            ):
                lines.append(f"| {_cell(label)} | {_cell(value)} |")
            lines.append("")

        # 原始判定理由：hazard 的复核理由已进复核表，正文不再重复整段原始长文
        if e.rationale and not is_hazard:
            lines.append(f"**{t('report.raw_rationale')}**")
            lines.append("")
            raw = localized_text(e.rationale, lang)
            if is_hazard:
                # 定量指标已经在表格里；原始理由不再重复整段 JSON。
                raw = re.sub(
                    r"[；;]\s*(?:测量结论|Measurement)\s*[:：].*?"
                    r"(?=[；;]\s*(?:窗口动态|Review)\s*[:：]|$)",
                    "",
                    raw,
                    flags=re.S,
                )
            if not zh:
                raw = (
                    raw.replace("连续过程：", "Continuous: ")
                    .replace("；测量结论：", "; Measurement: ")
                    .replace("；窗口动态：", "; Review: ")
                )
            lines.append(f"> {raw.strip('； ')}")
            lines.append("")

        # 模型原话
        if e.evidence.model_quotes:
            lines.append(f"**{t('evidence.model_quotes')}**")
            lines.append("")
            for quote in e.evidence.model_quotes:
                if quote.startswith("[zh]") and lang != "zh":
                    continue
                if quote.startswith("[en]") and zh:
                    continue
                quote = quote[4:].lstrip() if quote.startswith(("[zh]", "[en]")) else quote
                lines.append(f"> {quote}")
            lines.append("")

        if e.contradictions:
            lines.append(f"**{t('evidence.contradictions')}**")
            lines.append("")
            for item in e.contradictions:
                lines.append(f"- {localized_text(item, lang)}")
            lines.append("")
        if e.limitations:
            for item in e.limitations:
                lines.append(f"- ⚠️ {localized_text(item, lang)}")
            lines.append("")

    # ---- 四、已知局限 ----
    lines.append(f"## {_section(3, zh)}{REPORT_SECTIONS[3][1 if zh else 2]}")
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
    for e in report.events:
        p = getattr(e, "perception", None)
        if p is not None and p.measurement_validity.value == "invalid":
            reason = (
                i18n.invalid_reason_name(p.invalid_reason.value, lang)
                if p.invalid_reason else "—"
            )
            lims.append(
                f"{e.event_id}: "
                + t("perception.measurement_invalid_hint", reason=reason)
            )
    for stage in report.ledger.skipped_stages:
        lims.append(t("limitations.skipped_stage", stage=stage))
    for note in report.control.notes:
        lims.append(localized_text(note, lang))
    if lims:
        seen: set[str] = set()
        for lim in lims:
            text = localized_text(lim, lang)
            if text in seen:
                continue
            seen.add(text)
            lines.append(f"- {text}")
    else:
        lines.append(f"- {t('limitations.none')}")
    lines.append("")
    lines.append(f"### {t('control.header')}")
    lines.append("")
    ctl = report.control
    lines.append(
        f"- {t('control.baseline')}: {ctl.false_positive_baseline:.2f} "
        f"{t('control.negative_count', n=ctl.negative_control_count)}"
    )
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
    lines.append(f"## {_section(4, zh)}{REPORT_SECTIONS[4][1 if zh else 2]}")
    lines.append("")
    plan = report.plan
    lines.append(f"| {t('report.item')} | {t('report.value')} |")
    lines.append("|---|---|")
    scene = getattr(plan, "scene_profile", None)
    scene_row = (
        f"{i18n.camera_mode_name(scene.camera_mode.value, lang)} / "
        f"{i18n.scene_type_name(scene.scene_type.value, lang)} / "
        f"{i18n.calibration_status_name(scene.calibration_status.value, lang)}"
        if scene is not None else t("perception.scene_undefined")
    )
    for label, value in (
        (t("perception.report_scene"), scene_row),
        (t("cost.window_params"), f"window={plan.window_s:g}s / stride={plan.stride_s:g}s / fps={plan.fps} / width={plan.width}px"),
        (t("cost.prompt_versions"), ", ".join(f"`{v}`" for v in report.stats.prompt_versions_used) or "—"),
        (t("cost.calls"), f"{report.ledger.calls} / {report.ledger.call_budget}"),
        (t("cost.input_tokens"), f"{report.ledger.input_tokens} / {report.ledger.token_budget}"),
        (t("cost.output_tokens"), str(report.ledger.output_tokens)),
        (t("cost.cache_hits"), str(report.ledger.cached_windows)),
    ):
        lines.append(f"| {_cell(label)} | {_cell(value)} |")
    if report.stats.end_to_end_s is not None:
        lines.append(
            f"| {_cell(t('cost.end_to_end'))} | {report.stats.end_to_end_s:.1f}s |"
        )
        lines.append(
            f"| {_cell(t('cost.stage_sum'))} | {report.stats.total_duration_s:.1f}s |"
        )
        lines.append("")
        lines.append(f"> {t('cost.timing_note')}")
    else:
        lines.append(
            f"| {_cell(t('cost.total_time'))} | {report.stats.total_duration_s:.1f}s |"
        )
    if report.stats.stage_durations_s:
        lines.append("")
        lines.append(f"**{t('cost.stage_table')}**")
        lines.append("")
        lines.append(f"| {t('cost.stage')} | {t('cost.seconds')} |")
        lines.append("|---|---|")
        legacy_gap = (
            report.stats.end_to_end_s is not None
            and report.stats.end_to_end_s - report.stats.total_duration_s > 0.2
        )
        for stage, seconds in report.stats.stage_durations_s.items():
            value = (
                t("cost.not_measured")
                if stage == "P6" and float(seconds) < 0.01 and legacy_gap
                else f"{float(seconds):.2f}s"
            )
            lines.append(f"| {_cell(_stage_label(stage, t))} | {value} |")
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
    lines.append(f"## {_section(5, zh)}{REPORT_SECTIONS[5][1 if zh else 2]}")
    lines.append("")
    lines.append(
        f"| {t('report.review_priority')} | {t('report.review_window')} | "
        f"{t('report.review_event')} | {t('report.review_check')} |"
    )
    lines.append("|---|---|---|---|")
    for e in sorted(events, key=lambda x: x.t_start):
        lines.append(
            f"| {t('report.review_high')} | {_window(e.t_start, e.t_end)} | "
            f"{e.event_id} · {_cell(_event_name(e, lang))} | "
            f"{t('report.review_check_event') if hazard_mode else t('report.review_check_generic')} |"
        )
    if events:
        lines.append(
            f"| {t('report.review_routine')} | {t('report.review_full_clip')} | — | "
            f"{t('report.review_check_generic')} |"
        )
    else:
        lines.append(
            f"| {t('report.review_routine')} | {t('report.review_full_clip')} | — | "
            f"{t('report.review_no_events')} |"
        )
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

    def _inline(text: str) -> str:
        escaped = _html.escape(text)
        return re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", escaped)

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
                "<tr>" + "".join(f"<{tag}>{_inline(c)}</{tag}>" for c in cells) + "</tr>"
            )
            continue
        if in_table:
            body_lines.append("</table>")
            in_table = False
        img = re.match(r"^!\[([^\]]*)\]\(([^)]+)\)$", line)
        if img:
            alt, src = img.group(1), img.group(2)
            if re.fullmatch(r"[A-Za-z0-9._/-]+", src):
                body_lines.append(
                    f'<figure><img src="{_html.escape(src)}" alt="{_html.escape(alt)}">'
                    f"<figcaption>{_html.escape(alt)}</figcaption></figure>"
                )
            else:
                body_lines.append(f"<p>{_html.escape(line)}</p>")
            continue
        if line.startswith("#### "):
            body_lines.append(f"<h4>{_html.escape(line[5:])}</h4>")
        elif line.startswith("### "):
            body_lines.append(f"<h3>{_html.escape(line[4:])}</h3>")
        elif line.startswith("## "):
            body_lines.append(f"<h2>{_html.escape(line[3:])}</h2>")
        elif line.startswith("# "):
            body_lines.append(f"<h1>{_html.escape(line[2:])}</h1>")
        elif line.startswith("> "):
            inner = line[2:]
            is_conclusion = inner.startswith("**明确结论") or inner.startswith("**Explicit conclusion")
            cls = ' class="conclusion"' if is_conclusion else ""
            body_lines.append(f"<blockquote{cls}>{_inline(inner)}</blockquote>")
        elif line.startswith("- "):
            body_lines.append(f"<li>{_inline(line[2:])}</li>")
        elif line.strip() == "---":
            body_lines.append("<hr>")
        elif not line.strip():
            body_lines.append("")
        else:
            body_lines.append(f"<p>{_inline(line)}</p>")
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
  blockquote.conclusion {{ margin: 12px 0; padding: 14px 16px; border-left: 5px solid #c00000;
                background: #fff4f4; color: #b00020; font-size: 16px; font-weight: 800; }}
  li {{ margin: 3px 0; }}
  figure {{ display: inline-block; width: 48%; margin: 8px 1% 8px 0; vertical-align: top; }}
  figure img {{ width: 100%; border: 1px solid #d8dce0; border-radius: 6px; }}
  figcaption {{ margin-top: 4px; color: #6a7076; font-size: 12px; text-align: center; }}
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
