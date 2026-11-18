"""自适应镜头切分（040 T018 / FR-005 / FR-006 / SC-001 / SC-009）。

为什么不能用固定阈值
--------------------
2026-11-10 在真实片源上量到：固定 `scene>0.3` 对 **小城之春 1948**（低对比度
彩色修复、852×480、25fps、5565s）只切出 **75 个镜头**，最长一段 1408s（23 分钟）；
把同一 5 分钟窗口的阈值降到 0.2 / 0.1 分别切出 11 / 14 刀。
即：同一部片，阈值一动，镜头数差一个数量级——固定阈值不可交付。

本模块的做法（全部零 token、决定性）
-----------------------------------
1. **一次解码扫全场**：ffmpeg `select='gte(scene,0)'` + `metadata=print` 把
   **每一帧**的场景分打出来（不是只打超过阈值的）。92 分钟片实测约 24s。
2. **自适应阈值** = 全片分数中位数 × `split_k`，再夹到包签发的 `[floor, ceiling]`。
   中位数对"这部片整体有多安静"自适应：老片对比度低、中位数小，阈值随之变低；
   动作片中位数高，阈值上抬，避免把每个快速摇镜都当切点。
3. **局部峰 + 最小间隔**：只有高于阈值的**局部极大**才算切点；两个切点间隔
   < `min_gap_s` 的只保留分数更高的那个（闪白/闪光会连出好几帧高分）。
4. **硬切 vs 渐变**：单帧越阈 = `hard`；连续 3 帧以上都在 `threshold/3` 之上、
   但没有单帧越阈 = `gradual`（淡入淡出/叠化），合并成一个边界并标 `gradual`。
   这条分类是**启发式**，只用于解释"为什么这里断一刀"，不用于质量结论。

纪律
----
- 缩放宽度只为提速；**缩放会漏掉极短转场**，所以本模块的方法名带
  `scene_score_scaled`，产物里如实写，不冒充逐帧精确。
- 同输入同输出：无随机数、无模型调用（SC-009）。
"""

from __future__ import annotations

import re
import statistics
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from .probe import FilmProfile, Shot

METHOD = "scene_score_scaled_adaptive_v2"
#: 缩放宽度：只影响速度与灵敏度，不影响"用哪套阈值"的口径。
SCALE_WIDTH = 160


@dataclass(frozen=True)
class SplitParams:
    """切分阈值参数 —— **数值由场景包签发，本模块不设默认值**（宪法 Principle VII）。

    `scenario/packs/film_index.py` 是唯一事实源；`FilmIndexSpec` 声明形状与出厂默认。
    模块里一个数字都不留，是为了让"调阈值"必须改包并留下版本，而不是改代码。
    """

    split_k: float
    floor: float
    ceiling: float
    min_gap_s: float
    gradual_min_frames: int
    gradual_floor_ratio: float
    #: 目标镜头密度（秒/镜头）：场景包的领域先验，用于把阈值校准到"整片切出
    #: 约 时长/该值 个镜头"。没有它时旧行为会落回 floor（刘三姐 2587 镜头）。
    target_s_per_shot: float

    @classmethod
    def from_film_spec(cls, spec: object) -> "SplitParams":
        """从场景包口径对象构造（鸭子类型，避免 film/ 反向依赖 scenario/）。"""
        return cls(
            split_k=float(spec.shot_split_k),
            floor=float(spec.shot_score_floor),
            ceiling=float(spec.shot_score_ceiling),
            min_gap_s=float(spec.shot_min_gap_s),
            gradual_min_frames=int(spec.shot_gradual_min_frames),
            gradual_floor_ratio=float(spec.shot_gradual_floor_ratio),
            target_s_per_shot=float(spec.shot_target_s_per_shot),
        )

_FRAME_RE = re.compile(r"pts_time:([0-9.]+)")
_SCORE_RE = re.compile(r"lavfi\.scene_score=([0-9.]+)")


class ShotSplitError(RuntimeError):
    """切分失败必须显式失败——返回空列表会被下游读成"这部片没有镜头"。"""


