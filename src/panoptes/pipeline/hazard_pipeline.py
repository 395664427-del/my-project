"""Hazard 快速分析链路：L0 → L1 小模型 → VLM 复核 → 六章报告。

与碰撞管线（P0-P6）分开的原因：碰撞用 Gap 触发器与 L4 位移/间隙测量收口；
抛洒物/逆行没有"接触瞬间"，把事件硬塞进碰撞测量会得出无意义的结论。这里保留
同一套诚实规则（三元组证据、双语、预算、降级、报告六章），但证据链换成
"小模型框 + 轨迹指标 + 大模型复核原话"。

时延目标：30 秒内的短片，端到端 <30s。小模型零 token 先跑；VLM 只复核候选，
不做全窗扫描——这是"小模型提升速度、大模型提升准确率"的分工。
"""

from __future__ import annotations

import json
import shutil
import time
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

from ..config import RunConfig
from ..llm.client import LLMClient
from ..models.budget import BudgetLedger
from ..models.candidate import ControlWindowResult, LadderLevel
from ..models.event import ConfirmationState, Event, EventLabel, EventType, Severity
from ..models.evidence import (
    Entity,
    Evidence,
    Measurement,
    MeasurementVerdict,
    ReviewTrace,
)
from ..models.player_package import LayerState, LayerStatus
from ..models.profile import VideoProfile
from ..models.report import Report, ReportEventType, RunStats
from ..prompts.registry import build_default_registry
from ..scenario.schema import ScenarioPack
from ..scenario.taxonomy import classify_event
from ..smallmodel import analyze_hazards
from ..smallmodel.types import SmallModelEvent, SmallModelResult
from . import p0_profile, p1_sweep, p6_report, player_package, progress
from .hazard_review import HazardReview, review_candidate

if TYPE_CHECKING:
    from .orchestrator import RunResult


def _emit(cfg: RunConfig, stage: str, state: str, note: str = "", **extra) -> None:
    progress.emit(cfg, stage, state, note, **extra)


def _bi(zh: str, en: str) -> str:
    """双语字段标记；报告渲染时按语言取一侧（见 report_narrative.localized_text）。"""
    return f"[[zh]]{zh}[[/zh]][[en]]{en}[[/en]]"


def _entity_from_event(event: SmallModelEvent, profile: VideoProfile) -> Entity | None:
    if not event.tracks or not event.tracks[0].points:
        return None
    track = event.tracks[0]
    m = event.metrics
    # 小模型在 640px 工作帧上出框；实体框必须换算回源视频像素，
    # 否则 AR HUD 会把框画到左上角（旧产物正是这种坐标）。
    frame_w = float(m.get("frame_w") or profile.width or 0)
    frame_h = float(m.get("frame_h") or profile.height or 0)
    sx = profile.width / frame_w if frame_w > 0 else 1.0
    sy = profile.height / frame_h if frame_h > 0 else 1.0
    pos_zh = str(m.get("pos_zh") or "画面中央")
    pos_en = str(m.get("pos_en") or "center")
    color_zh = str(m.get("color_zh") or "深色")
    color_en = str(m.get("color_en") or "dark")
    type_zh = str(m.get("type_zh") or "物体")
    type_en = str(m.get("type_en") or "object")
    desc = (
        f"{pos_zh}的{color_zh}{type_zh} / {color_en} {type_en} at {pos_en}"
    )
    try:
        return Entity(
            role="目标 / target",
            desc=desc,
            bbox_track=[
                [round(p.t_s, 2), round(p.bbox[0] * sx, 1), round(p.bbox[1] * sy, 1),
                 round(p.bbox[2] * sx, 1), round(p.bbox[3] * sy, 1)]
                for p in track.points
            ],
        )
    except ValueError:
        # 颜色/位置词不在锚定词表（例如罕见的混合色）：不编造实体，报告用轨迹替代
        return None


