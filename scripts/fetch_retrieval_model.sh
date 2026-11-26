#!/usr/bin/env bash
# Fetch the SigLIP 2 base 224 int8 ONNX encoder used by 004 P2/P3 (legacy generation).
# 下载 004 P2/P3 的 SigLIP 2 base 224 int8 ONNX 编码器（legacy 代际）。
#
# Weights are large and must never be committed. This script is idempotent:
# existing files are kept. Check the upstream model card for the current licence
# before redistributing the weights.
#
# 国内镜像默认 / CN mirror by default (2026-11-26):
#   HuggingFace 直连在国内不通，默认走 hf-mirror.com；失败自动兜底官方站。
#   覆盖：PANOPTES_HF_ENDPOINT > HF_ENDPOINT > PANOPTES_MIRROR=off（官方源）。
#   Direct HuggingFace is unreachable in CN; default is hf-mirror.com with the official
#   site as automatic fallback. Overrides: PANOPTES_HF_ENDPOINT > HF_ENDPOINT >
#   PANOPTES_MIRROR=off (official sources).
#
# Usage:
#   bash scripts/fetch_retrieval_model.sh
#   PANOPTES_RETRIEVAL_EMBEDDER=siglip2 \
#   PANOPTES_RETRIEVAL_MODEL_DIR=var/models/siglip2-base-patch16-224 \
#   python -m panoptes.platform serve
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DEST="${PANOPTES_RETRIEVAL_MODEL_DIR:-$ROOT/var/models/siglip2-base-patch16-224}"
REPO_PATH="onnx-community/siglip2-base-patch16-224-ONNX/resolve/main"

# 端点解析（纯函数，可单测）：显式覆盖 > 镜像模式。
# Endpoint resolution (pure, unit-testable): explicit override > mirror mode.
rm_base() {
  local base="${PANOPTES_HF_ENDPOINT:-${HF_ENDPOINT:-}}"
  if [ -z "$base" ]; then
    if [ "${PANOPTES_MIRROR:-cn}" = off ]; then base="https://huggingface.co"; else base="https://hf-mirror.com"; fi
  fi
  printf '%s/%s' "${base%/}" "$REPO_PATH"
}
BASE="$(rm_base)"
FALLBACK="https://huggingface.co/$REPO_PATH"

mkdir -p "$DEST/onnx"
echo "→ ${DEST}（来源 / source: ${BASE%%/resolve*}）"

fetch() {
  local rel="$1"
  local out="$DEST/$rel"
  if [ -s "$out" ]; then
    echo "  ✓ $rel"
    return
  fi
  echo "  ↓ $rel"
  local base
  for base in "$BASE" "$FALLBACK"; do
    if curl -sSL --fail --retry 3 --retry-delay 3 --connect-timeout 15 -o "$out.part" "$base/$rel"; then
      mv "$out.part" "$out"
      return
    fi
    rm -f "$out.part"
    [ "$base" != "$FALLBACK" ] && echo "  ⚠️ 镜像失败，兜底官方源 / mirror failed, falling back to origin"
  done
  echo "  ✗ 下载失败 / download failed: $rel" >&2
  return 1
}

for file in config.json tokenizer.json tokenizer_config.json special_tokens_map.json \
            preprocessor_config.json quantize_config.json; do
  fetch "$file"
done
fetch "onnx/text_model_int8.onnx"
fetch "onnx/vision_model_int8.onnx"

cat <<EOF

Done. Start the platform with:
  PANOPTES_RETRIEVAL_EMBEDDER=siglip2 \\
  PANOPTES_RETRIEVAL_MODEL_DIR=$DEST \\
  python -m panoptes.platform serve

Verify:
  curl -s http://127.0.0.1:18898/api/search/capabilities | python3 -m json.tool
EOF