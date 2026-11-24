"""区域闯入监测编排管线（spec 014，US1/US2/US4）。

与 stats_pipeline（013）同构的确定性管线：采样扫描（切片检测 + 跟踪）→ 区域
状态机（perception/zone 纯函数）→ 列车免费信号（signals/train_presence）→
区间裁决（US4，可注入）→ 事件取证截图（裁剪 + 全景成对）→ 双语巡检记录 →
run_dir 产物。事件数字只来自确定性管线，大模型不生成事件、不计数（宪法 III）。

产物白名单复用（research R8）：`video_annotated.mp4` / `frames/` / `report.*.md`
/ `run_log.json` / `player_package.json` —— 播放源切换与报告画廊零改动。
"""

from __future__ import annotations

import json
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

from ..i18n import strings as i18n
from ..media.probe import VideoProbeError, probe
from ..models.profile import VideoProfile
from ..perception.zone import event_train_state, events_from_track, point_in_zone
from ..scenario.schema import ScenarioPack
from ..signals.train_presence import TrainSignalParams, propose_intervals
from ..timebase import TimeBase

VIDEO_W, VIDEO_H = 1280, 720
"""区域多边形的标准坐标系；与源分辨率不同时等比换算（data-model.md）。"""


class ZoneError(RuntimeError):
    """监测管线不可用——必须明确失败，不得退化到"无事件"继续跑（宪法 V）。"""

    def __init__(self, code: str, detail: str):
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail


@dataclass
class ZoneResult:
    events: list[dict] = field(default_factory=list)
    tracks: list[dict] = field(default_factory=list)
    train_intervals: list[dict] = field(default_factory=list)
    signal_curve: list[list] = field(default_factory=list)
    duration_s: float = 0.0
    fps: float = 0.0
    width: int = 0
    height: int = 0
    samples: int = 0
    elapsed_s: float = 0.0
    calls: int = 0
    notes: list[str] = field(default_factory=list)


