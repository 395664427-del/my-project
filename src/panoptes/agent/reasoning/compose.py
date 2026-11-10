"""深推理回答契约（012 FR-005–007；research D6/D8）。

每个回答固定三段：**结论 → 证据引用 → 覆盖声明**。没有证据的句子不进结论；
覆盖不足时不得出现“没有发生”。这里不产生新判断——它把已经取证的结果组织成
用户能核对、能点回帧的文本。

三种降级路径都有独立模板：
- 解读不可用：只列观察，明说“未作事件判定”；
- 证据不足：给“无法确定”和缺口；
- 预设被否定：给反证与覆盖证明（覆盖不足不会走到这里）。
"""

from __future__ import annotations

from ...evidence.models import Observation
from ..composer import compose_answer
from . import coverage as coverage_mod
from .assess import AssessResult
from .citations import frame_accessible
from .models import Termination, localized as loc
from .ports import Interpretation


def _obs_summary(observations: list[Observation], lang: str) -> tuple[str, str]:
    texts_zh: list[str] = []
    texts_en: list[str] = []
    for obs in observations:
        summary = obs.content.summary
        if summary.zh and summary.zh not in texts_zh:
            texts_zh.append(summary.zh)
        if summary.en and summary.en not in texts_en:
            texts_en.append(summary.en)
    zh = "；".join(item[:500] for item in texts_zh[:6])
    en = "; ".join(item[:500] for item in texts_en[:6])
    return zh, en


def _citations(observations: list[Observation]) -> list[dict]:
    out: list[dict] = []
    for index, obs in enumerate(observations, 1):
        frame = obs.evidence_ref.frame_path if obs.evidence_ref else ""
        out.append({
            "citation_id": f"cit_{index}",
            "observation_id": obs.observation_id,
            "accessible": frame_accessible(frame),
            "locator": {
                "time": obs.time.start_s,
                "time_end": obs.time.end_s,
                "frame_path": frame,
            },
        })
    return out


def _time_line(interpretation: Interpretation, lang: str) -> str:
    if interpretation.time_s is None:
        return ""
    t = float(interpretation.time_s)
    minutes, seconds = divmod(max(0.0, t), 60.0)
    clock = f"{int(minutes)}:{seconds:05.2f}"
    error = interpretation.time_error_s
    if lang == "en":
        return f"Time: {clock}" + (f" (±{float(error):.2f} s)" if error else "")
    return f"时刻：{clock}" + (f"（±{float(error):.2f} 秒）" if error else "")


def _count_line(interpretation: Interpretation, lang: str,
                detail: dict | None = None) -> str:
    if interpretation.count_value is None and interpretation.count_range is None:
        return ""
    if interpretation.count_range and interpretation.count_value is None:
        left, right = interpretation.count_range
        return (f"数量范围：{left}–{right}（遮挡/歧义存在）" if lang != "en"
                else f"Count range: {left}-{right} (occlusion/ambiguity present)")
    unit = (interpretation.count_unit_en if lang == "en"
            else interpretation.count_unit_zh) or ""
    line = (f"确认 {interpretation.count_value} {unit}".strip() if lang != "en"
            else f"Confirmed {interpretation.count_value} {unit}".strip())
    if detail:
        method = str(detail.get("method") or "")
        occlusions = int(detail.get("occlusions") or 0)
        if lang != "en":
            line += f"；方法：{method or '未声明'}；遮挡：{occlusions}"
        else:
            line += (f"; method: {method or 'not stated'}; "
                     f"occlusions: {occlusions}")
    return line


def _chain_line(interpretation: Interpretation, lang: str) -> str:
    nodes = interpretation.chain or []
    if not nodes:
        return ""
    parts: list[str] = []
    for node in nodes:
        t = node.get("t_s")
        label = node.get("label_en") if lang == "en" else node.get("label_zh")
        kind = node.get("kind")
        marker = ("observed" if lang == "en" else "观察到") if kind == "observed" \
            else ("inferred" if lang == "en" else "推断")
        clock = "—"
        if t is not None:
            minutes, seconds = divmod(max(0.0, float(t)), 60.0)
            clock = f"{int(minutes)}:{seconds:05.2f}"
        parts.append(f"{clock} {label}（{marker}）" if lang != "en"
                     else f"{clock} {label} ({marker})")
    return ("事件链：" if lang != "en" else "Event chain: ") + " → ".join(parts)


def fully_watched(coverage_report: dict) -> bool:
    """整段都细看过（无未看、无仅索引）；只有这种覆盖才能支持否定。"""
    scanned = coverage_report.get("scanned_ranges") or []
    if coverage_report.get("unscanned_ranges"):
        return False
    return not any(str(item.get("mode")) == "index_only" for item in scanned)