@dataclass
class SplitDiagnostics:
    """切分的可复核账本：阈值怎么来的、切了几刀、长镜头有没有异常。"""

    method: str = METHOD
    frames_scanned: int = 0
    median_score: float = 0.0
    threshold: float = 0.0
    split_k: float = 3.0
    #: 阈值来源：median_k（中位数×k 决定性）/ rate_calibrated（按目标密度校准后更高）
    #: / clamped（校准结果被 [floor, ceiling] 夹住）。三种都必须能看出来。
    threshold_source: str = "median_k"
    median_threshold: float = 0.0
    rate_threshold: float = 0.0
    target_s_per_shot: float = 0.0
    target_shots: int = 0
    peaks_considered: int = 0
    cuts_hard: int = 0
    cuts_gradual: int = 0
    longest_shot_s: float = 0.0
    notes: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "method": self.method,
            "frames_scanned": self.frames_scanned,
            "median_score": round(self.median_score, 5),
            "threshold": round(self.threshold, 5),
            "threshold_source": self.threshold_source,
            "median_threshold": round(self.median_threshold, 5),
            "rate_threshold": round(self.rate_threshold, 5),
            "target_s_per_shot": self.target_s_per_shot,
            "target_shots": self.target_shots,
            "peaks_considered": self.peaks_considered,
            "split_k": self.split_k,
            "cuts_hard": self.cuts_hard,
            "cuts_gradual": self.cuts_gradual,
            "longest_shot_s": round(self.longest_shot_s, 2),
            "notes": list(self.notes),
        }


def scan_scene_scores(
    path: str | Path,
    *,
    scale_width: int = SCALE_WIDTH,
    timeout_s: float = 1800.0,
) -> list[tuple[float, float]]:
    """一次解码拿到全片逐帧场景分 `[(t, score)]`。零 token。"""
    p = Path(path)
    if not p.exists():
        raise ShotSplitError(f"文件不存在：{p}")
    cmd = [
        "ffmpeg", "-hide_banner", "-nostats", "-v", "error", "-i", str(p),
        "-filter:v",
        f"scale={scale_width}:-2,select='gte(scene,0)',metadata=print:file=-",
        "-f", "null", "-",
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True,
                              timeout=timeout_s, check=False)
    except subprocess.TimeoutExpired as exc:  # pragma: no cover - 长片兜底
        raise ShotSplitError(f"镜头分数扫描超时（>{timeout_s}s）") from exc
    if proc.returncode != 0:
        raise ShotSplitError(f"ffmpeg 扫描失败：{(proc.stderr or '').strip()[-300:]}")
    scores: list[tuple[float, float]] = []
    pending_t: float | None = None
    for line in (proc.stdout or "").splitlines():
        frame = _FRAME_RE.search(line)
        if frame and line.lstrip().startswith("frame:"):
            try:
                pending_t = float(frame.group(1))
            except ValueError:
                pending_t = None
            continue
        score = _SCORE_RE.search(line)
        if score and pending_t is not None:
            try:
                scores.append((pending_t, float(score.group(1))))
            except ValueError:
                pass
            pending_t = None
    if not scores:
        raise ShotSplitError("没有解析到任何场景分（片源可能无视频帧）")
    return scores


def adaptive_threshold(
    scores: list[tuple[float, float]],
    split_k: float,
    *,
    floor: float,
    ceiling: float,
) -> float:
    """全片中位数 × k，夹到 `[floor, ceiling]`。空输入抛错。

    夹逼区间由场景包给出：极端片源（几乎无剪辑的纪录片）中位数×k 会掉到
    无意义的低位，必须有下限兜底；动作片中位数高，必须有上限防止"每一帧都切"。
    """
    if not scores:
        raise ShotSplitError("没有场景分，无法定阈值")
    median = statistics.median(s for _, s in scores)
    raw = median * max(0.1, float(split_k))
    return max(float(floor), min(float(ceiling), raw))


def local_peak_scores(values: list[float]) -> list[float]:
    """全部**局部极大**的分数（与 `cut_points` 同口径：`>=` 邻域）。"""
    return [value for index, value in enumerate(values)
            if _is_local_peak(values, index)]


