"""深推理端口的真实适配器（012 T047）。

把既有能力接到控制器协议上，不复制业务逻辑：

- `SegmentIndexAdapter` → `segment_repo` + `search_tools`（分层索引与检索）；
- `LLMVisionAdapter` → `media.frames` + `LLMClient`（抽帧、落盘、视觉观察）；
- `EvidenceMemoryAdapter` → `evidence.memory`（工作/情景/语义/负记忆）。

凭证只在这里以网关对象形式存在；对象不落 repr、不写日志。
"""

from __future__ import annotations

import base64
from pathlib import Path
from typing import Any

from ...config import RunConfig
from ...evidence import memory as memory_mod
from ...llm.client import LLMClient
from ...media import frames as frames_mod
from ...retrieval import segment_repo
from ...platform.db import Database
from .ports import FramePayload, VisionResult


class SegmentIndexAdapter:
    """分层索引与检索的只读适配器。"""

    def __init__(self, db: Database, *, tenant_id: str, user_id: str, settings) -> None:
        self.db = db
        self.tenant_id = tenant_id
        self.user_id = user_id
        self.settings = settings

    def index_status(self, *, video_id: str) -> dict:
        return segment_repo.index_status(
            self.db, self.tenant_id, self.user_id, video_id)

    def segments(self, *, video_id: str, start_s: float = 0.0,
                 end_s: float | None = None, level: str = "",
                 limit: int = 200) -> list[dict]:
        return segment_repo.list_segments(
            self.db, self.tenant_id, self.user_id, video_id,
            start_s=start_s, end_s=end_s, level=level, limit=limit)

    def search(self, *, video_id: str, query: str, top_k: int = 10,
               time_range: dict | None = None) -> list[dict]:
        from ..search_tools import search

        result = search(
            self.db, self.settings, tenant_id=self.tenant_id, user_id=self.user_id,
            lang="zh", query=query, modality="text", video_ids=[video_id],
            time_range=time_range, top_k=top_k)
        if result.get("status") not in ("ok", "degraded"):
            # 检索不可用不能阻断定位：返回空列表，控制器的分段/变化分仍然有效。
            return []
        return list(result.get("hits") or [])


class LLMVisionAdapter:
    """抽帧 + 视觉观察；每次调用最多 6 帧，失败如实返回错误码。"""

    def __init__(self, *, resolved, settings, video: dict, run_id: str,
                 video_path: Path | None = None) -> None:
        self.resolved = resolved
        self.settings = settings
        self.video = video
        self.run_id = run_id
        self.video_path = video_path
        self.model = str(getattr(resolved, "fast_model", "")
                         or getattr(resolved, "strong_model", "") or "")

    def _client(self) -> LLMClient:
        from ...llm.credentials import Gateway

        return LLMClient(
            Gateway(base_url=self.resolved.base_url, api_key=self.resolved.api_key,
                    source=self.resolved.source),
            RunConfig(lang="zh", timeout_s=60.0, max_retries=0,
                      fast_model=self.model, strong_model=self.model),
        )

    def extract(self, *, video_id: str, t_start: float, t_end: float,
                max_frames: int) -> list[FramePayload]:
        if self.video_path is None or not Path(self.video_path).is_file():
            raise ValueError("media_missing")
        duration = max(0.5, float(t_end) - float(t_start))
        extracted = frames_mod.extract(
            Path(self.video_path), float(t_start), duration, fps=1.0, width=640,
            dedup=True, max_frames=max(1, min(int(max_frames), 12)),
            triple_only=False)
        out_dir = Path(self.settings.var_dir) / "agent_runs" / self.run_id / "frames"
        out_dir.mkdir(parents=True, exist_ok=True)
        payloads: list[FramePayload] = []
        for index, b64 in enumerate(extracted.b64_jpegs):
            offset = float(extracted.timestamps[index]
                           if index < len(extracted.timestamps) else 0.0)
            t = float(t_start) + offset
            target = out_dir / f"reason_{index:02d}_{t:.2f}s.jpg"
            try:
                target.write_bytes(base64.b64decode(b64))
            except Exception:  # noqa: BLE001 - 写盘失败不阻断观察
                target = None  # type: ignore[assignment]
            payloads.append(FramePayload(
                t_s=t, path=str(target) if target else "", data_b64=b64))
        return payloads

    def observe(self, *, frames: list[FramePayload], question: str,
                system_note: str = "") -> VisionResult:
        if not frames:
            return VisionResult(ok=False, error="evidence_insufficient")
        prompt = question
        if system_note:
            prompt += "\n" + system_note
        try:
            result = self._client().call_vision(
                [frame.data_b64 for frame in frames], prompt,
                model=self.model, max_tokens=1600, timeout=60.0)
        except Exception as exc:  # noqa: BLE001 - 网络/解析失败必须带原因
            return VisionResult(ok=False, error=type(exc).__name__)
        return VisionResult(
            ok=bool(result.ok), text=str(result.text or ""),
            input_tokens=int(result.input_tokens or 0),
            output_tokens=int(result.output_tokens or 0),
            truncated=bool(result.truncated),
            error=str(result.error or ""))


class EvidenceMemoryAdapter:
    """记忆读写；所有查询带 tenant+user。"""

    def __init__(self, db: Database, *, tenant_id: str, user_id: str) -> None:
        self.db = db
        self.tenant_id = tenant_id
        self.user_id = user_id

    def recall(self, *, video_id: str, question: str,
               time_range: dict | None = None, limit: int = 20) -> list[dict]:
        return memory_mod.recall(
            self.db, self.tenant_id, self.user_id, video_id=video_id,
            question=question, time_range=time_range, limit=limit)

    def record(self, records: list[dict]) -> None:
        for record in records:
            kind = str(record.get("kind") or "")
            if kind == "negative":
                memory_mod.write_negative(self.db, record)
            elif kind in ("working", "semantic"):
                memory_mod.write_summary(self.db, record)

    def negative_findings(self, *, video_id: str, subject: str = "",
                          time_range: dict | None = None,
                          limit: int = 20) -> list[dict]:
        return memory_mod.list_negative_findings(
            self.db, self.tenant_id, self.user_id, video_id=video_id,
            subject=subject, limit=limit)


def video_path_for(settings, video: dict) -> Path | None:
    rel = str(video.get("rel_path") or "")
    if not rel:
        return None
    path = Path(settings.var_dir) / rel
    return path if path.is_file() else None


def build_ports(db: Database, settings, *, tenant_id: str, user_id: str,
                video: dict, run_id: str, resolved) -> tuple[Any, Any, Any, Any]:
    """一次构建四个端口；没有视觉能力时返回 `vision_unavailable` 适配器。"""
    from .interpreter import build_interpreter

    index = SegmentIndexAdapter(
        db, tenant_id=tenant_id, user_id=user_id, settings=settings)
    memory = EvidenceMemoryAdapter(db, tenant_id=tenant_id, user_id=user_id)
    vision: Any
    if (resolved is not None and getattr(resolved, "vision", False)
            and getattr(resolved, "vision_ok", False)
            and getattr(resolved, "base_url", "") and getattr(resolved, "api_key", "")):
        vision = LLMVisionAdapter(
            resolved=resolved, settings=settings, video=video, run_id=run_id,
            video_path=video_path_for(settings, video))
    else:
        from .ports import NullVision

        vision = NullVision()
    interpreter = build_interpreter(resolved, lang="zh")
    return index, vision, memory, interpreter
