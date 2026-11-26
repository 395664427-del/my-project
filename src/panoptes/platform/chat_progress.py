"""Real-time sanitized thinking-step telemetry for async & sync video chat turns."""
from __future__ import annotations

import copy
import re
import threading
import time
from collections.abc import Mapping
from typing import Any

from . import repo
from .db import Database, now_iso

_RAW_ID_RE = re.compile(
    r"\[?(?:obs|clm|inv|cit|trc|evid|run|tsk|msg|conv|session|hyp)_"
    r"[A-Za-z0-9_]{3,}\]?"
    r"|q_turn_[0-9_]+"
    r"|\bbody_eligible\s*=\s*(?:true|false)\b"
    r"|\btermination\s*=\s*[A-Za-z0-9_]+\b"
    r"|\bstatus\s*=\s*[A-Za-z0-9_]+\b",
    re.IGNORECASE,
)


def sanitize_step_text(text: Any, *, limit: int = 160) -> str:
    """Strip internal platform IDs/flags from user-facing thinking summaries."""
    cleaned = _RAW_ID_RE.sub("", str(text or ""))
    cleaned = re.sub(r"[\[\]()（）]\s*[\[\]()（）]", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" |·,;:-")
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: max(1, limit - 1)].rstrip() + "…"


def _format_window(arguments: Mapping[str, Any] | None) -> str:
    args = arguments or {}
    if args.get("start_s") is not None and args.get("end_s") is not None:
        try:
            start = float(args["start_s"])
            end = float(args["end_s"])
            return f"{start:.1f}–{end:.1f}s"
        except (TypeError, ValueError):
            pass
    if args.get("t_s") is not None:
        try:
            return f"{float(args['t_s']):.1f}s"
        except (TypeError, ValueError):
            pass
    return ""


def _tool_labels(capability_id: str, arguments: Mapping[str, Any] | None) -> tuple[str, str, str, str]:
    """Return `(phase, window_label, label_zh, label_en)` for a tool call."""
    args = arguments or {}
    window = _format_window(args)
    cap = str(capability_id or "").strip()
    if cap == "inspect_video_window":
        sub = str(args.get("tool") or "scan").strip().lower()
        mapping = {
            "scan": ("scan", "全片/分段粗扫", "Coarse video scan"),
            "dense_frames": ("inspect", "高密度抽帧细看", "Dense frame inspection"),
            "zoom": ("inspect", "局部放大核查", "Zoom detail inspection"),
            "posture": ("inspect", "姿态启发式分析", "Posture fall heuristic"),
            "motion_map": ("scan", "运动变化热区检测", "Motion change detection"),
        }
        phase, zh, en = mapping.get(sub, ("inspect", "视频窗口观察", "Window inspection"))
    elif cap == "detect_window":
        phase, zh, en = "detect", "窗口目标检测", "Object detection"
    elif cap == "count_instances":
        phase, zh, en = "count", "轨迹与实例统计", "Instance counting"
    elif cap == "measure_gap_window":
        phase, zh, en = "measure", "目标间距几何测算", "Pixel gap measurement"
    elif cap == "read_frame_text":
        phase, zh, en = "ocr", "画面文字与比分识别", "On-screen OCR & text read"
    elif cap == "probe_scene":
        phase, zh, en = "scene", "场景类型识别", "Scene identification"
    elif cap == "refer_window":
        phase, zh, en = "detect", "开放词定位检索", "Open-vocabulary grounding"
    elif cap == "interact_attribute":
        phase, zh, en = "measure", "交互与接触状态检查", "Interaction & contact check"
    elif cap == "reid_compare":
        phase, zh, en = "track", "跨片段外观比对", "Cross-window appearance check"
    elif cap == "segment_mask":
        phase, zh, en = "measure", "像素掩码轮廓分割", "Contour mask segmentation"
    elif cap in ("update_question_graph", "update_hypotheses", "propose_claim"):
        phase, zh, en = "reason", "梳理推理线索", "Structuring reasoning clues"
    elif cap in ("get_task_events", "get_task_report", "get_task_status", "get_evidence", "get_claims"):
        phase, zh, en = "evidence", "读取已有分析事实", "Reading existing task facts"
    else:
        phase = "tool"
        zh = sanitize_step_text(cap.replace("_", " ")) or "调用分析工具"
        en = sanitize_step_text(cap.replace("_", " ")) or "Running analysis tool"
    if window:
        zh = f"{zh} · {window}"
        en = f"{en} · {window}"
    return phase, window, zh, en


