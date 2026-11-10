"""BUILD 质量门（033 · T025 · G2）。

四个门，任何一个不达标，调用方必须把该 stage 记为 `failed`，**不得写 `ready`**：

| 门 | 门槛 | 为什么是这条线 |
|---|---|---|
| `timebase_drift` | 漂移 **< 1 帧** | 超过一帧，帧号与证据指针就会互指 |
| `shot_coverage` | 镜头覆盖 **= 100%** | 有缺口就可能漏掉整段，不能宣称"全片分镜" |
| `track_continuity` | 连续率 **≥ 给定门槛** | 断续轨迹支撑不了停留/交接结论 |
| `ocr_confidence` | 置信**中位数 ≥ 给定门槛** | 均值会被少量高置信字拉高，中位数更接近"一般能读" |

三条纪律：

1. **未验证 ≠ 通过**：没有检查项、没有测量值、没有样本时一律 `ok=False`，
   并在 `note_*` 里写清"缺什么"，不拿 0 或 100% 冒充；
2. **不猜量纲**：OCR 置信按本仓库约定是 0–1；收到 0–100 的分布直接判失败并说明
   疑似量纲错了，**不静默归一化**；
3. **结构化 + 双语**：每条结果都带 `name/ok/value/threshold/unit/note_zh/note_en`，
   `gate()` 汇总成可持久化的报告（`to_dict()` 可直接进 catalog.json）。

时间戳工具 `utc_now()` 放在本模块（无内部依赖），`stages` 与 `store` 复用，
避免子模块互相 import 造成环。
"""

from __future__ import annotations

import statistics
import time
from dataclasses import dataclass
from typing import Any, Callable, Iterable, Mapping, Sequence

#: 时基漂移门：漂移秒数 < 一个帧时长。
TIMEBASE_DRIFT = "timebase_drift"
#: 镜头覆盖门：覆盖秒数 = 全片秒数。
SHOT_COVERAGE = "shot_coverage"
#: 轨迹连续率门。
TRACK_CONTINUITY = "track_continuity"
#: OCR 置信分布门（看中位数）。
OCR_CONFIDENCE = "ocr_confidence"

#: 四个门的固定顺序（报告与测试按这个顺序读）。
CHECK_NAMES: tuple[str, ...] = (
    TIMEBASE_DRIFT, SHOT_COVERAGE, TRACK_CONTINUITY, OCR_CONFIDENCE,
)

#: 浮点比较容差：覆盖 100% 允许 1e-9 的二进制浮点误差，不放过真的缺口。
EPS = 1e-9


def utc_now() -> str:
    """UTC 秒级时间戳（与仓库既有 `YYYY-MM-DDTHH:MM:SSZ` 口径一致）。"""
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


@dataclass(frozen=True)
class QualityCheck:
    """一条质量门结果。`value`/`threshold` 为 `None` 表示"这条没测出来"。"""

    name: str
    ok: bool
    value: float | None = None
    threshold: float | None = None
    unit: str = ""
    note_zh: str = ""
    note_en: str = ""

    def __post_init__(self) -> None:
        if not str(self.name or "").strip():
            raise ValueError("质量门结果必须有 name")
        if not isinstance(self.ok, bool):
            raise TypeError(f"质量门 {self.name} 的 ok 必须是 bool，收到 {type(self.ok).__name__}")
        for label, text in (("note_zh", self.note_zh), ("note_en", self.note_en)):
            if not str(text or "").strip():
                raise ValueError(f"质量门 {self.name} 缺少 {label}（用户可见文案必须双语）")

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "ok": self.ok,
            "value": self.value,
            "threshold": self.threshold,
            "unit": self.unit,
            "note_zh": self.note_zh,
            "note_en": self.note_en,
        }


@dataclass(frozen=True)
class QualityReport:
    """一次 `gate()` 的汇总：任一失败即整体失败。"""

    ok: bool
    checks: tuple[QualityCheck, ...] = ()
    failed: tuple[str, ...] = ()
    checked_at: str = ""

    @property
    def summary_zh(self) -> str:
        if not self.checks:
            return "没有质量检查项：未验证不能当通过"
        if self.ok:
            return f"{len(self.checks)} 项质量门全部通过"
        return f"{len(self.failed)} 项质量门未通过：{'、'.join(self.failed)}"

    @property
    def summary_en(self) -> str:
        if not self.checks:
            return "no quality checks ran: unverified is not passed"
        if self.ok:
            return f"all {len(self.checks)} quality gates passed"
        return f"{len(self.failed)} quality gate(s) failed: {', '.join(self.failed)}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "checks": [check.to_dict() for check in self.checks],
            "failed": list(self.failed),
            "checked_at": self.checked_at,
            "summary_zh": self.summary_zh,
            "summary_en": self.summary_en,
        }


