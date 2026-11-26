"""T128：033 最小 GT 清单校验与（未来）评分入口。

当前只做**结构与可用性**检查：`unannotated` 的用例不得进入评分分母。
评分执行器尚未接入（需要逐用例跑 agent），`--score` 会明确失败而不是打印假分数。
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
MANIFEST = REPO / "specs/033-agent-capability-system/gt/manifest.json"
KINDS = ("handover", "repeat", "duration", "film", "audio")
REQUIRED = ("id", "kind", "video", "interval", "expectation", "source", "status")
STATUSES = ("annotated", "unannotated")


def load(path: Path = MANIFEST) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("schema_version") != "gt-033/1":
        raise ValueError("schema_version 必须是 gt-033/1")
    cases = data.get("cases")
    if not isinstance(cases, list) or not cases:
        raise ValueError("cases 必须是非空数组")
    seen: set[str] = set()
    for case in cases:
        missing = [key for key in REQUIRED if key not in case]
        if missing:
            raise ValueError(f"{case.get('id')}: missing {missing}")
        if case["id"] in seen:
            raise ValueError(f"duplicate id: {case['id']}")
        seen.add(case["id"])
        if case["kind"] not in KINDS:
            raise ValueError(f"{case['id']}: kind 必须是 {KINDS}")
        if case["status"] not in STATUSES:
            raise ValueError(f"{case['id']}: status 必须是 {STATUSES}")
        window = case["interval"] or {}
        start, end = float(window.get("start_s", -1)), float(window.get("end_s", -1))
        if start < 0 or end <= start:
            raise ValueError(f"{case['id']}: interval 必须 0 <= start < end")
        expectation = case["expectation"] or {}
        if not str(expectation.get("zh") or "").strip():
            raise ValueError(f"{case['id']}: expectation.zh 必填")
    return data


def summarize(data: dict) -> dict:
    counts = {kind: 0 for kind in KINDS}
    usable = 0
    for case in data["cases"]:
        counts[case["kind"]] += 1
        if case["status"] == "annotated":
            usable += 1
    return {"total": len(data["cases"]), "per_kind": counts, "usable": usable,
            "unannotated": len(data["cases"]) - usable}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="033 GT 清单校验")
    parser.add_argument("--manifest", default=str(MANIFEST))
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--score", action="store_true", help="评分（执行器未接）")
    args = parser.parse_args(argv)
    try:
        data = load(Path(args.manifest))
    except (OSError, ValueError) as exc:
        print(f"invalid manifest: {exc}")
        return 1
    summary = summarize(data)
    if args.score:
        print("scoring not wired yet: run the agent per case first; refusing to print fake scores")
        return 2
    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        print(f"cases={summary['total']} usable={summary['usable']} "
              f"unannotated={summary['unannotated']} kind={summary['per_kind']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
