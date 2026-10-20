"""运行记录：DB（API 进程）与 JSONL（引擎子进程）两种落点（FR-039/045）。

引擎跑在独立子进程，**没有 DB 连接**，所以它只写 `agent_run.jsonl`；主进程在任务
结束（成功/失败/取消）时读取并导入 `agent_runs/agent_steps/agent_decisions`。
两边用同一个事件形状，避免"引擎记一套、平台记另一套"。

记录里只放摘要：工具名、耗时、状态、计数。完整 prompt、工具原文与凭证不落盘
（FR-029 / 宪法 Principle VIII）。
"""

from __future__ import annotations

import json
import threading
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # pragma: no cover
    from ..db import Database

VALID_STATUS = ("running", "succeeded", "failed", "degraded")
VALID_STEP_KIND = ("model", "tool", "stage", "decision")


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def new_run_id(prefix: str = "run") -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def _clip(value: Any, limit: int = 500) -> str:
    return str(value or "")[:limit]


def _json_dict(value: Any, limit: int = 4000) -> str:
    try:
        raw = json.dumps(value or {}, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        raw = "{}"
    return raw[:limit]


@dataclass
class RunRecord:
    id: str
    role: str
    engine_path: str
    tenant_id: str = ""
    user_id: str = ""
    task_id: str = ""
    conversation_id: str = ""
    sdk_version: str = ""
    model: str = ""
    model_tier: str = "fast"
    prompt_version: str = ""
    pack: str = ""
    status: str = "running"
    failure_reason: str = ""
    usage: dict | None = None
    started_at: str = ""
    ended_at: str = ""

    def as_dict(self) -> dict:
        return {
            "id": self.id, "role": self.role, "engine_path": self.engine_path,
            "tenant_id": self.tenant_id, "user_id": self.user_id,
            "task_id": self.task_id, "conversation_id": self.conversation_id,
            "sdk_version": self.sdk_version, "model": self.model,
            "model_tier": self.model_tier, "prompt_version": self.prompt_version,
            "pack": self.pack, "status": self.status,
            "failure_reason": self.failure_reason, "usage": self.usage or {},
            "started_at": self.started_at or now_iso(), "ended_at": self.ended_at,
        }


class DbRunLog:
    """平台进程的运行记录写入器。"""

    def __init__(self, db: "Database") -> None:
        self.db = db

    def start(self, record: RunRecord) -> str:
        if not record.tenant_id or not record.user_id:
            raise ValueError("agent run requires tenant_id and user_id")
        with self.db.tx() as cur:
            cur.execute(
                "INSERT INTO agent_runs (id, tenant_id, user_id, task_id, conversation_id,"
                " role, engine_path, sdk_version, model, model_tier, prompt_version, pack,"
                " status, failure_reason, usage_json, started_at, ended_at)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (record.id, record.tenant_id, record.user_id, record.task_id,
                 record.conversation_id, record.role, record.engine_path,
                 record.sdk_version, record.model, record.model_tier,
                 record.prompt_version, record.pack, record.status,
                 _clip(record.failure_reason, 1000),
                 _json_dict(record.usage), record.started_at or now_iso(), record.ended_at),
            )
        return record.id

    def step(self, run_id: str, **fields: Any) -> None:
        kind = str(fields.get("kind") or "tool")
        if kind not in VALID_STEP_KIND:
            kind = "tool"
        with self.db.tx() as cur:
            row = cur.execute(
                "SELECT COALESCE(MAX(seq), 0) + 1 AS n FROM agent_steps WHERE run_id = ?",
                (run_id,)).fetchone()
            seq = int((dict(row) if row else {}).get("n") or 1)
            cur.execute(
                "INSERT INTO agent_steps (id, run_id, seq, kind, name, stage, status,"
                " latency_ms, cost_tokens, cost_kind, summary, error, payload_json, created_at)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (uuid.uuid4().hex, run_id, seq, kind, _clip(fields.get("name"), 120),
                 _clip(fields.get("stage"), 20), _clip(fields.get("status") or "ok", 20),
                 float(fields.get("latency_ms") or 0), int(fields.get("cost_tokens") or 0),
                 _clip(fields.get("cost_kind") or "zero_token", 20),
                 _clip(fields.get("summary"), 500), _clip(fields.get("error"), 500),
                 _json_dict(fields.get("payload")), now_iso()),
            )

    def decision(self, run_id: str, **fields: Any) -> None:
        with self.db.tx() as cur:
            row = cur.execute(
                "SELECT COALESCE(MAX(seq), 0) + 1 AS n FROM agent_decisions WHERE run_id = ?",
                (run_id,)).fetchone()
            seq = int((dict(row) if row else {}).get("n") or 1)
            cur.execute(
                "INSERT INTO agent_decisions (id, run_id, seq, stage, subject, decision,"
                " reason, triggers_json, from_tier, to_tier, evidence_json, created_at)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (uuid.uuid4().hex, run_id, seq, _clip(fields.get("stage"), 20),
                 _clip(fields.get("subject"), 120), _clip(fields.get("decision"), 40),
                 _clip(fields.get("reason"), 1000), _json_dict(fields.get("triggers"), 2000),
                 _clip(fields.get("from_tier"), 10), _clip(fields.get("to_tier"), 10),
                 _json_dict(fields.get("evidence"), 4000), now_iso()),
            )

    def finish(self, run_id: str, status: str, *, failure_reason: str = "",
               usage: dict | None = None) -> None:
        status = status if status in VALID_STATUS else "failed"
        with self.db.tx() as cur:
            cur.execute(
                "UPDATE agent_runs SET status = ?, failure_reason = ?,"
                " usage_json = ?, ended_at = ? WHERE id = ?",
                (status, _clip(failure_reason, 2000), _json_dict(usage), now_iso(), run_id),
            )

    def get(self, run_id: str) -> dict | None:
        row = self.db.one("SELECT * FROM agent_runs WHERE id = ?", (run_id,))
        if not row:
            return None
        out = dict(row)
        out["usage"] = json.loads(out.pop("usage_json", "{}") or "{}")
        out["steps"] = [dict(r) for r in self.db.query(
            "SELECT * FROM agent_steps WHERE run_id = ? ORDER BY seq", (run_id,))]
        out["decisions"] = [dict(r) for r in self.db.query(
            "SELECT * FROM agent_decisions WHERE run_id = ? ORDER BY seq", (run_id,))]
        for st in out["steps"]:
            st.pop("payload_json", None)
        for dec in out["decisions"]:
            for key in ("triggers_json", "evidence_json"):
                raw = dec.pop(key, "[]" if key == "triggers_json" else "{}")
                try:
                    dec[key[:-5]] = json.loads(raw or "null")
                except (TypeError, ValueError):
                    dec[key[:-5]] = None
        return out

    def counts(self, role: str = "", *, tenant_id: str = "", user_id: str = "") -> dict:
        clauses: list[str] = []
        params: list = []
        if role:
            clauses.append("role = ?")
            params.append(role)
        if tenant_id:
            clauses.append("tenant_id = ?")
            params.append(tenant_id)
        if user_id:
            clauses.append("user_id = ?")
            params.append(user_id)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        row = self.db.one(
            f"SELECT COUNT(*) AS runs,"
            f" SUM(CASE WHEN status = 'succeeded' THEN 1 ELSE 0 END) AS ok,"
            f" SUM(CASE WHEN status = 'failed' THEN 1 ELSE 0 END) AS failed,"
            f" SUM(CASE WHEN status = 'degraded' THEN 1 ELSE 0 END) AS degraded"
            f" FROM agent_runs {where}", tuple(params))
        data = dict(row) if row else {}
        last = self.db.one(
            f"SELECT failure_reason, ended_at FROM agent_runs {where}"
            f" {'AND' if where else 'WHERE'} failure_reason <> ''"
            f" ORDER BY ended_at DESC LIMIT 1", tuple(params))
        return {
            "runs": int(data.get("runs") or 0),
            "ok": int(data.get("ok") or 0),
            "failed": int(data.get("failed") or 0),
            "degraded": int(data.get("degraded") or 0),
            "last_error": str((dict(last) if last else {}).get("failure_reason") or ""),
            "last_failure_at": str((dict(last) if last else {}).get("ended_at") or ""),
        }