def _number(value: Any) -> float | None:
    """只接受真实数字（bool 不算）；解析不了返回 None，由各门如实报"没测出来"。"""
    if isinstance(value, bool) or value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def check_timebase_drift(drift_s: Any, frame_duration_s: Any) -> QualityCheck:
    """时基漂移门：|drift| < 1 帧才算通过。

    `value`/`threshold` 用**帧**做单位（`unit="frame"`），秒数写在 `note_*` 里；
    没有测量值或帧时长无效时判失败，不把"没测"当成 0 漂移。
    """
    frame = _number(frame_duration_s)
    if frame is None or frame <= 0:
        return QualityCheck(
            name=TIMEBASE_DRIFT, ok=False, value=None, threshold=None, unit="frame",
            note_zh=f"帧时长无效（{frame_duration_s!r}），无法判定漂移是否小于 1 帧",
            note_en=(f"frame duration is invalid ({frame_duration_s!r}); cannot tell whether "
                     "drift stays under one frame"),
        )
    drift = _number(drift_s)
    if drift is None:
        return QualityCheck(
            name=TIMEBASE_DRIFT, ok=False, value=None, threshold=1.0, unit="frame",
            note_zh="没有时基漂移测量值；缺测量不等于漂移为 0",
            note_en="no timebase drift measurement is available; missing is not zero",
        )
    frames = abs(drift) / frame
    ok = frames < 1.0
    return QualityCheck(
        name=TIMEBASE_DRIFT, ok=ok, value=round(frames, 4), threshold=1.0, unit="frame",
        note_zh=(f"时基漂移 {abs(drift):.3f}s ≈ {frames:.2f} 帧"
                 f"（门槛 <1 帧，约 {frame:.4f}s/帧）"),
        note_en=(f"timebase drift {abs(drift):.3f}s ≈ {frames:.2f} frames "
                 f"(threshold <1 frame, about {frame:.4f}s per frame)"),
    )


def check_shot_coverage(covered_s: Any, total_s: Any) -> QualityCheck:
    """镜头覆盖门：必须 100%（允许 1e-9 浮点误差）。

    覆盖超过 100% 判通过但留提示（可能是重复计入），不静默裁剪成 100%。
    """
    total = _number(total_s)
    if total is None or total <= 0:
        return QualityCheck(
            name=SHOT_COVERAGE, ok=False, value=None, threshold=1.0, unit="ratio",
            note_zh=f"全片时长无效（{total_s!r}），无法判定镜头覆盖",
            note_en=f"total duration is invalid ({total_s!r}); cannot judge shot coverage",
        )
    covered = _number(covered_s)
    if covered is None or covered < 0:
        return QualityCheck(
            name=SHOT_COVERAGE, ok=False, value=None, threshold=1.0, unit="ratio",
            note_zh=f"镜头覆盖秒数无效（{covered_s!r}），不能当成 100%",
            note_en=f"covered seconds are invalid ({covered_s!r}); that is not 100%",
        )
    ratio = covered / total
    ok = ratio >= 1.0 - EPS
    warning_zh = "；覆盖超过 100%，疑似重复计入，需核对" if ratio > 1.0 + EPS else ""
    warning_en = "; coverage exceeds 100%, possibly double counted, needs checking" if ratio > 1.0 + EPS else ""
    return QualityCheck(
        name=SHOT_COVERAGE, ok=ok, value=round(ratio, 6), threshold=1.0, unit="ratio",
        note_zh=(f"镜头覆盖 {ratio * 100:.3f}%（{covered:.3f}s / {total:.3f}s，门槛 100%）{warning_zh}"),
        note_en=(f"shot coverage {ratio * 100:.3f}% ({covered:.3f}s / {total:.3f}s, "
                 f"threshold 100%){warning_en}"),
    )


def check_track_continuity(rate: Any, min_rate: Any) -> QualityCheck:
    """轨迹连续率门：`rate >= min_rate`，两者都必须在 0–1。

    没有轨迹时 `rate=None` 判失败——"没有轨迹"支撑不了连续率结论，
    不能写成 0%，更不能写成 100%。
    """
    threshold = _number(min_rate)
    if threshold is None or not 0.0 <= threshold <= 1.0:
        return QualityCheck(
            name=TRACK_CONTINUITY, ok=False, value=None, threshold=None, unit="ratio",
            note_zh=f"连续率门槛无效（{min_rate!r}），无法判定",
            note_en=f"continuity threshold is invalid ({min_rate!r}); cannot judge",
        )
    value = _number(rate)
    if value is None:
        if rate is None:
            note_zh = "没有轨迹，无法计算连续率；空轨迹不是 0%，也不是 100%"
            note_en = ("no tracks are available, so continuity cannot be computed; "
                       "empty is neither 0% nor 100%")
        else:
            note_zh = f"连续率无效（{rate!r}），不能当成 0% 或 100%"
            note_en = f"continuity rate is invalid ({rate!r}); that is neither 0% nor 100%"
        return QualityCheck(
            name=TRACK_CONTINUITY, ok=False, value=None, threshold=threshold, unit="ratio",
            note_zh=note_zh, note_en=note_en,
        )
    if not 0.0 <= value <= 1.0:
        return QualityCheck(
            name=TRACK_CONTINUITY, ok=False, value=round(value, 6), threshold=threshold, unit="ratio",
            note_zh=f"连续率 {value!r} 不在 0–1 区间，疑似口径错误",
            note_en=f"continuity rate {value!r} is outside 0–1, likely a different unit",
        )
    ok = value >= threshold - EPS
    return QualityCheck(
        name=TRACK_CONTINUITY, ok=ok, value=round(value, 6), threshold=threshold, unit="ratio",
        note_zh=f"轨迹连续率 {value * 100:.1f}%（门槛 {threshold * 100:.1f}%）",
        note_en=f"track continuity {value * 100:.1f}% (threshold {threshold * 100:.1f}%)",
    )