def _emit_progress(progress_path: Path | None, stage: str, state: str, note: str,
                   facts: dict | None = None) -> None:
    """**每个阶段必须发射终态（done/failed）**：只发 running 会让平台把已结束的
    任务永远显示成"进行中"（2026-10-26 实测：0 事件的监测任务完成后阶段条仍停在
    进行中，与"结束 完成"自相矛盾）。"""
    if not progress_path:
        return
    try:
        rec = {"stage": stage, "state": state, "ts": time.time(), "note": note}
        if facts:
            rec["facts"] = facts
        with open(progress_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except OSError:
        return


def _default_detector(pack: ScenarioPack, conf_threshold: float):
    from ..perception.detector import YoloXRoadUserDetector
    from ..smallmodel.detector import resolve_model_path

    sm = pack.smallmodel
    path = sm.model_path if (sm is not None and sm.enabled) else "var/models/yolox_s.onnx"
    resolved = resolve_model_path(path)
    if not resolved.exists():
        raise ZoneError("model_missing", f"权重不存在：{resolved}")
    det = YoloXRoadUserDetector(str(resolved), conf_threshold=conf_threshold,
                                nms_threshold=0.45)
    if not det.available:
        raise ZoneError("model_missing", "; ".join(det.notes) or "YOLOX 加载失败")
    return det


def _scale_polygons(zones: list[dict], width: int, height: int) -> list[dict]:
    """区域多边形从 1280×720 标准系等比换算到源分辨率。"""
    sx, sy = width / VIDEO_W, height / VIDEO_H
    out = []
    for z in zones:
        poly = [(x * sx, y * sy) for x, y in z["polygon"]]
        out.append({"name": z["name"], "polygon": poly})
    return out


def _crop_and_context(tmp_dir: Path, out_dir: Path, t_s: float, fps: float,
                      bbox, name: str) -> tuple[str, str]:
    """入区帧裁剪 + 全景帧成对取证；返回 (crop_name, context_name)，失败返回空串。"""
    frame_index = int(round(t_s * fps))
    fp = tmp_dir / f"f{frame_index:05d}.jpg"
    img = cv2.imread(str(fp))
    if img is None:
        return "", ""
    h, w = img.shape[:2]
    cv2.imwrite(str(out_dir / "frames" / name.replace(".crop.jpg", "_ctx.jpg")),
                img, [cv2.IMWRITE_JPEG_QUALITY, 90])
    x, y, bw, bh = bbox
    pad = 0.35
    x1, y1 = int(max(0, x - bw * pad)), int(max(0, y - bh * pad))
    x2, y2 = int(min(w, x + bw * (1 + pad))), int(min(h, y + bh * (1 + pad)))
    crop = img[y1:y2, x1:x2]
    if crop.size == 0:
        return "", name.replace(".crop.jpg", "_ctx.jpg")
    crop_name = name
    cv2.imwrite(str(out_dir / "frames" / crop_name), crop,
                [cv2.IMWRITE_JPEG_QUALITY, 92])
    return crop_name, name.replace(".crop.jpg", "_ctx.jpg")


def _fmt_interval(r: dict, lang: str) -> str:
    """区间标签 + 未复核原因 + 模型原话（031 FR-004：无原话只能进已知局限）。"""
    key = {True: "zone.train.confirmed", False: "zone.train.rejected",
           None: "zone.train.unreviewed"}[r["confirmed"]]
    label = i18n.t(key, lang)
    reason = r.get("verdict_how") if r.get("confirmed") is None else None
    detail = ""
    if reason:
        rkey = f"verdict.reason.{reason}"
        try:
            detail = "，" + i18n.t(rkey, lang)
        except KeyError:
            detail = f"，{reason}"
    span = f"{r['start']}–{r['end']}s（{label}{detail}）" if lang == "zh" else \
        f"{r['start']}-{r['end']}s ({label}{detail})"
    quote = str(r.get("model_quote") or "").strip().replace("\n", " ")
    if quote:
        tag = "原话" if lang == "zh" else "quote"
        span += f"｜{tag}：{quote[:48]}" if lang == "zh" else f" | {tag}: {quote[:48]}"
    return span


class _StitchedView:
    """把拼接结果适配成原 Track 接口（points/class_name/hits/track_id）。"""

    __slots__ = ("points", "class_name", "track_id", "_hits")

    def __init__(self, group) -> None:
        self.points = group.points
        self.class_name = "person"
        self.track_id = group.track_id
        self._hits = group.hits

    @property
    def hits(self) -> int:
        return self._hits


def render_zone_report(
    events: list[dict],
    tracks: list[dict],
    train_intervals: list[dict],
    *,
    pack: ScenarioPack,
    lang: str,
    duration_s: float,
    fps: float,
    width: int,
    height: int,
    samples: int,
    elapsed_s: float,
    zones: list[dict],
    extra_notes: list[str] | None = None,
    llm: dict | None = None,
    merge_info: dict | None = None,
) -> str:
    """渲染巡检记录（Markdown）。数字全部来自 events/tracks，不含任何模型生成内容。"""
    spec = pack.zone
    zh = lang == "zh"
    L: list[str] = []
    rail = getattr(pack, "id", "") == "rail_intrusion"
    L.append(f"# {i18n.t('zone.report.title.rail' if rail else 'zone.report.title', lang)}")
    L.append("")
    L.append(f"> {i18n.t('zone.report.provenance.rail' if rail else 'zone.report.provenance', lang)}")
    zone_names = [str(z.get("name") or "") for z in (zones or []) if isinstance(z, dict)]
    if rail and any(name.startswith("track_band_default") for name in zone_names):
        L.append("")
        L.append("> " + i18n.t("zone.report.default_band", lang,
                               zone=", ".join(n for n in zone_names if n)))
    L.append("")
    if llm and llm.get("available"):
        L.append(i18n.t("zone.report.reviewed", lang, model=llm.get("model") or "—"))
    else:
        L.append(i18n.t("zone.report.not_reviewed", lang))
    L.append("")
    L.append(f"## {i18n.t('zone.report.section.summary', lang)}")
    L.append("")
    n_conf = sum(1 for e in events if e["train_state"] == "confirmed")
    n_susp = sum(1 for e in events if e["train_state"] == "suspected")
    # 031 FR-002：未复核与已否决必须分开统计，绝不把"没看完"算成"已排除"
    n_iv_conf = sum(1 for r in train_intervals if r.get("confirmed") is True)
    n_iv_rej = sum(1 for r in train_intervals if r.get("confirmed") is False)
    n_iv_unrev = sum(1 for r in train_intervals if r.get("confirmed") is None)
    max_dwell = max((e["dwell_s"] for e in events), default=0.0)
    L.append(f"- {i18n.t('zone.metric.duration', lang)}：**{duration_s:.1f}s**"
             if zh else f"- {i18n.t('zone.metric.duration', lang)}: **{duration_s:.1f}s**")
    L.append(f"- {i18n.t('zone.metric.samples', lang)}：{samples}"
             if zh else f"- {i18n.t('zone.metric.samples', lang)}: {samples}")
    L.append(f"- {i18n.t('zone.metric.tracks', lang)}：**{len(tracks)}**"
             if zh else f"- {i18n.t('zone.metric.tracks', lang)}: **{len(tracks)}**")
    if merge_info and merge_info.get("merged_away"):
        L.append("- " + i18n.t("zone.metric.tracks_merged", lang,
                               raw=merge_info.get("tracks_raw", 0),
                               kept=merge_info.get("tracks_merged", 0),
                               away=merge_info.get("merged_away", 0)))
    L.append(f"- {i18n.t('zone.metric.events', lang)}：**{len(events)}**"
             if zh else f"- {i18n.t('zone.metric.events', lang)}: **{len(events)}**")
    L.append(f"- {i18n.t('zone.metric.train_risk', lang)}：**{n_conf}**"
             if zh else f"- {i18n.t('zone.metric.train_risk', lang)}: **{n_conf}**")
    L.append(f"- {i18n.t('zone.metric.train_suspect', lang)}：{n_susp}"
             if zh else f"- {i18n.t('zone.metric.train_suspect', lang)}: {n_susp}")
    L.append(f"- {i18n.t('zone.metric.max_dwell', lang)}：{max_dwell:.1f}s"
             if zh else f"- {i18n.t('zone.metric.max_dwell', lang)}: {max_dwell:.1f}s")
    iv_txt = "；".join(_fmt_interval(r, lang) for r in train_intervals) if train_intervals \
        else i18n.t("zone.train.note_none", lang)
    L.append(f"- {i18n.t('zone.report.section.train', lang)}：{iv_txt}")
    L.append(
        f"- 区间复核：确认 **{n_iv_conf}** / 否决 **{n_iv_rej}** / 未复核 **{n_iv_unrev}**"
        if zh else
        f"- Interval review: confirmed **{n_iv_conf}** / rejected **{n_iv_rej}** / "
        f"not reviewed **{n_iv_unrev}**")
    if n_iv_unrev:
        L.append(f"  > {i18n.t('verdict.note.unreviewed_not_nothing', lang)}")
    L.append("")
    L.append(f"## {i18n.t('zone.report.section.timeline', lang)}")
    L.append("")
    cols = ("no", "zone", "track", "enter", "exit", "dwell", "train", "max_h", "conf")
    L.append("| " + " | ".join(i18n.t(f"zone.col.{c}", lang) for c in cols) + " |")
    L.append("|" + "---|" * len(cols))
    for i, e in enumerate(events, 1):
        risk = i18n.t(f"zone.risk.{e['train_state'] or 'none'}", lang)
        L.append(
            f"| {i} | {e['zone']} | {e['track_id']} | {e['t_enter']}s | {e['t_exit']}s "
            f"| {e['dwell_s']}s | {risk} | {e['max_h_px']} | {e['max_conf']} |")
    L.append("")
    L.append(f"## {i18n.t('zone.report.section.evidence', lang)}")
    L.append("")
    for e in events:
        if e.get("context_frame"):
            cap = (f"{e['zone']} t={e['t_enter']}s " + ("全景" if zh else "context"))
            L.append(f"![{cap}](frames/{Path(e['context_frame']).name})")
        if e.get("crop"):
            cap = (f"{e['zone']} t={e['t_enter']}s " + ("人员裁剪" if zh else "person crop"))
            L.append(f"![{cap}](frames/{Path(e['crop']).name})")
        if e.get("train_crop"):
            cap = (f"{e['zone']} t={e['t_peak']}s " + ("列车同框" if zh else "train overlap"))
            L.append(f"![{cap}](frames/{Path(e['train_crop']).name})")
    L.append("")
    L.append(f"## {i18n.t('zone.report.section.limits', lang)}")
    L.append("")
    for key in ("zone.limit.fixed_camera", "zone.limit.min_height",
                "zone.limit.id_fragmentation", "zone.limit.train_initial"):
        L.append(f"- {i18n.t(key, lang)}")
    # 031 FR-004：有结论但缺原话 → 只能进"已知局限"
    for r in train_intervals:
        if r.get("confirmed") is not None and not str(r.get("model_quote") or "").strip():
            span = f"{r['start']}–{r['end']}s" if zh else f"{r['start']}-{r['end']}s"
            L.append(f"- {span} " + i18n.t("verdict.note.evidence_missing", lang))
    for note in extra_notes or []:
        L.append(f"- {note}")
    L.append("")
    meta = (f"{duration_s:.0f}s / {width}×{height} @ {fps:.0f}fps；采样 {spec.sample_fps:.0f}fps；"
            f"区域 {len(zones)} 个；耗时 {elapsed_s:.0f}s" if zh else
            f"{duration_s:.0f}s / {width}×{height} @ {fps:.0f}fps; sampled {spec.sample_fps:.0f}fps; "
            f"{len(zones)} zone(s); elapsed {elapsed_s:.0f}s")
    L.append(f"- {meta}")
    return "\n".join(L) + "\n"


def run_zone_monitoring(
    video_path: str | Path,
    *,
    zones: list[dict],
    out_dir: str | Path,
    pack: ScenarioPack,
    lang: str = "zh",
    progress_path: str | Path | None = None,
    detector=None,
    render_hud: bool = True,
    adjudicator=None,
    preset_intervals: list[dict] | None = None,
    profile: VideoProfile | None = None,
    timebase: TimeBase | None = None,
) -> ZoneResult:
    """端到端区域闯入监测。

    `zones`：`[{"name", "polygon": [[x,y],...]}]`（1280×720 标准系）；缺失即
    `zones_missing` 诚实失败（FR-012）。
    `detector` 可注入（测试用）；`adjudicator`（US4）可注入：签名
    `(intervals, frame_loader, lang) -> None`，直接修改 intervals 的 confirmed 态。
    `preset_intervals`：预置候选区间（测试用，跳过免费信号）。
    `profile`/`timebase`（056 T019）可注入统一素材档案/时基；缺省时快探
    （ffprobe，count_frames=False）。**时长/帧数不再取自 cv2 容器声明**。
    """
    t0 = time.time()
    spec = pack.zone
    if spec is None or pack.analysis_mode != "monitoring":
        raise ZoneError("pack_invalid", f"场景包 {pack.id} 不是 monitoring 模式")
    if not zones:
        raise ZoneError("zones_missing", i18n.t("zone.error.zones_missing", lang))
    out = Path(out_dir)
    (out / "frames").mkdir(parents=True, exist_ok=True)
    progress = Path(progress_path) if progress_path else None
    notes: list[str] = []

    if profile is None:
        try:
            profile = probe(video_path, count_frames=False)
        except VideoProbeError as exc:
            raise ZoneError("video_unreadable", str(exc)) from exc
    tb = timebase if timebase is not None else TimeBase.constant_fps(
        profile.fps, profile.n_frames)
    fps = tb.fps
    total = tb.n_frames
    width, height = profile.width, profile.height
    duration_s = tb.duration_s
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise ZoneError("video_unreadable", str(video_path))
    if duration_s > spec.max_duration_min * 60.0:
        cap.release()
        raise ZoneError(
            "video_too_long",
            f"{duration_s / 60.0:.1f}min > {spec.max_duration_min:.0f}min"
            + ("（分段监测不在 014 范围）" if lang == "zh" else " (segmented monitoring out of scope)"),
        )
    step = max(1, int(round(fps / spec.sample_fps)))
    scaled = _scale_polygons(zones, width, height)

    if detector is None:
        detector = _default_detector(pack, spec.conf_threshold)

    from ..perception.mot import MultiObjectTracker

    tracker = MultiObjectTracker(high_conf=spec.track_high_conf)
    mog = cv2.createBackgroundSubtractorMOG2(history=120, varThreshold=25,
                                             detectShadows=False)

    samples = 0
    signal_curve: list[list] = []
    tmp_ctx = tempfile.TemporaryDirectory(prefix="panoptes_zone_")
    tmp_dir = Path(tmp_ctx.name)
    try:
        _emit_progress(progress, "scan", "running", i18n.t("zone.progress.scan", lang))
        frame_idx = 0
        while True:
            ok = cap.grab()
            if not ok:
                break
            if frame_idx % step == 0:
                ok, frame = cap.retrieve()
                if not ok:
                    break
                t_s = tb.frame_to_seconds(frame_idx)
                cv2.imwrite(str(tmp_dir / f"f{frame_idx:05d}.jpg"), frame,
                            [cv2.IMWRITE_JPEG_QUALITY, 90])
                # 免费信号：前景占比 + 最大连通块宽比（640×360 上计算，宪法 II）
                small = cv2.resize(frame, (640, 360))
                fg = mog.apply(small)
                frac = float((fg > 200).mean())
                blob_w = 0.0
                if frac > 0.01:
                    cnts, _ = cv2.findContours((fg > 200).astype(np.uint8),
                                               cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
                    if cnts:
                        c = max(cnts, key=cv2.contourArea)
                        blob_w = cv2.boundingRect(c)[2] / 640.0
                signal_curve.append([round(t_s, 2), round(frac, 3), round(blob_w, 2)])
                def _keep_person(d) -> bool:
                    # 尺寸条件置信：近场大框本应看得清，低分多半是绿植/背景杂物；
                    # 远场小框保留低阈值（几十像素的人本来就只能检出 0.15–0.3）。
                    need = spec.conf_threshold
                    if spec.large_box_conf_boost > 0 and d.bbox[3] >= spec.large_box_h_px:
                        need = min(0.9, need + spec.large_box_conf_boost)
                    return d.label in spec.person_classes and d.bbox[3] >= spec.min_bbox_h \
                        and float(d.confidence) >= need

                dets = [d for d in detector.detect_tiled(
                            frame, t_s=t_s, frame_index=frame_idx,
                            grid=spec.tile_grid, overlap=spec.tile_overlap)
                        if _keep_person(d)]
                tracker.step(frame, dets, t_s=t_s, frame_index=frame_idx)
                samples += 1
            frame_idx += 1
            if frame_idx >= total:
                break
        cap.release()
        _emit_progress(progress, "scan", "done",
                       i18n.t("zone.progress.scanDone", lang, samples=samples),
                       facts={"samples": samples, "duration_s": round(duration_s, 2)})

        _emit_progress(progress, "ledger", "running", i18n.t("zone.progress.ledger", lang))
        # 列车候选区间：免费信号提议（或测试预置），统一 unreviewed 态进入风险分级
        if preset_intervals is not None:
            train_intervals = [dict(r) for r in preset_intervals]
        else:
            params = TrainSignalParams(fg_frac=spec.train_fg_frac,
                                       blob_w_frac=spec.train_blob_w_frac,
                                       min_s=spec.train_min_s,
                                       merge_gap_s=spec.train_merge_gap_s,
                                       warmup_s=spec.train_warmup_s)
            cands = propose_intervals([(t, fg, bw) for t, fg, bw in signal_curve], params)
            train_intervals = [
                {"start": round(c.start_s, 2), "end": round(c.end_s, 2),
                 "peak_fg": c.peak_fg, "peak_t": round(c.peak_t, 2),
                 "peak_frame_idx": None, "confirmed": None, "model_quote": "",
                 "model": "", "calls": 0}
                for c in cands]
            for r in train_intervals:
                r["peak_frame_idx"] = int(round(r["peak_t"] * fps))

        tolerance = spec.risk_tolerance_s

        def risk_fn(t: float) -> str:
            return event_train_state(t, t, train_intervals, tolerance)

        tracks_out: list[dict] = []
        events: list[dict] = []
        points_by_id: dict[int, list] = {}
        from ..perception.stitch import merge_concurrent, merge_stats, stitch_tracks

        all_tracks = [t for t in tracker.finish()
                      if t.class_name in spec.person_classes and t.hits >= spec.min_hits]
        raw_count = len(all_tracks)
        # 2fps 远场小目标会把一个人拆成多条轨迹（实测 19s 视频 20 条 ≈ 少量真人）。
        # 事后拼接：时间/位置/尺度连续的两段判为同一主体，报告同时给原始与合并后计数。
        stitched = stitch_tracks(all_tracks,
                                 max_gap_s=spec.stitch_max_gap_s,
                                 max_dist_ratio=spec.stitch_max_dist_ratio,
                                 size_ratio=spec.stitch_size_ratio)
        # 第二遍：合并**同时存在且位置重合**的重复轨（切片检测容易出现整体框+局部框）
        stitched = merge_concurrent(stitched, min_overlap_s=0.5,
                                    dist_ratio=spec.stitch_concurrent_dist_ratio)
        for group in stitched:
            tr = _StitchedView(group)
            if tr.hits < spec.min_hits:
                continue
            in_zone = [
                any(point_in_zone((p.bbox[0] + p.bbox[2] / 2, p.bbox[1] + p.bbox[3]),
                                  z["polygon"]) for z in scaled)
                for p in tr.points
            ]
            seq = list(zip((p.t_s for p in tr.points), in_zone, strict=True))
            evs = events_from_track(seq, min_dwell_s=spec.min_dwell_s,
                                    merge_gap_samples=spec.merge_gap_samples,
                                    risk_fn=risk_fn)
            points_by_id[tr.track_id] = [
                (p.t_s, p.bbox, p.detected, inz)
                for p, inz in zip(tr.points, in_zone, strict=True)]
            det_pts = [p for p in tr.points if p.detected]
            t_out = {
                "track_id": tr.track_id, "hits": tr.hits,
                "t_first": round(tr.points[0].t_s, 2),
                "t_last": round(tr.points[-1].t_s, 2),
                "max_h_px": round(max(p.bbox[3] for p in det_pts), 1) if det_pts else 0.0,
                "max_conf": round(max(p.score for p in det_pts), 2) if det_pts else 0.0,
                "in_zone_samples": sum(in_zone),
                "events": evs,
            }
            tracks_out.append(t_out)
            for k, e in enumerate(evs, 1):
                zone_name = next(
                    (z["name"] for z in scaled
                     if point_in_zone(_feet_at(tr, e["t_enter"]), z["polygon"])),
                    scaled[0]["name"])
                events.append(dict(
                    e, event_id=f"{zone_name}_{tr.track_id}_{k}", zone=zone_name,
                    track_id=tr.track_id,
                    max_h_px=t_out["max_h_px"], max_conf=t_out["max_conf"],
                    train_state=e["train_state"]))

        _apply_train_states(events, train_intervals, tolerance)
        _emit_progress(progress, "ledger", "done",
                       i18n.t("zone.progress.ledgerDone", lang, events=len(events),
                              tracks=len(tracks_out)),
                       facts={"events": len(events), "tracks": len(tracks_out),
                              "train_intervals": len(train_intervals)})

        _emit_progress(progress, "crops", "running", i18n.t("zone.progress.crops", lang))
        calls = 0
        llm_model = ""
        if adjudicator is not None and train_intervals:
            adj = adjudicator(intervals=train_intervals,
                              video_path=str(video_path), fps=fps, lang=lang)
            calls += adj.get("calls", 0) if isinstance(adj, dict) else 0
            llm_model = adj.get("model", "") if isinstance(adj, dict) else ""
            notes.extend(adj.get("notes", []) if isinstance(adj, dict) else [])
            _apply_train_states(events, train_intervals, tolerance)
            for tr in tracks_out:
                for e in tr["events"]:
                    e["train_state"] = event_train_state(
                        e["t_enter"], e["t_exit"], train_intervals, tolerance)

        for e in events:
            tr_obj = next(t for t in all_tracks if t.track_id == e["track_id"])
            enter_pt = next((p for p in tr_obj.points
                             if abs(p.t_s - e["t_enter"]) < 1e-6 and p.detected),
                            next(p for p in tr_obj.points if p.detected))
            base = f"zone_{e['zone']}_{e['track_id']:04d}_enter_t{e['t_enter']:.1f}"
            crop, ctx = _crop_and_context(tmp_dir, out, enter_pt.t_s, fps,
                                          enter_pt.bbox, f"{base}.crop.jpg")
            e["crop"], e["context_frame"] = crop, ctx
            e["t_peak"] = e["t_exit"]
            if e["train_state"]:
                peak = next((p for p in tr_obj.points
                             if abs(p.t_s - e["t_exit"]) < 1e-6 and p.detected), enter_pt)
                e["train_crop"] = _crop_and_context(
                    tmp_dir, out, peak.t_s, fps, peak.bbox,
                    f"{base}_train.crop.jpg")[0]
        crops = sum(1 for e in events if e.get("crop"))
        _emit_progress(progress, "crops", "done",
                       i18n.t("zone.progress.cropsDone", lang, crops=crops, calls=calls),
                       facts={"crops": crops, "calls": calls})

        elapsed = time.time() - t0
        _emit_progress(progress, "report", "running", i18n.t("zone.progress.report", lang))
        llm_info = {"available": calls > 0, "model": llm_model, "calls": calls}
        report_kwargs = dict(pack=pack, lang=lang, duration_s=duration_s, fps=fps,
                             width=width, height=height, samples=samples,
                             elapsed_s=elapsed, zones=zones, extra_notes=notes,
                             llm=llm_info,
                             merge_info=merge_stats(raw_count, len(tracks_out)))
        zh_md = render_zone_report(events, tracks_out, train_intervals, **report_kwargs)
        (out / "report.zh.md").write_text(zh_md, encoding="utf-8")
        (out / "report.en.md").write_text(
            render_zone_report(events, tracks_out, train_intervals,
                               **{**report_kwargs, "lang": "en"}), encoding="utf-8")
        (out / "report.md").write_text(zh_md, encoding="utf-8")
        (out / "ledger.json").write_text(json.dumps({
            "video": Path(str(video_path)).name,
            "zones": zones, "config": json.loads(spec.model_dump_json()),
            "samples": samples, "signal_curve": signal_curve,
            "train_intervals": train_intervals,
            "tracks": tracks_out, "events": events,
            "llm": llm_info, "notes": notes,
        }, ensure_ascii=False, indent=1), encoding="utf-8")
        _emit_progress(progress, "report", "done",
                       i18n.t("zone.progress.reportDone", lang),
                       facts={"langs": 2})

        hud_note = ""
        if render_hud:
            _emit_progress(progress, "hud", "running", i18n.t("zone.progress.hud", lang))
            try:
                from .render_zone_video import render_zone_video

                hud_notes = render_zone_video(
                    video_path, fps=fps, width=width, height=height,
                    events=events, tracks=tracks_out, points_by_id=points_by_id,
                    zones=scaled, train_intervals=train_intervals, spec=spec,
                    lang=lang, out_path=out / "video_annotated.mp4")
                notes.extend(hud_notes)
                hud_note = "rendered"
                _emit_progress(progress, "hud", "done",
                               i18n.t("zone.progress.hudDone", lang),
                               facts={"hud": "rendered"})
            except Exception as exc:  # noqa: BLE001 - HUD 失败不让事件作废，但要留痕
                notes.append(f"HUD render failed: {type(exc).__name__}: {exc}")
                hud_note = f"failed: {type(exc).__name__}"
                _emit_progress(progress, "hud", "failed",
                               i18n.t("zone.progress.hudFailed", lang,
                                      reason=type(exc).__name__),
                               facts={"hud": hud_note})

        (out / "run_log.json").write_text(json.dumps({
            "tool": "panoptes zone (014 zone_intrusion)",
            "provenance": "zone intrusion monitoring; deterministic events; no P0-P6 pipeline",
            "pack": pack.id, "lang": lang, "calls": calls,
            "params": json.loads(spec.model_dump_json()),
            "zones": zones,
            "summary": {"events": len(events),
                        "train_risk": sum(1 for e in events if e["train_state"] == "confirmed"),
                        "train_suspect": sum(1 for e in events if e["train_state"] == "suspected"),
                        "max_dwell_s": max((e["dwell_s"] for e in events), default=0.0),
                        "persons": len(tracks_out)},
            "video": {"duration_s": round(duration_s, 2), "fps": fps, "width": width,
                      "height": height, "samples": samples},
            "outputs": {"report_langs": ["zh", "en"], "crops": sum(1 for e in events if e["crop"]),
                        "hud": hud_note},
        }, ensure_ascii=False, indent=1), encoding="utf-8")

        (out / "player_package.json").write_text(json.dumps({
            "lang": lang,
            "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "scenario_pack": pack.id,
            "video": {"uri": Path(str(video_path)).name, "duration_s": round(duration_s, 2),
                      "fps": fps, "width": width, "height": height, "n_frames": total},
            "events": [], "windows": [], "spikes": [],
            "budget": {"calls": calls, "calls_budget": spec.max_adjudication_intervals,
                       "input_tokens": 0, "token_budget": 0, "cached_windows": 0,
                       "degradations": 0},
            "stub_generated": False,
            "provenance": "monitoring; deterministic zone events; no P0-P6 pipeline stages",
            "notes": ["监测型任务：闯入事件时间线，无事故结论；管线阶段条显示待执行是事实"],
        }, ensure_ascii=False, indent=1), encoding="utf-8")

        elapsed = time.time() - t0
        _emit_progress(progress, "end", "done", f"{len(events)} events")
        return ZoneResult(events=events, tracks=tracks_out,
                          train_intervals=train_intervals, signal_curve=signal_curve,
                          duration_s=duration_s, fps=fps, width=width, height=height,
                          samples=samples, elapsed_s=elapsed, calls=calls, notes=notes)
    except BaseException as exc:
        # 失败也必须留终态：否则平台把任务标 failed、阶段却停在 running，
        # 界面同时出现"失败"和"进行中"两个互相矛盾的结论。
        if not isinstance(exc, (KeyboardInterrupt, SystemExit)):
            _emit_progress(progress, "end", "failed", f"{type(exc).__name__}: {exc}"[:200])
        raise
    finally:
        tmp_ctx.cleanup()


def _feet_at(track_obj, t_s: float):
    """取轨迹上最接近 t_s 的检出点，返回其脚点坐标。"""
    p = min(track_obj.points, key=lambda p: abs(p.t_s - t_s))
    return (p.bbox[0] + p.bbox[2] / 2, p.bbox[1] + p.bbox[3])


def _apply_train_states(events: list[dict], runs: list[dict], tolerance: float) -> None:
    """裁决后统一重算事件列车状态（FR-008；原型踩坑：先算后裁会留过期状态）。"""
    for e in events:
        e["train_state"] = event_train_state(e["t_enter"], e["t_exit"], runs, tolerance)
        if not e["train_state"]:
            e.pop("train_crop", None)