def _event_from_review(
    index: int,
    small: SmallModelEvent,
    review: HazardReview,
    pack: ScenarioPack,
    profile: VideoProfile,
    *,
    reportable: bool,
) -> Event:
    spec = pack.spec_of(review.type_id) or pack.spec_of(small.type_id) or pack.event_types[0]
    t_start = max(0.0, min(review.t_start, profile.duration_s - 0.1))
    t_end = max(t_start + 0.3, min(review.t_end, profile.duration_s))
    desc_zh = review.description_zh
    desc_en = review.description_en
    if review.surroundings_zh:
        desc_zh += f" 周边：{review.surroundings_zh}"
    if review.surroundings_en:
        desc_en += f" Surroundings: {review.surroundings_en}"
    if review.source_zh:
        desc_zh += f" 可能来源：{review.source_zh}"
    if review.source_en:
        desc_en += f" Possible source: {review.source_en}"

    quotes: list[str] = []
    if reportable:
        quotes = [
            f"[zh] {review.description_zh}（{review.prompt_version}, {review.model}）",
            f"[en] {review.description_en} ({review.prompt_version}, {review.model})",
        ]
    metrics_text = json.dumps(small.metrics, ensure_ascii=False)
    metric_zh = f"小模型 {small.metric}（{metrics_text}）"
    metric_en = f"small-model {small.metric} ({metrics_text})"
    rationale = (
        f"连续过程：{_bi(desc_zh, desc_en)}；"
        f"测量结论：{_bi(metric_zh, metric_en)}；"
        f"窗口动态：{_bi(review.reason_zh or '—', review.reason_en or '—')}"
    )
    limitations = [
        _bi(
            "小模型候选不是 L4 物理测量；本事件为疑似，需人工复核原始视频。",
            "The small-model candidate is not an L4 physical measurement; the event "
            "remains suspected and requires human review of the source video.",
        ),
    ]
    if review.filled_from_candidate:
        limitations.append(_bi(
            f"复核响应缺少字段 {', '.join(review.filled_from_candidate)}，"
            f"已用小模型候选的双语描述补齐（非模型原话）。",
            f"The review response lacked {', '.join(review.filled_from_candidate)}; "
            f"the candidate's bilingual description was used instead (not a model quote).",
        ))
    if not reportable:
        limitations.append(_bi(
            f"大模型复核未完成：{review.error or '未知原因'}；事件不进报告正文。",
            f"Large-model review did not complete: {review.error or 'unknown reason'}; "
            f"the event is excluded from the report body.",
        ))
    entities = [e for e in [_entity_from_event(small, profile)] if e is not None]
    evidence = Evidence(
        frames=[ev.image for ev in small.evidence if ev.image],
        measurement=Measurement(
            method="smallmodel_track",
            verdict=MeasurementVerdict.NEAR_MISS,
            impact_detected=False,
            confidence=small.confidence,
            notes=_bi(
                f"小模型 {small.source_engine or 'cv'}；触发规则 {small.metric}；"
                f"候选置信度 {small.confidence:.2f}；指标 {metrics_text}",
                f"Small model {small.source_engine or 'cv'}; trigger {small.metric}; "
                f"candidate confidence {small.confidence:.2f}; metrics {metrics_text}",
            ),
            engine=small.source_engine or small.engine,
            trigger=small.metric,
            metrics={str(k): v for k, v in small.metrics.items()},
            review=ReviewTrace(
                model=review.model,
                prompt_version=review.prompt_version,
                verdict=(
                    "hazard" if review.is_hazard is True
                    else "failed" if review.is_hazard is None else "rejected"
                ),
                severity=review.severity,
                confidence=review.confidence,
                latency_s=review.latency_s,
                input_tokens=review.input_tokens,
                output_tokens=review.output_tokens,
                reason=_bi(review.reason_zh or "—", review.reason_en or "—"),
                error=review.error,
            ),
        ),
        model_quotes=quotes,
    )
    event = Event(
        event_id=f"EV-{index:03d}",
        video_id=profile.video_id,
        type=EventType.NEAR_MISS,
        severity=Severity(review.severity),
        label=EventLabel.NEAR_MISS,
        t_start=round(t_start, 2),
        t_end=round(t_end, 2),
        entities=entities,
        evidence=evidence,
        confidence=round(review.confidence, 3),
        rationale=rationale,
        human_review=True,
        state=ConfirmationState.SUSPECTED,
        reached_level=LadderLevel.L3C,
        name_zh=spec.name_zh,
        name_en=spec.name_en,
        guidance_zh=spec.guidance_zh,
        guidance_en=spec.guidance_en,
        surroundings_zh=review.surroundings_zh,
        surroundings_en=review.surroundings_en,
        observation_zh=review.description_zh,
        observation_en=review.description_en,
        source_zh=review.source_zh,
        source_en=review.source_en,
        limitations=limitations,
    )
    event.category_zh, event.category_en, event.category_code = classify_event(event, pack)
    return event


