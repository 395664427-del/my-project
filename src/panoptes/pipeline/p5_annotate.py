"""P5 事件定型与 AR 标注渲染（设计文档 §4 P5、§6.1）。

**疑似门禁（宪法 Principle I）**：L4 定量测量未完成前，任何候选**不得**定型为 collision；
本模块的 `solidify()` 是唯一的事件构造入口，它在构造 `Event` 前先检查测量是否到位——
不到位的只能是 `suspected`，而 `Event` 的模型校验器会二次拒绝"无测量却 confirmed"的情况。

AR 标注包含：涉事目标半透明框 + 实体 ID + 角色标签、最近 2-3s 质心轨迹（渐隐尾迹）、
接触时刻高亮圈 + 时刻角标、每帧左上角绝对时间戳烧录；另出关键帧 contact sheet。

**框从哪里来**：本平台不使用专用检测模型（宪法 Principle III），因此 bbox 不是"检测"出来的，
而是**L4 模板匹配跟踪**的产物——测量既给数值曲线，也给框轨迹。无跟踪结果时，
本模块**不编造框**，而是如实登记"未能定位目标框"到事件局限中。
"""

from __future__ import annotations

import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from ..i18n import strings as i18n
from ..models.candidate import Candidate, LadderLevel
from ..models.event import (
    ConfirmationState,
    Event,
    EventLabel,
    EventType,
    Severity,
)
from ..models.evidence import Entity, Evidence, Measurement, MeasurementVerdict
from ..models.profile import VideoProfile
from ..scenario.schema import ScenarioPack

#: 事件类型 id → 核心传输类型（EventType 枚举）
_CORE_TYPES = {t.value for t in EventType}


@dataclass
class BoxTrack:
    """一个目标的逐帧框轨迹（来自 L4 跟踪，不是检测器的产物）。"""

    role: str
    t0: float
    fps: float
    boxes: list[tuple[float, float, float, float]]
    """[(x, y, w, h), ...]，逐帧；与 t0/fps 一起换算到绝对时间。"""

    def box_at(self, t_abs: float) -> tuple[float, float, float, float] | None:
        idx = int(round((t_abs - self.t0) * self.fps))
        if 0 <= idx < len(self.boxes):
            return self.boxes[idx]
        return None

    def trail(self, t_abs: float, seconds: float = 2.5) -> list[tuple[float, float]]:
        """最近 `seconds` 秒的质心轨迹（用于渐隐尾迹）。"""
        i_end = int(round((t_abs - self.t0) * self.fps))
        i_start = max(0, i_end - int(round(seconds * self.fps)))
        pts: list[tuple[float, float]] = []
        for i in range(i_start, min(i_end + 1, len(self.boxes))):
            x, y, w, h = self.boxes[i]
            pts.append((x + w / 2.0, y + h / 2.0))
        return pts


@dataclass
class SolidifyInput:
    candidate: Candidate
    measurement: Measurement | None = None
    boxes: list[BoxTrack] = field(default_factory=list)
    measurement_fps: float = 0.0
    """测量的抽帧率——用于把测量序列的下标换算成绝对时刻。"""

    gap_zero_tol: float = 2.0
    biography: str = ""
    model_quote: str = ""
    prompt_versions: list[str] = field(default_factory=list)
    frames_for_evidence: list[str] = field(default_factory=list)
    contradictions: list[str] = field(default_factory=list)
    limitations: list[str] = field(default_factory=list)
    entities_raw: list[dict] = field(default_factory=list)
    source_type_id: str = "collision"
    confidence: float | None = None


@dataclass
class SolidifyResult:
    events: list[Event] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def suspected_only(self) -> list[Event]:
        return [e for e in self.events if e.state is ConfirmationState.SUSPECTED]


