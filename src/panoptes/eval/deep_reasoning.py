"""深推理评测 runner（012 T098–T101）。

两种模式：

- **dry-run（默认）**：不调用模型，校验题集结构、视频引用、题型覆盖与标注缺口，
  输出“能测什么/不能测什么”；**不产生任何准确率数字**。
- **`--allow-cost`**：逐题真实运行深推理（需要网关凭证），按题计算可接受率、
  时序误差、引用可解析率、覆盖完整率、拒答正确率、成本与轮数。

消融开关只改变执行预算/端口，不改变评分口径：
`--no-loop`（单轮）、`--no-memory`（不复用工作记忆）、`--no-l0`（跳过索引定位）。
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import yaml

from ..agent.reasoning.budget import ReasoningBudget
from ..agent.reasoning.coverage import counts as coverage_counts
from .retired_guards import count_model_calls, normalize_evaluator_status, unverified_metrics

REPO = Path(__file__).resolve().parents[3]
DEFAULT_CASES = REPO / "eval/dr_v1.yaml"
_REFUSAL = ("无法确定", "cannot determine", "证据不足", "insufficient")
_TIME_CLOCK = re.compile(r"(\d{1,3}):(\d{2}(?:\.\d+)?)")
_TIME_SECOND = re.compile(r"(\d+(?:\.\d+)?)\s*(?:秒|s\b)")


def load_cases(path: str | Path = DEFAULT_CASES) -> list[dict]:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    return list(data.get("cases") or [])


def _tokens(text: str) -> set[str]:
    return {token for token in re.findall(r"[\w\u4e00-\u9fff]+", str(text or "").lower())
            if len(token) > 1}


def acceptable(answer_text: str, case: dict, *, threshold: float = 0.45) -> bool:
    """保守的词面匹配：只用于自动初筛，最终应由人工/评审确认。"""
    candidates = [case.get("answer") or {}] + list(case.get("acceptable_answers") or [])
    best = 0.0
    for candidate in candidates:
        for lang in ("zh", "en"):
            expected = str(candidate.get(lang) or "")
            if not expected:
                continue
            expected_tokens = _tokens(expected)
            if not expected_tokens:
                continue
            hit = len(expected_tokens & _tokens(answer_text)) / len(expected_tokens)
            best = max(best, hit)
    return best >= threshold


def refuses(answer_text: str) -> bool:
    low = str(answer_text or "").lower()
    return any(token.lower() in low for token in _REFUSAL)


def refusal_correct(answer_text: str, case: dict) -> bool:
    if case.get("should_refuse"):
        return refuses(answer_text)
    return True


def parse_time(text: str) -> float | None:
    """从回答里取第一个时刻（mm:ss 或 N 秒）；取不到返回 None。"""
    raw = str(text or "")
    match = _TIME_CLOCK.search(raw)
    if match:
        minutes, seconds = match.groups()
        return int(minutes) * 60 + float(seconds)
    match = _TIME_SECOND.search(raw)
    if match:
        try:
            return float(match.group(1))
        except ValueError:
            return None
    return None


def temporal_error(answer_text: str, case: dict) -> float | None:
    """预测时刻与参考事件中心的最大偏差（秒）；无参考或无时刻返回 None。"""
    references = [item for item in (case.get("reference_evidence") or [])
                  if str(item.get("kind")) == "event"]
    if not references:
        return None
    predicted = parse_time(answer_text)
    if predicted is None:
        return None
    errors = [
        abs(predicted - (float(item["start_s"]) + float(item["end_s"])) / 2.0)
        for item in references
    ]
    return min(errors)


def coverage_completeness(coverage: dict | None) -> float | None:
    if not coverage:
        return None
    data = coverage_counts(coverage)
    total = (data["fine"]["seconds"] + data["index_only"]["seconds"]
             + data["unscanned"]["seconds"])
    if total <= 0:
        return None
    return round((data["fine"]["seconds"] + data["index_only"]["seconds"]) / total, 4)


def citation_rate(citations: list[dict]) -> float | None:
    if not citations:
        return None
    good = [item for item in citations if item.get("accessible")]
    return round(len(good) / len(citations), 4)


def structural_report(cases: list[dict], *, cases_path: Path) -> dict:
    by_type: dict[str, int] = {}
    videos = set()
    draft = 0
    refusals = 0
    missing_files = []
    for case in cases:
        by_type[case["question_type"]] = by_type.get(case["question_type"], 0) + 1
        ref = case.get("video_ref") or {}
        videos.add(str(ref.get("path") or ref.get("video_id") or ""))
        if "draft" in (case.get("tags") or []):
            draft += 1
        if case.get("should_refuse"):
            refusals += 1
        path = ref.get("path")
        if path and not (REPO / path).is_file():
            missing_files.append(path)
    return {
        "status": "dry_run",
        "cases_path": str(cases_path),
        "cases": len(cases),
        "videos": len(videos),
        "by_type": by_type,
        "draft": draft,
        "should_refuse": refusals,
        "missing_video_files": sorted(set(missing_files)),
        "metrics": {
            "answer_acceptability": "unverified",
            "temporal_error": "unverified",
            "citation_resolvable": "unverified",
            "false_premise_refutation": "unverified",
            "cost": "unverified",
        },
        "note": ("dry-run 不调用模型，只校验题集结构；任何准确率数字都必须用 "
                 "--allow-cost 在冻结标注集上得出。"),
        "report_md": _dry_report_md(cases, by_type, draft, refusals, missing_files),
        "failures": [],
    }


def _dry_report_md(cases: list[dict], by_type: dict[str, int], draft: int,
                   refusals: int, missing: list[str]) -> str:
    lines = [
        "# dr_v1 深推理评测（dry-run）",
        "",
        f"- 题数：{len(cases)}",
        f"- 题型分布：{', '.join(f'{key}={value}' for key, value in sorted(by_type.items()))}",
        f"- 草稿题（未人工标注）：{draft}",
        f"- 应拒答题：{refusals}",
        f"- 缺失视频文件：{len(set(missing))}",
        "",
        "> 本次未调用模型；不产生准确率/时序误差/成本数字。",
    ]
    if missing:
        lines.extend(["", "## 缺失视频", *[f"- {path}" for path in sorted(set(missing))]])
    return "\n".join(lines)


class _FileIndex:
    """评测用文件索引：现场用免费信号分段，不依赖库内索引记录。

    只提供 `segments/index_status`；`search` 返回空（评测不引入检索偏差）。
    """

    def __init__(self, path: Path) -> None:
        self.path = path
        self._rows: list[dict] | None = None

    def _build(self) -> list[dict]:
        from ..retrieval import segments as seg_mod

        if not self.path.is_file():
            return []
        scores = seg_mod.frame_change_scores(self.path, fps=2.0, width=160)
        duration = 0.0
        try:
            from ..media.probe import probe as probe_media

            duration = float(probe_media(self.path).duration_s or 0.0)
        except Exception:  # noqa: BLE001
            duration = len(scores) / 2.0
        found = seg_mod.segment_scores(scores, fps=2.0, duration_s=duration)
        return [{"segment_id": item.as_dict(index=index)["segment_id"],
                 "level": "segment",
                 "time": {"start_s": item.t_start, "end_s": item.t_end},
                 "change_score": item.change_score, "attributes": {}}
                for index, item in enumerate(found)]

    def index_status(self, *, video_id: str) -> dict:
        if self._rows is None:
            self._rows = self._build()
        return {"status": "ready" if self._rows else "missing",
                "version": "free_segment_v1", "segments": len(self._rows)}

    def segments(self, *, video_id: str, start_s: float = 0.0,
                 end_s: float | None = None, level: str = "", limit: int = 200):
        if self._rows is None:
            self._rows = self._build()
        rows = self._rows
        if level:
            rows = [row for row in rows if row["level"] == level]
        return rows[:limit]

    def search(self, *, video_id: str, query: str, top_k: int = 10,
               time_range: dict | None = None):
        return []


def _real_case(case: dict, *, ablations: dict | None = None) -> dict:
    """真实运行一题；返回答案文本、覆盖、引用、成本与终止原因。"""
    from ..agent.reasoning.adapters import LLMVisionAdapter
    from ..agent.reasoning.controller import ReasoningController
    from ..agent.reasoning.interpreter import build_interpreter
    from ..agent.reasoning.ports import NullIndex
    from ..agent.reasoning.question import build_question_plan
    from ..platform import modelconfig
    from ..platform.config import get_settings
    from ..platform.db import Database
    from ..platform.secrets import SecretBox

    settings = get_settings()
    db = Database(settings.db_target)
    box = SecretBox(settings.secret_key_path)
    from ..platform import repo

    user = repo.get_user_by_username(db, settings.bootstrap_admin)
    if user is None:
        raise RuntimeError("eval requires a bootstrapped admin to resolve models")
    resolved = modelconfig.resolve(
        db, settings, box, user_id=str(user["id"]), lang="zh",
        fast_default="", strong_default="")
    ref = case.get("video_ref") or {}
    path = REPO / str(ref.get("path") or "")
    video = {"id": f"eval_{case['case_id']}", "duration_s": float(ref.get("duration_s") or 0),
             "name": path.name}
    ablations = ablations or {}
    index = NullIndex() if ablations.get("no_l0") else _FileIndex(path)
    vision = LLMVisionAdapter(
        resolved=resolved, settings=settings, video=video,
        run_id=f"run_{case['case_id']}", video_path=path if path.is_file() else None)
    budget = ReasoningBudget.from_settings(settings)
    if ablations.get("no_loop"):
        budget = ReasoningBudget(**{**budget.__dict__, "rounds": 1,
                                    "windows_per_round": 1})
    plan = build_question_plan(case["question"], question_type=case["question_type"])
    started = time.monotonic()
    outcome = ReasoningController(
        db=None, tenant_id="", user_id="", video=video, question=case["question"],
        plan=plan, run_id=f"run_{case['case_id']}", index=index, vision=vision,
        interpreter=build_interpreter(resolved, lang="zh"),
        budget=budget, prior_scanned=None if ablations.get("no_memory") else [],
        lang="zh").run()
    return {
        "case_id": case["case_id"],
        "question_type": case["question_type"],
        "answer_zh": (outcome.answer.get("text") or {}).get("zh", ""),
        "coverage": outcome.answer.get("evidence_coverage") or {},
        "citations": outcome.answer.get("citations") or [],
        "cost": outcome.state.cost,
        "termination": (outcome.state.termination.reason
                        if outcome.state.termination else "unknown"),
        "latency_s": round(time.monotonic() - started, 3),
        "degradations": outcome.degradations,
    }


def _score_error_case(case: dict, detail: str, *, error_kind: str = "runtime_error") -> dict:
    """Keep failures, timeouts, invalid outputs, and route errors inside the denominator."""
    return {
        "case_id": case["case_id"],
        "question_type": case["question_type"],
        "acceptable": False,
        "refusal_correct": False,
        "temporal_error_s": None,
        "coverage": None,
        "citation_rate": None,
        "calls": 0,
        "tokens": 0,
        "termination": error_kind,
        "latency_s": None,
        "error": True,
        "error_detail": str(detail or error_kind)[:400],
    }


def _score_case(case: dict, result: dict) -> dict:
    text = result.get("answer_zh") or ""
    cost = result.get("cost") or {}
    calls = int(cost.get("calls") or result.get("model_calls") or 0)
    has_error = bool(result.get("error")) or result.get("termination") in {
        "error",
        "timeout",
        "invalid_output",
        "route_error",
    }
    if has_error:
        return _score_error_case(
            case,
            str(result.get("error_detail") or result.get("termination") or "error"),
            error_kind=str(result.get("termination") or "error"),
        )
    if calls <= 0:
        return {
            "case_id": case["case_id"],
            "question_type": case["question_type"],
            "acceptable": False,
            "refusal_correct": False,
            "temporal_error_s": None,
            "coverage": coverage_completeness(result.get("coverage")),
            "citation_rate": None,
            "calls": 0,
            "tokens": int(cost.get("input_tokens") or 0),
            "termination": "blocked(no_model_call)",
            "latency_s": result.get("latency_s"),
            "error": False,
        }
    return {
        "case_id": case["case_id"],
        "question_type": case["question_type"],
        "acceptable": acceptable(text, case),
        "refusal_correct": refusal_correct(text, case),
        "temporal_error_s": temporal_error(text, case),
        "coverage": coverage_completeness(result.get("coverage")),
        "citation_rate": citation_rate(result.get("citations") or []),
        "calls": calls,
        "tokens": int(cost.get("input_tokens") or 0),
        "termination": result.get("termination"),
        "latency_s": result.get("latency_s"),
        "error": False,
    }


def _aggregate(rows: list[dict], *, total_cases: int | None = None) -> dict:
    total = max(len(rows), int(total_cases or 0), 1)
    temporal = [row["temporal_error_s"] for row in rows
                if row.get("temporal_error_s") is not None]
    citations = [row["citation_rate"] for row in rows
                 if row.get("citation_rate") is not None]
    coverage = [row["coverage"] for row in rows if row.get("coverage") is not None]
    total_calls = count_model_calls(rows)
    error_count = sum(1 for row in rows if row.get("error"))
    by_type: dict[str, list[dict]] = {}
    for row in rows:
        by_type.setdefault(row["question_type"], []).append(row)
    return {
        "cases": max(len(rows), int(total_cases or 0)),
        "denominator_cases": max(len(rows), int(total_cases or 0)),
        "error_count": error_count,
        "total_model_calls": total_calls,
        "acceptable_rate": round(sum(1 for row in rows if row["acceptable"]) / total, 4),
        "refusal_rate": round(
            sum(1 for row in rows if row["refusal_correct"]) / total, 4),
        "temporal_error_median_s": (
            round(sorted(temporal)[len(temporal) // 2], 3) if temporal else None),
        "citation_rate": round(sum(citations) / len(citations), 4) if citations else None,
        "coverage_mean": round(sum(coverage) / len(coverage), 4) if coverage else None,
        "calls_median": sorted(int(row.get("calls") or 0) for row in rows)[len(rows) // 2] if rows else 0,
        "by_type": {
            key: {
                "cases": len(items),
                "acceptable_rate": round(
                    sum(1 for item in items if item["acceptable"]) / max(1, len(items)), 4),
            } for key, items in sorted(by_type.items())
        },
    }


def run(*, cases_path: str | Path = DEFAULT_CASES, out_dir: str | Path | None = None,
        limit: int = 0, allow_cost: bool = False,
        ablations: dict | None = None,
        allow_retired: bool = False,
        case_runner: Callable[..., dict[str, Any]] | None = None) -> dict:
    path = Path(cases_path)
    cases = load_cases(path)
    if limit and int(limit) > 0:
        cases = cases[: int(limit)]
    ablations = dict(ablations or {})
    if not allow_cost:
        report = structural_report(cases, cases_path=path)
        target = Path(out_dir) if out_dir else REPO / "var" / "eval" / "dr_v1" / "dry_run"
        target.mkdir(parents=True, exist_ok=True)
        (target / "summary.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        (target / "report.md").write_text(report["report_md"], encoding="utf-8")
        report["out_dir"] = str(target)
        return report

    started = time.monotonic()
    if case_runner is None and not allow_retired:
        # 043 T173: legacy ReasoningController is retired; refuse to fabricate "measured".
        target = Path(out_dir) if out_dir else (
            REPO / "var" / "eval" / "dr_v1" / time.strftime("%Y%m%d-%H%M%S"))
        target.mkdir(parents=True, exist_ok=True)
        metrics = unverified_metrics(
            ("answer_acceptability", "temporal_error", "citation_resolvable",
             "false_premise_refutation", "cost"),
            cases_total=len(cases),
            errors=0,
            model_calls=0,
        )
        payload = {
            "status": "retired",
            "retired": True,
            "blocked_reason": "retired_legacy_reasoning_controller",
            "cases_path": str(path),
            "cases": len(cases),
            "model_calls": 0,
            "ablations": ablations,
            "metrics": metrics,
            "results": [],
            "failures": ["retired: legacy ReasoningController retired under 043 T173; supply a 043 InvestigationSession runner"],
            "elapsed_s": round(time.monotonic() - started, 2),
            "out_dir": str(target),
            "report_md": _retired_report_md(len(cases), ablations),
        }
        (target / "summary.json").write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        (target / "report.md").write_text(payload["report_md"], encoding="utf-8")
        return payload

    active_runner = case_runner or _real_case
    results: list[dict[str, Any]] = []
    failures: list[str] = []
    for case in cases:
        try:
            result = active_runner(case, ablations=ablations)
        except Exception as exc:  # noqa: BLE001 - 单题失败必须进总分母并记录
            detail = f"{case['case_id']}: {type(exc).__name__}: {exc}"
            failures.append(detail)
            results.append(_score_error_case(case, detail))
            continue
        if not isinstance(result, dict):
            detail = f"{case['case_id']}: invalid_output"
            failures.append(detail)
            results.append(_score_error_case(case, detail, error_kind="invalid_output"))
            continue
        scored = _score_case(case, result)
        if scored.get("error"):
            failures.append(f"{case['case_id']}: {scored.get('error_detail') or scored.get('termination')}")
        results.append(scored)

    total_calls = count_model_calls(results)
    status = normalize_evaluator_status(model_calls=total_calls, retired=False)
    if status == "blocked(no_model_call)":
        failures.append("blocked(no_model_call): total model_calls == 0; cannot emit measured metrics")
        metrics: dict[str, Any] = unverified_metrics(
            ("answer_acceptability", "temporal_error", "citation_resolvable",
             "false_premise_refutation", "cost"),
            cases_total=len(cases),
            errors=sum(1 for row in results if row.get("error")),
            model_calls=0,
        )
        report_md = _blocked_report_md(len(cases), ablations, failures)
    else:
        metrics = _aggregate(results, total_cases=len(cases))
        report_md = _measured_report_md(metrics, ablations)

    target = Path(out_dir) if out_dir else (
        REPO / "var" / "eval" / "dr_v1" / time.strftime("%Y%m%d-%H%M%S"))
    target.mkdir(parents=True, exist_ok=True)
    payload = {
        "status": status,
        "cases_path": str(path),
        "cases": len(cases),
        "model_calls": total_calls,
        "ablations": ablations,
        "metrics": metrics,
        "results": results,
        "failures": failures,
        "elapsed_s": round(time.monotonic() - started, 2),
        "out_dir": str(target),
        "report_md": report_md,
    }
    (target / "summary.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    (target / "report.md").write_text(payload["report_md"], encoding="utf-8")
    return payload


def _retired_report_md(cases_count: int, ablations: dict) -> str:
    return "\n".join([
        "# dr_v1 深推理评测（已退役 · retired）",
        "",
        f"- 题数：{cases_count}",
        "- 状态：`retired`（旧 `ReasoningController` 已被 043 退役；禁止零调用冒充 `measured`）",
        f"- 消融：{json.dumps(ablations, ensure_ascii=False)}",
    ])


def _blocked_report_md(cases_count: int, ablations: dict, failures: list[str]) -> str:
    lines = [
        "# dr_v1 深推理评测（已阻断 · blocked(no_model_call)）",
        "",
        f"- 题数：{cases_count}",
        "- 状态：`blocked(no_model_call)`（模型调用次数为 0，禁止输出已测指标）",
        f"- 消融：{json.dumps(ablations, ensure_ascii=False)}",
    ]
    if failures:
        lines.extend(["", "## 失败与阻断", *[f"- {item}" for item in failures[:30]]])
    return "\n".join(lines)


def _measured_report_md(metrics: dict, ablations: dict) -> str:
    lines = [
        "# dr_v1 深推理评测（真实运行）",
        "",
        f"- 题数：{metrics['cases']}（含分母失败数：{metrics.get('error_count', 0)}）",
        f"- 可接受率：{metrics['acceptable_rate']}",
        f"- 拒答正确率：{metrics['refusal_rate']}",
        f"- 时序误差中位数：{metrics['temporal_error_median_s']} s",
        f"- 引用可解析率：{metrics['citation_rate']}",
        f"- 覆盖均值：{metrics['coverage_mean']}",
        f"- 调用中位数：{metrics['calls_median']}",
        f"- 消融：{json.dumps(ablations, ensure_ascii=False)}",
        "",
        "| 题型 | 题数 | 可接受率 |",
        "|------|------|----------|",
    ]
    for key, value in (metrics.get("by_type") or {}).items():
        lines.append(f"| {key} | {value['cases']} | {value['acceptable_rate']} |")
    return "\n".join(lines)
