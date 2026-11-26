"""观影包构建：把一次运行的内部对象压成 `player_package.json`（契约见
`specs/001-pipeline-engine/contracts/player-package.schema.json`）。

设计要点（为什么这样做）：

1. **构建器是唯一的拼装点**。播放器要的曲线、窗口、候选、测量、事件、对照、预算、
   统计各自躺在不同阶段的返回值里；只有在引擎侧拼装才能保证"同一份时间基准"，
   前端拿到的是已经对齐好的结果（FR-058）。
2. **降采样只在这里发生，而且是 min/max 包络**。事故突变是尖峰，平均值会把尖峰抹平；
   包络保住峰值，且 `SignalSeries.downsampled` 让界面必须自报"这是包络显示"。
3. **缺失必须是显式的**。没跑的阶段给 `pending`，跑挂的给 `failed`，
   对照不足 2 个窗时 `valid=False` —— 一律带 note 说明原因，绝不用空数组冒充
   "查过了，没有"（宪法 Principle V）。
4. **框轨迹用鸭子类型转换**，不导入 P5：`scan` 只跑 P0+L0 时不该被标注/渲染模块拖累
   （那会让"零 token 的扫描"也要先装齐渲染依赖）。
"""

from __future__ import annotations

import json
from pathlib import Path

from ..models.candidate import Candidate
from ..models.event import Event
from ..models.player_package import (
    LAYER_KEYS,
    LayerState,
    LayerStatus,
    PackageBoxTrack,
    PackageBudget,
    PackageKeptFrames,
    PackageMeasurement,
    PackagePerception,
    PackageVideo,
    PlayerPackage,
)
from ..models.profile import AnalysisPlan, VideoProfile
from ..models.signal import SeriesEnvelope, SignalSeries

#: 单条曲线进入 JSON 的最大点数（超出走 min/max 包络）
MAX_SERIES_POINTS = 1200


