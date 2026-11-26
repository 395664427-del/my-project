"""L2 窗口 worker：3–5s、4–8fps 抽帧后按 8–16 帧/次分批做多帧观察。

模型型 worker 的硬约束（宪法 I / FR-066）：
- `status=ok` 必须带 `model_quotes` 与 `prompt_version`；
- 输出不可解析 → `parse_error`，不重试超过一次，也不把失败写成"没有"；
- 命中缓存 → `cache.hit=true`，调用数 0、金额 0，且不算新证据（合并器按输入摘要去重）。
"""

from __future__ import annotations

import json
import re
import time

from ....media.frames import extract
from ..cache import content_key, digest_of
from ..workers.base import WorkerContext, WorkerSpec, build_result, elapsed_ms

WINDOW_FPS = 4.0
FRAMES_PER_CALL = 12
MAX_FRAMES = 16
PROMPT_VERSION = "superpod.window@1.0.0"


def parse_json_payload(text: str) -> dict | None:
    """容忍 ```json 围栏与前后说明；解析失败返回 None（调用方记 parse_error）。"""
    raw = (text or "").strip()
    if not raw:
        return None
    fenced = re.search(r"```(?:json)?\s*(.*?)```", raw, re.S)
    if fenced:
        raw = fenced.group(1).strip()
    start, end = raw.find("{"), raw.rfind("}")
    if start >= 0 and end > start:
        raw = raw[start:end + 1]
    try:
        payload = json.loads(raw)
    except ValueError:
        return None
    return payload if isinstance(payload, dict) else None


