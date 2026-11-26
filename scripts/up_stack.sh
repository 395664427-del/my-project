#!/usr/bin/env bash
# 构建并启动 compose 栈。
# Build and start the compose stack.
#
# 为什么不用 `up -d --build`：api/migrate/worker/gc 共用同一 Dockerfile，
# 并行构建会在 apt 安装阶段同时跑多份，低内存 Docker VM（8–12 GB）会被 OOM 杀掉。
# 这里按服务串行构建，第一份完成后其余全部命中缓存。
# H2：四个服务现在共用单一镜像名（${PANOPTES_IMAGE:-panoptes-api:latest}），
# 串行构建产物 tag 到同一名字，compose up 不会逐服务漂移。
# Why not `up -d --build`: api/migrate/worker/gc share one Dockerfile; parallel builds
# run multiple apt installs at once and low-memory Docker VMs (8-12 GB) get OOM-killed.
# Serial builds here; after the first, the rest hit cache. H2: the four services now
# share one image name (${PANOPTES_IMAGE:-panoptes-api:latest}); serial build outputs
# tag to that same name, so compose up never drifts per service.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

if [ ! -f deploy/.env ]; then
  echo "缺少 deploy/.env：先 cp deploy/.env.example deploy/.env 并填写口令" >&2
  echo "deploy/.env missing: cp deploy/.env.example deploy/.env and fill in secrets first" >&2
  exit 2
fi

COMPOSE=(docker compose --env-file deploy/.env -f deploy/compose.yaml)

# PANOPTES_IMAGE 设为 digest 引用时不在本地构建（华为/SWR 形态）：镜像须已 pull/load。
# When PANOPTES_IMAGE is a digest reference, skip local builds (Huawei/SWR form):
# the image must already be pulled/loaded.
case "${PANOPTES_IMAGE:-}" in
  *@sha256:*)
    echo "▶ PANOPTES_IMAGE 为 digest 固定引用，跳过本地构建 / digest-pinned PANOPTES_IMAGE, skipping local build"
    ;;
  *)
    for svc in api migrate worker gc; do
      echo "▶ 构建 $svc / building $svc"
      COMPOSE_PARALLEL_LIMIT=1 "${COMPOSE[@]}" build "$svc"
    done
    ;;
esac

echo "▶ 启动 / starting"
"${COMPOSE[@]}" up -d "$@"
"${COMPOSE[@]}" ps
