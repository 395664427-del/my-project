"""把分析产物与任意视频变成可检索记录（004 US1/US2/P2/P3）。

P1 先索引**事件**与**报告块**；P2/P3 增加两类视觉记录：
- 分析任务的证据帧（来自 `player_package.json` 的 `evidence.frames`）；
- 任意上传视频的抽样帧（不要求跑事故管线，东京街头/医院/学校等素材也能搜）。

索引写入是幂等的：同一 `(generation, tenant, source_type, content_type, source_id)`
重复处理只更新、不新增；重跑任务/重新入库后旧条目会被 tombstone，不会重复计数。
"""

from __future__ import annotations

import json
import re
import shutil
import tempfile
import threading
from pathlib import Path
from typing import Any

from ..platform import artifacts
from ..platform import repo as platform_repo
from ..platform.db import Database
from . import frames as frames_mod
from . import repo
from .embeddings import EmbedderUnavailable, Embedder, get_embedder, supports_images
from .errors import RetrievalError
from .text import normalize_text

_MISSING_ZH = "（该条目暂无中文标题）"
_MISSING_EN = "(no English title for this entry)"
_REPORT_HEADING_RE = re.compile(r"^##\s+(.+?)\s*$", re.MULTILINE)
#: 同一进程里串行化 outbox 消费：搜索请求、后台视频入库、历史回填不应同时抢 SQLite 写锁。
_OUTBOX_LOCK = threading.Lock()


def _read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:  # noqa: BLE001 - 产物损坏时由调用方如实报错
        return {}


def find_run_dir(settings, task: dict) -> Path | None:
    ref = str(task.get("run_dir") or "")
    if ref:
        path = Path(ref)
        if not path.is_absolute():
            path = settings.repo_root / ref
        if path.is_dir():
            return path
    root = settings.runs_dir / str(task.get("id") or "")
    found, _pkg = artifacts.find_package(root)
    if found:
        return found
    return root if root.is_dir() else None


def _join(parts: list[Any], *, limit: int = 2000) -> str:
    clean = []
    for part in parts:
        text = str(part or "").strip()
        if text:
            clean.append(text)
    return "；".join(clean)[:limit]


def _quotes(value: Any) -> list[str]:
    out: list[str] = []
    for item in value or []:
        if isinstance(item, str):
            out.append(item)
        elif isinstance(item, dict):
            for key in ("quote", "text", "summary", "description"):
                if item.get(key):
                    out.append(str(item[key]))
                    break
            else:
                out.append(json.dumps(item, ensure_ascii=False))
    return out


def _frame_name(value: Any) -> str | None:
    """把产物里的帧引用归一成 `frames/` 下的单段文件名。

    历史包有两种写法：`f_0000_00s.jpg` 与 `frames/f_0000_00s.jpg`；
    后者直接拼 `run_dir/frames` 会变成 `frames/frames/...`，导致视觉索引为空。
    其他子目录（如 `smallmodel/...`）不会由 `/api/media/.../frames/{name}` 提供，跳过。
    """
    name = str(value or "").strip()
    if name.startswith("frames/"):
        name = name[len("frames/"):]
    if not name or "/" in name or "\\" in name or name.startswith("."):
        return None
    return name


def _attributes(ev: dict) -> dict:
    attrs: dict = {}
    for key, value in (
        ("severity", ev.get("severity")),
        ("state", ev.get("state")),
        ("event_type", ev.get("type")),
        ("label", ev.get("label")),
        ("category", ev.get("category_code")),
        ("verdict", (ev.get("evidence") or {}).get("measurement", {}).get("verdict")),
    ):
        if str(value or "").strip():
            attrs[key] = [str(value)]
    return attrs


def _videos_region_meta(db: Database, *, tenant_id: str, user_id: str, video_id: str) -> dict:
    """从 videos 行读相机/区域元数据（租户+用户双收窄，055 FR-027）。

    videos 行是 camera_id/site_id 的唯一权威（FR-015 可编辑）；行不存在或
    字段为空时返回空值——不伪造，记录侧保留包内传播值。
    """
    if not video_id:
        return {}
    video = platform_repo.get_video(db, tenant_id, video_id, user_id)
    if not video:
        return {}
    return {
        "camera_id": str(video.get("camera_id") or ""),
        "site_id": str(video.get("site_id") or ""),
    }


