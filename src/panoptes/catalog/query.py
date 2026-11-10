"""BUILD 目录查询（033 · T032 · FR-049 / FR-023）——**零 token、只读、索引级**。

三个查询工具读同一份目录（`CatalogStore` 状态 + `ArtifactStore` 产物）：

| 工具 | 读什么 | 能回答 | 不能回答 |
|---|---|---|---|
| `summary()` | `timebase` + `shots` 产物 | 时长/fps/帧数/镜头数 | 画面内容 |
| `timeline_query(t0,t1)` | `shots` 产物 | 区间内有哪些镜头 | 镜头里有什么 |
| `skim(cue, span)` | `ocr` 产物（文字索引） | 哪些时刻的字幕/文字命中 | 画面里有没有（文字未覆盖 ≠ 没有） |
| `graph_query(...)` | `scenes` / `relations` 产物 | 实体/关系命中（T044 后才建） | 现在必然不可用 |

四条纪律：

1. **只读索引，不看画面**：所有可用结果带 `coverage_level="indexed"`，并给
   `reason_zh/reason_en` 说明"凭什么给这条"，不得说成"看过画面"。
2. **缺产物 ≠ 没有**：缺时基/分镜 → `catalog_missing`；缺分镜 → `shots_missing`；
   缺 OCR → `no_text_index`；缺图产物 → `no_graph_artifact`。**绝不返回空列表冒充
   "画面里没有"**。
3. **坏产物报错，不当成没建**：`ArtifactStore` 抛 `ArtifactCorruptError` 时返回
   `artifact_corrupt`（带异常类型与双语原因），且 `available=False`；目录状态文件
   损坏 → `catalog_corrupt`，**不折成 catalog_version=0 继续答**。
4. **产物契约不改**：`timebase` / `shots` payload 形状由 T026/T027 决定
   （见 `timebase_stage.py` / `shots_stage.py`），本模块只读不写。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Sequence

from .artifacts import ArtifactCorruptError, ArtifactStore
from .store import CatalogError, CatalogStore

#: 已实现的 BUILD 产物名（T026/T027）。
ARTIFACT_TIMEBASE = "timebase"
ARTIFACT_SHOTS = "shots"
#: OCR 产物（T030 之后才有；现在通常不存在 → `no_text_index`）。
ARTIFACT_OCR = "ocr"
#: 实体/关系图产物（T044 之后才建；现在必然不存在 → `no_graph_artifact`）。
GRAPH_ARTIFACTS: tuple[str, ...] = ("scenes", "relations")

#: 六分区覆盖语义里的"只读过索引/字幕，没看画面"。
COVERAGE_INDEXED = "indexed"
#: 什么都没读（产物缺失/查询失败）——不能声称有任何覆盖。
COVERAGE_NONE = "none"

#: 单次查询最多回多少条（防止把整份目录塞进上下文）。
MAX_LIMIT = 200
#: 检索/查询的分值下限与视觉余弦无关：这里只是"文本命中强度"，不是概率。
_EPS = 1e-9


def _num(value: Any) -> float | None:
    """只接受真实数字（bool 不算）；解析不了返回 None，由调用方报"字段不成形"。"""
    if isinstance(value, bool) or value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _clamp_limit(value: Any, default: int) -> int:
    number = _num(value)
    if number is None:
        return default
    return max(1, min(int(number), MAX_LIMIT))


def _normalize_span(t_start: Any, t_end: Any, *, what: str) -> tuple[float, float]:
    """区间归一：必须是数值；反了就交换（与 `shots_stage` 的区间口径一致）。"""
    start = _num(t_start)
    end = _num(t_end)
    if start is None or end is None:
        raise ValueError(f"{what} 需要数值 t_start/t_end，收到 {t_start!r}/{t_end!r}")
    if end < start:
        start, end = end, start
    return start, end


def _overlaps(a0: float, a1: float, b0: float, b1: float) -> bool:
    """半开区间相交（零长度区间不命中）。"""
    return a1 > b0 + _EPS and b1 > a0 + _EPS


def _payload_items(payload: dict[str, Any] | None) -> list[dict[str, Any]]:
    """从图产物里尽力取出条目列表（schema 见 T044 前的容忍口径）。

    `scenes` / `relations` 的 payload 形状还没冻结（T044），所以这里认
    `scenes/relations/nodes/edges/items` 这类列表字段；没有列表字段时把整个
    payload 当单条记录。**这是容忍读取，不是 schema 承诺。**
    """
    if not isinstance(payload, dict):
        return []
    rows: list[dict[str, Any]] = []
    for key in ("scenes", "relations", "nodes", "edges", "items", "rows"):
        value = payload.get(key)
        if isinstance(value, list):
            rows.extend(item for item in value if isinstance(item, dict))
    if not rows and payload:
        rows.append(dict(payload))
    return rows


def _graph_span(item: dict[str, Any]) -> tuple[float, float] | None:
    """图条目的时间范围：认 `t_start/t_end` 或 `intervals: [[t0,t1], ...]`。"""
    start = _num(item.get("t_start"))
    end = _num(item.get("t_end"))
    if start is not None and end is not None:
        return (min(start, end), max(start, end))
    intervals = item.get("intervals")
    if isinstance(intervals, list):
        spans = []
        for pair in intervals:
            if isinstance(pair, (list, tuple)) and len(pair) == 2:
                a, b = _num(pair[0]), _num(pair[1])
                if a is not None and b is not None:
                    spans.append((min(a, b), max(a, b)))
        if spans:
            return (min(a for a, _ in spans), max(b for _, b in spans))
    return None


class Catalogue:
    """一段视频的目录查询入口：`CatalogStore`（状态）+ `ArtifactStore`（产物）。"""

    def __init__(self, root: str | Path, video_id: str = "") -> None:
        self.root = Path(root)
        self.store = CatalogStore(self.root, video_id=video_id)
        self.artifacts = ArtifactStore(self.root)
        self.video_id = self.store.video_id

    # -- 公共 -----------------------------------------------------------
    def summary(self) -> dict[str, Any]:
        """目录建到什么程度（时基 + 分镜）。缺产物 → `catalog_missing`。"""
        version, state_error = self._catalog_state()
        if state_error:
            return self._state_unavailable(state_error)
        timebase, error = self._artifact(ARTIFACT_TIMEBASE, version)
        if error is not None:
            return error
        shots, error = self._artifact(ARTIFACT_SHOTS, version)
        if error is not None:
            return error
        missing = [name for name, payload in ((ARTIFACT_TIMEBASE, timebase),
                                              (ARTIFACT_SHOTS, shots)) if payload is None]
        if missing:
            return self._unavailable(
                "catalog_missing", catalog_version=version,
                zh=(f"目录还没建（缺产物：{'、'.join(missing)}）；"
                    "“没建”不等于“视频里没有”，需要先跑对应 BUILD stage"),
                en=(f"the catalog has not been built (missing artifacts: {', '.join(missing)}); "
                    "'not built' is not 'nothing there' - run the matching BUILD stages first"),
                missing_artifacts=missing,
            )
        assert timebase is not None and shots is not None  # 供类型检查器；上面已排除
        duration = _num(timebase.get("duration_s"))
        fps = _num(timebase.get("fps"))
        if fps is None:
            num, den = _num(timebase.get("fps_num")), _num(timebase.get("fps_den"))
            fps = num / den if num and den else None
        n_frames = _num(timebase.get("n_frames"))
        rows = shots.get("shots")
        shot_count = float(len(rows)) if isinstance(rows, list) else _num(shots.get("count"))
        if (duration is None or duration < 0 or fps is None or fps <= 0
                or n_frames is None or n_frames <= 0 or shot_count is None or shot_count < 0):
            return self._unavailable(
                "catalog_invalid", catalog_version=version,
                zh=("目录产物字段不成形（timebase 需要 duration_s/fps/n_frames，"
                    "shots 需要 shots/count）；需要重建，不能拿残缺数字回答"),
                en=("catalog artifact fields are malformed (timebase needs duration_s/fps/"
                    "n_frames; shots needs shots/count); rebuild instead of answering from "
                    "partial numbers"),
            )
        return {
            "available": True,
            "video_id": self.video_id,
            "catalog_version": version,
            "duration_s": round(float(duration), 6),
            "fps": round(float(fps), 6),
            "n_frames": int(n_frames),
            "shot_count": int(shot_count),
            "coverage_level": COVERAGE_INDEXED,
            "missing_artifacts": [],
            "reason_zh": "目录已建（时基 + 分镜）：这是索引级信息，没有逐帧看画面",
            "reason_en": ("catalog built (timebase + shots): index-level information; "
                          "pixels were not inspected frame by frame"),
        }

    def timeline_query(self, t_start: float, t_end: float, limit: int = 50) -> dict[str, Any]:
        """区间内有哪些镜头（与区间相交的 shots）；无分镜产物 → `shots_missing`。"""
        span = _normalize_span(t_start, t_end, what="timeline_query")
        max_items = _clamp_limit(limit, 50)
        version, state_error = self._catalog_state()
        if state_error:
            return self._state_unavailable(state_error)
        shots, error = self._artifact(ARTIFACT_SHOTS, version)
        if error is not None:
            return error
        span_dict = {"t_start": span[0], "t_end": span[1]}
        if shots is None:
            return self._unavailable(
                "shots_missing", catalog_version=version,
                zh=("还没有分镜产物（shots）：无法做区间查询；"
                    "需先建分镜（T027）。这不等于该区间里没有内容"),
                en=("no shots artifact yet: the interval query is impossible; "
                    "build shots first (T027). This is not evidence that the interval is empty"),
                span=span_dict, items=[], count=0,
            )
        rows = shots.get("shots")
        if not isinstance(rows, list):
            return self._unavailable(
                "shots_invalid", catalog_version=version,
                zh="分镜产物没有 shots 列表：字段不成形，需要重建；不能用它回答区间查询",
                en=("the shots artifact has no shots list: malformed; rebuild it. "
                    "It cannot answer interval queries"),
                span=span_dict, items=[], count=0,
            )
        matches: list[dict[str, Any]] = []
        for position, row in enumerate(rows):
            if not isinstance(row, dict):
                continue
            shot_start = _num(row.get("t_start"))
            shot_end = _num(row.get("t_end"))
            if shot_start is None or shot_end is None:
                continue
            shot_start, shot_end = min(shot_start, shot_end), max(shot_start, shot_end)
            if not _overlaps(shot_start, shot_end, span[0], span[1]):
                continue
            index = _num(row.get("index"))
            matches.append({
                "index": int(index) if index is not None else position,
                "t_start": round(shot_start, 6),
                "t_end": round(shot_end, 6),
            })
        return {
            "available": True,
            "video_id": self.video_id,
            "catalog_version": version,
            "coverage_level": COVERAGE_INDEXED,
            "span": span_dict,
            "count": len(matches),
            "truncated": len(matches) > max_items,
            "items": matches[:max_items],
            "reason_zh": "命中来自分镜目录（镜头区间），不是画面内容；区间为半开 [t_start,t_end)",
            "reason_en": ("hits come from the shot catalog (intervals), not from pixels; "
                          "the span is half-open [t_start,t_end)"),
        }

    def skim(self, cue: str, span: dict[str, Any] | Sequence[float] | None = None,
             limit: int = 5) -> dict[str, Any]:
        """在 **OCR 文本索引**里做大小写无关子串匹配；没有 OCR 产物 → `no_text_index`。"""
        needle = str(cue or "").strip()
        if not needle:
            raise ValueError("skim 需要非空 cue")
        window = self._optional_span(span, what="skim")
        max_items = _clamp_limit(limit, 5)
        version, state_error = self._catalog_state()
        if state_error:
            return self._state_unavailable(state_error)
        ocr, error = self._artifact(ARTIFACT_OCR, version)
        if error is not None:
            return error
        window_dict = None if window is None else {"t_start": window[0], "t_end": window[1]}
        if ocr is None:
            return self._unavailable(
                "no_text_index", catalog_version=version,
                zh=("还没有 OCR 文本索引（T030 之后才有）：不能查文字命中，"
                    "更不等于画面里没有这些字"),
                en=("no OCR text index yet (lands with T030): text hits cannot be searched, "
                    "and that is not evidence that the on-screen text is absent"),
                cue=needle, span=window_dict, items=[], count=0,
            )
        rows = ocr.get("items")
        if not isinstance(rows, list):
            return self._unavailable(
                "ocr_invalid", catalog_version=version,
                zh="OCR 产物没有 items 列表：字段不成形，需要重建；不能用它回答文字命中",
                en=("the OCR artifact has no items list: malformed; rebuild it. "
                    "It cannot answer text-hit queries"),
                cue=needle, span=window_dict, items=[], count=0,
            )
        lowered = needle.lower()
        hits: list[dict[str, Any]] = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            text = str(row.get("text") or "")
            if not text:
                continue
            item_start = _num(row.get("t_start"))
            item_end = _num(row.get("t_end"))
            if item_start is None or item_end is None:
                continue
            item_start, item_end = min(item_start, item_end), max(item_start, item_end)
            if window is not None and not _overlaps(item_start, item_end, window[0], window[1]):
                continue
            occurrences = text.lower().count(lowered)
            if occurrences <= 0:
                continue
            # 命中强度：命中次数 × cue 占该行文本的比例，封顶 1。**只是排序权重，
            # 不是概率/置信度**；OCR 后端自带的置信度另存 `ocr_score`。
            density = len(lowered) / max(len(text), len(lowered), 1)
            score = round(min(1.0, occurrences * density), 4)
            item: dict[str, Any] = {
                "t_start": round(item_start, 6),
                "t_end": round(item_end, 6),
                "text": text,
                "score": score,
                "reason_zh": f"OCR 文本大小写无关命中「{needle}」{occurrences} 次（该行占 {density:.0%}）",
                "reason_en": (f"case-insensitive OCR text hit for {needle!r} {occurrences} time(s) "
                              f"({density:.0%} of that line)"),
            }
            ocr_score = _num(row.get("score"))
            if ocr_score is not None:
                item["ocr_score"] = round(ocr_score, 4)
            hits.append(item)
        hits.sort(key=lambda hit: (-float(hit["score"]), float(hit["t_start"]), float(hit["t_end"])))
        if hits:
            summary_zh = (f"OCR 文本索引命中 {len(hits)} 条（大小写无关子串）；"
                          "只说明文字索引里有，不代表画面一定出现")
            summary_en = (f"{len(hits)} OCR text-index hit(s) (case-insensitive substring); "
                          "this only shows the text index has it, not that the pixels show it")
        else:
            summary_zh = ("OCR 文本索引里没有命中：这不等于画面里没有——"
                          "可能是文字没被 OCR 覆盖到，要看得用 focus/scan")
            summary_en = ("no hit in the OCR text index: that is not evidence of absence - "
                          "the text may not be covered by OCR; use focus/scan to look at pixels")
        return {
            "available": True,
            "video_id": self.video_id,
            "catalog_version": version,
            "coverage_level": COVERAGE_INDEXED,
            "cue": needle,
            "span": window_dict,
            "count": len(hits),
            "truncated": len(hits) > max_items,
            "items": hits[:max_items],
            "reason_zh": summary_zh,
            "reason_en": summary_en,
        }

    def graph_query(self, cue: str = "", *, entity: str = "", relation: str = "",
                    t_start: Any = None, t_end: Any = None,
                    limit: int = 5) -> dict[str, Any]:
        """实体/关系图检索。**现在必然不可用**：`scenes`/`relations` 产物 T044 才建。

        T044 之后这里按容忍口径读产物：在条目 JSON 文本里做大小写无关子串匹配
        （`cue`/`entity`/`relation` 同时给则必须全中），可选时间窗按
        `t_start/t_end` 或 `intervals` 过滤。图 schema 未冻结，所以结果只作候选，
        不作为"实体/关系结论"。
        """
        graph_window = None
        if t_start is not None or t_end is not None:
            if t_start is None or t_end is None:
                raise ValueError("graph_query 的时间窗需要同时给 t_start 与 t_end")
            graph_window = _normalize_span(t_start, t_end, what="graph_query")
        max_items = _clamp_limit(limit, 5)
        version, state_error = self._catalog_state()
        if state_error:
            return self._state_unavailable(state_error)
        payloads: dict[str, dict[str, Any] | None] = {}
        for name in GRAPH_ARTIFACTS:
            payload, error = self._artifact(name, version)
            if error is not None:
                return error
            payloads[name] = payload
        if all(payload is None for payload in payloads.values()):
            return self._unavailable(
                "no_graph_artifact", catalog_version=version,
                zh=("还没有实体/关系图产物（scenes/relations）：图检索 T044 之后才有；"
                    "现在不能回答“谁和谁在一起 / 谁拿过什么”，也不能说没有实体"),
                en=("no entity/relation graph artifacts yet (scenes/relations); graph search "
                    "lands with T044. 'who was with whom / what was held' cannot be answered, "
                    "and that is not evidence that no entity exists"),
                cue=str(cue or ""), items=[], count=0,
            )
        needles = [value.strip().lower()
                   for value in (cue, entity, relation) if str(value or "").strip()]
        rows: list[dict[str, Any]] = []
        for kind in GRAPH_ARTIFACTS:
            for item in _payload_items(payloads[kind]):
                window = _graph_span(item)
                if graph_window is not None:
                    if window is None or not _overlaps(window[0], window[1],
                                                       graph_window[0], graph_window[1]):
                        continue
                text = json.dumps(item, ensure_ascii=False, sort_keys=True).lower()
                if any(needle not in text for needle in needles):
                    continue
                if needles:
                    reason_zh = f"图产物文本命中「{'、'.join(needles)}」"
                    reason_en = f"graph artifact text hit for {', '.join(needles)!r}"
                else:
                    reason_zh = "图产物条目（没有给过滤条件，按序枚举）"
                    reason_en = "graph artifact row (no filter given; enumerated in order)"
                rows.append({
                    "kind": kind,
                    "t_start": None if window is None else round(window[0], 6),
                    "t_end": None if window is None else round(window[1], 6),
                    "item": item,
                    "reason_zh": reason_zh,
                    "reason_en": reason_en,
                })
        rows.sort(key=lambda row: (row["kind"], -1.0 if row["t_start"] is None else row["t_start"]))
        return {
            "available": True,
            "video_id": self.video_id,
            "catalog_version": version,
            "coverage_level": COVERAGE_INDEXED,
            "schema_provisional": True,
            "count": len(rows),
            "truncated": len(rows) > max_items,
            "items": rows[:max_items],
            "reason_zh": ("图产物按字段容忍匹配（schema 尚未冻结，T044 前不作实体结论）；"
                          "只代表目录里有这条，不代表画面已细看"),
            "reason_en": ("graph artifacts are matched tolerantly (schema is not frozen before "
                          "T044; not an entity conclusion); a hit means the catalog has it, "
                          "not that pixels were inspected"),
        }

    # -- 内部 -----------------------------------------------------------
    def _catalog_state(self) -> tuple[int | None, str]:
        """目录状态版本；读不出来返回 `(None, 错误文本)`——不冒充 0 版本。"""
        try:
            return int(self.store.catalog_version), ""
        except CatalogError as exc:
            return None, f"{type(exc).__name__}: {exc}"

    def _state_unavailable(self, error: str) -> dict[str, Any]:
        return self._unavailable(
            "catalog_corrupt", catalog_version=None,
            zh=(f"目录状态文件读不出来（{error}）：不能确认目录版本，所以不返回查询结果；"
                "需人工修复或 reset(force=True) 重建"),
            en=(f"the catalog state file is unreadable ({error}); the catalog version cannot be "
                "confirmed, so no result is returned; repair it or rebuild with reset(force=True)"),
        )

    def _artifact(self, name: str, version: int | None) -> tuple[dict[str, Any] | None,
                                                                  dict[str, Any] | None]:
        """读一个产物；坏产物转成结构化不可用（附 catalog_version）。"""
        try:
            return self.artifacts.payload(name), None
        except ArtifactCorruptError as exc:
            return None, self._unavailable(
                "artifact_corrupt", catalog_version=version,
                zh=(f"产物 {name} 读不出来（{type(exc).__name__}）：这不是“没建”，"
                    "需要重建该产物；不能用空结果替代"),
                en=(f"artifact {name} is unreadable ({type(exc).__name__}): that is not "
                    "'not built'; rebuild the artifact instead of substituting an empty result"),
                artifact=name,
            )

    def _optional_span(self, span: dict[str, Any] | Sequence[float] | None, *,
                       what: str) -> tuple[float, float] | None:
        if span is None:
            return None
        if isinstance(span, dict):
            return _normalize_span(span.get("t_start"), span.get("t_end"), what=what)
        if isinstance(span, (tuple, list)) and len(span) == 2:
            return _normalize_span(span[0], span[1], what=what)
        raise ValueError(f"{what} 的 span 必须是 {{t_start,t_end}} 或二元组")

    def _unavailable(self, reason_code: str, *, catalog_version: int | None,
                     zh: str, en: str, coverage_level: str = COVERAGE_NONE,
                     **extra: Any) -> dict[str, Any]:
        """结构化不可用：**必须**给 reason_code 与双语原因，不返回空列表冒充结果。"""
        out: dict[str, Any] = {
            "available": False,
            "video_id": self.video_id,
            "catalog_version": catalog_version,
            "reason_code": reason_code,
            "reason_zh": zh,
            "reason_en": en,
            "coverage_level": coverage_level,
        }
        out.update(extra)
        return out


__all__ = [
    "ARTIFACT_OCR",
    "ARTIFACT_SHOTS",
    "ARTIFACT_TIMEBASE",
    "COVERAGE_INDEXED",
    "COVERAGE_NONE",
    "GRAPH_ARTIFACTS",
    "MAX_LIMIT",
    "Catalogue",
]
