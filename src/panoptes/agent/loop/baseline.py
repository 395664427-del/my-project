"""参照基线（033 P6 · T074/T075/T076 · FR-065..068）。

**只做差异提示，不做"异常"判定**：统计偏离只能写成"与基线相比 X 高/低 Y"，
不得写"异常/违章/事故"。基线可比性有四个口径：同机位、同场景、同时段、同密度；
缺任一或样本不足，回答只能是"无法建立可比基线"，并给出缺什么。

本模块是纯函数层：不检索、不测量、不调模型；调用方把已算好的当前值与基线样本传进来。
"""

from __future__ import annotations

from typing import Any, Iterable, Mapping

SCOPE_FIELDS = ("camera_id", "scene", "time_band", "density_band")
DEFAULT_MIN_SAMPLES = 30
#: 只允许"差异"措辞；出现这些词就说明结论越界了。
FORBIDDEN_TERMS = ("异常", "违章", "事故", "违法", "abnormal", "violation", "accident")


class BaselineError(ValueError):
    """基线输入非法。"""


def _scope(raw: Any) -> dict[str, str]:
    if not isinstance(raw, Mapping):
        raise BaselineError("scope 必须是对象")
    out: dict[str, str] = {}
    for field in SCOPE_FIELDS:
        value = str(raw.get(field) or "").strip()
        if not value:
            raise BaselineError(f"scope.{field} 不能为空（四口径缺一即不可比）")
        out[field] = value
    return out


def build_baseline(samples: Iterable[Mapping[str, Any]], *, scope: Mapping[str, Any],
                   min_samples: int = DEFAULT_MIN_SAMPLES,
                   applicable_range: str = "") -> dict[str, Any]:
    """基线：样本 + 四口径 + 适用范围；样本不足也保留（用于解释"不够"）。"""
    rows = [dict(item) for item in samples]
    if min_samples < 1:
        raise BaselineError("min_samples 必须 ≥1")
    scoped = _scope(scope)
    status = "ready" if len(rows) >= min_samples else "insufficient"
    return {
        "baseline_id": str(scope.get("baseline_id") or "baseline"),
        "scope": scoped,
        "samples": rows,
        "sample_count": len(rows),
        "min_samples": int(min_samples),
        "status": status,
        "applicable_range": str(applicable_range),
        "note_zh": ("基线可用" if status == "ready"
                    else f"基线样本不足：{len(rows)}/{min_samples}，只能说明样本不够，不能据此判断偏离"),
        "note_en": ("baseline ready" if status == "ready"
                    else f"baseline has {len(rows)}/{min_samples} samples; insufficient to judge deviation"),
    }


def check_comparability(current_scope: Mapping[str, Any],
                        baseline: Mapping[str, Any]) -> dict[str, Any]:
    """四口径逐项比较；返回可比性与不匹配项（不猜、不部分放行）。"""
    base_scope = _scope(baseline.get("scope") or {})
    cur = _scope(current_scope)
    mismatched = [field for field in SCOPE_FIELDS if cur[field] != base_scope[field]]
    if mismatched:
        return {"comparable": False, "reason_code": "scope_mismatch",
                "mismatched": mismatched,
                "reason_zh": "无法建立可比基线：口径不一致（" + "、".join(mismatched) + "）",
                "reason_en": "no comparable baseline: scope mismatch (" + ", ".join(mismatched) + ")"}
    if baseline.get("status") != "ready":
        return {"comparable": False, "reason_code": "baseline_insufficient",
                "mismatched": [],
                "reason_zh": "无法建立可比基线：样本数不足（" +
                             str(baseline.get("sample_count") or 0) + "/" +
                             str(baseline.get("min_samples") or DEFAULT_MIN_SAMPLES) + "）",
                "reason_en": "no comparable baseline: insufficient samples"}
    return {"comparable": True, "reason_code": "", "mismatched": [],
            "reason_zh": "", "reason_en": ""}