# ---------------------------------------------------------------------------
# 事件定型
# ---------------------------------------------------------------------------
def evidence_frames(
    video_path: str,
    out_dir: str | Path,
    t_start: float,
    t_end: float,
    *,
    fps: float,
    duration_s: float = 0.0,
    n: int = 3,
    width: int = 640,
) -> list[str]:
    """落盘**证据帧**并返回其相对引用（FR-033 的证据链第一元）。

    为什么要真落盘而不是只写时刻：报告要求"帧引用 + 测量值 + 模型原话"三元组，
    帧引用必须是**可打开的文件**，才能让人工复核者看到判定依据。
    默认取事件区间的前/中/后三帧（宪法「性能与成本基线」的三元组封顶思路）。

    时刻会按 `duration_s` 向内收缩一帧，避免请求落在视频末尾之外导致少一帧；
    仍取不到的帧直接跳过（少一帧也不伪造引用）。
    """
    import cv2

    out_dir = Path(out_dir)
    (out_dir / "frames").mkdir(parents=True, exist_ok=True)
    anchor = (t_start + t_end) / 2.0
    times = [t_start + (t_end - t_start) * f for f in (0.0, 0.5, 1.0)][:max(1, n)]
    if t_end - t_start < 1.0:
        times = [max(0.0, anchor)]
    if duration_s > 0 and fps > 0:
        limit = max(0.0, duration_s - 1.0 / fps)
        times = [min(t, limit) for t in times]

    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        return []
    refs: list[str] = []
    seen: set[int] = set()
    try:
        for t in times:
            idx = int(round(t * (fps or 25.0)))
            if idx in seen:
                continue
            seen.add(idx)
            cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
            ok, frame = cap.read()
            if not ok or frame is None:
                continue
            scale = width / float(frame.shape[1]) if frame.shape[1] else 1.0
            if scale < 1.0:
                frame = cv2.resize(
                    frame, (width, max(1, int(round(frame.shape[0] * scale))))
                )
            name = f"f_{t:07.2f}s.jpg".replace(".", "_", 1).replace("_s", "s")
            path = out_dir / "frames" / name
            cv2.imwrite(str(path), frame, [int(cv2.IMWRITE_JPEG_QUALITY), 88])
            refs.append(f"frames/{name}")
    finally:
        cap.release()
    return refs


def readable_quote(raw: str, *, limit: int = 300) -> str:
    """把模型原文整理成**可读且逐字**的一句「原话」。

    结构化提示词（V-gap / V-track）的返回是 JSON。直接把 JSON 原文塞进证据卡，
    人工复核者看到的是 `{"dynamics": "...", ...}` 而不是模型说的话——实测在控制台的
    AR 证据卡上就是这么露出来的。这里做的是**摘取字段值**，不是改写：

    - 能解析成 JSON → 取 biography / dynamics / reason / disagreement_note 中第一个非空字段的**原值**，
      并标注字段名，让复核者知道这句话来自哪个字段；
    - 截断导致 JSON 不完整 → 用正则抓 `"字段": "值"` 的第一个匹配（仍是逐字值）；
    - 都抓不到 → 原样返回（并标注"结构化输出未完整解析"），不编造。
    """
    text = (raw or "").strip()
    if not text or not text.lstrip().startswith("{"):
        return text[:limit]

    import json as _json
    import re as _re

    fields = ("biography", "dynamics", "reason", "disagreement_note")
    try:
        data = _json.loads(text)
        if isinstance(data, dict):
            for f in fields:
                v = data.get(f)
                if isinstance(v, str) and v.strip():
                    return f"{v.strip()[:limit]}（结构化字段：{f}）"
    except Exception:
        pass
    for f in fields:
        m = _re.search(rf'"{f}"\s*:\s*"([^"\\]{{1,{limit}}})', text)
        if m:
            return f"{m.group(1).strip()}（结构化字段：{f}）"
    return f"{text[:limit]}（结构化输出未完整解析，原文截断展示）"