def _apply_region_meta(records: list[dict], meta: dict) -> None:
    """videos 行的非空 camera_id/site_id 覆盖记录里的空默认值。

    PackageVideo（extra=forbid）没有 camera_id/site_id 字段，包内传播恒空、
    报告块曾硬编码空；这里在写库前统一从 videos 行补齐。行里没值时保留
    记录原值（历史包若自带元数据则不丢）。
    """
    camera_id = str(meta.get("camera_id") or "")
    site_id = str(meta.get("site_id") or "")
    if not camera_id and not site_id:
        return
    for record in records:
        if camera_id:
            record["camera_id"] = camera_id
        if site_id:
            record["site_id"] = site_id


def _event_record(ev: dict, *, task: dict, pkg: dict, index: int) -> dict:
    event_id = str(ev.get("event_id") or f"evt_{index:03d}")
    title_zh = str(ev.get("category_zh") or ev.get("name_zh") or ev.get("type") or "").strip()
    title_en = str(ev.get("category_en") or ev.get("name_en") or ev.get("type") or "").strip()
    if not title_zh:
        title_zh = title_en or _MISSING_ZH
    if not title_en:
        title_en = title_zh or _MISSING_EN

    evidence = ev.get("evidence") or {}
    measurement = evidence.get("measurement") or {}
    entities = [
        str((item or {}).get("desc") or "").strip()
        for item in (ev.get("entities") or [])
        if isinstance(item, dict)
    ]
    model_quotes = _quotes(evidence.get("model_quotes"))
    frames = [name for name in (_frame_name(f) for f in (evidence.get("frames") or []))
              if name]

    snippet_zh = _join([
        "；".join([e for e in entities if e]),
        ev.get("rationale"),
        ev.get("guidance_zh"),
        "模型原话：" + " / ".join(model_quotes) if model_quotes else "",
        "局限：" + " / ".join(str(x) for x in (ev.get("limitations") or [])) if ev.get("limitations") else "",
    ])
    snippet_en = _join([
        ev.get("guidance_en"),
        ev.get("rationale") if str(pkg.get("lang") or "") == "en" else "",
        "model quotes: " + " / ".join(model_quotes) if model_quotes else "",
    ])
    if not snippet_zh:
        snippet_zh = title_zh
    if not snippet_en:
        snippet_en = title_en

    text_norm = normalize_text(" ".join([title_zh, title_en, snippet_zh, snippet_en]))
    thumb_key = f"frames/{frames[0]}" if frames else ""
    t_start = ev.get("t_start")
    t_end = ev.get("t_end")
    return {
        "video_id": str(task.get("video_id") or (pkg.get("video") or {}).get("video_id") or ""),
        "task_id": str(task.get("id") or ""),
        "event_id": event_id,
        "report_id": f"rep_{task.get('id', '')}",
        "source_id": event_id,
        "content_type": "event",
        "source_type": "analysis",
        "doc_group_id": f"event:{task.get('id', '')}:{event_id}",
        "scenario_pack": str(task.get("pack") or pkg.get("scenario_pack") or ""),
        "language": str(pkg.get("lang") or task.get("lang") or ""),
        "title_zh": title_zh[:2000],
        "title_en": title_en[:2000],
        "snippet_zh": snippet_zh[:2000],
        "snippet_en": snippet_en[:2000],
        "text_norm": text_norm[:8000],
        "t_start": float(t_start) if isinstance(t_start, (int, float)) else None,
        "t_end": float(t_end) if isinstance(t_end, (int, float)) else None,
        "thumb_key": thumb_key[:512],
        "camera_id": str((pkg.get("video") or {}).get("camera_id") or ""),
        "site_id": str((pkg.get("video") or {}).get("site_id") or ""),
        "geo_json": json.dumps((pkg.get("video") or {}).get("geo") or {}, ensure_ascii=False),
        "confidence": float(ev["confidence"]) if isinstance(ev.get("confidence"), (int, float)) else None,
        "status": "active",
        "attributes_json": json.dumps(_attributes(ev), ensure_ascii=False),
        "evidence_json": json.dumps({
            "frames": frames[:8],
            "measurement": {
                "method": measurement.get("method"),
                "verdict": measurement.get("verdict"),
                "gap_px_end": measurement.get("gap_px_end"),
                "confidence": measurement.get("confidence"),
            } if measurement else None,
            "model_quotes": model_quotes[:4],
            "href": f"analysis.html?id={task.get('id', '')}&event={event_id}",
        }, ensure_ascii=False),
    }


