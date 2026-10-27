"""zone_intrusion 评测（spec 014，US5，宪法 Principle VI）。

GT 版本守卫（`zone_intrusion_gt_v1`）+ 三类指标：
- 事件级召回/精确率（±tolerance 区间对齐，一对一贪心配对）；
- 分区域误报数（预测了 GT 没有的区间，按区域归因）；
- 列车裁决正确率（候选区间的 confirmed/rejected 与 GT `trains.present` 一致比例；
  unreviewed 计入分母、按不正确计——SC-006 诚实口径）。
"""

from __future__ import annotations

GT_VERSION = "zone_intrusion_gt_v1"


def load_gt(path) -> dict:
    """读 GT 并守卫版本；格式不对就明确失败（不得静默当空 GT）。"""
    import json

    data = json.loads(Path_(path).read_text(encoding="utf-8"))
    if data.get("version") != GT_VERSION:
        raise ValueError(
            f"GT 版本不支持：{data.get('version')!r}（期望 {GT_VERSION}）")
    for key in ("zones", "intrusions", "trains"):
        if key not in data:
            raise ValueError(f"GT 缺少字段：{key}")
    return data


def Path_(p):
    from pathlib import Path

    return Path(p)


def _overlap(a: tuple[float, float], b: tuple[float, float], tol: float = 1.0) -> bool:
    return a[0] <= b[1] + tol and a[1] >= b[0] - tol


def evaluate(events: list[dict], gt: dict, *, tolerance_s: float = 1.0) -> dict:
    """事件级指标（事件字典需含 zone/t_enter/t_exit/train_state）。

    事件↔GT 区间按 ±tolerance_s 一对一贪心配对（按时间排序）。
    """
    gt_ivs = [(g["zone"], tuple(g["interval_s"])) for g in gt["intrusions"]]
    used = [False] * len(gt_ivs)
    tp, matched_pred = 0, set()
    preds = sorted(range(len(events)), key=lambda i: events[i]["t_enter"])
    for i in preds:
        e = events[i]
        for j, (z, iv) in enumerate(gt_ivs):
            if used[j]:
                continue
            if z == e["zone"] and _overlap((e["t_enter"], e["t_exit"]), iv, tolerance_s):
                used[j] = True
                tp += 1
                matched_pred.add(i)
                break
    fp = len(events) - len(matched_pred)
    fn = len(gt_ivs) - tp
    precision = tp / (tp + fp) if (tp + fp) else None
    recall = tp / (tp + fn) if (tp + fn) else None
    by_zone_fp: dict[str, int] = {}
    for i, e in enumerate(events):
        if i not in matched_pred:
            by_zone_fp[e["zone"]] = by_zone_fp.get(e["zone"], 0) + 1
    return {
        "gt_version": gt["version"],
        "gt_intrusions": len(gt_ivs),
        "predicted_events": len(events),
        "tp": tp, "fp": fp, "fn": fn,
        "precision": round(precision, 4) if precision is not None else None,
        "recall": round(recall, 4) if recall is not None else None,
        "false_positives_by_zone": by_zone_fp,
    }


def evaluate_train_adjudication(intervals: list[dict], gt: dict) -> dict:
    """裁决正确率：每个 GT 列车真值区间与候选区间的裁决态比对。

    对齐：GT 区间与候选区间相交（±1s）即配对；confirmed↔present=True 正确，
    rejected↔present=False 正确；unreviewed 按不正确计（SC-006 诚实口径）。
    """
    total, correct = 0, 0
    details = []
    for g in gt.get("trains", []):
        giv = tuple(g["interval_s"])
        paired = [r for r in intervals
                  if _overlap((r["start"], r["end"]), giv, 1.0)]
        state = paired[0].get("confirmed") if paired else "missing"
        expected = bool(g["present"])
        ok = (state is True and expected) or (state is False and not expected)
        total += 1
        correct += 1 if ok else 0
        details.append({"gt_interval": list(giv), "present": expected,
                        "adjudicated": state, "correct": ok})
    return {"total": total, "correct": correct,
            "accuracy": round(correct / total, 4) if total else None,
            "details": details}


def render_report(result: dict, adjudication: dict, lang: str = "zh") -> str:
    zh = lang == "zh"

    def fmt(v):
        if v is None:
            return "—"
        return f"{v * 100:.1f}%" if isinstance(v, float) else str(v)

    L = ["# " + ("区域闯入监测评测" if zh else "Zone intrusion evaluation"), ""]
    L.append(f"- GT 事件: {result['gt_intrusions']}  "
             + ("预测" if zh else "predicted") + f": {result['predicted_events']}")
    L.append(f"- TP/FP/FN: {result['tp']}/{result['fp']}/{result['fn']}")
    L.append("- " + ("精确率" if zh else "precision") + f": {fmt(result['precision'])}  "
             + ("召回" if zh else "recall") + f": {fmt(result['recall'])}")
    if result["false_positives_by_zone"]:
        L.append("- " + ("分区域误报" if zh else "FP by zone") + f": {result['false_positives_by_zone']}")
    if adjudication.get("total"):
        L.append("- " + ("列车裁决正确率" if zh else "train adjudication accuracy")
                 + f": {fmt(adjudication['accuracy'])} ({adjudication['correct']}/{adjudication['total']})")
        for d in adjudication["details"]:
            mark = "✔" if d["correct"] else "✘"
            L.append(f"  - {mark} GT {d['gt_interval']} present={d['present']} "
                     f"→ {d['adjudicated']}")
    return "\n".join(L) + "\n"
