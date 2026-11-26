#!/usr/bin/env python3
"""Agent 黄金路径/档位评测（011 T124）。

输入是冻结用例与回放结果；默认不调用模型。没有预测时明确输出 `not_run`，
不生成“通过率”。指标只覆盖它真正能看到的东西：档位、确认状态、证据覆盖、
答案非空、引用可解析。
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
DEFAULT_FROZEN = REPO / "eval/agent/frozen_v0.json"


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def evaluate(frozen: dict, predictions_dir: Path | None) -> dict:
    cases = frozen.get("cases") or []
    if predictions_dir is None:
        return {
            "status": "not_run",
            "cases": len(cases),
            "reason": "no predictions directory; replay mode required",
            "note": {
                "zh": "没有回放结果时不计算通过率；请用 --predictions 指向每例一个 JSON 的目录。",
                "en": "No pass rate is computed without replay results; point --predictions at one JSON per case.",
            },
        }
    rows = []
    for case in cases:
        case_id = case.get("case_id") or ""
        path = predictions_dir / f"{case_id}.json"
        if not path.is_file():
            rows.append({"case_id": case_id, "status": "missing"})
            continue
        payload = _load(path)
        result = payload.get("result") if isinstance(payload.get("result"), dict) else payload
        answer = result.get("answer") or {}
        coverage = answer.get("evidence_coverage") or {}
        citations = answer.get("citations") or []
        rows.append({
            "case_id": case_id,
            "status": "ok",
            "expected_ladder": case.get("expected_ladder"),
            "actual_ladder": (result.get("ladder") or {}).get("level"),
            "ladder_match": (result.get("ladder") or {}).get("level") == case.get("expected_ladder"),
            "confirmation_match": bool(result.get("requires_confirmation")) == bool(
                case.get("expect_confirmation")),
            "coverage_match": coverage.get("level") == case.get("evidence_coverage"),
            "answer_nonempty": bool((answer.get("text") or {}).get("zh")
                                    or (answer.get("text") or {}).get("en")),
            "citations_accessible": all(bool(c.get("accessible")) for c in citations),
            "expected_status": case.get("expected_status"),
            "actual_status": result.get("status"),
            "status_match": (not case.get("expected_status")
                             or result.get("status") == case.get("expected_status")),
        })
    ok = [row for row in rows if row.get("status") == "ok"]
    def rate(key: str) -> float:
        return round(sum(1 for row in ok if row.get(key)) / len(ok), 4) if ok else 0.0
    return {
        "status": "ok" if ok else "empty",
        "cases": len(cases),
        "measured": len(ok),
        "metrics": {
            "ladder_match": rate("ladder_match"),
            "confirmation_match": rate("confirmation_match"),
            "coverage_match": rate("coverage_match"),
            "answer_nonempty": rate("answer_nonempty"),
            "citations_accessible": rate("citations_accessible"),
            "status_match": rate("status_match"),
        },
        "rows": rows,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--frozen", default=str(DEFAULT_FROZEN))
    parser.add_argument("--predictions", default="")
    parser.add_argument("--out", default="")
    args = parser.parse_args(argv)
    frozen = _load(Path(args.frozen))
    result = evaluate(frozen, Path(args.predictions) if args.predictions else None)
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if result["status"] == "ok" else 2


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
