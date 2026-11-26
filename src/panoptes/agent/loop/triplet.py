"""证据三元组（033 T116 / FR-095，宪法 I）。

**问题**：032 的 claim 只有 `evidence[]` 指针——它说明"结论引用过哪些观测"，但答不出
审计与复核真正要问的三件事：

1. **看了哪里**（帧区间）；
2. **量出了什么**（数值 + 方法 + 有效性）——还是根本没测量；
3. **模型原话**是什么。

缺这三样，"已确认"就只是叙述；更糟的是"测量无效"与"没接触"在数据上长得一样
（仓库里真实发生过，见 032 修订记录 2026-11-09 与 T004 validity 门禁）。

**本模块的边界**：

- 只做**投影与校验**，不做测量、不调模型、不写状态。测量口径唯一属于
  `agent/tools/measure.py`（宪法 III）；这里只把它的 `fields` 搬进 claim。
- **不补假值**：拿不到帧区间就不写 `frames`，拿不到测量就显式 `not_applicable`
  并给双语理由；由 `missing()` / `validate()` 让调用方暴露缺口。
- **强制范围**：`conclusion` / `no_anomaly` 是进正文的结论，三元组必填；
  `premise_false` / `unobserved_candidate` 是诚实降级的披露，只要求帧区间——
  给它们强加 `model_quotes` 会逼出"假装看过"的假话，违反宪法 V。

旧记录没有三元组 → `mark_legacy()` 标 `legacy=True`，`transitions.answer()` 拒绝其
进入新正文（FR-095 原文："旧格式不得用于新的正文合成"）。
"""

from __future__ import annotations

from typing import Any, Iterable, Mapping, Sequence

#: `measurement.validity` 的封闭取值（FR-095 / FR-016）。
MEASUREMENT_VALIDITY: tuple[str, ...] = ("valid", "invalid", "not_applicable")

#: 三元组字段名（顺序即报错顺序）。
TRIPLET_FIELDS: tuple[str, ...] = ("frames", "measurement", "model_quotes")

#: 进正文、必须齐三元的结论类型。
REQUIRED_KINDS: tuple[str, ...] = ("conclusion", "no_anomaly")

#: 只要求帧区间的披露类型（诚实降级产物）。
DISCLOSURE_KINDS: tuple[str, ...] = ("premise_false", "unobserved_candidate")
STRUCTURED_KINDS: tuple[str, ...] = ("detection", "tracking", "measurement")

#: 否定性结论（FR-041：要检索范围与抽样密度，不要求截图/原话）。
NEGATIVE_KINDS: tuple[str, ...] = ("no_anomaly",)

#: 模型原话上限（与 observation.schema.json 的 quotes 上限一致）。
MAX_QUOTES = 20


class TripletError(ValueError):
    """三元组缺项或取值非法。`missing` 给字段名，便于错误码与前端定位。"""

    def __init__(self, claim_id: str, missing: Sequence[str], *, detail: str = "") -> None:
        self.claim_id = str(claim_id or "?")
        self.missing = [str(item) for item in missing if str(item)]
        self.detail = str(detail or "")
        fields = ",".join(self.missing) or "invalid"
        suffix = f":{self.detail}" if self.detail else ""
        super().__init__(f"{self.claim_id}:{fields}{suffix}")


# ---------------------------------------------------------------------------
# 投影：从证据指针 / 观测里取，绝不自己算
# ---------------------------------------------------------------------------


def _int(value: Any) -> int | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return max(0, int(round(number)))


def frames_of(evidence: Iterable[Mapping[str, Any]] | None) -> dict[str, int]:
    """证据指针 `frame_range` 的并集；没有任何帧号就返回 `{}`（不编 0）。"""
    starts: list[int] = []
    ends: list[int] = []
    for item in evidence or []:
        if not isinstance(item, Mapping):
            continue
        ranged = item.get("frame_range")
        if not isinstance(ranged, Mapping):
            continue
        start = _int(ranged.get("start"))
        end = _int(ranged.get("end"))
        if start is None or end is None:
            continue
        if end < start:
            start, end = end, start
        starts.append(start)
        ends.append(end)
    if not starts:
        return {}
    return {"start": min(starts), "end": max(ends)}


def not_applicable(reason_zh: str, reason_en: str) -> dict[str, Any]:
    """本结论不涉及定量测量：显式声明 + 双语理由（缺理由即不合规）。"""
    return {
        "value": None,
        "unit": "",
        "method": "not_applicable",
        "validity": "not_applicable",
        "reason_code": "no_measurement_involved",
        "reason_zh": str(reason_zh or "").strip(),
        "reason_en": str(reason_en or "").strip(),
    }


def _is_measure_observation(obs: Mapping[str, Any]) -> bool:
    if str(obs.get("op") or "") == "measure":
        return True
    return str((obs.get("source") or {}).get("kind") or "") == "measure"


