"""运行产物：目录布局、JSONL 追加、原子 `summary.json`、收尾断言与回放。

**产物是唯一事实源**（引擎子进程拿不到 DB 凭证）。因此：
- 每次写入都过契约校验（pydantic），写坏 shape 比不写更糟；
- `summary.json` 原子替换，崩溃不会留下半份 JSON；
- 收尾断言：总额 = 明细、`succeeded` 不得有未完成节点、未完成不得写成成功；
- `replay()` 按 `plan_hash` + 产物重建证据集，供 `superpod trace` 与集成测试使用。
"""

from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from typing import Any

from .contracts import (AnalysisTask, ConflictRecord, CoverageLedger, SuperpodPlan,
                        SuperpodRun, WorkerResult)


class ArtifactError(RuntimeError):
    """产物内部不一致（不得带着它宣告成功）。"""


class ProgressWriter:
    """引擎阶段进度（扁平 JSONL）：平台按阶段顺序归一，未发终态的阶段视为未完成。"""

    def __init__(self, path: str | Path | None) -> None:
        self.path = Path(path) if path else None
        self._lock = threading.Lock()

    def emit(self, stage: str, state: str, note: str = "", *,
             facts: dict | None = None, decision: dict | None = None) -> None:
        if self.path is None:
            return
        row: dict[str, Any] = {"stage": stage, "state": state, "ts": round(time.time(), 3),
                               "note": note}
        if facts:
            row["facts"] = facts
        if decision:
            row["decision"] = decision
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")


class RunArtifacts:
    """`<out>/superpod/` 下的读写。"""

    def __init__(self, out_dir: str | Path, run_id: str) -> None:
        self.out_dir = Path(out_dir)
        self.run_id = run_id
        self.root = self.out_dir / "superpod"
        self._lock = threading.Lock()

    # -- 路径与基础读写 ---------------------------------------------------
    def prepare(self) -> None:
        (self.root / "artifacts").mkdir(parents=True, exist_ok=True)

    def path(self, name: str) -> Path:
        return self.root / name

    def write_json(self, name: str, payload: dict) -> Path:
        self.root.mkdir(parents=True, exist_ok=True)
        target = self.path(name)
        tmp = target.with_suffix(target.suffix + ".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, target)
        return target

    def append_jsonl(self, name: str, payload: dict) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        line = json.dumps(payload, ensure_ascii=False)
        with self._lock:
            with self.path(name).open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")

    def read_json(self, name: str) -> dict | None:
        try:
            return json.loads(self.path(name).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def read_jsonl(self, name: str) -> list[dict]:
        try:
            lines = self.path(name).read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            return []
        out: list[dict] = []
        for line in lines:
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if isinstance(row, dict):
                out.append(row)
        return out

    @staticmethod
    def _dump(model) -> dict:
        return model.model_dump(mode="json", exclude_none=True, by_alias=True)

    # -- 契约写入 ---------------------------------------------------------
    def write_plan(self, plan: dict) -> dict:
        validated = SuperpodPlan.model_validate(plan)
        payload = self._dump(validated)
        # 必填但允许 null 的字段不能被 exclude_none 删掉（否则契约回读失败）。
        payload.setdefault("estimated", {}).setdefault("usd", None)
        self.write_json("plan.json", payload)
        return payload

    def write_summary(self, summary: dict) -> dict:
        validated = SuperpodRun.model_validate(summary)
        payload = self._dump(validated)
        # 必填但允许 null 的字段不能被 exclude_none 删掉（否则契约回读失败）。
        payload.setdefault("cost_total", None)
        payload.setdefault("first_evidence_at", None)
        payload.setdefault("estimated", {}).setdefault("usd", None)
        payload.setdefault("versions", {}).setdefault("seed", None)
        self.write_json("summary.json", payload)
        return payload

    def append_result(self, result: dict) -> dict:
        validated = WorkerResult.model_validate(result)
        payload = self._dump(validated)
        # `cost.amount` 必填且允许 null；exclude_none 会删掉它。
        payload.setdefault("cost", {}).setdefault("amount", None)
        self.append_jsonl("results.jsonl", payload)
        return payload

    def append_task(self, task: dict) -> dict:
        validated = AnalysisTask.model_validate(task)
        payload = self._dump(validated)
        self.append_jsonl("tasks.jsonl", payload)
        return payload

    def append_conflict(self, record: dict) -> dict:
        validated = ConflictRecord.model_validate(record)
        payload = self._dump(validated)
        self.append_jsonl("conflicts.jsonl", payload)
        return payload

    def write_coverage(self, ledger: dict) -> dict:
        validated = CoverageLedger.model_validate(ledger)
        payload = self._dump(validated)
        self.write_json("coverage.json", payload)
        return payload

    def write_costs(self, summary: dict) -> dict:
        self.write_json("costs.json", summary)
        return summary

    # -- 读与回放 ---------------------------------------------------------
    def load(self) -> dict:
        return {
            "plan": self.read_json("plan.json"),
            "summary": self.read_json("summary.json"),
            "coverage": self.read_json("coverage.json"),
            "costs": self.read_json("costs.json"),
            "tasks": self.read_jsonl("tasks.jsonl"),
            "results": self.read_jsonl("results.jsonl"),
            "events": self.read_jsonl("events.jsonl"),
            "conflicts": self.read_jsonl("conflicts.jsonl"),
            "claims": self.read_json("claims.json") or {},
        }

    def replay(self) -> dict:
        """按产物重建证据集；确定性 worker 的结果必须逐字相同（SC-009）。"""
        data = self.load()
        deterministic = [r for r in data["results"] if r.get("deterministic")]
        nondeterministic = [r for r in data["results"] if not r.get("deterministic")]
        return {
            "run_id": self.run_id,
            "plan_hash": (data["plan"] or {}).get("plan_hash"),
            "results": data["results"],
            "evidence_ids": sorted(r.get("result_id", "") for r in deterministic),
            "nondeterministic_ids": sorted(r.get("result_id", "") for r in nondeterministic),
            "coverage": data["coverage"],
            "claims": data["claims"],
            "complete": bool(data["summary"]),
        }

    # -- 收尾断言 ---------------------------------------------------------
    def finalize_checks(self, summary: dict, *, cost_ledger=None) -> None:
        status = summary.get("status")
        if cost_ledger is not None:
            cost_ledger.assert_balanced()
        tasks = self.read_jsonl("tasks.jsonl")
        unfinished = [t for t in tasks if t.get("state") in ("pending", "ready", "running")]
        bad = [t for t in tasks if t.get("state") in ("failed", "skipped")]
        if status == "succeeded" and (unfinished or bad):
            raise ArtifactError(
                f"succeeded with unfinished/failed nodes: "
                f"{[t.get('node_id') for t in unfinished + bad][:5]}")
        if status == "succeeded" and summary.get("degradations"):
            raise ArtifactError("succeeded cannot carry degradations")
        coverage = self.read_json("coverage.json") or {}
        if coverage and status in ("succeeded", "partial"):
            total = sum(float((coverage.get("by_scope") or {}).get(kind, {}).get("unscanned_pct", 0))
                        for kind in ("video", "segment", "window", "frame"))
            if total > 0 and not coverage.get("entries"):
                raise ArtifactError("coverage claims gaps without entries")
