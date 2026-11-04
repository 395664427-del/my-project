#!/usr/bin/env bash
# 下载 D-FINE-S COCO ONNX 权重（DETR 系检测器）。
#
# 为什么权重不进仓库：~80MB 二进制会把 git 历史和镜像拖大；运行时只需要
# onnxruntime 或 cv2.dnn 加载，不需要 torch。
#
# 网络说明：HuggingFace 直连在国内不通，默认走 hf-mirror.com 镜像。
# 如果镜像也不通，请在能访问 HuggingFace 的环境下手动下载，放到
# var/models/dfine_s_coco.onnx。
#
# 权重来源（任选其一）：
#   1. https://huggingface.co/Peterande/D-FINE （官方，.pth 需自行导出 ONNX）
#   2. https://hf-mirror.com/Peterande/D-FINE （国内镜像）
#   3. https://github.com/Peterande/D-FINE （README 里有 Google Drive / OneDrive 链接）
#
# 用法：scripts/fetch_dfine.sh [目标路径]
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DEST="${1:-$ROOT/var/models/dfine_s_coco.onnx}"

# 候选 URL（按优先级排列）
URLS=(
  "https://hf-mirror.com/LibreYOLO/D-FINE/resolve/main/dfine_s_coco.onnx"
  "https://hf-mirror.com/Peterande/D-FINE/resolve/main/dfine_s_coco.onnx"
)

mkdir -p "$(dirname "$DEST")"

if [[ -f "$DEST" ]]; then
  echo "✔ 权重已存在：$DEST（$(du -h "$DEST" | awk '{print $1}')）"
  echo "  如需重新下载，请先删除该文件。"
  exit 0
fi

TMP="${DEST}.tmp.$$"
trap 'rm -f "$TMP"' EXIT

SUCCESS=0
for URL in "${URLS[@]}"; do
  echo "尝试下载：$URL"
  if curl -fL --retry 2 --connect-timeout 15 --max-time 120 -o "$TMP" "$URL"; then
    SIZE=$(du -h "$TMP" | awk '{print $1}')
    if [[ $(stat -f%z "$TMP" 2>/dev/null || stat -c%s "$TMP") -lt 1000000 ]]; then
      echo "  ⚠️ 文件过小（$SIZE），可能是错误页，跳过"
      rm -f "$TMP"
      continue
    fi
    mv "$TMP" "$DEST"
    trap - EXIT
    SUCCESS=1
    echo "✔ 下载完成：$DEST（$SIZE）"
    break
  else
    echo "  ✗ 下载失败"
    rm -f "$TMP"
  fi
done

if [[ "$SUCCESS" -eq 0 ]]; then
  echo ""
  echo "✗ 所有候选 URL 均下载失败。请手动下载："
  echo "  1. 访问 https://github.com/Peterande/D-FINE"
  echo "  2. 在 README 中找到权重下载链接（Google Drive / OneDrive / HuggingFace）"
  echo "  3. 下载 D-FINE-S COCO 权重（.pth 格式）"
  echo "  4. 按仓库说明导出 ONNX：python tools/export_onnx.py -c configs/dfine_s_coco.yml"
  echo "  5. 将导出的 dfine_s_coco.onnx 放到：$DEST"
  exit 1
fi