def measurement_of(obs: Mapping[str, Any]) -> dict[str, Any] | None:
    """把一次 `measure` 观测的 `payload.fields` 投影成三元组的 measurement。

    只搬字段，不重算几何（宪法 III）；不是测量观测返回 `None`。
    """
    if not _is_measure_observation(obs):
        return None
    payload = obs.get("payload") or {}
    fields = payload.get("fields") or {}
    if not isinstance(fields, Mapping):
        return None
    validity = str(fields.get("validity") or "").strip()
    if validity not in MEASUREMENT_VALIDITY:
        # 测过但没有有效性标记：如实标 invalid，不冒充 valid。
        validity = "invalid"
    out: dict[str, Any] = {
        "value": fields.get("value"),
        "unit": str(fields.get("unit") or ""),
        "method": str(fields.get("method") or ""),
        "validity": validity,
    }
    for key in ("reason_code", "reason", "reason_en"):
        raw = fields.get(key)
        if raw:
            out[key] = str(raw)
    # `reason` 是既有字段名；对外统一成 reason_zh/reason_en 更易读。
    if "reason" in out and "reason_zh" not in out:
        out["reason_zh"] = out.pop("reason")
    return out


def _overlap(obs: Mapping[str, Any], t_start: float, t_end: float) -> float:
    span = obs.get("span") or {}
    o0 = float(span.get("t_start") or 0.0)
    o1 = float(span.get("t_end") or 0.0)
    return max(0.0, min(o1, t_end) - max(o0, t_start))


def measurement_for(observations: Iterable[Mapping[str, Any]] | None,
                    t_start: float, t_end: float) -> dict[str, Any] | None:
    """区间内重叠最多的 `measure` 观测；没有就 `None`（不编 not_applicable）。"""
    best: tuple[float, dict[str, Any]] | None = None
    for obs in observations or []:
        if not isinstance(obs, Mapping):
            continue
        projected = measurement_of(obs)
        if projected is None:
            continue
        overlap = _overlap(obs, float(t_start), float(t_end))
        if overlap <= 0.0:
            continue
        if best is None or overlap > best[0]:
            best = (overlap, projected)
    return best[1] if best is not None else None


def model_quotes_of(obs: Mapping[str, Any]) -> list[str]:
    """观测里模型的原话（`payload.quotes[].text`）；没有就是空列表。"""
    payload = obs.get("payload") or {}
    quotes: list[str] = []
    for item in payload.get("quotes") or []:
        if isinstance(item, Mapping):
            text = str(item.get("text") or "").strip()
        else:
            text = str(item or "").strip()
        if text:
            quotes.append(text)
    return quotes[:MAX_QUOTES]


def model_quotes_of_many(observations: Iterable[Mapping[str, Any]] | None) -> list[str]:
    """多条观测的原话并集（去重、保序、截断）。"""
    seen: set[str] = set()
    out: list[str] = []
    for obs in observations or []:
        if not isinstance(obs, Mapping):
            continue
        for quote in model_quotes_of(obs):
            if quote in seen:
                continue
            seen.add(quote)
            out.append(quote)
            if len(out) >= MAX_QUOTES:
                return out
    return out


def coverage_of(obs: Mapping[str, Any]) -> dict[str, Any]:
    """把一次观测的覆盖等级写成否定结论要用的 `coverage` 声明（FR-103/105）。

    只反映**这次观测**的密度，不冒充全片覆盖。
    """
    frames = obs.get("frames") or {}
    fields = (obs.get("payload") or {}).get("fields") or {}
    span = obs.get("span") or {}
    count = int(frames.get("count") or 0)
    span_s = max(0.0, float(span.get("t_end") or 0.0) - float(span.get("t_start") or 0.0))
    fps = fields.get("fps") if isinstance(fields, Mapping) else None
    if fps is None:
        fps = frames.get("fps")
    try:
        fps_value: float | None = round(float(fps), 3) if fps is not None else None
    except (TypeError, ValueError):
        fps_value = None
    op = str(obs.get("op") or "")
    scope = "measured" if op == "measure" else ("inspected" if op == "focus" else "sampled")
    out: dict[str, Any] = {"scope": scope, "frames": max(0, count), "span_s": round(span_s, 3)}
    out["fps"] = fps_value
    return out


# ---------------------------------------------------------------------------
# 校验：缺什么说什么
# ---------------------------------------------------------------------------


def _measurement_problem(measurement: Any) -> list[str]:
    if not isinstance(measurement, Mapping):
        return ["measurement"]
    problems: list[str] = []
    validity = str(measurement.get("validity") or "")
    if validity not in MEASUREMENT_VALIDITY:
        problems.append("measurement.validity")
    if validity == "not_applicable":
        if not str(measurement.get("reason_zh") or "").strip():
            problems.append("measurement.reason_zh")
        if not str(measurement.get("reason_en") or "").strip():
            problems.append("measurement.reason_en")
    if validity in ("valid", "invalid"):
        if not str(measurement.get("method") or "").strip():
            problems.append("measurement.method")
    return problems


