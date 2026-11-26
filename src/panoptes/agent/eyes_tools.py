"""场景化取证工具（spec 024）：把 `eyes` 变成对话运行时可以自己决定调用的工具。

`agent/eyes.py` 负责"怎么看法"；本模块负责"这次允许用哪些看法、看多长、
返回给模型的事实长什么样"。它**不碰 DB、不碰 HTTP**，只做纯函数，
方便单测；平台相关的注册闭包在 `agent_runtime.py`。

三条纪律：

- **场景只调参，不换管线**：场景判定仍由 `scene_guard` 负责并缓存，
  这里只根据 domain 给出允许集合与窗口上限；
- **免费先行**：`motion_map` 零 token；模型先拿到运动曲线，再决定要不要看图；
- **覆盖范围写死在载荷里**：一次只观察一个窗口，`coverage.scope=window_only`，
  不允许把单窗口观察说成全片结论。
"""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any

from . import eyes
from ..scenario.packs._scene_policies import BASE as _BASE
from ..scenario.packs._scene_policy_types import ScenePolicy

_POSE_REASON_ZH = "姿态模型未接入（v1 只有接口，estimate 仍返回 None）"
_POSE_REASON_EN = "Pose model not wired (v1 exposes the interface only; estimate returns None)"


def pose_available() -> tuple[bool, str]:
    """关键点姿态是否真的可用。当前恒为 False（不假装看过姿态）。"""
    return False, f"{_POSE_REASON_ZH} / {_POSE_REASON_EN}"


def posture_available() -> tuple[bool, str]:
    """框几何 posture 是否可用：只看权重文件在不在，不加载模型。"""
    from ..smallmodel.detector import resolve_model_path

    path = resolve_model_path("var/models/yolox_s.onnx")
    if path.is_file():
        return True, "bbox_geometry_heuristic（非关键点）"
    return False, "yolox_s.onnx 缺失"


def scene_policy(domain: str = "") -> ScenePolicy:
    """domain → 策略；未探过（空/未知）走保守档。`pose` 只在真的可用时追加。"""
    base = _BASE.get(str(domain or "").strip(), _BASE["unknown"])
    tools = list(base.tools)
    ok, reason = pose_available()
    if ok:
        tools.append("pose")
    return dataclasses.replace(base, tools=tuple(tools),
                               pose_reason="" if ok else reason)


def scene_policies() -> dict[str, dict]:
    """所有场景策略（给 `/api/agent/status` 展示；不涉及用户数据）。"""
    return {domain: scene_policy(domain).as_dict() for domain in _BASE}


def policy_hint(policy: ScenePolicy, lang: str = "zh") -> str:
    """拼在工具描述后面的"本轮场景限制"——模型据此选工具与窗口。"""
    tools = ", ".join(policy.tools)
    if lang == "en":
        return (f"This run: scene={policy.domain}; prefer {policy.prefer}; allowed tools: "
                f"{tools}; window <= {policy.max_window_s:g}s (default "
                f"{policy.default_window_s:g}s). {policy.note_en}")
    return (f"本轮场景：{policy.domain}；优先 {policy.prefer}；可用工具：{tools}；"
            f"窗口 ≤ {policy.max_window_s:g}s（默认 {policy.default_window_s:g}s）。"
            f"{policy.note_zh}")


def resolve_tool(requested: str, policy: ScenePolicy) -> tuple[str, str]:
    """把模型给的工具名归一化并校验；返回 `(tool, error)`，error 为空表示可用。"""
    alias = {
        "dense": "dense_frames", "dense_frame": "dense_frames",
        "frames": "dense_frames", "denseframes": "dense_frames",
        "motion": "motion_map", "motionmap": "motion_map",
        "uniform": "scan", "overview": "scan", "fall": "posture",
        "zoom_in": "zoom", "crop": "zoom",
    }
    name = str(requested or "").strip().lower()
    name = alias.get(name, name)
    if not name:
        return policy.prefer, ""
    if name == "scan" and "scan" not in policy.tools:
        return "", "tool_not_allowed:scan"
    if name == "pose" and "pose" not in policy.tools:
        return "", "pose_unavailable"
    if name not in policy.tools:
        return "", f"tool_not_allowed:{name}"
    return name, ""