def calibrated_threshold(
    scores: list[tuple[float, float]],
    split_k: float,
    *,
    target_s_per_shot: float,
    duration_s: float,
    floor: float,
    ceiling: float,
) -> tuple[float, str, dict]:
    """按**目标镜头密度**校准阈值；返回 `(阈值, 来源, 明细)`。

    为什么不再只用"中位数×k"
    ------------------------
    `刘三姐 1960`（彩色修复、852×480、6760s）在旧口径下切出 **2587 个镜头**
    （平均 2.61s，**49% 恰好压在 `shot_min_gap_s=0.4` 下限**）——因为中位数×3
    只有 0.0085，被 floor 0.06 兜住，阈值完全由地板决定。地板本身是为
    《小城之春》低对比设的，于是"越热闹的片子越过切"。

    新口径（两个候选取**较大者**，保证只会**减少**切割、不会增多）：

    1. `median_k = 全片中位数 × split_k`（原口径，对整片安静程度自适应）；
    2. `rate = 第 K 高的局部峰分数`，`K = round(时长 / target_s_per_shot)`——
       即"切到第 K 个最强峰"的分位点；它是数据驱动的分位点，不是手调数字；
    3. `max(median_k, rate)` 再夹到 `[floor, ceiling]`。

    于是：小城之春/青春之歌的 `rate`（0.016/0.020）低于 `median_k` 或低于 floor，
    结果不变；刘三姐的 `rate`（0.193）远高于 floor，压掉过切。

    来源三态
    --------
    - `clamped`：`max(...)` 被 floor/ceiling 夹住（本片阈值由边界决定）；
    - `rate_calibrated`：`rate >= median_k` 且未被夹（校准是决定性的）；
    - `median_k`：`median_k > rate` 且在区间内（老口径决定性）。
    """
    if not scores:
        raise ShotSplitError("没有场景分，无法定阈值")
    values = [score for _, score in scores]
    median = statistics.median(values)
    median_threshold = float(median) * max(0.1, float(split_k))
    peaks = sorted(local_peak_scores(values), reverse=True)
    target_shots = max(1, int(round(float(duration_s) / max(0.1, float(target_s_per_shot)))))
    if peaks:
        rate_threshold = float(peaks[min(len(peaks) - 1, target_shots - 1)])
    else:
        rate_threshold = 0.0
    chosen = max(median_threshold, rate_threshold)
    clamp = ""
    if chosen < float(floor):
        threshold, source, clamp = float(floor), "clamped", "floor"
    elif chosen > float(ceiling):
        threshold, source, clamp = float(ceiling), "clamped", "ceiling"
    elif rate_threshold >= median_threshold:
        threshold, source = rate_threshold, "rate_calibrated"
    else:
        threshold, source = median_threshold, "median_k"
    detail = {
        "median_threshold": round(median_threshold, 6),
        "rate_threshold": round(rate_threshold, 6),
        "target_shots": target_shots,
        "peaks_considered": len(peaks),
        "clamped_at": clamp,
    }
    return threshold, source, detail


def min_gap_stats(shots: list[Shot], min_gap_s: float) -> dict:
    """过切指标：有多少镜头的时长正好压在最小间隔下限上。

    `shots_at_min_gap_ratio > 0.20` 说明切分仍在"每 0.4s 一刀"的过切状态，
    coverage 里必须能直接看到（刘三姐旧口径 49%，新口径 3.3%）。
    """
    durations = [max(0.0, float(shot.t_end) - float(shot.t_start)) for shot in shots]
    at_gap = sum(1 for value in durations if value <= float(min_gap_s) + 1e-6)
    total = len(durations)
    return {
        "shots_total": total,
        "shots_at_min_gap": at_gap,
        "shots_at_min_gap_ratio": round(at_gap / total, 4) if total else 0.0,
        "mean_shot_s": round(sum(durations) / total, 2) if total else 0.0,
    }


def _is_local_peak(values: list[float], i: int, window: int = 1) -> bool:
    lo = max(0, i - window)
    hi = min(len(values), i + window + 1)
    return values[i] >= max(values[lo:hi])


def cut_points(
    scores: list[tuple[float, float]],
    threshold: float,
    *,
    min_gap_s: float,
    gradual_min_frames: int,
    gradual_floor_ratio: float,
) -> list[tuple[float, float, str]]:
    """返回 `[(t, score, kind)]`，kind ∈ {hard, gradual}。

    先按"高于 `threshold/3` 的连续段"分组，再逐段判定——
    这样闪白（连续几帧高分）只出一刀，而不是每帧一刀：

    - 段内**任意一帧**越过 `threshold` → 取段内峰值作 `hard` 切点；
    - 段内无帧越阈，但连续 ≥ `gradual_min_frames` 帧、且峰值达
      `threshold * gradual_floor_ratio`
      → 取峰值作 `gradual` 切点（淡入淡出/叠化）；
    - 其余（短促噪点、以及"整段略高但远不到阈值"的鞍部）→ 不切。

    为什么渐变要有 `threshold*0.6` 的下限：20 帧稳定在 0.05 而阈值 0.10 的
    情形更像慢摇/轻微曝光变化，把它当转场会把一个长镜头拦腰砍断。
    """
    if not scores:
        return []
    times = [t for t, _ in scores]
    values = [s for _, s in scores]
    low = threshold / 3.0
    gradual_floor = threshold * float(gradual_floor_ratio)
    cuts: list[tuple[float, float, str]] = []
    i = 0
    n = len(values)
    while i < n:
        if values[i] <= low:
            i += 1
            continue
        j = i
        while j < n and values[j] > low:
            j += 1
        run = values[i:j]
        peak = max(run)
        peak_index = i + run.index(peak)
        if peak >= threshold:
            cuts.append((times[peak_index], peak, "hard"))
        elif len(run) >= int(gradual_min_frames) and peak >= gradual_floor:
            cuts.append((times[peak_index], peak, "gradual"))
        i = j
    return _thin(cuts, min_gap_s)


