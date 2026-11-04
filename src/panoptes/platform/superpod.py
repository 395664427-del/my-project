"""运行索引（V16）+ 产物读取 + 同形 404。

事实源是 `<runs>/<task_id>/superpod/` 下的产物；本模块只做投影与读取。
索引与产物不一致时**以产物为准**，并在 API 响应里带 `index_stale=true`（不静默修补）。

租户纪律：所有按 run_id 的查询都必须带 `tenant_id + user_id`；
跨租户与不存在返回同形 404（由 `app.py` 统一抛）。
"""

from __future__ import annotations

import json
from pathlib import Path

from .db import Database, now_iso


def run_id_for_task(task_id: str) -> str:
    suffix = task_id[5:] if task_id.startswith("task_") else task_id
    return f"spr_{suffix}"


def task_id_for_run(run_id: str) -> str:
    return f"task_{run_id[4:]}" if run_id.startswith("spr_") else run_id


def run_root(settings, task_id: str) -> Path:
    return settings.runs_dir / task_id / "superpod"


def read_artifact(settings, task_id: str, name: str):
    path = run_root(settings, task_id) / name
    try:
        if name.endswith(".jsonl"):
            rows = []
            for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
                line = line.strip()
                if line:
                    try:
                        rows.append(json.loads(line))
                    except ValueError:
                        continue
            return rows
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def create_run(db: Database, *, tenant_id: str, user_id: str, task_id: str,
               media_kind: str, media_id: str, mode: str, plan_hash: str = "",
               budget: dict | None = None, status: str = "queued") -> dict:
    run_id = run_id_for_task(task_id)
    existing = db.one("SELECT * FROM superpod_runs WHERE run_id = ? AND tenant_id = ?",
                      (run_id, tenant_id))
    if existing:
        return _row_to_dict(existing)
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO superpod_runs (run_id, tenant_id, user_id, task_id, media_kind,"
            " media_id, mode, status, plan_hash, budget_json, cost_status, coverage_json,"
            " degradations_json, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (run_id, tenant_id, user_id, task_id, media_kind, media_id, mode, status,
             plan_hash, json.dumps(budget or {}, ensure_ascii=False), "unavailable", "{}", "[]",
             now_iso()),
        )
    row = db.one("SELECT * FROM superpod_runs WHERE run_id = ? AND tenant_id = ?",
                 (run_id, tenant_id))
    return _row_to_dict(row)


def update_run(db: Database, run_id: str, **fields) -> None:
    allowed = {"status", "plan_hash", "budget_json", "started_at", "finished_at",
               "cost_total", "cost_status", "coverage_json", "degradations_json",
               "first_evidence_at", "error_json"}
    sets, params = [], []
    for key, value in fields.items():
        if key not in allowed:
            continue
        sets.append(f"{key} = ?")
        params.append(value)
    if not sets:
        return
    params.append(run_id)
    with db.tx() as cur:
        cur.execute(f"UPDATE superpod_runs SET {', '.join(sets)} WHERE run_id = ?", tuple(params))


def _row_to_dict(row) -> dict:
    data = dict(row) if row is not None else {}
    for key in ("budget_json", "coverage_json", "degradations_json", "error_json"):
        if key in data:
            raw = data.pop(key)
            target = key.replace("_json", "")
            try:
                data[target] = json.loads(raw) if raw else ({} if target == "budget" else [])
            except (TypeError, ValueError):
                data[target] = {} if target == "budget" else []
    return data


def get_run(db: Database, tenant_id: str, user_id: str, run_id: str) -> dict | None:
    row = db.one("SELECT * FROM superpod_runs WHERE run_id = ? AND tenant_id = ? AND user_id = ?",
                 (run_id, tenant_id, user_id))
    return _row_to_dict(row) if row else None


def list_runs(db: Database, tenant_id: str, user_id: str, *, limit: int = 50) -> list[dict]:
    rows = db.query(
        "SELECT * FROM superpod_runs WHERE tenant_id = ? AND user_id = ?"
        " ORDER BY created_at DESC LIMIT ?", (tenant_id, user_id, max(1, int(limit))))
    return [_row_to_dict(row) for row in rows]


def ensure_run(db: Database, settings, task: dict) -> dict:
    """任务受理时建索引行；已存在则原样返回（幂等）。"""
    params = {}
    try:
        params = json.loads(task.get("params") or "{}")
    except ValueError:
        params = {}
    return create_run(
        db, tenant_id=task["tenant_id"], user_id=task["user_id"], task_id=task["id"],
        media_kind=str(params.get("media_kind") or "video"), media_id=task.get("video_id") or "",
        mode=str(params.get("superpod_mode") or task.get("mode") or "scan"),
        plan_hash="", budget=params.get("budget") or {},
    )


