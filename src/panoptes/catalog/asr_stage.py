"""ASR stage（033 T031 / ASR-0）：把对白/语音转写写成 `asr` 产物。

后端可插拔（`loop/asr.py`；env `PANOPTES_ASR_BACKEND`）。三条纪律：

1. **没后端/没权重 → stage failed**（`asr_backend_missing` / `asr_unavailable`），
   不写 ready；
2. **没有语音源 → failed + `asr_no_speech_source`**（如默片）；不能写成
   "转写完成、0 条对白"；
3. **只声明转写覆盖**：产物记录 `covered_s / duration_s`，不把沉默段说成
   "没有对白"，也不把部分转写说成全片完整字幕。

质量门：段数 >0、每段时间非负且文本非空、时间轴单调、覆盖 >0 秒；任一失败
stage failed。
"""

from __future__ import annotations

from typing import Any, Callable

from . import quality as quality_mod
from .artifacts import ArtifactStore
from .stages import stage_key
from .store import CatalogStore

STAGE_NAME = "asr"
STAGE_VERSION = "1"
ARTIFACT = "asr"


def build_artifact(result: dict[str, Any], *, duration_s: float,
                   lang: str = "zh") -> dict[str, Any]:
    """把后端结果规整成 `asr` 产物；非法段直接抛错（不静默丢弃）。"""
    segments_in = list(result.get("segments") or [])
    segments: list[dict[str, Any]] = []
    for index, raw in enumerate(segments_in):
        if not isinstance(raw, dict):
            raise ValueError(f"ASR 段 #{index} 不是对象")
        t0 = float(raw.get("t_start"))
        t1 = float(raw.get("t_end"))
        if t1 < t0:
            raise ValueError(f"ASR 段 #{index} 结束早于开始")
        text = str(raw.get("text") or "").strip()
        if not text:
            raise ValueError(f"ASR 段 #{index} 文本为空")
        segments.append({
            "t_start": round(max(0.0, t0), 3),
            "t_end": round(min(duration_s, t1), 3),
            "text": text,
            "confidence": (float(raw["confidence"])
                           if raw.get("confidence") is not None else None),
        })
    segments.sort(key=lambda item: item["t_start"])
    for before, after in zip(segments, segments[1:], strict=False):
        if after["t_start"] < before["t_start"]:
            raise ValueError("ASR 段时间轴不单调")
    covered = sum(item["t_end"] - item["t_start"] for item in segments)
    return {
        "method": str(result.get("method") or "asr_backend"),
        "model": str(result.get("model") or ""),
        "lang": "en" if str(lang).lower().startswith("en") else "zh",
        "segments": segments,
        "count": len(segments),
        "duration_s": round(float(duration_s), 3),
        "covered_s": round(covered, 3),
        "coverage": {
            "duration_s": round(float(duration_s), 3),
            "covered_s": round(covered, 3),
            "ratio": round(covered / duration_s, 4) if duration_s > 0 else 0.0,
            "level": "audio_transcript",
        },
        "note_zh": "转写只覆盖检测到的语音段；沉默段不等于没有对白，也不能当全片字幕完整",
        "note_en": ("the transcript covers detected speech only; silence is not "
                    "evidence of no dialogue and the transcript may not be complete"),
    }


def quality_checks(artifact: dict[str, Any]) -> list[quality_mod.QualityCheck]:
    segments = artifact.get("segments") or []
    covered = float(artifact.get("covered_s") or 0.0)
    monotonic = all(
        float(after.get("t_start") or 0.0) >= float(before.get("t_start") or 0.0)
        for before, after in zip(segments, segments[1:], strict=False))
    return [
        quality_mod.QualityCheck(
            name="asr_segments_present", ok=bool(segments), value=len(segments),
            threshold=1.0, unit="count",
            note_zh="没有语音段不能写 ready（无语音源应 failed）",
            note_en="no speech segment must not be ready (no-speech source should fail)"),
        quality_mod.QualityCheck(
            name="asr_segments_monotonic", ok=monotonic, value=float(monotonic),
            threshold=1.0, unit="ratio",
            note_zh="转写时间轴必须单调",
            note_en="transcript timestamps must be monotonic"),
        quality_mod.QualityCheck(
            name="asr_speech_covered", ok=covered > 0.0, value=round(covered, 3),
            threshold=0.001, unit="s",
            note_zh="至少要有 >0 秒语音被转写",
            note_en="at least >0 s of speech must be transcribed"),
    ]


def run_asr(store: CatalogStore, artifacts: ArtifactStore, *,
            path: str, content_hash: str = "", profile: Any = None,
            lang: str = "zh", transcriber: Callable[..., dict[str, Any]] | None = None,
            method: str = "") -> Any:
    """执行/跳过 ASR stage；返回 `StageRun`。"""
    if profile is None:
        from ..film import probe as film_probe

        profile = film_probe.probe_film(path)
    duration = float(getattr(profile, "duration_s", 0.0) or 0.0)
    sha = str(content_hash or getattr(profile, "content_hash", "") or "")
    key = stage_key(sha, STAGE_NAME, STAGE_VERSION, params_hash=f"lang={lang}")

    def _build() -> dict[str, Any]:
        nonlocal transcriber
        if transcriber is None:
            from ..agent.loop import asr as asr_backend

            transcriber, reason = asr_backend.load_backend()
            if transcriber is None:
                raise RuntimeError(f"asr_backend_missing: {reason}（没后端不能被写成没有对白）")
        result = dict(transcriber(path=path, lang=lang) or {})
        status = str(result.get("status") or "ok")
        if status == "unavailable":
            detail = str(result.get("reason") or "backend unavailable")
            raise RuntimeError(f"asr_unavailable: {detail}（未转写不等于没有对白）")
        if status == "no_speech":
            raise RuntimeError("asr_no_speech_source: 没有检测到语音源（如默片）；"
                               "不能写成转写完成/0 条对白")
        if not result.get("segments"):
            raise RuntimeError("asr_no_speech_source: 后端返回 0 段；无语音源应显式 "
                               "status=no_speech，不能冒充转写完成")
        artifact = build_artifact(result, duration_s=duration, lang=lang)
        if method:
            artifact["method"] = method
        artifacts.write(ARTIFACT, artifact)
        return artifact

    return store.run_stage(STAGE_NAME, key, _build, version=STAGE_VERSION,
                           gate=quality_checks)


__all__ = ["ARTIFACT", "STAGE_NAME", "STAGE_VERSION", "build_artifact",
           "quality_checks", "run_asr"]