def _render_annotated_video(
    video_path: str,
    out_path: Path,
    pairs: list[tuple[Event, SmallModelEvent]],
    *,
    lang: str,
) -> tuple[bool, str]:
    """把事件框烧进视频，供人工复核与客户演示。

    只画**确认候选**的轨迹框，不画被大模型排除的候选——否则演示视频会把误报
    重新塞回观众眼里。渲染失败不回滚报告，只返回失败原因。
    """
    if not pairs:
        return False, "没有可标注的事件"
    import cv2

    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        return False, "无法打开源视频"
    fps = float(cap.get(cv2.CAP_PROP_FPS) or 25.0)
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
    if width <= 0 or height <= 0:
        cap.release()
        return False, "无法读取视频尺寸"
    writer = cv2.VideoWriter(
        str(out_path), cv2.VideoWriter_fourcc(*"mp4v"), fps, (width, height)
    )
    if not writer.isOpened():
        cap.release()
        return False, "无法创建标注视频"
    drawn = 0
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        t_s = cap.get(cv2.CAP_PROP_POS_MSEC) / 1000.0
        for event, small in pairs:
            if not (event.t_start - 0.3 <= t_s <= event.t_end + 0.3):
                continue
            if not small.tracks or not small.tracks[0].points:
                continue
            # 小模型在 640px 工作帧上出框；烧录到源视频前必须换算坐标
            frame_w = float(small.metrics.get("frame_w") or 0)
            frame_h = float(small.metrics.get("frame_h") or 0)
            sx = frame.shape[1] / frame_w if frame_w > 0 else 1.0
            sy = frame.shape[0] / frame_h if frame_h > 0 else 1.0
            point = small.tracks[0].point_at(t_s)
            x, y, bw, bh = (
                v * s for v, s in zip(point.bbox, (sx, sy, sx, sy), strict=True)
            )
            cv2.rectangle(
                frame, (int(x), int(y)), (int(x + bw), int(y + bh)), (0, 0, 255), 3
            )
            label = (
                f"{event.event_id} {event.name_en if lang == 'en' else event.name_zh}"
            )
            cv2.putText(
                frame, label, (int(x), max(20, int(y) - 8)),
                cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 255), 2,
            )
            drawn += 1
        writer.write(frame)
    cap.release()
    writer.release()
    if drawn == 0:
        try:
            out_path.unlink(missing_ok=True)
        except OSError:
            pass
        return False, "事件区间内没有可绘制的框"
    return True, ""


