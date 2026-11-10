"""BUILD 目录的持久化（033 · T024）。

一份目录 = 一段视频的 `catalog.json`：

```json
{
  "schema": "panoptes.catalog/v1",
  "catalog_version": 3,
  "video_id": "v_xxx",
  "created_at": "2026-11-10T10:00:00Z",
  "updated_at": "2026-11-10T10:12:00Z",
  "stages": {"timebase": {"stage": "timebase", "key": "…", "status": "ready", …}},
  "quality": {"timebase": {"ok": true, "checks": […], "checked_at": "…"}}
}
```

三条纪律：

1. **原子写**：临时文件 + `os.replace`，读者绝不看到半截 JSON；
2. **坏文件不覆盖**：读到坏 JSON / 未知 schema 直接抛 `CatalogCorruptError`，`save()`
   同样拒绝覆盖——修复必须是人的显式动作（`reset(force=True)`），不能靠"再跑一次
   就当没事"；`reset` 是唯一绕过坏文件检查的入口，所以必须 `force=True`；
3. **状态与质量同源**：每个 stage 的当前记录与它的最近一份质量报告一起替换；
   阶段变 `failed`/`stale` 时旧报告会被移除（旧结论已失效，不能继续被当成通过）。

并发：**同一实例内**用 `threading.RLock` 串行化读写（含 `run_stage` 执行期间——
一个目录应只有一个写者，长任务期间别指望别的线程还能读）；**跨进程不做锁**，
这条边界写在这里，而不是假装支持多进程同时 BUILD。
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from .stages import (
    Clock,
    GateFn,
    StageRecord,
    StageRun,
    StageStatus,
    coerce_status,
    run_stage as stage_run,
    should_run as stage_should_run,
    utc_now,
)

#: 目录文件名（放在调用方给的目录里，如 `var/catalog/<video_id>/catalog.json`）。
CATALOG_FILENAME = "catalog.json"
#: 目录 schema。改结构必须换版本号；旧版本读到新 schema 直接报错，不猜。
DOC_SCHEMA = "panoptes.catalog/v1"


class CatalogError(Exception):
    """目录读写错误基类。"""


class CatalogCorruptError(CatalogError):
    """目录文件坏了（非法 JSON / 未知 schema / 记录不成形）。**不允许被静默覆盖**。"""


def _replace(src: str | os.PathLike[str], dst: str | os.PathLike[str]) -> None:
    """抽一层只为可测：测试里注入 `os.replace` 失败，验证原文件完好、临时文件被清掉。"""
    os.replace(src, dst)


@dataclass(frozen=True)
class CatalogDoc:
    """一份 BUILD 目录（不可变容器；只承载状态，不承载产物本体）。"""

    video_id: str
    catalog_version: int = 0
    stages: Mapping[str, StageRecord] = field(default_factory=dict)
    quality: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    created_at: str = ""
    updated_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": DOC_SCHEMA,
            "catalog_version": int(self.catalog_version),
            "video_id": self.video_id,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "stages": {name: self.stages[name].to_dict() for name in sorted(self.stages)},
            "quality": {name: dict(self.quality[name]) for name in sorted(self.quality)},
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any], *, source: str = "") -> "CatalogDoc":
        """从 JSON 还原；任何不成形的地方都抛 `CatalogCorruptError`（带文件位置）。"""
        where = f"（{source}）" if source else ""
        if not isinstance(data, Mapping):
            raise CatalogCorruptError(f"目录顶层必须是对象{where}，收到 {type(data).__name__}")
        schema = str(data.get("schema") or "")
        if schema != DOC_SCHEMA:
            raise CatalogCorruptError(
                f"目录 schema 未知：{schema!r}，期望 {DOC_SCHEMA}{where}；不猜新格式")
        version = data.get("catalog_version", 0)
        if isinstance(version, bool) or not isinstance(version, int) or version < 0:
            raise CatalogCorruptError(f"catalog_version 必须是非负整数{where}，收到 {version!r}")
        raw_stages = data.get("stages") or {}
        if not isinstance(raw_stages, Mapping):
            raise CatalogCorruptError(f"stages 必须是对象{where}")
        stages: dict[str, StageRecord] = {}
        for raw_name, raw_record in raw_stages.items():
            name = str(raw_name or "").strip()
            if not name:
                raise CatalogCorruptError(f"stages 里有空名字{where}")
            try:
                record = StageRecord.from_dict(raw_record)
            except (TypeError, ValueError) as exc:
                raise CatalogCorruptError(f"stage {name!r} 记录无效{where}：{exc}") from exc
            if record.stage != name:
                raise CatalogCorruptError(
                    f"stage 键 {name!r} 与记录里的 stage {record.stage!r} 不一致{where}")
            stages[name] = record
        raw_quality = data.get("quality") or {}
        if not isinstance(raw_quality, Mapping):
            raise CatalogCorruptError(f"quality 必须是对象{where}")
        quality: dict[str, Mapping[str, Any]] = {}
        for raw_name, raw_report in raw_quality.items():
            name = str(raw_name or "").strip()
            if not name or not isinstance(raw_report, Mapping):
                raise CatalogCorruptError(f"quality {name!r} 必须是对象{where}")
            quality[name] = dict(raw_report)
        return cls(
            video_id=str(data.get("video_id") or ""),
            catalog_version=version,
            stages=stages,
            quality=quality,
            created_at=str(data.get("created_at") or ""),
            updated_at=str(data.get("updated_at") or ""),
        )


class CatalogStore:
    """一段视频的目录读写。所有公开方法都在实例锁内完成（"读-改-写"不会被撕开）。"""

    def __init__(self, root: str | Path, *, video_id: str = "",
                 clock: Clock | None = None) -> None:
        self.root = Path(root)
        self.video_id = str(video_id or self.root.name or self.root.as_posix())
        self.path = self.root / CATALOG_FILENAME
        self._clock = clock or utc_now
        self._lock = threading.RLock()

    # -- 读 -------------------------------------------------------------
    @property
    def exists(self) -> bool:
        return self.path.is_file()

    @property
    def catalog_version(self) -> int:
        return self.load().catalog_version

    def load(self) -> CatalogDoc:
        """读目录；文件不存在返回空目录（`catalog_version=0`），坏文件抛错。"""
        with self._lock:
            return self._load_or_empty()

    def stage(self, stage: str) -> StageRecord | None:
        name = str(stage or "").strip()
        if not name:
            raise ValueError("stage 不能为空")
        with self._lock:
            return self._load_or_empty().stages.get(name)

    def records(self) -> dict[str, StageRecord]:
        with self._lock:
            return dict(self._load_or_empty().stages)

    def statuses(self) -> dict[str, str]:
        with self._lock:
            return {name: record.status.value
                    for name, record in sorted(self._load_or_empty().stages.items())}

    def should_run(self, stage: str, key: str) -> bool:
        """这条 stage 在当前键下要不要跑（语义见 `stages.should_run`）。"""
        name = str(stage or "").strip()
        if not name:
            raise ValueError("stage 不能为空")
        if not str(key or "").strip():
            raise ValueError("key 不能为空：没有幂等键就无法判断能否跳过")
        with self._lock:
            return stage_should_run(self._load_or_empty().stages.get(name), key)

    # -- 写 -------------------------------------------------------------
    def save(self, doc: CatalogDoc) -> CatalogDoc:
        """整份写回：`catalog_version` 只增不减；坏文件时拒绝覆盖。"""
        with self._lock:
            if not isinstance(doc, CatalogDoc):
                raise TypeError(f"save 只接受 CatalogDoc，收到 {type(doc).__name__}")
            existing = self._load_or_empty()  # 坏文件在这里就报错，绝不覆盖
            if doc.video_id and doc.video_id != self.video_id:
                raise ValueError(
                    f"目录归属不一致：{doc.video_id!r} != {self.video_id!r}（疑似写错视频目录）")
            for name, record in doc.stages.items():
                if not isinstance(record, StageRecord):
                    raise TypeError(f"stages[{name!r}] 必须是 StageRecord")
                if name != record.stage:
                    raise ValueError(f"stages 键 {name!r} 与记录 stage {record.stage!r} 不一致")
            now = self._clock()
            new = replace(
                doc,
                video_id=self.video_id,
                catalog_version=max(int(doc.catalog_version), int(existing.catalog_version)) + 1,
                created_at=doc.created_at or existing.created_at or now,
                updated_at=now,
            )
            self._write_doc(new)
            return new

    def mark(self, stage: str, *, status: str | StageStatus, key: str = "", version: str = "",
             error: str = "", stale_reason: str = "", quality: Mapping[str, Any] | None = None,
             meta: Mapping[str, Any] | None = None, attempts: int | None = None,
             started_at: str = "", finished_at: str = "") -> StageRecord:
        """写入/替换一个 stage 的当前记录（整条替换：未给的字符串字段即清空；
        `attempts`/`meta` 未给时沿用旧记录，避免重跑莫名丢计数与自留字段）。

        硬约束：`ready` 必须带幂等键；`failed` 必须带 error——这两条是"跳过"与
        "失败不能伪装完成"的地基，宁可报错也不写一条不可判定的记录。
        """
        name = str(stage or "").strip()
        if not name:
            raise ValueError("mark 需要 stage 名称")
        state = coerce_status(status)
        key_text = str(key or "").strip()
        error_text = str(error or "").strip()
        if state is StageStatus.READY and not key_text:
            raise ValueError("ready 必须带幂等键（否则无法判断下次能否跳过）")
        if state is StageStatus.FAILED and not error_text:
            raise ValueError("failed 必须带 error（失败不能无原因）")
        with self._lock:
            doc = self._load_or_empty()
            existing = doc.stages.get(name)
            now = self._clock()
            attempt_count = existing.attempts if existing is not None else 0
            if attempts is not None:
                if isinstance(attempts, bool) or not isinstance(attempts, int) or attempts < 0:
                    raise ValueError(f"attempts 必须是非负整数，收到 {attempts!r}")
                attempt_count = attempts
            record = StageRecord(
                stage=name,
                key=key_text,
                version=str(version or ""),
                status=state,
                error=error_text,
                attempts=attempt_count,
                started_at=str(started_at or (existing.started_at if existing else now)),
                finished_at=str(finished_at or ("" if state is StageStatus.BUILDING else now)),
                stale_reason=str(stale_reason or ""),
                quality=dict(quality) if quality is not None else None,
                meta=dict(meta) if meta is not None else (dict(existing.meta) if existing else {}),
            )
            self._put_record(record)
            return record

    def invalidate(self, stage: str, reason: str = "") -> StageRecord | None:
        """把已建的 stage 标成 `stale`（上游/参数变更后调用）；未知 stage 返回 None。"""
        name = str(stage or "").strip()
        if not name:
            raise ValueError("invalidate 需要 stage 名称")
        with self._lock:
            existing = self._load_or_empty().stages.get(name)
            if existing is None:
                return None
            return self.mark(
                name,
                status=StageStatus.STALE,
                key=existing.key,
                version=existing.version,
                attempts=existing.attempts,
                started_at=existing.started_at,
                stale_reason=reason,
                meta=existing.meta,
            )

    def run_stage(self, stage: str, key: str, fn: Callable[[], Any], *,
                  version: str = "", gate: GateFn | None = None) -> StageRun:
        """断点续跑：命中幂等则跳过；否则先落 `building` 再执行，结束落 `ready`/`failed`。"""
        name = str(stage or "").strip()
        if not name:
            raise ValueError("run_stage 需要 stage 名称")
        with self._lock:
            doc = self._load_or_empty()
            run = stage_run(
                doc.stages.get(name), key, fn,
                stage=name,
                version=version,
                gate=gate,
                clock=self._clock,
                on_start=lambda record: self._put_record(record),
            )
            if not run.skipped:
                self._put_record(run.record)
            return run

    def reset(self, *, force: bool = False) -> CatalogDoc:
        """清空目录（坏文件的人工恢复入口）。**唯一**绕过坏文件检查的写入。"""
        with self._lock:
            if not force:
                raise CatalogError("reset 会丢弃整个目录；确认要清空请传 force=True")
            fresh = CatalogDoc(video_id=self.video_id)
            self._write_doc(fresh)
            return fresh

    # -- 质量与覆盖 -------------------------------------------------------
    def quality_report(self, stage: str = "") -> dict[str, Any]:
        """质量报告：给 stage 名返回该 stage 最近一份；不给则汇总全目录（双语）。"""
        name = str(stage or "").strip()
        with self._lock:
            doc = self._load_or_empty()
            if name:
                record = doc.stages.get(name)
                report = doc.quality.get(name)
                status = record.status.value if record is not None else "missing"
                if not report:
                    return {
                        "ok": False, "stage": name, "status": status,
                        "checks": [], "failed": [], "checked_at": "",
                        "summary_zh": f"阶段 {name} 还没有质量报告：未验证不等于通过",
                        "summary_en": f"stage {name} has no quality report yet; "
                                      "unverified is not passed",
                    }
                out = dict(report)
                out.setdefault("stage", name)
                out.setdefault("status", status)
                return out
            reports = {stage_name: dict(report)
                       for stage_name, report in sorted(doc.quality.items())}
            # 任何已登记但没有质量报告的 stage 都算"缺报告"：没通过质量门的阶段
            # （含 failed/stale/building）同样不能算"质量已验证"。
            missing = [stage_name for stage_name in sorted(doc.stages)
                       if stage_name not in reports]
            bad = [stage_name for stage_name, report in reports.items() if not report.get("ok")]
            failed_checks = {stage_name: list(reports[stage_name].get("failed") or [])
                             for stage_name in bad}
            ok = bool(reports) and not bad and not missing
            checked_at = max((str(report.get("checked_at") or "")
                              for report in reports.values()), default="")
            parts_zh: list[str] = []
            parts_en: list[str] = []
            if bad:
                parts_zh.append(f"未通过：{'、'.join(bad)}")
                parts_en.append(f"failed: {', '.join(bad)}")
            if missing:
                parts_zh.append(f"缺报告：{'、'.join(missing)}")
                parts_en.append(f"missing reports: {', '.join(missing)}")
            if not reports:
                summary_zh = "还没有任何质量报告：未验证不等于通过"
                summary_en = "no quality report yet: unverified is not passed"
            elif ok:
                summary_zh = f"质量报告齐备：{len(reports)} 个阶段均通过"
                summary_en = f"quality reports complete: all {len(reports)} stages passed"
            else:
                summary_zh = "；".join(parts_zh) or "质量报告不完整"
                summary_en = "; ".join(parts_en) or "quality reports are incomplete"
            return {
                "ok": ok,
                "stages": reports,
                "failed_checks": failed_checks,
                "missing_reports": missing,
                "checked_at": checked_at,
                "summary_zh": summary_zh,
                "summary_en": summary_en,
            }

    def coverage(self, required: Sequence[str] | None = None) -> dict[str, Any]:
        """**阶段级**覆盖：哪些必需 stage 已 ready / 失败 / 过期 / 缺失（双语摘要）。

        注意口径：这不是"每 1 秒覆盖等级"的六分区账本（那本账在
        `agent/loop/coverage.py`，按时间轴记录 inspected/measured/sampled/indexed/
        failed）。把阶段级覆盖当时间轴覆盖会夸大结论，两者不能混用。
        """
        with self._lock:
            doc = self._load_or_empty()
            statuses = {name: record.status.value
                        for name, record in sorted(doc.stages.items())}
            if required is None:
                wanted = sorted(doc.stages)
            else:
                wanted = []
                for item in required:
                    name = str(item or "").strip()
                    if name and name not in wanted:
                        wanted.append(name)
            buckets: dict[str, list[str]] = {
                "ready": [], "failed": [], "stale": [], "building": [], "missing": [],
            }
            for name in wanted:
                record = doc.stages.get(name)
                buckets["missing" if record is None else record.status.value].append(name)
            ready = len(buckets["ready"])
            ratio = round(ready / len(wanted), 4) if wanted else 0.0
            complete = bool(wanted) and ready == len(wanted)
            if not wanted:
                summary_zh = "目录为空：还没有任何阶段建过（不能据此说视频已建档）"
                summary_en = ("the catalog is empty: no stage has been built yet "
                              "(that is not evidence the video is indexed)")
            elif complete:
                summary_zh = (f"目录已建齐：{len(wanted)} 个必需阶段均为 ready"
                              f"（目录版本 {doc.catalog_version}）")
                summary_en = (f"catalog complete: all {len(wanted)} required stages are ready "
                              f"(catalog version {doc.catalog_version})")
            else:
                gaps_zh: list[str] = []
                gaps_en: list[str] = []
                for lane, label_zh, label_en in (
                    ("failed", "失败", "failed"),
                    ("stale", "过期", "stale"),
                    ("building", "在建", "building"),
                    ("missing", "缺失", "missing"),
                ):
                    if buckets[lane]:
                        gaps_zh.append(f"{label_zh} {len(buckets[lane])} 项（{'、'.join(buckets[lane])}）")
                        gaps_en.append(f"{label_en} {len(buckets[lane])} ({', '.join(buckets[lane])})")
                summary_zh = f"目录未建齐：{ready}/{len(wanted)} 项 ready；" + "；".join(gaps_zh)
                summary_en = (f"catalog incomplete: {ready}/{len(wanted)} ready; "
                              + "; ".join(gaps_en))
            return {
                "video_id": doc.video_id or self.video_id,
                "catalog_version": int(doc.catalog_version),
                "stages": statuses,
                "required": wanted,
                "ready": buckets["ready"],
                "failed": buckets["failed"],
                "stale": buckets["stale"],
                "building": buckets["building"],
                "missing": buckets["missing"],
                "complete": complete,
                "ratio": ratio,
                "summary_zh": summary_zh,
                "summary_en": summary_en,
            }

    # -- 内部 -----------------------------------------------------------
    def _load_or_empty(self) -> CatalogDoc:
        if not self.path.is_file():
            return CatalogDoc(video_id=self.video_id)
        return self._read_doc()

    def _read_doc(self) -> CatalogDoc:
        try:
            raw = self.path.read_text(encoding="utf-8")
        except OSError as exc:
            raise CatalogError(f"读不了目录文件 {self.path}：{exc}") from exc
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise CatalogCorruptError(
                f"目录文件不是合法 JSON（{self.path}，偏移 {exc.pos}）："
                "拒绝覆盖，需人工修复或 reset(force=True)") from exc
        return CatalogDoc.from_dict(payload, source=str(self.path))

    def _put_record(self, record: StageRecord) -> CatalogDoc:
        """替换一条 stage 记录并同步它的质量报告（同一事务内写一次文件）。"""
        with self._lock:
            doc = self._load_or_empty()
            stages = dict(doc.stages)
            stages[record.stage] = record
            quality = dict(doc.quality)
            if record.quality is not None:
                quality[record.stage] = dict(record.quality)
            else:
                # 这次运行没有质量报告（或失败/过期）→ 旧报告不得继续被当成通过。
                quality.pop(record.stage, None)
            now = self._clock()
            new = CatalogDoc(
                video_id=doc.video_id or self.video_id,
                catalog_version=int(doc.catalog_version) + 1,
                stages=stages,
                quality=quality,
                created_at=doc.created_at or now,
                updated_at=now,
            )
            self._write_doc(new)
            return new

    def _write_doc(self, doc: CatalogDoc) -> None:
        payload = json.dumps(doc.to_dict(), ensure_ascii=False, indent=2) + "\n"
        self.root.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=str(self.root), prefix=f".{CATALOG_FILENAME}.",
                                   suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            _replace(tmp, self.path)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)


__all__ = [
    "CATALOG_FILENAME",
    "DOC_SCHEMA",
    "CatalogCorruptError",
    "CatalogDoc",
    "CatalogError",
    "CatalogStore",
]
