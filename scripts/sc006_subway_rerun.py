"""SC-006 地铁单独重跑：验证 T022 摘要化（canonical_bytes 拒绝消失+覆盖恢复）+ wrap-up Gateway 导入修复。"""
import sys, json
sys.path.insert(0, "scripts")
import sc006_regression_051 as r
from panoptes.cli import _cli_platform

settings, db, box, user, tenant = _cli_platform()
tid, uid = user["tenant_id"], user["id"]
vid = "v_8a924bede42bf058"
base = r.BASELINE[vid]
prompt = r._morning_prompt(db, tid, uid, base["conversation"])
print(f"=== subway rerun {vid} effort=max ===", flush=True)
res = r._run_one(settings, db, box, tid, uid, vid, prompt)
json.dump(res, open("var/sc006_subway_rerun.json", "w"), ensure_ascii=False, indent=2, default=str)
print(json.dumps(res, ensure_ascii=False, default=str)[:2000], flush=True)
before = set(base["codes"])
after = set(res.get("stop_reason_codes") or [])
print("codes before:", sorted(before), flush=True)
print("codes after :", sorted(after), flush=True)
print("gone:", sorted(before - after), "new:", sorted(after - before), flush=True)
print("coverage:", json.dumps(res.get("coverage_statement"), ensure_ascii=False)[:400], flush=True)