def downsample_series(
    values,
    *,
    name: str,
    t_step_s: float,
    t_start_s: float = 0.0,
    unit: str = "",
    max_points: int = MAX_SERIES_POINTS,
) -> SignalSeries:
    """把逐点序列压成 `SignalSeries`：不超限给全量，超限给 min/max 包络。

    包络桶内取 min 与 max **而不是平均**：突变是尖峰，平均会把它抹平；
    保峰是这里唯一重要的性质（逐帧视图要靠它指出"就是这一下"）。
    """
    if max_points <= 0:
        raise ValueError(f"max_points 必须为正，得到 {max_points}")
    vals = [float(v) for v in values]
    n = len(vals)
    if n <= max_points:
        return SignalSeries(
            name=name,
            unit=unit,
            t_start_s=round(t_start_s, 6),
            t_step_s=t_step_s,
            values=[round(v, 4) for v in vals],
            n_points=n,
        )

    bucket = -(-n // max_points)  # 向上取整，保证桶数 <= max_points
    mins: list[float] = []
    maxs: list[float] = []
    for i in range(0, n, bucket):
        chunk = vals[i : i + bucket]
        mins.append(round(min(chunk), 4))
        maxs.append(round(max(chunk), 4))
    return SignalSeries(
        name=name,
        unit=unit,
        t_start_s=round(t_start_s, 6),
        t_step_s=t_step_s,
        envelope=SeriesEnvelope(
            bucket_s=round(bucket * t_step_s, 6), min=mins, max=maxs
        ),
        n_points=n,
        downsampled=True,
    )


# ---------------------------------------------------------------------------
# 构建
# ---------------------------------------------------------------------------
def build(
    *,
    profile: VideoProfile,
    plan: AnalysisPlan,
    video_uri: str = "",
    cfg=None,
    sweep=None,
    focus=None,
    measure=None,
    perception_run=None,
    events: list[Event] | None = None,
    ledger=None,
    report=None,
    layer_overrides: dict[str, LayerStatus] | None = None,
    scenario_pack: str = "",
    lang: str = "zh",
    max_points: int = MAX_SERIES_POINTS,
    notes: list[str] | None = None,
) -> PlayerPackage:
    """拼装观影包。所有阶段参数都可选——`events=None` 表示"没跑到/没跑"，
    与"跑了但一起也没检出"（`events=[]`）是**两种不同的诚实状态**。
    """
    layers = _default_layers(
        sweep=sweep, focus=focus, measure=measure, events=events, ledger=ledger, cfg=cfg,
        perception_run=perception_run,
    )
    if layer_overrides:
        layers.update(layer_overrides)

    signals: list[SignalSeries] = []
    spikes = []
    kept = PackageKeptFrames()
    if sweep is not None:
        for s in sweep.l0.series:
            signals.append(_resample(s, max_points=max_points))
        spikes = list(sweep.l0.spikes)
        kept = PackageKeptFrames(
            indices=list(sweep.l0.kept_frame_indices),
            dropped_count=sweep.l0.dropped_frame_count,
            note=(
                "SSIM 去冗保留帧；未保留的帧没有进入模型视野，逐帧视图必须如实标注"
                if not sweep.l0.kept_frame_indices and not sweep.l0.dropped_frame_count
                else ""
            ),
        )

    return PlayerPackage(
        scenario_pack=scenario_pack or (report.scenario_pack if report else ""),
        lang=lang,
        annotation_space="source",
        video=PackageVideo.from_profile(profile, uri=video_uri),
        plan=plan,
        layers=layers,
        signals=signals,
        spikes=spikes,
        kept_frames=kept,
        windows=list(sweep.windows) if sweep is not None else [],
        candidates=list(focus.candidates) if focus is not None else [],
        measurements=_measurements(measure, events or []),
        perception=_perception_layer(perception_run),
        events=list(events or []),
        reportable_event_ids=[e.event_id for e in (events or []) if e.reportable],
        non_reportable_event_ids=[e.event_id for e in (events or []) if not e.reportable],
        control=sweep.control if sweep is not None else _empty_control(),
        budget=_budget(ledger),
        stats=report.stats if report is not None else _empty_stats(),
        notes=list(notes or []) + list(profile.notes),
    )


def write(out_dir: str | Path, package: PlayerPackage) -> Path:
    """落盘 `player_package.json` 并返回路径（UTF-8，不转义中文）。"""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "player_package.json"
    path.write_text(
        json.dumps(package.model_dump(mode="json", by_alias=True), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return path


# ---------------------------------------------------------------------------
# 内部
# ---------------------------------------------------------------------------
def _perception_layer(run) -> PackagePerception | None:
    """把感知运行压成播放器需要的层；无感知运行返回 None（旧包兼容）。"""
    if run is None:
        return None
    scene = getattr(run, "scene", None)
    calibration = getattr(run, "calibration", None)
    tracks = []
    for trk in getattr(run, "tracks", []) or []:
        tracks.append(
            {
                "track_id": trk.track_id,
                "class": trk.class_name,
                "t_start": trk.t_start,
                "t_end": trk.t_end,
                "state": trk.state.value,
                "quality": trk.quality.model_dump(mode="json"),
                "reid_count": trk.reid_count,
                "previous_track_id": trk.previous_track_id,
                "boxes": [
                    {"t_s": f.t_s, "bbox": f.bbox, "score": f.score}
                    for f in trk.frames
                ],
            }
        )
    measurements = []
    for outcome in getattr(run, "outcomes", []) or []:
        ev = outcome.decision.measurement
        measurements.append(
            {
                "pair_track_ids": ev.pair_track_ids,
                "method": ev.method,
                "validity": ev.validity.value,
                "invalid_reason": ev.invalid_reason.value if ev.invalid_reason else None,
                "gap_min_px": ev.gap_min_px,
                "gap_min_m": ev.gap_min_m,
                "ttc_min_s": ev.ttc_min_s,
                "post_impact_cue": [c.value for c in ev.post_impact_cue],
                "impact_kind": getattr(ev, "impact_kind", ""),
                "identity_distinct": ev.identity_distinct,
                "track_coverage": ev.track_coverage,
                "confidence": ev.confidence,
                "decision": outcome.decision.state.value,
                "t_start": outcome.t0,
                "candidate_t_end": float(getattr(outcome.candidate, "t_end", 0.0)),
            }
        )
    return PackagePerception(
        scene=scene.model_dump(mode="json") if scene is not None else {},
        calibration=(
            calibration.model_dump(mode="json") if calibration is not None else {}
        ),
        tracks=tracks,
        measurements=measurements,
        model_refs=list(getattr(run, "model_refs", []) or []),
        notes=list(getattr(run, "notes", []) or []),
    )


def _resample(series: SignalSeries, *, max_points: int) -> SignalSeries:
    """原始逐点序列 → 按显示上限重新采样（已经是包络的保持原样）。"""
    if series.downsampled or not series.values:
        return series
    return downsample_series(
        series.values,
        name=series.name,
        t_step_s=series.t_step_s,
        t_start_s=series.t_start_s,
        unit=series.unit,
        max_points=max_points,
    )


def _model_sweep_ran(sweep) -> bool:
    """滑窗初筛是否**真的跑过**。

    判据用事实而不是调用方意图：有窗口、有调用、有缓存命中，三者任一即说明模型层
    执行过。这样 `scan`（只跑 P0+L0，却必须交出一个 SweepResult 来承载 L0）不会被
    误判成"滑窗跑了但没产出窗口"——那是 `failed`，与"没跑"（`pending`）是两件事。
    """
    if sweep is None:
        return False
    return bool(sweep.windows) or sweep.calls_made > 0 or sweep.cache_hits > 0


def _default_layers(
    *, sweep, focus, measure, events, ledger, cfg, perception_run=None
) -> dict[str, LayerStatus]:
    """按"跑没跑 / 跑成什么样"推导七层状态——状态必须来自事实，不来自期望。"""
    layers: dict[str, LayerStatus] = {}

    if sweep is None:
        layers["l0"] = LayerStatus(
            state=LayerState.PENDING, note="L0 免费信号未执行（本产物仅含素材体检）"
        )
    elif cfg is not None and getattr(cfg, "disable_l0", False):
        layers["l0"] = LayerStatus(
            state=LayerState.SKIPPED, note="L0 被显式关闭（对照基线实验）——本片无免费信号层"
        )
    elif sweep.l0.coverage_s > 0:
        layers["l0"] = LayerStatus(
            state=LayerState.MEASURED,
            note=(
                f"覆盖 {sweep.l0.coverage_s:.1f}s（全片），零 token；"
                f"突变榜 {len(sweep.l0.spikes)} 个时刻"
            ),
        )
    else:
        layers["l0"] = LayerStatus(
            state=LayerState.FAILED, note="L0 未产生覆盖——免费信号层缺位，召回无保障"
        )

    if not _model_sweep_ran(sweep):
        layers["sweep"] = LayerStatus(
            state=LayerState.PENDING, note="滑窗初筛未执行（本次仅跑免费信号层）"
        )
    elif sweep.windows:
        layers["sweep"] = LayerStatus(
            state=LayerState.MEASURED,
            note=(
                f"{len(sweep.windows)} 个窗口（解析失败 {sweep.parse_failures} 个，"
                f"缓存命中 {sweep.cache_hits} 个）"
            ),
        )
    else:
        layers["sweep"] = LayerStatus(
            state=LayerState.FAILED, note="滑窗初筛未产出任何窗口"
        )

    if focus is None:
        layers["focus"] = LayerStatus(state=LayerState.PENDING, note="聚焦审问未执行")
    else:
        layers["focus"] = LayerStatus(
            state=LayerState.MEASURED,
            note=(
                f"候选 {len(focus.candidates)} 个"
                f"（升级 {len(focus.escalate)} / 近险 {len(focus.near_miss)}"
                f" / 否 {len(focus.rejected)}）；调用 {focus.calls_made} 次"
            ),
        )

    if measure is None:
        layers["measure"] = LayerStatus(state=LayerState.PENDING, note="定量测量未执行")
    elif not measure.available:
        layers["measure"] = LayerStatus(
            state=LayerState.FAILED,
            note="L4 测量模块不可用：所有涉接触候选保持「疑似」，不定型（不伪造测量）",
        )
    else:
        layers["measure"] = LayerStatus(
            state=LayerState.MEASURED,
            note=(
                f"{len(measure.decided)}/{len(measure.outcomes)} 个候选取得测量结论"
                f"（本地计算，零 token，{measure.elapsed_s:.2f}s）"
            ),
        )

    if perception_run is None:
        layers["perception"] = LayerStatus(
            state=LayerState.PENDING, note="感知层未执行（旧版测量框仍可显示）"
        )
    elif not getattr(perception_run, "available", False):
        layers["perception"] = LayerStatus(
            state=LayerState.FAILED,
            note="感知模型不可用：" + "；".join(getattr(perception_run, "notes", []) or ["未知原因"]),
        )
    else:
        layers["perception"] = LayerStatus(
            state=LayerState.MEASURED,
            note=(
                f"{len(perception_run.tracks)} 条轨迹 / "
                f"{len(perception_run.outcomes)} 组测量；"
                f"场景 {getattr(getattr(perception_run, 'scene', None), 'route_id', 'unknown')}"
            ),
        )

    if events is None:
        layers["events"] = LayerStatus(state=LayerState.PENDING, note="事件定型未执行")
    else:
        suspected = sum(1 for e in events if e.state.value == "suspected")
        layers["events"] = LayerStatus(
            state=LayerState.MEASURED,
            note=(
                f"{len(events)} 起（已定型 {len(events) - suspected}、疑似 {suspected}）；"
                f"证据齐备 {sum(1 for e in events if e.reportable)} 起"
            ),
        )

    if not _model_sweep_ran(sweep):
        layers["control"] = LayerStatus(
            state=LayerState.PENDING, note="对照窗未标定（模型层未执行）"
        )
    elif not sweep.control.valid:
        reasons = "；".join(sweep.control.notes)
        layers["control"] = LayerStatus(
            state=LayerState.FAILED,
            note=(
                f"阴性对照窗不足 2 个（实际 {sweep.control.negative_control_count} 个）——"
                f"本条视频的假阳率基线不可信（宪法 Principle VI）"
                + (f"｜{reasons}" if reasons else "")
            ),
        )
    else:
        layers["control"] = LayerStatus(
            state=LayerState.MEASURED,
            note=(
                f"假阳率基线 {sweep.control.false_positive_baseline:.2f}；"
                f"阳性对照 "
                f"{'通过' if sweep.control.positive_control_passed else '未通过'}"
            ),
        )

    # 顺序固定，便于界面按 LAYER_KEYS 渲染（缺键即该层未参与）
    layers["budget"] = _budget_layer(ledger)
    return {k: layers[k] for k in LAYER_KEYS if k in layers}


def _budget_layer(ledger) -> LayerStatus:
    """成本层状态：有账簿＝实测；没有＝未开始花钱（不是"花了 0 元且已确认"）。"""
    if ledger is None:
        return LayerStatus(state=LayerState.PENDING, note="未产生调用账簿（本次未进入模型层）")
    return LayerStatus(
        state=LayerState.MEASURED,
        note=(
            f"调用 {ledger.calls}/{ledger.call_budget} 次，"
            f"输入 {ledger.input_tokens}/{ledger.token_budget} token，"
            f"降级 {len(ledger.degradations)} 次"
        ),
    )


def _measurements(measure, events: list[Event]) -> list[PackageMeasurement]:
    if measure is None:
        return []
    by_interval = {
        (round(e.t_start, 2), round(e.t_end, 2)): e.event_id for e in events
    }
    out: list[PackageMeasurement] = []
    for o in measure.outcomes:
        cand: Candidate = o.candidate
        m = o.measurement
        fps = 0.0
        tracks: list[PackageBoxTrack] = []
        for bt in getattr(o, "boxes", []) or []:
            fps = fps or float(getattr(bt, "fps", 0.0) or 0.0)
            tracks.append(
                PackageBoxTrack(
                    role=str(getattr(bt, "role", "")),
                    t0_s=round(float(getattr(bt, "t0", 0.0)), 3),
                    fps=float(getattr(bt, "fps", 0.0) or 1.0),
                    boxes=[
                        [round(float(v), 1) for v in box]
                        for box in (getattr(bt, "boxes", []) or [])
                    ],
                    space="source",
                    track_id=getattr(bt, "track_id", None),
                    class_name=getattr(bt, "class_name", "") or "",
                    source=getattr(bt, "source", "") or "template",
                    quality=getattr(bt, "quality", None),
                )
            )
        t_meas = float(getattr(o, "t0", cand.t_start) or cand.t_start)
        gap = dx = None
        if m is not None and fps > 0:
            if m.gap_series:
                gap = downsample_series(
                    m.gap_series,
                    name="gap_px",
                    unit="px",
                    t_start_s=t_meas,
                    t_step_s=1.0 / fps,
                )
            if m.dx_series:
                dx = downsample_series(
                    m.dx_series,
                    name="dx_px",
                    unit="px",
                    t_start_s=t_meas,
                    t_step_s=1.0 / fps,
                )
        out.append(
            PackageMeasurement(
                t_start=cand.t_start,
                t_end=cand.t_end,
                method=(m.method if m is not None else "unavailable"),
                verdict=(m.verdict if m is not None else None),
                impact_detected=bool(m.impact_detected) if m is not None else False,
                gap_px_end=(m.gap_px_end if m is not None else None),
                gap_px_min=(m.gap_px_min if m is not None else None),
                confidence=(m.confidence if m is not None else 0.0),
                available=m is not None,
                measurement_fps=round(fps, 4),
                event_id=by_interval.get((round(cand.t_start, 2), round(cand.t_end, 2))),
                gap_series=gap,
                dx_series=dx,
                box_tracks=tracks,
                notes="；".join(o.notes) + (f"｜{m.notes}" if m is not None and m.notes else ""),
            )
        )
    return out


def _budget(ledger) -> PackageBudget:
    if ledger is None:
        return PackageBudget()
    return PackageBudget(
        calls=ledger.calls,
        calls_budget=ledger.call_budget,
        input_tokens=ledger.input_tokens,
        token_budget=ledger.token_budget,
        output_tokens=ledger.output_tokens,
        cached_windows=ledger.cached_windows,
        degradations=[d.model_dump(mode="json") for d in ledger.degradations],
        skipped_stages=list(ledger.skipped_stages),
        exhausted=ledger.exhausted,
        floor_applied=ledger.floor_applied,
        floor_note=ledger.floor_note,
    )


def _empty_control():
    from ..models.candidate import ControlWindowResult

    return ControlWindowResult()


def _empty_stats():
    from ..models.report import RunStats

    return RunStats()
