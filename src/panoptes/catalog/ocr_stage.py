"""OCR stage（033 T030）：对抽样帧做批量读字，单帧失败不丢整批。

口径与 `agent/tools/read_text` 一致：文本、时间、可读性（readable/blurry/unavailable）；
单窗失败只记该窗，整批仍可继续；**没读到的窗口必须计入 failed**，不得当"没有文字"。

质量门：
- 抽样覆盖：实际处理帧数必须等于按 fps 与时长算出的期望帧数（不全就 failed）；
- 失败比例：单帧失败 ≤30%；超过说明 OCR 后端整体不稳；
- 置信度：只有后端给出 confidence 时才检查中位数，VLM 读字无置信度时显式跳过
  （`value=None` 的检查项不能用来"通过"）。
"""

from __future__ import annotations

from typing import Any, Callable

from . import quality as quality_mod
from .artifacts import ArtifactStore
from .stages import stage_key
from .store import CatalogStore

STAGE_NAME = "ocr"
STAGE_VERSION = "1"
ARTIFACT = "ocr"
MAX_FAILED_RATIO = 0.3


def _expected_frames(profile: Any, fps: float) -> int:
    duration = float(getattr(profile, "duration_s", 0.0) or 0.0)
    return max(1, int(round(duration * float(fps))))


def build_artifact(results: list[dict[str, Any]], *, fps: float, duration_s: float,
                   expected: int, backend: str = "vlm") -> dict[str, Any]:
    items: list[dict[str, Any]] = []
    failed = 0
    for row in results:
        readability = str(row.get("readability") or "unavailable")
        if readability == "unavailable":
            failed += 1
        window = row.get("window") or {}
        items.append({
            "t_start": float(window.get("t_start", window.get("t0")) or 0.0),
            "t_end": float(window.get("t_end", window.get("t1")) or 0.0),
            "text": str(row.get("text") or ""),
            "readability": readability,
            "confidence": row.get("confidence"),
            "reason_code": str(row.get("reason_code") or ""),
        })
    return {
        "method": f"read_text_batch/{backend}",
        "fps": float(fps),
        "duration_s": round(float(duration_s), 6),
        "items": items,
        "count": len(items),
        "text_count": sum(1 for item in items if item["readability"] == "readable"
                          and item["text"]),
        "failed": failed,
        "coverage": {
            "expected_frames": int(expected),
            "processed_frames": len(items),
            "fps": float(fps),
            "failed_ratio": round(failed / len(items), 4) if items else 1.0,
        },
    }


def quality_checks(artifact: dict[str, Any]) -> list[quality_mod.QualityCheck]:
    cov = artifact.get("coverage") or {}
    expected = float(cov.get("expected_frames") or 0)
    processed = float(cov.get("processed_frames") or 0)
    ratio = processed / expected if expected > 0 else 0.0
    failed_ratio = float(cov.get("failed_ratio") or 1.0)
    checks = [
        quality_mod.QualityCheck(
            name="ocr_sampling_coverage", ok=ratio >= 1.0 - 1e-9,
            value=round(ratio, 6), threshold=1.0, unit="ratio",
            note_zh="OCR 必须覆盖全部期望抽样帧；少帧不能算通过",
            note_en="OCR must cover every expected sampled frame; fewer frames is not a pass"),
        quality_mod.QualityCheck(
            name="ocr_failed_ratio", ok=failed_ratio <= MAX_FAILED_RATIO,
            value=round(failed_ratio, 6), threshold=MAX_FAILED_RATIO, unit="ratio",
            note_zh="单帧失败可接受，但超过 30% 说明后端不稳",
            note_en="per-frame failures are fine, but over 30% means the backend is unstable"),
    ]
    confidences = [float(item["confidence"]) for item in artifact.get("items") or []
                   if item.get("confidence") is not None]
    if confidences:
        checks.append(quality_mod.check_ocr_confidence(confidences, 0.5))
    else:
        checks.append(quality_mod.QualityCheck(
            name="ocr_confidence", ok=True, value=None, threshold=None,
            note_zh="后端未给置信度：本项不参与通过判定（不是“置信度达标”）",
            note_en="backend returned no confidence; this check neither passes nor fails it"))
    return checks


