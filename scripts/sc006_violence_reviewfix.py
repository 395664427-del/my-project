"""SC-006 暴力重跑（cube 投影 + frames 类型修复 + 复核审计日志）。

验证：1) 全片覆盖保持；2) 复核 judge 真实运行（日志 051 review wiring）；
3) body_claim_missing 是否消除/命题是否进入 verified。
结果落 var/sc006_violence_reviewfix.json。
"""
import sys, json, logging
sys.path.insert(0, "scripts")
logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
import sc006_regression_051 as r
from panoptes.cli import _cli_platform

settings, db, box, user, tenant = _cli_platform()
tid, uid = user["tenant_id"], user["id"]
vid = "v_ad513849a90068e0"
base = r.BASELINE[vid]
prompt = r._morning_prompt(db, tid, uid, base["conversation"])
print(f"=== violence rerun (cube+review fix) {vid} effort=max ===", flush=True)
res = r._run_one(settings, db, box, tid, uid, vid, prompt)
json.dump(res, open("var/sc006_violence_reviewfix.json", "w"), ensure_ascii=False, indent=2, default=str)
print(json.dumps(res, ensure_ascii=False, default=str)[:2000], flush=True)
before = set(base["codes"])
after = set(res.get("stop_reason_codes") or [])
print("codes before:", sorted(before), flush=True)
print("codes after :", sorted(after), flush=True)
print("gone:", sorted(before - after), "new:", sorted(after - before), flush=True)
print("verified_claim_ids:", res.get("verified_claim_ids"), flush=True)
print("coverage:", json.dumps(res.get("coverage_statement"), ensure_ascii=False)[:400], flush=True)