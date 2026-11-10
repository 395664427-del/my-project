#!/usr/bin/env bash
# 90 秒真实失败样本的只读检查（P0-4 证据复核）。
# 不重跑模型、不消耗 token；只核对固化的脱敏副本。
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/docs/upgrade-v2/evidence/90s"

fail=0
need=(report.md report.en.md run_log.json calls.jsonl progress.jsonl README.md)
for f in "${need[@]}"; do
  if [[ ! -f "$DIR/$f" ]]; then
    echo "MISSING: $DIR/$f"
    fail=1
  fi
done
[[ "$fail" -eq 0 ]] || exit 2

echo "== 报告中的矛盾措辞（应存在，用于红灯）=="
grep -n "未接触（5 起）" "$DIR/report.md" | head -5 || true
grep -n "测量无效" "$DIR/report.md" | head -5 || true
grep -n "不进入报告正文" "$DIR/report.md" | head -5 || true

echo
echo "== 成本对账 =="
python3 - "$DIR" <<'PY'
import json, sys, pathlib
d = pathlib.Path(sys.argv[1])
log = json.loads((d / "run_log.json").read_text(encoding="utf-8"))
calls = [json.loads(x) for x in (d / "calls.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
budget = log.get("budget") or {}
print("run_log.budget:", {k: budget.get(k) for k in ("calls", "input_tokens", "output_tokens") if k in budget})
print("calls.jsonl   :", {"calls": len(calls),
                          "input_tokens": sum(int(c.get("input_tokens") or 0) for c in calls),
                          "output_tokens": sum(int(c.get("output_tokens") or 0) for c in calls)})
qg = (log.get("quality_gates") or {})
print("quality_gates :", qg)
invalid = sum(1 for c in calls if c.get("parse_failed"))
print("parse_failed  :", invalid)
PY

echo
echo "== 退出码（run_log）=="
python3 - "$DIR" <<'PY'
import json, sys, pathlib
log = json.loads((pathlib.Path(sys.argv[1]) / "run_log.json").read_text(encoding="utf-8"))
print("exit_code:", log.get("exit_code", log.get("exit", "<not recorded>")))
PY

echo
echo "OK: 证据齐全（是否通过 P0-4 由 tests/regression/test_90s_invalid_gate.py 判定）"
