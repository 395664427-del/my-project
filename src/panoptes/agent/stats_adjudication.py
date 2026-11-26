"""大模型有界裁决（spec 013 US4）：可疑轨迹对 merge/split + 抽样质检。

宪法边界（不可协商）：
- 大模型**只看**小模型挑出的可疑轨迹对证据帧（`perception.stats.suspect_pairs`），
  永不扫描视频、永不生成计数；
- 裁决是带留痕的增量修正（`reviewed_by`/`review_note`，原始轨迹可回溯）；
- 网关不可用/解析失败 → 台账照常产出并标注"未经复核"（FR-013，诚实降级），
  绝不把"未经复核"说成"已复核"。
"""

from __future__ import annotations

import base64
import json
from dataclasses import dataclass, field
from pathlib import Path

from ..i18n import strings as i18n
from ..perception.stats import LedgerRow, StopSegment, TrackInput, suspect_pairs

REVIEWER_TAG = "vlm.adjudication.v1"


@dataclass
class AdjudicationResult:
    merged_pairs: list[tuple[int, int]] = field(default_factory=list)
    rejected_pairs: int = 0
    calls: int = 0
    sample_total: int = 0
    sample_passed: int = 0
    reviewed_by: str = ""
    notes: list[str] = field(default_factory=list)

    @property
    def reviewed(self) -> bool:
        return bool(self.reviewed_by)


def _b64_image(path: str) -> str | None:
    try:
        with open(path, "rb") as f:
            return base64.b64encode(f.read()).decode("ascii")
    except OSError:
        return None


def _parse_verdict(raw: str) -> dict | None:
    """解析模型 JSON；解析失败返回 None（调用方按 split 处理并留痕，绝不猜合并）。"""
    text = (raw or "").strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.startswith("json"):
            text = text[4:]
    try:
        data = json.loads(text)
    except (json.JSONDecodeError, ValueError):
        start, end = text.find("{"), text.rfind("}")
        if start >= 0 and end > start:
            try:
                data = json.loads(text[start:end + 1])
            except (json.JSONDecodeError, ValueError):
                return None
        else:
            return None
    verdict = str(data.get("verdict", "")).lower()
    if verdict not in ("merge", "split", "yes", "no"):
        return None
    return {"verdict": verdict, "reason": str(data.get("reason", ""))[:200]}


def _merge_row(a: LedgerRow, b: LedgerRow, reason: str) -> LedgerRow:
    """把 b 并入 a（a 的编号保留；停车段合并重算；修正留痕）。"""
    a.first_seen_s = min(a.first_seen_s, b.first_seen_s)
    a.last_seen_s = max(a.last_seen_s, b.last_seen_s)
    a.duration_s = a.last_seen_s - a.first_seen_s
    a.detections += b.detections
    segs = sorted(a.stop_segments + b.stop_segments, key=lambda s: s.start_s)
    merged: list[StopSegment] = []
    for s in segs:
        if merged and s.start_s - merged[-1].end_s < 2.0:
            merged[-1].end_s = max(merged[-1].end_s, s.end_s)
            merged[-1].duration_s = merged[-1].end_s - merged[-1].start_s
        else:
            merged.append(s)
    a.stop_segments = [s for s in merged if s.duration_s >= 0.0]
    a.total_stop_s = sum(s.duration_s for s in a.stop_segments)
    a.stopped = bool(a.stop_segments)
    if not a.crop:
        a.crop = b.crop
    if not a.stop_crop:
        a.stop_crop = b.stop_crop
    a.reviewed_by = REVIEWER_TAG
    a.review_note = (a.review_note + " | " if a.review_note else "") + \
        f"merged #{b.vehicle_id}: {reason}"
    return a


def adjudicate(
    rows: list[LedgerRow],
    tracks: list[TrackInput],
    *,
    model_fn=None,
    crop_dir: str | Path | None = None,
    lang: str = "zh",
    max_gap_s: float = 3.0,
    sample_size: int = 20,
) -> AdjudicationResult:
    """对可疑轨迹对做有界裁决；`model_fn` 为 None 时如实返回"未经复核"。

    `model_fn(images_b64: list[str], prompt: str) -> str`——由调用方注入
    （真实网关或测试桩）。每对最多重试一次；解析失败按 split 处理并留痕。
    """
    result = AdjudicationResult()
    pairs = suspect_pairs(tracks, max_gap_s=max_gap_s)
    if model_fn is None:
        result.notes.append(i18n.t("stats.limits.id_fragment", lang)
                             + "；" + ("未做模型复核（网关未启用）"
                                        if lang == "zh" else
                                        "not model-reviewed (gateway disabled)"))
        return result
    result.reviewed_by = REVIEWER_TAG
    by_id = {r.vehicle_id: r for r in rows}
    prompt_pair = (
        "两张截图来自同一段固定机位视频，可能属于同一辆车的两段跟踪轨迹（编号断裂）。"
        "判断是否同一辆车。只输出 JSON：{\"verdict\":\"merge\"|\"split\",\"reason\":\"简短理由\"}"
        if lang == "zh" else
        "Two crops from the same fixed camera may belong to two track fragments of one vehicle. "
        'Output JSON only: {"verdict":"merge"|"split","reason":"short reason"}'
    )
    removed_ids: set[int] = set()
    for id_a, id_b in pairs:
        ra, rb = by_id.get(id_a), by_id.get(id_b)
        if not ra or not rb or id_b in removed_ids or id_a in removed_ids:
            continue
        images = []
        for r in (ra, rb):
            if r.crop and crop_dir:
                b64 = _b64_image(str(Path(crop_dir) / Path(r.crop).name))
                if b64:
                    images.append(b64)
        if len(images) < 2:
            continue
        raw = model_fn(images, prompt_pair)
        result.calls += 1
        verdict = _parse_verdict(raw)
        if verdict is None:
            verdict = {"verdict": "split", "reason": "parse_failed"}
        if verdict["verdict"] == "merge":
            _merge_row(ra, rb, verdict["reason"])
            removed_ids.add(id_b)
            result.merged_pairs.append((id_a, id_b))
        else:
            result.rejected_pairs += 1
    if removed_ids:
        rows[:] = [r for r in rows if r.vehicle_id not in removed_ids]

    # 抽样质检：随机抽有截图的行问"画面主体是一辆车吗"
    import random

    with_crops = [r for r in rows if r.crop and crop_dir]
    sample = random.sample(with_crops, min(sample_size, len(with_crops)))
    prompt_qc = (
        "这张截图的主体是否是单独一辆完整的机动车？只输出 JSON："
        "{\"verdict\":\"yes\"|\"no\",\"reason\":\"简短理由\"}"
        if lang == "zh" else
        'Is the main subject exactly one complete vehicle? Output JSON only: {"verdict":"yes"|"no"}'
    )
    result.sample_total = len(sample)
    for r in sample:
        b64 = _b64_image(str(Path(str(crop_dir)) / Path(r.crop).name))
        if not b64:
            continue
        raw = model_fn([b64], prompt_qc)
        result.calls += 1
        data = _parse_verdict(raw)
        if data and data["verdict"] in ("yes", "merge"):
            result.sample_passed += 1
    return result
