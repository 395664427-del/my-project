"""SC-006 暴力单独重跑：验证 L4（A1 诚实分层+B 综合）改善 body_claim_missing+披露出现。"""
import sys, json
sys.path.insert(0, "scripts")
import sc006_regression_051 as r
from panoptes.cli import _cli_platform

settings, db, box, user, tenant = _cli_platform()
tid, uid = user["tenant_id"], user["id"]
vid = "v_ad513849a90068e0"
base = r.BASELINE[vid]
prompt = r._morning_prompt(db, tid, uid, base["conversation"])
print(f"=== violence rerun {vid} effort=max (L4) ===", flush=True)
res = r._run_one(settings, db, box, tid, uid, vid, prompt)
json.dump(res, open("var/sc006_violence_l4.json", "w"), ensure_ascii=False, indent=2, default=str)
print("wall:", res.get("wall_s"), "stop:", res.get("stop_status"), "frames:", res.get("watched_frames"), flush=True)
print("codes:", res.get("stop_reason_codes"), flush=True)
print("verified_claims:", res.get("verified_claim_ids"), flush=True)
print("independent_endorsement:", res.get("independent_endorsement"), flush=True)
print("answer[:600]:", (res.get("answer_text_zh") or "")[:600], flush=True)
before = set(base["codes"]); after = set(res.get("stop_reason_codes") or [])
print("gone:", sorted(before - after), "new:", sorted(after - before), flush=True)