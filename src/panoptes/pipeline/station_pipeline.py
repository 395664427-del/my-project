"""站台拥挤与「上不了车」分析管线（station_congestion）。

**分层（宪法 II 免费信号先行 / III 判别式做测量、通用模型做语义）**：

1. **免费信号**（零 token）：2 fps 帧差能量 → 活动度曲线 → 列车进站候选。
2. **判别式测量**（零 token）：YOLOX **整帧** person 检测 → 占用曲线 → 拥挤分级。
   分级**相对于本机位自身分布**（分位数），跨机位绝对阈值无效。
3. **通用模型语义**（有界）：只对最拥挤的 K 个窗口送 3 帧问门态/列车/载客，
   产出「上不了车」意见；证据不足一律 `unsure`，网关不可用一律 `unreviewed`。

**为什么不用 `zone_pipeline`**：那条管线固定切片检测（`tile_grid=6`），
实测在这批 SD 站台机位上会把地板/长椅误检成 person、系统性虚增占用
（目视 6 人 → 检测 20+）。拥挤分级对人数错误极其敏感，故本管线独立实现，
固定整帧检测，并在报告里如实声明占用数是**估计值**。

口径细节见 `scenario/packs/station_congestion.py`。
"""

from __future__ import annotations

import json
import math
import os
import subprocess
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Iterator

import numpy as np

from ..scenario.schema import ScenarioPack

FFMPEG = os.environ.get("PANOPTES_FFMPEG", "ffmpeg")

#: 占用数的语义标签（写进产物与报告，不许把它当"精确人数"）。
OCCUPANCY_SEMANTICS = "estimated_person_boxes_in_frame"
LEVELS = ("empty", "quiet", "normal", "busy", "crowded")

VERDICT_LABELS_ZH = {
    "passive_retention": "疑似上不了车（车厢满载被动滞留）",
    "boarded_ok": "开门期间占用下降（上车有效）",
    "waiting_for_train": "门未开（尚未到上车窗口）",
    "no_train": "该窗口无列车",
    "unsure": "证据不足，无法判定",
    "unreviewed": "未经大模型复核",
}
VERDICT_LABELS_EN = {
    "passive_retention": "suspected unable-to-board (passive retention, carriage full)",
    "boarded_ok": "occupancy dropped during doors-open (boarding effective)",
    "waiting_for_train": "doors not open (outside a boarding window)",
    "no_train": "no train in this window",
    "unsure": "insufficient evidence",
    "unreviewed": "not reviewed by the LLM",
}


