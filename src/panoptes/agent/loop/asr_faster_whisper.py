"""faster-whisper 适配器（033 T031 / ASR-0 的可选实现）。

用法：安装 `faster-whisper` 并下载模型后设置

    PANOPTES_ASR_BACKEND=panoptes.agent.loop.asr_faster_whisper:transcribe
    PANOPTES_ASR_MODEL=small        # 可选，默认 small

**没安装/没权重时返回结构化 unavailable**（不是空转写）。本适配器只做转写，
不做说话人分离、不做剧情推断；词级时间戳并入片段（`words[]`）。
"""

from __future__ import annotations

import os
from typing import Any

DEFAULT_MODEL = "small"


def transcribe(*, path: Any, lang: str = "zh") -> dict[str, Any]:
    """转写一个媒体文件；失败/缺依赖返回 `status=unavailable`，不抛错。"""
    try:
        from faster_whisper import WhisperModel  # type: ignore[import-not-found]
    except Exception:  # noqa: BLE001 - 缺依赖不是崩溃，是能力不可用
        return {"status": "unavailable",
                "reason": "faster-whisper 未安装（pip install faster-whisper 并下载权重）"}
    model_size = os.environ.get("PANOPTES_ASR_MODEL", DEFAULT_MODEL).strip() or DEFAULT_MODEL
    try:
        model = WhisperModel(model_size, device="cpu", compute_type="int8")
        raw_segments, info = model.transcribe(
            str(path), language=None if not lang else str(lang),
            word_timestamps=True, vad_filter=True)
        segments: list[dict[str, Any]] = []
        for segment in raw_segments:
            text = str(getattr(segment, "text", "") or "").strip()
            if not text:
                continue
            words = []
            for word in getattr(segment, "words", None) or []:
                words.append({
                    "t_start": round(float(getattr(word, "start", 0.0) or 0.0), 3),
                    "t_end": round(float(getattr(word, "end", 0.0) or 0.0), 3),
                    "text": str(getattr(word, "word", "") or "").strip(),
                })
            segments.append({
                "t_start": round(float(getattr(segment, "start", 0.0) or 0.0), 3),
                "t_end": round(float(getattr(segment, "end", 0.0) or 0.0), 3),
                "text": text,
                "confidence": None,
                "words": words,
            })
    except Exception as exc:  # noqa: BLE001 - 模型加载/转写失败 → unavailable 带原因
        return {"status": "unavailable",
                "reason": f"faster-whisper 运行失败：{type(exc).__name__}: {exc}"[:300]}
    if not segments:
        return {"status": "no_speech",
                "reason": "faster-whisper 未检测到语音段（VAD 过滤后为空）",
                "segments": []}
    return {"status": "ok", "segments": segments,
            "method": "faster-whisper", "model": model_size,
            "speech_detected": True,
            "language": str(getattr(info, "language", "") or "")}


__all__ = ["DEFAULT_MODEL", "transcribe"]
