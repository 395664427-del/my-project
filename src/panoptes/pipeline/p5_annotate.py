"""P5 事件定型与 AR 标注渲染（设计文档 §4 P5、§6.1）。

**疑似门禁（宪法 Principle I）**：L4 定量测量未完成前，任何候选**不得**定型为 collision；
本模块的 `solidify()` 是唯一的事件构造入口，它在构造 `Event` 前先检查测量是否到位——
不到位的只能是 `suspected`，而 `Event` 的模型校验器会二次拒绝"无测量却 confirmed"的情况。

AR 标注包含：涉事目标半透明框 + 实体 ID + 角色标签、接触时刻高亮圈 + 时刻角标、
每帧左上角绝对时间戳烧录；另出关键帧 contact sheet。**不画运动尾迹**：尾迹点没有
身份含义，容易被误读成事件轨迹。

**框从哪里来**：本管线不使用专用检测模型（宪法 Principle III），因此 bbox 不是"检测"出来的，
而是**L4 模板匹配跟踪**的产物——测量既给数值曲线，也给框轨迹。轨迹的 role 是中性的
「目标1/目标2」，与模型给出的实体描述通常不同名；本模块**不猜**谁是谁：未能绑定实体时，
框按「测量目标 A/B」标注，并在事件局限中写明"只是自动选取的测量对象，不代表事故当事人"。
没有轨迹时不画框。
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
from ..models.evidence import (
    Entity,
    Evidence,
    Measurement,
    MeasurementValidity,
    MeasurementVerdict,
)
from ..models.profile import VideoProfile
from ..scenario.schema import ScenarioPack
from ..scenario.taxonomy import classify_event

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

    # 008 感知轨迹元数据（旧模板链路缺省为空）
    track_id: int | None = None
    class_name: str = ""
    source: str = ""
    quality: float | None = None

    def box_at(self, t_abs: float) -> tuple[float, float, float, float] | None:
        idx = int(round((t_abs - self.t0) * self.fps))
        if 0 <= idx < len(self.boxes):
            return self.boxes[idx]
        return None

@dataclass
class SolidifyInput:
    candidate: Candidate
    measurement: Measurement | None = None
    boxes: list[BoxTrack] = field(default_factory=list)
    measurement_fps: float = 0.0
    """测量的抽帧率——用于把测量序列的下标换算成绝对时刻。"""
    measurement_t0: float = 0.0
    """测量曲线第 0 个点的绝对时刻（小模型种子可能落在候选窗中段）。"""
    t_contact_est: float | None = None
    """感知链路给出的接触/冲击时刻；旧链路为 None，回退到间隙首次归零。"""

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
    perception: object | None = None
    """008 PerceptionSummary；旧链路为 None。"""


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
    focus_t: float | None = None,
) -> list[str]:
    """落盘**证据帧**并返回其相对引用（FR-033 的证据链第一元）。

    为什么要真落盘而不是只写时刻：报告要求"帧引用 + 测量值 + 模型原话"三元组，
    帧引用必须是**可打开的文件**，才能让人工复核者看到判定依据。
    默认取事件区间的前/中/后三帧（宪法「性能与成本基线」的三元组封顶思路）。

    有可靠接触时刻时，中间那帧改取接触时刻：候选窗常因前补上下文而变长，
    区间中点可能落在碰撞后的静止画面上，反而看不到撞击瞬间。
    """
    import cv2

    out_dir = Path(out_dir)
    (out_dir / "frames").mkdir(parents=True, exist_ok=True)
    anchor = (t_start + t_end) / 2.0
    if focus_t is not None and t_start < float(focus_t) < t_end:
        anchor = float(focus_t)
        times = [t_start, anchor, t_end][:max(1, n)]
    else:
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
    # “已定型”只表示**本事件类型**已被 L4 测量收口：碰撞要有 collision 判据，
    # 险情要有 near_miss 判据。险情被收口不等于发生了碰撞，分类仍写“未接触”。
    # 置信度低于 0.5 说明跟踪大量丢失，此时即使 verdict 看似收口也不许定型。
    m = item.measurement
    reliable = m is not None and m.confidence >= 0.5
    v3 = m is not None and m.validity is not MeasurementValidity.UNKNOWN
    if m is not None and m.validity is MeasurementValidity.INVALID:
        # 无效测量只能 suspected / measurement-invalid；绝不能 confirmed。
        state = ConfirmationState.SUSPECTED
    elif core == "collision":
        deterministic = m is not None and m.deterministic_impact
        if v3:
            state = (
                ConfirmationState.CONFIRMED
                if (
                    m.collision_gate_passed
                    and bool(item.frames_for_evidence)
                    and (bool(item.model_quote) or deterministic)
                )
                else ConfirmationState.SUSPECTED
            )
        elif reliable and m.verdict is MeasurementVerdict.COLLISION:
            state = ConfirmationState.CONFIRMED
        else:
            state = ConfirmationState.SUSPECTED
    elif core == "near_miss":
        if v3:
            state = (
                ConfirmationState.CONFIRMED
                if m.validity is MeasurementValidity.VALID
                and m.verdict is MeasurementVerdict.NEAR_MISS
                else ConfirmationState.SUSPECTED
            )
        elif reliable and m.verdict is MeasurementVerdict.NEAR_MISS:
            state = ConfirmationState.CONFIRMED
        else:
            state = ConfirmationState.SUSPECTED
    else:
        state = ConfirmationState.SUSPECTED

    # ---- 实体：只接受通过锚定校验的描述，不编造 ----
    entities: list[Entity] = []
    limitations = list(item.limitations)
    if m is not None and m.validity is MeasurementValidity.INVALID:
        limitations.append(
            "测量无效（{reason}）：不能判定是否接触，也不能写成“未接触/无事故”。".format(
                reason=getattr(m.invalid_reason, "value", None) or "原因未知"
            )
        )
    elif m is not None and m.deterministic_impact:
        limitations.append(
            "单方事故由**轨迹运动学**判定（航向突变/横向位移/姿态翻转/速度骤降）；"
            "像素证据能证明车辆发生剧烈失控，但不能精确指认撞到的是哪一段护栏/固定物，"
            "接触部位与责任仍需人工复核。"
        )
    elif v3 and core == "collision" and state is ConfirmationState.SUSPECTED:
        if not m.collision_gate_passed:
            limitations.append(
                "测量未满足 confirmed 的硬条件（有效测量 + 冲击 + 强碰撞后证据 + "
                "身份可分 + 覆盖≥0.70）——按疑似碰撞登记"
            )
    if m is not None and m.confidence < 0.5:
        limitations.append(
            f"L4 测量置信度 {m.confidence:.2f} 低于定型门槛 0.50"
            f"（跟踪丢失较多）——事件保持疑似"
        )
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
    elif not any(getattr(x, "bbox_track", []) for x in entities):
        if item.boxes:
            limitations.append(
                f"{len(item.boxes)} 条 L4 跟踪轨迹未能绑定到实体描述——"
                f"标注视频与 AR HUD 用「测量目标 A/B」标注，它们只是自动选取的"
                f"测量对象，不代表事故当事人，也不用于指认哪个描述对应哪个目标"
            )
        else:
            limitations.append(
                "无 L4 跟踪结果——标注视频只画事件时刻标记，不画目标框（不编造框）"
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
            f"最小间隙 {'—' if m.gap_px_min is None else f'{m.gap_px_min:.1f}px'}，"
            f"终点间隙 {'—' if m.gap_px_end is None else f'{m.gap_px_end:.1f}px'}）"
        )
        if m.deterministic_impact and m.notes:
            rationale_parts.append(f"确定性感知：{m.notes[:180]}")
    if cand.dynamics:
        rationale_parts.append(f"窗口动态：{cand.dynamics[:80]}")

    t_contact = None
    if m is not None and m.verdict is MeasurementVerdict.COLLISION:
        t_contact = (
            round(item.t_contact_est, 3)
            if item.t_contact_est is not None
            else contact_moment(item, cand)
        )

    # 候选区间过宽时如实登记：时间定位精度依赖 P4 的接触时刻，而不是候选窗本身
    if (cand.t_end - cand.t_start) > 10.0:
        limitations.append(
            f"事件区间较宽（{cand.t_start:.1f}-{cand.t_end:.1f}s）："
            f"初筛把整段异常运动合并为一个候选；精确时刻请以"
            f"{'接触时刻 ' + format(t_contact, '.1f') + 's' if t_contact is not None else 'P4 测量结论'} 为准"
        )

    confidence = float(
        item.confidence if item.confidence is not None else (cand.confidence or 0.0)
    )
    if m is not None and m.validity is MeasurementValidity.INVALID:
        # 测量无效时，模型口供不能支撑高置信度：上限 0.50，避免把“没测到”显示成
        # 95% 的疑似碰撞。
        confidence = min(confidence, 0.5)

    # 接触时刻可能落在候选窗之外（P4 的接触点来自独立采样/单方事故回填）。
    # 不裁剪测量值，而是把事件窗扩展到覆盖接触时刻，并在 limitations 里说明；
    # 事件模型要求 confirmed collision 的 t_contact_est ∈ [t_start, t_end]。
    event_start = float(cand.t_start)
    event_end = float(cand.t_end)
    if t_contact is not None and not (event_start <= t_contact <= event_end):
        limitations.append(
            f"接触时刻 {t_contact:.2f}s 在候选窗 {event_start:.2f}-{event_end:.2f}s 之外："
            "事件窗按接触时刻扩展，不裁剪测量"
        )
        event_start = min(event_start, t_contact - 0.01)
        event_end = max(event_end, t_contact + 0.01)

    event = Event(
        event_id=f"evt_{idx:03d}",
        video_id=profile.video_id,
        type=EventType(core),
        severity=severity,
        label=label,
        t_start=round(event_start, 2),
        t_end=round(event_end, 2),
        t_contact_est=t_contact,
        entities=entities,
        evidence=evidence,
        perception=item.perception,
        confidence=confidence,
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
    event.category_zh, event.category_en, event.category_code = classify_event(event, pack)
    return event


def contact_moment(item: SolidifyInput, cand: Candidate) -> float:
    """接触时刻：优先用感知链路的冲击时刻；旧链路取间隙首次归零。

    没有间隙曲线时退化为候选区间末端，并保持为估计值——不假装精确。
    """
    if item.t_contact_est is not None:
        return round(item.t_contact_est, 3)
    m = item.measurement
    if m is not None and m.gap_series and item.measurement_fps > 0:
        t0 = item.measurement_t0 or cand.t_start
        for idx, gap in enumerate(m.gap_series):
            if gap <= item.gap_zero_tol:
                return round(t0 + idx / item.measurement_fps, 2)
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
    unbound_tracks: dict[str, list[BoxTrack]] | None = None,
    render_fps: int = 10,
    width: int = 960,
    highlight_s: float = 0.6,
) -> tuple[bool, list[str]]:
    """渲染 AR 标注视频（H.264）。返回 (是否成功, 说明)。

    若编码失败，返回 (False, 原因)——调用方须把失败**写进报告**，不得静默跳过交付物。
    """
    import cv2

    box_tracks = box_tracks or {}
    unbound_tracks = unbound_tracks or {}
    notes: list[str] = []
    tmp_dir = tempfile.mkdtemp(prefix="panoptes_render_")
    frames_dir = Path(tmp_dir) / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)

    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        return False, ["无法打开视频，标注渲染失败"]

    src_fps = profile.fps or 25.0
    step = max(1, int(round(src_fps / max(1, render_fps))))
    src_w = max(1, int(profile.width or 1))
    src_h = max(1, int(profile.height or 1))
    out_w = _even(width)
    out_h = max(2, _even(int(round(src_h * out_w / float(src_w)))))
    scale_x = out_w / float(src_w)
    scale_y = out_h / float(src_h)
    idx = 0
    written = 0
    try:
        while True:
            ok, frame = cap.read()
            if not ok or frame is None:
                break
            if idx % step == 0:
                t_abs = idx / src_fps
                frame = cv2.resize(frame, (out_w, out_h))
                frame = _draw_frame(
                    frame, t_abs, events, box_tracks, highlight_s,
                    scale_x, scale_y, unbound_tracks,
                )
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
        # 不留 0 字节/半截 mp4：否则界面会把它当成可播放产物。
        Path(out_path).unlink(missing_ok=True)
        return False, [f"ffmpeg 编码失败：{proc.stderr.strip()[:300]}"]
    notes.append(f"标注视频渲染 {written} 帧 @{render_fps}fps → {Path(out_path).name}")
    notes.append(f"帧内时间戳已烧录；接触时刻高亮 ±{highlight_s}s")
    if unbound_tracks:
        notes.append(
            f"{len(unbound_tracks)} 起事件的 L4 轨迹未绑定实体描述，"
            f"画面以「测量目标 A/B」标注——只表示测间隙的对象，不代表事故当事人"
        )
    return True, notes


def _even(value: int) -> int:
    """H.264/libx264 要求宽高为偶数；奇数高度会让整段渲染失败。"""
    value = int(value)
    return max(2, value - (value % 2))


def _draw_frame(
    frame, t_abs: float, events, box_tracks, highlight_s: float,
    scale_x: float, scale_y: float,
    unbound_tracks: dict[str, list[BoxTrack]] | None = None,
):
    import cv2

    from ..media.frames import stamp_timestamp

    h, w = frame.shape[:2]
    overlay = frame.copy()

    for ev in events:
        inside = ev.t_start <= t_abs <= ev.t_end
        color = (0, 0, 200) if ev.type.value == "collision" else (0, 150, 240)

        # 目标框：实体绑定的框优先；没有绑定框时退回 L4 测量目标 A/B。
        # 不画尾迹——尾迹点没有身份含义，容易被误读成“事件轨迹”。
        drawn = False
        for ent in ev.entities:
            role = getattr(ent, "role", "")
            for bt in box_tracks.get(role, []):
                box = bt.box_at(t_abs)
                if box is None:
                    continue
                drawn = True
                _draw_box(
                    frame, overlay, box,
                    _both_text(f"{role} {getattr(ent, 'desc', '')[:24]}"),
                    color, scale_x, scale_y,
                )
        if not drawn:
            for i, bt in enumerate((unbound_tracks or {}).get(ev.event_id, [])):
                box = bt.box_at(t_abs)
                if box is None:
                    continue
                _draw_box(
                    frame, overlay, box,
                    f"{_both('annot.measure_target')} {_target_letter(i)}", color,
                    scale_x, scale_y,
                )

        # 事件区间标记
        if inside:
            _label(
                frame,
                f"{_event_both(ev)} {ev.t_start:.1f}-{ev.t_end:.1f}s",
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
                    f"{_both('annot.contact')} t={ev.t_contact_est:.1f}s",
                    (cx - 90, cy - max(36, int(min(w, h) * 0.30))),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 0), 4, cv2.LINE_AA,
                )
                cv2.putText(
                    frame,
                    f"{_both('annot.contact')} t={ev.t_contact_est:.1f}s",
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


def _event_both(ev) -> str:
    """事件名并排：`name_zh / name_en`，缺一侧就只画有的那一侧。"""
    zh = str(getattr(ev, "name_zh", "") or "")
    en = str(getattr(ev, "name_en", "") or "")
    if zh and en and zh != en:
        return f"{zh} / {en}"
    return zh or en or ev.type.value


def _both(key: str) -> str:
    """取「中文 / English」并排文案（HUD 一次渲染，两种读者都能读）。"""
    zh = i18n.t(key, "zh")
    en = i18n.t(key, "en")
    return f"{zh} / {en}" if zh != en else zh


def _both_text(text: str) -> str:
    """把 `中文 / English` 形式的模型描述拆成并排；单语文本原样返回。

    与 `report_narrative.entity_text` 同一约定（`role`/`desc` 用 ` / ` 分隔双语），
    区别只是报告按当前语言取一侧，HUD 两侧都画。
    """
    raw = str(text or "").strip()
    if not raw:
        return ""
    if " / " in raw:
        return raw
    return raw


def _target_letter(index: int) -> str:
    """0 → A, 1 → B …；测量目标用字母，避免 T1/T2 被误读成事件编号。"""
    return chr(ord("A") + index) if 0 <= index < 26 else str(index + 1)


def _draw_box(frame, overlay, box, label: str, color, scale_x: float,
              scale_y: float | None = None) -> None:
    """画一个目标框；label 由调用方决定（实体描述或「测量目标 A/B」）。"""
    import cv2

    sy = scale_x if scale_y is None else scale_y
    x, y, bw, bh = [int(round(v)) for v in (
        box[0] * scale_x, box[1] * sy, box[2] * scale_x, box[3] * sy
    )]
    cv2.rectangle(overlay, (x, y), (x + bw, y + bh), color, -1)
    cv2.rectangle(frame, (x, y), (x + bw, y + bh), color, 2)
    _label(frame, label, (x, max(14, y - 18)), color)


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
