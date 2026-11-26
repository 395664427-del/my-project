"""CLI 桥（032 · T032）：让勘查循环**在没有模型时也能被观察**。

这不是"分析功能"，是**机械验证**：用一段写死的动作序列驱动五转移，每一步打印状态
投影，验证"循环转得动、不变量成立、失败留痕"。因此它输出里会明确写
`policy=scripted`，避免被当成"agent 已经会自己看片了"。

真实模型驱动在 Phase D（角色与提示）接进来；这里先证明机器是通的。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from . import execute as execute_mod
from . import render as render_mod
from . import snapshot as snapshot_mod
from . import transitions as tr
from . import triplet
from .ports import NullPorts
from .state import InvestigationState, budget_remaining

def script_for(duration: float) -> list[dict[str, Any]]:
    """写死的动作脚本：只用来验证循环，不代表分析能力。

    两个动作都是**零 token 原语**（catalog / skim），正好满足宪法 II 的首轮要求。
    """
    # 向下取整到毫秒：`round()` 可能把 13.9666 圆成 13.97，反而越过了视频上界，
    # 让第一步就被 `span_out_of_scope` 拒掉（真实素材上必现）。
    import math

    span = {"t_start": 0.0, "t_end": math.floor(float(duration) * 1000.0) / 1000.0}
    return [
        {"op": "catalog", "args": {"span": span},
         "why": {"text": "先建立全片目录", "lang": "zh"},
         "expect": {"text": "得到镜头与实体清单", "lang": "zh"}, "purpose": "explore"},
        {"op": "skim", "args": {"span": span,
                                "cue": {"text": "值得看的事", "lang": "zh"},
                                "max_candidates": 3},
         "why": {"text": "目录不足以下结论，找候选时刻", "lang": "zh"},
         "expect": {"text": "得到候选窗口", "lang": "zh"}, "purpose": "explore"},
        {"op": "focus", "args": {"span": {"t_start": 0.0,
                                          "t_end": min(5.0, round(float(duration), 3))},
                                 "frames": 8},
         "why": {"text": "对开头 5 秒做一次真实取样", "lang": "zh"},
         "expect": {"text": "拿到像素与时间戳", "lang": "zh"}, "purpose": "explore"},
    ]


def _duration(video: str) -> tuple[float, float]:
    """返回 `(duration_s, fps)`。读不到时给出 0 并让上层报错，不猜。"""
    try:
        import cv2

        cap = cv2.VideoCapture(str(video))
        try:
            if not cap.isOpened():
                return 0.0, 0.0
            fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
            total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
            return (total / fps if fps > 0 else 0.0), fps
        finally:
            cap.release()
    except Exception:  # noqa: BLE001 - 读不到就是读不到
        return 0.0, 0.0


def _print_view(state: InvestigationState, *, max_tokens: int) -> None:
    view = render_mod.render(state, max_tokens=max_tokens)
    print(f"--- step {state.step_seq} ({state.status}) ---", file=sys.stdout)
    print(view["text"], file=sys.stdout)
    if view["is_projection"]:
        print(f"[projection: dropped={view['dropped']} est_tokens={view['est_tokens']}]", file=sys.stdout)


def _pointer(obs: dict[str, Any]) -> dict[str, Any]:
    span = obs.get("span") or {}
    src = obs.get("source") or {}
    frames = obs.get("frames") or {}
    return {
        "t_start": float(span.get("t_start") or 0.0),
        "t_end": float(span.get("t_end") or 0.0),
        "observation_id": str(obs.get("observation_id") or ""),
        "source": {"kind": str(src.get("kind") or "vision"), "ref": str(src.get("ref") or "unknown")},
        "frame_range": {"start": int(frames.get("start") or 0),
                        "end": int(frames.get("end") or 0)},
    }


def run_investigation(*, video: str, question: str, preset: str = "standard",
                      ack_estimate: bool = False, print_state: bool = False,
                      trace_json: str = "", ports: str = "auto",
                      max_steps: int = 0, lang: str = "zh") -> int:
    """执行一次脚本化勘查。返回进程退出码。"""
    path = Path(video)
    if not path.is_file():
        print(f"读不到视频：{video}", file=sys.stderr)
        return 3
    duration, fps = _duration(str(path))
    if duration <= 0:
        print("无法解码时长；不猜测，直接退出。", file=sys.stderr)
        return 3

    if preset == "unlimited" and not ack_estimate:
        print("preset=unlimited 需要 --ack-estimate（先看预估再确认，FR-045）。", file=sys.stderr)
        return 1

    port_impl: Any
    if ports == "null":
        port_impl = NullPorts(lang=lang)
    else:
        from .adapters import RealPorts

        # CLI 没有租户/模型上下文：目录与候选检索会如实降级，但 scan/focus
        # 是**真实解码**——所以这一步开始能看见像素了（仍不做语义解读）。
        port_impl = RealPorts(path=path, lang=lang)
        print("提示：本次使用真实取样端口（能解帧），但没有模型，"
              "因此只输出“采了多少帧”，不输出“看到了什么”。", file=sys.stderr)

    # 预算维度从平台配置来，而不是全 0——全 0 表示"不跟踪"，会让 used_ratio 永远 0，
    # 用户看不到"快花完了"这件事。
    from ...platform.config import PlatformSettings
    from .governor import parse_profiles

    _settings = PlatformSettings()
    _profiles = parse_profiles(getattr(_settings, "investigation_budget_tokens", ""))
    _preset = preset if preset in ("fast", "standard", "thorough", "unlimited") else "standard"
    _tokens = 0.0 if _preset == "unlimited" else float(_profiles.get(_preset, 220_000))
    dims = {"tokens": {"total": _tokens, "used": 0.0},
            "wall_s": {"total": float(getattr(_settings, "investigation_budget_wall_s", 600.0)),
                       "used": 0.0},
            "cpu_s": {"total": float(getattr(_settings, "investigation_budget_cpu_s", 300.0)),
                      "used": 0.0},
            "frames": {"total": float(getattr(_settings, "investigation_budget_frames", 400)),
                       "used": 0.0}}
    state = InvestigationState.new(question=question, lang=lang, video_id=str(path.name),
                                   duration_s=duration, fps_measured=fps or 25.0,
                                   preset=_preset, budget_dims=dims)
    snaps = snapshot_mod.Snapshots()
    snaps.push(state)
    trace_path = Path(trace_json) if trace_json else None
    if trace_path:
        trace_path.parent.mkdir(parents=True, exist_ok=True)
        trace_path.write_text("", encoding="utf-8")

    def _emit(state_now: InvestigationState) -> None:
        if print_state:
            _print_view(state_now, max_tokens=6000)
        if trace_path:
            with trace_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps({"state": state_now.to_dict()}, ensure_ascii=False) + "\n")

    _emit(state)
    steps = 0
    for action in script_for(duration):
        decision = tr.decide(state, action)
        state = decision.state
        if not decision.accepted:
            print(f"拒绝 {action.get('op')}: {decision.rejection} — {decision.detail_zh}",
                  file=sys.stderr)
            _emit(state)
            continue
        steps += 1
        executed = execute_mod.execute(decision.action, state, port_impl)
        state = execute_mod.merge_observation(state, executed, decision.action)
        # 首轮零 token 原语执行后进入 running（宪法 II 的留痕点）。
        if state.status == "created":
            state = state.start(first_op=str(decision.action.get("op") or "catalog"),
                                coverage_ratio=1.0)
        state, reason, issues = snapshot_mod.attempt(state, snaps)
        if reason:
            print(f"不变量失败，已回滚：{reason} {issues}", file=sys.stderr)
            return 3
        _emit(state)
        if max_steps and steps >= max_steps:
            break

    # 收尾：把"看到了什么 / 没看到什么"如实写成结论（不冒充"未发现异常"）。
    obs = state.observations
    if not obs:
        print("没有任何观测（全部端口不可用）：无法作答，也不允许编造结论。", file=sys.stderr)
        return 3
    claims = []
    seen = next((o for o in obs if not o.get("degraded")), None)
    failed = next((o for o in obs if o.get("degraded")), None)
    if seen is not None:
        span = seen.get("span") or {}
        count = int((seen.get("frames") or {}).get("count") or 0)
        claims.append(tr.build_claim(
            statement_zh=f"已对 {float(span.get('t_start') or 0):.1f}–{float(span.get('t_end') or 0):.1f}s "
                         f"取样 {count} 帧；本次没有模型，未做语义解读，因此该段只能算"
                         "“已看像素”，不能算“已判读内容”。",
            statement_en=f"Sampled {count} frames over "
                         f"{float(span.get('t_start') or 0):.1f}-{float(span.get('t_end') or 0):.1f}s. "
                         "No model was attached, so nothing was interpreted: pixels were seen, "
                         "content was not judged.",
            t_start=float(span.get("t_start") or 0.0), t_end=float(span.get("t_end") or 0.0),
            evidence=[_pointer(seen)], kind="unobserved_candidate", status="unreviewed",
            confidence="low", coverage=triplet.coverage_of(seen)))
    if failed is not None:
        span = failed.get("span") or {}
        code = str((failed.get("degraded") or {}).get("reason_code") or "unavailable")
        claims.append(tr.build_claim(
            statement_zh=f"另有取证未能完成（{code}）；该能力未接入，不能据此说“没有异常”。",
            statement_en=f"Another evidence step did not complete ({code}); the capability is "
                         "missing and that is not evidence of absence.",
            t_start=float(span.get("t_start") or 0.0), t_end=float(span.get("t_end") or 0.0),
            evidence=[_pointer(failed)], kind="unobserved_candidate", status="unreviewed",
            confidence="low"))
    mode_zh = ("本次为 null 端口机械验证：不是分析结论" if ports == "null"
               else "本次使用脚本策略 + 真实取样：不是模型分析结论")
    mode_en = ("null-port mechanical dry run: not an analysis result" if ports == "null"
               else "scripted policy with real sampling: not a model analysis result")
    try:
        final = tr.answer(state, claims=claims, decision="finish",
                          stopped_by_budget=False,
                          limitations_zh=[mode_zh], limitations_en=[mode_en])
    except (ValueError, Exception) as exc:  # noqa: BLE001 - 收尾失败要说清原因
        print(f"收尾失败：{type(exc).__name__}: {exc}", file=sys.stderr)
        return 3

    state = state.evolve(status="answered")
    snaps.push(state)
    _emit(state)
    print(json.dumps({"policy": "scripted", "answer": final}, ensure_ascii=False, indent=2))
    print(f"预算：{budget_remaining(state.budget)}", file=sys.stderr)
    return 0


__all__ = ["run_investigation", "script_for"]