def clamp_window(duration_s: float, start_s: float | None, end_s: float | None,
                 policy: ScenePolicy, *, tool: str = "",
                 max_frames: int = 0, effort: str = "") -> tuple[float, float, str]:
    """把请求窗口钳制到 `[0, duration]`；场景上限**只约束"看"，不约束"采样"**。

    032 修的正是这里：`scan` 是采样器（先粗看全片），不是"盯着一段看"。此前它被
    同一套 `max_window_s` 截断，`scan(0, 180)` 会变成 `scan(0, 6)` —— 全片粗看在
    对话里物理上不存在（见 `docs/upgrade-v2/recon/01-agent-loop.md` §3）。

    049 升级：`dense_frames` 的单窗上限随 `effort`（medium 24s / high 32s / max 45s）
    放宽，且在发生钳制时由 `evidence_payload` 显式回告 `truncated=True` 与 `uncovered_tail`。
    """
    from .effort import project_effort_profile

    try:
        duration = max(0.5, float(duration_s or 0.0))
    except (TypeError, ValueError):
        duration = 0.5
    default = min(policy.default_window_s, duration)

    def _num(value: Any) -> float | None:
        try:
            return None if value in (None, "") else float(value)
        except (TypeError, ValueError):
            return None

    # motion_map 也是"定位/采样"工具（零 token 帧差），场景窗口上限只约束"盯着看"。
    tool_norm = str(tool or "").strip().lower()
    is_scan = tool_norm in ("scan", "overview", "motion_map")
    start_raw, end_raw = _num(start_s), _num(end_s)
    if start_raw is None and end_raw is None:
        if is_scan:
            return 0.0, round(duration, 3), "scan_covers_whole_video"
        return 0.0, round(default, 3), ""
    start = max(0.0, float(start_raw or 0.0))
    if start >= duration:
        start = max(0.0, duration - default)
    end = float(end_raw) if end_raw is not None else start + policy.default_window_s
    if end <= start:
        end = start + policy.default_window_s
    notes: list[str] = []
    if end > duration:
        end = duration
        notes.append("clamped_to_duration")
    eff_max_window = float(policy.max_window_s)
    if tool_norm in ("dense_frames", "dense", "frames"):
        if str(effort or "").strip():
            prof = project_effort_profile(effort, duration)
            if int(max_frames or 0) >= 12 or float(end - start) > eff_max_window:
                eff_max_window = max(eff_max_window, float(prof.l2_max_window_s))
        elif int(max_frames or 0) >= 12:
            eff_max_window = max(eff_max_window, min(24.0, float(max_frames) * 1.5))
    if not is_scan and end - start > eff_max_window:
        end = start + eff_max_window
        notes.append("clamped_to_scene_window")
    if end - start < 0.6:
        end = min(duration, start + 0.6)
        if end <= start:
            start = max(0.0, duration - 0.6)
            end = duration
        notes.append("widened_to_minimum")
    return round(start, 3), round(end, 3), ",".join(notes)


def _doubt(tool: str, start_s: float, end_s: float,
           max_frames: int = 0, fps: float = 0.0,
           roi: Any = None,
           coordinate_space: str | None = None,
           *,
           layout: str = "",
           effort: str = "",
           top_k: int = 0,
           adaptive_dedup: bool = False,
           frame_step: int = 0,
           order: str = "forward",
           enhance: str = "none",
           target_handle: str = "",
           roi_keyframes: list[dict[str, Any]] | tuple[dict[str, Any], ...] | None = None,
           secondary_roi_keyframes: list[dict[str, Any]] | tuple[dict[str, Any], ...] | None = None,
           anchor_t: float | None = None,
           video_id: str = "",
           bookmark_id: str = "") -> eyes.Doubt:
    """把工具参数变成 `eyes.Doubt`；ROI 形状/坐标系在这里就按契约解析。

    ROI 只对 `zoom` 有意义（其它工具不使用它），因此只有 zoom 会因非法 ROI 失败。
    解析失败抛 `eyes.RoiError`（带可判定原因码），由 `run_tool` 转成 unavailable。
    """
    kind = {"zoom": "small_object", "dense_frames": "fast", "scan": "scan",
            "posture": "posture", "motion_map": "motion", "pose": "pose"}[tool]
    bbox: tuple[float, float, float, float] | None = None
    space = str(coordinate_space or "").strip() or "pixel_xywh"
    explicit_space = bool(str(coordinate_space or "").strip())
    inferred = False
    if tool == "zoom" and roi is not None:
        bbox, space, explicit_space, inferred = eyes.parse_roi_request_with_meta(roi, coordinate_space)
    return eyes.Doubt(kind=kind, t_start=start_s, t_end=end_s,
                      bbox=bbox,
                      coordinate_space=space,
                      coordinate_space_explicit=explicit_space,
                      coordinate_space_inferred=inferred,
                      note=f"{tool} {start_s:.2f}-{end_s:.2f}s",
                      max_frames=max(0, int(max_frames or 0)),
                      fps=max(0.0, float(fps or 0.0)),
                      layout=str(layout or ""),
                      effort=str(effort or ""),
                      top_k=max(0, int(top_k or 0)),
                      adaptive_dedup=bool(adaptive_dedup),
                      frame_step=max(0, int(frame_step or 0)),
                      order=str(order or "forward").strip().lower() or "forward",
                      enhance=str(enhance or "none").strip().lower() or "none",
                      target_handle=str(target_handle or "").strip(),
                      roi_keyframes=tuple(roi_keyframes or ()),
                      secondary_roi_keyframes=tuple(secondary_roi_keyframes or ()),
                      anchor_t=float(anchor_t) if anchor_t is not None else None,
                      source_id=str(video_id or "").strip(),
                      bookmark_id=str(bookmark_id or "").strip())


