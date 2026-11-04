"""产物解读：把任务目录里的真实产物整理成前端要的形状。

**形状与零依赖预览数据面（`web/server.py`）完全一致**——前台同一个渲染路径消费两者，
所以这里的字段名不是"平台自定的"，而是 005 契约的一部分。差异只有一处：
平台在详情里多给一个 `platform` 块（生命周期、进度、所用模型），预览数据面没有生命周期。
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from ..llm.calllog import read_calls
from .derive import (  # noqa: F401 - progress_to_stages 供 app 层调用，保持单点
    derive_stages,
    derive_status,
    event_stats,
    flow_order,
    flow_stages,
    is_flow_mode,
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
                         lang: str = "zh", mode: str = "",
                         progress: dict | None = None) -> dict:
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
        # 统计/监测型任务的产物里没有 P0–P6 阶段（`plan.stages` 为空、无帧差 spikes），
        # 硬套碰撞管线会把已经跑完的台账管线显示成"七步全待执行"。
        "stages": (flow_stages(mode, progress) if is_flow_mode(mode)
                   else derive_stages(pkg, run_log)),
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
#: 双语言报告是 001 的加法产物：`report.md/html` 仍等于"提交时请求的语言"版本。
ARTIFACTS = (
    "report.md", "report.html",
    "report.zh.md", "report.zh.html", "report.en.md", "report.en.html",
    "events.json", "player_package.json", "perception.json",
    "video_annotated.mp4", "contact_sheet.jpg", "run_log.json",
)

#: 任务结束后同步到对象存储的白名单（帧单独按 `frames/` 前缀收集）
#: 016 并行分析产物在 `superpod/` 子目录；只列白名单文件，不递归整棵树。
SUPERPOD_ARTIFACTS = (
    "superpod/plan.json", "superpod/summary.json", "superpod/coverage.json",
    "superpod/costs.json", "superpod/claims.json", "superpod/detections.json",
    "superpod/coordinator.json", "superpod/capability_gap.json",
    "superpod/tasks.jsonl", "superpod/results.jsonl", "superpod/events.jsonl",
    "superpod/conflicts.jsonl", "superpod/tiles.jsonl",
)
SYNC_ARTIFACTS = ARTIFACTS + SUPERPOD_ARTIFACTS

#: 报告语言列表：只认实际存在的文件，不按"应该有什么"编造
REPORT_LANGS = ("zh", "en")


def report_langs(run_dir: Path | None) -> list[str]:
    if run_dir is None:
        return []
    return [lang for lang in REPORT_LANGS if (run_dir / f"report.{lang}.md").is_file()]


def report_available(run_dir: Path | None) -> bool:
    """报告是否真实存在：新产物有 `report.{lang}.md`，旧产物只有 `report.md`。"""
    if run_dir is None:
        return False
    return (run_dir / "report.md").is_file() or bool(report_langs(run_dir))


def artifacts_on_disk(run_dir: Path | None) -> list[tuple[str, Path]]:
    """返回 `(相对名, 路径)`；`frames/xxx.jpg` 保持相对名，便于对象键与清单一致。"""
    if run_dir is None or not run_dir.is_dir():
        return []
    out: list[tuple[str, Path]] = []
    for name in SYNC_ARTIFACTS:
        path = run_dir / name
        if path.is_file():
            out.append((name, path))
    frames = run_dir / "frames"
    if frames.is_dir():
        for path in sorted(frames.iterdir()):
            if path.is_file() and path.suffix.lower() in (".jpg", ".jpeg", ".png"):
                out.append((f"frames/{path.name}", path))
    return out


def build_manifest(run_dir: Path | None, *, tenant_id: str, user_id: str,
                   task_id: str) -> dict:
    """产物清单（名 → 对象键/大小/sha256）。不含绝对路径，不写用户输入到键里。"""
    from .storage import safe_name, task_prefix

    prefix = task_prefix(tenant_id, user_id, task_id)
    manifest: dict[str, dict] = {}
    for name, path in artifacts_on_disk(run_dir):
        key = f"{prefix}/{name}" if ("/" in name) else f"{prefix}/{safe_name(name)}"
        try:
            data = path.read_bytes()
        except OSError:
            continue
        manifest[name] = {
            "key": key,
            "size_bytes": len(data),
            "sha256": __import__("hashlib").sha256(data).hexdigest(),
        }
    return manifest


def sync_to_storage(db, storage, task: dict, run_dir: Path | None) -> dict:
    """把任务产物同步到对象存储。

    **失败不伪造成功**：单个对象失败会记进 `errors`，任务仍可 `succeeded`，
    但清单里不会出现"没传上去的名字"；详情页据实标注哪些可取回。
    """
    from . import repo
    from .storage import StorageError

    tenant_id = task["tenant_id"]
    user_id = task["user_id"]
    task_id = task["id"]
    objects = artifacts_on_disk(run_dir)
    manifest: dict[str, dict] = {}
    errors: list[dict] = []
    for name, path in objects:
        try:
            manifest[name] = _put_artifact(db, storage, tenant_id, user_id, task_id,
                                           name, path, video_id=task.get("video_id", ""))
        except StorageError as exc:
            errors.append({"name": name, "error": exc.code})
        except Exception as exc:  # noqa: BLE001 - 同步失败不能让任务变成"失败"
            errors.append({"name": name, "error": type(exc).__name__})
    if errors:
        repo.audit(db, action="artifact_sync", tenant_id=tenant_id, user_id=user_id,
                   target=task_id, result="partial",
                   detail=f"{len(manifest)} ok / {len(errors)} failed: "
                          + ",".join(e["name"] for e in errors)[:300])
    return {"ok": not errors, "errors": errors, "manifest": manifest,
            "prefix": (next(iter(manifest.values()))["key"].rsplit("/", 1)[0] if manifest else "")}


def _put_artifact(db, storage, tenant_id: str, user_id: str, task_id: str,
                  name: str, path: Path, *, video_id: str = "") -> dict:
    from . import repo
    from .storage import task_key

    key = f"tasks/{tenant_id}/{user_id}/{task_id}/{name}" if name.startswith("frames/") else \
        task_key(tenant_id, user_id, task_id, name)
    info = storage.put(key, path, content_type=guess_type(path),
                       scope=(tenant_id, user_id))
    kind = ("frame" if name.startswith("frames/") else
            "report" if name.startswith("report.") else
            "events" if name == "events.json" else
            "package" if name == "player_package.json" else
            "perception" if name == "perception.json" else
            "annotated_video" if name == "video_annotated.mp4" else
            "contact_sheet" if name == "contact_sheet.jpg" else
            "run_log" if name == "run_log.json" else "other")
    repo.upsert_storage_object(
        db, tenant_id=tenant_id, user_id=user_id, kind=kind, object_key=key,
        size_bytes=int(info.get("size_bytes") or 0), sha256=str(info.get("sha256") or ""),
        content_type=str(info.get("content_type") or ""), task_id=task_id, video_id=video_id,
    )
    return {"key": key, "size_bytes": int(info.get("size_bytes") or 0),
            "sha256": str(info.get("sha256") or "")}


def guess_type(path: Path) -> str:
    import mimetypes

    ctype, _ = mimetypes.guess_type(str(path))
    return ctype or "application/octet-stream"


def manifest_of(task: dict) -> dict:
    """从任务行读清单；损坏/空清单回 `{}`（不把解析失败当"没有产物"）。"""
    raw = task.get("artifacts_manifest_json") or "{}"
    try:
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}
    except (TypeError, ValueError):
        return {}


def progress_of(task: dict, progress_dir: Path) -> dict:
    """读任务进度文件（引擎按阶段追加写）。没有文件时只回生命周期事实，不编造阶段。"""
    path = progress_dir / f"{task['id']}.jsonl"
    if not path.exists():
        return {"stage": "", "stages": {}, "note": "", "ended": False, "plan": None, "pipeline": None}
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return {"stage": "", "stages": {}, "note": "", "ended": False, "plan": None, "pipeline": None}
    return progress_from_jsonl(lines)


def _calls_path(run_dir: Path | None) -> Path | None:
    """台账在任务根目录；有产物时调用方常拿到 `<out>/<video>_<frames>/`，需回退父目录。"""
    if run_dir is None:
        return None
    direct = run_dir / "llm_calls.jsonl"
    if direct.is_file():
        return direct
    parent = run_dir.parent / "llm_calls.jsonl"
    return parent if parent.is_file() else None


def task_usage(task: dict, run_dir: Path | None) -> dict:
    """任务用量：跑动中从逐笔台账实时汇总，结束后以数据库为准。

    运行中 `tasks` 行的 calls/tokens 还是 0（入库发生在任务结束后）；如果界面只读任务行，
    用户会看到"跑了两分钟、调用 0 次"。台账是引擎逐笔追加的，跑动中就能读到真实值。
    """
    try:
        entries = read_calls(_calls_path(run_dir))
    except OSError:
        entries = []   # 台账不可读不应让任务详情/对话整体失败
    if entries:
        return {
            "calls": sum(1 for e in entries if not e.get("cached")),
            "cached": sum(1 for e in entries if e.get("cached")),
            "input_tokens": sum(int(e.get("input_tokens") or 0) for e in entries),
            "output_tokens": sum(int(e.get("output_tokens") or 0) for e in entries),
            "source": "ledger",
        }
    return {
        "calls": int(task.get("calls") or 0),
        "cached": None,
        "input_tokens": int(task.get("input_tokens") or 0),
        "output_tokens": int(task.get("output_tokens") or 0),
        "source": "task",
    }


def stage_usage(run_dir: Path | None) -> dict:
    """按阶段聚合逐笔台账：每个阶段真实调用几次、缓存几次、多少 token。"""
    try:
        entries = read_calls(_calls_path(run_dir))
    except OSError:
        entries = []
    out: dict[str, dict] = {}
    for e in entries:
        stage = str(e.get("stage") or "unknown")
        row = out.setdefault(stage, {"calls": 0, "cached": 0, "input_tokens": 0, "output_tokens": 0})
        if e.get("cached"):
            row["cached"] += 1
        else:
            row["calls"] += 1
        row["input_tokens"] += int(e.get("input_tokens") or 0)
        row["output_tokens"] += int(e.get("output_tokens") or 0)
    return out


def _parse_iso(value: object) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def elapsed_seconds(task: dict) -> float | None:
    """从开始执行到结束（或现在）的墙钟秒数；没有开始时间就不编。"""
    start = _parse_iso(task.get("started_at") or task.get("created_at"))
    if not start:
        return None
    end = _parse_iso(task.get("ended_at")) or datetime.now(timezone.utc)
    return round(max(0.0, (end - start).total_seconds()), 1)


def platform_block(task: dict, *, progress: dict, queue_position: int = 0,
                   text_lang: str = "", usage: dict | None = None,
                   plan: dict | None = None, stage_usage: dict | None = None,
                   report_langs: list[str] | None = None) -> dict:
    """平台自有块（生命周期/进度/模型/产物语言），与产物口径的 `status` 并列而非替代。

    `text_lang` = 产物的语言（提交时决定）。界面语言与它不一致时，界面应当**说清**
    哪些文字是引擎原文，而不是假装它们也是当前语言。
    """
    manifest = manifest_of(task)
    return {
        "status": task.get("status", ""),
        "text_lang": text_lang or task.get("lang", ""),
        "mode": task.get("mode", "scan"),
        "created_at": task.get("created_at", ""),
        "started_at": task.get("started_at"),
        "ended_at": task.get("ended_at"),
        "elapsed_s": elapsed_seconds(task),
        "error": task.get("error", ""),
        "exit_code": task.get("exit_code"),
        "owner": task.get("owner", ""),
        "tenant": task.get("tenant", ""),
        "queue_position": queue_position if task.get("status") == "queued" else 0,
        "cancel_requested": bool(task.get("cancel_requested")),
        "attempts": int(task.get("attempts") or 0),
        "quota_overrun": bool(task.get("quota_overrun")),
        "storage_synced": bool(task.get("storage_prefix")) and bool(manifest),
        "report_langs": list(report_langs if report_langs is not None else []),
        "progress": progress,
        "plan": plan or {},
        "usage": usage or task_usage(task, None),
        "stage_usage": stage_usage or {},
        "model": {
            "source": task.get("model_source", ""),
            "profile_id": task.get("model_profile_id", ""),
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