def missing(claim: Mapping[str, Any]) -> list[str]:
    """返回缺失/非法的字段名；空列表即合规。未知 kind 按 `conclusion` 从严。"""
    kind = str(claim.get("kind") or "conclusion")
    problems: list[str] = []

    frames = claim.get("frames")
    if not isinstance(frames, Mapping) or "start" not in frames or "end" not in frames:
        problems.append("frames")
    else:
        if _int(frames.get("start")) is None or _int(frames.get("end")) is None:
            problems.append("frames")

    if kind in REQUIRED_KINDS or kind not in DISCLOSURE_KINDS + STRUCTURED_KINDS:
        problems.extend(_measurement_problem(claim.get("measurement")))

    if kind not in DISCLOSURE_KINDS + NEGATIVE_KINDS + STRUCTURED_KINDS:
        quotes = claim.get("model_quotes")
        if not isinstance(quotes, Sequence) or isinstance(quotes, (str, bytes)):
            problems.append("model_quotes")
        elif not [str(item).strip() for item in quotes if str(item).strip()]:
            problems.append("model_quotes")

    if kind in NEGATIVE_KINDS:
        coverage = claim.get("coverage")
        if not isinstance(coverage, Mapping) or str(coverage.get("scope") or "") not in (
                "inspected", "measured", "sampled"):
            problems.append("coverage")

    return problems


def validate(claim: Mapping[str, Any]) -> None:
    """不合规即抛 `TripletError`；合规返回 None。"""
    claim_id = str(claim.get("claim_id") or "?")
    problems = missing(claim)
    if problems:
        raise TripletError(claim_id, problems)


def is_legacy(claim: Mapping[str, Any]) -> bool:
    """旧格式：三个字段一个都没有（`legacy` 标记显式优先）。"""
    if bool(claim.get("legacy")):
        return True
    return not any(key in claim for key in TRIPLET_FIELDS)


def mark_legacy(claim: Mapping[str, Any]) -> dict[str, Any]:
    """返回带 `legacy=True` 的副本，**不改原对象**（历史记录只读）。"""
    out = dict(claim)
    out["legacy"] = True
    return out


def build(*, evidence: Iterable[Mapping[str, Any]] | None = None,
          kind: str = "conclusion",
          frames: Mapping[str, Any] | None = None,
          measurement: Mapping[str, Any] | None = None,
          model_quotes: Iterable[str] | None = None,
          coverage: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """按 kind 组装三元组，缺什么就不写什么。

    - `frames` 缺省时从证据指针并集推导（不编 0）；显式传入时以传入为准；
    - `conclusion`/`no_anomaly` 不自动填 `measurement`——调用方必须显式声明，
      避免"随手填个 not_applicable"掩盖本该有的测量；
    - 披露类（`premise_false`/`unobserved_candidate`）自动给 `not_applicable`
      并写明"披露类结论不涉及测量"。
    """
    truth = kind if kind in REQUIRED_KINDS + DISCLOSURE_KINDS + STRUCTURED_KINDS else "conclusion"
    out: dict[str, Any] = {}
    frame_range = dict(frames) if frames else frames_of(evidence)
    if frame_range:
        out["frames"] = frame_range
    if measurement is not None:
        out["measurement"] = dict(measurement)
    elif truth in DISCLOSURE_KINDS:
        out["measurement"] = not_applicable(
            "披露类结论（未做语义解读/前提不成立）不涉及定量测量",
            "disclosure claim (nothing interpreted / premise false) carries no measurement")
    quotes = [str(item).strip() for item in (model_quotes or []) if str(item).strip()]
    if quotes:
        out["model_quotes"] = quotes[:MAX_QUOTES]
    elif truth in DISCLOSURE_KINDS + NEGATIVE_KINDS + STRUCTURED_KINDS:
        out["model_quotes"] = []
    if coverage is not None:
        out["coverage"] = dict(coverage)
    return out


__all__ = [
    "DISCLOSURE_KINDS",
    "MAX_QUOTES",
    "MEASUREMENT_VALIDITY",
    "NEGATIVE_KINDS",
    "REQUIRED_KINDS",
    "STRUCTURED_KINDS",
    "TRIPLET_FIELDS",
    "TripletError",
    "build",
    "coverage_of",
    "frames_of",
    "is_legacy",
    "mark_legacy",
    "measurement_for",
    "measurement_of",
    "missing",
    "model_quotes_of",
    "model_quotes_of_many",
    "not_applicable",
    "validate",
]