def _ocr_median(dist: Any) -> tuple[float | None, int]:
    """从分布里取中位数与样本数。认三种输入：样本序列、含中位数的映射、含 samples 的映射。"""
    if isinstance(dist, Mapping):
        for key in ("median", "p50", "0.5"):
            if key in dist:
                median = _number(dist.get(key))
                count = _number(dist.get("n")) if dist.get("n") is not None else 0
                return median, int(count or 0)
        samples = dist.get("samples", dist.get("values"))
        if isinstance(samples, Sequence) and not isinstance(samples, (str, bytes)):
            return _sequence_median(samples)
        return None, 0
    if isinstance(dist, Sequence) and not isinstance(dist, (str, bytes, bytearray)):
        return _sequence_median(dist)
    return None, 0


def _sequence_median(samples: Sequence[Any]) -> tuple[float | None, int]:
    values = [_number(item) for item in samples]
    if not values or any(value is None for value in values):
        return None, len(values)
    return float(statistics.median(values)), len(values)  # type: ignore[arg-type]


def check_ocr_confidence(dist: Any, min_median: Any) -> QualityCheck:
    """OCR 置信门：**中位数** ≥ 门槛（不是均值）。

    `dist` 可以是置信度样本序列，或 `{"median": ...}` / `{"samples": [...]}` 形式。
    置信度按本仓库约定是 0–1；收到 0–100 的分布直接判失败并说明疑似量纲错误，
    不做静默归一化。空分布/无中位数同样判失败。
    """
    threshold = _number(min_median)
    if threshold is None or not 0.0 <= threshold <= 1.0:
        return QualityCheck(
            name=OCR_CONFIDENCE, ok=False, value=None, threshold=None, unit="ratio",
            note_zh=f"OCR 置信门槛无效（{min_median!r}），无法判定",
            note_en=f"OCR confidence threshold is invalid ({min_median!r}); cannot judge",
        )
    median, count = _ocr_median(dist)
    if median is None:
        return QualityCheck(
            name=OCR_CONFIDENCE, ok=False, value=None, threshold=threshold, unit="ratio",
            note_zh="没有 OCR 置信分布（或分布缺中位数），不能宣称置信度达标",
            note_en="no OCR confidence distribution (or no median in it); cannot claim confidence is acceptable",
        )
    if not 0.0 <= median <= 1.0:
        return QualityCheck(
            name=OCR_CONFIDENCE, ok=False, value=round(median, 4), threshold=threshold, unit="ratio",
            note_zh=(f"OCR 置信中位数 {median:.4f} 不在 0–1 区间，"
                     "疑似用了 0–100 量纲；不猜、不归一化"),
            note_en=(f"OCR median confidence {median:.4f} is outside 0–1, "
                     "probably a 0–100 scale; not guessing or normalising"),
        )
    ok = median >= threshold - EPS
    suffix_zh = f"，样本 {count} 条" if count else ""
    suffix_en = f", {count} samples" if count else ""
    return QualityCheck(
        name=OCR_CONFIDENCE, ok=ok, value=round(median, 4), threshold=threshold, unit="ratio",
        note_zh=f"OCR 置信中位数 {median:.4f}（门槛 {threshold:.4f}{suffix_zh}）",
        note_en=f"OCR median confidence {median:.4f} (threshold {threshold:.4f}{suffix_en})",
    )


def gate(checks: Iterable[QualityCheck], *, clock: Callable[[], str] | None = None) -> QualityReport:
    """汇总质量门：**任一失败即整体失败**；没有检查项也判失败（未验证≠通过）。"""
    items: list[QualityCheck] = []
    for check in checks:
        if not isinstance(check, QualityCheck):
            raise TypeError(f"gate 只接受 QualityCheck，收到 {type(check).__name__}")
        items.append(check)
    failed = tuple(check.name for check in items if not check.ok)
    return QualityReport(
        ok=bool(items) and not failed,
        checks=tuple(items),
        failed=failed,
        checked_at=(clock or utc_now)(),
    )


__all__ = [
    "CHECK_NAMES",
    "EPS",
    "OCR_CONFIDENCE",
    "SHOT_COVERAGE",
    "TIMEBASE_DRIFT",
    "TRACK_CONTINUITY",
    "QualityCheck",
    "QualityReport",
    "check_ocr_confidence",
    "check_shot_coverage",
    "check_timebase_drift",
    "check_track_continuity",
    "gate",
    "utc_now",
]
