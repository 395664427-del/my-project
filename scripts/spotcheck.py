#!/usr/bin/env python3
"""五类人工抽检：确定性抽样 + 结果汇总（033 T110 / FR-105）。

覆盖 SC-021（实例重复计数）、SC-023（"第 N 次"序号引用）、SC-024（自然人表述）、
SC-025（抽样段否定结论）、SC-027（否定措辞-证据等级一致）。协议正文见
`docs/upgrade-v2/spotcheck-protocol.md`。

两个子命令：

    # 1) 从 cases.jsonl 抽样本，生成待填的 sheet.json（同 seed + 同 cases = 同输出）
    .venv/bin/python scripts/spotcheck.py new --cases cases.jsonl \
        --per-sc 20 --seed 7 --out sheet.json

    # 2) 判定人填完后汇总（pass/fail/未测；未测永远不算通过）
    .venv/bin/python scripts/spotcheck.py score --sheet sheet.json --out result.json

抽样：按 `scene` / `source` 分层，层内用 `random.Random(f"{seed}|{sc}")` 抽样，
配额按最大余数法分配；`--per-sc` 缺省时用协议默认样本量（20/20/50/30/30）。
`sheet.json` 不写时间戳、不写绝对路径以外的易变信息，因此可逐字节复现。

评分：`sc_met` 只有在"样本数达到要求 + 0 fail + 0 未测 + 0 不可审计"时才为 true。
未知 verdict、缺判定人、缺判定证据一律按"不可计入通过"处理，绝不升级成通过。

退出码：0 = 通过；1 = 未通过/未测/样本不足；2 = 输入错误。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import sys
from pathlib import Path
from typing import Any

SHEET_SCHEMA = "spotcheck-sheet/1"
RESULT_SCHEMA = "spotcheck-result/1"
TOOL_VERSION = "1.0"

#: 五类抽检的默认样本量与抽样单位（协议 §1；`--per-sc` 可覆盖）。
CATEGORIES: dict[str, dict[str, Any]] = {
    "SC-021": {"name_zh": "实例重复计数", "unit": "instance", "default_n": 20},
    "SC-023": {"name_zh": "序号引用命中", "unit": "reference", "default_n": 20},
    "SC-024": {"name_zh": "自然人表述", "unit": "text", "default_n": 50},
    "SC-025": {"name_zh": "抽样段否定结论", "unit": "segment", "default_n": 30},
    "SC-027": {"name_zh": "措辞-等级一致", "unit": "segment", "default_n": 30},
}
VALID_VERDICTS = ("pass", "fail", "untested")


class SpotcheckError(RuntimeError):
    """输入/结构错误（退出码 2）。"""


# ---------------------------------------------------------------------------
# 读入
# ---------------------------------------------------------------------------
def _read_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise SpotcheckError(f"文件不存在: {path}")
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SpotcheckError(f"JSON 无法解析: {path}: {exc}") from exc
    if not isinstance(payload, dict):
        raise SpotcheckError(f"顶层必须是 JSON 对象: {path}")
    return payload


def _read_cases(path: Path) -> list[dict[str, Any]]:
    """读 JSONL 案例；每行一个对象，`sc` 必须在五类里。"""
    if not path.is_file():
        raise SpotcheckError(f"cases 文件不存在: {path}")
    cases: list[dict[str, Any]] = []
    seen: set[str] = set()
    for line_no, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.strip()
        if not line:
            continue
        try:
            item = json.loads(line)
        except ValueError as exc:
            raise SpotcheckError(f"{path}:{line_no} 不是合法 JSON: {exc}") from exc
        if not isinstance(item, dict):
            raise SpotcheckError(f"{path}:{line_no} 必须是 JSON 对象")
        sc = str(item.get("sc") or "")
        if sc not in CATEGORIES:
            allowed = "/".join(CATEGORIES)
            raise SpotcheckError(f"{path}:{line_no} sc={sc!r} 不在 {allowed}")
        case_id = str(item.get("case_id") or f"{sc}#{line_no:04d}")
        if case_id in seen:
            raise SpotcheckError(f"{path}:{line_no} case_id 重复: {case_id}")
        seen.add(case_id)
        case = dict(item)
        case["sc"] = sc
        case["case_id"] = case_id
        case["scene"] = str(item.get("scene") or "unknown")
        case["source"] = str(item.get("source") or "unknown")
        case.pop("sample_id", None)
        cases.append(case)
    return cases


# ---------------------------------------------------------------------------
# 抽样（纯函数，测试可直接调用）
# ---------------------------------------------------------------------------
def _quota(counts: list[int], take: int) -> list[int]:
    """最大余数法：把 `take` 个名额按各层大小分配。"""
    total = sum(counts)
    if take <= 0 or total <= 0:
        return [0 for _ in counts]
    if take >= total:
        return list(counts)
    raw = [take * count / total for count in counts]
    quotas = [int(value) for value in raw]
    left = take - sum(quotas)
    order = sorted(range(len(counts)), key=lambda index: (-(raw[index] - quotas[index]), index))
    for index in order[:left]:
        quotas[index] += 1
    return quotas


def _stratify(cases: list[dict[str, Any]]) -> dict[tuple[str, str], list[dict[str, Any]]]:
    groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for case in cases:
        groups.setdefault((case["scene"], case["source"]), []).append(case)
    return {key: groups[key] for key in sorted(groups)}


def _sample_one(cases: list[dict[str, Any]], *, sc: str, per_sc: int, seed: int) -> tuple[list[dict], list[dict]]:
    """同一类内的分层抽样；返回 `(抽中案例, 分层记录)`。"""
    ordered = sorted(cases, key=lambda case: (case["scene"], case["source"], case["case_id"]))
    strata = _stratify(ordered)
    take = min(per_sc, len(ordered))
    quotas = _quota([len(group) for group in strata.values()], take)
    rng = random.Random(f"{seed}|{sc}")
    picked: list[dict[str, Any]] = []
    strata_rows: list[dict[str, Any]] = []
    for (scene, source), group in strata.items():
        quota = quotas[len(strata_rows)]
        chosen = rng.sample(sorted(group, key=lambda case: case["case_id"]), quota) if quota else []
        picked.extend(chosen)
        strata_rows.append(
            {
                "scene": scene,
                "source": source,
                "cases": len(group),
                "sampled": len(chosen),
                "quota": quota,
            }
        )
    picked.sort(key=lambda case: case["case_id"])
    return picked, strata_rows


def sample_sheet(cases: list[dict[str, Any]], *, per_sc: int = 0, seed: int = 7) -> dict[str, Any]:
    """把案例集抽成待判定样本表；确定性由 `(seed, cases)` 决定。"""
    by_sc: dict[str, list[dict[str, Any]]] = {sc: [] for sc in CATEGORIES}
    for case in cases:
        by_sc[case["sc"]].append(case)

    samples: list[dict[str, Any]] = []
    categories: list[dict[str, Any]] = []
    for sc, meta in CATEGORIES.items():
        pool = by_sc[sc]
        requested = int(per_sc) if per_sc else int(meta["default_n"])
        picked, strata = _sample_one(pool, sc=sc, per_sc=requested, seed=seed)
        for index, case in enumerate(picked, 1):
            row = dict(case)
            row["sample_id"] = f"{sc}-{index:03d}"
            # 判定人填写区：默认"未测"，不是默认通过。
            row.setdefault("review_evidence", None)
            row["verdict"] = "untested"
            row["reviewer"] = ""
            row["reviewed_at"] = ""
            row["note"] = ""
            row["fail_reason"] = ""
            samples.append(row)
        categories.append(
            {
                "sc": sc,
                "name_zh": meta["name_zh"],
                "unit": meta["unit"],
                "requested": requested,
                "cases": len(pool),
                "sampled": len(picked),
                "shortfall": max(0, requested - len(picked)),
                "strata": strata,
            }
        )
    return {
        "schema_version": SHEET_SCHEMA,
        "tool_version": TOOL_VERSION,
        "seed": int(seed),
        "per_sc": int(per_sc) if per_sc else None,
        "per_sc_mode": "uniform" if per_sc else "protocol_defaults",
        "categories": categories,
        "samples": samples,
    }


# ---------------------------------------------------------------------------
# 评分（纯函数，测试可直接调用）
# ---------------------------------------------------------------------------
def _has_pointer(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, (list, tuple, dict)):
        return bool(value)
    return bool(value)


def score_sheet(sheet: dict[str, Any]) -> dict[str, Any]:
    """按五类汇总 pass/fail/untested；未测与不可审计都不算通过。"""
    samples = sheet.get("samples")
    if not isinstance(samples, list):
        raise SpotcheckError("sheet.samples 必须是数组")
    categories_meta = {
        str(row.get("sc")): row
        for row in (sheet.get("categories") or [])
        if isinstance(row, dict)
    }
    rows: dict[str, dict[str, Any]] = {}
    for sc, meta in CATEGORIES.items():
        meta = categories_meta.get(sc) or {}
        rows[sc] = {
            "sc": sc,
            "name_zh": CATEGORIES[sc]["name_zh"],
            "unit": CATEGORIES[sc]["unit"],
            "requested": int(meta.get("requested") or CATEGORIES[sc]["default_n"]),
            "total": 0,
            "pass": 0,
            "fail": 0,
            "untested": 0,
            "invalid": 0,
            "unauditable": 0,
            "shortfall": 0,
        }
    failures: list[dict[str, Any]] = []
    untested_samples: list[str] = []
    unauditable_samples: list[str] = []
    warnings: list[str] = []

    for index, sample in enumerate(samples):
        if not isinstance(sample, dict):
            raise SpotcheckError(f"sheet.samples[{index}] 必须是对象")
        sc = str(sample.get("sc") or "")
        if sc not in CATEGORIES:
            warnings.append(f"samples[{index}]: sc={sc!r} 不在五类里，已忽略")
            continue
        row = rows[sc]
        row["total"] += 1
        sample_id = str(sample.get("sample_id") or f"{sc}#{index}")
        raw_verdict = sample.get("verdict")
        verdict = str(raw_verdict).strip().lower() if raw_verdict is not None else ""
        if verdict not in VALID_VERDICTS:
            if verdict:
                row["invalid"] += 1
                warnings.append(f"{sample_id}: 未知 verdict={raw_verdict!r}，按未测计")
            verdict = "untested"
        if verdict == "untested":
            row["untested"] += 1
            untested_samples.append(sample_id)
            continue
        reviewer = str(sample.get("reviewer") or "").strip()
        evidence = sample.get("review_evidence")
        if not reviewer or not _has_pointer(evidence):
            row["unauditable"] += 1
            unauditable_samples.append(sample_id)
            warnings.append(
                f"{sample_id}: verdict={verdict} 但缺判定人/判定证据 → 记为不可审计，不计通过"
            )
        if verdict == "pass":
            row["pass"] += 1
        else:
            row["fail"] += 1
            failures.append(
                {
                    "sample_id": sample_id,
                    "sc": sc,
                    "case_id": str(sample.get("case_id") or ""),
                    "fail_reason": str(sample.get("fail_reason") or ""),
                    "note": str(sample.get("note") or ""),
                }
            )

    for row in rows.values():
        row["tested"] = row["pass"] + row["fail"]
        row["shortfall"] = max(0, row["requested"] - row["total"])
        row["pass_rate"] = round(row["pass"] / row["total"], 4) if row["total"] else None
        row["pass_rate_tested"] = (
            round(row["pass"] / row["tested"], 4) if row["tested"] else None
        )
        if row["total"] == 0:
            row["status"] = "no_samples"
        elif row["fail"]:
            row["status"] = "fail"
        elif row["shortfall"] or row["untested"] or row["invalid"] or row["unauditable"]:
            row["status"] = "incomplete"
        else:
            row["status"] = "pass"
        row["sc_met"] = row["status"] == "pass"

    ordered = [rows[sc] for sc in CATEGORIES]
    overall = {
        "total": sum(row["total"] for row in ordered),
        "pass": sum(row["pass"] for row in ordered),
        "fail": sum(row["fail"] for row in ordered),
        "untested": sum(row["untested"] for row in ordered),
        "invalid": sum(row["invalid"] for row in ordered),
        "unauditable": sum(row["unauditable"] for row in ordered),
        "shortfall": sum(row["shortfall"] for row in ordered),
    }
    if overall["total"] == 0:
        overall["status"] = "no_samples"
    elif overall["fail"]:
        overall["status"] = "fail"
    elif not all(row["sc_met"] for row in ordered):
        overall["status"] = "incomplete"
    else:
        overall["status"] = "pass"
    overall["sc_met"] = overall["status"] == "pass"

    return {
        "schema_version": RESULT_SCHEMA,
        "tool_version": TOOL_VERSION,
        "seed": sheet.get("seed"),
        "per_sc": sheet.get("per_sc"),
        "overall": overall,
        "categories": ordered,
        "failures": failures,
        "untested_samples": untested_samples,
        "unauditable_samples": unauditable_samples,
        "warnings": warnings,
    }


# ---------------------------------------------------------------------------
# 子命令
# ---------------------------------------------------------------------------
def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _cmd_new(args: argparse.Namespace) -> int:
    if args.per_sc < 0:
        raise SpotcheckError("--per-sc 必须 ≥ 0（0 表示用协议默认样本量）")
    cases_path = Path(args.cases)
    cases = _read_cases(cases_path)
    if not cases:
        raise SpotcheckError(f"cases 文件没有可用案例: {args.cases}")
    sheet = sample_sheet(cases, per_sc=args.per_sc, seed=args.seed)
    sheet["source_cases"] = str(cases_path)
    sheet["source_digest"] = _digest(cases_path)
    out = Path(args.out)
    _write_json(out, sheet)

    print(f"OK spotcheck new: seed={args.seed} samples={len(sheet['samples'])} -> {out}")
    incomplete: list[str] = []
    for row in sheet["categories"]:
        print(
            f"  {row['sc']}: sampled {row['sampled']}/{row['requested']} "
            f"(cases={row['cases']}, shortfall={row['shortfall']})"
        )
        if row["sampled"] < row["requested"]:
            incomplete.append(row["sc"])
    if incomplete:
        print(
            "WARN 样本不足："
            + "/".join(incomplete)
            + "；这些类不得宣称 SC 通过（sheet 已写出，差额外显式记录）",
            file=sys.stderr,
        )
        return 1
    return 0


def _cmd_score(args: argparse.Namespace) -> int:
    sheet_path = Path(args.sheet)
    sheet = _read_json(sheet_path)
    result = score_sheet(sheet)
    result["source_sheet"] = str(sheet_path)
    result["sheet_digest"] = _digest(sheet_path)
    out = Path(args.out)
    _write_json(out, result)

    overall = result["overall"]
    print(
        f"spotcheck score: {overall['status']} "
        f"(pass={overall['pass']} fail={overall['fail']} "
        f"untested={overall['untested']} unauditable={overall['unauditable']} "
        f"shortfall={overall['shortfall']}) -> {out}"
    )
    for row in result["categories"]:
        print(
            f"  {row['sc']}: pass={row['pass']} fail={row['fail']} "
            f"untested={row['untested']} unauditable={row['unauditable']} "
            f"shortfall={row['shortfall']} -> {row['status']}"
        )
    return 0 if overall["sc_met"] else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="spotcheck.py",
        description="五类人工抽检：确定性抽样（new）与结果汇总（score）。",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    new = sub.add_parser("new", help="从 cases.jsonl 抽样本，生成待判定 sheet.json")
    new.add_argument("--cases", required=True, help="案例 JSONL 路径")
    new.add_argument(
        "--per-sc",
        type=int,
        default=0,
        help="每类抽多少（0=协议默认 20/20/50/30/30）",
    )
    new.add_argument("--seed", type=int, default=7, help="抽样随机种子（同 seed 可复现）")
    new.add_argument("--out", required=True, help="sheet.json 输出路径")
    new.set_defaults(func=_cmd_new)

    score = sub.add_parser("score", help="汇总 sheet.json，写 result.json")
    score.add_argument("--sheet", required=True, help="已填写的 sheet.json")
    score.add_argument("--out", required=True, help="result.json 输出路径")
    score.set_defaults(func=_cmd_score)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return int(args.func(args))
    except SpotcheckError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
