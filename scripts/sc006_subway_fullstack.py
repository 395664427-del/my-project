"""SC-006 地铁全栈重跑（cube+fragments+frames+L4 综合/独立性豁免+审计日志）。

2026-11-20 16:08 的重跑（T022 摘要化、无 cube 修复）证实：130 executed / 48 finished，
37 条 cube 记录 ≈1.041MB 刚好低于 1MiB 上限，第 38 条起每次 finished 写入被
canonical_bytes 拒绝 → 模型收到 trace_rejected → 1390–1800s 尾段全未看。
本脚本加载 measurement_summary 的 coverage_cube 指针投影修复后重跑同一视频同一提示词。
结果落 var/sc006_subway_fullstack.json（不覆盖 T022-only 基线证据）。
"""
import sys, json
sys.path.insert(0, "scripts")
import sc006_regression_051 as r
from panoptes.cli import _cli_platform

settings, db, box, user, tenant = _cli_platform()
tid, uid = user["tenant_id"], user["id"]
vid = "v_8a924bede42bf058"
base = r.BASELINE[vid]
prompt = r._morning_prompt(db, tid, uid, base["conversation"])
print(f"=== subway rerun (full stack) {vid} effort=max ===", flush=True)
res = r._run_one(settings, db, box, tid, uid, vid, prompt)
json.dump(res, open("var/sc006_subway_fullstack.json", "w"), ensure_ascii=False, indent=2, default=str)
print(json.dumps(res, ensure_ascii=False, default=str)[:2000], flush=True)
before = set(base["codes"])
after = set(res.get("stop_reason_codes") or [])
print("codes before:", sorted(before), flush=True)
print("codes after :", sorted(after), flush=True)
print("gone:", sorted(before - after), "new:", sorted(after - before), flush=True)
print("coverage:", json.dumps(res.get("coverage_statement"), ensure_ascii=False)[:400], flush=True)