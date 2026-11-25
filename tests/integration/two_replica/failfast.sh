mkdir -p "$ROOT/var/two_replica"
#!/usr/bin/env bash
# 056 T048 负例：生产 REPLICAS=2 未注入三钥 → 启动 fail-fast（quickstart §5）。
# 全新空卷项目 panoptes-neg（无预存钥文件），--no-deps 直起 api（fail-fast 在连库前）。
set -u
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
LOG="$ROOT/var/two_replica/failfast.log"
docker compose -p panoptes-neg --env-file "${ENV_NEG:-$ROOT/tests/integration/two_replica/.env.neg}" \
  -f "$ROOT/deploy/compose.yaml" \
  run --rm --no-deps -e PANOPTES_REPLICAS=2 api >"$LOG" 2>&1
ec=$?
echo "exit=$ec"
if [ "$ec" -ne 0 ] && grep -q "requires injected/pre-existing keys" "$LOG"; then
  echo "OK fail-fast: REPLICAS=2 without injected keys refused (exit=$ec)"
  grep -o "refusing to start in production with unsafe settings:.*" "$LOG" | head -1
else
  echo "FAIL fail-fast negative test (exit=$ec)"; tail -5 "$LOG"; exit 1
fi
