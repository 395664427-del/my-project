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
from ..models.evidence import Measurement, MeasurementVerdict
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


@dataclass
class MeasureResult:
    outcomes: list[MeasureOutcome] = field(default_factory=list)
    available: bool = True
    notes: list[str] = field(default_factory=list)
    elapsed_s: float = 0.0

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
    """对候选执行定量验证。"""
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
            lead = _seed_box(stack[0], which="left")
            follow = _seed_box(stack[0], which="right")

            tr_a = track_mod.track_template(stack, lead, fps=float(work_fps))
            tr_b = track_mod.track_template(stack, follow, fps=float(work_fps))
            impact = bool(track_mod.detect_impact(tr_a.dx_series))

            # 几何间隙（框间距）：稳定、零成本；像素边界扫描是它的精细化补充
            gap_series = gap_mod.gap_series_from_boxes(tr_a.boxes, tr_b.boxes)
            gap_end = gap_series[-1] if gap_series else None

            rel = pc_mod.relative_displacement_series(stack, lead, follow)
            verdict = verdict_mod.measure_verdict(
                impact=impact,
                gap_px_end=gap_end,
                gap_series=gap_series,
                gap_zero_tol=crit.gap_zero_tol,
                shrink_ratio=crit.shrink_ratio,
            )
            method = "template_match+phase_correlate+gap_scan"
            rel_delta = (
                round(float(abs(rel[-1] - rel[0])), 2) if len(rel) > 1 else 0.0
            )
            outcome.measurement = Measurement(
                method=method,
                verdict=verdict,
                dx_series=[round(float(v), 3) for v in tr_a.dx_series[:600]],
                gap_series=[round(float(v), 3) for v in gap_series[:600]],
                gap_px_end=None if gap_end is None else round(float(gap_end), 3),
                impact_detected=impact,
                confidence=_measure_confidence(tr_a, gap_series),
                notes=(
                    f"跟踪丢失 {getattr(tr_a, 'lost_frames', 0)}/{len(tr_a.cx)} 帧；"
                    f"两目标相对位移总变化 {rel_delta}px"
                ),
            )
            outcome.boxes = [
                BoxTrack(role="目标1", t0=t_a, fps=float(work_fps), boxes=list(tr_a.boxes)),
                BoxTrack(role="目标2", t0=t_a, fps=float(work_fps), boxes=list(tr_b.boxes)),
            ]
            outcome.notes.append(
                f"测量结论 {verdict.value}（冲击转折={impact}，"
                f"终点间隙={'—' if gap_end is None else f'{gap_end:.1f}px'}）"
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


def _measure_confidence(tr, gap_series) -> float:
    """测量置信度：跟踪丢失越少、间隙曲线越完整，置信度越高。"""
    conf = 1.0
    lost = getattr(tr, "lost_frames", 0)
    total = max(1, len(getattr(tr, "cx", []) or [1]))
    conf -= min(0.6, 0.6 * lost / total)
    if not gap_series:
        conf -= 0.3
    return round(max(0.0, min(1.0, conf)), 3)