def _frame_records_from_events(pkg: dict, *, task: dict, run_dir: Path,
                              max_frames: int = 60) -> list[dict]:
    """把事件的证据帧登记为视觉记录；每个事件最多取 3 帧，整个任务有上限。"""
    records: list[dict] = []
    limit = max(1, int(max_frames))
    for idx, ev in enumerate(
        [item for item in (pkg.get("events") or []) if isinstance(item, dict)], start=1
    ):
        if len(records) >= limit:
            break
        event_id = str(ev.get("event_id") or f"evt_{idx:03d}")
        evidence = ev.get("evidence") or {}
        names = [name for name in (_frame_name(n) for n in (evidence.get("frames") or []))
                 if name]
        seen: set[str] = set()
        for name in names:
            if name in seen:
                continue
            seen.add(name)
            if not (run_dir / "frames" / name).is_file():
                continue
            attrs = _attributes(ev)
            attrs["content_type"] = ["frame"]
            title_zh = str(ev.get("category_zh") or ev.get("name_zh") or ev.get("type") or "").strip()
            title_en = str(ev.get("category_en") or ev.get("name_en") or ev.get("type") or "").strip()
            records.append({
                "video_id": str(task.get("video_id") or (pkg.get("video") or {}).get("video_id") or ""),
                "task_id": str(task.get("id") or ""),
                "event_id": event_id,
                "report_id": f"rep_{task.get('id', '')}",
                "source_id": f"frame:{event_id}:{name}",
                "content_type": "frame",
                "source_type": "analysis",
                "doc_group_id": f"event:{task.get('id', '')}:{event_id}",
                "scenario_pack": str(task.get("pack") or pkg.get("scenario_pack") or ""),
                "language": str(pkg.get("lang") or task.get("lang") or ""),
                "title_zh": (title_zh or _MISSING_ZH)[:2000],
                "title_en": (title_en or _MISSING_EN)[:2000],
                "snippet_zh": "",
                "snippet_en": "",
                "text_norm": "",
                "t_start": float(ev["t_start"]) if isinstance(ev.get("t_start"), (int, float)) else None,
                "t_end": float(ev["t_end"]) if isinstance(ev.get("t_end"), (int, float)) else None,
                "thumb_key": f"frames/{name}"[:512],
                "camera_id": str((pkg.get("video") or {}).get("camera_id") or ""),
                "site_id": str((pkg.get("video") or {}).get("site_id") or ""),
                "geo_json": json.dumps((pkg.get("video") or {}).get("geo") or {}, ensure_ascii=False),
                "confidence": float(ev["confidence"]) if isinstance(ev.get("confidence"), (int, float)) else None,
                "status": "active",
                "attributes_json": json.dumps(attrs, ensure_ascii=False),
                "evidence_json": json.dumps({
                    "event_id": event_id,
                    "frame": name,
                    "href": f"analysis.html?id={task.get('id', '')}&event={event_id}",
                }, ensure_ascii=False),
            })
            if len(seen) >= 3:
                break
            if len(records) >= limit:
                break
    return records


def _split_report(text: str) -> list[tuple[str, str]]:
    """按 `## ` 切报告；没有二级标题时整篇一块。返回 `(heading, body)`。"""
    body = str(text or "").strip()
    if not body:
        return []
    matches = list(_REPORT_HEADING_RE.finditer(body))
    if not matches:
        return [("", body)]
    out: list[tuple[str, str]] = []
    for idx, match in enumerate(matches):
        start = match.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(body)
        chunk = body[start:end].strip()
        if chunk:
            out.append((match.group(1).strip(), chunk))
    return out


