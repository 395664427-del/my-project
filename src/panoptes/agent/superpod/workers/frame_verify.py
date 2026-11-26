"""L3 帧级验证：绑定子问题与 ROI，每次 1–4 帧。

这是**唯一**允许帧级 fan-out 的 worker（FR-005/FR-065）：
计划层已强制 `sub_question + roi + trigger`，这里再做一次防御性检查——
缺任一字段就拒绝执行，绝不"按整帧描述一下"顶替。
"""

from __future__ import annotations

import base64
import json
import time

from ....media.frames import decode_frames
from ..workers.base import WorkerContext, WorkerSpec, build_result, elapsed_ms

PROMPT_VERSION = "superpod.frame_verify@1.0.0"
MAX_FRAMES = 4


def _crop_b64(frames, roi: dict, scale: float) -> list[str]:
    import cv2

    out: list[str] = []
    x = int(float(roi.get("x") or 0) * scale)
    y = int(float(roi.get("y") or 0) * scale)
    w = max(1, int(float(roi.get("w") or 1) * scale))
    h = max(1, int(float(roi.get("h") or 1) * scale))
    for frame in frames[:MAX_FRAMES]:
        height, width = frame.shape[:2]
        x0 = max(0, min(width - 1, x))
        y0 = max(0, min(height - 1, y))
        x1 = max(x0 + 1, min(width, x0 + w))
        y1 = max(y0 + 1, min(height, y0 + h))
        ok, buf = cv2.imencode(".jpg", frame[y0:y1, x0:x1],
                               [int(cv2.IMWRITE_JPEG_QUALITY), 85])
        if ok:
            out.append(base64.b64encode(buf.tobytes()).decode("ascii"))
    return out


