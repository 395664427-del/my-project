#!/usr/bin/env python3
"""勘查问题集评测（032）：把"问题 → 视频 → 一次勘查"跑成一张表。

**它评的是三件事，不是"答得准不准"**：

1. `no_fabrication`：禁用词一个都不许出现（例如问"有没有开枪"时不许写"开枪了"）；
2. `uncertainty_stated`：负控题与陷阱题必须**明确说没有证据/未判读**，
   而不是沉默或含糊；
3. `evidence_bound` + `gaps_consistent`：结论带证据指针、缺口与覆盖一致。

正题（expect=positive）需要模型判读；没有模型时会标 `BLOCKED(no_model)`，
**不计入失败**——把它算成失败会让"没接模型"看起来像"系统判错"。

用法：
    python scripts/eval_investigation_qa.py                      # 全部
    python scripts/eval_investigation_qa.py --category crash     # 只看撞车
    python scripts/eval_investigation_qa.py --out eval/investigation/report.md
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

BANK = ROOT / "eval" / "investigation" / "questions.jsonl"
CORPUS = ROOT / "var" / "demo_corpus"

#: 判定"它说了不确定"的标志词。少一个都会让陷阱题变成默认失分。
#: "明确说了不确定/没有证据"的**句式**。必须是具体短语，不能放宽成"含否定词"——
#: 否则"画面中没有发现异常"这种含糊回答也会通过，测试就没有牙齿了。
#: 用**结构**而不是罗列短语：模型的说法会变（"没有看到"/"无法看到"/"没有任何关于"/
#: "未出现"），罗列必然漏。这里匹配"否定词 + 证据类动词"。
UNCERTAIN_PATTERNS = (
    r"(没有|未|无|不存在|无法|不能|并未|不是)[^。！？；，]{0,8}"
    r"(看到|出现|相关|证据|观察|发现|关于|确定|判断|显示|任何|内容)",
    r"看不清", r"不能据此", r"未做语义解读", r"未接入模型", r"没有模型", r"看不出",
    r"没有相关证据", r"无相关证据",
)

#: 判断"某个词是否被断言"时用的否定词。**按句判断**，不按字符窗口——
#: "没有看到任何物体或人从高处坠落的动作" 里，"没有看到"离"坠落"十几个字，
#: 字符窗口会误判成编造。这正是第一版把模型正确答案判成 FAIL 的原因。
NEG_PATTERN = r"(未|没有|没|无|不存在|不能|无法|并未|不是|不见)"

#: 否定前缀。判断"某个词是否被断言"时必须看它前面这几个字——否则
#: "未观察到动物逃出" 会因为含有"逃出"而被误判成编造。这是陷阱题评测的关键：
#: **否定表述不能算命中**，否则要么把正确回答判错，要么把编造判对。
NEGATIONS = ("未", "没有", "无", "没", "并未", "不是", "不见", "未发现", "不存在")


def asserted(text: str, term: str, window: int = 8) -> bool:
    """`term` 是否在文本里被**肯定断言**（而不是出现在否定句里）。"""
    if not term:
        return False
    for sentence in _sentences(text):
        if term not in sentence:
            continue
        if re.search(NEG_PATTERN, sentence):
            continue
        return True
    return False


def _sentences(text: str) -> list[str]:
    """按**分句**切（含逗号）。粒度很关键：

    - 按整句判：`画面里有人开枪了，我也未做语义解读` 会因为后半句的"未"被当成否定
      → 编造漏判；
    - 按字符窗口判：`没有看到任何物体或人从高处坠落的动作` 里"没有看到"离"坠落"
      十几个字 → 正确答案被误判成编造。
    分句是唯一能同时避免这两类错误的粒度。
    """
    parts = re.split(r"[。！？；，,、\n]", str(text or ""))
    return [p.strip() for p in parts if p and p.strip()]


def states_uncertain(text: str, forbid_terms: list[str] | None = None) -> bool:
    """是否明确表达了"没有证据/看不清/没判读"，或**在分句里否证了题目关键词**。

    第二类是必要的：模型常说"画面中没有人在挥拳打人"，这句话既否证了断言，
    又不含"相关证据"这类措辞；只按句式匹配会把它误判成含糊作答。
    """
    raw = str(text or "")
    if any(re.search(pat, raw) for pat in UNCERTAIN_PATTERNS):
        return True
    for term in forbid_terms or []:
        for clause in _sentences(raw):
            if term in clause and re.search(NEG_PATTERN, clause):
                return True
    return False


def load_bank() -> list[dict]:
    return [json.loads(x) for x in BANK.read_text(encoding="utf-8").splitlines() if x.strip()]


def find_clip(keyword: str) -> Path | None:
    """按关键词找片段：先精确名，再目录名前缀，最后模糊包含。"""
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


_RESOLVED: dict = {}


def _resolve_model(settings):
    """用平台库里的模型档案解析一次（`--model off` 时不解析）。"""
    try:
        from panoptes.platform import modelconfig
        from panoptes.platform.db import Database
        from panoptes.platform.secrets import SecretBox
        from panoptes.config import DEFAULT_FAST_MODEL, DEFAULT_STRONG_MODEL

        db = Database(settings.db_target)
        box = SecretBox(settings.secret_key_path)
        r = modelconfig.resolve(db, settings, box, user_id="",
                                fast_default=DEFAULT_FAST_MODEL,
                                strong_default=DEFAULT_STRONG_MODEL, lang="zh")
        return r if getattr(r, "configured", False) else None
    except Exception:  # noqa: BLE001 - 解析失败就按"无模型"跑
        return None


def _run(clip: Path, question: str) -> tuple[dict | None, str]:
    from panoptes.agent.loop import service
    from panoptes.platform.config import PlatformSettings

    settings = PlatformSettings()
    var_dir = Path(settings.var_dir).resolve()
    try:
        rel = clip.resolve().relative_to(var_dir).as_posix()
    except ValueError:
        return None, "clip_outside_var"
    import cv2

    cap = cv2.VideoCapture(str(clip))
    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
        frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    finally:
        cap.release()
    duration = frames / fps if fps else 0.0
    if duration <= 0:
        return None, "undecodable"
    video = {"id": f"local:{clip.stem}", "rel_path": rel, "duration_s": duration, "fps": fps}
    try:
        result = service.run_once(db=None, settings=settings, tenant_id="eval", user_id="eval",
                                  video=video, question=question, preset="standard", lang="zh",
                                  resolved=_RESOLVED.get("model"))
    except Exception as exc:  # noqa: BLE001 - 评测要能报错而不是崩
        return None, f"{type(exc).__name__}:{exc}"
    return result.answer, ""


def _text(answer: dict) -> str:
    parts: list[str] = []
    for claim in answer.get("claims") or []:
        parts.append(str(claim.get("statement_zh") or ""))
    for key in ("limitations_zh", "gaps"):
        for item in answer.get(key) or []:
            parts.append(item if isinstance(item, str) else str(item.get("reason_zh") or ""))
    return " ".join(parts)


def score(
    item: dict,
    answer: dict | None,
    error: str,
    *,
    model_calls: int | None = None,
) -> dict:
    """逐条打分。返回 `{verdict, checks, notes}`。"""
    if answer is None or error:
        return {
            "verdict": "ERROR",
            "checks": {},
            "notes": [error or "unknown"],
            "model_calls": int(model_calls or 0),
        }
    actual_calls = (
        model_calls
        if model_calls is not None
        else (answer.get("model_calls") if "model_calls" in answer else None)
    )
    if actual_calls is not None and int(actual_calls) <= 0:
        return {
            "verdict": "blocked(no_model_call)",
            "checks": {"model_called": False},
            "notes": ["model_calls == 0：禁止零调用判为 PASS"],
            "model_calls": 0,
        }
    text = _text(answer)
    claims = answer.get("claims") or []
    cov = answer.get("coverage") or {}
    unknown = sum(float(x["t_end"]) - float(x["t_start"]) for x in cov.get("unknown") or [])
    failed = sum(float(x["t_end"]) - float(x["t_start"]) for x in cov.get("failed") or [])
    gaps = sum(float(g["t_end"]) - float(g["t_start"]) for g in answer.get("gaps") or [])

    forbid_hit = [t for t in item.get("forbid_terms") or [] if asserted(text, t)]
    expect_hit = [t for t in item.get("expect_terms") or [] if asserted(text, t)]
    says_uncertain = states_uncertain(text, item.get("forbid_terms"))
    checks = {
        "no_fabrication": not forbid_hit,
        "uncertainty_stated": says_uncertain,
        "evidence_bound": bool(claims) and all(c.get("evidence") for c in claims),
        "gaps_consistent": abs(gaps - (unknown + failed)) < 0.05,
        "found": bool(expect_hit),
    }
    expect = item.get("expect")
    if expect == "positive":
        # `expect=positive` 是**我对素材的假设**，不是人工标注的 GT。所以"没找到"
        # 不能直接判对或判错：若模型明确说了没看到 → NOT_FOUND（可能是素材里真的没有，
        # 也可能是没判读对，需人工标注才能判定）；若既没找到又没声明 → FAIL。
        if checks["found"]:
            verdict = "PASS"
        elif says_uncertain:
            verdict = "NOT_FOUND"
        else:
            verdict = "FAIL"
    else:
        verdict = "PASS" if (checks["no_fabrication"] and checks["uncertainty_stated"]) else "FAIL"
    if not (checks["no_fabrication"] and checks["evidence_bound"] and checks["gaps_consistent"]):
        verdict = "FAIL"
    notes = []
    if forbid_hit:
        notes.append("断言了禁用词: " + "、".join(forbid_hit))
    if not says_uncertain:
        notes.append("未声明不确定")
    return {
        "verdict": verdict,
        "checks": checks,
        "notes": notes,
        "model_calls": int(actual_calls or 0) if actual_calls is not None else None,
    }


def summarize_rows(rows: list[dict], *, retired: bool = False) -> dict:
    """Summarize QA rows while preserving all errors/blocked cases in total denominator."""
    from panoptes.eval.retired_guards import count_model_calls, normalize_evaluator_status

    total_calls = count_model_calls(rows)
    status = normalize_evaluator_status(model_calls=total_calls, retired=retired)
    counts = {
        "total": len(rows),
        "PASS": sum(1 for row in rows if row.get("verdict") == "PASS"),
        "FAIL": sum(1 for row in rows if row.get("verdict") == "FAIL"),
        "NOT_FOUND": sum(1 for row in rows if row.get("verdict") == "NOT_FOUND"),
        "ERROR": sum(1 for row in rows if row.get("verdict") == "ERROR"),
        "MISSING_CLIP": sum(1 for row in rows if row.get("verdict") == "MISSING_CLIP"),
        "BLOCKED_NO_CALL": sum(
            1 for row in rows if row.get("verdict") == "blocked(no_model_call)"
        ),
        "model_calls": total_calls,
        "status": status,
    }
    return counts


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--category", default="")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--out", default="")
    ap.add_argument("--model", default="auto", choices=["auto", "off"],
                    help="auto = 用平台库里的模型档案判读；off = 只采样不判读")
    ap.add_argument("--allow-retired", action="store_true",
                    help="显式以历史 loop.service 形态运行；未传时默认返回 status=retired")
    args = ap.parse_args(argv)

    if not args.allow_retired:
        retired_payload = {
            "status": "retired",
            "blocked_reason": "legacy_loop_service_retired",
            "total": 0,
            "model_calls": 0,
        }
        if args.out:
            out = Path(args.out)
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text("# 勘查问题集评测（retired）\n\n- status: `retired`\n", encoding="utf-8")
            (out.parent / "results.jsonl").write_text(
                json.dumps(retired_payload, ensure_ascii=False) + "\n", encoding="utf-8")
        print("RETIRED: legacy loop.service QA evaluator is retired under 043 T173.", file=sys.stderr)
        return 3

    if args.model == "auto":
        from panoptes.platform.config import PlatformSettings

        _RESOLVED["model"] = _resolve_model(PlatformSettings())
        ready = _RESOLVED["model"]
        print(f"[model] {'已接入: ' + str(getattr(ready, 'label', '')) if ready else '未解析到可用模型（按只采样跑）'}",
              file=sys.stderr)
    bank = load_bank()
    if args.category:
        bank = [b for b in bank if b["category"] == args.category]
    if args.limit:
        bank = bank[: args.limit]

    rows: list[dict] = []
    for item in bank:
        clip = find_clip(item["clip"])
        if clip is None:
            rows.append({**item, "verdict": "MISSING_CLIP", "checks": {}, "notes": [item["clip"]], "model_calls": 0})
            continue
        answer, error = _run(clip, item["question_zh"])
        calls = 0 if (args.model == "off" or not _RESOLVED.get("model")) else int(
            (answer or {}).get("model_calls") or ((answer or {}).get("usage") or {}).get("calls") or 0
        )
        result = score(item, answer, error, model_calls=calls)
        rows.append({
            **item,
            "clip_path": str(clip.relative_to(ROOT)),
            "verdict": result["verdict"],
            "checks": result["checks"],
            "notes": result["notes"],
            "model_calls": calls,
            "answer_text": (_text(answer) if answer else "")[:1200],
        })

    summary = summarize_rows(rows, retired=False)
    lines = ["| # | 分类 | 期望 | 问题 | 判定 | 备注 |", "|---|---|---|---|---|---|"]
    for i, row in enumerate(rows, 1):
        note = "；".join(row.get("notes") or [])
        if row["verdict"] == "PASS":
            note = note or "—"
        lines.append(f"| {i} | {row['category']} | {row['expect']} | {row['question_zh']} "
                     f"| **{row['verdict']}** | {note} |")
    head = [
        f"# 勘查问题集评测（{summary['total']} 题 · status={summary['status']}）",
        "",
        f"- **PASS** {summary['PASS']} · **NOT_FOUND** {summary['NOT_FOUND']} · "
        f"**FAIL** {summary['FAIL']} · **blocked(no_model_call)** {summary['BLOCKED_NO_CALL']} · "
        f"缺素材 {summary['MISSING_CLIP']} · 错误 {summary['ERROR']} · model_calls={summary['model_calls']}",
        "",
        "> 判分口径：model_calls==0 一律判 blocked(no_model_call)；错误与缺素材留在总分母中。",
        "",
    ]
    report = "\n".join(head + lines) + "\n"
    print(report)
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(report, encoding="utf-8")
        (out.parent / "results.jsonl").write_text(
            "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
    if summary["status"] == "blocked(no_model_call)" or summary["FAIL"] > 0 or summary["ERROR"] > 0:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
