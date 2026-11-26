"""预警反馈 → 评测集（011 FR-043）。

反馈只**追加**到评测队列；不修改历史 Claim/Alert 文案，也不自动触发重训或发布。
导出的是 `{alert_id, verdict, note, risk_type, severity, claim_ids}`，由评测负责人
决定是否纳入下一版 golden set。
"""

from __future__ import annotations

import json
from pathlib import Path

from ..platform.db import Database


def export_feedback(db: Database, *, tenant_id: str, user_id: str,
                    out_path: str | Path | None = None) -> dict:
    rows = db.query(
        "SELECT f.feedback_id, f.alert_id, f.verdict, f.note, f.eval_hint, f.created_at,"
        " a.risk_type, a.severity, a.claim_ids_json, a.pack_id"
        " FROM alert_feedback f JOIN alerts a ON a.alert_id = f.alert_id"
        " WHERE f.tenant_id = ? AND f.user_id = ?"
        " ORDER BY f.created_at DESC",
        (tenant_id, user_id),
    )
    cases = []
    for row in rows:
        data = dict(row)
        try:
            claim_ids = json.loads(data.get("claim_ids_json") or "[]")
        except (TypeError, ValueError):
            claim_ids = []
        cases.append({
            "feedback_id": data["feedback_id"],
            "alert_id": data["alert_id"],
            "verdict": data["verdict"],
            "note": data.get("note", ""),
            "eval_hint": data.get("eval_hint", ""),
            "risk_type": data.get("risk_type", ""),
            "severity": data.get("severity", ""),
            "pack_id": data.get("pack_id", ""),
            "claim_ids": claim_ids,
            "created_at": data.get("created_at", ""),
        })
    if out_path:
        target = Path(out_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("\n".join(json.dumps(case, ensure_ascii=False) for case in cases) + (
            "\n" if cases else ""), encoding="utf-8")
    return {"count": len(cases), "cases": cases,
            "note": {
                "zh": "反馈只进入评测候选，不改写历史结论，也不自动发布。",
                "en": "Feedback only enters the evaluation candidate queue; history is not rewritten and nothing is auto-published.",
            }}