def solidify(
    inputs: list[SolidifyInput],
    profile: VideoProfile,
    pack: ScenarioPack,
    *,
    lang: str = "zh",
) -> SolidifyResult:
    """把候选/测量/描述固化为事件。"""
    result = SolidifyResult()
    known_types = {e.id for e in pack.event_types}
    skipped: list[str] = []
    for item in inputs:
        type_id = str(item.source_type_id or "")
        if not type_id or type_id not in known_types:
            # 场景包已禁用该类型（或测量判定为正常）：不构造事件，也不借用别的类型名冒充。
            skipped.append(type_id or "normal")
            continue
        idx = len(result.events) + 1
        event = _build_event(idx, item, profile, pack, lang=lang)
        result.events.append(event)

    if skipped:
        result.notes.append(
            f"{len(skipped)} 个候选未定型：事件类型 {', '.join(sorted(set(skipped)))} "
            f"不在当前场景包启用的类型中（或测量判定为正常）——不伪造事件名称与处置指引"
        )
    n_susp = len(result.suspected_only)
    result.notes.append(
        f"事件定型 {len(result.events)} 起（已定型 {len(result.events) - n_susp}、"
        f"疑似 {n_susp}）"
    )
    missing_boxes = sum(
        1 for e in result.events if not any(getattr(x, "bbox_track", []) for x in e.entities)
    )
    if missing_boxes:
        result.notes.append(
            f"{missing_boxes} 起事件未能定位目标框（无 L4 跟踪结果），"
            f"标注视频中这些事件只画时刻标记不画目标框——不编造框"
        )
    return result


def _build_event(
    idx: int,
    item: SolidifyInput,
    profile: VideoProfile,
    pack: ScenarioPack,
    *,
    lang: str,
) -> Event:
    cand = item.candidate
    type_id = item.source_type_id
    core = type_id if type_id in _CORE_TYPES else "near_miss"
    spec = pack.spec_of(type_id)
    core = spec.resolved_core_type if spec else core

    label = (
        EventLabel.NEAR_MISS
        if (spec and spec.label == "near_miss") or core == "near_miss"
        else EventLabel.EVENT
    )
    severity = Severity(spec.severity) if spec else Severity.MEDIUM

    # ---- 疑似门禁（宪法 Principle I）----
    m = item.measurement
    if m is not None and m.verdict is MeasurementVerdict.COLLISION and core == "collision":
        state = ConfirmationState.CONFIRMED
    else:
        state = ConfirmationState.SUSPECTED

    # ---- 实体：只接受通过锚定校验的描述，不编造 ----
    entities: list[Entity] = []
    limitations = list(item.limitations)
    for raw in item.entities_raw:
        desc = str(raw.get("desc") or "").strip()
        role = _neutral_role(raw.get("role"), len(entities) + 1)
        if not desc:
            continue
        bbox_track: list[list[float]] = []
        for bt in item.boxes:
            if bt.role == role or not role:
                bbox_track = [
                    [round(bt.t0 + i / bt.fps, 3), *[round(v, 1) for v in box]]
                    for i, box in enumerate(bt.boxes)
                ]
                break
        try:
            entities.append(Entity(role=role, desc=desc, bbox_track=bbox_track))
        except ValueError as exc:
            limitations.append(f"实体描述未满足锚定规范（已剔除）：{desc[:40]}｜{exc}")

    if not entities:
        limitations.append(
            "本事件无可用的锚定实体描述（模型输出未满足「方位+颜色+类别」规范）——"
            "已按诚实降级处理，不作为可引用的实体结论"
        )

    # ---- 证据三元组 ----
    quotes: list[str] = []
    if item.model_quote:
        ver = f"（{', '.join(item.prompt_versions)}）" if item.prompt_versions else ""
        quotes.append(f"{readable_quote(item.model_quote)}{ver}")
    evidence = Evidence(
        frames=list(item.frames_for_evidence),
        measurement=m,
        model_quotes=quotes,
    )
    if not evidence.is_complete:
        limitations.append(
            f"证据三元组不完整（缺 {'/'.join(evidence.missing_parts)}）——"
            f"本事件不进入报告正文，只在「已知局限」中登记"
        )

    rationale_parts = []
    if item.biography:
        rationale_parts.append(f"连续过程：{item.biography[:120]}")
    if m is not None:
        rationale_parts.append(
            f"测量结论：{m.verdict.value}（方法 {m.method}，"
            f"冲击转折 {m.impact_detected}，"
            f"终点间隙 {'—' if m.gap_px_end is None else f'{m.gap_px_end:.1f}px'}）"
        )
    if cand.dynamics:
        rationale_parts.append(f"窗口动态：{cand.dynamics[:80]}")

    t_contact = None
    if m is not None and m.verdict is MeasurementVerdict.COLLISION:
        t_contact = _contact_moment(item, cand)

    # 候选区间过宽时如实登记：时间定位精度依赖 P4 的接触时刻，而不是候选窗本身
    if (cand.t_end - cand.t_start) > 10.0:
        limitations.append(
            f"事件区间较宽（{cand.t_start:.1f}-{cand.t_end:.1f}s）："
            f"初筛把整段异常运动合并为一个候选；精确时刻请以"
            f"{'接触时刻 ' + format(t_contact, '.1f') + 's' if t_contact is not None else 'P4 测量结论'} 为准"
        )

    return Event(
        event_id=f"evt_{idx:03d}",
        video_id=profile.video_id,
        type=EventType(core),
        severity=severity,
        label=label,
        t_start=round(cand.t_start, 2),
        t_end=round(cand.t_end, 2),
        t_contact_est=t_contact,
        entities=entities,
        evidence=evidence,
        confidence=float(item.confidence if item.confidence is not None else (cand.confidence or 0.0)),
        rationale="；".join(rationale_parts),
        human_review=True,
        state=state,
        trigger=cand.trigger,
        reached_level=cand.target_level or LadderLevel.L2,
        # 兜底用引擎词表（仍是双语），但**只有**在场景包意外缺该类型时才会走到；
        # 正常路径下名称与处置指引全部来自场景包（宪法 VII）。
        name_zh=pack.name_of(type_id, "zh") or i18n.event_type_name(core, "zh"),
        name_en=pack.name_of(type_id, "en") or i18n.event_type_name(core, "en"),
        guidance_zh=pack.guidance_of(type_id, "zh") or i18n.guidance(core, "zh") or i18n.guidance("near_miss", "zh"),
        guidance_en=pack.guidance_of(type_id, "en") or i18n.guidance(core, "en") or i18n.guidance("near_miss", "en"),
        limitations=limitations,
        contradictions=list(item.contradictions),
    )


