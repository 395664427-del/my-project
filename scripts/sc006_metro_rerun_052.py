"""052 D9 验证：地铁 1800s 单条重跑（budget_ledger 滚动聚合修复后）。

2026-11-20 晚 SC-006 地铁 run 在收尾 turn_completed 崩溃
（unsafe_trace_payload:array_items:...budget_ledger.entries，entries>256）。
崩溃前的落库轨迹已确证：165/165 executed→finished、0 rejected、
coverage_delta 合并覆盖 0–1799.9s（100%）。本次重跑只为拿到完整终态
（stop_status/balance/降级码/答案），验证 D9 修复后长会话能跑完收尾。
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone

sys.path.insert(0, "scripts")
from sc006_regression_051 import BASELINE, _morning_prompt, _run_one  # noqa: E402

from panoptes.cli import _cli_platform  # noqa: E402

VIDEO_ID = "v_8a924bede42bf058"


def main():
    settings, db, box, user, tenant = _cli_platform()
    tenant_id, user_id = user["tenant_id"], user["id"]
    base = BASELINE[VIDEO_ID]
    prompt = _morning_prompt(db, tenant_id, user_id, base["conversation"])
    print(f"SC-006 metro rerun (D9 fixed) tenant={tenant_id} video={VIDEO_ID}", flush=True)
    try:
        res = _run_one(settings, db, box, tenant_id, user_id, VIDEO_ID, prompt)
    except Exception as exc:  # noqa: BLE001
        res = {"video_id": VIDEO_ID, "error": f"{type(exc).__name__}: {exc}"}
    res["label"] = "地铁客流 1800s（D9 修复后重跑）"
    with open("var/sc006_metro_rerun_052.json", "w", encoding="utf-8") as fh:
        json.dump({"generated_at": datetime.now(timezone.utc).isoformat(),
                   "baseline": base, "result": res}, fh, ensure_ascii=False, indent=2, default=str)
    print(json.dumps(res, ensure_ascii=False, default=str)[:1500], flush=True)
    if res.get("error"):
        print(f"STILL FAILING: {res['error']}", flush=True)


if __name__ == "__main__":
    main()