class WindowWorker:
    spec = WorkerSpec(
        worker_id="vision.window_observe", version="1.0.0", kind="vision",
        deterministic=False, inputs=("frames", "question", "prompt"), outputs=("quotes", "observations"),
        cost_tier="standard", latency_p50_ms=2500, latency_p95_ms=9000,
    )

    def run(self, node, ctx: WorkerContext) -> dict:
        from ....platform.db import now_iso

        started, t_mono = now_iso(), time.monotonic()
        t0, t1 = float(node.scope.get("t0", 0.0)), float(node.scope.get("t1", 0.0))
        if ctx.vision is None:
            return build_result(
                ctx, node, self.spec, status="unavailable", started_at=started,
                notes_zh="视觉模型未配置：窗口未细看", notes_en="No vision model: window not reviewed",
                cost={"calls": 0, "input_tokens": None, "output_tokens": None, "frames": 0,
                      "duration_ms": elapsed_ms(t_mono), "amount": None,
                      "amount_status": "unavailable"},
            )
        question = _question_from(ctx)
        try:
            frames = extract(ctx.media_path, t0, t1 - t0, fps=WINDOW_FPS,
                             max_frames=MAX_FRAMES, dedup=True)
        except Exception as exc:  # noqa: BLE001
            return _failure(ctx, node, started, t_mono, "unavailable",
                            f"窗口抽帧失败：{exc}", f"Window extraction failed: {exc}")
        if not frames.b64_jpegs:
            return _failure(ctx, node, started, t_mono, "unavailable",
                            "窗口内没有可用帧（输入不足）", "No usable frames in the window")
        cache_key = content_key(
            worker_id=self.spec.worker_id, worker_version=f"{self.spec.version}:{PROMPT_VERSION}",
            input_digest=digest_of({"media": ctx.media_digest, "t0": t0, "t1": t1,
                                    "fps": WINDOW_FPS, "question": question,
                                    "pack": ctx.pack_id}),
        )
        if ctx.cache is not None:
            cached = ctx.cache.get(cache_key)
            if cached:
                payload = cached.get("payload") or {}
                return build_result(
                    ctx, node, self.spec, status="ok", started_at=started,
                    model_quotes=payload.get("model_quotes") or [],
                    observations=payload.get("observations") or [],
                    confidence=payload.get("confidence"),
                    prompt_version=PROMPT_VERSION,
                    source_frames=[round(t0 + value, 3) for value in frames.timestamps],
                    cache={"hit": True, "key": cache_key,
                           "source_run_id": cached.get("source_run_id")},
                    notes_zh="命中缓存：未产生新调用，不计为新证据",
                    notes_en="Cache hit: no new call and no new evidence",
                    cost={"calls": 0, "input_tokens": 0, "output_tokens": 0,
                          "frames": len(frames.b64_jpegs), "duration_ms": elapsed_ms(t_mono),
                          "amount": 0.0, "amount_status": "exact"},
                )
        prompt = _render_prompt(ctx, question, t0, t1)
        quotes: list[dict] = []
        observations: list[dict] = []
        confidence = None
        calls = input_tokens = output_tokens = 0
        amount: float | None = 0.0
        amount_status = "exact"
        parse_failed = False
        for batch in _batches(frames.b64_jpegs, FRAMES_PER_CALL):
            try:
                result = ctx.vision(prompt=prompt, frames_b64=batch, max_tokens=700)
            except Exception as exc:  # noqa: BLE001 - 由异常类型决定七态
                from ..pools import classify_error

                return _failure(ctx, node, started, t_mono, classify_error(exc),
                                f"模型调用失败：{exc}", f"Model call failed: {exc}",
                                frames=len(frames.b64_jpegs))
            calls += 1
            input_tokens += int(result.get("input_tokens") or 0)
            output_tokens += int(result.get("output_tokens") or 0)
            if result.get("amount") is None:
                amount = None
                amount_status = "unavailable"
            elif amount is not None:
                amount += float(result["amount"])
            text = str(result.get("text") or "")
            quotes.append({"text": text[:2000], "lang": ctx.lang,
                           "model": str(result.get("model") or "unknown"),
                           "version": result.get("version")})
            parsed = parse_json_payload(text)
            if parsed is None:
                parse_failed = True
                continue
            if confidence is None and isinstance(parsed.get("confidence"), (int, float)):
                confidence = {"value": max(0.0, min(1.0, float(parsed["confidence"]))),
                              "basis": "model_reported_uncalibrated", "calibrated": False}
            for item in parsed.get("observations") or []:
                if not isinstance(item, dict):
                    continue
                offset = float(item.get("t") or 0.0)
                observations.append({
                    "kind": "note", "t0": round(t0 + max(0.0, offset), 3),
                    "t1": round(t0 + max(0.0, offset), 3),
                    "score": float(item.get("score") or 0.0),
                    "text_zh": str(item.get("text_zh") or "")[:1000] or None,
                    "text_en": str(item.get("text_en") or "")[:1000] or None,
                    "payload": {"summary_zh": parsed.get("summary_zh"),
                                "summary_en": parsed.get("summary_en")},
                })
        cost = {"calls": calls, "input_tokens": input_tokens, "output_tokens": output_tokens,
                "frames": len(frames.b64_jpegs), "duration_ms": elapsed_ms(t_mono),
                "amount": amount, "amount_status": amount_status}
        if parse_failed and not observations:
            return build_result(
                ctx, node, self.spec, status="parse_error", started_at=started,
                model_quotes=quotes, prompt_version=PROMPT_VERSION,
                source_frames=[round(t0 + value, 3) for value in frames.timestamps],
                notes_zh="模型输出不可解析：本窗口结论缺失，不是“没有异常”",
                notes_en="Model output was unparseable: this window has no verdict (not “no anomaly”)",
                cost=cost,
            )
        result_payload = {
            "model_quotes": quotes,
            "observations": observations,
            "confidence": confidence,
            "prompt_version": PROMPT_VERSION,
        }
        if ctx.cache is not None and not parse_failed:
            ctx.cache.put(cache_key, payload=result_payload, worker_id=self.spec.worker_id,
                          worker_version=self.spec.version, run_id=ctx.run_id)
        return build_result(
            ctx, node, self.spec, status="ok", started_at=started,
            source_frames=[round(t0 + value, 3) for value in frames.timestamps],
            cache={"hit": False, "key": cache_key, "source_run_id": None},
            notes_zh=("部分批次输出不可解析；只保留可解析观察"
                      if parse_failed else ""),
            notes_en=("Some batches were unparseable; only parsed observations are kept"
                      if parse_failed else ""),
            cost=cost, **result_payload,
        )


def _question_from(ctx: WorkerContext) -> str:
    return str(ctx.prompts.get("_question") or ctx.prompts.get("question") or "").strip() or "扫描窗口内值得关注的变化"


def _render_prompt(ctx: WorkerContext, question: str, t0: float, t1: float) -> str:
    key = "window_zh" if ctx.lang == "zh" else "window_en"
    template = str(ctx.prompts.get(key) or ctx.prompts.get("window_zh") or "观察这段影像。")
    return template.format(duration=max(0.001, t1 - t0), t0=t0, t1=t1, question=question)


def _batches(items: list[str], size: int) -> list[list[str]]:
    return [items[idx:idx + size] for idx in range(0, len(items), max(1, size))]


def _failure(ctx: WorkerContext, node, started: str, t_mono: float, status: str,
             zh: str, en: str, *, frames: int = 0) -> dict:
    return build_result(
        ctx, node, WindowWorker.spec, status=status, started_at=started,
        notes_zh=zh, notes_en=en,
        cost={"calls": 0, "input_tokens": None, "output_tokens": None, "frames": frames,
              "duration_ms": elapsed_ms(t_mono), "amount": None, "amount_status": "unavailable"},
    )
