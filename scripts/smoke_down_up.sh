#!/usr/bin/env bash
# 056 T028 补充：整栈 down/up 产物 SHA-256 一致性（quickstart §2）。
# 前置：panoptes-smoke 栈已 up 且 ready；测试 env 已 source 进环境（不打印）。
set -u
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BASE="${BASE_URL:-http://127.0.0.1:8080}"
CF="${COMPOSE_FILE:-$ROOT/deploy/compose.yaml}"
EF="${ENV_FILE:-$ROOT/deploy/.env}"
export COMPOSE_PROJECT_NAME="${COMPOSE_PROJECT_NAME:-panoptes}"
DC=(docker compose -p "$COMPOSE_PROJECT_NAME" --env-file "$EF" -f "$CF")
H=(-H "X-Panoptes-Client: web" -H "Content-Type: application/json")
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
JAR="$TMP/c.cookies"
say() { printf '  · %s\n' "$*"; }
fail() { printf '✘ %s\n' "$*" >&2; exit 1; }
jget() { python3 -c 'import json,sys; d=json.load(sys.stdin); print(eval("d"+sys.argv[1]))' "$1"; }

wait_ready() {
  for _ in $(seq 1 90); do
    curl -fsS "$BASE/api/health/ready" >/dev/null 2>&1 && return 0
    sleep 2
  done
  fail "ready 未在 180s 内变绿"
}

wait_ready
curl -fsS -c "$JAR" "${H[@]}" -X POST "$BASE/api/auth/login" \
  -d "{\"username\":\"$PANOPTES_ADMIN_USER\",\"password\":\"$PANOPTES_ADMIN_PASSWORD\"}" >/dev/null || fail "登录失败"

ffmpeg -v error -y -f lavfi -i testsrc=size=320x240:rate=25 -t 1.5 -pix_fmt yuv420p "$TMP/clip.mp4"
up=$(curl -fsS -b "$JAR" -H "X-Panoptes-Client: web" -F "file=@$TMP/clip.mp4;type=video/mp4" "$BASE/api/videos") || fail "上传失败"
vid=$(printf '%s' "$up" | jget "['video']['id']")
sub=$(curl -fsS -b "$JAR" "${H[@]}" -X POST "$BASE/api/tasks" -d "{\"video_id\":\"$vid\",\"mode\":\"scan\"}") || fail "提交失败"
tid=$(printf '%s' "$sub" | jget "['task']['id']")
say "down/up 一致性任务：$tid"
for _ in $(seq 1 300); do
  st=$(curl -fsS -b "$JAR" "$BASE/api/v1/tasks/$tid/progress" | jget "['status']")
  case "$st" in succeeded|failed|canceled) break ;; esac
  sleep 1
done
[ "$st" = "succeeded" ] || fail "任务终态 $st"

hash_artifacts() {
  local tag="$1"
  curl -fsS -b "$JAR" "$BASE/api/tasks/$tid/artifact/player_package.json" -o "$TMP/pkg.$tag.json" || fail "pkg 下载失败($tag)"
  local tok; tok=$(curl -fsS -b "$JAR" "${H[@]}" -X POST "$BASE/api/tasks/$tid/media-token" -d '{"kind":"original"}' | jget "['url']")
  curl -fsS "$BASE$tok" -o "$TMP/orig.$tag.mp4" || fail "原视频下载失败($tag)"
  PKG_SHA=$(shasum -a 256 "$TMP/pkg.$tag.json" | cut -d' ' -f1)
  ORIG_SHA=$(shasum -a 256 "$TMP/orig.$tag.mp4" | cut -d' ' -f1)
  say "$tag: pkg=$PKG_SHA orig=$ORIG_SHA"
}

hash_artifacts before
say "整栈 down（保留数据卷）→ up"
"${DC[@]}" down >/dev/null 2>&1 || fail "down 失败"
"${DC[@]}" up -d >/dev/null 2>&1 || fail "up 失败"
wait_ready
curl -fsS -c "$JAR" "${H[@]}" -X POST "$BASE/api/auth/login" \
  -d "{\"username\":\"$PANOPTES_ADMIN_USER\",\"password\":\"$PANOPTES_ADMIN_PASSWORD\"}" >/dev/null || fail "down/up 后登录失败"
st=$(curl -fsS -b "$JAR" "$BASE/api/v1/tasks/$tid/progress" | jget "['status']")
[ "$st" = "succeeded" ] || fail "down/up 后任务终态漂移：$st"
hash_artifacts after

[ "$PKG_SHA" = "$(shasum -a 256 "$TMP/pkg.before.json" | cut -d' ' -f1)" ] || fail "player_package SHA-256 mismatch"
[ "$ORIG_SHA" = "$(shasum -a 256 "$TMP/orig.before.mp4" | cut -d' ' -f1)" ] || fail "original media SHA-256 mismatch"
echo "OK down/up SHA-256 identical (pkg=$PKG_SHA orig=$ORIG_SHA; task stays succeeded)"
