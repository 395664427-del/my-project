"""flow_stats 评测（spec 013 US5）：分车型计数误差 / 停车段 F1 / 截图可归属率。

GT v1 形态（纯标签，媒体不入 Git）：
{"version":"flow_stats_gt_v1", "video_sha256":"…", "duration_s":183.8,
 "counts":{"car":12,…}, "stop_segments":[{"class":"car","start_s":10.0,"end_s":40.0},…]}

口径：
- 计数误差 = (pred − gt) / gt，分车型；gt=0 且 pred=0 记 0，gt=0 且 pred>0 记 None（无法归一）；
- 停车段 F1：预测段与 GT 段按**同类**配对（起止均在 ±1s 内视为命中），全片合并池计算；
- 截图可归属率：台账行中有非空且真实存在截图文件的比例（人工复核由评测者另行抽样）。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

SEGMENT_TOL_S = 1.0


class EvalError(ValueError):
    pass


@dataclass
class FlowStatsEval:
    count_errors: dict[str, float | None] = field(default_factory=dict)
    counts: dict[str, dict] = field(default_factory=dict)
    stop_precision: float = 0.0
    stop_recall: float = 0.0
    stop_f1: float = 0.0
    crop_attribution_rate: float | None = None
    notes: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "count_errors": self.count_errors,
            "counts": self.counts,
            "stop_precision": round(self.stop_precision, 3),
            "stop_recall": round(self.stop_recall, 3),
            "stop_f1": round(self.stop_f1, 3),
            "crop_attribution_rate": (None if self.crop_attribution_rate is None
                                      else round(self.crop_attribution_rate, 3)),
            "notes": self.notes,
        }


def load_gt(path: str | Path) -> dict:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if data.get("version") != "flow_stats_gt_v1":
        raise EvalError(f"GT 版本不支持：{data.get('version')}")
    return data


def _match_count(gt_seg: dict, preds: list[dict], used: set[int]) -> int | None:
    for i, p in enumerate(preds):
        if i in used or p.get("class") != gt_seg.get("class"):
            continue
        if (abs(p["start_s"] - gt_seg["start_s"]) <= SEGMENT_TOL_S
                and abs(p["end_s"] - gt_seg["end_s"]) <= SEGMENT_TOL_S):
            used.add(i)
            return i
    return None


def evaluate(rows: list[dict], gt: dict, *, crop_dir: str | Path | None = None) -> FlowStatsEval:
    """对一份台账（as_dict 列表）与 GT 做三指标评测。"""
    out = FlowStatsEval()
    pred_counts: dict[str, int] = {}
    for r in rows:
        pred_counts[r["class"]] = pred_counts.get(r["class"], 0) + 1
    gt_counts = gt.get("counts") or {}
    for cls, gt_n in gt_counts.items():
        pred_n = pred_counts.get(cls, 0)
        err: float | None
        if gt_n == 0:
            err = 0.0 if pred_n == 0 else None
        else:
            err = (pred_n - gt_n) / gt_n
        out.count_errors[cls] = err
        out.counts[cls] = {"gt": gt_n, "pred": pred_n,
                           "error": (None if err is None else round(err, 3))}
    for cls in pred_counts:
        if cls not in gt_counts:
            out.counts[cls] = {"gt": None, "pred": pred_counts[cls], "error": None}
            out.notes.append(f"类 {cls} 在 GT 中未声明（多检 {pred_counts[cls]}）——GT 需补齐")

    gt_segs = gt.get("stop_segments") or []
    pred_segs = [{"class": r["class"], **s} for r in rows for s in r.get("stop_segments", [])]
    used: set[int] = set()
    hits = 0
    for g in gt_segs:
        idx = _match_count(g, pred_segs, used)
        if idx is not None:
            hits += 1
    out.stop_precision = hits / len(pred_segs) if pred_segs else 0.0
    out.stop_recall = hits / len(gt_segs) if gt_segs else 0.0
    out.stop_f1 = (2 * out.stop_precision * out.stop_recall / (out.stop_precision + out.stop_recall)
                   if (out.stop_precision + out.stop_recall) else 0.0)

    if crop_dir is not None:
        have = [r for r in rows if r.get("crop")
                and (Path(crop_dir) / Path(r["crop"]).name).is_file()]
        out.crop_attribution_rate = (len(have) / len(rows)) if rows else None
    return out