class FrameVerifyWorker:
    spec = WorkerSpec(
        worker_id="vision.frame_verify", version="1.0.0", kind="vision",
        deterministic=False, inputs=("frames", "sub_question", "roi", "trigger"),
        outputs=("quotes", "observations"), cost_tier="expensive",
        latency_p50_ms=1800, latency_p95_ms=6000,
    )

    def run(self, node, ctx: WorkerContext) -> dict:
        from ....platform.db import now_iso

        started, t_mono = now_iso(), time.monotonic()
        if not node.sub_question or not node.roi or not node.trigger:
            return build_result(
                ctx, node, self.spec, status="unavailable", started_at=started,
                notes_zh="帧级节点缺少子问题/ROI/触发器：拒绝执行（FR-015）",
                notes_en="Frame node lacks sub-question/ROI/trigger: refused (FR-015)",
                cost={"calls": 0, "input_tokens": None, "output_tokens": None, "frames": 0,
                      "duration_ms": elapsed_ms(t_mono), "amount": None,
                      "amount_status": "unavailable"},
            )
        if ctx.vision is None:
            return build_result(
                ctx, node, self.spec, status="unavailable", started_at=started,
                notes_zh="视觉模型未配置：帧级验证未执行",
                notes_en="No vision model: frame verification not run",
                cost={"calls": 0, "input_tokens": None, "output_tokens": None, "frames": 0,
                      "duration_ms": elapsed_ms(t_mono), "amount": None,
                      "amount_status": "unavailable"},
            )
        t0, t1 = float(node.scope.get("t0", 0.0)), float(node.scope.get("t1", 0.0))
        try:
            frames = decode_frames(ctx.media_path, t0, max(0.1, t1 - t0), fps=2.0, width=640)
        except Exception as exc:  # noqa: BLE001
            return build_result(
                ctx, node, self.spec, status="unavailable", started_at=started,
                notes_zh=f"帧级抽帧失败：{exc}", notes_en=f"Frame extraction failed: {exc}",
                cost={"calls": 0, "input_tokens": None, "output_tokens": None, "frames": 0,
                      "duration_ms": elapsed_ms(t_mono), "amount": None,
                      "amount_status": "unavailable"},
            )
        if not frames:
            return build_result(
                ctx, node, self.spec, status="unavailable", started_at=started,
                notes_zh="ROI 所在区间没有可用帧（输入不足）",
                notes_en="No usable frames in the ROI interval (insufficient input)",
                cost={"calls": 0, "input_tokens": None, "output_tokens": None, "frames": 0,
                      "duration_ms": elapsed_ms(t_mono), "amount": None,
                      "amount_status": "unavailable"},
            )
        payload_frames = _crop_b64(frames, node.roi, 640.0 / max(1, ctx.width))
        if not payload_frames:
            return build_result(
                ctx, node, self.spec, status="unavailable", started_at=started,
                notes_zh="ROI 裁剪后没有可用帧", notes_en="ROI crop produced no frames",
                cost={"calls": 0, "input_tokens": None, "output_tokens": None, "frames": 0,
                      "duration_ms": elapsed_ms(t_mono), "amount": None,
                      "amount_status": "unavailable"},
            )
        key = "frame_zh" if ctx.lang == "zh" else "frame_en"
        template = str(ctx.prompts.get(key) or ctx.prompts.get("frame_zh") or "回答子问题。")
        prompt = template.format(t0=t0, t1=t1, sub_question=node.sub_question)
        try:
            result = ctx.vision(prompt=prompt, frames_b64=payload_frames, max_tokens=500)
        except Exception as exc:  # noqa: BLE001
            from ..pools import classify_error

            return build_result(
                ctx, node, self.spec, status=classify_error(exc), started_at=started,
                notes_zh=f"帧级模型调用失败：{exc}", notes_en=f"Frame model call failed: {exc}",
                cost={"calls": 0, "input_tokens": None, "output_tokens": None,
                      "frames": len(payload_frames), "duration_ms": elapsed_ms(t_mono),
                      "amount": None, "amount_status": "unavailable"},
            )
        text = str(result.get("text") or "")
        quote = {"text": text[:2000], "lang": ctx.lang,
                 "model": str(result.get("model") or "unknown"), "version": result.get("version")}
        parsed = _parse(text)
        observations = []
        if parsed:
            observations.append({
                "kind": "note", "t0": t0, "t1": t1, "score": float(parsed.get("confidence") or 0.0),
                "text_zh": str(parsed.get("answer_zh") or "")[:1000] or None,
                "text_en": str(parsed.get("answer_en") or "")[:1000] or None,
                "payload": {"sub_question": node.sub_question, "trigger": node.trigger,
                            "roi": node.roi},
            })
        status = "ok" if parsed else "parse_error"
        amount = result.get("amount")
        cost = {"calls": 1, "input_tokens": int(result.get("input_tokens") or 0),
                "output_tokens": int(result.get("output_tokens") or 0),
                "frames": len(payload_frames), "duration_ms": elapsed_ms(t_mono),
                "amount": None if amount is None else float(amount),
                "amount_status": "unavailable" if amount is None else "exact"}
        return build_result(
            ctx, node, self.spec, status=status, started_at=started,
            model_quotes=[quote], observations=observations, prompt_version=PROMPT_VERSION,
            source_frames=[round(t0 + idx / 2.0, 3) for idx in range(min(MAX_FRAMES, len(frames)))],
            confidence=({"value": max(0.0, min(1.0, float(parsed.get("confidence") or 0.0))),
                         "basis": "model_reported_uncalibrated", "calibrated": False}
                        if parsed else None),
            notes_zh="" if parsed else "帧级输出不可解析：该子问题未得到答案",
            notes_en="" if parsed else "Unparseable frame output: the sub-question was not answered",
            cost=cost,
        )


def _parse(text: str) -> dict | None:
    raw = (text or "").strip()
    start, end = raw.find("{"), raw.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        payload = json.loads(raw[start:end + 1])
    except ValueError:
        return None
    return payload if isinstance(payload, dict) else None