def run_hazard_analysis(
    video_path: str,
    cfg: RunConfig,
    pack: ScenarioPack,
    client: LLMClient | None,
    *,
    count_frames: bool = True,
) -> "RunResult":
    from .orchestrator import (
        EXIT_ALL_PARSE_FAILED,
        EXIT_NO_CREDENTIALS,
        EXIT_OK,
        EXIT_REDLINE,
        EXIT_UNREADABLE,
        RunResult,
    )

    t_all = time.perf_counter()
    notes: list[str] = []
    warnings: list[str] = []
    stats = RunStats()
    registry = build_default_registry()
    _emit(cfg, "start", "running", "hazard 快速链路（小模型先跑）")

    # ---- P0 ----
    t0 = time.perf_counter()
    _emit(cfg, "P0", "running")
    try:
        profile, plan = p0_profile.build(
            video_path, cfg, pack, count_frames=count_frames
        )
    except Exception as exc:  # noqa: BLE001 - 素材不可读必须明确失败
        _emit(cfg, "end", "failed", str(exc))
        return RunResult(
            out_dir=Path(cfg.out_dir), exit_code=EXIT_UNREADABLE, error=str(exc)
        )
    stats.register_stage("P0", time.perf_counter() - t0)
    # hazard 的阶段集合与碰撞 P0-P6 不同：L0 免费信号 → L1 小模型 → P2 大模型复核 → P6 报告。
    # 写进 plan 是为了让观影包/平台阶段条从产物本身就知道该显示哪几段，而不是前端猜。
    plan.stages = ["P0", "L0", "L1", "P2", "P6"]
    out_dir = Path(cfg.out_dir) / f"{profile.video_id}_{profile.n_frames}"
    out_dir.mkdir(parents=True, exist_ok=True)
    _emit(
        cfg, "P0", "done", "", plan=plan.model_dump(),
        facts={
            "width": profile.width, "height": profile.height,
            "frames": profile.n_frames, "duration_s": round(profile.duration_s, 3),
            "fps": profile.fps, "mode": "hazard",
        },
    )
    notes.append(f"P0 {plan.rationale}")

    ledger = BudgetLedger(
        video_duration_s=profile.duration_s,
        max_calls_per_minute=cfg.max_calls_per_minute,
        max_input_tokens_per_minute=cfg.max_input_tokens_per_minute,
        min_call_budget=cfg.min_call_budget,
        min_token_budget=cfg.min_token_budget,
    )
    if ledger.floor_applied:
        warnings.append(_bi(ledger.floor_note, ledger.floor_note_en))

    # ---- L0（零 token，先跑）----
    t0 = time.perf_counter()
    _emit(cfg, "L0", "running", "免费信号全量扫描")
    try:
        l0, l0_seconds = p1_sweep.run_l0(video_path, profile, cfg, pack)
        l0_note = _bi(
            f"L0 覆盖 {l0.coverage_s:.1f}s，突变榜 {len(l0.spikes)} 个时刻（零 token）",
            f"L0 covered {l0.coverage_s:.1f}s; {len(l0.spikes)} spike(s), zero tokens",
        )
    except Exception as exc:  # noqa: BLE001 - L0 失败不阻断小模型，但必须登记
        from ..models.signal import FreeSignalResult

        l0 = FreeSignalResult(coverage_s=0.0)
        l0_seconds = time.perf_counter() - t0
        l0_note = _bi(f"L0 失败：{type(exc).__name__}: {exc}", f"L0 failed: {type(exc).__name__}: {exc}")
        warnings.append(l0_note)
    stats.register_stage("L0", time.perf_counter() - t0)
    _emit(cfg, "L0", "done", l0_note,
          facts={"spikes": len(l0.spikes), "coverage_s": round(l0.coverage_s, 2),
                 "elapsed_s": round(l0_seconds, 2)})
    notes.append(l0_note)
    sweep = p1_sweep.SweepResult(l0=l0, l0_seconds=l0_seconds)
    sweep.control = control = ControlWindowResult(
        notes=[_bi(
            "hazard 模式不使用碰撞对照窗；小模型召回应以场景包 GT 回归集衡量。"
            "小模型候选包含误报（车灯/反光/标线），报告已逐条记录大模型排除结果。",
            "Hazard mode does not use collision control windows; small-model recall "
            "should be measured against the pack's GT regression set. Small-model "
            "candidates include false positives (lights, reflections, road markings); "
            "the large model's rejection of each candidate is recorded in this report.",
        )],
        false_positive_baseline=0.0,
    )

    # ---- L1 小模型（零 token 候选）----
    t0 = time.perf_counter()
    _emit(cfg, "L1", "running", "小模型检测与轨迹")
    small: SmallModelResult = analyze_hazards(
        video_path, profile, pack, out_dir, lang=cfg.lang
    )
    stats.register_stage("L1_smallmodel", time.perf_counter() - t0)
    _emit(
        cfg, "L1", "done" if small.available else "failed",
        _bi(f"{len(small.events)} 个候选", f"{len(small.events)} candidate(s)"),
        facts={
            "engine": small.engine,
            "frames": small.frames_analyzed,
            "candidates": len(small.events),
            "elapsed_s": small.elapsed_s,
            "available": small.available,
        },
    )
    notes.extend(small.notes)

    # ---- P2 VLM 复核（只花在候选上）----
    reviews: list[tuple[SmallModelEvent, HazardReview]] = []
    model = cfg.fast_model
    decision_t0 = time.perf_counter()
    for ev in small.events:
        if not ledger.can_afford(calls=1):
            warnings.append(
                f"预算不足：{ev.t_start:.1f}-{ev.t_end:.1f}s 的候选未送大模型复核"
            )
            continue
        _emit(
            cfg, "P2", "running",
            _bi(
                f"复核 {ev.type_id} @ {ev.t_start:.1f}-{ev.t_end:.1f}s",
                f"Reviewing {ev.type_id} @ {ev.t_start:.1f}-{ev.t_end:.1f}s",
            ),
            facts={"candidate": ev.type_id, "t_start": ev.t_start, "t_end": ev.t_end},
        )
        review = review_candidate(
            client, cfg, pack, ev, registry, ledger, out_dir,
            model=model, duration_s=profile.duration_s,
        )
        reviews.append((ev, review))
        _emit(
            cfg, "P2", "done" if review.is_hazard is not None else "failed",
            _bi(
                f"复核 {'确认' if review.is_hazard else ('排除' if review.is_hazard is False else '失败')}",
                "review: " + ("confirmed" if review.is_hazard else ("rejected" if review.is_hazard is False else "failed")),
            ),
            facts={
                "candidate": ev.type_id,
                "is_hazard": review.is_hazard,
                "confidence": review.confidence,
                "latency_s": review.latency_s,
                "error": review.error,
            },
        )
    stats.register_stage("P2_review", time.perf_counter() - decision_t0)

    events: list[Event] = []
    annotatable: list[tuple[Event, SmallModelEvent]] = []
    rejected: list[dict] = []
    failed_reviews: list[dict] = []
    for ev, review in reviews:
        if review.is_hazard is True:
            event = _event_from_review(
                len(events) + 1, ev, review, pack, profile, reportable=True
            )
            events.append(event)
            annotatable.append((event, ev))
        elif review.is_hazard is False:
            rejected.append({
                "t_start": ev.t_start, "t_end": ev.t_end,
                "type_id": ev.type_id,
                "reason_zh": review.reason_zh,
                "reason_en": review.reason_en,
                "confidence": review.confidence,
            })
            notes.append(
                f"小模型候选 {ev.t_start:.1f}-{ev.t_end:.1f}s 经大模型复核排除："
                f"{review.reason_zh or review.reason_en or '无明确理由'}"
            )
        else:
            failed_reviews.append({
                "t_start": ev.t_start, "t_end": ev.t_end,
                "type_id": ev.type_id, "error": review.error,
            })
            events.append(
                _event_from_review(
                    len(events) + 1, ev, review, pack, profile, reportable=False
                )
            )
            warnings.append(
                f"候选 {ev.t_start:.1f}-{ev.t_end:.1f}s 的大模型复核失败：{review.error}"
            )

    # 标注视频：客户演示与人工复核都需要"框跟着事件走"的连续画面
    ann_ok, ann_error = _render_annotated_video(
        video_path, out_dir / "video_annotated.mp4", annotatable, lang=cfg.lang
    )
    if not ann_ok:
        notes.append(f"标注视频未生成：{ann_error}")

    if not small.available:
        warnings.append(
            "小模型不可用：本次没有 L1 筛查。报告不得据此写成「未发生」，"
            "只能说明本次未产出候选。"
        )
    if small.available and not small.events:
        notes.append(
            "小模型未产生候选；这不等于「未发生」——灵敏度与区域设置决定召回，"
            "报告已把该限制写入已知局限。"
        )

    # ---- 报告 ----
    limitations: list[str] = []
    for i, note in enumerate(small.notes):
        note_en = small.notes_en[i] if i < len(small.notes_en) else note
        limitations.append(_bi(note, note_en))
    limitations.append(_bi(
        "hazard 模式的证据链为「小模型候选 + 轨迹指标 + 大模型复核」，"
        "不是 L4 碰撞物理测量；确认事件仍为疑似，需人工复核原始视频。",
        "The hazard evidence chain is 'small-model candidate + track metrics + "
        "large-model review', not an L4 collision measurement; confirmed events remain "
        "suspected and require human review of the source video.",
    ))
    if not small.available:
        limitations.append(_bi(
            "小模型层不可用，本次召回无 L1 保障。",
            "The small-model layer was unavailable; this run has no L1 recall guarantee.",
        ))
    for item in rejected:
        limitations.append(_bi(
            f"小模型候选 {item['t_start']:.1f}-{item['t_end']:.1f}s 已被大模型排除："
            f"{item['reason_zh'] or item['reason_en'] or '无明确理由'}",
            f"Small-model candidate {item['t_start']:.1f}-{item['t_end']:.1f}s was "
            f"rejected by the large model: "
            f"{item['reason_en'] or item['reason_zh'] or 'no explicit reason'}.",
        ))
    for item in failed_reviews:
        limitations.append(_bi(
            f"候选 {item['t_start']:.1f}-{item['t_end']:.1f}s 复核失败：{item['error']}",
            f"Candidate {item['t_start']:.1f}-{item['t_end']:.1f}s review failed: "
            f"{item['error']}",
        ))
    if warnings:
        limitations.extend(warnings)

    suggestions: list[str] = []
    for ev in events:
        suggestions.append(_bi(
            f"复核原始视频 {ev.t_start:.1f}-{ev.t_end:.1f}s（{ev.name_zh}），"
            f"核对小模型证据帧与现场情况。",
            f"Verify the source video at {ev.t_start:.1f}-{ev.t_end:.1f}s "
            f"({ev.name_en}) against the small-model evidence frames.",
        ))
    if not events:
        suggestions.append(_bi(
            "本次无确认事件；建议人工快速浏览小模型候选时段或提高灵敏度后重跑。",
            "No confirmed event; review the small-model candidate windows or rerun "
            "with higher sensitivity.",
        ))

    t6 = time.perf_counter()
    stats.prompt_versions_used = registry.used_versions
    stats.models_used = [model] if any(r.model for _, r in reviews) else []
    report = Report(
        lang=cfg.lang,
        profile=profile,
        plan=plan,
        events=events,
        ledger=ledger,
        limitations=limitations,
        control=control,
        human_review_suggestions=suggestions,
        stats=stats,
        scenario_pack=f"{pack.id}@{pack.version}",
        checked_event_types=[
            ReportEventType(id=e.id, name_zh=e.name_zh, name_en=e.name_en, label=e.label)
            for e in pack.event_types
        ],
        generated_at=datetime.now().isoformat(timespec="seconds"),
    )
    try:
        md = p6_report.render_markdown(report, lang=cfg.lang)
        html = p6_report.render_html(md, lang=cfg.lang)
    except p6_report.RedlineViolation as exc:
        _emit(cfg, "end", "failed", str(exc))
        return RunResult(
            out_dir=out_dir, profile=profile, plan=plan, report=report,
            events=events, notes=notes, warnings=warnings,
            exit_code=EXIT_REDLINE, error=str(exc),
        )
    report.stats = stats
    md = p6_report.render_markdown(report, lang=cfg.lang)
    html = p6_report.render_html(md, lang=cfg.lang)

    # ---- 落盘 ----
    (out_dir / "events.json").write_text(
        json.dumps({
            "video_id": profile.video_id,
            "scenario_pack": report.scenario_pack,
            "lang": cfg.lang,
            "mode": "hazard",
            "smallmodel": {
                "available": small.available,
                "engine": small.engine,
                "elapsed_s": small.elapsed_s,
                "frames_analyzed": small.frames_analyzed,
                "notes": small.notes,
            },
            "events": [e.model_dump(mode="json") for e in events],
        }, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    run_log = {
        "video": {
            "id": profile.video_id, "n_frames": profile.n_frames, "fps": profile.fps,
            "resolution": f"{profile.width}x{profile.height}",
            "duration_s": round(profile.duration_s, 3),
            "container_duration_s": profile.container_duration_s,
            "duration_mismatch_s": profile.container_mismatch_s,
            "notes": profile.notes,
        },
        "plan": plan.model_dump(mode="json"),
        "mode": "hazard",
        "l0": {
            "seconds": round(l0_seconds, 3),
            "coverage_s": l0.coverage_s,
            "full_coverage": l0.is_full_coverage(profile.duration_s),
            "motion_energy": l0.motion_energy,
            "spikes": [
                {"t_s": s.t_s, "frame_index": s.frame_index, "strength": s.strength}
                for s in sorted(l0.spikes, key=lambda x: -x.strength)
            ],
        },
        "windows": [],
        "control": control.model_dump(mode="json"),
        "measure": {"available": False, "elapsed_s": 0.0, "outcomes": []},
        "hazard": {
            "smallmodel": {
                "available": small.available,
                "engine": small.engine,
                "elapsed_s": small.elapsed_s,
                "frames_analyzed": small.frames_analyzed,
                "mean_brightness": small.mean_brightness,
                "scene_cuts": small.scene_cuts,
                "notes": small.notes,
                "candidates": [
                    {
                        "type_id": ev.type_id,
                        "t_start": ev.t_start,
                        "t_end": ev.t_end,
                        "confidence": ev.confidence,
                        "metric": ev.metric,
                        "metrics": ev.metrics,
                        "evidence": [e.image for e in ev.evidence],
                    }
                    for ev in small.events
                ],
            },
            "reviews": [
                {
                    "t_start": ev.t_start,
                    "t_end": ev.t_end,
                    "candidate_type": ev.type_id,
                    "is_hazard": r.is_hazard,
                    "type_id": r.type_id,
                    "confidence": r.confidence,
                    "severity": r.severity,
                    "latency_s": r.latency_s,
                    "input_tokens": r.input_tokens,
                    "output_tokens": r.output_tokens,
                    "model": r.model,
                    "prompt_version": r.prompt_version,
                    "error": r.error,
                    "filled_from_candidate": r.filled_from_candidate,
                }
                for ev, r in reviews
            ],
            "confirmed": len(events),
            "rejected": rejected,
            "failed_reviews": failed_reviews,
            "latency": {
                "smallmodel_s": small.elapsed_s,
                "review_s": round(sum(r.latency_s for _, r in reviews), 2),
                "total_s": round(time.perf_counter() - t_all, 2),
            },
        },
        "budget": ledger.summary(),
        "stats": report.stats.model_dump(mode="json"),
        "agent": {"hazard_engine_path": "smallmodel+vlm" if reviews else "smallmodel"},
    }
    (out_dir / "run_log.json").write_text(
        json.dumps(run_log, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (out_dir / "report.md").write_text(md, encoding="utf-8")
    (out_dir / "report.html").write_text(html, encoding="utf-8")
    for alt_lang in ("zh", "en"):
        try:
            alt_md = p6_report.render_markdown(report, lang=alt_lang)
            (out_dir / f"report.{alt_lang}.md").write_text(alt_md, encoding="utf-8")
            (out_dir / f"report.{alt_lang}.html").write_text(
                p6_report.render_html(alt_md, lang=alt_lang), encoding="utf-8"
            )
        except Exception as exc:  # noqa: BLE001 - 附加语言失败不影响主报告
            warnings.append(f"report.{alt_lang} 渲染失败：{type(exc).__name__}")

    # 第一起事件的证据拼图给平台当 contact sheet；没有事件则不伪造
    if small.events:
        sheet = out_dir / "smallmodel" / f"{small.events[0].type_id}_00_sheet.jpg"
        if sheet.is_file():
            shutil.copyfile(sheet, out_dir / "contact_sheet.jpg")

    package = player_package.build(
        profile=profile,
        plan=plan,
        video_uri=video_path,
        cfg=cfg,
        sweep=sweep,
        focus=None,
        measure=None,
        events=events,
        ledger=ledger,
        report=report,
        scenario_pack=report.scenario_pack,
        lang=cfg.lang,
        layer_overrides={
            "l0": LayerStatus(
                state=LayerState.MEASURED,
                note=f"覆盖 {l0.coverage_s:.1f}s，零 token；突变榜 {len(l0.spikes)} 个",
            ),
            "sweep": LayerStatus(
                state=LayerState.SKIPPED,
                note="hazard 模式不做全窗 VLM 初筛；由 L1 小模型产生候选",
            ),
            "focus": LayerStatus(
                state=LayerState.MEASURED,
                note="小模型候选经大模型复核；候选可被否定",
            ),
            "measure": LayerStatus(
                state=LayerState.MEASURED,
                note="小模型轨迹指标（非 L4 碰撞测量）",
            ),
            "control": LayerStatus(
                state=LayerState.SKIPPED,
                note="hazard 模式不做碰撞对照窗；以 GT 回归集衡量",
            ),
        },
        notes=notes,
    )
    player_package.write(out_dir, package)

    # P6 覆盖报告生成与全部产物落盘；端到端墙钟单独记录，避免把“阶段合计”冒充总耗时。
    stats.register_stage("P6", time.perf_counter() - t6)
    stats.end_to_end_s = round(time.perf_counter() - t_all, 3)
    report.stats = stats
    md = p6_report.render_markdown(report, lang=cfg.lang)
    html = p6_report.render_html(md, lang=cfg.lang)
    (out_dir / "report.md").write_text(md, encoding="utf-8")
    (out_dir / "report.html").write_text(html, encoding="utf-8")
    for alt_lang in ("zh", "en"):
        try:
            alt_md = p6_report.render_markdown(report, lang=alt_lang)
            (out_dir / f"report.{alt_lang}.md").write_text(alt_md, encoding="utf-8")
            (out_dir / f"report.{alt_lang}.html").write_text(
                p6_report.render_html(alt_md, lang=alt_lang), encoding="utf-8"
            )
        except Exception as exc:  # noqa: BLE001 - 附加语言失败不影响主报告
            warnings.append(f"report.{alt_lang} 渲染失败：{type(exc).__name__}")
    run_log["stats"] = stats.model_dump(mode="json")
    run_log["hazard"]["latency"]["total_s"] = stats.end_to_end_s
    (out_dir / "run_log.json").write_text(
        json.dumps(run_log, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    package.stats = stats
    player_package.write(out_dir, package)
    _emit(cfg, "P6", "done", _bi("报告与产物落盘", "report and artifacts written"),
          facts={"events": len(events), "report_langs": 2})

    exit_code = EXIT_OK
    if client is None:
        exit_code = EXIT_NO_CREDENTIALS
    elif reviews and all(r.is_hazard is None for _, r in reviews):
        exit_code = EXIT_ALL_PARSE_FAILED
    _emit(
        cfg, "end", "done" if exit_code == EXIT_OK else "failed",
        f"exit={exit_code}",
        exit_code=exit_code,
        events=len(events),
        facts={
            "exit_code": exit_code,
            "events": len(events),
            "elapsed_s": stats.end_to_end_s,
            "calls": ledger.calls,
            "input_tokens": ledger.input_tokens,
            "output_tokens": ledger.output_tokens,
            "smallmodel_s": small.elapsed_s,
        },
    )
    notes.append(f"总耗时 {stats.end_to_end_s:.1f}s")
    return RunResult(
        out_dir=out_dir, profile=profile, plan=plan, report=report,
        events=events, notes=notes, warnings=warnings, exit_code=exit_code,
        error="" if exit_code == EXIT_OK else (
            "没有可用的大模型凭证：只完成小模型候选，未做复核"
            if client is None else "全部候选的大模型复核均失败"
        ),
        agent={"hazard_engine_path": "smallmodel+vlm"},
    )