def _report_records(pkg: dict, *, task: dict, reports: dict[str, str]) -> list[dict]:
    records: list[dict] = []
    for lang, text in reports.items():
        for idx, (heading, chunk) in enumerate(_split_report(text)):
            # 超长段落再按空行切，避免单条记录过大且提高定位粒度。
            pieces = [chunk] if len(chunk) <= 4000 else [
                p.strip() for p in re.split(r"\n\s*\n", chunk) if p.strip()
            ]
            for part_idx, piece in enumerate(pieces):
                source_id = f"report:{lang}:{idx}:{part_idx}"
                title_zh = heading if lang == "zh" and heading else _MISSING_ZH
                title_en = heading if lang == "en" and heading else _MISSING_EN
                snippet_zh = piece[:2000] if lang == "zh" else _MISSING_ZH
                snippet_en = piece[:2000] if lang == "en" else _MISSING_EN
                records.append({
                    "video_id": str(task.get("video_id") or (pkg.get("video") or {}).get("video_id") or ""),
                    "task_id": str(task.get("id") or ""),
                    "event_id": "",
                    "report_id": f"rep_{task.get('id', '')}",
                    "source_id": source_id,
                    "content_type": "report_chunk",
                    "source_type": "analysis",
                    "doc_group_id": f"report:{task.get('id', '')}:{idx}:{part_idx}",
                    "scenario_pack": str(task.get("pack") or pkg.get("scenario_pack") or ""),
                    "language": lang,
                    "title_zh": title_zh[:2000],
                    "title_en": title_en[:2000],
                    "snippet_zh": snippet_zh[:2000],
                    "snippet_en": snippet_en[:2000],
                    "text_norm": normalize_text(
                        " ".join([title_zh, title_en, snippet_zh, snippet_en])
                    )[:8000],
                    "t_start": None,
                    "t_end": None,
                    "thumb_key": "",
                    # 空默认值；index_task 写库前统一从 videos 行补齐（055 FR-027）。
                    "camera_id": "",
                    "site_id": "",
                    "geo_json": "{}",
                    "confidence": None,
                    "status": "active",
                    "attributes_json": json.dumps({
                        "content_type": ["report_chunk"],
                        "language": [lang],
                        "section": [heading] if heading else [],
                    }, ensure_ascii=False),
                    "evidence_json": json.dumps({
                        "report_id": f"rep_{task.get('id', '')}",
                        "section": heading,
                        "href": f"report.html?id={task.get('id', '')}",
                    }, ensure_ascii=False),
                })
    return records


def read_reports(run_dir: Path) -> dict[str, str]:
    """只认实际存在的报告文件；旧产物只有 `report.md`，语言取包内声明。"""
    out: dict[str, str] = {}
    for lang in ("zh", "en"):
        path = run_dir / f"report.{lang}.md"
        if path.is_file():
            try:
                out[lang] = path.read_text(encoding="utf-8")
            except OSError:
                continue
    if out:
        return out
    legacy = run_dir / "report.md"
    if legacy.is_file():
        try:
            text = legacy.read_text(encoding="utf-8")
        except OSError:
            return {}
        pkg = _read_json(run_dir / "player_package.json")
        lang = str(pkg.get("lang") or "zh")
        return {lang if lang in ("zh", "en") else "zh": text}
    return {}


def records_from_package(pkg: dict, *, task: dict, reports: dict[str, str]) -> tuple[list[dict], dict]:
    events = [ev for ev in (pkg.get("events") or []) if isinstance(ev, dict)]
    records = [
        _event_record(ev, task=task, pkg=pkg, index=idx)
        for idx, ev in enumerate(events, start=1)
    ]
    report_records = _report_records(pkg, task=task, reports=reports)
    records.extend(report_records)
    expected = {
        "events": len(records) - len(report_records),
        "report_chunks": len(report_records),
    }
    return records, expected


