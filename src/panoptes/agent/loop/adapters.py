"""真实端口实现（032 · Phase C）。

把内核的五个端口接到既有能力上。**每个端口都只做适配，不复制实现**：

| 端口 | 接到哪 |
|---|---|
| catalog | `retrieval/segment_repo` 的分段索引（降级版目录） |
| skim | `reasoning/locate` 的打分器（候选窗口） |
| scan / focus | `agent/eyes` 的取样（真实解码） |
| measure | `agent/tools/measure.py`（唯一口径 `gap_scan.v1`）+ 本机检测器 |
| track | `agent/tools/track.py`（复用 `perception/mot`）+ 本机检测器 |
| read_text | `VisionDescriber`（视觉档案，VLM 读字）→ `agent/tools/read_text.py` |
| review / search_speech | 仍未接入 → 如实返回 `unavailable` |

**运行时依赖必须说清**（T113）：measure/track 需要检测权weights + 可解码帧；
read_text 需要视觉档案。缺任一项就返回 `unavailable` 并在 `degraded` 里给原因，
绝不拿空结果冒充"没有"。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .ports import PortResult
from ..tools import catalog as catalog_tool
from ..tools import focus as focus_tool
from ..tools import scan as scan_tool
from ..tools import skim as skim_tool


class _PortUnavailable(RuntimeError):
    """取帧/检测等运行时依赖缺失；由端口方法翻成 `PortResult.unavailable`。"""

    def __init__(self, code: str, zh: str, en: str) -> None:
        super().__init__(code)
        self.code = str(code)
        self.zh = str(zh)
        self.en = str(en)


def _best_box(detections: list[Any], label: str):
    """同标签里取置信度最高的框（xywh）；没有返回 None。"""
    best = None
    for item in detections or []:
        if str(getattr(item, "label", "")) != label:
            continue
        if best is None or float(getattr(item, "confidence", 0.0) or 0.0) > \
                float(getattr(best, "confidence", 0.0) or 0.0):
            best = item
    if best is None:
        return None
    try:
        return tuple(float(value) for value in best.bbox)
    except (TypeError, ValueError):
        return None


class RealPorts:
    """能真的取证的端口集合。缺哪一项就如实降级，不假装。"""

    def __init__(self, *, path: str | Path | None = None, db: Any = None,
                 tenant_id: str = "", user_id: str = "", video_id: str = "",
                 index: Any = None, lang: str = "zh", describer: Any = None,
                 question: str = "", settings: Any = None) -> None:
        self.path = path
        self.db = db
        self.tenant_id = tenant_id
        self.user_id = user_id
        self.video_id = video_id
        self.index = index
        self.lang = lang
        self.describer = describer
        self.question = question
        self.settings = settings
        self._detector_cache: Any = None

    # -- 目录 -------------------------------------------------------------
    def catalog(self, *, span: dict[str, float], lang: str = "zh") -> PortResult:
        return catalog_tool.build(self.db, tenant_id=self.tenant_id, user_id=self.user_id,
                                  video_id=self.video_id, span=span, lang=lang or self.lang)

    # -- 候选检索 ---------------------------------------------------------
    def skim(self, *, span: dict[str, float], cue: str, max_candidates: int = 5,
             lang: str = "zh") -> PortResult:
        duration = max(float(span.get("t_end") or 0.0), 0.0)
        return skim_tool.build(self.index, video_id=self.video_id, duration_s=duration,
                               span=span, cue=cue, max_candidates=max_candidates,
                               lang=lang or self.lang)

    # -- 像素取样 ---------------------------------------------------------
    def scan(self, *, span: dict[str, float], frames: int, fps: float,
             lang: str = "zh") -> PortResult:
        return scan_tool.build(self.path, span=span, frames=frames, fps=fps,
                               lang=lang or self.lang, describer=self.describer,
                               question=self.question)

    def focus(self, *, span: dict[str, float], frames: int, fps: float,
              roi: dict[str, float] | None, question: str, lang: str = "zh") -> PortResult:
        return focus_tool.build(self.path, span=span, frames=frames, fps=fps, roi=roi,
                                question=question or self.question,
                                lang=lang or self.lang, describer=self.describer)

    # -- 窗口数据（T113：measure / track / read_text 的运行时半边） ----------
    def _window_raw(self, span: dict[str, float], *, fps: float = 2.0,
                    width: int = 640, max_frames: int = 12):
        """抽帧（复用 media.frames 的缓存）；失败抛 `_PortUnavailable`。"""
        from ...media import frames as frames_mod

        t_start = float(span.get("t_start") or 0.0)
        t_end = float(span.get("t_end") or 0.0)
        if self.path is None:
            raise _PortUnavailable("media_missing", "视频文件不可读，无法取帧",
                                   "the video file is not readable; no frames")
        if t_end - t_start <= 0:
            raise _PortUnavailable("empty_span", "窗口为空，无法取帧",
                                   "empty span; no frames to read")
        return frames_mod.extract(self.path, t_start, max(0.05, t_end - t_start),
                                  fps=fps, width=width, dedup=False,
                                  max_frames=max_frames)

    def _window_frames(self, span: dict[str, float], *, fps: float = 2.0,
                       width: int = 640, max_frames: int = 12):
        """返回 `(frames_bgr, timestamps, effective_fps)`；不猜、不补帧。"""
        import base64

        import cv2
        import numpy as np

        got = self._window_raw(span, fps=fps, width=width, max_frames=max_frames)
        images: list = []
        for payload in list(getattr(got, "b64_jpegs", []) or []):
            raw = np.frombuffer(base64.b64decode(payload), dtype=np.uint8)
            image = cv2.imdecode(raw, cv2.IMREAD_COLOR)
            if image is not None:
                images.append(image)
        if not images:
            raise _PortUnavailable("frames_unavailable",
                                   "取到帧但解码失败，本轮没有画面证据",
                                   "frames were extracted but none decoded")
        t_start = float(span.get("t_start") or 0.0)
        times = [t_start + float(ts) for ts in list(getattr(got, "timestamps", []) or [])]
        if len(times) != len(images):
            times = [t_start + i / float(fps) for i in range(len(images))]
        duration = max(0.05, float(span.get("t_end") or 0.0) - t_start)
        effective_fps = round(len(images) / duration, 6) if duration > 0 else float(fps)
        return images, times, effective_fps

    def _detector(self):
        """本机检测器（权重缺失/加载失败 → `_PortUnavailable`），进程内缓存。"""
        if self._detector_cache is not None:
            return self._detector_cache
        import os

        from ...perception.detector import YoloXRoadUserDetector
        from ...smallmodel.detector import resolve_model_path

        raw = os.environ.get("PANOPTES_LOOP_DETECTOR", "var/models/yolox_s.onnx")
        path = resolve_model_path(raw)
        if not path.exists():
            raise _PortUnavailable("detector_missing", f"检测权重不存在：{path}",
                                   f"detector weights missing: {path}")
        detector = YoloXRoadUserDetector(str(path), conf_threshold=0.15,
                                         nms_threshold=0.45)
        if not detector.available:
            notes = "; ".join(getattr(detector, "notes", []) or []) or "load failed"
            raise _PortUnavailable("detector_unavailable", f"检测器不可用：{notes}",
                                   f"detector unavailable: {notes}")
        self._detector_cache = detector
        return detector

    def _window_detections(self, span: dict[str, float], *, fps: float = 2.0,
                           classes: list[str] | None = None, max_frames: int = 12):
        images, times, effective_fps = self._window_frames(
            span, fps=fps, max_frames=max_frames)
        detector = self._detector()
        wanted = {str(item) for item in (classes or []) if str(item)}
        per_frame = []
        for index, (image, t_s) in enumerate(zip(images, times)):
            found = detector.detect(image, t_s=t_s, frame_index=index) or []
            if wanted:
                found = [d for d in found if str(getattr(d, "label", "")) in wanted]
            per_frame.append(found)
        return images, times, per_frame, effective_fps

    def _unavailable(self, code: str, zh: str, en: str, *,
                     source_kind: str = "measure") -> PortResult:
        return PortResult.unavailable(code, zh=zh, en=en, lang=self.lang,
                                      source_kind=source_kind)

    def _todo(self, name: str, zh: str, en: str, *,
              source_kind: str = "measure") -> PortResult:
        """仍未接线的原语（search_speech / review）：如实说明不可用。"""
        return self._unavailable(name, zh, en, source_kind=source_kind)

    def track(self, *, span: dict[str, float], entity_id: str = "",
              classes: list[str] | None = None, lang: str = "zh") -> PortResult:
        """窗口内建轨；没有实体登记表时拒绝按 entity_id 猜，改用 classes。"""
        if str(entity_id or "").strip():
            return self._unavailable(
                "entity_registry_missing",
                "本轮没有实体登记表，无法用 entity_id 解析轨迹；请改用 classes 过滤",
                "no entity registry in this round; pass classes instead of entity_id",
                source_kind="track")
        wanted = [str(item) for item in (classes or []) if str(item)]
        try:
            images, _times, detections, effective_fps = self._window_detections(
                span, fps=2.0, classes=wanted or None)
        except _PortUnavailable as exc:
            return self._unavailable(exc.code, exc.zh, exc.en, source_kind="track")
        from ..tools import track as track_tool

        result = track_tool.track_window(
            images, span=span, detections=detections, fps=effective_fps,
            classes=wanted or None)
        if not result.get("available"):
            return self._unavailable(
                str(result.get("reason_code") or "track_unavailable"),
                str(result.get("reason") or "跟踪不可用"),
                str(result.get("reason_en") or "tracking unavailable"),
                source_kind="track")
        tracks = result.get("tracks") or []
        breaks = [item for track in tracks for item in (track.get("breaks") or [])]
        summary_zh = f"跟踪到 {len(tracks)} 条轨迹，断档 {len(breaks)} 处（{len(images)} 帧）"
        summary_en = (f"tracked {len(tracks)} tracks with {len(breaks)} breaks "
                      f"across {len(images)} frames")
        return PortResult(
            ok=True,
            summary=summary_zh if not str(lang).lower().startswith("en") else summary_en,
            fields={
                "tracks": tracks,
                "breaks": breaks,
                "merge_suggestions": result.get("merge_suggestions") or [],
                "merge_rejected": result.get("merge_rejected") or [],
                "scene_cuts": result.get("scene_cuts") or [],
                "method": result.get("method"),
                "fps": effective_fps,
                "frames": len(images),
            },
            frames=len(images),
            cost={"frames": len(images), "wall_ms": 0.0},
            source_kind="track", source_ref="track_window", lang=self.lang)

    def measure(self, *, span: dict[str, float], metric: str = "gap",
                entities: list[str] | None = None, lang: str = "zh") -> PortResult:
        """两个目标标签之间的量值；口径唯一走 `tools/measure.measure_window`。"""
        labels = [str(item) for item in (entities or []) if str(item)]
        if len(labels) != 2:
            return self._unavailable(
                "entities_required",
                "测量需要恰好两个目标标签（如 [\"person\", \"car\"]）；当前不足两个",
                "measure needs exactly two target labels (e.g. [\"person\", \"car\"])",
                source_kind="measure")
        import time as _time

        started = _time.time()
        try:
            images, times, detections, effective_fps = self._window_detections(
                span, fps=2.0, classes=labels)
        except _PortUnavailable as exc:
            return self._unavailable(exc.code, exc.zh, exc.en, source_kind="measure")
        from ..tools import measure as measure_tool

        result = measure_tool.measure_window(
            images,
            boxes_a=[_best_box(item, labels[0]) for item in detections],
            boxes_b=[_best_box(item, labels[1]) for item in detections],
            span=span, metric=metric, fps=effective_fps, timestamps=times,
            entities=labels, cross_check=True)
        delta = measure_tool.coverage_delta(result, span=span, metric=metric)
        fields = {key: result.get(key) for key in (
            "value", "unit", "method", "validity", "reason", "reason_code",
            "reason_en", "metric", "density", "zero_kind", "cross_check")}
        wall_ms = round((_time.time() - started) * 1000.0, 1)
        if result.get("validity") != "valid":
            return PortResult(
                ok=False,
                degraded={"reason_code": str(result.get("reason_code") or "invalid_measurement"),
                          "message_zh": str(result.get("reason") or "测量无效"),
                          "message_en": str(result.get("reason_en") or "measurement invalid")},
                fields=fields, frames=len(images),
                cost={"frames": len(images), "wall_ms": wall_ms, "cpu_s": 0.0},
                coverage_delta=delta, source_kind="measure",
                source_ref=str(result.get("method") or ""), lang=self.lang)
        value, unit = result.get("value"), result.get("unit")
        summary_zh = f"测量 {metric}={value}{unit}（{len(images)} 帧，密度 {effective_fps:.1f}fps）"
        summary_en = (f"measured {metric}={value}{unit} "
                      f"({len(images)} frames @ {effective_fps:.1f} fps)")
        return PortResult(
            ok=True,
            summary=summary_zh if not str(lang).lower().startswith("en") else summary_en,
            fields=fields, frames=len(images),
            cost={"frames": len(images), "wall_ms": wall_ms, "cpu_s": 0.0},
            coverage_delta=delta, source_kind="measure",
            source_ref=str(result.get("method") or ""), lang=self.lang)

    def read_text(self, *, span: dict[str, float], frames: list[int] | None = None,
                  roi: dict[str, float] | None = None, lang: str = "zh") -> PortResult:
        """VLM 读字（与既有 `read_frame_text` 同口径）；无视觉档案即不可用。"""
        describer = self.describer
        if describer is None or not bool(getattr(describer, "available", False)):
            return self._unavailable(
                "vision_unavailable",
                "没有视觉档案，无法读字（这不等于画面没有文字）",
                "no vision profile; OCR is unavailable (this is not a negative finding)",
                source_kind="ocr")
        import base64

        try:
            got = self._window_raw(span, fps=1.0, width=1280, max_frames=2)
        except _PortUnavailable as exc:
            return self._unavailable(exc.code, exc.zh, exc.en, source_kind="ocr")
        payloads = list(getattr(got, "b64_jpegs", []) or [])
        if not payloads:
            return self._unavailable("frames_unavailable", "读字没有取到帧",
                                     "no frames available for OCR", source_kind="ocr")
        prompt_zh = ("只做读字：逐条读出画面中可读的文字（招牌、车牌、时间戳、字幕、编号）。"
                     "看不清就写「看不清」。不要描述人物，不要推断画面外内容。")
        prompt_en = ("OCR only: list every legible string in the frame (signs, plates, "
                     "timestamps, subtitles, IDs). If unreadable, say 'unreadable'. "
                     "Do not describe people or infer content outside the frame.")
        question = prompt_en if str(lang).lower().startswith("en") else prompt_zh

        def _ocr(_window: dict[str, float]):
            reading = describer.describe(payloads, question=question, span=span)
            if not bool(getattr(reading, "ok", False)):
                return {"ok": False,
                        "error": str(getattr(reading, "error", "") or "ocr_failed")}
            return {"ok": True, "text": str(getattr(reading, "text", "") or ""),
                    "confidence": None}

        from ..tools import read_text as read_text_tool

        window = {"t_start": float(span.get("t_start") or 0.0),
                  "t_end": float(span.get("t_end") or 0.0)}
        batch = read_text_tool.read_text_batch([window], ocr_fn=_ocr)
        item = (batch.get("results") or [{}])[0]
        readability = str(item.get("readability") or "unavailable")
        text = str(item.get("text") or "")
        if readability == "unavailable":
            return self._unavailable(
                str(item.get("reason_code") or "ocr_failed"),
                str(item.get("reason") or "读字失败"),
                str(item.get("reason_en") or "OCR failed"),
                source_kind="ocr")
        duration = max(0.001, window["t_end"] - window["t_start"])
        delta = {"sampled": [{
            "t_start": window["t_start"], "t_end": window["t_end"],
            "density": {"frames": len(payloads), "span_s": round(duration, 6),
                        "fps": round(len(payloads) / duration, 6)},
            "tool": "read_text"}]}
        return PortResult(
            ok=True,
            summary=(f"读出文字：{text[:80]}" if text and not str(lang).lower().startswith("en")
                     else (f"text read: {text[:80]}" if text else "no legible text")),
            quotes=[text] if text else [],
            fields={"text": text, "confidence": item.get("confidence"),
                    "readability": readability,
                    "reason_code": item.get("reason_code"),
                    "frames": len(payloads), "roi": roi},
            frames=len(payloads), cost={"frames": len(payloads), "wall_ms": 0.0},
            coverage_delta=delta, source_kind="ocr",
            source_ref="read_text_batch", lang=self.lang)

    def search_speech(self, *, span: dict[str, float], query: str = "", max_hits: int = 5,
                      lang: str = "zh") -> PortResult:
        """可插拔语音检索（T038）；无后端时明确不可用，不用空结果冒充“没有”。"""
        from . import speech as speech_mod

        backend, why = speech_mod.load_backend()
        if backend is None:
            return self._unavailable(
                "speech_backend_missing",
                f"未配置语音后端（{why}）；这不等于没有相关语音",
                f"no speech backend configured ({why}); this is not a negative finding",
                source_kind="speech")
        try:
            result = backend(path=self.path, span=dict(span), query=query,
                             max_hits=max_hits)
        except Exception as exc:  # noqa: BLE001 - 后端失败要记账，不打断勘查
            return self._unavailable(
                "speech_backend_failed",
                f"语音后端执行失败：{type(exc).__name__}",
                f"speech backend failed: {type(exc).__name__}", source_kind="speech")
        if isinstance(result, dict):
            hits = list(result.get("hits") or [])
            method = str(result.get("method") or "speech_backend")
            coverage = str(result.get("coverage") or "audio_index_only")
        else:
            hits, method, coverage = list(result or []), "speech_backend", "audio_index_only"
        zh = (f"语音检索命中 {len(hits)} 条（覆盖：{coverage}）"
              if hits else f"语音检索 0 命中（仅覆盖：{coverage}；不等于没有相关语音）")
        en = (f"{len(hits)} speech hits (coverage: {coverage})"
              if hits else f"0 speech hits (coverage: {coverage}; not evidence of absence)")
        return PortResult(
            ok=True, summary=en if str(lang).lower().startswith("en") else zh,
            fields={"hits": hits, "method": method, "coverage": coverage,
                    "query": query, "max_hits": int(max_hits)},
            source_kind="speech", source_ref=method, lang=self.lang)

    def revisit(self, *, span: dict[str, float], note: str = "",
                previous_observation_id: str = "", lang: str = "zh") -> PortResult:
        return self.scan(span=span, frames=8, fps=0.0, lang=lang)

    def ascend(self, *, from_span: dict[str, float], parent_span: dict[str, float],
               reason_code: str = "", lang: str = "zh") -> PortResult:
        # 回粗本身不产生证据：它只是把可选空间放大，并把父窗口标成"已索引"。
        return PortResult(
            ok=True, lang=self.lang, source_kind="catalog", source_ref="ascend",
            summary=("回到父窗口重新选路（不新增证据，只扩大可选空间）"
                     if lang != "en" else "Ascended to the parent span (no new evidence)"),
            fields={"from": [float(from_span.get("t_start") or 0.0),
                             float(from_span.get("t_end") or 0.0)],
                    "parent": [float(parent_span.get("t_start") or 0.0),
                               float(parent_span.get("t_end") or 0.0)],
                    "reason_code": reason_code, "interpreted": False},
            coverage_delta={},
        )

    def review(self, *, finding_id: str = "", evidence_ids: list[str] | None = None,
               question: str = "", lang: str = "zh") -> PortResult:
        return self._todo("review", "复核员角色尚未接入模型（Phase D）；当前只能自检",
                          "the verifier role is not wired to a model yet (Phase D)",
                          source_kind="vision")


__all__ = ["RealPorts"]
