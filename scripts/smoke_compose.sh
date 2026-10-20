#!/usr/bin/env bash
# compose 一键栈冒烟（SC-003 / SC-012 / SC-013）。
#
# 前置：deploy/.env 已填好；`./scripts/up_stack.sh` 已起栈。
# 用法：
#   PANOPTES_ADMIN_PASSWORD=... ./scripts/smoke_compose.sh
#   PANOPTES_ADMIN_PASSWORD=... ./scripts/smoke_compose.sh --rounds 3
#
# 覆盖：ready → 登录 → 上传 → 提交 scan → 进度 → 产物 → 跨租户 404 → 重启 worker 后再跑一次。
# 不消耗模型 token（只用 scan）。
set -u

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BASE="${BASE_URL:-http://127.0.0.1:8080}"
COMPOSE_FILE="${COMPOSE_FILE:-$ROOT/deploy/compose.yaml}"
ADMIN_USER="${PANOPTES_ADMIN_USER:-jamespang}"
ADMIN_PASS="${PANOPTES_ADMIN_PASSWORD:?set PANOPTES_ADMIN_PASSWORD (same as deploy/.env)}"
ROUNDS=3
while [ $# -gt 0 ]; do
  case "$1" in
    --rounds) ROUNDS="$2"; shift 2 ;;
    *) echo "unknown arg: $1" >&2; exit 2 ;;
  esac
done

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
JAR="$TMP/admin.cookies"
JAR_B="$TMP/other.cookies"
H=(-H "X-Panoptes-Client: web" -H "Content-Type: application/json")

jget() { python3 -c 'import json,sys; d=json.load(sys.stdin); print(eval("d"+sys.argv[1]))' "$1"; }

say() { printf '  · %s\n' "$*"; }
fail() { printf '✘ %s\n' "$*" >&2; exit 1; }

say "等待 $BASE/api/health/ready"
for _ in $(seq 1 60); do
  if curl -fsS "$BASE/api/health/ready" >/dev/null 2>&1; then break; fi
  sleep 2
done
curl -fsS "$BASE/api/health/ready" >/dev/null || fail "ready 未在 120s 内变绿（看 api/worker 日志）"
say "ready 通过"

curl -fsS -c "$JAR" "${H[@]}" -X POST "$BASE/api/auth/login" \
  -d "{\"username\":\"$ADMIN_USER\",\"password\":\"$ADMIN_PASS\"}" >/dev/null \
  || fail "登录失败（检查 PANOPTES_ADMIN_USER/PASSWORD）"
say "登录成功"

# 第二租户（注册即独立租户）用于跨租户 404
OTHER="smoke_$(date +%s)_$RANDOM"
curl -fsS -c "$JAR_B" "${H[@]}" -X POST "$BASE/api/auth/register" \
  -d "{\"username\":\"$OTHER\",\"password\":\"Passw0rd-123\"}" >/dev/null \
  || fail "第二租户注册失败"
say "第二租户 $OTHER 已创建"

command -v ffmpeg >/dev/null || fail "本机需要 ffmpeg 生成冒烟视频"
CLIP="$TMP/clip.mp4"
ffmpeg -v error -y -f lavfi -i testsrc=size=320x240:rate=25 -t 1.5 -pix_fmt yuv420p "$CLIP"

run_once() {
  local round="$1" start now
  start=$(date +%s)
  local up task_id status pkg
  up=$(curl -fsS -b "$JAR" -H "X-Panoptes-Client: web" -F "file=@$CLIP;type=video/mp4" \
        "$BASE/api/videos") || fail "第 $round 轮上传失败"
  local vid; vid=$(printf '%s' "$up" | jget "['video']['id']")
  say "第 $round 轮：视频 $vid 已上传"

  local sub; sub=$(curl -fsS -b "$JAR" "${H[@]}" -X POST "$BASE/api/tasks" \
    -d "{\"video_id\":\"$vid\",\"mode\":\"scan\"}") || fail "第 $round 轮提交失败"
  task_id=$(printf '%s' "$sub" | jget "['task']['id']")
  say "第 $round 轮：任务 $task_id 已提交"

  for _ in $(seq 1 300); do
    status=$(curl -fsS -b "$JAR" "$BASE/api/v1/tasks/$task_id/progress" | jget "['status']")
    case "$status" in succeeded|failed|canceled) break ;; esac
    sleep 1
  done
  [ "$status" = "succeeded" ] || fail "第 $round 轮任务终态 ${status}（不是 succeeded）"

  pkg=$(curl -fsS -o /dev/null -w '%{http_code}' -b "$JAR" \
        "$BASE/api/tasks/$task_id/artifact/player_package.json")
  [ "$pkg" = "200" ] || fail "第 $round 轮产物下载 HTTP $pkg"

  local cross; cross=$(curl -s -o /dev/null -w '%{http_code}' -b "$JAR_B" \
        "$BASE/api/tasks/$task_id")
  [ "$cross" = "404" ] || fail "第 $round 轮跨租户访问返回 ${cross}（应为 404）"

  local token range_code
  token=$(curl -fsS -b "$JAR" "${H[@]}" -X POST \
    "$BASE/api/tasks/$task_id/media-token" -d '{"kind":"original"}' | jget "['url']")
  range_code=$(curl -s -o /dev/null -w '%{http_code}' -H "Range: bytes=0-99" "$BASE$token")
  [ "$range_code" = "206" ] || fail "第 $round 轮媒体 Range 返回 ${range_code}（应为 206）"

  now=$(date +%s)
  say "第 $round 轮通过：任务 ${task_id}，用时 $((now-start))s（产物 200 / 跨租户 404 / Range 206）"
}

for r in $(seq 1 "$ROUNDS"); do run_once "$r"; done

say "重启 worker 验证租约恢复"
docker compose -f "$COMPOSE_FILE" restart worker >/dev/null
sleep 5
run_once "restart"

echo "✔ compose 冒烟通过（$ROUNDS 轮 + worker 重启 1 轮）"
