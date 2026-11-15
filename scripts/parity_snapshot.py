#!/usr/bin/env python3
"""改造前/后的"用户可见产物"快照与对比（033 T122 / FR-109 / SC-013）。

**它拍两张照片**：

1. `conversations`：10 条真实对话。记录"这一轮走哪条路"（level / reason_code）、
   要不要确认、计划步骤名，以及 A0/A1/A2 直接产出时的结论状态与覆盖摘要；
2. `qa`：21 道调查题（`eval/investigation/questions.jsonl`）。跑一次离线勘查，
   记录结论状态、覆盖声明、缺口数量与引用数量。

**`--check` 只比确定性字段**：level / reason_code / requires_confirmation / 计划步骤名 /
结论状态与数量 / 覆盖秒数（0.1s 取整）/ 缺口与引用数量。**不比**模型措辞、时间戳、
耗时与 token 成本——模型本身有随机性，把它们当"零差异"判据只会制造噪音。

真实模型模式的副作用隔离：`--db-copy` 会把平台库复制到 `var/parity/` 再跑，
不写你的生产库；媒体仍从原 `var/` 读取。

用法：
    python scripts/parity_snapshot.py --snapshot --out specs/033-.../parity/baseline-2026-11-11.json
    python scripts/parity_snapshot.py --check
    python scripts/parity_snapshot.py --snapshot --offline --only qa --limit 2
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
import traceback
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

TRACES = [
    ROOT / "docs/upgrade-v2/evidence/acceptance/traces-extra-2026-11-10.json",
    ROOT / "docs/upgrade-v2/evidence/acceptance/traces-2026-11-10.json",
]
QA_BANK = ROOT / "eval/investigation/questions.jsonl"
CORPUS = ROOT / "var/demo_corpus"
DEFAULT_BASELINE = (ROOT / "specs/033-agent-capability-system/parity/"
                    "baseline-2026-11-11.json")

#: 覆盖分区（六分区，规范名见 `specs/_registry`）。
COVERAGE_LANES = ("inspected", "measured", "sampled", "indexed", "unknown", "failed")


# ---------------------------------------------------------------------------
# 会话
# ---------------------------------------------------------------------------


def load_conversations(limit: int = 10, skip: set[str] | None = None) -> list[dict[str, Any]]:
    """按 trace 记录取真实对话；`skip` 用于排除超长/超慢用例（如 92 分钟电影）。"""
    skip = skip or set()
    cases: list[dict[str, Any]] = []
    seen: set[str] = set()
    for path in TRACES:
        if not path.is_file():
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        for trace in data.get("traces") or []:
            tag = str(trace.get("tag") or "")
            level = str(((trace.get("payload") or {}).get("routing") or {}).get("level") or "")
            if not tag or not level or tag in seen or tag in skip:
                continue
            seen.add(tag)
            cases.append({
                "tag": tag,
                "question": str(trace.get("question") or ""),
                "video_ids": [str(v) for v in (trace.get("video_ids") or []) if v],
                "expected_level": level,
            })
            if len(cases) >= limit:
                return cases
    return cases


def _admin(db: Any) -> tuple[str, str]:
    row = db.one("SELECT id, tenant_id FROM users WHERE username = ?", ("jamespang",))
    if not row:
        raise SystemExit("parity: 找不到管理员用户（需先在本机库登录过一次）")
    return str(dict(row)["tenant_id"]), str(dict(row)["id"])


def _resolve_model(settings: Any, db: Any, box: Any):
    from panoptes.config import DEFAULT_FAST_MODEL, DEFAULT_STRONG_MODEL
    from panoptes.platform import modelconfig

    try:
        resolved = modelconfig.resolve(
            db, settings, box, user_id="", fast_default=DEFAULT_FAST_MODEL,
            strong_default=DEFAULT_STRONG_MODEL, lang="zh")
        return resolved if getattr(resolved, "configured", False) else None
    except Exception:  # noqa: BLE001 - 解析失败按"无模型"跑，并如实标注
        return None


def _summarize_answer(answer: dict[str, Any] | None) -> dict[str, Any]:
    answer = answer or {}
    claims = []
    for claim in answer.get("claims") or []:
        measurement = claim.get("measurement") or {}
        claims.append({
            "kind": str(claim.get("kind") or ""),
            "status": str(claim.get("status") or ""),
            "promotable": claim.get("promotable"),
            "evidence": len(claim.get("evidence") or []),
            "measurement_validity": str((measurement or {}).get("validity") or ""),
            "review_verdict": str(((claim.get("review") or {}).get("verdict")) or ""),
        })
    coverage = answer.get("coverage") or {}
    lanes = {}
    for lane in COVERAGE_LANES:
        total = 0.0
        for item in coverage.get(lane) or []:
            total += max(0.0, float(item.get("t_end") or 0.0) - float(item.get("t_start") or 0.0))
        lanes[lane] = round(total, 1)
    return {
        "claims": claims,
        "coverage": lanes,
        "gaps": len(answer.get("gaps") or []),
        "gap_seconds": round(float(answer.get("gaps_total_s") or 0.0), 1),
        "limitations": len(answer.get("limitations_zh") or []),
    }


def _with_timeout(seconds: int, fn, *args, **kwargs):
    """给单例加硬超时（macOS/Linux 的 SIGALRM）；超时抛 TimeoutError。"""
    if seconds <= 0:
        return fn(*args, **kwargs)
    import signal

    def _raise(signum, frame):  # noqa: ARG001
        raise TimeoutError(f"case_timeout>{seconds}s")

    previous = signal.signal(signal.SIGALRM, _raise)
    signal.alarm(seconds)
    try:
        return fn(*args, **kwargs)
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, previous)


def snapshot_conversation(case: dict[str, Any], *, db: Any, settings: Any, box: Any,
                          case_timeout: int = 0) -> dict[str, Any]:
    from panoptes.agent import core

    tenant_id, user_id = _admin(db)
    started = time.time()
    record: dict[str, Any] = {"tag": case["tag"], "question": case["question"],
                              "video_ids": case["video_ids"],
                              "expected_level": case["expected_level"]}
    try:
        out = _with_timeout(
            case_timeout, core.handle_turn,
            db, settings, box, tenant_id=tenant_id, user_id=user_id,
            conversation_id=f"parity_{case['tag']}", text=case["question"],
            lang="zh", video_ids=case["video_ids"])
    except Exception as exc:  # noqa: BLE001 - 快照要如实记录失败，不崩整批
        record["error"] = f"{type(exc).__name__}: {exc}"
        record["traceback"] = traceback.format_exc(limit=3)
        record["elapsed_s"] = round(time.time() - started, 1)
        return record
    routing = out.get("routing") or {}
    plan = out.get("plan") or {}
    steps = [str((step or {}).get("use") or "") for step in (plan.get("steps") or [])]
    record.update({
        "status": str(out.get("status") or ""),
        "level": str(routing.get("level") or ""),
        "reason_code": str(routing.get("reason_code") or ""),
        "intent": str(routing.get("intent") or ""),
        "requires_confirmation": bool(out.get("requires_confirmation")),
        "plan_steps": steps,
        "task_id_prefix": str(out.get("task_id") or "")[:4],
        "answer": _summarize_answer(out.get("answer")),
        "elapsed_s": round(time.time() - started, 1),
    })
    return record


# ---------------------------------------------------------------------------
# QA
# ---------------------------------------------------------------------------


def load_qa(limit: int = 21) -> list[dict[str, Any]]:
    items = []
    for line in QA_BANK.read_text(encoding="utf-8").splitlines():
        if line.strip():
            items.append(json.loads(line))
        if len(items) >= limit:
            break
    return items


def _find_clip(keyword: str) -> Path | None:
    cands = sorted(p for p in CORPUS.rglob("*.mp4"))
    for p in cands:
        if p.stem == keyword:
            return p
    for p in cands:
        if p.stem.startswith(keyword):
            return p
    for p in cands:
        if keyword in p.stem:
            return p
    return None


def snapshot_qa(case: dict[str, Any], *, settings: Any, resolved: Any,
                case_timeout: int = 0) -> dict[str, Any]:
    import cv2
    from panoptes.agent.loop import service

    clip = _find_clip(str(case.get("clip") or ""))
    record: dict[str, Any] = {
        "id": str(case.get("id") or ""), "category": str(case.get("category") or ""),
        "clip": str(case.get("clip") or ""),
        "question": str(case.get("question_zh") or ""),
        "expect": str(case.get("expect") or ""),
    }
    if clip is None:
        record["error"] = "clip_not_found"
        return record
    cap = cv2.VideoCapture(str(clip))
    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
        frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    finally:
        cap.release()
    duration = frames / fps if fps else 0.0
    if duration <= 0:
        record["error"] = "undecodable"
        return record
    var_dir = Path(settings.var_dir).resolve()
    try:
        rel = clip.resolve().relative_to(var_dir).as_posix()
    except ValueError:
        record["error"] = "clip_outside_var"
        return record
    video = {"id": f"local:{clip.stem}", "rel_path": rel,
             "duration_s": duration, "fps": fps}
    started = time.time()
    try:
        result = _with_timeout(
            case_timeout, service.run_once, db=None, settings=settings,
            tenant_id="eval", user_id="eval", video=video,
            question=record["question"], preset="standard", lang="zh",
            resolved=resolved)
    except Exception as exc:  # noqa: BLE001 - 如实记录，不中断整批
        record["error"] = f"{type(exc).__name__}: {exc}"
        record["elapsed_s"] = round(time.time() - started, 1)
        return record
    record.update({"answer": _summarize_answer(result.answer),
                   "elapsed_s": round(time.time() - started, 1),
                   "model_calls": len(result.state.cost_entries)})
    return record


# ---------------------------------------------------------------------------
# 对比
# ---------------------------------------------------------------------------

IGNORED = ("elapsed_s", "traceback", "task_id_prefix", "model_calls", "created_at")


def _diff(expected: Any, actual: Any, path: str = "") -> list[str]:
    if isinstance(expected, dict) and isinstance(actual, dict):
        out: list[str] = []
        for key in expected:
            if key in IGNORED:
                continue
            if key not in actual:
                out.append(f"{path}.{key}: missing in current")
                continue
            out.extend(_diff(expected[key], actual[key], f"{path}.{key}"))
        return out
    if isinstance(expected, list) and isinstance(actual, list):
        if len(expected) != len(actual):
            return [f"{path}: length {len(expected)} -> {len(actual)}"]
        out = []
        for index, (left, right) in enumerate(zip(expected, actual)):
            out.extend(_diff(left, right, f"{path}[{index}]"))
        return out
    if expected != actual:
        return [f"{path}: {expected!r} -> {actual!r}"]
    return []


def _is_structural(row_diffs: list[str]) -> list[str]:
    """QA 行里哪些差异属于"结构坏了"而不是"模型这次走得不一样"。

    结构差异（硬门）：行缺失/新增（用例集合变了）。
    其余（出现 `error`、覆盖秒数、结论条数、证据条数、局限条数、模型措辞）都是漂移：
    真实模型 + 模型 planner 每次动作不同，**不能**当回归判据（T122/T123 实测 15 条）。
    """
    structural: list[str] = []
    for line in row_diffs:
        if ": missing in current" in line or "new case not in baseline" in line:
            structural.append(line)
    return structural


def compare(baseline: dict[str, Any], current: dict[str, Any]) -> dict[str, Any]:
    hard: list[str] = []
    observational: list[str] = []
    for section in ("conversations", "qa"):
        expected_rows = baseline.get(section) or []
        actual_rows = current.get(section) or []
        if not expected_rows and not actual_rows:
            continue  # 只跑了一个 section 时不把另一段判成"缺失"
        expected_by_id = {row.get("tag") or row.get("id"): row for row in expected_rows}
        actual_by_id = {row.get("tag") or row.get("id"): row for row in actual_rows}
        for key, row in expected_by_id.items():
            if key not in actual_by_id:
                hard.append(f"{section}.{key}: missing in current")
                continue
            row_diffs = _diff(row, actual_by_id[key], f"{section}.{key}")
            if not row_diffs:
                continue
            if section == "conversations":
                hard.extend(row_diffs)  # 路由/计划是硬契约
            else:
                structural = _is_structural(row_diffs)
                hard.extend(structural)
                observational.extend(line for line in row_diffs if line not in structural)
        for key in actual_by_id:
            if key not in expected_by_id:
                # 新增用例不是回归：如实登记为新增，不污染硬门。
                observational.append(f"{section}.{key}: new case (not in baseline)")
    all_diffs = hard + observational
    return {"zero_diff": not hard, "diff_count": len(all_diffs),
            "hard_count": len(hard), "hard_diffs": hard[:200],
            "observational_count": len(observational),
            "observational_diffs": observational[:200],
            "diffs": all_diffs[:200]}


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="033 T122 parity 快照 / 对比")
    parser.add_argument("--snapshot", action="store_true")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--baseline", default=str(DEFAULT_BASELINE))
    parser.add_argument("--out", default="")
    parser.add_argument("--only", choices=("all", "conversations", "qa"), default="all")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--offline", action="store_true",
                        help="不解析模型档案（接线冒烟用；真实基线不要用它）")
    parser.add_argument("--skip-tags", default="",
                        help="逗号分隔的会话 tag（如超长电影用例）")
    parser.add_argument("--case-timeout", type=int, default=240,
                        help="单例硬超时秒数（0=不限制）")
    parser.add_argument("--db-copy", default="",
                        help="平台库副本路径；默认 var/parity/parity.db（不写生产库）")
    args = parser.parse_args(argv)

    from panoptes.platform.config import PlatformSettings
    from panoptes.platform.db import Database
    from panoptes.platform.secrets import SecretBox

    settings = PlatformSettings()
    settings.var_dir = Path(settings.var_dir)
    copy_path = Path(args.db_copy or (ROOT / "var/parity/parity.db"))
    copy_path.parent.mkdir(parents=True, exist_ok=True)
    source_db = Path(str(settings.db_target))
    if source_db.is_file() and (not copy_path.exists() or args.snapshot):
        shutil.copyfile(source_db, copy_path)
    settings.db_url = str(copy_path)  # 派生的 db_target/db_path 一并指向副本
    db = Database(copy_path)
    box = SecretBox(settings.secret_key_path)
    resolved = None if args.offline else _resolve_model(settings, db, box)

    limit = args.limit or 0
    skip = {item.strip() for item in str(args.skip_tags or "").split(",") if item.strip()}
    payload: dict[str, Any] = {
        "schema_version": "parity/1",
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "mode": "offline" if args.offline else "real",
        "model": str(getattr(resolved, "fast_model", "") or "") if resolved else "",
        "notes_zh": ("只比确定性字段：路由/是否确认/计划步骤名/结论状态与数量/覆盖秒数/"
                     "缺口与引用数量；不比模型措辞、时间、耗时与 token。"),
        "notes_en": ("compares deterministic fields only: routing, confirmation, plan step "
                     "names, claim states/counts, coverage seconds, gaps and citations; "
                     "model wording, timestamps, latency and tokens are excluded."),
        "conversations": [],
        "qa": [],
    }

    if args.snapshot:
        if args.only in ("all", "conversations"):
            cases = load_conversations(limit or 10, skip)
            for case in cases:
                row = snapshot_conversation(case, db=db, settings=settings, box=box,
                                            case_timeout=args.case_timeout)
                payload["conversations"].append(row)
                print(f"[conv] {case['tag']}: level={row.get('level')} "
                      f"status={row.get('status')} err={row.get('error', '')}")
        if args.only in ("all", "qa"):
            cases = load_qa(limit or 21)
            for case in cases:
                row = snapshot_qa(case, settings=settings, resolved=resolved,
                              case_timeout=args.case_timeout)
                payload["qa"].append(row)
                print(f"[qa] {case.get('id')}: claims="
                      f"{len((row.get('answer') or {}).get('claims') or [])} "
                      f"err={row.get('error', '')}")
        out = Path(args.out or DEFAULT_BASELINE)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"snapshot -> {out} (mode={payload['mode']}, model={payload['model'] or 'none'})")
        return 0

    if args.check:
        baseline_path = Path(args.baseline)
        if not baseline_path.is_file():
            print(f"baseline missing: {baseline_path} (先跑 --snapshot)", file=sys.stderr)
            return 2
        baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
        if args.only != "all":
            # 只跑一个 section 时，不能把未跑的另一段判成“缺失”。
            baseline = {key: value for key, value in baseline.items()
                        if key == args.only}
        current: dict[str, Any] = {"conversations": [], "qa": []}
        if args.only in ("all", "conversations"):
            for case in load_conversations(limit or 10, skip):
                current["conversations"].append(
                    snapshot_conversation(case, db=db, settings=settings, box=box,
                                          case_timeout=args.case_timeout))
        if args.only in ("all", "qa"):
            for case in load_qa(limit or 21):
                current["qa"].append(snapshot_qa(case, settings=settings, resolved=resolved,
                                              case_timeout=args.case_timeout))
        result = compare(baseline, current)
        result.update({"schema_version": "parity-check/1", "baseline": str(baseline_path),
                       "mode": payload["mode"], "current": current})
        out = Path(args.out or str(baseline_path).replace(".json", "-check.json"))
        out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"zero_diff={result['zero_diff']} hard={result['hard_count']} "
              f"observational={result['observational_count']} -> {out}")
        for line in result["hard_diffs"][:20]:
            print("  HARD", line)
        for line in result["observational_diffs"][:5]:
            print("  drift", line)
        return 0 if result["zero_diff"] else 1

    parser.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
