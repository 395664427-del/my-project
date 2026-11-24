"""交通流统计编排（spec 013 US1）：全片采样扫描 → 台账 → 截图 → 双语报告 → HUD 视频。

与 001/008 管线并列的**统计型**链路：不做事件定性，产物是台账 + 报告 + 截图。
主线零 token（宪法 II）；检测器来自场景包 smallmodel 声明（可注入替换以便测试）；
台账数字只来自 `perception.stats` 确定性计算（FR-006 / SC-005）。

产物（严格使用平台白名单契约名）：
- `report.zh.md` / `report.en.md` / `report.md`（=请求语言版）
- `frames/`（逐车截图，报告画廊经受权通道加载）
- `video_annotated.mp4`（统计 HUD 标注视频，US2）
- `player_package.json`（最小诚实包：无事件、无管线阶段声明）
- `run_log.json`（参数 / 耗时 / 口径 / 已知局限）
"""

from __future__ import annotations

import json
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

import cv2

from ..i18n import strings as i18n
from ..media.probe import VideoProbeError, probe
from ..models.profile import VideoProfile
from ..perception.stats import LedgerRow, TrackInput, build_ledger, summary_of
from ..scenario.schema import ScenarioPack
from ..timebase import TimeBase


class StatsError(RuntimeError):
    """统计管线不可用/参数不合法——必须明确失败，不得退化成空台账（FR-008）。"""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail


@dataclass
class StatsResult:
    ledger: list[LedgerRow]
    summary: dict
    duration_s: float
    fps: float
    width: int
    height: int
    samples: int
    elapsed_s: float
    notes: list[str]