def run_tool(video_path: str | Path, *, tool: str, start_s: float, end_s: float,
             max_frames: int = 0, fps: float = 0.0,
             roi: Any = None,
             coordinate_space: str | None = None,
             layout: str = "",
             effort: str = "",
             top_k: int = 0,
             adaptive_dedup: bool = False,
             frame_step: int = 0,
             order: str = "forward",
             enhance: str = "none",
             target_handle: str = "",
             roi_keyframes: list[dict[str, Any]] | tuple[dict[str, Any], ...] | None = None,
             secondary_roi_keyframes: list[dict[str, Any]] | tuple[dict[str, Any], ...] | None = None,
             anchor_t: float | None = None,
             video_id: str = "",
             bookmark_id: str = "") -> eyes.Evidence:
    """执行一次取证。异常一律由 `eyes.run` 转成 `unavailable`，不向上抛。"""
    try:
        doubt = _doubt(tool, start_s, end_s, max_frames, fps, roi=roi,
                       coordinate_space=coordinate_space, layout=layout,
                       effort=effort, top_k=top_k, adaptive_dedup=adaptive_dedup,
                       frame_step=frame_step, order=order, enhance=enhance,
                       target_handle=target_handle, roi_keyframes=roi_keyframes,
                       secondary_roi_keyframes=secondary_roi_keyframes,
                       anchor_t=anchor_t, video_id=video_id, bookmark_id=bookmark_id)
    except eyes.RoiError as exc:
        return eyes.Evidence(tool=tool, unavailable=exc.code,
                             meta={"reason_code": exc.code,
                                   "reason_zh": exc.detail_zh,
                                   "reason_en": exc.detail_en})
    return eyes.run(video_path, doubt)


#: 非 ROI 类失败的"不可用"文案 → 稳定原因码（其余按原样透传，不假装成功）。
_REASON_CODES: dict[str, str] = {
    "视频无法解码": "video_undecodable",
    "视频没有可用帧": "video_no_frames",
    "没有可用帧": "video_no_frames",
    "姿态模型未配置（perception/pose 仍是空壳）": "pose_model_unavailable",
}


def reason_code_for(unavailable: str) -> str:
    """把 `Evidence.unavailable` 映射成**可判定**的原因码。

    ROI 契约错误本身就是原因码（roi_*），原样透传；其余按已知文案映射，
    未知文案归 `tool_failed`（至少可判定，且 `reason` 里保留原文）。
    """
    text = str(unavailable or "").strip()
    if not text:
        return "tool_failed"
    if text.startswith("roi_"):
        return text
    if text in _REASON_CODES:
        return _REASON_CODES[text]
    if text.startswith("检测器不可用"):
        return "detector_unavailable"
    if text.startswith("未注册的工具"):
        return "tool_not_registered"
    if ":" in text and text.split(":", 1)[0].endswith("Error"):
        return "tool_exception"
    return "tool_failed"


