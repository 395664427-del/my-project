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
                 policy: ScenePolicy, *, tool: str = "") -> tuple[float, float, str]:
    """把请求窗口钳制到 `[0, duration]`；场景上限**只约束"看"，不约束"采样"**。

    032 修的正是这里：`scan` 是采样器（先粗看全片），不是"盯着一段看"。此前它被
    同一套 `max_window_s` 截断，`scan(0, 180)` 会变成 `scan(0, 6)` —— 全片粗看在
    对话里物理上不存在（见 `docs/upgrade-v2/recon/01-agent-loop.md` §3）。

    规则：`tool="scan"` 时不套用场景窗口上限；省略区间时扫描全片。
    """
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
    is_scan = str(tool or "").strip().lower() in ("scan", "overview", "motion_map")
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
    if not is_scan and end - start > policy.max_window_s:
        end = start + policy.max_window_s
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
           roi: tuple[float, float, float, float] | list[float] | None = None,
           coordinate_space: str = "pixel_xywh") -> eyes.Doubt:
    kind = {"zoom": "small_object", "dense_frames": "fast", "scan": "scan",
            "posture": "posture", "motion_map": "motion", "pose": "pose"}[tool]
    return eyes.Doubt(kind=kind, t_start=start_s, t_end=end_s,
                      bbox=tuple(roi) if roi is not None else None,
                      coordinate_space=coordinate_space,
                      note=f"{tool} {start_s:.2f}-{end_s:.2f}s",
                      max_frames=max(0, int(max_frames or 0)),
                      fps=max(0.0, float(fps or 0.0)))


def run_tool(video_path: str | Path, *, tool: str, start_s: float, end_s: float,
             max_frames: int = 0, fps: float = 0.0,
             roi: tuple[float, float, float, float] | list[float] | None = None,
             coordinate_space: str = "pixel_xywh") -> eyes.Evidence:
    """执行一次取证。异常一律由 `eyes.run` 转成 `unavailable`，不向上抛。

    032：`max_frames` / `fps` 为 0 时沿用工具默认；调用方按"时长 × 想要的帧率"
    显式传值，不再被写死的 12 帧限制（FR-020）。
    """
    return eyes.run(video_path, _doubt(
        tool, start_s, end_s, max_frames, fps, roi=roi, coordinate_space=coordinate_space))


def evidence_payload(evidence: eyes.Evidence, *, video_id: str, duration_s: float,
                     requested: tuple[float | None, float | None],
                     window: tuple[float, float], policy: ScenePolicy,
                     lang: str = "zh", window_note: str = "") -> dict[str, Any]:
    """工具 → 模型的事实载荷。`observation` 由调用方在视觉调用后填入。"""
    zh = lang != "en"
    start, end = window
    payload: dict[str, Any] = {
        "tool": evidence.tool,
        "video_id": video_id,
        "requested_window": [requested[0], requested[1]],
        "window": [start, end],
        "window_note": window_note,
        "frames": len(evidence.frames_b64),
        "timestamps": [round(float(t), 2) for t in evidence.timestamps[:12]],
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
    meta = evidence.meta or {}
    if evidence.tool == "zoom":
        payload["scale"] = meta.get("scale")
        payload["region"] = meta.get("region")
        payload["coordinate_space"] = meta.get("coordinate_space")
    if evidence.tool in ("dense_frames", "scan"):
        payload["fps"] = meta.get("fps")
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
        }
        payload["observation"] = evidence.note
    return payload


def inspect_window(video_path: str | Path, *, tool: str, start_s: float | None,
                   end_s: float | None, duration_s: float, policy: ScenePolicy,
                   lang: str = "zh", video_id: str = "",
                   max_frames: int = 0, fps: float = 0.0,
                   roi: tuple[float, float, float, float] | list[float] | None = None,
                   coordinate_space: str = "pixel_xywh") -> tuple[dict[str, Any], eyes.Evidence]:
    """钳窗口 → 跑工具 → 组载荷。失败已写进 `payload["error"]`，不抛异常。

    这是 024 的"取证一次"最小单元：对话闭包与单测走同一条路径，
    避免"测试里一套、运行时另一套"。
    """
    start, end, note = clamp_window(duration_s, start_s, end_s, policy, tool=tool)
    evidence = run_tool(video_path, tool=tool, start_s=start, end_s=end,
                        max_frames=max_frames, fps=fps, roi=roi,
                        coordinate_space=coordinate_space)
    payload = evidence_payload(
        evidence, video_id=video_id, duration_s=duration_s,
        requested=(start_s, end_s), window=(start, end), policy=policy,
        lang=lang, window_note=note,
    )
    if evidence.unavailable:
        payload["error"] = "tool_unavailable"
        payload["reason"] = evidence.unavailable
    elif tool != "motion_map" and not evidence.frames_b64:
        payload["error"] = "no_frames"
    elif tool == "motion_map":
        payload["hint"] = (
            "这是零 token 的帧差曲线；如果峰值可疑，再用 dense_frames 或 zoom 看那一段。"
            if lang != "en" else
            "Zero-token frame-difference curve; if the peak matters, look at that window "
            "with dense_frames or zoom."
        )
    return payload, evidence