def sync_from_artifacts(db: Database, settings, task: dict) -> dict | None:
    """任务收尾时读 `summary.json` 回填索引；返回 summary（没有产物时 None）。"""
    summary = read_artifact(settings, task["id"], "summary.json")
    if not summary:
        return None
    run_id = run_id_for_task(task["id"])
    update_run(
        db, run_id,
        status=str(summary.get("status") or "failed"),
        plan_hash=str(summary.get("plan_hash") or ""),
        started_at=summary.get("started_at"),
        finished_at=summary.get("finished_at"),
        cost_total=summary.get("cost_total"),
        cost_status=str(summary.get("cost_status") or "unavailable"),
        coverage_json=json.dumps(summary.get("coverage_summary") or {}, ensure_ascii=False),
        degradations_json=json.dumps(summary.get("degradations") or [], ensure_ascii=False),
        first_evidence_at=summary.get("first_evidence_at"),
        error_json=json.dumps(summary.get("error"), ensure_ascii=False)
        if summary.get("error") else None,
    )
    return summary


def index_stale(settings, run: dict) -> bool:
    """产物里没有 summary、或 plan_hash 与索引不一致 → 索引过期（以产物为准）。"""
    summary = read_artifact(settings, task_id_for_run(run["run_id"]), "summary.json")
    if not summary:
        return True
    return str(summary.get("plan_hash") or "") != str(run.get("plan_hash") or "")


def request_cancel(settings, task_id: str) -> bool:
    path = run_root(settings, task_id) / "cancel.request"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(now_iso(), encoding="utf-8")
        return True
    except OSError:
        return False


def record_baseline(db: Database, *, run_id: str, baseline_kind: str,
                    metrics: dict) -> dict:
    comparison_id = f"cmp_{baseline_kind}_{run_id[-8:]}"
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO superpod_baselines (comparison_id, run_id, baseline_kind,"
            " metrics_json, created_at) VALUES (?,?,?,?,?)",
            (comparison_id, run_id, baseline_kind,
             json.dumps(metrics, ensure_ascii=False), now_iso()),
        )
    return {"comparison_id": comparison_id, "run_id": run_id,
            "baseline_kind": baseline_kind, "metrics": metrics}


def list_baselines(db: Database, run_id: str) -> list[dict]:
    rows = db.query("SELECT * FROM superpod_baselines WHERE run_id = ? ORDER BY created_at DESC",
                    (run_id,))
    out = []
    for row in rows:
        data = dict(row)
        try:
            data["metrics"] = json.loads(data.pop("metrics_json") or "{}")
        except ValueError:
            data["metrics"] = {}
        out.append(data)
    return out


def capabilities_payload(*, workers: list[dict], batching_supported: bool = False,
                         media: dict | None = None,
                         detectors: list[dict] | None = None,
                         max_media_mp: float = 200.0) -> dict:
    """能力自描述：并发受真实吞吐约束，批处理如实声明是否支持。"""
    return {
        "mode": "superpod",
        "workers": workers,
        "media": media or {
            "video": True, "image": False,
            "detail_zh": "当前部署未开放图像入口", "detail_en": "Image input is not open on this deployment",
        },
        "detectors": detectors or [],
        "batching": {
            "supported": batching_supported,
            "detail_zh": ("当前只做同一网关的并发池化；未启用批处理适配器，"
                          "也没有第二套模型接入"),
            "detail_en": ("Only concurrency pooling against the same gateway is enabled; "
                          "no batching adapter and no second model integration"),
        },
        "limits": {
            "max_media_mp": max_media_mp,
            "max_video_minutes": 60,
            "per_minute_calls": 40,
            "per_minute_input_tokens": 400_000,
            "detail_zh": "并发受网关吞吐与租户配额约束，不是无限并发",
            "detail_en": "Concurrency is bounded by gateway throughput and tenant quota, not unlimited",
        },
        "boundaries": {
            "zh": ["不承诺全场景准确率", "帧级 fan-out 默认关闭",
                   "卫星影像不做重投影；无 CRS 只输出像素坐标"],
            "en": ["No all-scenario accuracy is promised", "Frame-level fan-out is off by default",
                   "No raster reprojection; without CRS only pixel coordinates are reported"],
        },
    }
