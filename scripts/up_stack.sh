#!/usr/bin/env bash
# 构建并启动 compose 栈。
#
# 为什么不用 `up -d --build`：api/migrate/worker/gc 共用同一 Dockerfile，
# 并行构建会在 apt 安装阶段同时跑多份，低内存 Docker VM（8–12 GB）会被 OOM 杀掉。
# 这里按服务串行构建，第一份完成后其余全部命中缓存。
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

if [ ! -f deploy/.env ]; then
  echo "缺少 deploy/.env：先 cp deploy/.env.example deploy/.env 并填写口令" >&2
  exit 2
fi

COMPOSE=(docker compose --env-file deploy/.env -f deploy/compose.yaml)

for svc in api migrate worker gc; do
  echo "▶ 构建 $svc"
  COMPOSE_PARALLEL_LIMIT=1 "${COMPOSE[@]}" build "$svc"
done

echo "▶ 启动"
"${COMPOSE[@]}" up -d "$@"
"${COMPOSE[@]}" ps