def index_task(db: Database, task: dict, *, settings, embedder: Embedder | None = None) -> dict:
    run_dir = find_run_dir(settings, task)
    if run_dir is None:
        raise RetrievalError("retrieval_artifacts_missing", 409, "task artifacts are not local")
    pkg = _read_json(run_dir / "player_package.json")
    if not pkg:
        raise RetrievalError("retrieval_artifacts_missing", 409, "player_package.json missing")
    reports = read_reports(run_dir)
    text_records, expected = records_from_package(pkg, task=task, reports=reports)

    embedder = embedder or get_embedder(settings)
    profile_row = repo.ensure_profile(db, embedder.profile())
    generation = repo.ensure_generation(
        db,
        tenant_id=str(task["tenant_id"]),
        user_id=str(task["user_id"]),
        profile_id=str(profile_row["id"]),
    )

    text_vectors: list[list[float] | None]
    try:
        text_vectors = list(embedder.embed_texts([r["text_norm"] for r in text_records]))
    except EmbedderUnavailable as exc:
        if bool(getattr(embedder, "semantic", False)):
            raise RetrievalError(
                "retrieval_embed_failed", 503,
                f"text embedding failed: {exc}",
            ) from exc
        text_vectors = [None] * len(text_records)

    frame_records = (
        _frame_records_from_events(
            pkg, task=task, run_dir=run_dir,
            max_frames=int(getattr(settings, "retrieval_task_frame_max", 60)),
        )
        if supports_images(embedder) else []
    )
    frame_vectors: list[list[float]] = []
    if frame_records:
        paths = [run_dir / str(record["thumb_key"]) for record in frame_records]
        try:
            frame_vectors = list(embedder.embed_images(paths))
        except Exception as exc:  # noqa: BLE001 - 编码失败必须显式失败，不能当成"已索引"
            raise RetrievalError(
                "retrieval_embed_failed", 503,
                f"frame embedding failed: {type(exc).__name__}: {exc}",
            ) from exc
        if len(frame_vectors) != len(frame_records):
            raise RetrievalError(
                "retrieval_embed_failed", 503,
                f"frame embedding count mismatch: {len(frame_vectors)} != {len(frame_records)}",
            )
    expected["frames"] = len(frame_records)

    # 055 FR-027：事件/报告块/证据帧统一从 videos 行补相机/区域元数据。
    # 一次双收窄查询覆盖本任务全部记录；videos 行缺失时保留包内值（恒空则如实留空）。
    region_video_id = str(task.get("video_id") or (pkg.get("video") or {}).get("video_id") or "")
    region_meta = _videos_region_meta(
        db, tenant_id=str(task["tenant_id"]), user_id=str(task["user_id"]),
        video_id=region_video_id,
    )
    _apply_region_meta(text_records, region_meta)
    _apply_region_meta(frame_records, region_meta)

    keep: set[str] = set()
    indexed = {"events": 0, "report_chunks": 0, "frames": 0}
    for record, vector in zip(text_records, text_vectors, strict=False):
        record["generation_id"] = str(generation["id"])
        record["tenant_id"] = str(task["tenant_id"])
        record["user_id"] = str(task["user_id"])
        record_id = repo.upsert_record(db, record)
        if vector:
            repo.upsert_vector(db, record_id=record_id,
                               profile_id=str(profile_row["id"]), vector=vector)
        keep.add(str(record["source_id"]))
        if record["content_type"] == "event":
            indexed["events"] += 1
        elif record["content_type"] == "report_chunk":
            indexed["report_chunks"] += 1

    for record, vector in zip(frame_records, frame_vectors, strict=False):
        record["generation_id"] = str(generation["id"])
        record["tenant_id"] = str(task["tenant_id"])
        record["user_id"] = str(task["user_id"])
        record_id = repo.upsert_record(db, record)
        repo.upsert_vector(db, record_id=record_id,
                           profile_id=str(profile_row["id"]), vector=vector)
        keep.add(str(record["source_id"]))
        indexed["frames"] += 1

    tombstoned = repo.tombstone_stale_for_task(db, task_id=str(task["id"]), keep_source_ids=keep)
    return {
        "expected": expected,
        "indexed": indexed,
        "tombstoned": tombstoned,
        "embedder": embedder.profile_id,
        "semantic": bool(getattr(embedder, "semantic", False)),
    }


def enqueue_task(db: Database, task: dict, *, settings) -> str | None:
    """任务成功后只写 outbox，不同步等 embedding（004 plan §7.1）。"""
    if not getattr(settings, "retrieval_enabled", True):
        return None
    if str(task.get("status") or "") != "succeeded":
        return None
    try:
        return repo.enqueue_outbox(
            db,
            tenant_id=str(task["tenant_id"]),
            user_id=str(task["user_id"]),
            task_id=str(task["id"]),
            video_id=str(task.get("video_id") or ""),
            payload={"task_id": str(task["id"]), "run_dir": str(task.get("run_dir") or "")},
        )
    except Exception:  # noqa: BLE001 - 索引入队失败不得改变任务终态
        return None


def enqueue_video(db: Database, video: dict, *, settings) -> str | None:
    """任意视频入库只写 outbox；由后台检索 worker 抽帧+编码。"""
    if not getattr(settings, "retrieval_enabled", True):
        return None
    if str(video.get("deleted_at") or ""):
        return None
    try:
        return repo.enqueue_outbox(
            db,
            tenant_id=str(video["tenant_id"]),
            user_id=str(video["user_id"]),
            task_id=f"video:{video['id']}",
            video_id=str(video["id"]),
            payload={
                "video_id": str(video["id"]),
                "name": str(video.get("name") or ""),
                "duration_s": float(video.get("duration_s") or 0.0),
            },
            kind="video",
        )
    except Exception:  # noqa: BLE001 - 入队失败由状态接口如实显示
        return None