def roi_hint(lang: str = "zh") -> str:
    """拼给模型看的 ROI 契约说明（工具描述的一部分）。

    模型必须知道 `roi` 能长什么样、`coordinate_space` 有哪些取值，否则它只能猜。
    """
    if lang == "en":
        return (
            "ROI (only for zoom): roi={'bbox': [x1, y1, x2, y2]} (top-left + bottom-right) "
            "or roi={'x': x, 'y': y, 'w': w, 'h': h} (top-left + size); add "
            "'format': 'xyxy'|'xywh' to force the layout. Default coordinate_space is 'pixel' "
            "— if passing 0-1 normalized values you MUST set coordinate_space='normalized' "
            "(also accepts 'percent' 0-100); do not pass full-frame [0,0,1,1] (>=92% area). "
            "Invalid ROI returns a reason_code (roi_shape_unsupported, "
            "roi_coordinate_space_invalid, roi_coordinate_space_mismatch, roi_value_invalid, "
            "roi_empty, roi_too_small, roi_too_large, roi_out_of_bounds, "
            "roi_partially_out_of_bounds) - fix it and retry; "
            "the frame size is echoed in 'frame_size'."
        )
    return (
        "ROI（仅 zoom 需要）：roi={'bbox': [x1, y1, x2, y2]}（左上+右下）或 "
        "roi={'x': x, 'y': y, 'w': w, 'h': h}（左上+宽高）；要强制布局就加 "
        "'format': 'xyxy'|'xywh'。注意 coordinate_space 默认是 'pixel'（解码帧像素），"
        "若传 0–1 比例坐标**必须显式传 coordinate_space='normalized'**（或 'percent' 0–100），"
        "且不可传 [0,0,1,1] 整帧假放大（>=92% 会被拒）。ROI 非法会回可判定 reason_code"
        "（roi_shape_unsupported / roi_coordinate_space_invalid / roi_coordinate_space_mismatch / "
        "roi_value_invalid / roi_empty / roi_too_small / roi_too_large / roi_out_of_bounds / "
        "roi_partially_out_of_bounds），请改对后重试；真实帧尺寸在 'frame_size' 里。"
    )


