#!/usr/bin/env bash
# 下载小模型权重（YOLOX-S COCO，ONNX）。
#
# 为什么权重不进仓库：35MB 二进制会把 git 历史和镜像拖大；运行时只需要
# `cv2.dnn.readNetFromONNX`，不需要 torch/ultralytics。场景包只声明模型路径，
# 权重缺失时引擎会如实降级并在报告里写明"小模型不可用"。
#
# 用法：scripts/fetch_smallmodel.sh [目标路径]
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DEST="${1:-$ROOT/var/models/yolox_s.onnx}"
URL="https://github.com/Megvii-BaseDetection/YOLOX/releases/download/0.1.1rc0/yolox_s.onnx"
SHA="c5c2d13e59ae883e6af3b45daea64af4833a4951c92d116ec270d9ddbe998063"

mkdir -p "$(dirname "$DEST")"

if [[ -f "$DEST" ]]; then
  if command -v sha256sum >/dev/null 2>&1; then
    echo "$SHA  $DEST" | sha256sum -c - >/dev/null && { echo "✔ 权重已存在：$DEST"; exit 0; }
  else
    echo "$SHA  $DEST" | shasum -a 256 -c - >/dev/null && { echo "✔ 权重已存在：$DEST"; exit 0; }
  fi
  echo "⚠️ 已有文件校验不通过，重新下载：$DEST"
fi

TMP="${DEST}.tmp.$$"
trap 'rm -f "$TMP"' EXIT
echo "下载 YOLOX-S ONNX → $DEST"
curl -fL --retry 3 --connect-timeout 15 -o "$TMP" "$URL"

if command -v sha256sum >/dev/null 2>&1; then
  echo "$SHA  $TMP" | sha256sum -c -
else
  echo "$SHA  $TMP" | shasum -a 256 -c -
fi

mv "$TMP" "$DEST"
trap - EXIT
echo "✔ 完成：$DEST（$(du -h "$DEST" | awk '{print $1}')）"