def _emit_progress(progress_path: Path | None, stage: str, state: str, note: str = "",
                   facts: dict | None = None) -> None:
    """进度行格式与 platform/artifacts.progress_from_jsonl 兼容；失败不抛（辅助信息）。

    **每个阶段必须发射终态（done/failed）**：只发 running 会让平台把已结束的任务
    永远显示成"进行中"（2026-10-26 实测：371 辆车的统计任务完成后阶段条仍是进行中）。
    """
    if not progress_path:
        return
    try:
        p = Path(progress_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        rec = {"stage": stage, "state": state, "ts": time.time(), "note": note}
        if facts:
            rec["facts"] = facts
        with p.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except OSError:
        return


def _default_detector(pack: ScenarioPack, conf_threshold: float):
    """按包声明构建检测器；不可用时抛 StatsError（FR-008 诚实失败）。"""
    from ..perception.detector import YoloXRoadUserDetector
    from ..smallmodel.detector import resolve_model_path

    sm = pack.smallmodel
    path = sm.model_path if (sm is not None and sm.enabled) else "var/models/yolox_s.onnx"
    resolved = resolve_model_path(path)
    if not resolved.exists():
        raise StatsError("model_missing", f"权重不存在：{resolved}")
    det = YoloXRoadUserDetector(str(resolved), conf_threshold=conf_threshold,
                                nms_threshold=0.45)
    if not det.available:
        raise StatsError("model_missing", "; ".join(det.notes) or "YOLOX 加载失败")
    return det


def _class_label(cls: str, lang: str) -> str:
    try:
        return i18n.t(f"stats.class.{cls}", lang)
    except KeyError:
        return cls


def _fmt_stops(row: LedgerRow, lang: str) -> str:
    parts = [f"{s.start_s:.0f}–{s.end_s:.0f}s" for s in row.stop_segments]
    return ("；" if lang == "zh" else "; ").join(parts) if parts else "—"


def render_report(
    rows: list[LedgerRow],
    summary: dict,
    *,
    pack: ScenarioPack,
    lang: str,
    duration_s: float,
    fps: float,
    width: int,
    height: int,
    sample_fps: float,
    elapsed_s: float,
    extra_notes: list[str] | None = None,
) -> str:
    """渲染统计报告（Markdown）。数字全部来自 rows/summary，不含任何模型生成内容。"""
    spec = pack.stats
    zh = lang == "zh"
    L: list[str] = []
    L.append(f"# {i18n.t('stats.report.title', lang)}")
    L.append("")
    L.append(f"> {i18n.t('stats.report.provenance', lang)}")
    L.append("")
    L.append(f"## {i18n.t('stats.report.section.method', lang)}")
    L.append("")
    classes = " / ".join(_class_label(c, lang) for c in spec.count_classes)
    L.append(f"- {i18n.t('stats.method.vehicle_def', lang, classes=classes)}")
    L.append("- " + i18n.t("stats.method.stop_rule", lang, speed_ratio=spec.speed_ratio,
                           merge_gap=spec.merge_gap_s, min_stop=spec.min_stop_s))
    L.append("- " + i18n.t("stats.method.confirmed", lang, min_hits=spec.min_hits,
                           min_dets=spec.min_dets))
    L.append("")
    L.append(f"## {i18n.t('stats.report.section.summary', lang)}")
    L.append("")
    L.append("| " + ("指标" if zh else "Metric") + " | " + ("数值" if zh else "Value") + " |")
    L.append("|---|---|")
    by_class = " / ".join(f"{_class_label(k, lang)} {v}"
                          for k, v in summary["by_class"].items())
    stop_by = " / ".join(f"{_class_label(k, lang)} {v}"
                         for k, v in summary["stopped_by_class"].items())
    if zh:
        L.append(f"| {i18n.t('stats.metric.count', lang)} | **{summary['vehicle_count']}**（{by_class}） |")
        L.append(f"| {i18n.t('stats.metric.stopped', lang, min_stop=spec.min_stop_s)} | "
                 f"**{summary['stopped_count']}**（{stop_by}） |")
        L.append(f"| {i18n.t('stats.metric.moving', lang)} | {summary['moving_only_count']} |")
    else:
        L.append(f"| {i18n.t('stats.metric.count', lang)} | **{summary['vehicle_count']}** ({by_class}) |")
        L.append(f"| {i18n.t('stats.metric.stopped', lang, min_stop=spec.min_stop_s)} | "
                 f"**{summary['stopped_count']}** ({stop_by}) |")
        L.append(f"| {i18n.t('stats.metric.moving', lang)} | {summary['moving_only_count']} |")
    L.append("")
    top = sorted((r for r in rows if r.stopped), key=lambda r: -r.total_stop_s)[:20]
    L.append(f"## {i18n.t('stats.report.section.top', lang, top_n=len(top))}")
    L.append("")
    L.append("| " + " | ".join(i18n.t(f"stats.col.{c}", lang)
                               for c in ("id", "class", "seen", "stop", "total")) + " |")
    L.append("|---|---|---|---|---|")
    for r in top:
        L.append(f"| {r.vehicle_id} | {_class_label(r.class_name, lang)} | "
                 f"{r.first_seen_s:.0f}–{r.last_seen_s:.0f} | {_fmt_stops(r, lang)} | "
                 f"{r.total_stop_s:.0f} |")
    L.append("")
    L.append(f"## {i18n.t('stats.report.section.ledger', lang, count=len(rows))}")
    L.append("")
    for r in rows:
        cls = _class_label(r.class_name, lang)
        seen = f"{r.first_seen_s:.0f}–{r.last_seen_s:.0f}s"
        stops = _fmt_stops(r, lang)
        total = f"{r.total_stop_s:.0f}" if r.stopped else "0"
        if r.crop:
            cap = (f"#{r.vehicle_id:04d} {cls} ｜ {seen}"
                   + (" ｜ " + ("停车" if zh else "stop") + f" {r.total_stop_s:.0f}s" if r.stopped else ""))
            L.append(f"![{cap}](frames/{Path(r.crop).name})")
        line = (f"`#{r.vehicle_id}` {cls} ｜ {('出现' if zh else 'seen')} {seen} ｜ "
                f"{('停车' if zh else 'stop')} {stops}（{('合计' if zh else 'total')} {total}s）｜ "
                f"{('检出' if zh else 'dets')} {r.detections}")
        if r.reviewed_by:
            line += f" ｜ reviewed_by={r.reviewed_by}"
        L.append(line)
        if r.stop_crop:
            cap2 = f"#{r.vehicle_id:04d} " + ("停车段截图" if zh else "stop-segment crop")
            L.append(f"![{cap2}](frames/{Path(r.stop_crop).name})")
    L.append("")
    L.append(f"## {i18n.t('stats.report.section.limits', lang)}")
    L.append("")
    for key in ("stats.limits.queue_miss", "stats.limits.id_fragment",
                "stats.limits.fragments", "stats.limits.no_stop_crop",
                "stats.limits.crop_neighbours"):
        L.append(f"- {i18n.t(key, lang, min_stop=spec.min_stop_s)}")
    for note in extra_notes or []:
        L.append(f"- {note}")
    L.append("")
    meta = (f"{duration_s:.0f}s / {width}×{height} @ {fps:.0f}fps；采样 {sample_fps:.0f}fps；"
            f"耗时 {elapsed_s:.0f}s" if zh else
            f"{duration_s:.0f}s / {width}×{height} @ {fps:.0f}fps; sampled {sample_fps:.0f}fps; "
            f"elapsed {elapsed_s:.0f}s")
    L.append(f"- {meta}")
    return "\n".join(L) + "\n"


def _crop_from(tmp_dir: Path, out_dir: Path, t_s: float, bbox, fps: float, name: str) -> str:
    """从临时采样帧（按 frame_index 命名）裁剪到 out/frames/；返回文件名（失败返回空串）。"""
    frame_index = int(round(t_s * fps))
    fp = tmp_dir / f"f{frame_index:05d}.jpg"
    img = cv2.imread(str(fp))
    if img is None:
        return ""
    h, w = img.shape[:2]
    x, y, bw, bh = bbox
    pad = 0.12
    x1 = int(max(0, x - bw * pad))
    y1 = int(max(0, y - bh * pad))
    x2 = int(min(w, x + bw * (1 + pad)))
    y2 = int(min(h, y + bh * (1 + pad)))
    crop = img[y1:y2, x1:x2]
    if crop.size == 0:
        return ""
    cv2.imwrite(str(out_dir / "frames" / name), crop, [cv2.IMWRITE_JPEG_QUALITY, 92])
    return name


def run_statistics(
    video_path: str | Path,
    *,
    out_dir: str | Path,
    pack: ScenarioPack,
    lang: str = "zh",
    progress_path: str | Path | None = None,
    detector=None,
    render_hud: bool = True,
    adjudicator=None,
    profile: VideoProfile | None = None,
    timebase: TimeBase | None = None,
) -> StatsResult:
    """端到端统计：扫描 → 台账 → 裁图 → 报告（→ HUD 视频，US2）。

    `detector` 可注入（测试用）；默认按包 smallmodel 声明构建 YOLOX。
    `adjudicator`（US4）可注入：签名 `(rows, tracks, crop_dir, lang) -> AdjudicationResult`；
    为 None 时台账不做模型复核（如实标注）。
    `profile`/`timebase`（056 T019）可注入统一素材档案/时基；缺省时快探
    （ffprobe，count_frames=False）并按恒定帧率建时基。**时长/帧数不再取自
    cv2.CAP_PROP_FPS/FRAME_COUNT**（容器声明可能失真，宪法媒体条款）。
    """
    t0 = time.time()
    spec = pack.stats
    if spec is None:
        raise StatsError("pack_invalid", f"场景包 {pack.id} 不是 statistics 模式")
    out = Path(out_dir)
    (out / "frames").mkdir(parents=True, exist_ok=True)
    progress = Path(progress_path) if progress_path else None

    if profile is None:
        try:
            profile = probe(video_path, count_frames=False)
        except VideoProbeError as exc:
            raise StatsError("video_unreadable", str(exc)) from exc
    tb = timebase if timebase is not None else TimeBase.constant_fps(
        profile.fps, profile.n_frames)
    fps = tb.fps
    total = tb.n_frames
    width, height = profile.width, profile.height
    duration_s = tb.duration_s
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise StatsError("video_unreadable", str(video_path))
    if duration_s > spec.max_duration_min * 60.0:
        cap.release()
        raise StatsError(
            "video_too_long",
            f"{duration_s / 60.0:.1f}min > {spec.max_duration_min:.0f}min"
            + ("（分段统计不在 013 范围）" if lang == "zh" else " (segmented stats out of scope)"),
        )
    step = max(1, int(round(fps / spec.sample_fps)))

    if detector is None:
        detector = _default_detector(pack, spec.conf_threshold)

    from ..perception.mot import MultiObjectTracker

    v_tracker = MultiObjectTracker(high_conf=0.5, low_conf=0.12, lost_buffer_s=1.5, max_lost_s=5.0)
    p_tracker = MultiObjectTracker(high_conf=0.5, low_conf=0.12, lost_buffer_s=1.0, max_lost_s=3.0)

    notes: list[str] = []
    samples = 0
    tmp_ctx = tempfile.TemporaryDirectory(prefix="panoptes_stats_")
    tmp_dir = Path(tmp_ctx.name)
    try:
        _emit_progress(progress, "scan", "running", i18n.t("stats.progress.scan", lang))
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
                dets = detector.detect_tiled(frame, t_s=t_s, frame_index=frame_idx,
                                             grid=spec.tiled_grid, overlap=spec.tiled_overlap)
                v_tracker.step(frame, [d for d in dets if d.label in spec.count_classes],
                               t_s=t_s, frame_index=frame_idx)
                p_tracker.step(frame, [d for d in dets if d.label in spec.person_classes],
                               t_s=t_s, frame_index=frame_idx)
                samples += 1
            frame_idx += 1
            if frame_idx >= total:
                break
        cap.release()

        vehicle_tracks: list[TrackInput] = []
        for t in v_tracker.finish():
            pts = [(p.t_s, p.bbox, p.score) for p in t.points if p.detected]
            vehicle_tracks.append(TrackInput(t.track_id, t.class_name, pts))
        person_tracks = [
            {"id": t.track_id, "points": [(p.t_s, p.bbox) for p in t.points if p.detected]}
            for t in p_tracker.finish()
        ]
        _emit_progress(progress, "scan", "done",
                       i18n.t("stats.progress.scanDone", lang, samples=samples,
                              tracks=len(vehicle_tracks)),
                       facts={"samples": samples, "vehicle_tracks": len(vehicle_tracks),
                              "duration_s": round(duration_s, 2)})

        _emit_progress(progress, "ledger", "running", i18n.t("stats.progress.ledger", lang))
        rows = build_ledger(
            vehicle_tracks,
            sample_fps=spec.sample_fps,
            speed_ratio=spec.speed_ratio,
            min_stop_s=spec.min_stop_s,
            merge_gap_s=spec.merge_gap_s,
            min_hits=spec.min_hits,
            min_dets=spec.min_dets,
        )
        summary = summary_of(rows, min_stop_s=spec.min_stop_s)
        calls = 0
        adjudication_note = "not-reviewed"
        if adjudicator is not None:
            adj = adjudicator(rows=rows, tracks=vehicle_tracks,
                              crop_dir=out / "frames", lang=lang)
            calls += adj.calls
            adjudication_note = (f"merged={len(adj.merged_pairs)} "
                                 f"rejected={adj.rejected_pairs} "
                                 f"sample={adj.sample_passed}/{adj.sample_total}")
            notes.extend(adj.notes)
            summary = summary_of(rows, min_stop_s=spec.min_stop_s)

        _emit_progress(progress, "ledger", "done",
                       i18n.t("stats.progress.ledgerDone", lang,
                              vehicles=summary["vehicle_count"],
                              stopped=summary["stopped_count"]),
                       facts={"vehicles": summary["vehicle_count"],
                              "stopped": summary["stopped_count"], "calls": calls})

        _emit_progress(progress, "crops", "running", i18n.t("stats.progress.crops", lang))
        points_by_id = {t.track_id: t.points for t in vehicle_tracks}
        for row in rows:
            pts = points_by_id.get(row.vehicle_id) or []
            if not pts:
                continue
            best = max(pts, key=lambda p: p[1][2] * p[1][3])
            row.crop = _crop_from(tmp_dir, out, best[0], best[1], fps,
                                  f"vehicle_{row.vehicle_id:04d}_{row.class_name}.jpg")
            if row.stopped:
                seg = row.stop_segments[0]
                mid = (seg.start_s + seg.end_s) / 2.0
                cand = [p for p in pts if abs(p[0] - mid) <= 1.0 / spec.sample_fps + 0.01]
                if cand:
                    mid_pt = max(cand, key=lambda p: p[1][2] * p[1][3])
                    row.stop_crop = _crop_from(
                        tmp_dir, out, mid_pt[0], mid_pt[1], fps,
                        f"vehicle_{row.vehicle_id:04d}_{row.class_name}_stop.jpg")
        crops = sum(1 for r in rows if r.crop)
        _emit_progress(progress, "crops", "done",
                       i18n.t("stats.progress.cropsDone", lang, crops=crops),
                       facts={"crops": crops})

        notes.append(i18n.t("stats.limits.queue_miss", lang))
        notes.append(i18n.t("stats.limits.id_fragment", lang))
        if summary["vehicle_count"] == 0:
            notes.append(i18n.t("stats.limits.zero_detections", lang))

        elapsed = time.time() - t0
        report_kwargs = dict(pack=pack, lang=lang, duration_s=duration_s, fps=fps,
                             width=width, height=height, sample_fps=spec.sample_fps,
                             elapsed_s=elapsed, extra_notes=notes)

        _emit_progress(progress, "report", "running", i18n.t("stats.progress.report", lang))
        zh_md = render_report(rows, summary, **report_kwargs)
        (out / "report.zh.md").write_text(zh_md, encoding="utf-8")
        (out / "report.en.md").write_text(
            render_report(rows, summary, **{**report_kwargs, "lang": "en"}), encoding="utf-8")
        (out / "report.md").write_text(zh_md, encoding="utf-8")
        (out / "ledger.json").write_text(
            json.dumps([r.as_dict() for r in rows], ensure_ascii=False, indent=1),
            encoding="utf-8")
        _emit_progress(progress, "report", "done",
                       i18n.t("stats.progress.reportDone", lang),
                       facts={"langs": 2})

        hud_note = ""
        hud_reason = ""
        if render_hud:
            _emit_progress(progress, "hud", "running", i18n.t("stats.progress.hud", lang))
            try:
                from .render_stats_video import render_stats_video

                hud_notes = render_stats_video(
                    video_path, fps=fps, width=width, height=height,
                    rows=rows, points_by_id=points_by_id, person_tracks=person_tracks,
                    spec=spec, lang=lang, out_path=out / "video_annotated.mp4")
                notes.extend(hud_notes)
                hud_note = "rendered"
            except Exception as exc:  # noqa: BLE001 - HUD 失败不让台账作废，但要留痕
                hud_reason = type(exc).__name__
                notes.append(f"HUD render failed: {hud_reason}: {exc}")
                hud_note = f"failed: {hud_reason}"
            # HUD 失败仍以 failed 阶段收口：产物可用但标注视频确实没渲染出来，
            # 让界面如实看到"这一步失败了"，而不是永远停在 running。
            if hud_note == "rendered":
                _emit_progress(progress, "hud", "done",
                               i18n.t("stats.progress.hudDone", lang),
                               facts={"hud": "rendered"})
            else:
                _emit_progress(progress, "hud", "failed",
                               i18n.t("stats.progress.hudFailed", lang,
                                      reason=hud_reason),
                               facts={"hud": hud_note})

        (out / "run_log.json").write_text(json.dumps({
            "tool": "panoptes stats (013 flow_stats)",
            "provenance": "deterministic statistics; not event detection; no P0-P6 pipeline",
            "pack": pack.id,
            "lang": lang,
            "calls": calls,
            "adjudication": adjudication_note,
            "params": {
                "sample_fps": spec.sample_fps, "tiled_grid": spec.tiled_grid,
                "conf_threshold": spec.conf_threshold, "speed_ratio": spec.speed_ratio,
                "min_stop_s": spec.min_stop_s, "merge_gap_s": spec.merge_gap_s,
                "min_hits": spec.min_hits, "min_dets": spec.min_dets,
                "count_classes": spec.count_classes, "person_classes": spec.person_classes,
                "rider_policy": spec.rider_policy,
            },
            "summary": summary,
            "video": {"duration_s": round(duration_s, 2), "fps": fps, "width": width,
                      "height": height, "samples": samples},
            "outputs": {"report_langs": ["zh", "en"], "crops": sum(1 for r in rows if r.crop),
                        "hud": hud_note},
        }, ensure_ascii=False, indent=1))

        (out / "player_package.json").write_text(json.dumps({
            "lang": lang,
            "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "scenario_pack": pack.id,
            "video": {"uri": Path(str(video_path)).name, "duration_s": round(duration_s, 2),
                      "fps": fps, "width": width, "height": height,
                      "n_frames": total},
            "events": [], "windows": [], "spikes": [],
            "budget": {"calls": 0, "calls_budget": 0, "input_tokens": 0,
                       "token_budget": 0, "cached_windows": 0, "degradations": 0},
            "stub_generated": False,
            "provenance": "statistics; deterministic ledger; no P0-P6 pipeline stages",
            "notes": ["统计型任务：无事件结论；管线阶段条显示待执行是事实"],
        }, ensure_ascii=False, indent=1))

        elapsed = time.time() - t0
        _emit_progress(progress, "end", "done", f"{summary['vehicle_count']} vehicles")
        return StatsResult(ledger=rows, summary=summary, duration_s=duration_s, fps=fps,
                           width=width, height=height, samples=samples, elapsed_s=elapsed,
                           notes=notes)
    except BaseException as exc:
        # 失败也必须留终态：否则平台把任务标 failed、阶段却停在 running，
        # 界面同时出现"失败"和"进行中"两个互相矛盾的结论。
        if not isinstance(exc, (KeyboardInterrupt, SystemExit)):
            _emit_progress(progress, "end", "failed", f"{type(exc).__name__}: {exc}"[:200])
        raise
    finally:
        tmp_ctx.cleanup()
