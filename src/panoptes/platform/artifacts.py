"""产物解读：把任务目录里的真实产物整理成前端要的形状。

**形状与零依赖预览数据面（`web/server.py`）完全一致**——前台同一个渲染路径消费两者，
所以这里的字段名不是"平台自定的"，而是 005 契约的一部分。差异只有一处：
平台在详情里多给一个 `platform` 块（生命周期、进度、所用模型），预览数据面没有生命周期。
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from .derive import (  # noqa: F401 - progress_to_stages 供 app 层调用，保持单点
    derive_stages,
    derive_status,
    event_stats,
    progress_from_jsonl,
    progress_to_stages,
)


def _read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def sanitize_uri(uri: str, *, repo_root: Path | None = None) -> str:
    """把产物里的**绝对路径**改写为相对路径（FR-051：产物不记录绝对路径）。"""
    if not uri:
        return uri
    p = Path(uri)
    if repo_root and p.is_absolute() and p.is_relative_to(repo_root):
        return str(p.relative_to(repo_root))
    return uri


def find_package(run_root: Path) -> tuple[Path, dict] | tuple[None, None]:
    """在任务目录下找观影包（引擎实际目录是 `<out>/<video_id>_<n_frames>/`）。"""
    if not run_root.exists():
        return None, None
    for cand in sorted(run_root.glob("*/player_package.json")):
        pkg = _read_json(cand)
        if pkg:
            return cand.parent, pkg
    pkg = _read_json(run_root / "player_package.json")
    if pkg:
        return run_root, pkg
    return None, None


def summary_from_package(run_dir: Path, pkg: dict, run_log: dict | None = None,
                         lang: str = "zh") -> dict:
    """任务摘要（与预览数据面同形状；`id` 由调用方覆盖成平台任务 id）。

    `lang` 决定**说明文字**的语言（界面语言）；产物自身的语言记在 `text_lang` 里——
    两者可能不同（用中文跑的任务在英文界面里打开），界面必须能说清这件事。
    """
    events = pkg.get("events") or []
    status, status_note = derive_status(pkg, lang)
    video = pkg.get("video") or {}
    return {
        "id": run_dir.name,
        "source": "platform",
        "video": {
            "name": (video.get("uri") or "").split("/")[-1] or video.get("video_id", ""),
            "uri": video.get("uri", ""),
            "n_frames": video.get("n_frames"),
            "fps": video.get("fps"),
            "duration_s": video.get("duration_s"),
            "width": video.get("width"),
            "height": video.get("height"),
            "below_720p": video.get("below_720p", False),
        },
        "scenario_pack": pkg.get("scenario_pack", ""),
        "text_lang": pkg.get("lang", ""),
        "generated_at": pkg.get("generated_at", ""),
        "status": status,
        "status_note": status_note,
        "layers": pkg.get("layers") or {},
        "stages": derive_stages(pkg, run_log),
        "events": event_stats(events, pkg.get("reportable_event_ids"), pkg.get("non_reportable_event_ids")),
        "cost": {
            "calls": (pkg.get("budget") or {}).get("calls", 0),
            "calls_budget": (pkg.get("budget") or {}).get("calls_budget", 0),
            "input_tokens": (pkg.get("budget") or {}).get("input_tokens", 0),
            "token_budget": (pkg.get("budget") or {}).get("token_budget", 0),
            "cached_windows": (pkg.get("budget") or {}).get("cached_windows", 0),
            "degradations": len((pkg.get("budget") or {}).get("degradations") or []),
        },
        "windows": len(pkg.get("windows") or []),
        "spikes": len(pkg.get("spikes") or []),
        "stub_generated": bool(pkg.get("stub_generated")),
        "has": {
            "package": True,
            "run_log": bool(run_log),
            "events": False,     # 由调用方按任务目录实际文件覆盖
            "report": False,
            "video": False,
            "annotated": False,
            "contact_sheet": False,
            "frames": False,
        },
    }


def fill_has(summary: dict, run_dir: Path) -> dict:
    """按任务目录里的实际文件，如实标注"哪些产物存在"。"""
    has = summary.get("has") or {}
    has.update({
        "events": (run_dir / "events.json").exists(),
        "report": (run_dir / "report.md").exists(),
        "annotated": (run_dir / "video_annotated.mp4").exists(),
        "contact_sheet": (run_dir / "contact_sheet.jpg").exists(),
        "frames": (run_dir / "frames").is_dir() and any((run_dir / "frames").iterdir()),
    })
    summary["has"] = has
    return summary


#: 允许下载的产物白名单（不做目录穿越，也不暴露中间缓存）
ARTIFACTS = (
    "report.md", "report.html", "events.json", "player_package.json",
    "video_annotated.mp4", "contact_sheet.jpg", "run_log.json",
)


def progress_of(task: dict, progress_dir: Path) -> dict:
    """读任务进度文件（引擎按阶段追加写）。没有文件时只回生命周期事实，不编造阶段。"""
    path = progress_dir / f"{task['id']}.jsonl"
    if not path.exists():
        return {"stage": "", "stages": {}, "note": "", "ended": False}
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return {"stage": "", "stages": {}, "note": "", "ended": False}
    return progress_from_jsonl(lines)


def platform_block(task: dict, *, progress: dict, queue_position: int = 0,
                   text_lang: str = "") -> dict:
    """平台自有块（生命周期/进度/模型/产物语言），与产物口径的 `status` 并列而非替代。

    `text_lang` = 产物的语言（提交时决定）。界面语言与它不一致时，界面应当**说清**
    哪些文字是引擎原文，而不是假装它们也是当前语言。
    """
    return {
        "status": task.get("status", ""),
        "text_lang": text_lang or task.get("lang", ""),
        "mode": task.get("mode", "scan"),
        "created_at": task.get("created_at", ""),
        "started_at": task.get("started_at"),
        "ended_at": task.get("ended_at"),
        "error": task.get("error", ""),
        "exit_code": task.get("exit_code"),
        "owner": task.get("owner", ""),
        "tenant": task.get("tenant", ""),
        "queue_position": queue_position if task.get("status") == "queued" else 0,
        "cancel_requested": bool(task.get("cancel_requested")),
        "progress": progress,
        "model": {
            "source": task.get("model_source", ""),
            "label": task.get("model_label", ""),
            "fast": task.get("model_fast", ""),
            "strong": task.get("model_strong", ""),
        },
    }


def observability(runs: list[tuple[str, Path]], *, scope_label: str) -> dict:
    """双速模型可观测：逐窗时延按提示词版本聚类（租户范围内）。

    与预览数据面的差别：这里能给出**权威**的通道归属（任务表里存了 model_source / 模型名），
    不再只靠提示词版本推断。
    """
    samples, by_prompt, by_model = [], {}, {}
    stub_runs: list[str] = []
    for task_id, run_dir in runs:
        pkg = _read_json(run_dir / "player_package.json") or {}
        if pkg.get("stub_generated"):
            stub_runs.append(task_id)
        log = _read_json(run_dir / "run_log.json") or {}
        for w in (pkg.get("windows") or []):
            if w.get("from_cache"):
                continue
            pv = w.get("prompt_version") or "unknown"
            rec = {
                "task": task_id,
                "t_start": w.get("t_start"),
                "prompt_version": pv,
                "fps": w.get("fps"),
                "latency_s": w.get("latency_s"),
                "input_tokens": w.get("input_tokens"),
                "output_tokens": w.get("output_tokens"),
                "parse_failed": w.get("parse_failed", False),
                "control_role": w.get("control_role", ""),
            }
            samples.append(rec)
            by_prompt.setdefault(pv, []).append(rec)
        seen_models = set((log.get("stats") or {}).get("models_used") or [])
        seen_models |= set((pkg.get("stats") or {}).get("models_used") or [])
        for m in seen_models:
            by_model[m] = by_model.get(m, 0) + 1

    def agg(rows):
        lat = sorted(r["latency_s"] for r in rows if r.get("latency_s") is not None)
        if not lat:
            return None
        import math as _math

        def pick(q):
            return lat[max(0, min(len(lat) - 1, _math.ceil(q * len(lat)) - 1))]
        return {
            "n": len(rows),
            "latency_n": len(lat),
            "latency_min": round(lat[0], 2),
            "latency_p50": round(pick(0.5), 2),
            "latency_p95": round(pick(0.95), 2),
            "latency_max": round(lat[-1], 2),
            "parse_failed": sum(1 for r in rows if r.get("parse_failed")),
            "calls_with_tokens": sum(1 for r in rows if r.get("input_tokens")),
        }

    channel_of = {"v-sweep": "fast", "v-gap": "fast", "v-track": "strong", "v-verify": "strong"}
    by_channel: dict[str, list] = {}
    for pv, rows in by_prompt.items():
        base = pv.split("@")[0]
        by_channel.setdefault(channel_of.get(base, "other"), []).extend(rows)

    return {
        "window": scope_label,
        "generated_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "samples": samples,
        "by_prompt": [{"prompt_version": k, **(agg(v) or {})} for k, v in sorted(by_prompt.items())],
        "by_channel": [{"channel": k, **(agg(v) or {})} for k, v in sorted(by_channel.items())],
        "models_used": [{"model": k, "runs": v} for k, v in sorted(by_model.items(), key=lambda kv: -kv[1])],
        "notes": ([
            f"⚠️ 统计包含 {len(stub_runs)} 个**桩运行**产物（{'、'.join(stub_runs)}）："
            f"调用次数与时延由桩客户端注入，不代表真实模型表现。"
        ] if stub_runs else []) + [
            "统计口径：端到端单次调用耗时（latency_s），只计**未命中缓存**的窗口；缓存命中不产生调用，故不计入。",
            "通道归属按提示词版本推断（v-sweep / v-gap → 快通道，v-track / v-verify → 强通道）；"
            "模型名来自 run_log.stats.models_used。",
        ] if samples else ["本租户暂无逐窗调用记录（先提交一次全流程分析）。"],
    }
