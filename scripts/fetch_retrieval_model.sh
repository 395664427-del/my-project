#!/usr/bin/env bash
# Fetch the SigLIP 2 base 224 int8 ONNX encoder used by 004 P2/P3.
#
# Weights are large and must never be committed. This script is idempotent:
# existing files are kept. Check the upstream model card for the current licence
# before redistributing the weights.
#
# Usage:
#   bash scripts/fetch_retrieval_model.sh
#   PANOPTES_RETRIEVAL_EMBEDDER=siglip2 \
#   PANOPTES_RETRIEVAL_MODEL_DIR=var/models/siglip2-base-patch16-224 \
#   python -m panoptes.platform serve
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DEST="${PANOPTES_RETRIEVAL_MODEL_DIR:-$ROOT/var/models/siglip2-base-patch16-224}"
BASE="https://huggingface.co/onnx-community/siglip2-base-patch16-224-ONNX/resolve/main"

mkdir -p "$DEST/onnx"
echo "→ $DEST"

fetch() {
  local rel="$1"
  local out="$DEST/$rel"
  if [ -s "$out" ]; then
    echo "  ✓ $rel"
    return
  fi
  echo "  ↓ $rel"
  curl -sSL --fail --retry 3 --retry-delay 3 -o "$out.part" "$BASE/$rel"
  mv "$out.part" "$out"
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