def evidence_payload(evidence: eyes.Evidence, *, video_id: str, duration_s: float,
                     requested: tuple[float | None, float | None],
                     window: tuple[float, float], policy: ScenePolicy,
                     lang: str = "zh", window_note: str = "",
                     roi_request: Any = None,
                     coordinate_space: str = "pixel_xywh") -> dict[str, Any]:
    """工具 → 模型的事实载荷。`observation` 由调用方在视觉调用后填入。"""
    from .effort import classify_evidence_tier

    zh = lang != "en"
    start, end = window
    meta = evidence.meta or {}
    layout = str(meta.get("layout") or "")
    eff_fps = meta.get("fps")
    density_tier = classify_evidence_tier(
        tool=evidence.tool,
        fps=float(eff_fps) if isinstance(eff_fps, (int, float)) else None,
        layout=layout,
    )
    frame_order = str(meta.get("frame_order") or meta.get("order") or "forward")
    payload: dict[str, Any] = {
        "tool": evidence.tool,
        "density_tier": density_tier,
        "video_id": video_id,
        "requested_window": [requested[0], requested[1]],
        "window": [start, end],
        "actual_window": [start, end],
        "window_note": window_note,
        "truncated": False,
        "frames": len(evidence.frames_b64),
        "timestamps": [round(float(t), 2) for t in evidence.timestamps[:16]],
        "frame_order": frame_order,
        "observation": "",
        "coverage": {
            "scope": "window_only",
            "window": [start, end],
            "video_duration_s": round(float(duration_s or 0.0), 3),
            "full_video_observed": False,
            "note": ("只观察了这一个窗口；窗口之外没有看，不得据此下全片结论。"
                     if zh else
                     "Only this window was observed; nothing outside it was seen. "
                     "Do not draw a whole-video conclusion."),
        },
        "scene": policy.domain,
        "note": policy.note_zh if zh else policy.note_en,
        "degradation": "",
    }
    # 049 FR-007: explicit truncation disclosure so agent never leaves silent tail blind spots
    req_end_val = requested[1]
    if "clamped_to_scene_window" in str(window_note or "") and req_end_val is not None:
        try:
            capped_req_end = round(min(float(duration_s or 0.0), float(req_end_val)), 3)
        except (TypeError, ValueError):
            capped_req_end = end
        if capped_req_end > end + 0.25:
            payload["truncated"] = True
            payload["uncovered_tail"] = [round(end, 3), capped_req_end]
            payload["truncation_hint"] = (
                f"注意：请求区间 [{requested[0]}, {capped_req_end}]s 超出单窗上限，本次仅覆盖 [{start}, {end}]s；"
                f"剩余尾巴 [{end}, {capped_req_end}]s 尚未查看，如需完整覆盖请续看该区间。"
                if zh else
                f"Note: requested [{requested[0]}, {capped_req_end}]s exceeded single-window cap; only [{start}, {end}]s was inspected. "
                f"Tail [{end}, {capped_req_end}]s remains uncovered—call again if needed."
            )
    if evidence.tool == "zoom":
        payload["scale"] = meta.get("scale")
        payload["region"] = meta.get("region")
        payload["coordinate_space"] = meta.get("coordinate_space")
        inferred_cs = bool(meta.get("coordinate_space_inferred"))
        payload["coordinate_space_inferred"] = inferred_cs
        if meta.get("dynamic_tracking"):
            payload["dynamic_tracking"] = True
            payload["tracker_method"] = meta.get("tracker_method")
            payload["interp_count"] = meta.get("interp_count", 0)
            payload["track_lost_count"] = meta.get("track_lost_count", 0)
        payload["roi"] = {
            "requested": roi_request,
            "requested_coordinate_space": coordinate_space or "",
            "layout": meta.get("roi_layout"),
            "resolved_coordinate_space": meta.get("coordinate_space"),
            "inferred": inferred_cs,
            "frame_size": meta.get("frame_size"),
            "region_xywh": meta.get("region"),
            "crop_region_xywh": meta.get("crop_region"),
        }
    if evidence.tool in ("dense_frames", "scan"):
        payload["fps"] = meta.get("fps")
        if layout:
            payload["layout"] = layout
        if meta.get("frame_step"):
            payload["frame_step"] = meta.get("frame_step")
            payload["effective_step"] = meta.get("effective_step")
            payload["timebase_source"] = meta.get("timebase_source")
            payload["boundary_eligible"] = bool(meta.get("boundary_eligible"))
        if frame_order == "reverse":
            payload["reverse_timestamps"] = [
                round(float(t), 2) for t in (meta.get("reverse_timestamps") or [])[:16]
            ]
        if meta.get("degradation"):
            payload["degradation"] = str(meta.get("degradation"))
        if meta.get("split_screen"):
            payload["split_screen"] = meta.get("split_screen")
        if meta.get("osd_clocks"):
            payload["osd_clocks"] = meta.get("osd_clocks")
        if layout == "contact_sheet":
            payload["sheet_count"] = meta.get("sheet_count")
            payload["timepoint_count"] = meta.get("timepoint_count")
            payload["payload_bytes"] = meta.get("payload_bytes")
            payload["coverage"]["note"] = (
                "2×2 接触表粗扫仅用于宏观定位候选区间，不得单独作为事件定性或否证依据。"
                if zh else
                "2x2 contact sheet scan is for coarse candidate localization only; never use thumbnails alone for final verdicts or refutation."
            )
        elif meta.get("adaptive_dedup"):
            payload["adaptive_dedup"] = True
            payload["candidate_frames"] = meta.get("candidate_frames")
    if evidence.tool == "posture":
        payload["posture"] = {
            "method": meta.get("method"),
            "verdict": meta.get("verdict"),
            "samples": meta.get("samples"),
            "ratios": meta.get("ratios"),
            "note": meta.get("note"),
        }
        payload["observation"] = evidence.note
    if evidence.tool == "motion_map":
        payload["motion"] = {
            "curve": meta.get("curve") or [],
            "peak_t": meta.get("peak_t"),
            "peak_ratio": meta.get("peak_ratio"),
            "samples_evaluated": meta.get("samples_evaluated"),
            "grid_shape": meta.get("grid_shape"),
            "candidate_windows": meta.get("candidate_windows") or [],
            "static_baseline_spans": meta.get("static_baseline_spans") or [],
            "static_change_candidates": meta.get("static_change_candidates") or [],
            "audio_state": meta.get("audio_state") or "audio_absent",
            "audio_spikes": meta.get("audio_spikes") or [],
        }
        payload["audio_state"] = meta.get("audio_state") or "audio_absent"
        if meta.get("split_screen"):
            payload["split_screen"] = meta.get("split_screen")
        if meta.get("osd_clocks"):
            payload["osd_clocks"] = meta.get("osd_clocks")
        payload["observation"] = evidence.note
    return payload