class ChatProgressRecorder:
    """Thread-safe incremental updater for in-flight async chat messages."""

    def __init__(
        self,
        db: Database,
        *,
        tenant_id: str,
        user_id: str,
        conversation_id: str,
        assistant_message_id: str,
        run_id: str,
        requested_mode: str,
        lang: str = "zh",
        run_events_bus: Any = None,
        video_count: int = 1,
    ) -> None:
        self._db = db
        self._tenant_id = tenant_id
        self._user_id = user_id
        self._conversation_id = conversation_id
        self._message_id = assistant_message_id
        self._run_id = run_id
        self._requested_mode = requested_mode or "auto"
        self._lang = "en" if str(lang).lower().startswith("en") else "zh"
        self._run_events = run_events_bus
        self._lock = threading.Lock()
        self._t0 = time.monotonic()
        self._started_at = now_iso()
        self._closed = False
        self._inv_started: dict[str, float] = {}
        self._steps: list[dict[str, Any]] = [
            {
                "id": "dispatch",
                "phase": "dispatch",
                "status": "done",
                "label_zh": "已接收视频与分析任务",
                "label_en": "Video & query accepted",
                "detail_zh": (
                    f"已绑定 {video_count} 段视频，正在调度取证与推理引擎"
                    if video_count > 0 else "已进入对话分析"
                ),
                "detail_en": (
                    f"Bound {video_count} video(s); dispatching investigation loop"
                    if video_count > 0 else "Dispatching chat turn"
                ),
                "ts": self._started_at,
            },
            {
                "id": "phase_plan",
                "phase": "react",
                "status": "running",
                "label_zh": "正在规划观察窗口与取证策略",
                "label_en": "Planning inspection windows & strategy",
                "ts": self._started_at,
            },
        ]

    @property
    def started_at(self) -> str:
        return self._started_at

    def bind_message(self, message_id: str) -> None:
        """Bind the persisted assistant message id before background events run."""
        with self._lock:
            self._message_id = str(message_id or "")

    def initial_payload(self) -> dict[str, Any]:
        with self._lock:
            return {
                "execution_status": "running",
                "requested_mode": self._requested_mode,
                "executed_mode": "investigation_session",
                "run_id": self._run_id,
                "started_at": self._started_at,
                "progress_steps": copy.deepcopy(self._steps),
            }

    def snapshot_steps(self) -> list[dict[str, Any]]:
        with self._lock:
            return copy.deepcopy(self._steps)

    def _flush(self, active_label_zh: str = "", active_label_en: str = "") -> None:
        if not self._message_id:
            return
        payload = {
            "execution_status": "running",
            "requested_mode": self._requested_mode,
            "executed_mode": "investigation_session",
            "run_id": self._run_id,
            "started_at": self._started_at,
            "elapsed_ms": int((time.monotonic() - self._t0) * 1000),
            "progress_steps": copy.deepcopy(self._steps),
        }
        placeholder_zh = active_label_zh or "正在分析视频画面并整理线索…"
        placeholder_en = active_label_en or "Analyzing video frames & gathering clues…"
        text = placeholder_en if self._lang == "en" else placeholder_zh
        try:
            repo.update_message(
                self._db,
                conversation_id=self._conversation_id,
                message_id=self._message_id,
                tenant_id=self._tenant_id,
                user_id=self._user_id,
                text=text,
                payload=payload,
            )
        except Exception:  # noqa: BLE001 - best-effort live progress
            pass

    def on_event(self, event: Mapping[str, Any]) -> None:
        kind = str(event.get("event") or "")
        now = now_iso()
        active_zh = ""
        active_en = ""
        with self._lock:
            if self._closed:
                return
            if kind == "phase":
                phase = str(event.get("phase") or "")
                if phase == "react":
                    for step in self._steps:
                        if step["id"] == "phase_plan" and step["status"] == "running":
                            step["detail_zh"] = "模型正在自主决定下一步观察工具与时间段"
                            step["detail_en"] = "Agent is choosing next observation window & tool"
                elif phase == "verify":
                    for step in self._steps:
                        if step["status"] == "running":
                            step["status"] = "done"
                    if not any(s.get("id") == "phase_verify" for s in self._steps):
                        self._steps.append({
                            "id": "phase_verify",
                            "phase": "verify",
                            "status": "running",
                            "label_zh": "正在交叉复核证据链与时间口径",
                            "label_en": "Verifying evidence chain & temporal accuracy",
                            "ts": now,
                        })
                    active_zh = "正在交叉复核证据链并生成最终回答…"
                    active_en = "Verifying evidence chain & synthesizing answer…"
            elif kind == "tool_started":
                cap = str(event.get("capability_id") or "")
                # Mark initial generic planner step done once first real tool executes.
                for step in self._steps:
                    if step["id"] == "phase_plan" and step["status"] == "running":
                        step["status"] = "done"
                inv_id = str(event.get("invocation_id") or f"step_{len(self._steps)}")
                self._inv_started[inv_id] = time.monotonic()
                phase, window, label_zh, label_en = _tool_labels(cap, event.get("arguments"))
                q = sanitize_step_text((event.get("arguments") or {}).get("question") or "", limit=90)
                if phase != "reason":
                    self._steps.append({
                        "id": inv_id,
                        "phase": phase,
                        "tool": cap,
                        "window": window,
                        "status": "running",
                        "label_zh": label_zh,
                        "label_en": label_en,
                        "detail_zh": q,
                        "detail_en": q,
                        "ts": now,
                    })
                    active_zh = label_zh
                    active_en = label_en
            elif kind == "tool_completed":
                inv_id = str(event.get("invocation_id") or "")
                cap = str(event.get("capability_id") or "")
                elapsed = None
                if inv_id in self._inv_started:
                    elapsed = int((time.monotonic() - self._inv_started.pop(inv_id)) * 1000)
                summary = sanitize_step_text(event.get("summary") or "", limit=140)
                exec_status = str(event.get("execution_status") or "succeeded")
                step_status = "done" if exec_status == "succeeded" else "failed"
                phase, window, label_zh, label_en = _tool_labels(cap, event.get("arguments"))
                matched = False
                for step in self._steps:
                    if step.get("id") == inv_id:
                        step["status"] = step_status
                        if window:
                            step["window"] = window
                            step["label_zh"] = label_zh
                            step["label_en"] = label_en
                        if elapsed is not None:
                            step["latency_ms"] = elapsed
                        if summary:
                            step["detail_zh"] = summary
                            step["detail_en"] = summary
                        matched = True
                        break
                if not matched and inv_id:
                    for step in reversed(self._steps):
                        old_id = str(step.get("id") or "")
                        if (
                            old_id.startswith("step_")
                            and step.get("status") == "running"
                            and step.get("tool") == cap
                            and (not window or not step.get("window") or step.get("window") == window)
                        ):
                            if elapsed is None and old_id in self._inv_started:
                                elapsed = int((time.monotonic() - self._inv_started.pop(old_id)) * 1000)
                            step["id"] = inv_id
                            step["status"] = step_status
                            if window:
                                step["window"] = window
                                step["label_zh"] = label_zh
                                step["label_en"] = label_en
                            if elapsed is not None:
                                step["latency_ms"] = elapsed
                            if summary:
                                step["detail_zh"] = summary
                                step["detail_en"] = summary
                            matched = True
                            break
                if not matched:
                    if phase != "reason":
                        self._steps.append({
                            "id": inv_id or f"tool_{len(self._steps)}",
                            "phase": phase,
                            "tool": cap,
                            "window": window,
                            "status": step_status,
                            "label_zh": label_zh,
                            "label_en": label_en,
                            "detail_zh": summary,
                            "detail_en": summary,
                            "latency_ms": elapsed,
                            "ts": now,
                        })
            else:
                return
        self._flush(active_zh, active_en)
        if self._run_events is not None:
            try:
                self._run_events.publish(self._run_id, "step.planned", {
                    "step_id": str(event.get("invocation_id") or event.get("phase") or "step"),
                    "use": str(event.get("capability_id") or event.get("phase") or "progress"),
                    "status": "running" if kind in ("tool_started", "phase") else "done",
                })
            except Exception:  # noqa: BLE001
                pass

    def finalize(self) -> list[dict[str, Any]]:
        with self._lock:
            self._closed = True
            now = now_iso()
            for step in self._steps:
                if step.get("status") == "running":
                    step["status"] = "done"
                if step.get("id") == "phase_verify":
                    step["label_zh"] = "已完成证据链与时间口径核验"
                    step["label_en"] = "Verified evidence chain & timing"
            if not any(s.get("id") == "phase_answer" for s in self._steps):
                self._steps.append({
                    "id": "phase_answer",
                    "phase": "synthesize",
                    "status": "done",
                    "label_zh": "已汇总证据链并生成结构化结论",
                    "label_en": "Synthesized evidence chain & structured conclusion",
                    "latency_ms": int((time.monotonic() - self._t0) * 1000),
                    "ts": now,
                })
            return copy.deepcopy(self._steps)