def _thin(cuts: list[tuple[float, float, str]], min_gap_s: float) -> list[tuple[float, float, str]]:
    """间隔过近的切点只留分数最高的那个（闪白会连出多帧高分）。"""
    if not cuts:
        return []
    ordered = sorted(cuts, key=lambda c: c[0])
    kept: list[tuple[float, float, str]] = []
    for cut in ordered:
        if kept and cut[0] - kept[-1][0] < min_gap_s:
            if cut[1] > kept[-1][1]:
                kept[-1] = cut
            continue
        kept.append(cut)
    return kept


def detect_shots_adaptive(
    path: str | Path,
    profile: FilmProfile,
    *,
    params: SplitParams,
    timeout_s: float = 1800.0,
) -> tuple[list[Shot], SplitDiagnostics]:
    """自适应切分。返回 (镜头列表, 诊断账本)。"""
    scores = scan_scene_scores(path, timeout_s=timeout_s)
    threshold, threshold_source, detail = calibrated_threshold(
        scores, params.split_k,
        target_s_per_shot=params.target_s_per_shot,
        duration_s=profile.duration_s,
        floor=params.floor, ceiling=params.ceiling)
    cuts = cut_points(
        scores, threshold,
        min_gap_s=params.min_gap_s,
        gradual_min_frames=params.gradual_min_frames,
        gradual_floor_ratio=params.gradual_floor_ratio,
    )
    diagnostics = SplitDiagnostics(
        frames_scanned=len(scores),
        median_score=statistics.median(s for _, s in scores),
        threshold=threshold,
        split_k=float(params.split_k),
        threshold_source=threshold_source,
        median_threshold=float(detail["median_threshold"]),
        rate_threshold=float(detail["rate_threshold"]),
        target_s_per_shot=float(params.target_s_per_shot),
        target_shots=int(detail["target_shots"]),
        peaks_considered=int(detail["peaks_considered"]),
        cuts_hard=sum(1 for c in cuts if c[2] == "hard"),
        cuts_gradual=sum(1 for c in cuts if c[2] == "gradual"),
    )
    diagnostics.notes.append(
        f"阈值来源 {threshold_source}：采用 {threshold:.4f}"
        f"（中位数×k={float(detail['median_threshold']):.4f}，"
        f"目标密度校准={float(detail['rate_threshold']):.4f}，"
        f"目标镜头数≈{int(detail['target_shots'])}，"
        f"局部峰 {int(detail['peaks_considered'])}）"
        + (f"；被 {detail['clamped_at']} 夹住" if detail.get("clamped_at") else "")
    )
    bounds = [0.0] + [t for t, _, _ in cuts if 0.0 < t < profile.duration_s]
    bounds.append(profile.duration_s)
    kind_by_time = {round(t, 3): kind for t, _, kind in cuts}

    shots: list[Shot] = []
    index = 0
    for start, end in zip(bounds, bounds[1:], strict=False):
        if end - start <= 0:
            continue
        score = next((v for t, v, _ in cuts if abs(t - start) < 1e-6), 0.0)
        shots.append(Shot(index=index, t_start=start, t_end=end, boundary_score=score))
        index += 1
    if not shots:
        shots = [Shot(index=0, t_start=0.0, t_end=profile.duration_s)]
    diagnostics.longest_shot_s = max(s.t_end - s.t_start for s in shots)
    # 长镜头是"阈值对该片不敏感"的直接证据，必须自报，不许静默
    if diagnostics.longest_shot_s > 180.0:
        diagnostics.notes.append(
            f"最长镜头 {diagnostics.longest_shot_s:.0f}s（>180s）：该片低对比度段可能欠切，"
            f"场景合并阶段需按 merge_reasons 记录"
        )
    if diagnostics.cuts_gradual:
        diagnostics.notes.append(
            f"识别到 {diagnostics.cuts_gradual} 处渐变转场（启发式，非逐帧精确）"
        )
    kind_by_time.clear()
    return shots, diagnostics
