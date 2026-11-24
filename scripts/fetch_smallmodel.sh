#!/usr/bin/env bash
# 下载小模型权重（YOLOX-S COCO，ONNX）。
# Fetch the small-model weights (YOLOX-S COCO, ONNX).
#
# 为什么权重不进仓库：35MB 二进制会把 git 历史和镜像拖大；运行时只需要
# `cv2.dnn.readNetFromONNX`，不需要 torch/ultralytics。场景包只声明模型路径，
# 权重缺失时引擎会如实降级并在报告里写明"小模型不可用"。
# Why weights stay out of git: a 35MB binary bloats history and images; runtime only needs
# cv2.dnn.readNetFromONNX (no torch/ultralytics). Packs declare the path; when weights are
# missing the engine degrades honestly and says "small model unavailable" in the report.
#
# 056 T025 受控获取 / Controlled fetch:
# - URL 覆盖：PANOPTES_SMALLMODEL_URL 可指向 OBS（公读或预签名）/内网镜像，避免依赖公网
#   GitHub 出口（国内/气隙）。**同一 sha256 门**：无论来源，字节必须与下方 SHA 一致。
#   URL override: PANOPTES_SMALLMODEL_URL may point at OBS (public-read or presigned) or an
#   intranet mirror, avoiding the public GitHub egress. SAME sha256 gate regardless of source.
# - 目标路径：默认跟随 PANOPTES_VAR_DIR（compose 部署即 /data/models 共享卷；应用按
#   var_dir/models/yolox_s.onnx 解析）。也可用第一个参数显式指定。
#   Destination: defaults to PANOPTES_VAR_DIR/models (compose shared volume /data/models;
#   the app resolves var_dir/models/yolox_s.onnx). First arg overrides explicitly.
# - 原子落盘：先下载到同目录 .tmp，sha256 通过后才 mv（同目录 rename 是原子的），
#   失败 trap 清理，绝不把半截文件留在权重路径上。
#   Atomic install: download to a sibling .tmp, mv only after sha256 passes (same-dir rename
#   is atomic); trap cleans up on failure — never leave a partial file at the weight path.
#
# 许可审查记录 / License review record (056 T025, 关联债 D-5/D-7):
#   截至 2026-11-24，YOLOX 上游仓库（Megvii-BaseDetection/YOLOX）**未载明**该 yolox_s.onnx
#   权重文件的许可证（仓库整体 Apache-2.0 不等于权重授权）。状态=未审查（pending）。
#   生产部署、离线包内嵌（US7）或再分发之前 MUST 完成许可审查并记录结论；
#   审计入口：python scripts/audit_model_licenses.py（许可白名单门）。
#   As of 2026-11-24 the upstream YOLOX repo does NOT state a license for this weight file
#   (repo-wide Apache-2.0 is not a weight grant). Status = pending review. A license review
#   MUST be completed and recorded before production deployment, offline-bundle embedding
#   (US7) or redistribution; audit entry: python scripts/audit_model_licenses.py.
#
# 用法 / Usage:
#   scripts/fetch_smallmodel.sh [目标路径 / dest path]
#   PANOPTES_SMALLMODEL_URL=https://<bucket>.obs.<region>.myhuaweicloud.com/yolox_s.onnx \
#   PANOPTES_VAR_DIR=/data scripts/fetch_smallmodel.sh
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DEST="${1:-${PANOPTES_VAR_DIR:-$ROOT/var}/models/yolox_s.onnx}"
URL="${PANOPTES_SMALLMODEL_URL:-https://github.com/Megvii-BaseDetection/YOLOX/releases/download/0.1.1rc0/yolox_s.onnx}"
SHA="c5c2d13e59ae883e6af3b45daea64af4833a4951c92d116ec270d9ddbe998063"

mkdir -p "$(dirname "$DEST")"

# 许可提示（每次运行可见；审查完成前保持 pending）。
# License notice (visible on every run; stays pending until review is recorded).
echo "⚠️ 许可状态=待审查：YOLOX 权重许可未在上游载明，生产部署/离线内嵌前必须完成许可审查（债 D-5/D-7）。"
echo "⚠️ License=pending review: the YOLOX weight license is not stated upstream; review before production/offline embedding (debt D-5/D-7)."

if [[ -f "$DEST" ]]; then
  if command -v sha256sum >/dev/null 2>&1; then
    echo "$SHA  $DEST" | sha256sum -c - >/dev/null && { echo "✔ 权重已存在 / weights present：$DEST"; exit 0; }
  else
    echo "$SHA  $DEST" | shasum -a 256 -c - >/dev/null && { echo "✔ 权重已存在 / weights present：$DEST"; exit 0; }
  fi
  echo "⚠️ 已有文件校验不通过，重新下载 / existing file failed checksum, re-downloading：$DEST"
fi

TMP="${DEST}.tmp.$$"
trap 'rm -f "$TMP"' EXIT
# 凭证纪律：预签名 URL 的 query 含签名凭证——日志只打印去掉 query 的来源，绝不打印完整 URL。
# Credential discipline: presigned URL queries carry signing credentials — log only the
# query-stripped source, never the full URL.
echo "下载 YOLOX-S ONNX / downloading → ${DEST}（来源 / source: ${URL%%\?*}）"
curl -fL --retry 3 --connect-timeout 15 --max-time 600 -o "$TMP" "$URL"

# 同一 sha256 门：GitHub 与 OBS/内网副本必须字节一致。
# Same sha256 gate: GitHub and OBS/intranet copies must be byte-identical.
if command -v sha256sum >/dev/null 2>&1; then
  echo "$SHA  $TMP" | sha256sum -c -
else
  echo "$SHA  $TMP" | shasum -a 256 -c -
fi

mv "$TMP" "$DEST"
trap - EXIT
echo "✔ 完成 / done：${DEST}（$(du -h "$DEST" | awk '{print $1}')）"