def _video_source_path(settings, video: dict) -> Path | None:
    rel = str(video.get("rel_path") or "")
    if rel:
        path = settings.var_dir / rel
        if path.is_file():
            return path
    return None


def index_library_video(db: Database, video: dict, *, settings,
                        embedder: Embedder | None = None) -> dict:
    """抽帧并写入向量：不要求事故管线，任意视频都可以被检索。"""
    embedder = embedder or get_embedder(settings)
    if not supports_images(embedder):
        raise RetrievalError(
            "unsupported_modality", 400,
            "visual encoder is not loaded; video indexing needs a semantic image encoder",
        )
    source = _video_source_path(settings, video)
    if source is None:
        raise RetrievalError(
            "retrieval_media_missing", 409,
            "video file is not available on this node",
        )

    tenant_id = str(video["tenant_id"])
    user_id = str(video["user_id"])
    video_id = str(video["id"])
    duration = float(video.get("duration_s") or 0.0)
    max_frames = int(getattr(settings, "retrieval_index_max_frames", 300))
    tmp_root = settings.var_dir / "tmp"
    tmp_root.mkdir(parents=True, exist_ok=True)
    work_dir = Path(tempfile.mkdtemp(prefix=f"vidx_{video_id}_", dir=str(tmp_root)))
    final_dir = settings.var_dir / "library" / tenant_id / user_id / video_id / "frames"
    try:
        extracted = frames_mod.extract_frames(
            source, work_dir, duration_s=duration, max_frames=max_frames,
            width=320, cap_fps=1.0,
        )
        if not extracted:
            raise RetrievalError("retrieval_media_unreadable", 422, "no frames decoded")
        paths = [item[0] for item in extracted]
        times = [item[1] for item in extracted]
        vectors = list(embedder.embed_images(paths))
        if len(vectors) != len(paths):
            raise RetrievalError(
                "retrieval_embed_failed", 503,
                f"frame embedding count mismatch: {len(vectors)} != {len(paths)}",
            )

        # 编码成功后再替换最终帧目录：失败时旧索引仍然完整。
        final_dir.mkdir(parents=True, exist_ok=True)
        for old in final_dir.glob("f_*.jpg"):
            old.unlink(missing_ok=True)
        for path in paths:
            shutil.move(str(path), str(final_dir / path.name))

        profile_row = repo.ensure_profile(db, embedder.profile())
        generation = repo.ensure_generation(
            db, tenant_id=tenant_id, user_id=user_id, profile_id=str(profile_row["id"])
        )
        fps = frames_mod.sample_fps(duration, max_frames, cap=1.0)
        sample_step = 1.0 / fps if fps > 0 else 1.0
        keep: set[str] = set()
        for index, (name, t, vector) in enumerate(
            zip((p.name for p in paths), times, vectors, strict=False), start=1
        ):
            source_id = f"frame:{video_id}:{index:06d}"
            record = {
                "video_id": video_id,
                "task_id": "",
                "event_id": "",
                "report_id": "",
                "source_id": source_id,
                "content_type": "frame",
                "source_type": "ingest",
                "doc_group_id": f"video:{video_id}",
                "scenario_pack": "",
                "language": "",
                "title_zh": str(video.get("name") or video_id)[:2000],
                "title_en": str(video.get("name") or video_id)[:2000],
                "snippet_zh": "",
                "snippet_en": "",
                "text_norm": "",
                "t_start": float(t),
                "t_end": float(t + sample_step),
                "thumb_key": f"frames/{name}"[:512],
                # 055 FR-027：video 即 videos 行（get_video/SELECT * 全列），
                # 与 segment_service._embed_keyframes 同构直读，不再硬编码空。
                "camera_id": str(video.get("camera_id") or ""),
                "site_id": str(video.get("site_id") or ""),
                "geo_json": "{}",
                "confidence": None,
                "status": "active",
                "attributes_json": json.dumps({
                    "content_type": ["frame"],
                    "library": ["1"],
                    "video_name": [str(video.get("name") or "")],
                }, ensure_ascii=False),
                "evidence_json": json.dumps({
                    "video_id": video_id,
                    "frame": name,
                    "t": float(t),
                    "href": f"library.html?id={video_id}&t={float(t):.2f}",
                }, ensure_ascii=False),
                "generation_id": str(generation["id"]),
                "tenant_id": tenant_id,
                "user_id": user_id,
            }
            record_id = repo.upsert_record(db, record)
            repo.upsert_vector(db, record_id=record_id,
                               profile_id=str(profile_row["id"]), vector=vector)
            keep.add(source_id)

        tombstoned = repo.tombstone_stale_for_video(
            db, tenant_id=tenant_id, user_id=user_id, video_id=video_id,
            source_type="ingest", keep_source_ids=keep,
        )
        return {
            "expected": {"frames": len(paths)},
            "indexed": {"frames": len(paths)},
            "tombstoned": tombstoned,
            "sample_fps": round(1.0 / sample_step, 4) if sample_step else 0,
            "duration_s": duration,
            "embedder": embedder.profile_id,
            "semantic": bool(getattr(embedder, "semantic", False)),
        }
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