def compose(*, level: str, question: str, question_type: str,
            interpretation: Interpretation | None, assessment: AssessResult,
            coverage_report: dict, observations: list[Observation],
            termination: Termination | None = None, degradation_codes: list[str] | None = None,
            lang: str = "zh", engine: str = "reasoning",
            followup: bool = False, count_detail: dict | None = None,
            repeat_correction: bool = False) -> dict:
    """组织回答；`coverage_report.scope` 必须已经由调用方限定到本次视频。"""
    statements = coverage_mod.statement(coverage_report, "en" if lang == "en" else "zh")
    limits: list[str] = []
    zh_parts: list[str] = []
    en_parts: list[str] = []

    insufficient = (not assessment.sufficient) or (
        interpretation is not None and interpretation.ok
        and interpretation.premise_status == "unknown"
        and not interpretation.answer_zh and not interpretation.answer_en)
    refuted_ok = bool(
        interpretation is not None and interpretation.ok
        and interpretation.premise_status == "refuted"
        and assessment.sufficient and fully_watched(coverage_report))
    if interpretation is None or not interpretation.ok:
        # 解读不可用优先于“证据够不够”：只列观察，不下事件结论（A2 边界）。
        summary_zh, summary_en = _obs_summary(observations, "zh")
        if summary_zh or summary_en:
            zh_parts.append("观察到：" + (summary_zh or summary_en))
            en_parts.append("Observed: " + (summary_en or summary_zh))
        zh_parts.append("本次未形成事件判定（解读不可用），以上仅为观察摘要。")
        en_parts.append("No event determination was made (interpreter unavailable); "
                        "the text above is an observation summary only.")
        limits.append("interpreter_unavailable")
    elif refuted_ok:
        reason_zh = interpretation.refutation_zh or interpretation.answer_zh or "现有证据不支持该预设"
        reason_en = interpretation.refutation_en or interpretation.answer_en or \
            "the available evidence does not support the premise"
        if repeat_correction:
            zh_parts.append("此前已说明该预设不成立，本次结论不变。")
            en_parts.append("This premise was already refuted; the conclusion is unchanged.")
        zh_parts.append(f"该预设不成立：{reason_zh}。")
        en_parts.append(f"The premise does not hold: {reason_en}.")
    elif insufficient or (interpretation is not None and interpretation.ok
                          and interpretation.premise_status == "refuted"):
        coverage_reason = (not fully_watched(coverage_report))
        reason_zh = (interpretation.insufficient_reason_zh if interpretation else "") or \
            ("覆盖不足：未整段细看，不能否定该预设" if coverage_reason else
             str((assessment.note or {}).get("zh") or "证据不足"))
        reason_en = (interpretation.insufficient_reason_en if interpretation else "") or \
            ("Coverage is insufficient (not fully watched); the premise cannot be refuted"
             if coverage_reason else
             str((assessment.note or {}).get("en") or "insufficient evidence"))
        if question_type == "T5" and assessment.reason == "chain_incomplete":
            reason_zh = reason_zh + "；接触前时段未查看，不补写前因"
            reason_en = reason_en + "; the pre-contact period was not viewed, " \
                "so no preceding cause is asserted"
        zh_parts.append(f"无法确定：{reason_zh}。")
        en_parts.append(f"Cannot determine: {reason_en}.")
    elif interpretation is not None and interpretation.ok:
        if interpretation.answer_zh:
            zh_parts.append(interpretation.answer_zh)
        if interpretation.answer_en:
            en_parts.append(interpretation.answer_en)
        time_zh, time_en = _time_line(interpretation, "zh"), _time_line(interpretation, "en")
        count_zh = _count_line(interpretation, "zh", count_detail)
        count_en = _count_line(interpretation, "en", count_detail)
        chain_zh, chain_en = _chain_line(interpretation, "zh"), _chain_line(interpretation, "en")
        for value_zh, value_en in ((time_zh, time_en), (count_zh, count_en),
                                   (chain_zh, chain_en)):
            if value_zh:
                zh_parts.append(value_zh)
            if value_en:
                en_parts.append(value_en)

    if followup:
        zh_parts.append("本次只补看此前未查看的区间；上一轮已有结论保持不变，"
                        "除非下文明确更正。")
        en_parts.append("This run only covered previously unviewed ranges; earlier "
                        "conclusions stand unless explicitly corrected below.")
    if not zh_parts:
        zh_parts.append("没有可引用的观察；这不代表视频里没有。")
    if not en_parts:
        en_parts.append("No citable observation; this does not mean the video lacked one.")

    # 证据链：每个 Observation 一条引用，时间与帧路径都可点回。
    citations = _citations(observations)
    citations_valid = all(item.get("accessible") for item in citations)

    coverage_out = dict(coverage_report)
    coverage_out["statement"] = {"zh": statements, "en": coverage_mod.statement(
        coverage_report, "en")}

    if termination is not None:
        limits.append(f"termination={termination.reason}")
    for code in degradation_codes or []:
        if code and code not in limits:
            limits.append(code)
    if coverage_report.get("unscanned_ranges"):
        limits.append("未查看区间见覆盖声明" if lang != "en"
                      else "Unviewed ranges are listed in the coverage statement")

    answer = compose_answer(
        level=level, zh="\n".join(zh_parts), en="\n".join(en_parts),
        evidence_coverage=coverage_out, citations=citations,
        limitations=limits, engine=engine,
    )
    answer["question_type"] = question_type
    answer["assessment"] = assessment.as_dict()
    answer["coverage_statement"] = coverage_out["statement"]
    if interpretation is not None:
        interp_payload = interpretation.as_dict()
        if (interpretation.premise_status == "refuted"
                and not fully_watched(coverage_report)):
            # 覆盖不足时，对外口径必须降为 unknown；不能只改正文不改结构化字段。
            interp_payload["premise_status"] = "unknown"
            interp_payload["refutation"] = {"zh": "", "en": ""}
        answer["interpretation"] = interp_payload
    answer["citations_valid"] = citations_valid
    return answer


def empty_coverage(*, video_ids: list[str], duration_s: float,
                   index_version: str = "none") -> dict:
    """没有查看任何区间时的覆盖（用于失败路径）；不得当作“没有发生”。"""
    report = coverage_mod.build_coverage(
        level="A2", video_ids=video_ids, duration_s=duration_s,
        fine_ranges=[], watched_frames=0,
        sampling={"method": "none", "fps": 0.0, "max_frames": 0},
        index_version=index_version, sufficient=False,
        notes=loc("未查看任何视频区间", "No video range was viewed"),
    )
    return report.as_dict()