def build_persisted_thinking_steps(
    result: Mapping[str, Any],
    *,
    live_steps: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Build clean, collapsible thinking-process steps safe for user display."""
    steps: list[dict[str, Any]] = []
    routing = result.get("routing") or {}
    reason = routing.get("reason") or {}
    reason_zh = sanitize_step_text(reason.get("zh") or "", limit=180)
    reason_en = sanitize_step_text(reason.get("en") or "", limit=180)
    if reason_zh or reason_en:
        steps.append({
            "id": "route",
            "phase": "dispatch",
            "status": "done",
            "label_zh": "路由与策略判定",
            "label_en": "Routing & policy decision",
            "detail_zh": reason_zh or reason_en,
            "detail_en": reason_en or reason_zh,
        })

    if live_steps:
        seen_ids = {"route"}
        for s in live_steps:
            sid = str(s.get("id") or "")
            if sid in ("dispatch", "phase_plan") or sid in seen_ids:
                continue
            seen_ids.add(sid)
            item = dict(s)
            item["status"] = "failed" if item.get("status") == "failed" else "done"
            item["detail_zh"] = sanitize_step_text(item.get("detail_zh") or "", limit=140)
            item["detail_en"] = sanitize_step_text(item.get("detail_en") or "", limit=140)
            steps.append(item)
        return steps

    chat = result.get("chat") or {}
    tool_trace = chat.get("tool_trace") or (result.get("answer") or {}).get("tool_trace") or []
    for idx, item in enumerate(tool_trace):
        if not isinstance(item, Mapping):
            continue
        cap = str(item.get("tool") or "")
        args = item.get("args") if isinstance(item.get("args"), Mapping) else {}
        phase, window, label_zh, label_en = _tool_labels(cap, args)
        if phase == "reason":
            continue
        summary = sanitize_step_text(item.get("summary") or "", limit=140)
        steps.append({
            "id": f"trace_{idx}",
            "phase": phase,
            "tool": cap,
            "window": window,
            "status": "done" if item.get("ok", True) else "failed",
            "label_zh": label_zh,
            "label_en": label_en,
            "detail_zh": summary,
            "detail_en": summary,
            "latency_ms": item.get("latency_ms"),
        })

    rounds = ((result.get("answer") or {}).get("reasoning_trace") or {}).get("rounds") or []
    if not tool_trace and rounds:
        for idx, r in enumerate(rounds):
            if not isinstance(r, Mapping):
                continue
            locate = r.get("locate") or {}
            windows = locate.get("candidate_windows") or r.get("candidate_windows") or []
            win_str = " · ".join(
                f"{float(w.get('start_s') or 0):.1f}–{float(w.get('end_s') or 0):.1f}s"
                for w in windows[:4]
                if isinstance(w, Mapping)
            )
            frames = (r.get("observe") or {}).get("frames_observed") or r.get("frames_observed") or 0
            steps.append({
                "id": f"round_{idx}",
                "phase": "inspect",
                "window": win_str,
                "status": "done",
                "label_zh": f"第 {r.get('round_index', idx + 1)} 轮观察与取证（{frames} 帧）",
                "label_en": f"Round {r.get('round_index', idx + 1)} inspection ({frames} frames)",
                "detail_zh": sanitize_step_text(win_str, limit=120),
                "detail_en": sanitize_step_text(win_str, limit=120),
                "latency_ms": r.get("latency_ms"),
            })
    return steps