def _process_video_outbox_unlocked(db: Database, *, settings, limit: int = 1,
                                   video_id: str = "") -> dict:
    """处理任意视频入库任务；可按 video_id 取单条（API 触发时）。"""
    claimed = repo.claim_outbox(
        db, limit=limit, max_attempts=3, kind="video", video_id=video_id
    )
    done = 0
    failed = 0
    errors: list[str] = []
    for row in claimed:
        try:
            video = platform_repo.get_video(
                db, str(row["tenant_id"]), str(row["video_id"]), str(row["user_id"])
            )
            if not video:
                raise RetrievalError("not_found", 404, "video row missing or deleted")
            result = index_library_video(db, video, settings=settings)
            repo.update_outbox_payload(db, str(row["id"]), {
                "video_id": str(video["id"]),
                "name": str(video.get("name") or ""),
                "expected": result["expected"],
                "indexed": result["indexed"],
                "tombstoned": result.get("tombstoned", 0),
                "sample_fps": result.get("sample_fps"),
                "duration_s": result.get("duration_s"),
                "embedder": result.get("embedder", ""),
                "semantic": result.get("semantic", False),
            })
            repo.finish_outbox(db, str(row["id"]), status="done")
            done += 1
        except Exception as exc:  # noqa: BLE001 - 单条失败只影响该视频，必须留痕
            failed += 1
            message = f"{type(exc).__name__}: {exc}"
            errors.append(message)
            repo.finish_outbox(db, str(row["id"]), status="failed", error=message)
    return {"claimed": len(claimed), "done": done, "failed": failed,
            "errors": errors[:5]}


def _process_outbox_unlocked(db: Database, *, settings, limit: int = 5) -> dict:
    claimed = repo.claim_outbox(db, limit=limit)
    done = 0
    failed = 0
    errors: list[str] = []
    for row in claimed:
        try:
            if str(row.get("kind") or "") == "video":
                video = platform_repo.get_video(
                    db, str(row["tenant_id"]), str(row["video_id"]), str(row["user_id"])
                )
                if not video:
                    raise RetrievalError("not_found", 404, "video row missing or deleted")
                result = index_library_video(db, video, settings=settings)
                repo.update_outbox_payload(db, str(row["id"]), {
                    "video_id": str(video["id"]),
                    "expected": result["expected"],
                    "indexed": result["indexed"],
                    "tombstoned": result.get("tombstoned", 0),
                    "embedder": result.get("embedder", ""),
                    "semantic": result.get("semantic", False),
                })
            else:
                task = platform_repo.get_task(
                    db, str(row["tenant_id"]), str(row["task_id"]), str(row["user_id"])
                )
                if not task:
                    raise RetrievalError("task_not_found", 404, "task row missing or deleted")
                result = index_task(db, task, settings=settings)
                repo.update_outbox_payload(db, str(row["id"]), {
                    "task_id": str(task["id"]),
                    "expected": result["expected"],
                    "indexed": result["indexed"],
                    "tombstoned": result.get("tombstoned", 0),
                    "embedder": result.get("embedder", ""),
                    "semantic": result.get("semantic", False),
                })
            repo.finish_outbox(db, str(row["id"]), status="done")
            done += 1
        except Exception as exc:  # noqa: BLE001 - 单条失败只影响该条目，必须留痕
            failed += 1
            message = f"{type(exc).__name__}: {exc}"
            errors.append(message)
            repo.finish_outbox(db, str(row["id"]), status="failed", error=message)
    return {"claimed": len(claimed), "done": done, "failed": failed,
            "errors": errors[:5]}


