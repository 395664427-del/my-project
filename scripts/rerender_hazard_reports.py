#!/usr/bin/env python3
"""用现有产物重新生成报告（hazard / 碰撞），不重新调用模型。

用途：报告版式升级后，把历史任务从"流水账 + 原始 JSON"重排成
"明确结论 / 结论速览 / 场景 / 事件 / 定性 / 定量 / 复核 / 关键帧"。

数据来源全部是运行目录里已有的 `events.json` / `run_log.json` /
`player_package.json`；本脚本只做结构化整理与渲染，不产生新判断。

用法：
    python scripts/rerender_hazard_reports.py --root var/tasks
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from panoptes.models.budget import BudgetLedger, DegradeEvent  # noqa: E402
from panoptes.models.candidate import ControlWindowResult  # noqa: E402
from panoptes.models.event import Event  # noqa: E402
from panoptes.models.evidence import ReviewTrace  # noqa: E402
from panoptes.models.profile import AnalysisPlan, VideoProfile  # noqa: E402
from panoptes.models.report import Report, ReportEventType, RunStats  # noqa: E402
from panoptes.pipeline.p6_report import render_html, render_markdown  # noqa: E402
from panoptes.pipeline.report_narrative import localized_text  # noqa: E402
from panoptes.scenario import loader as scenario_loader  # noqa: E402


def _bi(zh: str, en: str) -> str:
    return f"[[zh]]{zh}[[/zh]][[en]]{en}[[/en]]"


def _quote_observation(event: Event, lang: str) -> str:
    tag = f"[{lang}]"
    for quote in event.evidence.model_quotes:
        if not quote.startswith(tag):
            continue
        text = re.sub(r"[（(][^（）()]*[）)]\s*$", "", quote[len(tag):].strip()).strip()
        if text:
            return text
    return ""


def _rationale_part(event: Event, lang: str, markers: tuple[str, ...]) -> str:
    raw = localized_text(event.rationale or "", lang)
    for marker in markers:
        if marker in raw:
            return raw.split(marker, 1)[1].strip("； ")
    return ""


def _source(event: Event, lang: str) -> str:
    raw = localized_text(event.rationale or "", lang)
    for marker in ("可能来源：", "Possible source:"):
        if marker in raw:
            text = raw.split(marker, 1)[1]
            return re.split(r"[；;。]", text, maxsplit=1)[0].strip()
    return ""


def _engine_from_notes(event: Event) -> str:
    measurement = event.evidence.measurement
    if measurement is None:
        return ""
    for lang in ("zh", "en"):
        text = localized_text(measurement.notes or "", lang)
        hit = re.search(r"(?:小模型|Small model)\s*([A-Za-z0-9_+\-]+)", text)
        if hit:
            return hit.group(1)
    return ""


def _match(items: list[dict], event: Event) -> dict | None:
    best: tuple[float, dict] | None = None
    for item in items:
        distance = abs(float(item.get("t_start") or 0) - event.t_start)
        if distance <= 0.35 and (best is None or distance < best[0]):
            best = (distance, item)
    return best[1] if best else None


def _enrich(events: list[Event], run_log: dict) -> None:
    hazard = run_log.get("hazard") or {}
    small = hazard.get("smallmodel") or {}
    candidates = small.get("candidates") or []
    reviews = hazard.get("reviews") or []
    for event in events:
        event.observation_zh = event.observation_zh or _quote_observation(event, "zh")
        event.observation_en = event.observation_en or _quote_observation(event, "en")
        event.source_zh = event.source_zh or _source(event, "zh")
        event.source_en = event.source_en or _source(event, "en")
        measurement = event.evidence.measurement
        if measurement is None:
            continue
        candidate = _match(candidates, event)
        if candidate:
            measurement.metrics = {
                str(key): value for key, value in (candidate.get("metrics") or {}).items()
            }
            measurement.trigger = str(candidate.get("metric") or "")
        measurement.engine = measurement.engine or _engine_from_notes(event)
        review = _match(reviews, event)
        if review:
            reason_zh = _rationale_part(
                event, "zh", ("；窗口动态：", "窗口动态：", "; Review: ", "Review: ")
            )
            reason_en = _rationale_part(
                event, "en", ("；窗口动态：", "窗口动态：", "; Review: ", "Review: ")
            )
            measurement.review = ReviewTrace(
                model=str(review.get("model") or ""),
                prompt_version=str(review.get("prompt_version") or ""),
                verdict="hazard" if review.get("is_hazard") else
                        ("failed" if review.get("is_hazard") is None else "rejected"),
                severity=str(review.get("severity") or ""),
                confidence=review.get("confidence"),
                latency_s=review.get("latency_s"),
                input_tokens=review.get("input_tokens"),
                output_tokens=review.get("output_tokens"),
                reason=_bi(reason_zh or "—", reason_en or "—"),
                error=str(review.get("error") or ""),
            )


def _limitations(run_log: dict, ledger: BudgetLedger) -> list[str]:
    hazard = run_log.get("hazard") or {}
    small = hazard.get("smallmodel") or {}
    engine = small.get("engine") or "cv"
    frames = small.get("frames_analyzed") or 0
    brightness = small.get("mean_brightness")
    cuts = small.get("scene_cuts") or 0
    camera = ""
    for note in small.get("notes") or []:
        hit = re.search(r"机位判定\s*(\w+)", str(note))
        if hit:
            camera = hit.group(1)
            break
    brightness_text = "—" if brightness is None else f"{float(brightness):g}"
    out = [
        _bi(
            f"小模型 {engine} 分析 {frames} 帧；平均亮度 {brightness_text}；"
            f"机位判定 {camera or '未知'}；场景切换 {cuts} 次。",
            f"Small model {engine} analyzed {frames} frames; mean brightness "
            f"{brightness_text}; camera mode {camera or 'unknown'}; {cuts} scene cut(s).",
        ),
        _bi(
            "hazard 模式的证据链为「小模型候选 + 轨迹指标 + 大模型复核」，"
            "不是 L4 碰撞物理测量；确认事件仍为疑似，需人工复核原始视频。",
            "The hazard evidence chain is 'small-model candidate + track metrics + "
            "large-model review', not an L4 collision measurement; confirmed events "
            "remain suspected and require human review of the source video.",
        ),
    ]
    for item in hazard.get("rejected") or []:
        out.append(_bi(
            f"小模型候选 {float(item.get('t_start') or 0):.1f}-"
            f"{float(item.get('t_end') or 0):.1f}s 已被大模型排除："
            f"{item.get('reason_zh') or item.get('reason_en') or '无明确理由'}",
            f"Small-model candidate {float(item.get('t_start') or 0):.1f}-"
            f"{float(item.get('t_end') or 0):.1f}s was rejected by the large model: "
            f"{item.get('reason_en') or item.get('reason_zh') or 'no explicit reason'}.",
        ))
    for item in hazard.get("failed_reviews") or []:
        out.append(_bi(
            f"候选 {float(item.get('t_start') or 0):.1f}-"
            f"{float(item.get('t_end') or 0):.1f}s 复核失败：{item.get('error')}",
            f"Candidate {float(item.get('t_start') or 0):.1f}-"
            f"{float(item.get('t_end') or 0):.1f}s review failed: {item.get('error')}",
        ))
    if ledger.floor_note:
        out.append(_bi(ledger.floor_note, ledger.floor_note_en))
    return out


def _profile(run_log: dict, pkg: dict) -> VideoProfile:
    video = run_log.get("video") or pkg.get("video") or {}
    width, _, height = str(video.get("resolution") or "0x0").partition("x")
    package_video = pkg.get("video") or {}
    return VideoProfile(
        video_id=str(video.get("id") or package_video.get("video_id") or "video"),
        path=str(package_video.get("uri") or ""),
        n_frames=int(video.get("n_frames") or package_video.get("n_frames") or 1),
        fps=float(video.get("fps") or package_video.get("fps") or 25.0),
        width=max(1, int(width or package_video.get("width") or 1)),
        height=max(1, int(height or package_video.get("height") or 1)),
        has_audio=bool(package_video.get("has_audio")),
        black_frame_ratio=float(package_video.get("black_frame_ratio") or 0.0),
        container_duration_s=video.get("container_duration_s"),
        capture_time=package_video.get("capture_time"),
        location_text=package_video.get("location_text"),
        notes=list(video.get("notes") or []),
    )


def _budget(run_log: dict, duration_s: float) -> BudgetLedger:
    raw = run_log.get("budget") or {}
    calls_budget = max(1, int(raw.get("calls_budget") or 1))
    token_budget = max(1, int(raw.get("token_budget") or 1))
    degradations = []
    for item in raw.get("degradations") or []:
        try:
            degradations.append(DegradeEvent.model_validate(item))
        except Exception:
            continue
    return BudgetLedger(
        video_duration_s=max(0.1, duration_s),
        max_calls_per_minute=calls_budget,
        max_input_tokens_per_minute=token_budget,
        min_call_budget=calls_budget,
        min_token_budget=token_budget,
        calls=int(raw.get("calls") or 0),
        input_tokens=int(raw.get("input_tokens") or 0),
        output_tokens=int(raw.get("output_tokens") or 0),
        cached_windows=int(raw.get("cached_windows") or 0),
        degradations=degradations,
        skipped_stages=list(raw.get("skipped_stages") or []),
        exhausted=bool(raw.get("exhausted")),
    )


def _collision_limitations(events: list[Event], ledger: BudgetLedger) -> list[str]:
    out: list[str] = []
    for event in events:
        for item in event.limitations:
            if item and item not in out:
                out.append(item)
    for item in ledger.degradations:
        out.append(_bi(item.describe_zh(), item.describe_en()))
    if ledger.floor_note:
        out.append(_bi(ledger.floor_note, ledger.floor_note_en))
    return out


def rerender(run_dir: Path) -> bool:
    events_path = run_dir / "events.json"
    if not events_path.is_file():
        return False
    events_doc = json.loads(events_path.read_text(encoding="utf-8"))
    hazard_mode = events_doc.get("mode") == "hazard"
    run_log = json.loads((run_dir / "run_log.json").read_text(encoding="utf-8"))
    pkg_path = run_dir / "player_package.json"
    pkg = json.loads(pkg_path.read_text(encoding="utf-8")) if pkg_path.is_file() else {}

    events = [Event.model_validate(item) for item in events_doc.get("events") or []]
    if hazard_mode:
        _enrich(events, run_log)
    profile = _profile(run_log, pkg)
    plan = AnalysisPlan.model_validate(run_log["plan"])
    ledger = _budget(run_log, profile.duration_s)
    if hazard_mode:
        suggestions = [
            _bi(
                f"复核原始视频 {event.t_start:.1f}-{event.t_end:.1f}s（{event.name_zh}），"
                f"核对小模型证据帧与现场情况。",
                f"Verify the source video at {event.t_start:.1f}-{event.t_end:.1f}s "
                f"({event.name_en}) against the small-model evidence frames.",
            )
            for event in events
        ]
    else:
        suggestions = [
            _bi(
                f"复核原始视频 {event.t_start:.1f}-{event.t_end:.1f}s（{event.name_zh}），"
                f"核对关键帧与定量测量结论。",
                f"Verify the source video at {event.t_start:.1f}-{event.t_end:.1f}s "
                f"({event.name_en}) against the key frames and quantitative measurement.",
            )
            for event in events
        ]
    stats = RunStats.model_validate(run_log.get("stats") or {})
    if stats.end_to_end_s is None:
        latency_total = (run_log.get("hazard") or {}).get("latency", {}).get("total_s")
        if isinstance(latency_total, (int, float)):
            stats.end_to_end_s = round(float(latency_total), 3)
    pack_id = str(events_doc.get("scenario_pack") or "").split("@")[0]
    try:
        pack = scenario_loader.load(pack_id) if pack_id else None
    except Exception:
        pack = None
    checked_types = [
        ReportEventType(id=e.id, name_zh=e.name_zh, name_en=e.name_en, label=e.label)
        for e in (pack.event_types if pack else [])
    ]
    report = Report(
        lang=str(events_doc.get("lang") or "zh"),
        profile=profile,
        plan=plan,
        events=events,
        ledger=ledger,
        limitations=_limitations(run_log, ledger) if hazard_mode else _collision_limitations(events, ledger),
        control=ControlWindowResult.model_validate(run_log.get("control") or {}),
        human_review_suggestions=suggestions,
        stats=stats,
        scenario_pack=str(events_doc.get("scenario_pack") or ""),
        checked_event_types=checked_types,
        generated_at=str(pkg.get("generated_at") or ""),
    )
    primary = report.lang if report.lang in ("zh", "en") else "zh"
    for lang in ("zh", "en"):
        md = render_markdown(report, lang=lang)
        html = render_html(md, lang=lang)
        (run_dir / f"report.{lang}.md").write_text(md, encoding="utf-8")
        (run_dir / f"report.{lang}.html").write_text(html, encoding="utf-8")
        if lang == primary:
            (run_dir / "report.md").write_text(md, encoding="utf-8")
            (run_dir / "report.html").write_text(html, encoding="utf-8")

    events_doc["events"] = [event.model_dump(mode="json") for event in events]
    events_path.write_text(
        json.dumps(events_doc, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    if pkg:
        pkg["events"] = events_doc["events"]
        pkg_path.write_text(
            json.dumps(pkg, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    return True


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", default="var/tasks")
    args = parser.parse_args()
    root = Path(args.root)
    if not root.is_dir():
        print(f"root not found: {root}")
        return 1
    count = 0
    for run_dir in sorted(root.glob("*/*")):
        if rerender(run_dir):
            count += 1
            print(run_dir)
    print(f"done: {count} run(s) rerendered")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
