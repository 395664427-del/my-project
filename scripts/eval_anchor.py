#!/usr/bin/env python3
"""Unified external anchor runner (MINERVA / 4-arm ablation) through core.handle_turn.

Rules enforced here:
- Routes EVERY arm strictly through ``panoptes.agent.core.handle_turn`` ->
  ``InvestigationSession`` -> ``SessionRuntimeAdapter`` (never retired ``run_once``).
- Never imports ``panoptes.llm`` directly (reproducible offline scoring/reporting).
- Isolates each arm in its own fresh temporary SQLite DB + 041 trace so cross-arm
  ``EvidenceUnit`` caches or trace state never bleed across ``agent`` /
  ``single_frame`` / ``uniform`` / ``dense``.
- Never converts unknown tokens or missing model profiles into synthetic ``0`` scores:
  unknown token totals stay ``null`` and missing profiles emit ``BLOCKED(no_model)``.
- Outputs carry explicit MINERVA CC BY 4.0 license and accuracy-scope disclaimers
  ("外部锚点上的选择题准确率" / "multiple-choice accuracy on an external anchor", never
  product accuracy or 043 certification denominator).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import sys
import time
from pathlib import Path
from typing import Any, Callable, Sequence

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from panoptes.agent import agent_runtime, core  # noqa: E402
from panoptes.media.probe import probe as probe_video  # noqa: E402
from panoptes.platform import repo  # noqa: E402
from panoptes.platform.config import PlatformSettings  # noqa: E402
from panoptes.platform.db import Database  # noqa: E402
from panoptes.platform.modelconfig import resolve as resolve_model  # noqa: E402
from panoptes.platform.secrets import SecretBox  # noqa: E402

ARMS: tuple[str, ...] = ("agent", "single_frame", "uniform", "dense")
CHOICE_LETTERS: tuple[str, ...] = ("A", "B", "C", "D", "E")

_EXPLICIT_ANSWER_RE = re.compile(r"(?:答案|Answer|Choice)\s*[:：]\s*\(?([A-E])\)?\b", re.IGNORECASE)
_LEADING_LETTER_RE = re.compile(r"^\s*\(?([A-E])\)?(?:[\.\)\s：:]|$)", re.IGNORECASE)
_STANDALONE_LETTERS_RE = re.compile(r"\b([A-E])\b")

FIXED_SCOPE_ZH = "外部锚点上的选择题准确率（仅供学术对比，不构成产品准确率或事件召回率声明，不进 043 认证分母）。"
FIXED_SCOPE_EN = (
    "multiple-choice accuracy on an external anchor (external benchmark only; "
    "not a product accuracy or event recall claim; excluded from 043 certification)."
)
MINERVA_LICENSE = "CC BY 4.0 (Google DeepMind neptune; third-party YouTube media not redistributed)"


def parse_choice(answer_text: str, options: Sequence[str]) -> str:
    """Deterministic MCQ letter parser: matches explicit answer, leading letter, or exact option."""
    raw = str(answer_text or "").strip()
    if not raw:
        return "refusal"

    explicit = _EXPLICIT_ANSWER_RE.findall(raw)
    unique_explicit = sorted({item.upper() for item in explicit})
    if len(unique_explicit) == 1 and unique_explicit[0] in CHOICE_LETTERS[: max(len(options), 5)]:
        return unique_explicit[0]
    if len(unique_explicit) > 1:
        return "refusal"

    first_line = raw.splitlines()[0].strip()
    lead = _LEADING_LETTER_RE.match(first_line)
    if lead:
        letter = lead.group(1).upper()
        if letter in CHOICE_LETTERS[: max(len(options), 5)]:
            return letter

    norm_raw = re.sub(r"\s+", " ", raw).strip().lower()
    matched_indices = [
        idx for idx, opt in enumerate(options)
        if str(opt or "").strip() and re.sub(r"\s+", " ", str(opt)).strip().lower() == norm_raw
    ]
    if len(matched_indices) == 1 and matched_indices[0] < len(CHOICE_LETTERS):
        return CHOICE_LETTERS[matched_indices[0]]

    standalone = sorted({m.upper() for m in _STANDALONE_LETTERS_RE.findall(first_line)})
    if len(standalone) == 1 and standalone[0] in CHOICE_LETTERS[: len(options)]:
        return standalone[0]
    return "refusal"


def _expected_letter(item: dict[str, Any]) -> str:
    key = str(item.get("answer_key") or "").strip().upper()
    if key.isdigit():
        idx = int(key)
        if 0 <= idx < len(CHOICE_LETTERS):
            return CHOICE_LETTERS[idx]
    if key in CHOICE_LETTERS:
        return key
    options = list(item.get("options") or [])
    ans_text = str(item.get("answer_text") or "").strip().lower()
    for idx, opt in enumerate(options):
        if str(opt).strip().lower() == ans_text and idx < len(CHOICE_LETTERS):
            return CHOICE_LETTERS[idx]
    return ""


def _build_question_prompt(item: dict[str, Any]) -> str:
    options = list(item.get("options") or [])
    lines = [
        "Answer this multiple-choice video question. State the single choice letter in 'Answer: <X>' first, "
        "followed by timestamp evidence.",
        f"Question: {item.get('question', '')}",
        "Options:",
    ]
    for idx, opt in enumerate(options[: len(CHOICE_LETTERS)]):
        lines.append(f"{CHOICE_LETTERS[idx]}. {opt}")
    return "\n".join(lines)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _probe_dict(src_path: Path) -> dict[str, Any]:
    try:
        prof = probe_video(src_path, count_frames=False)
        return {
            "duration_s": float(getattr(prof, "duration_s", 0.0) or 10.0),
            "width": int(getattr(prof, "width", 0) or 320),
            "height": int(getattr(prof, "height", 0) or 240),
            "fps": float(getattr(prof, "fps", 0.0) or 4.0),
            "n_frames": int(getattr(prof, "n_frames", 0) or 40),
        }
    except Exception:  # noqa: BLE001
        import cv2

        cap = cv2.VideoCapture(str(src_path))
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 4.0) or 4.0
        n_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 8)
        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 160)
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 90)
        cap.release()
        return {
            "duration_s": round(max(0.5, n_frames / fps), 3),
            "width": width,
            "height": height,
            "fps": fps,
            "n_frames": n_frames,
        }


def _prepare_arm_storage(
    *, arm: str, arm_dir: Path, selection_items: list[dict[str, Any]], videos_dir: Path,
) -> tuple[Database, PlatformSettings, SecretBox, str, str, dict[str, str]]:
    arm_dir.mkdir(parents=True, exist_ok=True)
    var_dir = arm_dir / "var"
    var_dir.mkdir(parents=True, exist_ok=True)
    db = Database(arm_dir / f"anchor_{arm}.sqlite")
    settings = PlatformSettings(var_dir=var_dir, repo_root=arm_dir, embedded_worker=False, agent_runtime="off")
    box = SecretBox(var_dir / "anchor.key")
    user = repo.bootstrap_admin(
        db,
        username=f"anchor_{arm}",
        password="anchor-eval-non-prod",
        tenant_name=f"AnchorEval_{arm}",
    )["user"]
    tenant_id = str(user["tenant_id"])
    user_id = str(user["id"])

    video_map: dict[str, str] = {}
    seen_files: set[str] = set()
    for item in selection_items:
        raw_vid = str(item.get("video_id") or "")
        if not raw_vid or raw_vid in seen_files:
            continue
        seen_files.add(raw_vid)
        src_path = videos_dir / f"{raw_vid}.mp4"
        if not src_path.is_file():
            continue
        probe_data = _probe_dict(src_path)
        db_vid_id = f"vid_{arm}_{raw_vid}"
        media_dir = var_dir / "uploads" / arm
        media_dir.mkdir(parents=True, exist_ok=True)
        rel_path = f"uploads/{arm}/{raw_vid}.mp4"
        dst_path = var_dir / rel_path
        if not dst_path.exists():
            try:
                dst_path.symlink_to(src_path.resolve())
            except OSError:
                shutil.copy2(src_path, dst_path)
        repo.create_video(
            db,
            tenant_id=tenant_id,
            user_id=user_id,
            name=src_path.name,
            rel_path=rel_path,
            size_bytes=src_path.stat().st_size,
            probe=probe_data,
            video_id=db_vid_id,
            sha256=_sha256_file(src_path),
            storage_key="",
        )
        video_map[raw_vid] = db_vid_id
    return db, settings, box, tenant_id, user_id, video_map


def _export_arm_traces(db: Database, trace_path: Path) -> int:
    rows = db.query("SELECT * FROM agent_run_events ORDER BY seq ASC")
    with trace_path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(dict(row), ensure_ascii=False, default=str) + "\n")
    return len(rows)


def _has_configured_model(profile_id: str = "", *, settings: PlatformSettings | None = None) -> bool:
    """Safely check platform DB model profiles without reading .env files directly."""
    try:
        var_root = Path(settings.var_dir) if settings is not None else ROOT / "var"
        prod_db_path = var_root / "panoptes.db"
        if not prod_db_path.is_file():
            return False
        db = Database(prod_db_path)
        settings_prod = PlatformSettings(var_dir=var_root)
        box = SecretBox(var_root / "secret.key")
        resolved = resolve_model(db, settings_prod, box, user_id="eval", profile_id=profile_id)
        return bool(resolved and getattr(resolved, "configured", False))
    except Exception:  # noqa: BLE001
        return False


def _arm_policy_context(arm: str, duration_s: float) -> dict[str, Any]:
    """Build per-arm execution constraints without adding core.handle_turn dispatch branches."""
    if arm == "single_frame":
        return {
            "eval_arm": arm,
            "single_frame_t": round(max(0.0, float(duration_s or 2.0) * 0.5), 3),
            "tool_execution_policy": {
                "allowed_tool_ids": ["inspect_video_window", "propose_claim"],
                "max_calls_per_tool": 1,
            },
        }
    if arm in {"uniform", "dense"}:
        return {
            "eval_arm": arm,
            "sampling_fps": 0.5 if arm == "uniform" else 2.0,
            "tool_execution_policy": {
                "allowed_tool_ids": ["inspect_video_window", "propose_claim"],
                "max_calls_per_tool": 1,
            },
        }
    return {"eval_arm": "agent"}


def _summarize_arm(arm: str, rows: list[dict[str, Any]]) -> dict[str, Any]:
    if not rows:
        return {
            "arm": arm,
            "status": "empty",
            "count": 0,
            "correct": 0,
            "refusals": 0,
            "errors": 0,
            "accuracy": None,
            "refusal_rate": None,
            "tokens_in_total": None,
            "tokens_out_total": None,
            "wall_s_total": 0.0,
        }
    n = len(rows)
    correct = sum(1 for r in rows if r.get("correct"))
    refusals = sum(1 for r in rows if r.get("choice") == "refusal")
    errors = sum(1 for r in rows if r.get("error"))
    tok_in_vals = [r.get("tokens_in") for r in rows]
    tok_out_vals = [r.get("tokens_out") for r in rows]
    tokens_in_total = (
        int(sum(tok_in_vals)) if all(isinstance(v, int) and not isinstance(v, bool) for v in tok_in_vals) else None
    )
    tokens_out_total = (
        int(sum(tok_out_vals)) if all(isinstance(v, int) and not isinstance(v, bool) for v in tok_out_vals) else None
    )
    by_bucket: dict[str, dict[str, Any]] = {}
    for row in rows:
        bucket = str(row.get("duration_bucket") or "unknown")
        grp = by_bucket.setdefault(bucket, {"count": 0, "correct": 0})
        grp["count"] += 1
        if row.get("correct"):
            grp["correct"] += 1
    for grp in by_bucket.values():
        grp["accuracy"] = round(grp["correct"] / grp["count"], 4) if grp["count"] else None
    return {
        "arm": arm,
        "status": "completed",
        "count": n,
        "correct": correct,
        "refusals": refusals,
        "errors": errors,
        "accuracy": round(correct / n, 4),
        "refusal_rate": round(refusals / n, 4),
        "tokens_in_total": tokens_in_total,
        "tokens_out_total": tokens_out_total,
        "wall_s_total": round(sum(float(r.get("wall_s") or 0.0) for r in rows), 4),
        "by_bucket": by_bucket,
    }


def render_report(metrics: dict[str, Any]) -> str:
    """Render an honest bilingual external-anchor report (never claiming 043/product accuracy)."""
    lines = [
        "# MINERVA 外部锚点四臂对照报告 / External Anchor 4-Arm Report",
        "",
        f"- **License**: {MINERVA_LICENSE}",
        f"- **Scope (ZH)**: {FIXED_SCOPE_ZH}",
        f"- **Scope (EN)**: {FIXED_SCOPE_EN}",
        f"- **Generated at**: {metrics.get('generated_at', '')}",
        "",
        "| Arm | Status | Count | Accuracy | Refusal Rate | Tokens In | Tokens Out | Wall (s) |",
        "|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    for arm, data in (metrics.get("arms") or {}).items():
        acc = f"{data['accuracy']:.1%}" if isinstance(data.get("accuracy"), float) else str(data.get("reason") or "未测/N/A")
        ref = f"{data['refusal_rate']:.1%}" if isinstance(data.get("refusal_rate"), float) else "N/A"
        tin = str(data["tokens_in_total"]) if data.get("tokens_in_total") is not None else "unknown"
        tout = str(data["tokens_out_total"]) if data.get("tokens_out_total") is not None else "unknown"
        lines.append(
            f"| {arm} | {data.get('status')} | {data.get('count', 0)} | {acc} | {ref} | {tin} | {tout} | {data.get('wall_s_total', 0.0)} |"
        )
    lines.append("")
    return "\n".join(lines)


def run_minerva_evaluation(
    *,
    selection_path: Path,
    videos_dir: Path,
    output_dir: Path,
    arms: Sequence[str] = ARMS,
    limit: int | None = None,
    profile_id: str = "",
    runner_factory: Callable[..., Callable[..., Any]] | None = None,
    model_resolver: Callable[[str], bool] | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Run all selected arms against MINERVA items strictly through core.handle_turn."""
    output_dir.mkdir(parents=True, exist_ok=True)
    raw_sel = json.loads(Path(selection_path).read_text(encoding="utf-8"))
    items = [
        dict(item) for item in (raw_sel.get("items") or [])
        if isinstance(item, dict) and (Path(videos_dir) / f"{item.get('video_id')}.mp4").is_file()
    ]
    if limit is not None and limit > 0:
        items = items[: int(limit)]

    requested_arms = tuple(arm for arm in arms if arm in ARMS) or ARMS
    has_model = True
    if runner_factory is None and not dry_run:
        has_model = model_resolver(profile_id) if model_resolver is not None else _has_configured_model(profile_id)

    arm_summaries: dict[str, Any] = {}
    if not has_model:
        for arm in requested_arms:
            arm_summaries[arm] = {
                "arm": arm,
                "status": "blocked",
                "reason": "BLOCKED(no_model)",
                "count": 0,
                "accuracy": None,
                "refusal_rate": None,
                "tokens_in_total": None,
                "tokens_out_total": None,
                "wall_s_total": 0.0,
            }
        metrics = {
            "schema_version": "042-anchor-metrics@1",
            "dataset": "minerva",
            "license": MINERVA_LICENSE,
            "scope_zh": FIXED_SCOPE_ZH,
            "scope_en": FIXED_SCOPE_EN,
            "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "item_count": len(items),
            "arms": arm_summaries,
        }
        (output_dir / "metrics.json").write_text(json.dumps(metrics, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        (output_dir / "report.md").write_text(render_report(metrics), encoding="utf-8")
        return metrics

    for arm in requested_arms:
        db, settings, box, tenant_id, user_id, video_map = _prepare_arm_storage(
            arm=arm,
            arm_dir=output_dir / f"arm_{arm}",
            selection_items=items,
            videos_dir=Path(videos_dir),
        )
        rows: list[dict[str, Any]] = []
        if not dry_run:
            for item in items:
                raw_vid = str(item.get("video_id") or "")
                db_vid = video_map.get(raw_vid)
                if not db_vid:
                    continue
                vid_row = repo.get_video(db, tenant_id, db_vid, user_id) or {}
                arm_ctx = _arm_policy_context(arm, float(vid_row.get("duration_s") or 10.0))
                if runner_factory is not None:
                    runner = runner_factory(arm, item=item, db=db, settings=settings, box=box)
                else:
                    runner = agent_runtime.build_session_turn_runner(
                        db=db, settings=settings, box=box,
                        tenant_id=tenant_id, user_id=user_id,
                        conversation_id=f"conv_{arm}_{item['item_id']}",
                        text=_build_question_prompt(item),
                        lang="en", videos=[vid_row],
                        profile_id=profile_id, pack=None,
                        context=arm_ctx,
                    )
                t0 = time.monotonic()
                err = ""
                out: dict[str, Any] = {}
                try:
                    out = core.handle_turn(
                        db, settings, box,
                        tenant_id=tenant_id, user_id=user_id,
                        conversation_id=f"conv_{arm}_{item['item_id']}",
                        text=_build_question_prompt(item),
                        lang="en", video_ids=[db_vid],
                        context=arm_ctx, profile_id=profile_id,
                        session_turn_runner=runner,
                    )
                except Exception as exc:  # noqa: BLE001
                    err = f"{type(exc).__name__}:{exc}"
                wall_s = round(time.monotonic() - t0, 4)
                answer = out.get("answer") or {}
                answer_text = str((answer.get("text") or {}).get("en") or (answer.get("text") or {}).get("zh") or "")
                choice = parse_choice(answer_text, item.get("options") or []) if not err else "refusal"
                expected = _expected_letter(item)
                run_cost = ((out.get("run") or {}).get("cost") or {})
                ev_budget = (answer.get("evidence_budget") or {})
                tin = run_cost.get("input_tokens")
                tout = run_cost.get("output_tokens")
                # Unknown token accounting MUST remain None rather than 0.
                chat_meta = out.get("chat") or {}
                if run_cost.get("tokens_unknown") or ev_budget.get("tokens_unknown"):
                    tin = None
                    tout = None
                if chat_meta.get("input_tokens") is None:
                    tin = None
                if chat_meta.get("output_tokens") is None:
                    tout = None
                rows.append({
                    "item_id": item["item_id"],
                    "video_id": raw_vid,
                    "arm": arm,
                    "question_type": item.get("question_type"),
                    "duration_bucket": item.get("duration_bucket"),
                    "expected": expected,
                    "choice": choice,
                    "correct": bool(expected and choice == expected and not err),
                    "answer_text": answer_text,
                    "wall_s": wall_s,
                    "tokens_in": tin,
                    "tokens_out": tout,
                    "status": out.get("status") or "error",
                    "error": err,
                })
        (output_dir / f"predictions.{arm}.jsonl").write_text(
            "\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + ("\n" if rows else ""),
            encoding="utf-8",
        )
        _export_arm_traces(db, output_dir / f"trace.{arm}.jsonl")
        arm_summaries[arm] = _summarize_arm(arm, rows)

    metrics = {
        "schema_version": "042-anchor-metrics@1",
        "dataset": "minerva",
        "license": MINERVA_LICENSE,
        "scope_zh": FIXED_SCOPE_ZH,
        "scope_en": FIXED_SCOPE_EN,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "item_count": len(items),
        "arms": arm_summaries,
    }
    (output_dir / "metrics.json").write_text(json.dumps(metrics, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (output_dir / "report.md").write_text(render_report(metrics), encoding="utf-8")
    return metrics


def _parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="External anchor evaluator (MINERVA 4-arm comparison via core.handle_turn).",
    )
    parser.add_argument("command", nargs="?", default="run",
                        choices=("prepare", "items", "run", "score", "report", "replay", "citation"))
    parser.add_argument("--dataset", default="minerva")
    parser.add_argument("--selection", type=Path, default=ROOT / "var" / "anchors" / "minerva" / "selection.json")
    parser.add_argument("--videos-dir", type=Path, default=ROOT / "var" / "anchors" / "minerva" / "videos")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "var" / "anchors" / "minerva" / "runs" / "latest")
    parser.add_argument("--arms", default="agent,single_frame,uniform,dense")
    parser.add_argument("--limit", type=int, default=12)
    parser.add_argument("--profile-id", default="")
    parser.add_argument("--dry-run", action="store_true")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = _parse_args(argv)
    if args.command in {"score", "report", "replay"}:
        metrics_path = args.output_dir / "metrics.json"
        if not metrics_path.is_file():
            print(json.dumps({"error": "metrics_not_found", "path": str(metrics_path)}))
            return 1
        metrics = json.loads(metrics_path.read_text(encoding="utf-8"))
        (args.output_dir / "report.md").write_text(render_report(metrics), encoding="utf-8")
        print(json.dumps(metrics, ensure_ascii=False, indent=2))
        return 0
    arm_list = tuple(item.strip() for item in str(args.arms).split(",") if item.strip())
    metrics = run_minerva_evaluation(
        selection_path=args.selection,
        videos_dir=args.videos_dir,
        output_dir=args.output_dir,
        arms=arm_list,
        limit=args.limit,
        profile_id=args.profile_id,
        dry_run=bool(args.dry_run),
    )
    print(json.dumps(metrics, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