def _contact_moment(item: SolidifyInput, cand: Candidate) -> float:
    """接触时刻：取**间隙首次归零**的那一帧（比"候选区间末端"精确得多）。

    没有间隙曲线时退化为候选区间末端，并保持为估计值——不假装精确。
    """
    m = item.measurement
    if m is not None and m.gap_series and item.measurement_fps > 0:
        for idx, gap in enumerate(m.gap_series):
            if gap <= item.gap_zero_tol:
                return round(cand.t_start + idx / item.measurement_fps, 2)
    return round(cand.t_end, 2)


def _neutral_role(raw, fallback_idx: int) -> str:
    """把角色标签中性化：禁止"责任方/被撞方"等责任归属措辞（宪法「产品红线」）。"""
    text = str(raw or "").strip()
    for bad in ("责任", "被撞方", "肇事", "过错"):
        if bad in text:
            return f"目标{fallback_idx}"
    return text or f"目标{fallback_idx}"


# ---------------------------------------------------------------------------
# AR 标注渲染
# ---------------------------------------------------------------------------
def render_annotated_video(
    video_path: str,
    out_path: str | Path,
    events: list[Event],
    *,
    profile: VideoProfile,
    box_tracks: dict[str, list[BoxTrack]] | None = None,
    render_fps: int = 10,
    width: int = 960,
    highlight_s: float = 0.6,
) -> tuple[bool, list[str]]:
    """渲染 AR 标注视频（H.264）。返回 (是否成功, 说明)。

    若编码失败，返回 (False, 原因)——调用方须把失败**写进报告**，不得静默跳过交付物。
    """
    import cv2

    box_tracks = box_tracks or {}
    notes: list[str] = []
    tmp_dir = tempfile.mkdtemp(prefix="panoptes_render_")
    frames_dir = Path(tmp_dir) / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)

    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        return False, ["无法打开视频，标注渲染失败"]

    src_fps = profile.fps or 25.0
    step = max(1, int(round(src_fps / max(1, render_fps))))
    scale = width / float(profile.width) if profile.width else 1.0
    idx = 0
    written = 0
    try:
        while True:
            ok, frame = cap.read()
            if not ok or frame is None:
                break
            if idx % step == 0:
                t_abs = idx / src_fps
                frame = cv2.resize(frame, (width, int(round(profile.height * scale))))
                frame = _draw_frame(frame, t_abs, events, box_tracks, highlight_s, scale)
                cv2.imwrite(
                    str(frames_dir / f"f_{written:06d}.jpg"),
                    frame,
                    [int(cv2.IMWRITE_JPEG_QUALITY), 92],
                )
                written += 1
            idx += 1
    finally:
        cap.release()

    if written == 0:
        return False, ["没有可用帧，标注渲染失败"]

    cmd = [
        "ffmpeg", "-y", "-v", "error",
        "-framerate", str(render_fps),
        "-i", str(frames_dir / "f_%06d.jpg"),
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "26",
        str(out_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        return False, [f"ffmpeg 编码失败：{proc.stderr.strip()[:300]}"]
    notes.append(f"标注视频渲染 {written} 帧 @{render_fps}fps → {Path(out_path).name}")
    notes.append(f"帧内时间戳已烧录；接触时刻高亮 ±{highlight_s}s")
    return True, notes


def _draw_frame(frame, t_abs: float, events, box_tracks, highlight_s: float, scale: float):
    import cv2

    from ..media.frames import stamp_timestamp

    h, w = frame.shape[:2]
    overlay = frame.copy()

    for ev in events:
        inside = ev.t_start <= t_abs <= ev.t_end
        # 目标框与轨迹
        for ent in ev.entities:
            role = getattr(ent, "role", "")
            for bt in box_tracks.get(role, []):
                box = bt.box_at(t_abs)
                if box is None:
                    continue
                x, y, bw, bh = [int(round(v * scale)) for v in box]
                color = (0, 0, 200) if ev.type.value == "collision" else (0, 150, 240)
                cv2.rectangle(overlay, (x, y), (x + bw, y + bh), color, -1)
                cv2.rectangle(frame, (x, y), (x + bw, y + bh), color, 2)
                # 轨迹尾迹（渐隐）
                for j, (cx, cy) in enumerate(bt.trail(t_abs)):
                    fade = (j + 1) / max(1, len(bt.trail(t_abs)))
                    cv2.circle(
                        frame,
                        (int(round(cx * scale)), int(round(cy * scale))),
                        2,
                        (int(255 * fade), int(255 * (1 - fade)), 0),
                        -1,
                    )
                label = f"{role} {getattr(ent, 'desc', '')[:24]}"
                _label(frame, label, (x, max(14, y - 18)), color)

        # 事件区间标记
        if inside:
            _label(
                frame,
                f"{ev.name_en if ev.name_en else ev.type.value} {ev.t_start:.1f}-{ev.t_end:.1f}s",
                (8, h - 14),
                (0, 0, 160),
            )
            # 接触时刻高亮圈 + 闪光
            if ev.t_contact_est is not None and abs(t_abs - ev.t_contact_est) <= highlight_s:
                pulse = int(120 + 100 * abs(np.sin(t_abs * 8.0)))
                cx, cy = w // 2, h // 2
                cv2.circle(frame, (cx, cy), max(30, int(min(w, h) * 0.28)), (0, 255, 255), 3)
                cv2.putText(
                    frame,
                    f"CONTACT t={ev.t_contact_est:.1f}s",
                    (cx - 90, cy - max(36, int(min(w, h) * 0.30))),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 0), 4, cv2.LINE_AA,
                )
                cv2.putText(
                    frame,
                    f"CONTACT t={ev.t_contact_est:.1f}s",
                    (cx - 90, cy - max(36, int(min(w, h) * 0.30))),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 200 + pulse % 55, 255), 2, cv2.LINE_AA,
                )

    cv2.addWeighted(overlay, 0.22, frame, 0.78, 0, frame)

    # 绝对时间戳烧录（左上角）
    from PIL import Image

    pil = Image.fromarray(frame[:, :, ::-1])
    stamp_timestamp(pil, t_abs, 1.0)  # fps=1 使标签读作绝对秒数
    out = np.array(pil)[:, :, ::-1]
    return np.ascontiguousarray(out)


