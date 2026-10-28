"""P4 定量验证：零 token 的本地测量收口（设计文档 §4 P4）。

**这是平台的独门点**：模型会看走眼，测量不会。位移曲线 + 相对位移 + 间隙曲线给出
不依赖模型口供的硬数据；"碰撞 = 冲击型转折 **且** 间隙归零"是唯一能把"疑似接触"
定型为"碰撞"的判据（消解设计文档教训 11 的"画面重叠 ≠ 接触"）。

**并行纪律**（FR-026 / 设计文档 §8.1）：本阶段与 P3 连续性校验**同时**发起——
P3 是网络型调用（等服务端 prefill），P4 是本地 CPU 计算，互不抢资源，P4 通常先返回。
并行调度在 `orchestrator` 里，本模块只负责"给定候选算测量"。

**优雅降级**：若 L4 的跟踪/相位相关/间隙模块不可用（例如依赖缺失），
本模块**不伪造测量值**，而是登记"测量不可用"，事件因此保持"疑似"——
这符合宪法 Principle I：没有测量的"疑似"就是它应有的状态。
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from ..models.candidate import Candidate
from ..models.evidence import Measurement
from ..models.profile import VideoProfile
from ..scenario.schema import ScenarioPack
from .p5_annotate import BoxTrack


@dataclass
class MeasureOutcome:
    """一个候选的测量结果。"""

    candidate: Candidate
    measurement: Measurement | None = None
    boxes: list[BoxTrack] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    elapsed_s: float = 0.0
    t0: float = 0.0
    """测量起点（绝对秒）。小模型种子可能落在候选窗中段，曲线/接触时刻从这里起算。"""
    measurement_fps: float = 0.0
    """测量曲线采样率；0 表示旧链路，按 plan.fps 处理。"""
    t_contact_est: float | None = None
    """感知链路给出的接触/冲击时刻（绝对秒）；旧链路为 None。"""


@dataclass
class SeedPair:
    """L4 的两个跟踪种子及其在候选窗内的起始帧。"""

    lead: tuple[int, int, int, int]
    follow: tuple[int, int, int, int]
    seed_idx: int = 0
    source: str = "contrast"
    lead_label: str = ""
    follow_label: str = ""


@dataclass
class MeasureResult:
    outcomes: list[MeasureOutcome] = field(default_factory=list)
    available: bool = True
    notes: list[str] = field(default_factory=list)
    elapsed_s: float = 0.0
    perception: object | None = None
    """008 感知运行结果（场景/标定/轨迹/测量证据），供 perception.json 落盘。"""

    def for_candidate(self, cand: Candidate) -> MeasureOutcome | None:
        for o in self.outcomes:
            if o.candidate.t_start == cand.t_start and o.candidate.t_end == cand.t_end:
                return o
        return None

    @property
    def decided(self) -> list[MeasureOutcome]:
        return [o for o in self.outcomes if o.measurement is not None]


def _l4_modules():
    """惰性导入 L4 测量件与判据；任一缺失即返回 None（不伪造测量）。"""
    try:
        from ..signals import gap_scan, phase_correlate, track
        from . import verdict as verdict_mod

        return track, phase_correlate, gap_scan, verdict_mod
    except Exception:
        return None


def run(
    video_path: str,
    profile: VideoProfile,
    plan,
    candidates: list[Candidate],
    cfg,
    pack: ScenarioPack,
    *,
    measure_width: int = 480,
    fps: int | None = None,
) -> MeasureResult:
    """对候选执行定量验证：感知链路优先，模板链路显式回退。"""
    mode = str(getattr(cfg, "perception", "off") or "off").lower()
    perception_spec = getattr(pack, "perception", None)
    if mode == "off" or perception_spec is None or not getattr(perception_spec, "enabled", False):
        result = _run_legacy(
            video_path, profile, plan, candidates, cfg, pack,
            measure_width=measure_width, fps=fps,
        )
        if mode != "off":
            result.notes.append("感知链路未启用（场景包 perception.enabled=false）→ 使用模板链路")
        return result

    from ..perception import engine, geometry, manifest as manifest_mod

    manifest = None
    manifest_note = ""
    try:
        manifest_path = getattr(cfg, "model_manifest", None) or getattr(
            perception_spec, "model_manifest", None
        )
        manifest = manifest_mod.load_manifest(manifest_path)
    except Exception as exc:  # noqa: BLE001 - 清单损坏必须降级，不阻断
        manifest = None
        manifest_note = f"模型清单加载失败：{type(exc).__name__}"

    scene = getattr(plan, "scene_profile", None)
    calibration = geometry.load_calibration(
        getattr(cfg, "calibration_path", None),
        mode=(scene.camera_mode if scene is not None else getattr(perception_spec, "lens", "unknown")),
    )
    run = engine.analyze_candidates(
        video_path, profile, candidates, pack,
        scene=scene,
        calibration=calibration,
        manifest=manifest,
        device=str(getattr(cfg, "perception_device", "auto") or "auto"),
    )

    if manifest_note:
        run.notes.append(manifest_note)

    if (not run.available or not run.tracks) and mode == "auto":
        legacy = _run_legacy(
            video_path, profile, plan, candidates, cfg, pack,
            measure_width=measure_width, fps=fps,
        )
        legacy.perception = run
        reason = (
            "感知模型不可用"
            if not run.available
            else "感知模型未在候选窗内形成稳定轨迹"
        )
        legacy.notes.append(
            f"{reason}：已回退模板链路（legacy）。该回退必须写进报告，"
            f"不得把“模型没跟住”写成“未检出”"
        )
        legacy.notes.extend(run.notes)
        return legacy

    result = MeasureResult(
        available=run.available,
        elapsed_s=run.elapsed_s,
        perception=run,
        notes=list(run.notes),
    )
    from ..perception import single_party
    from ..perception.engine import _boxes_from_tracks
    from ..models.evidence import MeasurementVerdict

    for outcome in run.outcomes:
        measurement = outcome.measurement
        boxes = outcome.boxes
        t_contact = outcome.decision.t_contact_est
        notes = list(outcome.notes)
        if measurement is None or measurement.verdict is MeasurementVerdict.INVALID:
            # 撞固定物/翻车没有第二个路用户；pair 测量可能是“两辆无关车凑对”或 invalid。
            # 用单条车辆轨迹的物理量补一条确定性测量，而不是把漏检写成“未接触”。
            # 只在 pair 完全没有结论/无效时启用：有效 near_miss 的现场（例如并排
            # 挤压）已经有 pair 结论，不能再从旁边找一辆车补一条“撞固定物”。
            fallback = single_party.detect_single_party_impact(
                list(outcome.all_tracks or []),
                t_start=float(getattr(outcome.candidate, "t_start", 0.0)),
                t_end=float(getattr(outcome.candidate, "t_end", 0.0)),
                fps=float(outcome.sample_fps or 10.0),
            )
            if fallback is not None:
                measurement = fallback.to_measurement()
                boxes = _boxes_from_tracks([fallback.track])
                t_contact = fallback.impact_time_s
                notes.extend(fallback.notes)
        if (
            measurement is not None
            and len(outcome.tracks) == 2
            and not measurement.deterministic_impact
        ):
            _attach_pair_context(measurement, outcome)
        result.outcomes.append(
            MeasureOutcome(
                candidate=outcome.candidate,
                measurement=measurement,
                boxes=boxes,
                notes=notes,
                elapsed_s=run.elapsed_s,
                t0=(
                    outcome.contact.sample_times[0]
                    if outcome.contact and outcome.contact.sample_times
                    else outcome.t0
                ),
                measurement_fps=outcome.sample_fps or 0.0,
                t_contact_est=t_contact,
            )
        )
    if run.available:
        decided = sum(1 for o in result.outcomes if o.measurement is not None)
        result.notes.append(
            f"感知测量 {decided}/{len(result.outcomes)} 个候选取得结论，"
            f"耗时 {run.elapsed_s:.2f}s（本地推理，零 token）"
        )
    return result


def _attach_pair_context(measurement: Measurement, outcome) -> None:
    """把 L4 选中轨迹对的类别与接触前运动状态写入测量证据。

    当事方分类必须由**测量对象**决定，不能由模型自由文本里的"行人/车辆"决定；
    运动状态则用来把结论写成"行驶车辆 × 静止/停放车辆"，避免只写一个
    "车辆碰撞（形态待定）"而看不出谁在动。
    """
    from ..perception.motion import track_motion_role

    tracks = list(outcome.tracks)
    measurement.pair_labels = [
        str(getattr(t, "class_name", "") or "") for t in tracks
    ]
    until = getattr(getattr(outcome, "decision", None), "t_contact_est", None)
    if until is None:
        contact = getattr(outcome, "contact", None)
        times = list(getattr(contact, "sample_times", []) or [])
        idx = getattr(contact, "contact_index", None)
        if times:
            until = times[idx] if idx is not None and 0 <= idx < len(times) else None
    measurement.track_motion = (
        [track_motion_role(t, until_t=until) for t in tracks]
        if until is not None
        else ["unknown" for _ in tracks]
    )


def _run_legacy(
    video_path: str,
    profile: VideoProfile,
    plan,
    candidates: list[Candidate],
    cfg,
    pack: ScenarioPack,
    *,
    measure_width: int = 480,
    fps: int | None = None,
) -> MeasureResult:
    """旧模板匹配链路（显式 fallback）。"""
    t0 = time.time()
    mods = _l4_modules()
    if mods is None:
        return MeasureResult(
            available=False,
            notes=[
                "L4 定量测量模块不可用 → 本次运行无法产生测量结论；"
                "所有涉接触候选将**保持「疑似」**，不会定型为碰撞"
                "（宪法 Principle I：无测量即无定型）"
            ],
            elapsed_s=time.time() - t0,
        )

    track_mod, pc_mod, gap_mod, verdict_mod = mods
    from ..media.frames import decode_frames

    crit = pack.measure_criteria
    work_fps = fps or plan.fps
    result = MeasureResult()
    duration = profile.duration_s
    seed_detector = _load_seed_detector(pack)

    for cand in candidates:
        t_a = max(0.0, round(cand.t_start, 3))
        t_b = min(duration, round(cand.t_end, 3))
        span = max(1.0, t_b - t_a)
        outcome = MeasureOutcome(candidate=cand)
        try:
            frames = decode_frames(
                video_path, t_a, span, fps=work_fps, width=measure_width, gray=False
            )
            if len(frames) < 3:
                outcome.notes.append("可用帧不足 3，跳过定量验证")
                result.outcomes.append(outcome)
                continue

            import cv2  # noqa: F401  (cv2 由 decode_frames 传入的帧已是 BGR ndarray)
            import numpy as np  # noqa: F401

            stack = np.stack(frames)
            seed = _seed_pair(stack, pack, seed_detector, fps=float(work_fps))
            t_meas = t_a + seed.seed_idx / float(work_fps)
            outcome.t0 = round(t_meas, 3)
            sub_stack = stack[seed.seed_idx:]

            tr_a = track_mod.track_template(sub_stack, seed.lead, fps=float(work_fps))
            tr_b = track_mod.track_template(sub_stack, seed.follow, fps=float(work_fps))
            # 碰撞冲击可能只出现在其中一条轨迹上（例如骑手急停、车辆继续滑行）
            impact = bool(
                track_mod.detect_impact(tr_a.dx_series)
                or track_mod.detect_impact(tr_b.dx_series)
            )

            # 几何间隙（框间距）：稳定、零成本；像素边界扫描是它的精细化补充
            gap_series = gap_mod.gap_series_from_boxes(tr_a.boxes, tr_b.boxes)
            gap_end = gap_series[-1] if gap_series else None
            gap_min = min(gap_series) if gap_series else None

            # 测量在 480 宽的工作帧上做；框与像素量统一换算回原视频坐标，
            # 否则 HUD 会把框画到错误位置，报告里的 px 也不是原图像素。
            src_h, src_w = stack.shape[1], stack.shape[2]
            sx = profile.width / src_w if profile.width and src_w else 1.0
            sy = profile.height / src_h if profile.height and src_h else 1.0
            scale_px = (sx + sy) / 2.0
            gap_series_src = [float(v) * scale_px for v in gap_series]
            gap_end_src = None if gap_end is None else float(gap_end) * scale_px
            gap_min_src = None if gap_min is None else float(gap_min) * scale_px

            rel = pc_mod.relative_displacement_series(sub_stack, seed.lead, seed.follow)
            verdict = verdict_mod.measure_verdict(
                impact=impact,
                gap_px_end=gap_end_src,
                gap_px_min=gap_min_src,
                gap_series=gap_series_src,
                gap_zero_tol=crit.gap_zero_tol * scale_px,
                shrink_ratio=crit.shrink_ratio,
            )
            method = "template_match+phase_correlate+gap_scan"
            rel_delta = (
                round(float(abs(rel[-1] - rel[0])) * scale_px, 2) if len(rel) > 1 else 0.0
            )
            # 两条轨迹取更差的一条：一条跟丢不能因为另一条跟得稳就被掩盖。
            confidence = min(
                _measure_confidence(tr_a, gap_series),
                _measure_confidence(tr_b, gap_series),
            )
            outcome.measurement = Measurement(
                method=method,
                verdict=verdict,
                dx_series=[round(float(v) * scale_px, 3) for v in tr_a.dx_series[:600]],
                gap_series=[round(float(v), 3) for v in gap_series_src[:600]],
                gap_px_end=None if gap_end_src is None else round(gap_end_src, 3),
                gap_px_min=None if gap_min_src is None else round(gap_min_src, 3),
                impact_detected=impact,
                confidence=confidence,
                notes=(
                    f"跟踪丢失 A={getattr(tr_a, 'lost_frames', 0)}/{len(tr_a.cx)}、"
                    f"B={getattr(tr_b, 'lost_frames', 0)}/{len(tr_b.cx)} 帧；"
                    f"两目标相对位移总变化 {rel_delta}px；种子 {seed.source}"
                    f"（{seed.lead_label} × {seed.follow_label}，t={t_meas:.2f}s）；"
                    f"像素量已换算回 {profile.width}×{profile.height}"
                ),
            )
            outcome.boxes = [
                BoxTrack(
                    role="目标1", t0=t_meas, fps=float(work_fps),
                    boxes=[
                        (float(x) * sx, float(y) * sy, float(w) * sx, float(h) * sy)
                        for x, y, w, h in tr_a.boxes
                    ],
                ),
                BoxTrack(
                    role="目标2", t0=t_meas, fps=float(work_fps),
                    boxes=[
                        (float(x) * sx, float(y) * sy, float(w) * sx, float(h) * sy)
                        for x, y, w, h in tr_b.boxes
                    ],
                ),
            ]
            outcome.notes.append(
                f"测量结论 {verdict.value}（冲击转折={impact}，"
                f"最小间隙={'—' if gap_min_src is None else f'{gap_min_src:.1f}px'}，"
                f"终点间隙={'—' if gap_end_src is None else f'{gap_end_src:.1f}px'}）"
            )
        except Exception as exc:  # 测量失败不得伪造成"正常"
            outcome.measurement = None
            outcome.notes.append(f"测量失败（未产生结论，事件保持疑似）：{type(exc).__name__}: {exc}")
        outcome.elapsed_s = time.time() - t0
        result.outcomes.append(outcome)

    result.elapsed_s = time.time() - t0
    result.notes.append(
        f"定量验证 {len(result.decided)}/{len(result.outcomes)} 个候选取得测量结论，"
        f"耗时 {result.elapsed_s:.2f}s（本地计算，零 token）"
    )
    return result


def _seed_box(frame, *, which: str) -> tuple[int, int, int, int]:
    """在没有检测模型的前提下给出搜索种子框：按运动能量选出画面两侧的动态区域。

    这不是"检测"——它只提供一个搜索起点，真正的定位由模板匹配逐帧跟踪完成
    （宪法 Principle III：不引入专用检测模型）。
    """
    import cv2
    import numpy as np

    h, w = frame.shape[:2]
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    # 用局部对比度（拉普拉斯能量）找"有内容"的区域，避免选中空白路面
    energy = np.abs(cv2.Laplacian(gray, cv2.CV_32F))
    bw, bh = int(w * 0.22), int(h * 0.22)
    best = None
    for name, cx0, cx1 in (("l", 0.05, 0.45), ("r", 0.55, 0.95)):
        if not ((which == "left") == (name == "l")):
            continue
        x_lo, x_hi = int(w * cx0), max(int(w * cx0) + 1, int(w * cx1) - bw)
        y_lo, y_hi = int(h * 0.20), max(int(h * 0.20) + 1, int(h * 0.85) - bh)
        best_score = -1.0
        for y in range(y_lo, max(y_lo + 1, y_hi), max(8, bh // 3)):
            for x in range(x_lo, max(x_lo + 1, x_hi), max(8, bw // 3)):
                score = float(energy[y : y + bh, x : x + bw].mean())
                if score > best_score:
                    best_score, best = score, (x, y, bw, bh)
    return best or (int(w * 0.1), int(h * 0.3), bw, bh)


def _load_seed_detector(pack):
    """每个 run 只加载一次小模型；缺失/损坏时返回 None，由调用方回退。"""
    spec = getattr(pack, "smallmodel", None)
    if spec is None or not getattr(spec, "enabled", False) or spec.engine not in ("auto", "yolox"):
        return None
    try:
        from ..smallmodel.detector import YoloXDetector

        detector = YoloXDetector(
            spec.model_path,
            conf_threshold=spec.conf_threshold,
            nms_threshold=spec.nms_threshold,
            vehicles_only=True,
        )
        return detector if detector.available else None
    except Exception:
        return None


def _valid_detections(dets, width: int, height: int, spec):
    """ROI / 车辆类别 / 面积过滤后的检测框。"""
    roi = list(spec.roi)
    x_lo, y_lo = roi[0] * width, roi[1] * height
    x_hi, y_hi = roi[2] * width, roi[3] * height
    frame_area = float(width * height)
    valid = []
    for d in dets:
        if d.label not in spec.vehicle_classes:
            continue
        x, y, bw, bh = (float(v) for v in d.bbox)
        cx, cy = x + bw / 2.0, y + bh / 2.0
        if not (x_lo <= cx <= x_hi and y_lo <= cy <= y_hi):
            continue
        area_ratio = (bw * bh) / frame_area if frame_area > 0 else 0.0
        if not (spec.min_area_ratio <= area_ratio <= spec.max_area_ratio):
            continue
        valid.append(d)
    return valid


def _box_gap(a, b) -> float:
    ax, ay, aw, ah = (float(v) for v in a)
    bx, by, bw, bh = (float(v) for v in b)
    dx = max(0.0, max(ax, bx) - min(ax + aw, bx + bw))
    dy = max(0.0, max(ay, by) - min(ay + ah, by + bh))
    return (dx * dx + dy * dy) ** 0.5


def _box_iou(a, b) -> float:
    ax, ay, aw, ah = (float(v) for v in a)
    bx, by, bw, bh = (float(v) for v in b)
    x1, y1 = max(ax, bx), max(ay, by)
    x2, y2 = min(ax + aw, bx + bw), min(ay + ah, by + bh)
    inter = max(0.0, x2 - x1) * max(0.0, y2 - y1)
    return inter / (aw * ah + bw * bh - inter + 1e-9)


def _pair_pre_score(a, b, width: int, height: int) -> float | None:
    """单帧候选对：近、较大、两类都有时优先。"""
    gap = _box_gap(a.bbox, b.bbox)
    diag = (width * width + height * height) ** 0.5
    if _box_iou(a.bbox, b.bbox) > 0.75 or gap > 0.5 * diag:
        return None
    area_a = float(a.bbox[2]) * float(a.bbox[3])
    area_b = float(b.bbox[2]) * float(b.bbox[3])
    frame_area = max(1.0, float(width * height))
    size = min(1.0, (area_a * area_b) ** 0.5 / (0.03 * frame_area))
    proximity = 1.0 - min(1.0, gap / diag)
    return 0.45 * proximity + 0.35 * size + 0.20 * float(a.confidence) * float(b.confidence)


def _pick_pair(dets, width: int, height: int, spec):
    """按单帧证据选**最近且可区分**的一对，而不是机械地左右半区各取一个。

    左右半区规则会把“骑手 + 同侧的面包车”拆散，转去配右侧的公交车——
    这正是界面把无关车辆框成 T1/T2 的来源。
    """
    valid = sorted(
        _valid_detections(dets, width, height, spec),
        key=lambda d: float(d.confidence) * float(d.bbox[2]) * float(d.bbox[3]),
        reverse=True,
    )[:8]
    best = None
    for i in range(len(valid)):
        for j in range(i + 1, len(valid)):
            a, b = valid[i], valid[j]
            score = _pair_pre_score(a, b, width, height)
            if score is None:
                continue
            # 类别不同（骑手 × 车辆）优先于同类的两辆远车
            if a.label != b.label:
                score += 0.05
            if best is None or score > best[0]:
                best = (score, a, b)
    if best is None:
        return None
    boxes = []
    for d in best[1:]:
        x, y, bw, bh = (int(round(float(v))) for v in d.bbox)
        boxes.append((x, y, max(1, bw), max(1, bh)))
    return tuple(boxes)


def _seed_pair(stack, pack, detector=None, *, fps: float = 10.0) -> SeedPair:
    """给 L4 两个搜索种子：优先小模型，按“间隙收缩最大”的一对收口。

    在候选窗 25%/40%/55% 处尝试检测；对每帧最可能的 4 对做短时跟踪，
    选全程间隙收缩最多、最近且两类都有的一对。没有小模型时回退对比度种子。
    """
    spec = getattr(pack, "smallmodel", None)
    if detector is not None and spec is not None:
        try:
            from ..signals import track as track_mod
            from ..signals.gap_scan import gap_series_from_boxes

            n = len(stack)
            height, width = stack.shape[1], stack.shape[2]
            diag = (width * width + height * height) ** 0.5
            best = None
            for frac in (0.25, 0.4, 0.55):
                idx = min(n - 1, max(0, int(round(n * frac))))
                dets = detector.detect(
                    stack[idx], t_s=idx / fps, frame_index=idx
                )
                valid = sorted(
                    _valid_detections(dets, width, height, spec),
                    key=lambda d: float(d.confidence) * float(d.bbox[2]) * float(d.bbox[3]),
                    reverse=True,
                )[:8]
                pairs = []
                for i in range(len(valid)):
                    for j in range(i + 1, len(valid)):
                        a, b = valid[i], valid[j]
                        pre = _pair_pre_score(a, b, width, height)
                        if pre is not None:
                            pairs.append((pre, a, b))
                pairs.sort(key=lambda p: p[0], reverse=True)
                for _, a, b in pairs[:4]:
                    tr_a = track_mod.track_template(stack[idx:], a.bbox, fps=fps)
                    tr_b = track_mod.track_template(stack[idx:], b.bbox, fps=fps)
                    gaps = gap_series_from_boxes(tr_a.boxes, tr_b.boxes)
                    if not gaps:
                        continue
                    mx, mn = max(gaps), min(gaps)
                    shrink = (mx - mn) / max(mx, 1e-6)
                    conf = float(a.confidence) * float(b.confidence)
                    area_a = float(a.bbox[2]) * float(a.bbox[3])
                    area_b = float(b.bbox[2]) * float(b.bbox[3])
                    size = min(1.0, (area_a * area_b) ** 0.5 / (0.03 * width * height))
                    score = (
                        0.55 * shrink
                        + 0.20 * (1.0 - min(1.0, mn / diag))
                        + 0.15 * conf
                        + 0.10 * size
                    )
                    if a.label != b.label:
                        score += 0.05
                    if best is None or score > best[0]:
                        best = (score, idx, a, b)
            if best is not None:
                _, idx, a, b = best
                return SeedPair(
                    lead=tuple(int(round(float(v))) for v in a.bbox),
                    follow=tuple(int(round(float(v))) for v in b.bbox),
                    seed_idx=idx,
                    source="yolox",
                    lead_label=a.label,
                    follow_label=b.label,
                )
        except Exception:
            # 解码失败不能拖垮测量；退回对比度种子，并由 notes 说明
            pass
    frame = stack[0]
    return SeedPair(
        lead=_seed_box(frame, which="left"),
        follow=_seed_box(frame, which="right"),
        seed_idx=0,
        source="contrast",
    )


def _measure_confidence(tr, gap_series) -> float:
    """测量置信度：跟踪丢失越少、间隙曲线越完整，置信度越高。"""
    conf = 1.0
    lost = getattr(tr, "lost_frames", 0)
    total = max(1, len(getattr(tr, "cx", []) or [1]))
    conf -= min(0.6, 0.6 * lost / total)
    if not gap_series:
        conf -= 0.3
    return round(max(0.0, min(1.0, conf)), 3)