class StationError(RuntimeError):
    """站台分析失败——必须明确失败，不得报"未检出"."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail


@dataclass
class StationSample:
    t_s: float
    activity: float = 0.0
    persons: int = 0
    max_box_h: int = 0
    detected: bool = False


@dataclass
class StationBin:
    t_s: float
    t_end: float
    occ_peak: int = 0
    occ_mean: float = 0.0
    activity: float = 0.0
    level: str = "empty"
    level_basis: str = ""


@dataclass
class StationWindow:
    """一个被复核的候选窗口（通常是拥挤段，可能叠加列车进站）。"""

    t_s: float
    t_end: float
    occ_peak: int = 0
    occ_before: int = 0
    occ_after: int = 0
    activity_peak: float = 0.0
    train_signal: str = "none"  # none | candidate | confirmed | rejected
    review: dict[str, Any] | None = None
    verdict: str = "unreviewed"
    verdict_reason: str = ""
    missing: list[str] = field(default_factory=list)
    quote: str = ""


@dataclass
class StationScan:
    video: str = ""
    duration_s: float = 0.0
    width: int = 0
    height: int = 0
    sample_fps: float = 2.0
    n_samples: int = 0
    model: str = ""
    samples: list[StationSample] = field(default_factory=list)
    bins: list[StationBin] = field(default_factory=list)
    windows: list[StationWindow] = field(default_factory=list)
    train_windows: list[tuple[float, float]] = field(default_factory=list)
    percentiles: dict[str, float] = field(default_factory=dict)
    overall_level: str = "empty"
    peak_level: str = "empty"
    notes: list[str] = field(default_factory=list)
    calls: int = 0
    reviewed: bool = False


# --------------------------------------------------------------------------- 解码


def _iter_frames(video: str, width: int, height: int, sample_fps: float) -> Iterator[tuple[float, np.ndarray]]:
    """按 sample_fps 均匀采样并产出 (墙钟秒, BGR 帧)。

    用 ffmpeg 的 `fps` 滤镜重采样：**保留原始 PTS**，所以样本 i 的墙钟时刻就是
    i / sample_fps（这是 FR-059 的落地前提：时间基来自解码实测帧，不是容器声明帧率）。
    """
    cmd = [
        FFMPEG, "-v", "error", "-i", video,
        "-vf", f"fps={sample_fps}", "-f", "rawvideo", "-pix_fmt", "bgr24", "-",
    ]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    nbytes = width * height * 3
    idx = 0
    try:
        while True:
            buf = proc.stdout.read(nbytes)
            if len(buf) < nbytes:
                break
            yield idx / float(sample_fps), np.frombuffer(buf, np.uint8).reshape(height, width, 3)
            idx += 1
    finally:
        try:
            proc.stdout.close()
        except Exception:  # noqa: BLE001
            pass
        proc.wait()


# --------------------------------------------------------------------------- 主流程


def scan_station(
    video: str,
    *,
    pack: ScenarioPack,
    lang: str = "zh",
    progress_path: str | Path | None = None,
    detector=None,
) -> StationScan:
    """跑完免费信号 + 判别式测量，产出占用曲线、拥挤分级与列车进站候选。

    `detector` 可注入（测试与自定义测量层用）；为 None 时按场景包声明构建 YOLOX。
    """
    from ..media.probe import VideoProbeError, probe

    th = pack.thresholds
    sample_fps = float(th.get("sample_fps", 2.0))
    detect_every = max(1, int(th.get("detect_every_n_samples", 2)))
    bin_s = float(th.get("bin_s", 10.0))
    min_box_h = float(th.get("min_box_h_px", 25.0))
    conf = float(getattr(pack.smallmodel, "conf_threshold", 0.15))

    try:
        prof = probe(video, count_frames=True)
    except VideoProbeError as exc:
        raise StationError("video_unreadable", str(exc)) from exc
    width, height = prof.width, prof.height
    if width <= 0 or height <= 0:
        raise StationError("video_unreadable", f"无法确定分辨率：{video}")

    det_note = ""
    if detector is None:
        detector, det_note = _build_detector(pack, conf)
        if detector is None:
            raise StationError("model_missing", det_note)

    scan = StationScan(video=video, duration_s=prof.duration_s, width=width, height=height,
                       sample_fps=sample_fps, model=getattr(detector, "model_id", "yolox"))

    prev_gray: np.ndarray | None = None
    n_detect = 0
    t0 = time.time()
    for t_s, frame in _iter_frames(video, width, height, sample_fps):
        gray = frame[:, :, 1]  # BGR 的 G 通道近似灰度，省一次转换
        activity = 0.0
        if prev_gray is not None:
            # 活动度 = **变化面积占比**（|diff| > 25 的像素比例，百分数）。
            # 为什么不用"平均灰度差"：整站画面整体明亮时，平均差会被大面积静止区域稀释，
            # 列车进站这种"局部大物体进入"反而测不出来（实测同一段素材平均差全程 2.0–13.9，
            # 中位 7.6，门限取不到任何候选）。变化面积占比对"局部突变"敏感。
            diff = np.abs(gray.astype(np.int16) - prev_gray.astype(np.int16))
            activity = float((diff > 25).mean() * 100.0)
        prev_gray = gray

        persons = 0
        max_h = 0
        detected = False
        if scan.n_samples % detect_every == 0:
            dets = detector.detect(frame, t_s=t_s, frame_index=scan.n_samples)
            detected = True
            n_detect += 1
            for d in dets:
                if d.label != "person":
                    continue
                h = d.bbox[3]
                if h < min_box_h:
                    continue
                persons += 1
                max_h = max(max_h, int(h))
        scan.samples.append(StationSample(t_s=round(t_s, 3), activity=round(activity, 4),
                                          persons=persons, max_box_h=max_h, detected=detected))
        scan.n_samples += 1
        if progress_path and scan.n_samples % 200 == 0:
            _write_progress(progress_path, "scan", scan.n_samples, f"已采样 {scan.n_samples} 帧")

    if scan.n_samples == 0:
        raise StationError("video_unreadable", "解码不到任何帧")

    _smooth_occupancy(scan.samples)
    _build_bins(scan, bin_s)
    _classify(scan, th)
    _detect_train_windows(scan, th)
    scan.notes.append(
        f"占用口径：整帧 person 检测（不切片），每秒约 1 帧，框高 ≥{min_box_h:.0f}px；"
        f"**是估计值不是精确人数**，检出可能漏检/误检"
    )
    scan.notes.append(
        "拥挤分级用**本机位自身分布的分位数**（p40/p85/p97），跨机位绝对阈值无效"
    )
    scan.notes.append(
        f"未复核「上不了车」：本轮只做免费信号与判别式测量（模型调用 {scan.calls} 次）"
    )
    scan.notes.append(
        "活动度突变候选**不等于**列车进站（也可能是大客流/照明变化）；"
        "是否真有列车须由门态复核的 `train_present` 字段确认"
    )
    _write_progress(progress_path, "scan", scan.n_samples,
                    f"占用曲线完成（{time.time()-t0:.0f}s，检测 {n_detect} 次）")
    return scan


def _build_detector(pack: ScenarioPack, conf: float):
    """优先用场景包声明的 YOLOX 权重；缺失时如实失败（不静默换模型）。"""
    from ..perception.detector import YoloXRoadUserDetector
    from ..smallmodel.detector import resolve_model_path

    sm = pack.smallmodel
    path = sm.model_path if (sm is not None and sm.enabled) else "var/models/yolox_s.onnx"
    resolved = resolve_model_path(path)
    if not resolved.exists():
        return None, f"权重不存在：{resolved}"
    det = YoloXRoadUserDetector(str(resolved), conf_threshold=conf, nms_threshold=0.45)
    if not det.available:
        return None, "; ".join(det.notes) or "YOLOX 加载失败"
    return det, ""


def _smooth_occupancy(samples: list[StationSample]) -> None:
    """3 样本中值滤波：杀掉检测闪烁（人时有时无），保留真实起伏。"""
    raw = [s.persons for s in samples]
    n = len(raw)
    for i, s in enumerate(samples):
        window = [raw[j] for j in range(max(0, i - 1), min(n, i + 2))]
        window.sort()
        s.persons = window[len(window) // 2]


def _build_bins(scan: StationScan, bin_s: float) -> None:
    buckets: dict[int, list[StationSample]] = {}
    for s in scan.samples:
        buckets.setdefault(int(s.t_s // bin_s), []).append(s)
    for idx in sorted(buckets):
        group = buckets[idx]
        occ = [g.persons for g in group]
        scan.bins.append(StationBin(
            t_s=round(idx * bin_s, 2),
            t_end=round((idx + 1) * bin_s, 2),
            occ_peak=max(occ) if occ else 0,
            occ_mean=round(sum(occ) / len(occ), 3) if occ else 0.0,
            activity=round(sum(g.activity for g in group) / len(group), 4) if group else 0.0,
        ))


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    arr = sorted(values)
    k = (len(arr) - 1) * (pct / 100.0)
    lo, hi = math.floor(k), math.ceil(k)
    if lo == hi:
        return float(arr[int(k)])
    return float(arr[lo] + (arr[hi] - arr[lo]) * (k - lo))


def _level_for(o: float, p40: float, p85: float, p97: float,
               n_min: float, b_min: float, c_min: float) -> str:
    """按占用数给出等级（分位 + 人数地板）。"""
    if o <= 0:
        return "empty"
    if o >= c_min and o >= p97:
        return "crowded"
    if o >= b_min and o >= p85:
        return "busy"
    if o >= n_min and o >= p40:
        return "normal"
    return "quiet"


def _classify(scan: StationScan, th: dict[str, float]) -> None:
    """按本机位自身分布分位数给每格分级。"""
    occ = [float(b.occ_peak) for b in scan.bins]
    p40 = _percentile(occ, float(th.get("quiet_pct", 40.0)))
    p85 = _percentile(occ, float(th.get("busy_pct", 85.0)))
    p97 = _percentile(occ, float(th.get("crowded_pct", 97.0)))
    scan.percentiles = {"occ_p40": round(p40, 3), "occ_p85": round(p85, 3), "occ_p97": round(p97, 3)}

    n_min = float(th.get("normal_min_persons", 2.0))
    b_min = float(th.get("busy_min_persons", 4.0))
    c_min = float(th.get("crowded_min_persons", 8.0))

    for b in scan.bins:
        o = float(b.occ_peak)
        b.level = _level_for(o, p40, p85, p97, n_min, b_min, c_min)
        b.level_basis = (
            f"occ={o:.0f}（地板 normal≥{n_min:.0f}/busy≥{b_min:.0f}/crowded≥{c_min:.0f}；"
            f"本机位 p40={p40:.0f}/p85={p85:.0f}/p97={p97:.0f}）"
        )

    order = {name: i for i, name in enumerate(LEVELS)}
    scan.peak_level = max((b.level for b in scan.bins), key=lambda x: order.get(x, 0)) if scan.bins else "empty"
    # 整段等级用**中位数占用**（这段的典型状态），**不是**全段最严重时刻、也不是 p90。
    # 为什么：整段里必然有 p97 的极端 10 秒格，若用"曾达到过的最高等级"定整段，
    # 实测 22 段素材里 21 段都是 crowded（2026-11-18）；若用 p90，按定义 p90 ≥ p85，
    # 22 段又全是 busy。中位数才有区分度。
    # 峰值等级（peak_level）与拥挤占比（busy_share）另外给出——三者合看才是"特别拥堵"。
    p50 = _percentile(occ, 50.0)
    p90 = _percentile(occ, 90.0)
    scan.percentiles["occ_p50"] = round(p50, 3)
    scan.percentiles["occ_p90"] = round(p90, 3)
    scan.overall_level = _level_for(p50, p40, p85, p97, n_min, b_min, c_min)


def _detect_train_windows(scan: StationScan, th: dict[str, float]) -> None:
    """列车进站候选：活动度突变（免费信号）。只是**候选**，不写成"有列车"。"""
    if not scan.bins:
        return
    acts = [b.activity for b in scan.bins]
    med = _percentile(acts, 50.0)
    p90 = _percentile(acts, float(th.get("train_activity_pct", 90.0)))
    gate = max(med * float(th.get("train_activity_ratio", 2.0)), p90)
    if gate <= 0:
        return
    idx = [i for i, b in enumerate(scan.bins) if b.activity >= gate]
    if not idx:
        return
    groups: list[list[int]] = [[idx[0]]]
    for i in idx[1:]:
        if i - groups[-1][-1] <= 2:
            groups[-1].append(i)
        else:
            groups.append([i])
    for g in groups:
        best = max(g, key=lambda i: scan.bins[i].activity)
        scan.train_windows.append((scan.bins[g[0]].t_s, scan.bins[g[-1]].t_end))
        scan.bins[best].level_basis += f"; activity={scan.bins[best].activity:.2f}≥{gate:.2f}（进站候选）"


def _occ_in(scan: StationScan, t0: float, t1: float) -> int:
    vals = [b.occ_peak for b in scan.bins if t0 <= b.t_s < t1]
    return max(vals) if vals else 0


def build_candidate_windows(scan: StationScan, th: dict[str, float]) -> list[StationWindow]:
    """把连续拥挤格合并成候选窗口（待复核）。"""
    busy = {"busy", "crowded"}
    windows: list[StationWindow] = []
    run: list[StationBin] = []
    for b in scan.bins:
        if b.level in busy:
            run.append(b)
        elif run:
            windows.append(_window_from(scan, run, th))
            run = []
    if run:
        windows.append(_window_from(scan, run, th))
    windows.sort(key=lambda w: -w.occ_peak)
    return windows


def _window_from(scan: StationScan, run: list[StationBin], th: dict[str, float]) -> StationWindow:
    pad = float(th.get("review_window_pad_s", 15.0))
    t0, t1 = run[0].t_s, run[-1].t_end
    win = StationWindow(
        t_s=t0, t_end=t1,
        occ_peak=max(b.occ_peak for b in run),
        occ_before=_occ_in(scan, t0 - pad, t0),
        occ_after=_occ_in(scan, t1, t1 + pad),
        activity_peak=max(b.activity for b in run),
    )
    for a, b in scan.train_windows:
        if a <= t1 and b >= t0:
            win.train_signal = "candidate"
            break
    return win


# --------------------------------------------------------------------------- 复核


def review_windows(
    windows: list[StationWindow],
    *,
    video_path: str,
    thresholds: dict[str, float],
    lang: str = "zh",
    model_fn=None,
    max_windows: int = 8,
    timeout_s: float = 45.0,
) -> dict[str, Any]:
    """对最拥挤的窗口做**有界**门态复核（宪法 III：通用模型只做语义）。

    `model_fn(images_b64: list[str], prompt: str) -> str` 由调用方注入；
    为 None 时全部保持 `unreviewed`（诚实降级，任务不失败）。
    """
    from ..scenario.packs.station_congestion import STATION_PROMPT_V1

    notes: list[str] = []
    calls = 0
    if model_fn is None:
        notes.append("大模型网关不可用：拥挤窗口未复核，「上不了车」只给拥挤分级，不给结论")
        for w in windows:
            w.verdict = "unreviewed"
            w.verdict_reason = "model_unavailable"
            w.missing = ["门态复核"]
        return {"calls": 0, "notes": notes}

    targets = windows[:max_windows]
    for w in windows[max_windows:]:
        w.verdict = "unreviewed"
        w.verdict_reason = "budget_exhausted"
        w.missing = ["门态复核（超出本轮复核上限）"]
    if len(windows) > max_windows:
        notes.append(f"候选窗口 {len(windows)} 个超过复核上限 {max_windows}，其余按未复核处理")

    for w in targets:
        imgs = _sample_window_b64(video_path, w)
        if not imgs:
            w.verdict = "unreviewed"
            w.verdict_reason = "frame_extract_failed"
            w.missing = ["复核帧"]
            continue
        try:
            raw = model_fn(imgs, STATION_PROMPT_V1)
        except Exception as exc:  # noqa: BLE001 - 降级留痕，不抛错
            w.verdict = "unreviewed"
            w.verdict_reason = f"model_error:{type(exc).__name__}"
            w.missing = ["门态复核"]
            continue
        calls += 1
        parsed = _parse_review(raw)
        w.review = parsed["fields"]
        w.quote = parsed["quote"]
        _apply_verdict(None, w, th=thresholds)

    return {"calls": calls, "notes": notes}


def _sample_window_b64(video_path: str, w: StationWindow) -> list[str]:
    """在窗口内取 3 帧（首/中/尾）编码 base64。"""
    import base64

    import cv2

    times = [w.t_s + (w.t_end - w.t_s) * f for f in (0.15, 0.5, 0.85)]
    cap = cv2.VideoCapture(video_path)
    out: list[str] = []
    try:
        for t in times:
            cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000.0)
            ok, frame = cap.read()
            if not ok or frame is None:
                continue
            frame = cv2.resize(frame, (480, int(480 * frame.shape[0] / frame.shape[1])))
            good, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 88])
            if good:
                out.append(base64.b64encode(buf.tobytes()).decode())
    finally:
        cap.release()
    return out


def _parse_review(raw) -> dict[str, Any]:
    """宽松解析；任何不合法的字段一律 unknown（不猜）。

    `raw` 可以是 str，也可以是 `LLMResult`（取其 `.text`）。
    """
    import re

    fields = {
        "train_present": "unknown",
        "psd_state": "unknown",
        "car_load": "unknown",
        "crowd_level": "unknown",
        "note": "",
    }
    text = (getattr(raw, "text", None) or (raw if isinstance(raw, str) else "")).strip()
    m = re.search(r"\{.*\}", text, re.S)
    blob = m.group(0) if m else text
    try:
        data = json.loads(blob)
        if isinstance(data, dict):
            for k in fields:
                v = str(data.get(k, "")).strip().lower()
                if k == "note":
                    fields[k] = str(data.get(k, ""))[:120]
                    continue
                if v in ("yes", "no", "open", "closed", "empty", "moderate", "full",
                         "low", "high", "unknown"):
                    fields[k] = v
            return {"fields": fields, "quote": text[:400]}
    except Exception:  # noqa: BLE001
        pass
    for k in ("train_present", "psd_state", "car_load", "crowd_level"):
        m2 = re.search(rf"{k}\"?\s*[:=]\s*\"?([a-z]+)", text)
        if m2 and m2.group(1) in ("yes", "no", "open", "closed", "empty", "moderate",
                                  "full", "low", "high", "unknown"):
            fields[k] = m2.group(1)
    return {"fields": fields, "quote": text[:400]}


def _apply_verdict(scan: StationScan, w: StationWindow, th: dict[str, float]) -> None:
    """把复核结果 + 占用曲线落成三态判定（证据不足 → unsure）。"""
    r = w.review or {}
    missing: list[str] = []
    drop_ratio = 0.0
    if w.occ_peak > 0:
        drop_ratio = max(0.0, (w.occ_peak - w.occ_after) / float(w.occ_peak))
    thr = float(th.get("retention_drop_ratio", 0.20))

    psd = r.get("psd_state", "unknown")
    load = r.get("car_load", "unknown")
    train = r.get("train_present", "unknown")

    if psd == "unknown":
        missing.append("门状态")
    if train == "unknown":
        missing.append("列车在场")
    if psd == "open" and load == "unknown":
        missing.append("车厢载客")

    if psd == "open" and load == "full" and drop_ratio < thr:
        w.verdict = "passive_retention"
        w.verdict_reason = f"开门且车厢满载，开门窗内占用仅下降 {drop_ratio*100:.0f}%（<{thr*100:.0f}%）"
        w.train_signal = "confirmed" if train == "yes" else w.train_signal
    elif psd == "open" and drop_ratio >= thr:
        w.verdict = "boarded_ok"
        w.verdict_reason = f"开门期间占用下降 {drop_ratio*100:.0f}%（≥{thr*100:.0f}%）"
    elif psd == "closed":
        w.verdict = "waiting_for_train"
        w.verdict_reason = "复核时屏蔽门关闭，不属于上车窗口"
    elif train == "no":
        w.verdict = "no_train"
        w.verdict_reason = "复核时画面无列车"
    else:
        w.verdict = "unsure"
        w.verdict_reason = "门态/载客证据不足，无法判定"
    w.missing = missing


# --------------------------------------------------------------------------- 产物


def station_payload(scan: StationScan, windows: list[StationWindow]) -> dict[str, Any]:
    counts: dict[str, int] = {}
    for b in scan.bins:
        counts[b.level] = counts.get(b.level, 0) + 1
    total = max(1, len(scan.bins))
    return {
        "schema": "panoptes.station_congestion/v1",
        "video": scan.video,
        "duration_s": round(scan.duration_s, 3),
        "resolution": f"{scan.width}x{scan.height}",
        "sample_fps": scan.sample_fps,
        "n_samples": scan.n_samples,
        "model": scan.model,
        "occupancy_semantics": OCCUPANCY_SEMANTICS,
        "percentiles": scan.percentiles,
        "level_counts": counts,
        "level_share": {k: round(v / total, 4) for k, v in sorted(counts.items())},
        "overall_level": scan.overall_level,
        "peak_level": scan.peak_level,
        "bins": [asdict(b) for b in scan.bins],
        "windows": [asdict(w) for w in windows],
        "train_windows": [[round(a, 2), round(b, 2)] for a, b in scan.train_windows],
        "notes": scan.notes,
        "model_calls": scan.calls,
        "reviewed": scan.reviewed,
    }


def _write_progress(path: str | Path | None, stage: str, n: int, message: str) -> None:
    if not path:
        return
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"stage": stage, "status": "running", "n": n, "message": message},
                            ensure_ascii=False) + "\n")


# --------------------------------------------------------------------------- 报告


def render_station_report(
    scan: StationScan,
    windows: list[StationWindow],
    *,
    lang: str = "zh",
    model: str = "",
    elapsed_s: float = 0.0,
    extra_notes: list[str] | None = None,
) -> str:
    """渲染站台拥挤分析报告（Markdown）。数字全部来自确定性管线。"""
    from ..i18n import strings as i18n

    L: list[str] = []
    L.append(f"# {i18n.t('station.report.title', lang)}")
    L.append("")
    L.append(f"> {i18n.t('station.report.provenance', lang, pack='station_congestion@1.0')}")
    L.append("")
    if scan.reviewed:
        L.append(f"> {i18n.t('station.report.reviewed', lang, model=model or '?')}")
    else:
        L.append(f"> {i18n.t('station.report.not_reviewed', lang)}")
    L.append("")

    counts: dict[str, int] = {}
    for b in scan.bins:
        counts[b.level] = counts.get(b.level, 0) + 1
    total = max(1, len(scan.bins))
    busy_share = (counts.get("busy", 0) + counts.get("crowded", 0)) / total
    occ_values = sorted(b.occ_peak for b in scan.bins)
    p95 = occ_values[int((len(occ_values) - 1) * 0.95)] if occ_values else 0
    peak = max(occ_values) if occ_values else 0

    L.append(f"## {i18n.t('station.report.section.summary', lang)}")
    L.append("")
    L.append(f"| {i18n.t('station.col.item', lang)} | {i18n.t('station.col.value', lang)} |")
    L.append("|---|---|")
    L.append(f"| {i18n.t('station.metric.duration', lang)} | {scan.duration_s:.1f} s |")
    L.append(f"| {i18n.t('station.metric.samples', lang)} | {scan.n_samples}（{scan.sample_fps:g} fps） |")
    L.append(f"| {i18n.t('station.metric.occupancy_peak', lang)} | {peak} |")
    L.append(f"| {i18n.t('station.metric.occupancy_p95', lang)} | {p95} |")
    L.append(f"| {i18n.t('station.metric.level', lang)} | "
             f"{i18n.t('station.level.' + scan.overall_level, lang)} |")
    L.append(f"| {i18n.t('station.metric.peak_level', lang)} | "
             f"{i18n.t('station.level.' + scan.peak_level, lang)} |")
    L.append(f"| {i18n.t('station.metric.busy_share', lang)} | {busy_share*100:.1f}% |")
    L.append(f"| {i18n.t('station.metric.train_candidates', lang)} | {len(scan.train_windows)} |")
    L.append(f"| {i18n.t('station.metric.model_calls', lang)} | {scan.calls} |")
    L.append("")
    L.append("| " + i18n.t("station.col.level", lang) + " | "
             + i18n.t("station.col.share", lang) + " |")
    L.append("|---|---|")
    for lv in LEVELS:
        if counts.get(lv):
            L.append(f"| {i18n.t('station.level.' + lv, lang)} | "
                     f"{counts[lv]/total*100:.1f}% |")
    L.append("")

    L.append(f"## {i18n.t('station.report.section.segments', lang)}")
    L.append("")
    if not windows:
        L.append(i18n.t("station.limit.no_segments", lang))
    else:
        L.append("| " + " | ".join([
            i18n.t("station.col.time", lang), i18n.t("station.col.occupancy", lang),
            i18n.t("station.col.level", lang), i18n.t("station.col.verdict", lang),
            i18n.t("station.col.reason", lang)]) + " |")
        L.append("|---|---|---|---|---|")
        for w in windows:
            L.append("| " + " | ".join([
                f"{w.t_s:.0f}–{w.t_end:.0f} s",
                f"≈{w.occ_peak}",
                i18n.t("station.level.crowded" if w.occ_peak >= 8 else "station.level.busy", lang),
                i18n.t("station.verdict." + w.verdict, lang),
                w.verdict_reason,
            ]) + " |")
    L.append("")

    if scan.train_windows:
        L.append(f"## {i18n.t('station.report.section.train', lang)}")
        L.append("")
        for a, b in scan.train_windows[:40]:
            L.append(f"- {a:.0f}–{b:.0f} s")
        L.append("")

    L.append(f"## {i18n.t('station.report.section.limits', lang)}")
    L.append("")
    for note in list(scan.notes) + list(extra_notes or []):
        L.append(f"- {note}")
    L.append("")
    L.append(f"> {i18n.t('station.limit.no_gt', lang)}")
    L.append("")
    L.append("---")
    L.append("")
    L.append(f"*{i18n.t('station.footer', lang, elapsed=elapsed_s, model=scan.model or '?')}*")
    return "\n".join(L)


# --------------------------------------------------------------------------- 编排


def run_station_analysis(
    video_path: str | Path,
    *,
    out_dir: str | Path,
    pack: ScenarioPack,
    lang: str = "zh",
    progress_path: str | Path | None = None,
    render_hud: bool = True,
    reviewer=None,
    camera_label: str = "",
    zones: list[dict] | None = None,
    detector=None,
) -> dict[str, Any]:
    """站台拥挤分析主入口。

    `reviewer` 由调用方注入：`(windows, video_path, thresholds, lang) -> {"calls": int, "notes": [...]}`
    （与 zone 的 adjudicator 同形）。为 None 时全部保持 `unreviewed`（诚实降级）。
    `detector` 可注入（测试与自定义测量层用）；为 None 时按场景包声明构建 YOLOX。
    """
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    t0 = time.time()

    scan = scan_station(str(video_path), pack=pack, lang=lang,
                        progress_path=progress_path, detector=detector)
    th = pack.thresholds
    windows = build_candidate_windows(scan, th)

    notes: list[str] = []
    calls = 0
    model = ""
    if reviewer is not None:
        res = reviewer(windows=windows, video_path=str(video_path), thresholds=th, lang=lang)
        if isinstance(res, dict):
            calls = int(res.get("calls", 0) or 0)
            model = str(res.get("model", "") or "")
            notes.extend(res.get("notes", []) or [])
    scan.calls = calls
    scan.reviewed = bool(calls)

    payload = station_payload(scan, windows)
    payload["model"] = model or scan.model
    payload["review_model"] = model
    (out / "station.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")

    elapsed = time.time() - t0
    report = render_station_report(scan, windows, lang=lang, model=model,
                                   elapsed_s=elapsed, extra_notes=notes)
    (out / f"report.{lang}.md").write_text(report, encoding="utf-8")
    (out / "report.md").write_text(report, encoding="utf-8")
    _write_progress(progress_path, "report", 0, "报告完成")

    if render_hud:
        try:
            from .render_station_video import render_station_video

            hnotes = render_station_video(
                str(video_path),
                bins=payload["bins"],
                samples=[{"t_s": s.t_s, "persons": s.persons,
                          "level": _level_at(scan, s.t_s)} for s in scan.samples],
                windows=payload["windows"],
                train_windows=payload["train_windows"],
                out_path=out / "station_annotated.mp4",
                width=scan.width, height=scan.height, lang=lang,
                camera_label=camera_label, zones=zones,
            )
            notes.extend(hnotes)
            _write_progress(progress_path, "hud", 0, "标注视频完成")
        except Exception as exc:  # noqa: BLE001 - HUD 失败不拖垮分析
            notes.append(f"HUD 渲染失败：{type(exc).__name__}: {exc}")
            _write_progress(progress_path, "hud", 0, f"HUD 渲染失败：{exc}")

    run_log = {
        "tool": "panoptes station (station_congestion)",
        "pack": f"{pack.id}@{pack.version}",
        "lang": lang,
        "video": str(video_path),
        "duration_s": round(scan.duration_s, 3),
        "samples": scan.n_samples,
        "calls": calls,
        "model": model or scan.model,
        "summary": {
            "overall_level": scan.overall_level,
            "level_counts": payload["level_counts"],
            "segments": len(windows),
            "train_candidates": len(scan.train_windows),
            "occupancy_peak": peak_of(scan),
        },
        "outputs": {
            "station_json": "station.json",
            "report": "report.md",
            "hud": "station_annotated.mp4" if (out / "station_annotated.mp4").exists() else "",
        },
        "notes": notes,
        "elapsed_s": round(elapsed, 2),
    }
    (out / "run_log.json").write_text(json.dumps(run_log, ensure_ascii=False, indent=1),
                                      encoding="utf-8")
    _write_progress(progress_path, "end", 0, "完成")
    return run_log


def peak_of(scan: StationScan) -> int:
    return max([b.occ_peak for b in scan.bins] + [0])


def _level_at(scan: StationScan, t_s: float) -> str:
    for b in scan.bins:
        if b.t_s <= t_s < b.t_end:
            return b.level
    return "empty"