def _label(frame, text: str, org: tuple[int, int], color: tuple[int, int, int]) -> None:
    import cv2

    cv2.putText(frame, text, org, cv2.FONT_HERSHEY_SIMPLEX, 0.52, (0, 0, 0), 4, cv2.LINE_AA)
    cv2.putText(frame, text, org, cv2.FONT_HERSHEY_SIMPLEX, 0.52, color, 2, cv2.LINE_AA)


def render_contact_sheet(
    video_path: str,
    out_path: str | Path,
    events: list[Event],
    *,
    profile: VideoProfile,
    cols: int = 4,
    rows: int = 3,
    tile_w: int = 320,
) -> tuple[bool, list[str]]:
    """关键帧 contact sheet：优先取接触时刻/事件中心附近的帧。"""
    import cv2
    from PIL import Image

    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        return False, ["无法打开视频，contact sheet 生成失败"]

    src_fps = profile.fps or 25.0
    wanted: list[float] = []
    for ev in events:
        anchor = ev.t_contact_est if ev.t_contact_est is not None else ev.t_center
        span = max(0.5, (ev.t_end - ev.t_start) / 2.0)
        for frac in (-0.6, 0.0, 0.6):
            t = min(profile.duration_s, max(0.0, anchor + frac * span))
            if all(abs(t - w) > 0.3 for w in wanted):
                wanted.append(t)
    if not wanted:
        wanted = [round(profile.duration_s * f, 2) for f in (0.25, 0.5, 0.75)]

    tiles: list[Image.Image] = []
    tile_h = max(1, int(tile_w * profile.height / max(1, profile.width)))
    for t in wanted[: cols * rows]:
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(round(t * src_fps)))
        ok, frame = cap.read()
        if not ok or frame is None:
            continue
        img = Image.fromarray(
            cv2.cvtColor(cv2.resize(frame, (tile_w, tile_h)), cv2.COLOR_BGR2RGB)
        )
        from ..media.frames import stamp_timestamp

        stamp_timestamp(img, t, 1.0)
        tiles.append(img)
    cap.release()
    if not tiles:
        return False, ["未能取到任何关键帧，contact sheet 生成失败"]

    sheet = Image.new("RGB", (cols * tile_w, rows * tile_h), (18, 18, 20))
    for i, tile in enumerate(tiles):
        r, c = divmod(i, cols)
        sheet.paste(tile, (c * tile_w, r * tile_h))
    sheet.save(out_path, quality=90)
    return True, [f"contact sheet {len(tiles)} 帧 → {Path(out_path).name}"]


def review_suggestions(events: list[Event], *, lang: str = "zh") -> list[str]:
    """生成人工复核建议（措辞限于"建议复核"，不做责任认定）。"""
    out: list[str] = []
    for ev in sorted(events, key=lambda e: e.t_start):
        reasons: list[str] = []
        if ev.t_contact_est is not None:
            reasons.append(i18n.t("review.reason_contact_est", lang))
        if ev.confidence < 0.6:
            reasons.append(i18n.t("review.reason_low_confidence", lang))
        if ev.state is ConfirmationState.SUSPECTED:
            reasons.append(i18n.t("review.reason_suspected", lang))
        if any("伪影" in lim for lim in ev.limitations):
            reasons.append(i18n.t("review.reason_artifact", lang))
        anchor = ev.t_contact_est if ev.t_contact_est is not None else ev.t_center
        out.append(
            i18n.t(
                "review.suggest",
                lang,
                t=f"{anchor:.1f}",
                reason="；".join(reasons) if reasons else ev.type.value,
            )
        )
    return out