def inspect_window(video_path: str | Path, *, tool: str, start_s: float | None,
                   end_s: float | None, duration_s: float, policy: ScenePolicy,
                   lang: str = "zh", video_id: str = "",
                   max_frames: int = 0, fps: float = 0.0,
                   roi: Any = None,
                   coordinate_space: str | None = None,
                   effort: str = "",
                   layout: str = "",
                   top_k: int = 0,
                   adaptive_dedup: bool = False,
                   frame_step: int = 0,
                   order: str = "forward",
                   enhance: str = "none",
                   target_handle: str = "",
                   roi_keyframes: list[dict[str, Any]] | tuple[dict[str, Any], ...] | None = None,
                   secondary_roi_keyframes: list[dict[str, Any]] | tuple[dict[str, Any], ...] | None = None,
                   anchor_t: float | None = None,
                   bookmark_id: str = "") -> tuple[dict[str, Any], eyes.Evidence]:
    """钳窗口 → 跑工具 → 组载荷。失败已写进 `payload["error"]`，不抛异常。

    这是 024 的"取证一次"最小单元：对话闭包与单测走同一条路径，
    避免"测试里一套、运行时另一套"。

    失败原因必须**可判定**：`payload["reason_code"]` 给稳定原因码，
    `payload["reason_zh"] / ["reason_en"]` 给中英双语说明。
    `payload["error"]` 仍是 `tool_unavailable`（运行时按它短路，不再发起视觉调用），
    具体是哪一类不可用，看 `reason_code`。
    """
    start, end, note = clamp_window(duration_s, start_s, end_s, policy, tool=tool,
                                    max_frames=max_frames, effort=effort)
    evidence = run_tool(video_path, tool=tool, start_s=start, end_s=end,
                        max_frames=max_frames, fps=fps, roi=roi,
                        coordinate_space=coordinate_space,
                        layout=layout, effort=effort, top_k=top_k,
                        adaptive_dedup=adaptive_dedup,
                        frame_step=frame_step, order=order, enhance=enhance,
                        target_handle=target_handle, roi_keyframes=roi_keyframes,
                        secondary_roi_keyframes=secondary_roi_keyframes,
                        anchor_t=anchor_t, video_id=video_id,
                        bookmark_id=bookmark_id)
    payload = evidence_payload(
        evidence, video_id=video_id, duration_s=duration_s,
        requested=(start_s, end_s), window=(start, end), policy=policy,
        lang=lang, window_note=note, roi_request=roi,
        coordinate_space=coordinate_space,
    )
    if evidence.unavailable:
        meta = evidence.meta or {}
        code = reason_code_for(evidence.unavailable)
        payload["error"] = "tool_unavailable"
        payload["reason"] = evidence.unavailable
        payload["reason_code"] = code
        payload["reason_zh"] = str(meta.get("reason_zh") or evidence.unavailable)
        payload["reason_en"] = str(meta.get("reason_en") or evidence.unavailable)
        if code.startswith("roi_"):
            payload["roi_retryable"] = True
            payload["hint"] = (
                "ROI 不合法：请按 roi 契约改正后重试（reason_code 说明了具体哪一项）。"
                if lang != "en" else
                "The ROI is invalid: fix it per the roi contract and retry "
                "(reason_code says which part).")
    elif tool != "motion_map" and not evidence.frames_b64:
        payload["error"] = "no_frames"
    elif tool == "motion_map":
        cands = (payload.get("motion") or {}).get("candidate_windows") or []
        payload["hint"] = (
            (f"L0 零 token 空间网格雷达发现 {len(cands)} 个候选窗；"
             "请优先对高活性 candidate_windows 调用 dense_frames 或带 hotspot_roi 的 zoom 逐一精看。"
             if cands else
             "L0 零 token 雷达未发现剧烈运动脉冲（全片偏静态）；请抽查代表性窗口核实基线状态。")
            if lang != "en" else
            (f"Zero-token L0 spatial-grid radar found {len(cands)} candidate windows; "
             "inspect the top candidate_windows with dense_frames or zoom(roi=hotspot_roi)."
             if cands else
             "Zero-token L0 radar detected a mostly static baseline; verify representative windows visually.")
        )
    return payload, evidence
