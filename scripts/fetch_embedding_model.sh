#!/usr/bin/env bash
# 下载默认跨模态检索编码器 EmbeddingGemma-2（google/embeddinggemma-2，740M，768 维 omni_v1）。
# Fetch the default cross-modal retrieval encoder EmbeddingGemma-2 (740M, 768d omni_v1).
#
# 为什么权重不进仓库：model.safetensors 约 1.49GB，会把 git 历史拖大；运行时从
# PANOPTES_RETRIEVAL_MODEL_DIR（默认 var/models/embeddinggemma-2）加载。
# Why weights stay out of git: model.safetensors is ~1.49GB; runtime loads from
# PANOPTES_RETRIEVAL_MODEL_DIR (default var/models/embeddinggemma-2).
#
# 许可 / License: Apache-2.0（模型卡载明；与 YOLOX 的 pending 状态不同）。
# Apache-2.0 per the model card (unlike YOLOX's pending-review status).
#
# 国内镜像默认 / CN mirror by default (2026-11-26):
#   默认 hf-mirror.com，失败兜底 huggingface.co；覆盖同 fetch_retrieval_model.sh：
#   PANOPTES_HF_ENDPOINT > HF_ENDPOINT > PANOPTES_MIRROR=off。
#   Default hf-mirror.com with huggingface.co fallback; same overrides as the SigLIP script.
#
# 完整性门 / Integrity gate: model.safetensors 必须命中固定 sha256（与 HF LFS oid 一致，
# 见 specs/004-retrieval/validation-2026-10-23-eg2.md）；任何来源字节不符即拒绝。
# model.safetensors must match the pinned sha256 (equal to the HF LFS oid, see
# specs/004-retrieval/validation-2026-10-23-eg2.md); any source with bad bytes is rejected.
#
# 用法 / Usage: bash scripts/fetch_embedding_model.sh [目标目录 / dest dir]
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DEST="${1:-${PANOPTES_RETRIEVAL_MODEL_DIR:-$ROOT/var/models/embeddinggemma-2}}"
REPO_PATH="google/embeddinggemma-2/resolve/main"
WEIGHT_SHA="197a32965d4b1105faf060417baa899e193fb73cd401f42ec9295234d5553d79"
WEIGHT_SIZE=1488915288

# 端点解析（纯函数，可单测）/ Endpoint resolution (pure, unit-testable).
eg_base() {
  local base="${PANOPTES_HF_ENDPOINT:-${HF_ENDPOINT:-}}"
  if [ -z "$base" ]; then
    if [ "${PANOPTES_MIRROR:-cn}" = off ]; then base="https://huggingface.co"; else base="https://hf-mirror.com"; fi
  fi
  printf '%s/%s' "${base%/}" "$REPO_PATH"
}
BASE="$(eg_base)"
FALLBACK="https://huggingface.co/$REPO_PATH"

# sentence-transformers 加载所需文件（与本机已验收目录一致）。
# Files required by sentence-transformers (matches the validated local layout).
FILES=(
  config.json
  config_sentence_transformers.json
  modules.json
  sentence_bert_config.json
  preprocessor_config.json
  processor_config.json
  tokenizer_config.json
  tokenizer.model
  chat_template.jinja
  1_Pooling/config.json
  2_Normalize/config.json
  README.md
  model.safetensors
)

sha_ok() {
  if command -v sha256sum >/dev/null 2>&1; then
    echo "$WEIGHT_SHA  $1" | sha256sum -c - >/dev/null 2>&1
  else
    echo "$WEIGHT_SHA  $1" | shasum -a 256 -c - >/dev/null 2>&1
  fi
}

mkdir -p "$DEST"
echo "→ ${DEST}（来源 / source: ${BASE%%/resolve*}；~1.5GB，请耐心等待 / ~1.5GB, please wait）"

fetch() {
  local rel="$1"
  local out="$DEST/$rel"
  mkdir -p "$(dirname "$out")"
  if [ -s "$out" ]; then
    # 大权重已存在时必须过 sha256 门；小文件存在即保留（幂等）。
    # Existing big weight must pass the sha256 gate; small files are kept (idempotent).
    if [ "$rel" != model.safetensors ] || sha_ok "$out"; then
      echo "  ✓ $rel"
      return
    fi
    echo "  ⚠️ 已有权重校验不通过，重新下载 / existing weight failed checksum, re-downloading"
  fi
  echo "  ↓ $rel"
  local base resume_flag=""
  # .part 存在才续传（部分 CDN 不支持 Range 时避免整文件失败）。
  # Resume only when .part exists (avoids whole-file failure on CDNs without Range support).
  [ -s "$out.part" ] && resume_flag="-C -"
  for base in "$BASE" "$FALLBACK"; do
    # 大权重给足 1h。/ Generous 1h budget for the big weight.
    # shellcheck disable=SC2086
    if curl -fL --retry 3 --retry-delay 3 --connect-timeout 15 --max-time 3600 \
        $resume_flag -o "$out.part" "$base/$rel"; then
      if [ "$rel" = model.safetensors ]; then
        local size
        size=$(stat -f%z "$out.part" 2>/dev/null || stat -c%s "$out.part")
        if [ "$size" != "$WEIGHT_SIZE" ] || ! sha_ok "$out.part"; then
          echo "  ✗ 权重字节校验失败（size=${size}），丢弃 / weight integrity failed (size=$size), discarding" >&2
          rm -f "$out.part"
          continue
        fi
      fi
      mv "$out.part" "$out"
      return
    fi
    rm -f "$out.part"
    [ "$base" != "$FALLBACK" ] && echo "  ⚠️ 镜像失败，兜底官方源 / mirror failed, falling back to origin"
  done
  echo "  ✗ 下载失败 / download failed: $rel" >&2
  return 1
}

FAILED=0
for rel in "${FILES[@]}"; do
  fetch "$rel" || FAILED=1
done

if [ "$FAILED" != 0 ]; then
  echo "✘ 部分文件下载失败 / some files failed: $DEST" >&2
  echo "  可设 PANOPTES_HF_ENDPOINT 指向可用镜像，或 PANOPTES_MIRROR=off 走官方源后重跑（幂等续传）。" >&2
  echo "  Set PANOPTES_HF_ENDPOINT to a reachable mirror, or PANOPTES_MIRROR=off for the origin, then re-run (idempotent resume)." >&2
  exit 1
fi

echo "✔ 完成 / done：$DEST"
echo "  启用 / enable: PANOPTES_RETRIEVAL_EMBEDDER=embeddinggemma2 PANOPTES_RETRIEVAL_MODEL_DIR=$DEST python -m panoptes.platform serve"