def _mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def difference_hints(current: Mapping[str, Any], baseline: Mapping[str, Any], *,
                     metrics: Iterable[str] = ("count", "dwell_s", "speed"),
                     z_warn: float = 2.0) -> dict[str, Any]:
    """当前值 vs 基线：只出差异提示；不可比就明说无法建立基线。"""
    check = check_comparability({
        "camera_id": current.get("camera_id"), "scene": current.get("scene"),
        "time_band": current.get("time_band"), "density_band": current.get("density_band"),
    }, baseline)
    if not check["comparable"]:
        return {
            "status": check["reason_code"], "comparable": False,
            "differences": [], "wording_zh": check["reason_zh"],
            "wording_en": check["reason_en"],
            "scope_check": check, "scope": baseline.get("scope"),
            "sample_count": baseline.get("sample_count"),
        }
    samples = list(baseline.get("samples") or [])
    differences: list[dict[str, Any]] = []
    for metric in metrics:
        values = [float(row[metric]) for row in samples
                  if isinstance(row.get(metric), (int, float))]
        if not values:
            continue
        current_value = current.get(metric)
        if not isinstance(current_value, (int, float)):
            continue
        mean = _mean(values)
        var = _mean([(value - mean) ** 2 for value in values]) if mean is not None else None
        sd = var ** 0.5 if var is not None else None
        z = 0.0 if not sd else (float(current_value) - mean) / sd
        if abs(z) >= z_warn:
            direction = "higher" if z > 0 else "lower"
            differences.append({
                "metric": metric,
                "current": float(current_value),
                "baseline_mean": round(float(mean), 6),
                "baseline_sd": round(float(sd or 0.0), 6),
                "z": round(z, 3),
                "direction": direction,
                "note_zh": f"{metric} 与基线相比{'偏高' if z > 0 else '偏低'}（z={z:.2f}）；这是差异提示，不是定性结论",
                "note_en": f"{metric} is {direction} than the baseline (z={z:.2f}); "
                           f"this is a difference hint, not a finding",
            })
    return {
        "status": "ok", "comparable": True, "differences": differences,
        "wording_zh": "差异提示：" + (
            "；".join(item["note_zh"] for item in differences) if differences
            else "当前值与基线相比没有超过阈值的差异（仍不等于“正常”或“无问题”）"),
        "wording_en": "difference hints: " + (
            "; ".join(item["note_en"] for item in differences) if differences
            else "no metric beyond threshold versus baseline (still not a claim of 'normal')"),
        "scope_check": check, "scope": baseline.get("scope"),
        "sample_count": baseline.get("sample_count"),
    }


def compare_flow(current: Mapping[str, Any], baseline: Mapping[str, Any], *,
                 retrieve: Any, measure: Any, focus: Any,
                 metrics: Iterable[str] = ("count", "dwell_s", "speed")) -> dict[str, Any]:
    """T075 流程：检索 → 口径校验 → 测量 → 细看取证据。

    口径不可比或样本不足时**不进入测量/细看**（不让后续步骤凭空造"差异"），
    直接返回"无法建立可比基线"并保留已执行的检索步骤。调用方负责提供纯函数式
    `retrieve(current)->候选`、`measure(candidate)->{metric:value}`、
    `focus(candidate,hints)->证据引用`。
    """
    steps: list[dict[str, Any]] = []
    candidates = list(retrieve(dict(current)) or [])
    steps.append({"op": "retrieve", "ok": True, "count": len(candidates)})
    check = check_comparability({
        "camera_id": current.get("camera_id"), "scene": current.get("scene"),
        "time_band": current.get("time_band"), "density_band": current.get("density_band"),
    }, baseline)
    steps.append({"op": "scope_check", "ok": check["comparable"],
                  "reason_code": check["reason_code"]})
    if not check["comparable"]:
        return {"status": check["reason_code"], "comparable": False,
                "hints": None, "steps": steps, "evidence": [],
                "wording_zh": check["reason_zh"], "wording_en": check["reason_en"]}
    if not candidates:
        return {"status": "no_candidate", "comparable": True, "hints": None,
                "steps": steps, "evidence": [],
                "wording_zh": "无法建立可比差异：检索没有候选时刻",
                "wording_en": "no comparable difference: retrieval returned no candidates"}
    candidate = candidates[0]
    measured = dict(measure(candidate) or {})
    steps.append({"op": "measure", "ok": True, "metrics": sorted(measured)})
    values = {**dict(current), **measured}
    hints = difference_hints(values, baseline, metrics=metrics)
    steps.append({"op": "difference_hints", "ok": hints.get("comparable") is True,
                  "differences": len(hints.get("differences") or [])})
    evidence = list(focus(candidate, hints) or [])
    steps.append({"op": "focus", "ok": True, "count": len(evidence)})
    return {"status": hints.get("status"), "comparable": True,
            "hints": hints, "steps": steps, "evidence": evidence,
            "wording_zh": hints.get("wording_zh", ""),
            "wording_en": hints.get("wording_en", "")}


def assert_hint_only(text: str) -> None:
    """发布门禁：差异提示文本不得包含"异常/违章/事故"等越界词。"""
    low = str(text or "").lower()
    hits = [term for term in FORBIDDEN_TERMS if term.lower() in low]
    if hits:
        raise BaselineError("差异提示不得写异常/违章/事故等定性词：" + ",".join(hits))


__all__ = ["DEFAULT_MIN_SAMPLES", "FORBIDDEN_TERMS", "BaselineError",
           "assert_hint_only", "build_baseline", "check_comparability",
           "difference_hints"]