def _describer_ocr(describer: Any, payload_by_start: dict[float, str], span: dict[str, float],
                   lang: str) -> Callable[[dict[str, Any]], dict[str, Any]]:
    prompt = ("只做读字：逐条读出画面中可读的文字（招牌、车牌、时间戳、字幕、编号）。"
              "看不清就写「看不清」。不要描述人物，不要推断画面外内容。")
    if str(lang).lower().startswith("en"):
        prompt = ("OCR only: list every legible string in the frame (signs, plates, "
                  "timestamps, subtitles, IDs). If unreadable, say 'unreadable'. "
                  "Do not describe people or infer content outside the frame.")

    def _ocr(window: dict[str, Any]):
        key = round(float(window.get("t_start", window.get("t0")) or 0.0), 6)
        payload = payload_by_start.get(key)
        if payload is None:
            return {"ok": False, "error": "frame_missing"}
        reading = describer.describe([payload], question=prompt, span=span)
        if not bool(getattr(reading, "ok", False)):
            return {"ok": False, "error": str(getattr(reading, "error", "") or "ocr_failed")}
        return {"ok": True, "text": str(getattr(reading, "text", "") or ""),
                "confidence": None}
    return _ocr


def run_ocr(
    store: CatalogStore,
    artifacts: ArtifactStore,
    *,
    path: str,
    content_hash: str = "",
    profile: Any = None,
    fps: float = 1.0,
    lang: str = "zh",
    describer: Any = None,
    frames_fn: Callable[[Any], list[tuple[float, str]]] | None = None,
    ocr_fn: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
    backend: str = "vlm",
) -> Any:
    """执行/跳过 OCR stage；返回 `StageRun`。"""
    if profile is None:
        from ..film import probe as film_probe

        profile = film_probe.probe_film(path)
    duration = float(getattr(profile, "duration_s", 0.0) or 0.0)
    expected = _expected_frames(profile, fps)
    sha = str(content_hash or getattr(profile, "content_hash", "") or "")
    key = stage_key(sha, STAGE_NAME, STAGE_VERSION, params_hash=f"fps={fps}")

    if frames_fn is None:
        if describer is None or not bool(getattr(describer, "available", False)):
            raise RuntimeError("vision_unavailable: 没有视觉档案，OCR stage 不能假装成功")
        from ..media import frames as frames_mod

        got = frames_mod.extract(path, 0.0, duration, fps=fps, width=1280,
                                 dedup=False, max_frames=expected)
        frames = list(zip([float(t) for t in got.timestamps], list(got.b64_jpegs), strict=False))
    else:
        frames = list(frames_fn(profile))
    if not frames:
        raise RuntimeError("no_frames: 抽样帧为空，OCR 不能记 ready")

    from ..agent.tools import read_text as read_text_tool

    windows = [{"t_start": float(t),
                "t_end": min(duration, float(t) + 1.0 / float(fps))}
               for t, _ in frames]
    if ocr_fn is None:
        if describer is None or not bool(getattr(describer, "available", False)):
            raise RuntimeError("vision_unavailable: 没有视觉档案，OCR stage 不能假装成功")
        ocr_fn = _describer_ocr(describer,
                                {round(float(t), 6): payload for t, payload in frames},
                                {"t_start": 0.0, "t_end": duration}, lang)
    batch = read_text_tool.read_text_batch(windows, ocr_fn=ocr_fn)
    results = list(batch.get("results") or [])

    def _build() -> dict[str, Any]:
        artifact = build_artifact(results, fps=fps, duration_s=duration,
                                  expected=expected, backend=backend)
        artifacts.write(ARTIFACT, artifact)
        return artifact

    return store.run_stage(STAGE_NAME, key, _build, version=STAGE_VERSION,
                           gate=quality_checks)


__all__ = ["ARTIFACT", "STAGE_NAME", "STAGE_VERSION", "build_artifact",
           "quality_checks", "run_ocr"]