class JsonlRunLog:
    """引擎子进程的运行记录：一行一个事件，主进程结束时导入。"""

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def _write(self, event: dict) -> None:
        line = json.dumps({**event, "ts": now_iso()}, ensure_ascii=False, default=str)
        with self._lock:
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")

    def start(self, record: RunRecord) -> str:
        self._write({"type": "run_start", "run": record.as_dict()})
        return record.id

    def step(self, run_id: str, **fields: Any) -> None:
        self._write({"type": "step", "run_id": run_id, **fields})

    def decision(self, run_id: str, **fields: Any) -> None:
        self._write({"type": "decision", "run_id": run_id, **fields})

    def finish(self, run_id: str, status: str, *, failure_reason: str = "",
               usage: dict | None = None) -> None:
        self._write({"type": "run_end", "run_id": run_id,
                     "status": status if status in VALID_STATUS else "failed",
                     "failure_reason": _clip(failure_reason, 2000),
                     "usage": usage or {}})


def read_agent_run(path: Path | str) -> dict:
    """读取引擎 JSONL；返回 `{run, steps, decisions}`，无文件返回空字典。"""
    p = Path(path)
    if not p.is_file():
        return {}
    run: dict = {}
    steps: list[dict] = []
    decisions: list[dict] = []
    ended = False
    try:
        lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return {}
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            event = json.loads(line)
        except ValueError:
            continue
        kind = event.get("type")
        if kind == "run_start" and isinstance(event.get("run"), dict):
            run = dict(event["run"])
            steps, decisions = [], []
        elif kind == "step":
            steps.append(event)
        elif kind == "decision":
            decisions.append(event)
        elif kind == "run_end":
            ended = True
            run["status"] = event.get("status") or run.get("status") or "failed"
            run["failure_reason"] = event.get("failure_reason") or ""
            run["usage"] = event.get("usage") or run.get("usage") or {}
            run["ended_at"] = event.get("ts") or run.get("ended_at") or ""
    if not run:
        return {}
    if not ended:
        # 进程被杀/崩溃：没有 run_end 的 run 不能留在 "running" 假装还在跑。
        run["status"] = "failed"
        run["failure_reason"] = (
            run.get("failure_reason") or "engine ended before run_end (crashed or killed)")
    return {"run": run, "steps": steps, "decisions": decisions}