def process_outbox(db: Database, *, settings, limit: int = 5) -> dict:
    """搜索路径：不阻塞等待另一条 outbox 消费；本次拿不到锁就如实返回 busy。"""
    if not _OUTBOX_LOCK.acquire(blocking=False):
        return {"claimed": 0, "done": 0, "failed": 0, "errors": [], "busy": True}
    try:
        return _process_outbox_unlocked(db, settings=settings, limit=limit)
    finally:
        _OUTBOX_LOCK.release()


def process_video_outbox(db: Database, *, settings, limit: int = 1,
                         video_id: str = "") -> dict:
    """后台视频入库：允许等待正在进行的任务回填结束，避免视频任务永远 pending。"""
    with _OUTBOX_LOCK:
        return _process_video_outbox_unlocked(
            db, settings=settings, limit=limit, video_id=video_id
        )


def backfill_region_metadata(db: Database, *, tenant_id: str, user_id: str,
                             limit: int = 200) -> int:
    """把已索引记录里空的 camera_id/site_id 从 videos 行补齐（055 FR-027）。

    只补缺失、不覆盖非空值、**不重跑 embedding**：已有当前代际向量的任务
    不会被 backfill_missing 重新入队，若不补这一步，区域过滤对历史数据
    系统性漏召回（未命中≠不存在）。与 videos 行的全量同步（含改值）走
    scripts/reindex_library.py 重建。
    """
    filled = 0
    videos = platform_repo.list_videos(db, tenant_id, user_id, media_kind=None)
    for video in videos[: max(0, int(limit))]:
        camera_id = str(video.get("camera_id") or "")
        site_id = str(video.get("site_id") or "")
        if not camera_id and not site_id:
            continue
        filled += repo.fill_missing_region_meta(
            db, tenant_id=tenant_id, user_id=user_id, video_id=str(video["id"]),
            camera_id=camera_id, site_id=site_id,
        )
    return filled


def backfill_missing(db: Database, *, settings, tenant_id: str, user_id: str,
                     limit: int | None = None) -> dict:
    """把本租户/用户已完成但从未入队的任务补进 outbox，再处理待办。

    只补**没有 outbox 行**的任务；失败过的 outbox 保留 `failed/last_error`，
    由运维/重跑处理，避免每次检索都无限重试。
    """
    if not getattr(settings, "retrieval_enabled", True):
        return {"queued": 0, "processed": {"claimed": 0, "done": 0, "failed": 0},
                "region_metadata_filled": 0}
    # 055 FR-027：历史空元数据先从 videos 行补齐（仅 metadata，不重嵌入）。
    try:
        region_filled = backfill_region_metadata(db, tenant_id=tenant_id, user_id=user_id)
    except Exception:  # noqa: BLE001 - 元数据回填失败不得把检索变成 500
        region_filled = 0
    cap = int(limit if limit is not None else getattr(settings, "retrieval_backfill_limit", 12))
    tasks = platform_repo.list_tasks(db, tenant_id, limit=200, user_id=user_id)
    embedder = get_embedder(settings)
    profile_id = str(getattr(embedder, "profile_id", "") or "")
    semantic = bool(getattr(embedder, "semantic", False))
    queued = 0
    if cap > 0:
        for task in tasks:
            if str(task.get("status") or "") != "succeeded":
                continue
            outbox = repo.get_outbox(db, tenant_id=tenant_id, task_id=str(task["id"]))
            if outbox:
                # 已完成的旧口径：stub 直接复用；换语义模型后，若该任务还没有
                # 当前 profile 的向量，则重新入队补帧/补文本向量。
                if str(outbox.get("status") or "") != "done":
                    continue
                if not semantic or repo.task_has_profile_vectors(
                    db, tenant_id=tenant_id, task_id=str(task["id"]), profile_id=profile_id
                ):
                    continue
                # 空任务（没有任何事件/报告记录）没有东西可索引；反复入队只会空转。
                if not repo.task_has_active_records(
                    db, tenant_id=tenant_id, task_id=str(task["id"])
                ):
                    continue
            if enqueue_task(db, task, settings=settings):
                queued += 1
            if queued >= cap:
                break
    sync_limit = min(
        max(1, cap or 5),
        int(getattr(settings, "retrieval_backfill_process_limit", 8)),
    )
    processed = process_outbox(db, settings=settings, limit=sync_limit)
    return {"queued": queued, "processed": processed,
            "region_metadata_filled": region_filled}
