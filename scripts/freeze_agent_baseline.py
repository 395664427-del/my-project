#!/usr/bin/env python3
"""冻结 Agent 基线（011 plan Phase 0 / T031）。

`gt_v2` 只有 5 段视频，**不足以**单独支撑 SC-005（100 条检索查询）、SC-015（黄金
路径任务集）与 SC-016（证据覆盖）。本脚本因此输出“已有什么 + 还缺什么”，
不会把 5 段种子冒充成达标基线。
"""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[1]
DEFAULT_GT = REPO / "eval/seed/gt_v2.yaml"
DEFAULT_OUT = REPO / "eval/agent_baseline.json"
DEFAULT_QUERIES = REPO / "eval/agent/queries.jsonl"


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _load_tasks(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    tasks = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            tasks.append(json.loads(line))
        except ValueError:
            continue
    return tasks


def freeze(gt_path: Path, out_path: Path, queries_path: Path) -> dict:
    gt = yaml.safe_load(gt_path.read_text(encoding="utf-8")) if gt_path.is_file() else {}
    videos = gt.get("videos") or []
    queries = _load_tasks(queries_path)
    payload = {
        "baseline_id": "agent_frozen_v0",
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "sources": {
            "gt_v2": {"path": str(gt_path.relative_to(REPO)), "sha256": _sha(gt_path),
                      "videos": len(videos)} if gt_path.is_file() else {"path": "", "videos": 0},
            "queries": {"path": str(queries_path.relative_to(REPO)),
                        "count": len(queries),
                        "sha256": _sha(queries_path)} if queries_path.is_file() else {},
        },
        "seed_videos": [{
            "file": video.get("file"), "alias": video.get("alias"),
            "events": len(video.get("events") or []),
        } for video in videos],
        "coverage": {
            "simple_questions": len([q for q in queries if q.get("kind") == "simple_question"]),
            "search_queries": len([q for q in queries if q.get("kind") == "search"]),
            "golden_paths": len([q for q in queries if q.get("kind") == "golden_path"]),
            "required_sc005_queries": 100,
            "required_sc015_golden_paths": 20,
        },
        "sufficient": {
            "SC-005": len([q for q in queries if q.get("kind") == "search"]) >= 100,
            "SC-015": len([q for q in queries if q.get("kind") == "golden_path"]) >= 20,
            "SC-016": len([q for q in queries if q.get("evidence_coverage")]) >= 20,
        },
        "note": {
            "zh": "gt_v2 的 5 段种子只够做回归对照，不能单独证明检索召回/任务成功率/证据覆盖达标；缺项见 coverage。",
            "en": "The five gt_v2 seeds are enough for regression comparison only; they cannot alone prove recall/task-success/coverage. See coverage for missing sets.",
        },
        "performance": {
            "status": "not_measured",
            "reason": {
                "zh": "默认 CI 不发起计费模型调用；A0/A1/A3 的 p95 时延需要在真实网关与冻结任务集上测。",
                "en": "Default CI makes no billable model calls; A0/A1/A3 p95 latency must be measured on a real gateway and frozen task set.",
            },
            "targets": {"A0_p95_s": 10, "A1_p95_s": 10, "A2_p95_s": 30,
                        "A3_plan_preview_p95_s": 5},
        },
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8")
    return payload


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--gt", default=str(DEFAULT_GT))
    parser.add_argument("--queries", default=str(DEFAULT_QUERIES))
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    args = parser.parse_args(argv)
    payload = freeze(Path(args.gt), Path(args.out), Path(args.queries))
    print(json.dumps({"out": args.out, "sufficient": payload["sufficient"]},
                     ensure_ascii=False))
    return 0 if all(payload["sufficient"].values()) else 2


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
