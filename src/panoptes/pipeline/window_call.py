"""单窗调用封装：抽帧 → 调用 → 解析 → 缓存 → 计量。

P1 初筛、P2 审问、P3 连续校验与对照窗都走这一条路径，保证：
- **只有一处**构造载荷（因此"≤45 帧/≤640px/q72"的封顶只在一处把关）；
- **只有一处**写缓存（缓存键要素统一，不会出现"换了提示词却复用旧结论"）；
- **只有一处**把解析失败与"无异常"分开记录（宪法 Principle V）。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ..config import RunConfig
from ..llm.calllog import log_call
from ..llm.cache import CacheEntry, ResultCache, cache_key
from ..llm.client import LLMClient
from ..llm.routing import Stage, route
from ..media.frames import ExtractedFrames, extract
from ..models.budget import BudgetLedger
from ..models.candidate import Window, WindowKind
from ..models.profile import VideoProfile
from ..prompts.registry import PromptRegistry
from ..scenario.schema import ScenarioPack
from . import parse as parse_mod


@dataclass
class WindowSpec:
    """一次调用的完整规格（载荷、提示词、解析方式、角色）。"""

    t_start: float
    duration: float
    stage: Stage
    prompt_name: str
    prompt_version: str | None = None
    fps: int = 10
    width: int = 640
    max_tokens: int = 100
    structured: bool = False
    """True → `parse_structured`（JSON）；False → `parse_sweep`（两行判定）。"""

    kind: WindowKind = WindowKind.MISS
    control_role: str = ""
    """对照窗角色（`negative` / `positive`，非对照窗为空）——随窗口一起落盘，
    这样"跑了几个阴性对照"是从产物里数出来的事实，不是靠 kind 反推的假设。"""

    triple_only: bool = False
    """定性调用用三元组（前/中/后三帧），叙事调用用全长（宪法「性能与成本基线」）。"""

    max_frames: int = 0
    """0 表示用全局配置的 `max_frames_per_call`。P3 叙事档传 90。"""

    extra_note: str = ""


@dataclass
class WindowOutcome:
    window: Window
    frames: ExtractedFrames | None = None
    parsed: parse_mod.ParsedVerdict | None = None
    notes: list[str] = field(default_factory=list)


def run_window(
    video_path: str,
    profile: VideoProfile,
    spec: WindowSpec,
    cfg: RunConfig,
    pack: ScenarioPack,
    registry: PromptRegistry,
    client: LLMClient,
    cache: ResultCache,
    ledger: BudgetLedger,
) -> WindowOutcome:
    """执行一次窗口调用（含缓存与计量）。"""
    tpl = registry.get(spec.prompt_name, spec.prompt_version)
    model = route(spec.stage, cfg)
    max_frames = spec.max_frames or cfg.max_frames_per_call

    key = cache_key(
        video_hash=f"{profile.video_id}:{profile.n_frames}",
        t_start=spec.t_start,
        t_end=spec.t_start + spec.duration,
        fps=spec.fps,
        width=spec.width,
        prompt_version=tpl.qualified,
        model=model,
        # 同名模型可能来自不同网关：不能跨网关复用缓存。
        # 用 getattr 而不是直接取属性：桩/替身客户端只保证"接口一致"，
        # 少一个属性不该让整条管线失败（实测踩到：桩客户端没有它 → 0 窗口 → 端到端测试全红）。
        gateway=getattr(client, "gateway_id", ""),
    )

    cached = cache.get(key)
    if cached is not None:
        parsed = _parse(cached.text, truncated=cached.truncated, structured=spec.structured)
        ledger.record_cache_hit()
        log_call(cfg.call_log_path, {
            "stage": spec.stage.value, "model": model, "prompt": spec.prompt_name,
            "prompt_version": tpl.qualified, "window_start": spec.t_start,
            "window_end": spec.t_start + spec.duration, "fps": spec.fps, "frames": 0,
            "cached": True, "input_tokens": 0, "output_tokens": 0, "latency_s": 0.0,
            "ok": True, "error": "", "parse_failed": parse_mod.is_parse_failure(parsed),
            "gateway": getattr(client, "gateway_id", ""),
        })
        return WindowOutcome(
            window=Window(
                t_start=spec.t_start,
                t_end=spec.t_start + spec.duration,
                kind=spec.kind,
                control_role=spec.control_role,
                verdict=parsed.is_event if not spec.structured else _verdict_to_event(parsed),
                parse_failed=parse_mod.is_parse_failure(parsed),
                text=cached.text,
                from_cache=True,
                prompt_version=tpl.qualified,
                fps=spec.fps,
            ),
            parsed=parsed,
            notes=[f"缓存命中 {tpl.qualified}"],
        )

    frames = extract(
        video_path,
        spec.t_start,
        spec.duration,
        fps=spec.fps,
        width=spec.width,
        dedup=cfg.ssim_dedup,
        max_frames=max_frames,
        triple_only=spec.triple_only,
    )
    if frames.count == 0:
        return WindowOutcome(
            window=Window(
                t_start=spec.t_start, t_end=spec.t_start + spec.duration,
                kind=spec.kind, control_role=spec.control_role,
                verdict=None, parse_failed=True,
                text="[抽帧为空]", prompt_version=tpl.qualified, fps=spec.fps,
            ),
            notes=["抽帧为空（片段超出视频时长？）"],
        )

    prompt = tpl.render(
        duration=spec.duration,
        domain_terms=pack.domain_terms(cfg.lang),
        concern=cfg.concern,
        fps=spec.fps,
    )
    res = client.call_vision(
        frames.b64_jpegs, prompt, model=model, max_tokens=spec.max_tokens
    )
    notes: list[str] = []
    if frames.dedup_applied:
        notes.append(
            f"SSIM 去冗 {frames.total_frames}→{frames.count} 帧"
            f"（阈值 {frames.dedup_threshold if frames.dedup_threshold is None else round(frames.dedup_threshold, 4)}）"
        )

    if res.error:
        ledger.record_call(0, 0)
        log_call(cfg.call_log_path, {
            "stage": spec.stage.value, "model": model, "prompt": spec.prompt_name,
            "prompt_version": tpl.qualified, "window_start": spec.t_start,
            "window_end": spec.t_start + spec.duration, "fps": spec.fps, "frames": frames.count,
            "cached": False, "input_tokens": res.input_tokens, "output_tokens": res.output_tokens,
            "latency_s": round(res.latency_s, 3), "ok": False, "error": res.error,
            "parse_failed": True, "attempts": res.attempts,
            "gateway": getattr(client, "gateway_id", ""),
        })
        return WindowOutcome(
            window=Window(
                t_start=spec.t_start, t_end=spec.t_start + spec.duration,
                kind=spec.kind, control_role=spec.control_role,
                verdict=None, parse_failed=True,
                text=f"[调用失败] {res.error}", prompt_version=tpl.qualified, fps=spec.fps,
            ),
            frames=frames,
            notes=notes + [f"调用失败：{res.error}"],
        )

    ledger.record_call(res.input_tokens, res.output_tokens)
    cache.put(
        CacheEntry(
            key=key, text=res.text, model=model, prompt_version=tpl.qualified,
            input_tokens=res.input_tokens, output_tokens=res.output_tokens,
            truncated=res.truncated, latency_s=res.latency_s,
        )
    )

    parsed = _parse(res.text, truncated=res.truncated, structured=spec.structured)
    if parse_mod.is_parse_failure(parsed):
        notes.append(f"解析失败：{parsed.parse_note}")
    if res.truncated:
        notes.append("输出被截断（按解析失败处理，不得当作无异常）")

    log_call(cfg.call_log_path, {
        "stage": spec.stage.value, "model": model, "prompt": spec.prompt_name,
        "prompt_version": tpl.qualified, "window_start": spec.t_start,
        "window_end": spec.t_start + spec.duration, "fps": spec.fps, "frames": frames.count,
        "cached": False, "input_tokens": res.input_tokens, "output_tokens": res.output_tokens,
        "latency_s": round(res.latency_s, 3), "ok": True, "error": "",
        "parse_failed": parse_mod.is_parse_failure(parsed),
        "truncated": res.truncated, "attempts": res.attempts,
        "gateway": getattr(client, "gateway_id", ""),
    })

    return WindowOutcome(
        window=Window(
            t_start=spec.t_start,
            t_end=spec.t_start + spec.duration,
            kind=spec.kind,
            control_role=spec.control_role,
            verdict=parsed.is_event if not spec.structured else _verdict_to_event(parsed),
            parse_failed=parse_mod.is_parse_failure(parsed),
            text=res.text,
            latency_s=res.latency_s,
            input_tokens=res.input_tokens,
            output_tokens=res.output_tokens,
            prompt_version=tpl.qualified,
            fps=spec.fps,
        ),
        frames=frames,
        parsed=parsed,
        notes=notes,
    )


def _parse(text: str, *, truncated: bool, structured: bool) -> parse_mod.ParsedVerdict:
    if structured:
        return parse_mod.parse_structured(text, truncated=truncated)
    return parse_mod.parse_sweep(text, truncated=truncated)


def _verdict_to_event(parsed: parse_mod.ParsedVerdict) -> bool | None:
    """结构化 verdict → 二态（window.verdict 用）。

    三态语义保留：解析失败 → None（调用方必须走"解析失败"分支，不能当 False）。
    """
    if parse_mod.is_parse_failure(parsed):
        return None
    if parsed.verdict in ("contact", "near_miss"):
        return True
    if parsed.verdict == "suspected":
        return None  # 疑似不是"无异常"，也不是"已确认有"
    if parsed.verdict == "normal":
        return False
    return None
